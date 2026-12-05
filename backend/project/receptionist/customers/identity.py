"""
Customer identity: one profile per person per business.

Evidence rules (docs/CUSTOMER_INTELLIGENCE.md):
* Same browser (the widget's visitor_id) in the same business = the same
  anonymous visitor, so their conversations share one profile.
* Anything a visitor TYPES (email, phone, name) is unverified. It is stored as
  an unverified contact and may *suggest* a duplicate - it never links two
  profiles on its own, because anyone can type anyone's email.
* A contact becomes verified only by an explicit staff action (recorded with
  who, when and how) - later also by a verified channel or customer login.
  A verified value belongs to at most one customer in a business.
* Merging is manual, curator-only (OWNER/ADMIN), audited and reversible.
"""
import logging
import re

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from ..models import (
    CapturedLead, ChatConversation, Customer, CustomerConsent, CustomerContact, CustomerEvent, CustomerMemory,
    AgentActivity, ChannelIdentity, CustomerMerge, CustomerNote, Deal, FollowUp,
)

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class IdentityError(Exception):
    def __init__(self, message, code='invalid', status=400, extra=None):
        super().__init__(message)
        self.message, self.code, self.status, self.extra = message, code, status, extra or {}


# ── normalisation ─────────────────────────────────────────────────────────

def normalize(kind, value):
    """Lower-case email; phone as digits with an optional leading '+'. Returns
    '' for something that is not a usable email/phone."""
    value = (value or '').strip()
    if kind == 'EMAIL':
        value = value.lower()
        return value if EMAIL_RE.match(value) and len(value) <= 254 else ''
    if kind == 'PHONE':
        digits = re.sub(r'\D', '', value)
        if not 6 <= len(digits) <= 15:
            return ''
        return ('+' if value.startswith('+') else '') + digits
    return ''


def resolve(customer):
    """Follow merges to the surviving profile (bounded, in case of bad data)."""
    seen = 0
    while customer is not None and customer.status == 'MERGED' and customer.merged_into_id and seen < 10:
        customer = Customer.objects.get(pk=customer.merged_into_id)
        seen += 1
    return customer


def record_event(customer, action, actor=None, **detail):
    return CustomerEvent.objects.create(business_id=customer.business_id, customer=customer, actor=actor,
                                        action=action, detail=detail)


# ── contacts ─────────────────────────────────────────────────────────────

def add_contact(customer, kind, value, source='CONVERSATION', actor=None):
    """Adds an unverified contact; returns (contact, created). Invalid values
    raise IdentityError."""
    normalized = normalize(kind, value)
    if not normalized:
        raise IdentityError(f'Enter a valid {"email address" if kind == "EMAIL" else "phone number"}.',
                            code='invalid_contact')
    existing = customer.contacts.filter(kind=kind, normalized=normalized).first()
    if existing:
        return existing, False
    try:
        with transaction.atomic():
            contact = CustomerContact.objects.create(
                business_id=customer.business_id, customer=customer, kind=kind, value=value.strip()[:254],
                normalized=normalized, source=source,
                is_primary=not customer.contacts.filter(kind=kind).exists())
    except IntegrityError:     # a concurrent add of the same value
        return customer.contacts.get(kind=kind, normalized=normalized), False
    record_event(customer, 'CONTACT_ADDED', actor, kind=kind, contact_id=contact.pk, source=source)
    return contact, True


def verify_contact(contact, user, method):
    """Marks a contact verified by `user`. If another customer in the business
    already holds the same verified value, refuses with a 409 naming it, so
    staff can review a merge instead."""
    method = (method or '').strip()
    if not method:
        raise IdentityError('Say how this was verified, e.g. "Confirmed by phone".', code='method_required')
    holder = CustomerContact.objects.filter(business_id=contact.business_id, kind=contact.kind,
                                            normalized=contact.normalized, verified=True) \
        .exclude(pk=contact.pk).select_related('customer').first()
    if holder is not None:
        raise IdentityError('Another customer already has this verified contact. Review them as a possible '
                            'duplicate instead.', code='verified_elsewhere', status=409,
                            extra={'customer_id': holder.customer_id})
    contact.verified, contact.verified_at, contact.verified_by = True, timezone.now(), user
    contact.verification_method = method[:100]
    try:
        with transaction.atomic():
            contact.save(update_fields=['verified', 'verified_at', 'verified_by', 'verification_method'])
    except IntegrityError:
        raise IdentityError('Another customer already has this verified contact.', code='verified_elsewhere',
                            status=409)
    record_event(contact.customer, 'CONTACT_VERIFIED', user, contact_id=contact.pk, kind=contact.kind,
                 method=contact.verification_method)
    return contact


# ── linking conversations and leads ───────────────────────────────────────

def _customer_for_conversation(conversation):
    if conversation.customer_id:
        return resolve(Customer.objects.filter(pk=conversation.customer_id).first())
    if conversation.visitor_id:
        previous = (ChatConversation.objects.filter(business_id=conversation.business_id,
                                                    visitor_id=conversation.visitor_id, customer__isnull=False)
                    .exclude(pk=conversation.pk).order_by('-created_at').select_related('customer').first())
        if previous is not None:
            customer = resolve(previous.customer)
            if customer is not None and customer.status in ('ACTIVE', 'ARCHIVED'):
                return customer
    return None


# Lead fields the customer said themselves (extracted from their own words).
STATED_LEAD_FIELDS = (('interest', 'interest'), ('preferred_time', 'preferred_time'),
                      ('preferred_contact_method', 'preferred_contact_method'))
AI_EXTRACTION_CONFIDENCE = 0.7


@transaction.atomic
def sync_from_lead(lead_id):
    """Attach a captured lead (and its conversation) to a customer profile,
    creating one if needed, and copy what the visitor said into unverified
    contacts and stated memories. Idempotent; never overwrites staff edits."""
    lead = CapturedLead.objects.select_for_update().select_related('conversation', 'business').filter(
        pk=lead_id).first()
    if lead is None:
        return None
    conversation = ChatConversation.objects.select_for_update().get(pk=lead.conversation_id)
    customer = resolve(Customer.objects.filter(pk=lead.customer_id).first()) if lead.customer_id else None
    customer = customer or _customer_for_conversation(conversation)
    if customer is not None and customer.status == 'ERASED':
        return None                    # never re-attach to an erased profile
    created = customer is None
    if created:
        customer = Customer.objects.create(
            business=lead.business, display_name=(lead.name or '')[:150], source='WEBSITE_CHAT',
            primary_location=lead.business_location, first_seen_at=conversation.created_at,
            last_seen_at=conversation.updated_at or conversation.created_at)
        record_event(customer, 'CREATED', source='WEBSITE_CHAT', lead_id=lead.pk, conversation_id=conversation.pk)
    if conversation.customer_id != customer.pk:
        ChatConversation.objects.filter(pk=conversation.pk).update(customer=customer)
        if not created:
            record_event(customer, 'LINKED', conversation_id=conversation.pk, evidence='same browser')
    if lead.customer_id != customer.pk:
        CapturedLead.objects.filter(pk=lead.pk).update(customer=customer)

    changes = []
    if not customer.display_name and lead.name:
        customer.display_name = lead.name[:150]
        changes.append('display_name')
    if customer.primary_location_id is None and lead.business_location_id:
        customer.primary_location_id = lead.business_location_id
        changes.append('primary_location')
    seen = conversation.updated_at or conversation.created_at
    if seen and seen > customer.last_seen_at:
        customer.last_seen_at = seen
        changes.append('last_seen_at')
    if conversation.created_at < customer.first_seen_at:
        customer.first_seen_at = conversation.created_at
        changes.append('first_seen_at')
    if changes:
        customer.save(update_fields=changes + ['updated_at'])

    for kind, value in (('EMAIL', lead.email), ('PHONE', lead.phone)):
        if value and normalize(kind, value):
            add_contact(customer, kind, value, source='CONVERSATION')

    ref = f'lead:{lead.pk}'
    for field, key in STATED_LEAD_FIELDS:
        value = (getattr(lead, field) or '').strip()
        if not value:
            continue
        if customer.memories.filter(key=key, fact__iexact=value[:500]).exists():
            continue
        CustomerMemory.objects.create(
            business_id=customer.business_id, customer=customer, location_id=lead.business_location_id, key=key,
            fact=value[:500], kind='STATED', source='CONVERSATION', source_ref=ref,
            confidence=AI_EXTRACTION_CONFIDENCE)
    return customer


def safe_sync_from_lead(lead_id):
    """For the post_save hook: customer linking must never break lead capture."""
    try:
        sync_from_lead(lead_id)
    except Exception:
        logger.exception('Could not link lead %s to a customer profile', lead_id)


# ── duplicates ────────────────────────────────────────────────────────────

def duplicate_candidates(business, customer_ids=None, limit=50):
    """Pairs of live customers sharing an email/phone (verified or not).
    Suggestions only. Returns [{'a': id, 'b': id, 'matches': [{'kind','value','verified'}]}]."""
    contacts = CustomerContact.objects.filter(business=business, customer__status__in=('ACTIVE', 'ARCHIVED'))
    if customer_ids is not None:
        values = contacts.filter(customer_id__in=customer_ids).values_list('kind', 'normalized')
        q = Q(pk__in=[])
        for kind, normalized in set(values):
            q |= Q(kind=kind, normalized=normalized)
        contacts = contacts.filter(q)
    groups = {}
    for c in contacts.values('customer_id', 'kind', 'normalized', 'value', 'verified'):
        groups.setdefault((c['kind'], c['normalized']), []).append(c)
    pairs = {}
    for (kind, _), rows in groups.items():
        ids = sorted({r['customer_id'] for r in rows})
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                pair = pairs.setdefault((a, b), {'a': a, 'b': b, 'matches': []})
                pair['matches'].append({'kind': kind, 'value': rows[0]['value'],
                                        'verified': any(r['verified'] for r in rows)})
    return list(pairs.values())[:limit]


# ── merge and revert ──────────────────────────────────────────────────────

_MOVABLE = (
    ('conversations', ChatConversation), ('leads', CapturedLead), ('contacts', CustomerContact),
    ('memories', CustomerMemory), ('consents', CustomerConsent), ('notes', CustomerNote),
    ('deals', Deal), ('follow_ups', FollowUp),          # Phase 2 (docs/CRM.md)
    ('agent_activities', AgentActivity),                # Phase 3 (docs/AGENT_INTELLIGENCE.md)
    ('channel_identities', ChannelIdentity),            # Phase 4 (docs/OMNICHANNEL.md)
)


@transaction.atomic
def merge(survivor, merged, user, reason=''):
    """Move everything from `merged` onto `survivor` and mark `merged` MERGED.
    Contacts the survivor already has are left on the merged profile (and
    recorded), so nothing is deleted and the merge can be undone."""
    if survivor.pk == merged.pk:
        raise IdentityError('Choose two different customers.')
    if survivor.business_id != merged.business_id:
        raise IdentityError('Customers belong to different businesses.', status=404)
    for c in (survivor, merged):
        if c.status not in ('ACTIVE', 'ARCHIVED'):
            raise IdentityError('Only active or archived customers can be merged.', code='not_mergeable')
    survivor = Customer.objects.select_for_update().get(pk=survivor.pk)
    merged = Customer.objects.select_for_update().get(pk=merged.pk)
    moved = {}
    kept_contacts = []
    for name, model in _MOVABLE:
        qs = model.objects.filter(customer=merged)
        if model is CustomerContact:
            have = set(survivor.contacts.values_list('kind', 'normalized'))
            ids, kept = [], []
            # A value the survivor already has stays on the merged profile (the
            # per-customer uniqueness forbids two copies). Verification is never
            # copied: it stays on the contact where it was recorded.
            for c in qs:
                (kept if (c.kind, c.normalized) in have else ids).append(c.pk)
            kept_contacts = kept
        else:
            ids = list(qs.values_list('pk', flat=True))
        model.objects.filter(pk__in=ids).update(customer=survivor)
        moved[name] = ids
    moved['kept_contacts'] = kept_contacts
    previous = {'status': merged.status, 'tags': merged.tags}
    survivor.tags = sorted(set(survivor.tags or []) | set(merged.tags or []))
    survivor.first_seen_at = min(survivor.first_seen_at, merged.first_seen_at)
    survivor.last_seen_at = max(survivor.last_seen_at, merged.last_seen_at)
    if not survivor.display_name and merged.display_name:
        survivor.display_name = merged.display_name
        previous['took_name'] = True
    survivor.save()
    merged.status, merged.merged_into = 'MERGED', survivor
    merged.save(update_fields=['status', 'merged_into', 'updated_at'])
    moved['previous'] = previous
    record = CustomerMerge.objects.create(business_id=survivor.business_id, survivor=survivor, merged=merged,
                                          moved=moved, reason=(reason or '')[:300], performed_by=user)
    record_event(survivor, 'MERGED', user, merge_id=record.pk, merged_customer=merged.pk)
    record_event(merged, 'MERGED', user, merge_id=record.pk, into_customer=survivor.pk)
    return record


@transaction.atomic
def revert_merge(record, user):
    """Undo a merge: move back exactly the rows that were moved, reactivate the
    merged profile. Rows created on the survivor after the merge stay there."""
    record = CustomerMerge.objects.select_for_update().get(pk=record.pk)
    if record.reverted_at:
        raise IdentityError('This merge has already been undone.', code='already_reverted', status=409)
    merged = Customer.objects.select_for_update().get(pk=record.merged_id)
    if merged.status != 'MERGED' or merged.merged_into_id != record.survivor_id:
        raise IdentityError('This merge can no longer be undone automatically: the profiles have changed since.',
                            code='not_revertible', status=409)
    if Customer.objects.filter(merged_into=merged).exists() or CustomerMerge.objects.filter(
            merged_id=record.survivor_id, reverted_at__isnull=True).exists():
        raise IdentityError('Undo the later merges involving these customers first.', code='not_revertible',
                            status=409)
    for name, model in _MOVABLE:
        ids = record.moved.get(name) or []
        model.objects.filter(pk__in=ids, customer_id=record.survivor_id).update(customer=merged)
    previous = record.moved.get('previous') or {}
    merged.status = previous.get('status', 'ACTIVE')
    merged.merged_into = None
    merged.save(update_fields=['status', 'merged_into', 'updated_at'])
    record.reverted_at, record.reverted_by = timezone.now(), user
    record.save(update_fields=['reverted_at', 'reverted_by'])
    survivor = record.survivor
    record_event(survivor, 'MERGE_REVERTED', user, merge_id=record.pk, restored_customer=merged.pk)
    record_event(merged, 'MERGE_REVERTED', user, merge_id=record.pk)
    return merged
