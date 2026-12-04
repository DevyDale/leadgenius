"""
Phase 3 staff tools (docs/AGENT_INTELLIGENCE.md). Same contract as the other
tool modules: real records only, ToolFailure instead of a pretend success,
the acting person's scope from the trusted ExecutionContext - an agent never
sees more than the person it works for could open in the app.

Customers:  find_customers, get_customer_profile
Follow-up:  list_customers_needing_follow_up
"""
from django.db.models import Q

from ..models import CapturedLead, Customer
from .handlers import ToolFailure
from .registry import ToolSpec, register

MAX_LIST = 25


def _visible(context):
    from ..customers.access import visible_customers
    return visible_customers(context.business, context.scope)


def find_customers(context, args):
    q = args['query'].strip()
    if len(q) < 2:
        raise ToolFailure('query_too_short', 'Give at least two characters of a name, email or phone number.')
    digits = ''.join(ch for ch in q if ch.isdigit())
    match = Q(display_name__icontains=q) | Q(contacts__normalized__icontains=q.lower())
    if len(digits) >= 5:
        match |= Q(contacts__normalized__contains=digits)
    rows = list(_visible(context).filter(match).distinct().order_by('-last_seen_at')[:args.get('limit', 10)])
    return {'summary': f'{len(rows)} customer{"s" if len(rows) != 1 else ""} found.',
            'data': {'customers': [{'customer_id': c.pk, 'name': c.display_name or f'Customer {c.pk}',
                                    'last_seen': c.last_seen_at.date().isoformat()} for c in rows]},
            'lead': None}


def get_customer_profile(context, args):
    from ..customers.ai_context import staff_profile
    customer = None
    if args.get('customer_id'):
        customer = Customer.objects.filter(business=context.business, pk=args['customer_id']).first()
    elif args.get('lead_id'):
        lead = CapturedLead.objects.filter(context.scope.records_q(), business=context.business,
                                           pk=args['lead_id']).first()
        customer = Customer.objects.filter(pk=lead.customer_id).first() if lead and lead.customer_id else None
    else:
        raise ToolFailure('missing_customer', 'Give a customer_id or a lead_id.')
    profile = staff_profile(context.business, context.scope, customer) if customer else None
    if profile is None:
        raise ToolFailure('not_found', 'That customer does not exist or you cannot see them.')
    return {'summary': f"Customer profile: {profile['name']}.", 'data': profile, 'lead': None}


FOLLOW_UP_REASONS = {
    'open_enquiry': 'Open enquiry with no follow-up planned',
    'open_deal': 'Open deal with no follow-up planned',
    'awaiting_confirmation': 'Table or appointment request not confirmed yet',
    'quiet_deal': 'Open deal and no contact for a while',
}


def list_customers_needing_follow_up(context, args):
    """Customers (that this person may see) with something open and nothing
    planned. Every row says whether the customer may be contacted, so the
    agent recommends an internal task, never a marketing message without
    consent. Read-only: it creates nothing and contacts no one."""
    from datetime import timedelta

    from django.db.models import Exists, OuterRef
    from django.utils import timezone

    from ..customers.privacy import may_contact
    from ..models import Deal, FollowUp

    quiet_days = args.get('quiet_days', 14)
    now = timezone.now()
    records = context.scope.records_q()
    open_follow_up = FollowUp.objects.filter(customer=OuterRef('pk'), status='OPEN')
    customers = (_visible(context).filter(status='ACTIVE').annotate(planned=Exists(open_follow_up))
                 .order_by('-last_seen_at'))
    rows = []
    for c in customers[:300]:
        leads = CapturedLead.objects.filter(records, customer=c).exclude(status__in=('WON', 'LOST'))
        deals = Deal.objects.filter(records, customer=c, status='OPEN')
        reasons = []
        if not c.planned:
            if leads.exists() and not FollowUp.objects.filter(lead__in=leads, status='OPEN').exists():
                reasons.append('open_enquiry')
            if deals.exists() and not FollowUp.objects.filter(deal__in=deals, status='OPEN').exists():
                reasons.append('open_deal')
        if any((l.details or {}).get('reservation') and not (l.details or {}).get('reservation', {}).get('confirmed')
               for l in leads.only('details')):
            reasons.append('awaiting_confirmation')
        if deals.exists() and c.last_seen_at < now - timedelta(days=quiet_days):
            reasons.append('quiet_deal')
        if not reasons:
            continue
        service = may_contact(c, 'ANY', 'SERVICE')
        marketing = may_contact(c, 'ANY', 'MARKETING')
        lead = leads.order_by('-created_at').first()
        rows.append({
            'customer_id': c.pk, 'name': c.display_name or f'Customer {c.pk}',
            'reasons': [FOLLOW_UP_REASONS[r] for r in reasons], 'reason_codes': reasons,
            'lead_id': lead.pk if lead else None,
            'deal_id': deals.order_by('-updated_at').values_list('pk', flat=True).first(),
            'last_seen': c.last_seen_at.date().isoformat(), 'preferred_channel': c.preferred_channel,
            'may_contact_for_service': service, 'may_contact_for_marketing': marketing,
            'suggested_action': ('Plan a follow-up task for the team about the open request.' if service else
                                 'The customer has withdrawn consent to be contacted: review internally only.'),
        })
        if len(rows) >= args.get('limit', 10):
            break
    return {'summary': f'{len(rows)} customer{"s" if len(rows) != 1 else ""} need{"s" if len(rows) == 1 else ""} '
                       'follow-up.',
            'data': {'customers': rows, 'quiet_days': quiet_days, 'as_of': now.isoformat(),
                     'limitations': 'Only customers you can see; at most the 300 most recently active are checked. '
                                    'Marketing messages need the customer\'s consent; nothing here contacts anyone.'},
            'lead': None}


_LIMIT = {'type': 'integer', 'min': 1, 'max': MAX_LIST, 'description': 'How many to list (default 10).'}
_ID = {'type': 'integer', 'min': 1, 'max': 2**31}

register(ToolSpec(
    'find_customers', 'Find customers', 'Find customer profiles you can see by part of a name, email or phone number.',
    'Customers', {'query': {'type': 'string', 'max_length': 100, 'description': 'Name, email or phone (part).'},
                  'limit': _LIMIT}, ('query',), 'LOW', find_customers, 'Matching customers.', roles=('STAFF',),
    idempotency='none'))
register(ToolSpec(
    'get_customer_profile', 'Customer profile', 'One customer as you may see them: contact details (with whether '
    'verified), what is known about them labelled confirmed / said in chat / stated / inferred (inferred is a guess), '
    'whether they may be contacted for marketing or service, enquiries, deals, open follow-ups and internal notes.',
    'Customers', {'customer_id': {**_ID, 'description': 'Customer id.'},
                  'lead_id': {**_ID, 'description': 'Or a lead id, to look up its customer.'}}, (), 'LOW',
    get_customer_profile, 'The customer profile with trust labels.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'list_customers_needing_follow_up', 'Customers needing follow-up', 'Customers with an open enquiry, deal or '
    'unconfirmed request and no follow-up planned, or an open deal gone quiet - each with whether they may be '
    'contacted for service or marketing.', 'Customers',
    {'quiet_days': {'type': 'integer', 'min': 1, 'max': 365, 'description': 'Days without contact that count as '
                    'quiet (default 14).'}, 'limit': _LIMIT}, (), 'LOW', list_customers_needing_follow_up,
    'Customers to follow up, with reasons and consent.', roles=('STAFF',), idempotency='none'))
