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


def product_name(plan_id, location_count, interval):
    plan = pricing.plan_by_id(plan_id)
    places = f"{location_count} location{'' if location_count == 1 else 's'}"
    return f"LeadGenius {plan['label']} ({places}, {'yearly' if interval == 'year' else 'monthly'})"


def line_item(plan_id, location_count, interval):
    """The single Stripe price line for a plan, location count and interval,
    for Checkout. Prices are inline price_data computed from
    accounts/pricing.py, so no price has to be set up by hand in the Stripe
    dashboard."""
    return {
        'currency': pricing.currency(),
        'unit_amount': pricing.price_cents_for(plan_id, location_count, interval),
        'recurring': {'interval': interval},
        'product_data': {'name': product_name(plan_id, location_count, interval)},
    }


def subscription_item_price(plan_id, location_count, interval, product_id):
    """The same price for an existing subscription's item. Stripe accepts
    `product_data` only in Checkout; a subscription item's inline price
    must name an existing product (`product`), or Stripe refuses it with
    "Received unknown parameter: items[0][price_data][product_data]"."""
    price = line_item(plan_id, location_count, interval)
    price.pop('product_data')
    price['product'] = product_id
    return price


def metadata(tenant_id, plan_id, location_count, interval):
    return {'tenant_id': str(tenant_id), 'plan': plan_id, 'location_count': str(location_count), 'interval': interval}


def change_subscription(sub, plan_id, location_count, interval):
    """
    Re-prices the live Stripe subscription in place: more locations, a
    different plan, or monthly <-> yearly. Stripe prorates the difference
    for the rest of the period. The new plan is also written to the Stripe
    subscription's metadata, so the customer.subscription.updated webhook
    reports the same thing this function records.
    """
    live = stripe.Subscription.retrieve(sub.stripe_subscription_id)
    item_id = live['items']['data'][0]['id']
    # A product named for the new plan, so invoices and the customer's
    # billing page say what they now pay for.
    product = stripe.Product.create(
        name=product_name(plan_id, location_count, interval),
        metadata=metadata(sub.tenant_id, plan_id, location_count, interval),
    )
    stripe.Subscription.modify(
        sub.stripe_subscription_id,
        proration_behavior='create_prorations',
        items=[{'id': item_id, 'price_data': subscription_item_price(plan_id, location_count, interval, product['id'])}],
        metadata=metadata(sub.tenant_id, plan_id, location_count, interval),
    )
    sub.plan = plan_id
    sub.location_count = location_count
    sub.billing_interval = interval
    sub.save(update_fields=['plan', 'location_count', 'billing_interval'])


def update_subscription_price(sub, tier_id, location_count):
    """A location-count change on the same plan and interval (the owner has
    confirmed the new price; see entitlements.enforce_location_allowance)."""
    change_subscription(sub, tier_id, location_count, sub.billing_interval or 'month')


def portal_url(sub, return_url):
    """Stripe's hosted page where the owner updates their card, downloads
    invoices and sees payment history. Needs the Customer Portal saved once
    in the Stripe dashboard (Settings -> Billing -> Customer portal)."""
    session = stripe.billing_portal.Session.create(customer=sub.stripe_customer_id, return_url=return_url)
    return session.url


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
