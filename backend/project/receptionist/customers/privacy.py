"""Consent, export and erasure for customer profiles.

* Consent is append-only (CustomerConsent). The current state of a
  (channel, purpose) pair is its latest row; a channel-specific row overrides
  'ANY'. No row = unknown, which `may_contact` treats as "no" for MARKETING
  and "yes" for SERVICE (answering the customer's own request).
* Export returns everything the business holds about the person, for a
  subject-access request. OWNER/ADMIN only (enforced by the view).
* Erasure anonymises the profile, the personal data in its leads and the text of
  its chat messages; it keeps the records' existence (counts,
  dates, statuses) so business reporting stays correct, and keeps consent
  rows without personal data as evidence of the customer's choices.
  It cannot be undone, so the view requires typing the customer's name.
"""
from django.db import transaction
from django.utils import timezone

from ..models import (
    CapturedLead, ChatMessage, CustomerConsent, CustomerContact, CustomerMemory, CustomerNote, LeadNote,
    Deal, DealActivity, FollowUp,
)
from .identity import IdentityError, record_event
from .memory import active, as_dict as memory_dict

CHANNELS = [c for c, _ in CustomerConsent.CHANNEL_CHOICES]
PURPOSES = [p for p, _ in CustomerConsent.PURPOSE_CHOICES]


def record_consent(customer, channel, purpose, status, user, source='STAFF', evidence=''):
    if channel not in CHANNELS or purpose not in PURPOSES or status not in ('GRANTED', 'WITHDRAWN'):
        raise IdentityError('Choose a channel, a purpose and granted or withdrawn.')
    if status == 'GRANTED' and not (evidence or '').strip():
        raise IdentityError('Say how consent was given, e.g. "Ticked the box on the booking form".',
                            code='evidence_required')
    row = CustomerConsent.objects.create(business_id=customer.business_id, customer=customer, channel=channel,
                                         purpose=purpose, status=status, source=source,
                                         evidence=(evidence or '')[:300], recorded_by=user)
    record_event(customer, 'CONSENT_RECORDED', user, channel=channel, purpose=purpose, status=status)
    return row


def current_consent(customer):
    """{(channel, purpose): row} - the latest row per pair."""
    current = {}
    for row in customer.consents.order_by('-recorded_at', '-pk'):
        current.setdefault((row.channel, row.purpose), row)
    return current


def may_contact(customer, channel, purpose):
    current = current_consent(customer)
    row = current.get((channel, purpose)) or current.get(('ANY', purpose))
    if row is None:
        return purpose == 'SERVICE'
    return row.status == 'GRANTED'


def consent_summary(customer):
    current = current_consent(customer)
    return [{'channel': ch, 'purpose': pu, 'status': row.status, 'source': row.source, 'evidence': row.evidence,
             'recorded_at': row.recorded_at.isoformat(),
             'recorded_by': (row.recorded_by.get_full_name() or row.recorded_by.username) if row.recorded_by else ''}
            for (ch, pu), row in sorted(current.items())]


def export(customer, user):
    """Everything held about the person, as JSON-ready data."""
    leads = CapturedLead.objects.filter(customer=customer)
    data = {
        'exported_at': timezone.now().isoformat(),
        'business': customer.business.name,
        'profile': {'id': customer.pk, 'name': customer.display_name, 'status': customer.status,
                    'preferred_channel': customer.preferred_channel, 'tags': customer.tags,
                    'first_seen_at': customer.first_seen_at.isoformat(),
                    'last_seen_at': customer.last_seen_at.isoformat(), 'source': customer.source},
        'contacts': [{'kind': c.kind, 'value': c.value, 'verified': c.verified,
                      'verified_at': c.verified_at.isoformat() if c.verified_at else None}
                     for c in customer.contacts.all()],
        'memories': [memory_dict(m) for m in active(customer.memories.all())],
        'consent_history': [{'channel': c.channel, 'purpose': c.purpose, 'status': c.status, 'source': c.source,
                             'evidence': c.evidence, 'recorded_at': c.recorded_at.isoformat()}
                            for c in customer.consents.all()],
        'leads': [{'id': l.pk, 'created_at': l.created_at.isoformat(), 'status': l.status, 'name': l.name,
                   'email': l.email, 'phone': l.phone, 'interest': l.interest, 'notes': l.notes}
                  for l in leads],
        'conversations': [{'id': c.pk, 'started_at': c.created_at.isoformat(), 'channel': c.channel_type,
                           'subject': c.subject, 'address': c.contact_address,
                           'messages': [{'role': m.role, 'text': m.text, 'at': m.created_at.isoformat(),
                                         'channel': m.channel_type,
                                         'files': [a.filename for a in m.attachment_files.all()]}
                                        for m in c.messages.order_by('created_at')],
                           'team_notes': [{'text': n.text, 'at': n.created_at.isoformat()} for n in c.notes.all()]}
                          for c in customer.conversations.order_by('created_at')],
        # Phase 4: the person's addresses on each channel.
        'channel_identities': [{'channel': i.channel_type, 'address': i.address, 'verified': i.verified,
                                'first_seen_at': i.first_seen_at.isoformat()} for i in customer.channel_identities.all()],
        'staff_notes': [{'text': n.text, 'at': n.created_at.isoformat()} for n in customer.notes.all()],
        # Phase 2: commercial records about the person.
        'deals': [{'id': d.pk, 'title': d.title, 'status': d.status, 'stage': d.stage.name,
                   'estimated_value': str(d.estimated_value) if d.estimated_value is not None else None,
                   'currency': d.currency, 'created_at': d.created_at.isoformat(),
                   'closed_at': d.closed_at.isoformat() if d.closed_at else None}
                  for d in Deal.objects.filter(customer=customer).select_related('stage')],
        'follow_ups': [{'title': f.title, 'kind': f.kind, 'status': f.status, 'due_at': f.due_at.isoformat()}
                       for f in FollowUp.objects.filter(customer=customer)],
    }
    record_event(customer, 'EXPORTED', user)
    return data


ERASED_TEXT = '[erased at the customer’s request]'


@transaction.atomic
def erase(customer, user):
    if customer.status in ('MERGED', 'ERASED'):
        raise IdentityError('This profile cannot be erased (it is merged or already erased).', status=409)
    leads = CapturedLead.objects.filter(customer=customer)
    lead_ids = list(leads.values_list('pk', flat=True))
    leads.update(name='', email='', phone='', notes='', interest='', location='', preferred_time='',
                 recommended_action='', details={})
    LeadNote.objects.filter(lead_id__in=lead_ids).delete()
    # Replies often repeat the customer's details too, so every message in their
    # conversations is blanked; the conversations themselves (dates, status) stay.
    ChatMessage.objects.filter(conversation__customer=customer).update(text=ERASED_TEXT)
    counts = {
        'contacts': CustomerContact.objects.filter(customer=customer).delete()[0],
        'memories': CustomerMemory.objects.filter(customer=customer).delete()[0],
        'notes': CustomerNote.objects.filter(customer=customer).delete()[0],
        'leads_anonymised': len(lead_ids),
    }
    CustomerConsent.objects.filter(customer=customer).update(evidence='')
    # Phase 2: deals and follow-ups keep their numbers (for the business's
    # totals) but lose any text that could identify the person.
    deals = Deal.objects.filter(customer=customer)
    for deal in deals:
        Deal.objects.filter(pk=deal.pk).update(title=f'Deal {deal.pk}', description='', lost_note='')
    DealActivity.objects.filter(deal__customer=customer).update(detail={})
    FollowUp.objects.filter(customer=customer).update(title='Follow-up', description='', completion_notes='')
    counts['deals_anonymised'] = deals.count()
    # Phase 3: agent activity keeps its counts but loses the link and the
    # ids of the memories that were used (the memories themselves are gone).
    from ..models import AgentActivity
    counts['agent_activity_detached'] = AgentActivity.objects.filter(customer=customer).update(
        customer=None, customer_context={})
    # Phase 4: channel addresses, subjects, email headers, files and internal
    # notes on their conversations go too (docs/OMNICHANNEL.md §9).
    from ..models import ChannelIdentity, ChatConversation, ConversationNote, MessageAttachment
    ChatMessage.objects.filter(conversation__customer=customer).update(metadata={})
    ChatConversation.objects.filter(customer=customer).update(contact_address='', contact_name='', subject='',
                                                              external_thread_id='')
    counts['conversation_notes'] = ConversationNote.objects.filter(conversation__customer=customer).delete()[0]
    files = MessageAttachment.objects.filter(message__conversation__customer=customer)
    for row in files:
        if row.file:
            row.file.delete(save=False)
    counts['attachments'] = files.delete()[0]
    counts['channel_identities'] = ChannelIdentity.objects.filter(customer=customer).delete()[0]
    # Phase 5 (docs/CUSTOMER_EXPERIENCE.md §17): requests keep their kind,
    # status and dates; what the customer typed goes; customer access ends;
    # notification texts and sign-in codes go.
    from ..models import ContactVerification, CustomerAccess, CustomerNotification, CustomerRequest, \
        CustomerRequestEvent
    reqs = CustomerRequest.objects.filter(customer=customer)
    counts['requests_anonymised'] = reqs.update(name='', email='', phone='', message='', fields={}, response_note='',
                                                category='', idempotency_key='')
    CustomerRequestEvent.objects.filter(request__customer=customer).update(note='')
    counts['customer_access_revoked'] = CustomerAccess.objects.filter(customer=customer).delete()[0]
    CustomerNotification.objects.filter(customer=customer).update(title='Update', body='', detail='')
    ContactVerification.objects.filter(customer=customer).delete()
    customer.display_name, customer.tags, customer.status = '', [], 'ERASED'
    customer.preferred_channel = ''
    customer.save(update_fields=['display_name', 'tags', 'status', 'preferred_channel', 'updated_at'])
    customer.events.exclude(action='ERASED').update(detail={})
    record_event(customer, 'ERASED', user, **counts)
    return counts
