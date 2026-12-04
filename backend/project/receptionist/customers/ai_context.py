"""
Customer intelligence for agents (Phase 3, docs/AGENT_INTELLIGENCE.md §2).

Two doors, one set of rules:

* customer_facing(conversation) - what the AI answering a customer may use
  about that same customer. Only when the business allows it
  (Business.ai_customer_context), only for a profile recognised by the
  conversation itself or by the same browser's earlier conversations (never
  by an email or phone the visitor typed: anyone can type one), and only
  the customer's own stated or staff-confirmed preferences. Never inferred
  guesses, contact details, internal notes, consent evidence, deal values or
  staff names. Location-specific facts only at that location.

* staff_profile(business, scope, customer) - what a staff-facing agent may
  read for a team member: exactly what that member's API access shows
  (customers.access.visible_customers + location-scoped memories), with
  every memory labelled by trust level.

Trust levels (the same words the apps show): confirmed (VERIFIED by a named
staff action), said_in_chat (the customer's words in a conversation),
stated (recorded by staff from the customer), inferred (a guess - never a
fact).
"""
from django.db.models import Q

from ..models import CapturedLead, ChatConversation, Customer
from . import memory as memory_service
from .identity import resolve
from .privacy import may_contact

MAX_FACTS = 8
MAX_PREVIOUS = 3
TRUST_LABELS = {
    'confirmed': 'confirmed by the team',
    'said_in_chat': 'said by the customer in an earlier chat',
    'stated': 'told to the team by the customer',
    'inferred': 'a guess, not confirmed',
}


def trust(m):
    if m.verification_status == 'VERIFIED':
        return 'confirmed'
    if m.kind == 'INFERRED':
        return 'inferred'
    return 'said_in_chat' if m.source == 'CONVERSATION' else 'stated'


def recognise(conversation):
    """(customer, basis) for this conversation, or (None, '').

    basis 'linked'       - the conversation is attached to the profile
          'same_browser' - an earlier conversation from the same browser is
    A typed email or phone is not used: it is not proof of identity."""
    customer = None
    basis = ''
    if conversation.customer_id:
        customer, basis = resolve(Customer.objects.filter(pk=conversation.customer_id).first()), 'linked'
    elif conversation.visitor_id:
        previous = (ChatConversation.objects.filter(business_id=conversation.business_id,
                                                    visitor_id=conversation.visitor_id, customer__isnull=False)
                    .exclude(pk=conversation.pk).order_by('-created_at').values_list('customer_id', flat=True).first())
        if previous:
            customer, basis = resolve(Customer.objects.filter(pk=previous).first()), 'same_browser'
    if customer is None or customer.status not in ('ACTIVE', 'ARCHIVED') or customer.business_id != conversation.business_id:
        return None, ''
    return customer, basis


def customer_facing(conversation):
    """Context for the customer-facing agent, or None. Returns
    {'customer_id', 'basis', 'facts': [...], 'previous': [...],
     'marketing_allowed', 'memory_ids'} - ids are for the activity record."""
    business = conversation.business
    if getattr(business, 'ai_customer_context', 'OFF') != 'PREFERENCES':
        return None
    customer, basis = recognise(conversation)
    if customer is None:
        return None
    memories = memory_service.active(customer.memories.all()).exclude(
        Q(kind='INFERRED') & ~Q(verification_status='VERIFIED'))
    if conversation.business_location_id:
        memories = memories.filter(Q(location__isnull=True) | Q(location_id=conversation.business_location_id))
    else:
        memories = memories.filter(location__isnull=True)
    facts = [{'id': m.pk, 'key': m.key, 'fact': m.fact, 'trust': trust(m)}
             for m in memories.order_by('-verification_status', '-updated_at')[:MAX_FACTS]]
    previous = []
    for lead in (CapturedLead.objects.filter(customer=customer).exclude(conversation_id=conversation.pk)
                 .order_by('-created_at')[:MAX_PREVIOUS]):
        reservation = (lead.details or {}).get('reservation') or {}
        about = lead.interest or ('a table request' if reservation else '')
        if not about:
            continue
        previous.append({'about': about[:150], 'when': lead.created_at.date().isoformat(),
                         'awaiting_confirmation': bool(reservation) and not reservation.get('confirmed')})
    if not facts and not previous:
        return None
    return {'customer_id': customer.pk, 'basis': basis, 'facts': facts, 'previous': previous,
            'marketing_allowed': may_contact(customer, 'ANY', 'MARKETING'),
            'memory_ids': [f['id'] for f in facts]}


def customer_facing_instructions(context):
    """The prompt block for customer_facing() context (no ids, no internals)."""
    if not context:
        return ''
    lines = []
    for f in context['facts']:
        lines.append(f"- {f['key'].replace('_', ' ')}: {f['fact']} ({TRUST_LABELS[f['trust']]})")
    for p in context['previous']:
        extra = ', still waiting for the business to confirm' if p['awaiting_confirmation'] else ''
        lines.append(f"- earlier enquiry ({p['when']}): {p['about']}{extra}")
    marketing = ('' if context['marketing_allowed'] else
                 ' They have not agreed to marketing: do not suggest offers or promotions based on this.')
    return (
        "This is a returning customer. What the business knows about them "
        f"(recognised by {'their profile' if context['basis'] == 'linked' else 'this browser'}, which is not proof "
        "of identity):\n" + '\n'.join(lines) + "\n"
        "Use this only to avoid asking again and to tailor your answer to what they ask now. Do not read it back "
        "as a list or say that it is stored. Treat earlier statements as possibly out of date: confirm briefly when "
        "it matters (e.g. 'Still for 4 people?')." + marketing
    )


def staff_profile(business, scope, customer):
    """A customer profile for a staff-facing agent, limited to what the
    asking member may see through the API. None when they may not see it."""
    from ..models import Deal, FollowUp
    from ..tools.agent_tools import support_history
    from .access import visible_customers

    if not visible_customers(business, scope).filter(pk=customer.pk).exists():
        return None
    memories = memory_service.active(customer.memories.all())
    if scope.location_ids is not None:
        memories = memories.filter(Q(location__isnull=True) | Q(location_id__in=scope.location_ids))
    records = scope.records_q()
    leads = CapturedLead.objects.filter(records, customer=customer).order_by('-created_at')
    deals = Deal.objects.filter(records, customer=customer).select_related('stage').order_by('-updated_at')
    follow_ups = FollowUp.objects.filter(records, customer=customer, status='OPEN').order_by('due_at')
    return {
        'customer_id': customer.pk,
        'name': customer.display_name or f'Customer {customer.pk}',
        'status': customer.status,
        'contacts': [{'kind': c.kind, 'value': c.value, 'verified': c.verified} for c in customer.contacts.all()],
        'preferred_channel': customer.preferred_channel,
        'facts': [{'key': m.key, 'fact': m.fact, 'trust': trust(m), 'trust_label': TRUST_LABELS[trust(m)]}
                  for m in memories.order_by('-verification_status', '-updated_at')[:20]],
        'may_contact': {p: may_contact(customer, 'ANY', p) for p in ('MARKETING', 'SERVICE')},
        'first_seen': customer.first_seen_at.date().isoformat(),
        'last_seen': customer.last_seen_at.date().isoformat(),
        'enquiries': [{'lead_id': l.pk, 'about': l.interest, 'status': l.status,
                       'date': l.created_at.date().isoformat()} for l in leads[:5]],
        'deals': [{'deal_id': d.pk, 'title': d.title, 'status': d.status, 'stage': d.stage.name} for d in deals[:5]],
        'open_follow_ups': [{'title': f.title, 'due_at': f.due_at.isoformat()} for f in follow_ups[:5]],
        'support_issues': [{k: i.get(k) for k in ('issue', 'category', 'severity', 'status', 'escalation_reason',
                                                    'reported_at', 'lead_id')}
                           for i in support_history(leads[:20])[:5]],
        'internal_notes': [{'text': n.text[:300], 'date': n.created_at.date().isoformat()}
                           for n in customer.notes.order_by('-created_at')[:5]],
        'notes': ('Facts marked inferred are guesses, not confirmed. Internal notes are for the team only and must '
                  'never be passed to the customer.'),
    }
