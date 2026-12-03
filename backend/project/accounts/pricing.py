"""
The single source of truth for what LeadGenius charges and what a trial
covers. Every other piece of billing code - the checkout session, the
pricing cards, the business/bot creation gates, the trial conversation cap -
reads from this module rather than hardcoding its own copy of a number, so
changing a price or an allowance is a one-line edit here instead of a hunt
through views and templates.

price_per_extra_location_cents is only explicitly specified by the product
owner for Growth ($20/location, matching the worked example: 3 locations
$129, 4 -> $149 ... 7 -> $209). Starter and Scale default to that same $20
rather than an invented different number - easy to change to whatever's
actually intended, it's one field per tier.
"""
from rest_framework.exceptions import APIException
from rest_framework import status as http_status

PRICING_TIERS = [
    {
        'id': 'starter', 'label': 'Starter', 'icon': 'fas fa-bolt', 'popular': False,
        'min_locations': 1, 'max_locations': 2,
        'base_price_cents': 4900, 'price_per_extra_location_cents': 2000,
        'ai_conversations_max': 750, 'team_seats_min': 1, 'team_seats_max': 2,
        'features': [
            'AI website receptionist', 'Website knowledge auto-crawl', 'Lead capture',
            'Lead pipeline', 'Customer notifications', 'Basic analytics', 'Standard support',
        ],
        'includes_label': None,
    },
    {
        'id': 'growth', 'label': 'Growth', 'icon': 'fas fa-star', 'popular': True,
        'min_locations': 3, 'max_locations': 7,
        'base_price_cents': 12900, 'price_per_extra_location_cents': 2000,
        'ai_conversations_max': 3000, 'team_seats_min': 3, 'team_seats_max': 10,
        'features': [
            'More locations', 'Higher AI usage', 'Priority notifications',
            'Advanced analytics', 'Team management', 'Priority support',
        ],
        'includes_label': 'Everything in Starter, plus',
    },
    {
        'id': 'scale', 'label': 'Scale', 'icon': 'fas fa-gem', 'popular': False,
        'min_locations': 8, 'max_locations': 20,
        'base_price_cents': 29900, 'price_per_extra_location_cents': 2000,
        'ai_conversations_max': 10000, 'team_seats_min': 10, 'team_seats_max': 30,
        'features': [
            'Large multi-location management', 'Advanced analytics', 'ROI reporting',
            'Higher usage limits', 'More team seats', 'Priority support',
        ],
        'includes_label': 'Everything in Growth, plus',
    },
]

# The 28-day free trial is a separate state, not a fourth paid plan - one
# business, one chatbot, and a capped number of AI conversations so it
# can't be used as free unlimited AI traffic. The conversation cap is a
# starting point (see product notes), not a cost-modeled final number -
# tune this constant after watching real trial usage/AI cost.
TRIAL_MAX_LOCATIONS = 1
TRIAL_MAX_BOTS = 1
TRIAL_MAX_CONVERSATIONS = 300

# First location count with no self-serve tier - "Contact Sales" territory.
ENTERPRISE_MIN_LOCATIONS = 21

# Flip once GST registration/treatment is actually decided (accountant/
# lawyer call, not an engineering one) - switches displayed and charged
# prices to GST-inclusive without needing to touch checkout or the cards.
TAX_INCLUSIVE = False
GST_RATE = 0.10


def _tier_by_id(tier_id):
    return next((t for t in PRICING_TIERS if t['id'] == tier_id), None)


def ai_conversations_max_for(tier_id):
    """The paid tier's monthly AI-conversation allowance, or None for an
    unknown tier id (Enterprise has no fixed cap - custom by definition)."""
    tier = _tier_by_id(tier_id)
    return tier['ai_conversations_max'] if tier else None


def team_seats_max_for(tier_id):
    """The paid tier's team-seat allowance (owner included), or None for
    an unknown tier id."""
    tier = _tier_by_id(tier_id)
    return tier['team_seats_max'] if tier else None


def tier_for_location_count(count):
    """The tier a given location count falls into, or None once it's past
    the last self-serve tier's max (the Enterprise/Contact Sales case)."""
    if count >= ENTERPRISE_MIN_LOCATIONS:
        return None
    for tier in PRICING_TIERS:
        if count <= tier['max_locations']:
            return tier
    return None


def price_cents_for(tier_id, location_count):
    tier = _tier_by_id(tier_id)
    if tier is None:
        raise ValueError(f'Unknown pricing tier: {tier_id}')
    extra = max(0, location_count - tier['min_locations'])
    cents = tier['base_price_cents'] + extra * tier['price_per_extra_location_cents']
    if TAX_INCLUSIVE:
        cents = round(cents * (1 + GST_RATE))
    return cents


def price_display(cents):
    return f'${cents / 100:,.0f}/mo' if cents % 100 == 0 else f'${cents / 100:,.2f}/mo'


def catalog_payload():
    """Full card content for the billing page (web + mobile) - features,
    location/usage/seat ranges, which tier is 'popular', and a trailing
    Enterprise entry with no price at all."""
    payload = []
    for tier in PRICING_TIERS:
        amount = price_display(price_cents_for(tier['id'], tier['min_locations']))
        payload.append({
            'id': tier['id'], 'label': tier['label'], 'icon': tier['icon'], 'popular': tier['popular'],
            # 'price' stays the combined "From $X/mo" string for anything
            # that just wants one string (mobile's simpler card); the web
            # pricing card renders 'price_prefix' and 'price_amount'
            # separately instead - "From $129/mo" as one bold line clips on
            # a narrow card, "From" as a small label above a bold "$129/mo"
            # doesn't.
            'price': f'From {amount}', 'price_prefix': 'From', 'price_amount': amount,
            'min_locations': tier['min_locations'], 'max_locations': tier['max_locations'],
            'ai_conversations_max': tier['ai_conversations_max'],
            'team_seats_min': tier['team_seats_min'], 'team_seats_max': tier['team_seats_max'],
            'features': tier['features'], 'includes_label': tier['includes_label'],
            'contact_sales': False,
        })
    payload.append({
        'id': 'enterprise', 'label': 'Enterprise', 'icon': 'fas fa-building', 'popular': False,
        'price': 'Custom', 'price_prefix': None, 'price_amount': 'Custom',
        'min_locations': ENTERPRISE_MIN_LOCATIONS, 'max_locations': None,
        'ai_conversations_max': None, 'team_seats_min': None, 'team_seats_max': None,
        'features': ['Large multi-location management', 'Custom AI usage', 'Custom team seats', 'Dedicated support'],
        'includes_label': 'Everything in Scale, plus',
        'contact_sales': True,
    })
    return payload


class LocationPriceChangeRequired(APIException):
    """
    Raised when creating a business would push a paying tenant past the
    location count their subscription is currently billed for - the
    frontend shows this as a confirmation dialog ("this moves you to N
    locations, your subscription becomes $X/mo - continue?") rather than
    the business being created and the card silently charged more.
    """
    status_code = http_status.HTTP_409_CONFLICT
    default_code = 'location_price_change_required'

    def __init__(self, tier, location_count):
        price_cents = price_cents_for(tier['id'], location_count)
        super().__init__({
            'price_change_required': True,
            'tier_id': tier['id'],
            'tier_label': tier['label'],
            'location_count': location_count,
            'price_cents': price_cents,
            'price_display': price_display(price_cents),
        })
