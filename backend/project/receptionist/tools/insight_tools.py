"""
Phase 3 staff tools (docs/AGENT_INTELLIGENCE.md). Same contract as the other
tool modules: real records only, ToolFailure instead of a pretend success,
the acting person's scope from the trusted ExecutionContext - an agent never
sees more than the person it works for could open in the app.

Customers:  find_customers, get_customer_profile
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
