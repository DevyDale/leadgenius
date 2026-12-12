"""
Entitlements (Milestone 6): can this business use this capability, and how
much of each limit has it used. Django is the only authority - the clients
only display what GET workspace/ reports, and every protected endpoint calls
require() (see platform/enforcement.py).

The plan comes from the existing records only: accounts.Subscription (Stripe
mirrors it) and Tenant.trial_ends_at. There is no second billing record.

Plans are tiered by features (owner decision, December 2026, replacing the
Milestone 6 rule that every paid plan had the same features):

  Starter  the AI receptionist and the essentials around it
  Growth   + the AI sales, support and follow-up agents, the business
           assistant, channels beyond the website, the sales pipeline,
           follow-ups, sales reports and more than one location
  Scale    + departments, access by location/department, several
           pipelines and outbound prospecting
  Trial    Growth's features at one location, so a new owner sees the
           full AI team before choosing
  Ended trial / cancelled   Starter's features at one location

A capability not named in GROWTH_ADDS or SCALE_ADDS is in every plan.
Nothing is deleted on a downgrade: the records stay and come back on
upgrading. Changing what a plan includes is a pricing decision: edit this
table, nowhere else (the pricing cards are generated from it).

The limits (locations, bots, AI conversations, team seats) moved here from
receptionist/views.py and accounts/views.py unchanged - same numbers from
accounts/pricing.py, same messages, same status codes.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import status as http_status
from rest_framework.exceptions import APIException, ValidationError

from accounts import pricing

from . import capabilities

# ── Plans ────────────────────────────────────────────────────────────────

PLAN_LABELS = {
    'trial': 'Free trial', 'starter': 'Starter', 'growth': 'Growth', 'scale': 'Scale', 'enterprise': 'Enterprise',
    'expired': 'Trial ended', 'inactive': 'Subscription inactive',
}
PLAN_ORDER = ('starter', 'growth', 'scale', 'enterprise')

GROWTH_ADDS = frozenset({
    'ai_sales_agent', 'ai_support_agent', 'ai_follow_up_agent', 'ai_business_assistant',
    'communication_integrations', 'deal_management', 'follow_ups', 'sales_reports', 'multiple_locations',
})
SCALE_ADDS = frozenset({
    'department_management', 'member_access_control', 'multiple_pipelines', 'outbound_prospecting',
})


def _offered():
    return {c.id for c in capabilities.all_capabilities() if c.status != 'planned'}


def plan_capabilities():
    offered = _offered()
    starter = offered - GROWTH_ADDS - SCALE_ADDS
    growth = offered - SCALE_ADDS
    return {
        'trial': growth - {'multiple_locations'},
        'starter': starter,
        'growth': growth,
        'scale': offered,
        'enterprise': offered,
        'expired': starter - {'multiple_locations'},
        'inactive': starter - {'multiple_locations'},
    }


def plan_feature_lines():
    """{plan: [feature names that plan adds over the one before]} for the
    pricing cards. Industry-only features (restaurant tools) get one line."""
    matrix = plan_capabilities()
    lines, before = {}, set()
    for plan in ('starter', 'growth', 'scale'):
        new = [c for c in capabilities.all_capabilities() if c.id in matrix[plan] - before and (not c.industries or 'general' in c.industries)]
        # The AI first, then everything else in registry order.
        new.sort(key=lambda c: 0 if c.category == 'ai' else 1)
        names = [c.name for c in new]
        if plan == 'starter':
            names.append('Restaurant tools: menu, tables, reservations and orders')
        lines[plan] = names
        before = matrix[plan]
    return lines


def plan_state(tenant):
    """trial | starter | growth | scale | enterprise | expired | inactive.

    past_due keeps the plan: Stripe is still retrying the card, so a paying
    customer is not cut off mid-cycle (the conversation allowance below
    already treated past_due this way)."""
    sub = getattr(tenant, 'subscription', None)
    if sub is not None:
        if sub.status not in ('active', 'past_due'):
            return 'inactive'
        return sub.plan if sub.plan in PLAN_LABELS else 'starter'
    return 'trial' if tenant.is_on_trial else 'expired'


def _upgrade_for(capability_id):
    plans = [p for p in PLAN_ORDER if capability_id in plan_capabilities()[p]]
    if not plans:
        return None
    labels = [PLAN_LABELS[p] for p in plans]
    names = labels[0] if len(labels) == 1 else ', '.join(labels[:-1]) + ' and ' + labels[-1]
    return {'plans': plans, 'message': f'Included in the {names} plan{"s" if len(plans) > 1 else ""}.',
            'contact_sales': plans[0] in ('scale', 'enterprise'), 'billing_page': 'billing'}


# ── Evaluation ───────────────────────────────────────────────────────────

REASONS = {
    'unknown_capability': 'That feature does not exist.',
    'not_available_yet': 'This is not available yet.',
    'not_for_industry': 'This is not part of your type of business.',
    'restricted': 'This has been restricted for your account. Please contact LeadGenius support.',
    'not_in_plan': 'Your plan does not include this.',
    'dependency': 'This needs another feature that is not available.',
}


@dataclass
class Decision:
    capability: str
    allowed: bool
    reason: str = ''
    message: str = ''
    upgrade: dict = None

    def as_dict(self):
        return {'capability': self.capability, 'entitled': self.allowed, 'reason': self.reason,
                'message': self.message, 'upgrade': self.upgrade}


class EntitlementError(APIException):
    """403 with one consistent body for every capability refusal."""
    status_code = http_status.HTTP_403_FORBIDDEN
    default_code = 'capability_unavailable'

    def __init__(self, decision):
        cap = capabilities.get(decision.capability)
        name = cap.name if cap else decision.capability
        super().__init__({'error': f'{name}: {decision.message}', 'code': 'capability_unavailable',
                          'capability': decision.capability, 'reason': decision.reason,
                          'upgrade': decision.upgrade})


@dataclass
class Evaluator:
    """Evaluates many capabilities for one business with one query each for
    the plan and the business's settings."""
    business: object
    _plan: str = None
    _settings: dict = None
    _cache: dict = field(default_factory=dict)

    @property
    def plan(self):
        if self._plan is None:
            self._plan = plan_state(self.business.tenant)
        return self._plan

    @property
    def settings(self):
        if self._settings is None:
            from ..models import BusinessCapabilitySetting
            self._settings = {s.capability: s for s in
                              BusinessCapabilitySetting.objects.filter(business_id=self.business.pk)}
        return self._settings

    def evaluate(self, capability_id, _seen=()):
        if capability_id in self._cache:
            return self._cache[capability_id]
        cap = capabilities.get(capability_id)
        decision = self._decide(cap, capability_id, _seen)
        self._cache[capability_id] = decision
        return decision

    def _refuse(self, capability_id, reason, upgrade=None, message=''):
        return Decision(capability_id, False, reason, message or REASONS[reason], upgrade)

    def _decide(self, cap, capability_id, seen):
        if cap is None:
            return self._refuse(capability_id, 'unknown_capability')
        if cap.status == 'planned':
            return self._refuse(cap.id, 'not_available_yet', message=cap.note or REASONS['not_available_yet'])
        industry = getattr(self.business, 'industry', '') or 'general'
        if cap.industries and industry not in cap.industries:
            return self._refuse(cap.id, 'not_for_industry')
        setting = self.settings.get(cap.id)
        if setting is not None and setting.restricted:
            return self._refuse(cap.id, 'restricted', message=setting.restriction_reason or REASONS['restricted'])
        if cap.id not in plan_capabilities().get(self.plan, set()):
            return self._refuse(cap.id, 'not_in_plan', upgrade=_upgrade_for(cap.id))
        for dep in cap.depends_on:
            if dep in seen:
                continue
            if not self.evaluate(dep, seen + (cap.id,)).allowed:
                dep_cap = capabilities.get(dep)
                return self._refuse(cap.id, 'dependency',
                                    message=f'Needs {dep_cap.name if dep_cap else dep}, which is not available.')
        return Decision(cap.id, True)

    def allowed(self, capability_id):
        return self.evaluate(capability_id).allowed

    def active(self, capability_id):
        """Entitled AND switched on by the business, using each feature's own switch."""
        if not self.allowed(capability_id):
            return False
        if capability_id == 'ai_actions':
            return bool(self.business.ai_actions_enabled)
        agent = AGENT_FOR_CAPABILITY.get(capability_id)
        if agent:
            from ..agents import config as agent_config
            effective = agent_config.effective(self.business, agent)
            return bool(effective and effective.base_enabled)
        cap = capabilities.get(capability_id)
        setting = self.settings.get(capability_id)
        if cap.business_can_disable and setting is not None:
            return setting.enabled
        return True

    def require(self, capability_id):
        decision = self.evaluate(capability_id)
        if not decision.allowed:
            raise EntitlementError(decision)
        return decision


def evaluator_for(business):
    """One Evaluator per Business instance (per request), so repeated checks
    don't repeat queries. agents.config.invalidate() clears it."""
    evaluator = getattr(business, '_evaluator', None)
    if evaluator is None:
        evaluator = Evaluator(business)
        business._evaluator = evaluator
    return evaluator


def evaluate(business, capability_id):
    return evaluator_for(business).evaluate(capability_id)


def allowed(business, capability_id):
    return evaluator_for(business).allowed(capability_id)


def require(business, capability_id):
    return evaluator_for(business).require(capability_id)


# Agents and the capability that entitles each (receptionist/agents/definitions.py).
CAPABILITY_FOR_AGENT = {
    'receptionist': 'ai_receptionist', 'sales': 'ai_sales_agent', 'support': 'ai_support_agent',
    'follow_up': 'ai_follow_up_agent', 'assistant': 'ai_business_assistant',
}
AGENT_FOR_CAPABILITY = {v: k for k, v in CAPABILITY_FOR_AGENT.items()}


# ── Outbound prospecting (account-level product) ────────────────────────

OUTBOUND_OFF_MESSAGE = ('Outbound prospecting is switched off for this account. The owner or an admin can turn it '
                        'on for a business in Settings.')
OUTBOUND_NOT_IN_PLAN_MESSAGE = 'Outbound prospecting is not included in this account\'s plan.'


def outbound_error(tenant):
    """Why outbound sending is refused for this account, or None.

    Leads, campaigns, interactions and meetings belong to the account, not to
    one business, while the outbound_prospecting switch is per business. The
    account may send when the plan includes outbound and at least one of its
    businesses has it allowed and switched on. An account with no business yet
    falls back to the plan alone, so an outbound-only account keeps working.
    Server-side only: the navigation hiding the pages is not the control."""
    if tenant is None:
        return OUTBOUND_OFF_MESSAGE
    if 'outbound_prospecting' not in plan_capabilities().get(plan_state(tenant), set()):
        return OUTBOUND_NOT_IN_PLAN_MESSAGE
    from ..models import Business
    businesses = list(Business.objects.filter(tenant=tenant).select_related('tenant'))
    if not businesses:
        return None
    if any(evaluator_for(b).active('outbound_prospecting') for b in businesses):
        return None
    return OUTBOUND_OFF_MESSAGE


def require_outbound(tenant):
    """Raises a 403 with code outbound_disabled when outbound_error(tenant) refuses."""
    message = outbound_error(tenant)
    if message:
        raise OutboundDisabled(message)


class OutboundDisabled(APIException):
    status_code = 403
    default_code = 'outbound_disabled'

    def __init__(self, message):
        super().__init__({'detail': message, 'code': 'outbound_disabled', 'capability': 'outbound_prospecting'})


# ── Limits (moved unchanged from the views) ──────────────────────────────

def billable_locations(tenant):
    """What billing counts: active branches across the account, at least one
    per Business (a business with no premises still counts once). Before
    Milestone 6 no business had branches, so this equals the old count."""
    from ..models import Business
    per_business = (Business.objects.filter(tenant=tenant)
                    .annotate(n=Count('locations', filter=Q(locations__status='ACTIVE'))).values_list('n', flat=True))
    return sum(max(1, n) for n in per_business)


def enforce_location_allowance(tenant, new_count, confirmed):
    """Adding a Business or a branch that raises the billed location count.
    Free trial: capped at pricing.TRIAL_MAX_LOCATIONS. Paying tenants: past the
    billed count -> 409 with the new tier/price quote, and on confirmation the
    live Stripe subscription is updated first. Messages unchanged from M5."""
    import logging

    from accounts import billing as account_billing

    logger = logging.getLogger('receptionist.views')
    sub = getattr(tenant, 'subscription', None)
    if sub and sub.status == 'active':
        tier = pricing.plan_by_id(sub.plan)
        if tier is None:   # Enterprise: set up by hand, no self-serve location changes
            raise ValidationError({'contact_sales_required': True,
                                   'detail': 'Contact LeadGenius to add locations to your plan.'})
        if new_count > tier['max_locations']:
            bigger = pricing.smallest_plan_for_locations(new_count)
            if bigger is None:
                raise ValidationError({
                    'contact_sales_required': True,
                    'detail': f'Managing more than {tier["max_locations"]} locations? Contact sales to set up your plan.',
                })
            raise ValidationError({
                'upgrade_required': True, 'plan': bigger['id'],
                'detail': (f'Your {tier["label"]} plan covers {tier["max_locations"]} location'
                           f'{"" if tier["max_locations"] == 1 else "s"}. Upgrade to {bigger["label"]} for up to '
                           f'{bigger["max_locations"]}.'),
            })
        if new_count > sub.location_count and not confirmed:
            raise pricing.LocationPriceChangeRequired(tier, new_count, sub.billing_interval)
        # Milestone 6.1: Stripe is only ever asked to RAISE the billed count.
        # Below the billed count (e.g. after locations were made inactive) the
        # slot is already paid for, so nothing is charged and - crucially - no
        # lower count is pushed to Stripe, which would create an immediate
        # prorated credit. Lowering the billed count is an administrative
        # change (docs/PLATFORM.md, "Location billing").
        if confirmed and new_count > sub.location_count:
            try:
                account_billing.update_subscription_price(sub, tier['id'], new_count)
            except Exception:
                logger.exception('Could not update Stripe subscription %s to %s locations', sub.stripe_subscription_id,
                                 new_count)
                raise ValidationError({
                    'detail': 'Could not update your subscription right now. Please try again in a moment.',
                })
    elif tenant.is_on_trial:
        if new_count > pricing.TRIAL_MAX_LOCATIONS:
            raise ValidationError({
                'upgrade_required': True,
                'detail': f'Your free trial covers {pricing.TRIAL_MAX_LOCATIONS} business. Choose a plan to add more.',
            })
    else:
        raise ValidationError({
            'upgrade_required': True,
            'detail': 'Your free trial has ended. Choose a plan to continue.',
        })


def enforce_bot_allowance(business):
    if business.tenant.is_on_trial and business.personas.count() >= pricing.TRIAL_MAX_BOTS:
        raise ValidationError({
            'upgrade_required': True,
            'detail': f'Your free trial covers {pricing.TRIAL_MAX_BOTS} chatbot per business. Choose a plan to add more.',
        })


TRIAL_LIMIT_MESSAGE = ('This business has reached its free trial conversation limit. The owner needs to choose a '
                       'plan to continue.')
UNPAID_LIMIT_MESSAGE = ('This account has no active plan and has used the {cap} AI conversations included without '
                        'one. The owner needs to choose a plan to continue.')


def conversation_limit_error(business):
    """The message refusing a NEW conversation, or None (replies in an existing
    conversation are never refused). No new prices or allowances: every case
    uses a number already in accounts/pricing.py.

      active subscription        -> the plan's monthly allowance (rolling 30 days)
      past_due subscription      -> the same plan allowance: Stripe is still
                                    retrying, so a failed card doesn't cut a
                                    paying customer off mid-cycle
      on trial                   -> TRIAL_MAX_CONVERSATIONS in total
      trial ended, no trial date,
      or subscription cancelled  -> the same TRIAL_MAX_CONVERSATIONS in total
                                    (Milestone 6.1: before this, these accounts
                                    had no cap at all)

    Counting all conversations ever (not per month) for unpaid accounts means
    no account gains a free monthly allowance by letting a trial lapse."""
    from ..models import ChatConversation
    tenant = business.tenant
    sub = getattr(tenant, 'subscription', None)
    if sub is not None and sub.status in ('active', 'past_due'):
        cap = pricing.ai_conversations_max_for(sub.plan)
        if cap is not None:
            used = ChatConversation.objects.filter(business__tenant=tenant,
                                                   created_at__gte=timezone.now() - timedelta(days=30)).count()
            if used >= cap:
                return (f"This account has reached its {sub.get_plan_display()} plan's AI conversation limit for this "
                        f"billing cycle ({cap}/month). Upgrade for a higher limit, or wait for the next cycle.")
        return None
    cap = pricing.TRIAL_MAX_CONVERSATIONS
    used = ChatConversation.objects.filter(business__tenant=tenant).count()
    if used < cap:
        return None
    return TRIAL_LIMIT_MESSAGE if tenant.is_on_trial else UNPAID_LIMIT_MESSAGE.format(cap=cap)


def seats_used(tenant):
    from accounts.models import TenantInvite, TenantMembership
    member_user_ids = set(TenantMembership.objects.filter(tenant=tenant, is_active=True).values_list('user_id', flat=True))
    member_user_ids.add(tenant.owner_id)
    return len(member_user_ids) + TenantInvite.objects.filter(tenant=tenant, status='PENDING').count()


def seat_cap(tenant):
    """Team seats allowed (owner included), or None for no fixed cap."""
    sub = getattr(tenant, 'subscription', None)
    if sub and sub.status in ('active', 'past_due'):
        return pricing.team_seats_max_for(sub.plan)
    return pricing.TRIAL_MAX_SEATS


def seat_limit_error(tenant):
    cap = seat_cap(tenant)
    if cap is None or seats_used(tenant) < cap:
        return None
    sub = getattr(tenant, 'subscription', None)
    if sub and sub.status in ('active', 'past_due'):
        return (f"Your {sub.get_plan_display()} plan includes up to {cap} team seats, which you've reached. "
                "Upgrade your plan to invite more teammates.")
    return (f"Without a paid plan an account can have up to {cap} team seats, which you've reached. "
            "Choose a plan to invite more teammates.")


def limits_summary(business):
    """Used / allowed for the workspace screen (None = no fixed cap)."""
    from ..models import ChatConversation
    tenant = business.tenant
    plan = plan_state(tenant)
    sub = getattr(tenant, 'subscription', None)
    active = sub is not None and sub.status == 'active'
    # Mirrors conversation_limit_error: paid or past_due -> plan allowance per
    # 30 days; anything unpaid -> the trial allowance in total.
    paying = sub is not None and sub.status in ('active', 'past_due')
    if not paying:
        conversations = {'used': ChatConversation.objects.filter(business__tenant=tenant).count(),
                         'max': pricing.TRIAL_MAX_CONVERSATIONS,
                         'period': 'trial' if plan == 'trial' else 'without a plan'}
    else:
        cap = pricing.ai_conversations_max_for(sub.plan)
        conversations = {'used': ChatConversation.objects.filter(
            business__tenant=tenant, created_at__gte=timezone.now() - timedelta(days=30)).count(),
            'max': cap, 'period': '30 days'}
    return {
        'locations': {'used': billable_locations(tenant),
                      'max': pricing.max_locations_for(sub.plan) if active else pricing.TRIAL_MAX_LOCATIONS,
                      'paid_for': sub.location_count if active else None,
                      'billed': active},
        'bots_per_business': {'used': business.personas.count(),
                              'max': pricing.TRIAL_MAX_BOTS if plan == 'trial' else None},
        'ai_conversations': conversations,
        'team_seats': {'used': seats_used(tenant), 'max': seat_cap(tenant)},
    }
