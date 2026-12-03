"""
The Stripe boundary for subscription changes made *after* the initial
checkout (adding locations, cancelling). Nothing here decides local
Subscription state on its own - every call updates Stripe first and either
mirrors the immediate Stripe response (for the fields Stripe returns
synchronously) or waits for the corresponding webhook event to actually
flip `status`, keeping Stripe as the single authority end to end rather
than our database ever guessing what happened.
"""
import stripe
from django.conf import settings

from . import pricing


def update_subscription_price(sub, tier_id, location_count):
    """
    Called once the owner has confirmed a location-count price change
    (see receptionist.views.BusinessViewSet.perform_create). Updates the
    live Stripe subscription's single price line item in place, prorating
    the difference for the rest of the current billing period.
    """
    price_cents = pricing.price_cents_for(tier_id, location_count)
    tier = next(t for t in pricing.PRICING_TIERS if t['id'] == tier_id)
    live = stripe.Subscription.retrieve(sub.stripe_subscription_id)
    item_id = live['items']['data'][0]['id']
    stripe.Subscription.modify(
        sub.stripe_subscription_id,
        proration_behavior='create_prorations',
        items=[{
            'id': item_id,
            'price_data': {
                'currency': settings.STRIPE_CURRENCY,
                'unit_amount': price_cents,
                'recurring': {'interval': 'month'},
                'product_data': {'name': f"LeadGenius {tier['label']} ({location_count} locations)"},
            },
        }],
    )
    sub.plan = tier_id
    sub.location_count = location_count
    sub.save(update_fields=['plan', 'location_count'])


def cancel_subscription(sub):
    """
    Cancels at the end of the current paid period rather than an instant
    hard-cut, matching "you can cancel any time before your next billing
    date" - the account keeps access through what's already been paid for.
    Local `status` isn't set here; it follows once Stripe's
    customer.subscription.updated/deleted webhook actually fires, same as
    every other subscription-state change.
    """
    stripe.Subscription.modify(sub.stripe_subscription_id, cancel_at_period_end=True)


def resume_subscription(sub):
    """
    Undoes a scheduled cancel_at_period_end=True before it takes effect -
    the subscription just keeps renewing as normal. Same as cancel_subscription,
    local state follows the webhook rather than being set here directly.
    """
    stripe.Subscription.modify(sub.stripe_subscription_id, cancel_at_period_end=False)
