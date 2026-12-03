"""What is known about a customer.

* STATED facts come from the customer (in a conversation, or told to staff).
  Extracted by AI from the customer's own words they carry confidence 0.7.
* INFERRED facts are guesses. They expire after INFERRED_RETENTION_DAYS
  unless verified, and they are never shown as fact.
* Only a named staff action verifies or rejects a fact (recorded with who and
  when). Nothing becomes VERIFIED by itself.
* Expired memories are excluded everywhere (`active()`); the
  `purge_customer_memories` command deletes them.
* No protected characteristics: keys and facts about health, religion,
  ethnicity, sexuality, politics or similar are refused (BLOCKED_TERMS).
"""
import re
from datetime import timedelta

from django.utils import timezone

from ..models import CustomerMemory
from .identity import IdentityError, record_event

INFERRED_RETENTION_DAYS = 365
KEY_RE = re.compile(r'^[a-z][a-z0-9_]{1,59}$')
# A deliberately conservative screen, not a classifier: staff can still write
# operational facts ("allergic to nuts" belongs in an order/reservation note
# with the customer's knowledge, not in long-term profiling).
BLOCKED_TERMS = re.compile(
    r'\b(religio\w*|ethnic\w*|race|sexual\w*|gay|lesbian|transgender|politic\w*|union member\w*|'
    r'diagnos\w*|disabilit\w*|pregnan\w*|hiv|cancer|mental health|criminal record|immigration status)\b',
    re.IGNORECASE)


def active(queryset):
    now = timezone.now()
    return queryset.exclude(expires_at__lte=now).exclude(verification_status='REJECTED')


def _check(key, fact):
    key = (key or '').strip().lower()
    fact = (fact or '').strip()
    errors = {}
    if not KEY_RE.match(key):
        errors['key'] = 'Use a short name in lower case, e.g. preferred_time.'
    if not fact:
        errors['fact'] = 'Enter what is known.'
    elif len(fact) > 500:
        errors['fact'] = 'Keep it under 500 characters.'
    if BLOCKED_TERMS.search(f'{key} {fact}'):
        errors['fact'] = ('LeadGenius does not store sensitive personal characteristics (such as health, religion '
                          'or ethnicity) in customer memory.')
    if errors:
        raise IdentityError('Please check the highlighted fields.', extra={'fields': errors})
    return key, fact


def add(customer, key, fact, user, kind='STATED', location=None, source='STAFF', confidence=None):
    key, fact = _check(key, fact)
    if kind not in ('STATED', 'INFERRED'):
        raise IdentityError('kind must be STATED or INFERRED.')
    memory = CustomerMemory.objects.create(
        business_id=customer.business_id, customer=customer, location=location, key=key, fact=fact, kind=kind,
        source=source, source_ref=f'user:{user.pk}' if user else '', created_by=user,
        confidence=confidence if confidence is not None else (1.0 if kind == 'STATED' else 0.5),
        expires_at=timezone.now() + timedelta(days=INFERRED_RETENTION_DAYS) if kind == 'INFERRED' else None)
    record_event(customer, 'MEMORY_ADDED', user, memory_id=memory.pk, key=key, kind=kind)
    return memory


def set_status(memory, status, user):
    if status not in ('VERIFIED', 'REJECTED', 'UNVERIFIED'):
        raise IdentityError('status must be VERIFIED, REJECTED or UNVERIFIED.')
    memory.verification_status = status
    memory.verified_at = timezone.now() if status == 'VERIFIED' else None
    memory.verified_by = user if status == 'VERIFIED' else None
    if status == 'VERIFIED':
        memory.expires_at = None          # staff confirmed it: no longer a decaying guess
    memory.save(update_fields=['verification_status', 'verified_at', 'verified_by', 'expires_at', 'updated_at'])
    record_event(memory.customer, {'VERIFIED': 'MEMORY_VERIFIED', 'REJECTED': 'MEMORY_REJECTED'}.get(
        status, 'UPDATED'), user, memory_id=memory.pk, key=memory.key)
    return memory


def as_dict(m):
    return {'id': m.id, 'key': m.key, 'fact': m.fact, 'kind': m.kind, 'source': m.source,
            'confidence': round(m.confidence, 2), 'status': m.verification_status,
            'is_fact': m.verification_status == 'VERIFIED' or (m.kind == 'STATED' and m.source == 'STAFF'),
            'location': m.location_id, 'verified_at': m.verified_at.isoformat() if m.verified_at else None,
            'expires_at': m.expires_at.isoformat() if m.expires_at else None,
            'created_at': m.created_at.isoformat()}
