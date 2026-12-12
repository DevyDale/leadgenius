"""
The single source of truth for what LeadGenius charges and what a trial
covers. Every other piece of billing code - checkout, plan changes, the
pricing cards, the location and seat gates, the trial conversation cap -
reads from this module, so changing a price or an allowance is an edit here.

Plans are chosen by FEATURES (owner decision, December 2026): Starter is the
AI receptionist, Growth adds the full AI team, channels and the sales
pipeline, Scale adds organisation tools and outbound. What each plan unlocks
is the plan -> capability table in receptionist/platform/entitlements.py;
the feature lines on the pricing cards are generated from that table, so a
card can never promise something the server does not grant.

Every plan includes one location. More locations are an add-on, up to the
plan's maximum. Yearly billing costs ten months (two months free).

Prices are kept per currency. Australia (AUD) is the launch market; adding
another market is one more entry in each plan's `prices` and
`extra_location` - nothing else changes. Amounts are in cents and exclude
GST (TAX_INCLUSIVE below).
"""
from django.conf import settings
from rest_framework import status as http_status
from rest_framework.exceptions import APIException

INTERVALS = ('month', 'year')
YEARLY_MONTHS_CHARGED = 10          # pay 10 months, get 12

CURRENCY_SYMBOLS = {'aud': 'A$', 'usd': 'US$'}

PLANS = [
    {
        'id': 'starter', 'label': 'Starter', 'icon': 'fas fa-bolt', 'popular': False,
        'tagline': 'Your AI receptionist, answering customers day and night.',
        'prices': {'aud': 4900}, 'extra_location': {'aud': 2000},
        'max_locations': 1, 'ai_conversations_max': 750, 'team_seats_max': 2,
    },
    {
        'id': 'growth', 'label': 'Growth', 'icon': 'fas fa-star', 'popular': True,
        'tagline': 'A full AI team on every channel, and a sales pipeline.',
        'prices': {'aud': 14900}, 'extra_location': {'aud': 2000},
        'max_locations': 7, 'ai_conversations_max': 3000, 'team_seats_max': 10,
    },
    {
        'id': 'scale', 'label': 'Scale', 'icon': 'fas fa-gem', 'popular': False,
        'tagline': 'Many locations, departments and outbound sales.',
        'prices': {'aud': 34900}, 'extra_location': {'aud': 2000},
        'max_locations': 20, 'ai_conversations_max': 10000, 'team_seats_max': 30,
    },
]
PLAN_IDS = tuple(p['id'] for p in PLANS)

# The 28-day free trial is a state, not a fourth paid plan: Growth's
# features at one location, a capped number of AI conversations (so it is not
# free unlimited AI traffic) and a small team.
TRIAL_MAX_LOCATIONS = 1
TRIAL_MAX_BOTS = 1
TRIAL_MAX_CONVERSATIONS = 300
TRIAL_MAX_SEATS = 3

# First location count with no self-serve plan: Enterprise / contact sales.
ENTERPRISE_MIN_LOCATIONS = 21

# Flip once GST treatment is decided (an accountant's call): switches the
# displayed and charged prices to GST-inclusive in one place.
TAX_INCLUSIVE = False
GST_RATE = 0.10


def currency():
    code = (getattr(settings, 'STRIPE_CURRENCY', None) or 'aud').lower()
    return code if code in PLANS[0]['prices'] else 'aud'


def symbol(code=None):
    code = code or currency()
    return CURRENCY_SYMBOLS.get(code, code.upper() + ' ')


def plan_by_id(plan_id):
    return next((p for p in PLANS if p['id'] == plan_id), None)


# Old name, kept for callers that only need the dict.
_tier_by_id = plan_by_id


def ai_conversations_max_for(plan_id):
    """The plan's monthly AI-conversation allowance, or None (Enterprise and
    unknown ids have no fixed cap)."""
    plan = plan_by_id(plan_id)
    return plan['ai_conversations_max'] if plan else None


def team_seats_max_for(plan_id):
    plan = plan_by_id(plan_id)
    return plan['team_seats_max'] if plan else None


def max_locations_for(plan_id):
    plan = plan_by_id(plan_id)
    return plan['max_locations'] if plan else None


def smallest_plan_for_locations(count):
    """The cheapest self-serve plan that can hold `count` locations, or None
    past the last one (contact sales)."""
    return next((p for p in PLANS if count <= p['max_locations']), None)


def price_cents_for(plan_id, location_count=1, interval='month'):
    plan = plan_by_id(plan_id)
    if plan is None:
        raise ValueError(f'Unknown plan: {plan_id}')
    if interval not in INTERVALS:
        raise ValueError(f'Unknown billing interval: {interval}')
    code = currency()
    extra = max(0, int(location_count) - 1)
    monthly = plan['prices'][code] + extra * plan['extra_location'][code]
    cents = monthly * (YEARLY_MONTHS_CHARGED if interval == 'year' else 1)
    if TAX_INCLUSIVE:
        cents = round(cents * (1 + GST_RATE))
    return cents


def money(cents):
    amount = f'{cents / 100:,.0f}' if cents % 100 == 0 else f'{cents / 100:,.2f}'
    return f'{symbol()}{amount}'


def price_display(cents, interval='month'):
    return money(cents) + ('/yr' if interval == 'year' else '/mo')


def quote(plan_id, location_count=1, interval='month'):
    """Everything a checkout or plan-change screen shows for one choice."""
    plan = plan_by_id(plan_id)
    cents = price_cents_for(plan_id, location_count, interval)
    monthly_cents = price_cents_for(plan_id, location_count, 'month')
    return {
        'plan': plan_id, 'plan_label': plan['label'],
        # old keys, still read by older app builds
        'tier_id': plan_id, 'tier_label': plan['label'],
        'location_count': location_count, 'interval': interval, 'currency': currency(),
        'price_cents': cents, 'price_display': price_display(cents, interval),
        'monthly_equivalent_display': money(round(cents / 12)) + '/mo' if interval == 'year' else None,
        'yearly_saving_display': money(monthly_cents * 12 - cents) if interval == 'year' else None,
        'ai_conversations_max': plan['ai_conversations_max'],
        'team_seats_max': plan['team_seats_max'],
        'max_locations': plan['max_locations'],
    }


def catalog_payload():
    """The pricing cards (web and mobile): price, allowances, and the feature
    lines that plan adds over the one before - generated from the server's
    plan -> capability table, never typed by hand."""
    from receptionist.platform import entitlements
    added = entitlements.plan_feature_lines()
    code = currency()
    payload = []
    for i, plan in enumerate(PLANS):
        month = price_cents_for(plan['id'], 1, 'month')
        year = price_cents_for(plan['id'], 1, 'year')
        amount = price_display(month)
        payload.append({
            'id': plan['id'], 'label': plan['label'], 'icon': plan['icon'], 'popular': plan['popular'],
            'tagline': plan['tagline'], 'currency': code,
            'price': amount, 'price_prefix': None, 'price_amount': amount,
            'price_month_cents': month, 'price_year_cents': year,
            'price_month_display': amount, 'price_year_display': price_display(year, 'year'),
            'price_year_monthly_display': money(round(year / 12)) + '/mo',
            'extra_location_display': money(plan['extra_location'][code]) + '/mo' if plan['max_locations'] > 1 else None,
            'min_locations': 1, 'max_locations': plan['max_locations'],
            'ai_conversations_max': plan['ai_conversations_max'],
            'team_seats_min': 1, 'team_seats_max': plan['team_seats_max'],
            'features': added.get(plan['id'], []),
            'includes_label': f'Everything in {PLANS[i - 1]["label"]}, plus' if i else None,
            'contact_sales': False,
        })
    payload.append({
        'id': 'enterprise', 'label': 'Enterprise', 'icon': 'fas fa-building', 'popular': False,
        'tagline': 'More than 20 locations, custom limits and a dedicated contact.', 'currency': code,
        'price': 'Custom', 'price_prefix': None, 'price_amount': 'Custom',
        'price_month_cents': None, 'price_year_cents': None,
        'price_month_display': 'Custom', 'price_year_display': 'Custom', 'price_year_monthly_display': None,
        'extra_location_display': None,
        'min_locations': ENTERPRISE_MIN_LOCATIONS, 'max_locations': None,
        'ai_conversations_max': None, 'team_seats_min': None, 'team_seats_max': None,
        'features': ['Custom AI usage', 'Custom team seats', 'Dedicated support contact'],
        'includes_label': 'Everything in Scale, plus',
        'contact_sales': True,
    })
    return payload


class LocationPriceChangeRequired(APIException):
    """
    Adding a location past the count a paying account is billed for: the
    client shows the new price and asks before anything is charged.
    """
    status_code = http_status.HTTP_409_CONFLICT
    default_code = 'location_price_change_required'

    def __init__(self, plan, location_count, interval='month'):
        q = quote(plan['id'], location_count, interval)
        super().__init__({'price_change_required': True, **{k: q[k] for k in (
            'tier_id', 'tier_label', 'location_count', 'interval', 'price_cents', 'price_display')}})
