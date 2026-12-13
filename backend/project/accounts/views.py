import logging
import pyotp
from datetime import timedelta, datetime, timezone as dt_timezone

logger = logging.getLogger(__name__)
from django.contrib.auth import login as django_login
from django.contrib.sessions.models import Session
from django.db.models import ProtectedError
from django.utils import timezone

TRIAL_PERIOD_DAYS = 28
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import UserTOTP, IntegrationConfig, AccountDeletionRequest, DeviceToken
from .serializers import TOTPSetupSerializer, TOTPVerifySerializer, SessionSerializer, IntegrationConfigSerializer, AccountDeletionRequestSerializer

# 2FA: Setup TOTP
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def setup_2fa(request):
    user = request.user
    secret = pyotp.random_base32()
    totp, _ = UserTOTP.objects.get_or_create(user=user)
    if totp.enabled:
        return Response({"error": "Two-factor authentication is already enabled."}, status=400)
    totp.secret = secret
    totp.enabled = False
    totp.save()
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="LeadGenius")
    return Response(TOTPSetupSerializer({'secret': secret, 'uri': uri}).data)

# 2FA: Enable/verify
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def verify_2fa(request):
    user = request.user
    try:
        totp = user.totp
    except UserTOTP.DoesNotExist:
        return Response({"error": "2FA not initialized."}, status=400)
    token = request.data.get('token')
    if not token:
        return Response({"error": "Token required."}, status=400)
    if pyotp.TOTP(totp.secret).verify(token):
        totp.enabled = True
        totp.save()
        return Response({"detail": "2FA enabled."})
    return Response({"error": "Invalid token."}, status=400)

# 2FA: Disable
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def disable_2fa(request):
    user = request.user
    try:
        totp = user.totp
        totp.enabled = False
        totp.save()
        return Response({"detail": "2FA disabled."})
    except UserTOTP.DoesNotExist:
        return Response({"error": "2FA not enabled."}, status=400)

# 2FA: Current status (setup_2fa always issues a fresh secret, so the
# Settings page needs a separate read-only check to know whether 2FA is
# already on before offering to set it up again).
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_2fa_status(request):
    try:
        enabled = request.user.totp.enabled
    except UserTOTP.DoesNotExist:
        enabled = False
    return Response({"enabled": enabled})

# List active sessions
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_sessions(request):
    user = request.user
    sessions = [{'session_key': f'device:{t.pk}', 'user_agent': t.user_agent or 'API device', 'ip': t.ip or '', 'last_activity': t.last_activity, 'is_current': isinstance(request.auth, DeviceToken) and request.auth.pk == t.pk}
                for t in DeviceToken.objects.filter(user=user).order_by('-last_activity')]
    from rest_framework.authtoken.models import Token as LegacyToken
    legacy = LegacyToken.objects.filter(user=user).first()
    if legacy:
        sessions.append({'session_key': 'legacy', 'user_agent': 'Earlier API login (shared across older devices)', 'ip': '', 'last_activity': legacy.created})
    for s in Session.objects.filter(expire_date__gte=timezone.now()):
        data = s.get_decoded()
        if data.get('_auth_user_id') == str(user.id):
            sessions.append({
                'session_key': s.session_key,
                'user_agent': s.get_decoded().get('user_agent', ''),
                'ip': s.get_decoded().get('ip', ''),
                'last_activity': s.expire_date
            })
    return Response(SessionSerializer(sessions, many=True).data)

# Revoke session
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def revoke_session(request):
    key = str(request.data.get('session_key') or '')
    if key.startswith('device:'):
        identifier = key.removeprefix('device:')
        if not identifier.isdigit():
            return Response({"error": "Session not found."}, status=404)
        count, _ = DeviceToken.objects.filter(pk=int(identifier), user=request.user).delete()
        return Response({"detail": "Session revoked."} if count else {"error": "Session not found."}, status=200 if count else 404)
    if key == 'legacy':
        Token.objects.filter(user=request.user).delete()
        return Response({"detail": "Earlier API sessions revoked."})
    try:
        session = Session.objects.get(session_key=key)
        if session.get_decoded().get("_auth_user_id") != str(request.user.id):
            return Response({"error": "Session not found."}, status=404)
        session.delete()
        return Response({"detail": "Session revoked."})
    except Session.DoesNotExist:
        return Response({"error": "Session not found."}, status=404)

# Integrations CRUD
from rest_framework import viewsets
class IntegrationConfigViewSet(viewsets.ModelViewSet):
    serializer_class = IntegrationConfigSerializer
    permission_classes = [IsAuthenticated]
    def get_queryset(self):
        return IntegrationConfig.objects.filter(tenant__owner=self.request.user)

    def perform_create(self, serializer):
        from rest_framework.exceptions import ValidationError
        tenants = Tenant.objects.filter(owner=self.request.user)
        tenant_id = self.request.data.get('tenant_id')
        tenant = tenants.filter(pk=tenant_id).first() if tenant_id else tenants.first()
        if not tenant:
            raise ValidationError({"tenant_id": "Choose a workspace you own."})
        serializer.save(tenant=tenant)

# Account deletion
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_account_deletion(request):
    user = request.user
    req, _ = AccountDeletionRequest.objects.get_or_create(user=user, confirmed=False)
    return Response(AccountDeletionRequestSerializer(req).data)

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def confirm_account_deletion(request):
    user = request.user
    try:
        req = AccountDeletionRequest.objects.get(user=user, confirmed=False)
    except AccountDeletionRequest.DoesNotExist:
        return Response({"error": "No pending deletion request."}, status=404)

    req.confirmed = True
    req.deleted_at = timezone.now()
    req.save()
    try:
        with transaction.atomic():
            # Tenant.owner is PROTECT, and registration always gives a user
            # exactly one owned Tenant - deleting the user outright hits
            # that protection unconditionally. Resolve every tenant they
            # own first: hand it to the next-longest-tenured other active
            # teammate if one exists (workspace and its data survive for
            # the remaining team), otherwise there's no one left to own it,
            # so it's deleted along with the account (cascading to its
            # Businesses/leads/conversations).
            for tenant in Tenant.objects.filter(owner=user):
                successor_membership = (
                    TenantMembership.objects.filter(tenant=tenant, is_active=True)
                    .exclude(user=user)
                    .order_by('created_at')
                    .first()
                )
                if successor_membership:
                    tenant.owner = successor_membership.user
                    tenant.save(update_fields=['owner'])
                    successor_membership.role = 'OWNER'
                    successor_membership.save(update_fields=['role'])
                else:
                    tenant.delete()
            user.delete()
    except ProtectedError:
        req.confirmed = False
        req.deleted_at = None
        req.save()
        return Response(
            {"error": "Could not delete your account because of an unexpected data dependency. Please contact support."},
            status=400,
        )
    return Response({"detail": "Account deleted."})
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import api_view, permission_classes
import secrets

# ───────────────────────────────────────────────────────────────
# API KEY MANAGEMENT
# ───────────────────────────────────────────────────────────────

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_api_key(request):
    """
    Returns the current user's tenant API key.
    """
    user = request.user
    tenant = user.tenants.filter(is_active=True).first()
    if not tenant:
        return Response({"error": "No active tenant found."}, status=403)
    return Response({"api_key": tenant.api_key})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def regenerate_api_key(request):
    """
    Regenerates and returns a new API key for the current user's tenant.
    """
    user = request.user
    tenant = user.tenants.filter(is_active=True).first()
    if not tenant:
        return Response({"error": "No active tenant found."}, status=403)
    tenant.api_key = secrets.token_hex(32)
    tenant.save()
    return Response({"api_key": tenant.api_key})
# accounts/views.py

import stripe
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.shortcuts import redirect

def index(request):
    return redirect("/splash.html")

from rest_framework import generics, status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.authtoken.views import ObtainAuthToken
from .throttles import (LoginIPThrottle, PasswordResetIPThrottle, RegisterIPThrottle, SocialIPThrottle,
                        VerifyIPThrottle, clear_login_failures, login_locked, record_login_failure)
from rest_framework.authtoken.models import Token

from django.contrib.auth import get_user_model
from django.db import transaction

from .models import Tenant, Subscription, TenantMembership, TenantInvite, TermsAcceptance, CURRENT_TERMS_VERSION
from .serializers import TenantRegistrationSerializer, TenantLoginSerializer
from . import pricing, billing

User = get_user_model()


# ───────────────────────────────────────────────────────────────
# STRIPE CONFIG
# ───────────────────────────────────────────────────────────────

stripe.api_key = settings.STRIPE_SECRET_KEY


def _billing_choice(data, tenant, default_plan=None):
    """(plan_id, location_count, interval, error_response) for a quote,
    checkout or plan change. The plan is the customer's choice; the location
    count defaults to what the account already has and must fit the plan."""
    from receptionist.platform import entitlements

    plan_id = data.get("plan") or default_plan
    interval = data.get("interval") or "month"
    if pricing.plan_by_id(plan_id) is None:
        return None, None, None, Response({"error": "Choose Starter, Growth or Scale."}, status=status.HTTP_400_BAD_REQUEST)
    if interval not in pricing.INTERVALS:
        return None, None, None, Response({"error": "Billing must be monthly or yearly."}, status=status.HTTP_400_BAD_REQUEST)
    have = max(1, entitlements.billable_locations(tenant)) if tenant else 1
    try:
        count = int(data.get("location_count") or have)
    except (TypeError, ValueError):
        return None, None, None, Response({"error": "location_count must be a number."}, status=status.HTTP_400_BAD_REQUEST)
    count = max(1, count, have)
    plan = pricing.plan_by_id(plan_id)
    if count > plan["max_locations"]:
        bigger = pricing.smallest_plan_for_locations(count)
        if bigger is None:
            return None, None, None, Response({
                "contact_sales_required": True,
                "detail": "Managing more than 20 locations? Contact sales to set up your plan.",
            }, status=status.HTTP_400_BAD_REQUEST)
        places = f'{plan["max_locations"]} location{"" if plan["max_locations"] == 1 else "s"}'
        return None, None, None, Response({
            "error": f'{plan["label"]} covers {places} and this account has {count}. '
                     f'Choose {bigger["label"]}, or make some locations inactive first.',
            "upgrade_plan": bigger["id"],
        }, status=status.HTTP_400_BAD_REQUEST)
    return plan_id, count, interval, None


class BillingQuoteView(APIView):
    """Live price for a plan, location count and monthly/yearly choice."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        tenant = request.user.tenants.first()
        params = request.query_params
        # Older app builds send only location_count: quote the smallest plan that fits it.
        default = None
        if not params.get("plan"):
            try:
                fits = pricing.smallest_plan_for_locations(max(1, int(params.get("location_count", 1))))
            except (TypeError, ValueError):
                fits = None
            default = fits["id"] if fits else "scale"
        plan_id, count, interval, error = _billing_choice(params, tenant, default)
        if error:
            return error
        return Response(pricing.quote(plan_id, count, interval))


class CreateCheckoutSession(APIView):
    """
    Starts Stripe Checkout for an account's first subscription. The price is
    an inline recurring price computed from accounts.pricing for the chosen
    plan, location count and interval (accounts.billing.line_item).
    """

    def post(self, request):
        tenant = request.user.tenants.first()
        if not tenant:
            return Response({"error": "Only the account owner can choose a plan."}, status=status.HTTP_403_FORBIDDEN)

        plan, location_count, interval, error = _billing_choice(request.data, tenant)
        if error:
            return error

        if not request.data.get("terms_accepted"):
            return Response({"error": "You must agree to the Terms of Service to subscribe."}, status=status.HTTP_400_BAD_REQUEST)

        # One Stripe subscription per account. A second checkout would start a
        # second subscription that is billed while the webhook overwrites the
        # local record with it, orphaning the first (production readiness
        # audit, BILL-01). Changes go through SubscriptionChangeView.
        existing = getattr(tenant, "subscription", None)
        if existing and existing.stripe_subscription_id and existing.status in ("active", "past_due"):
            return Response({"error": "This account already has a subscription. Change plan from Billing, or "
                                      "cancel the current subscription before starting a new one."},
                            status=status.HTTP_409_CONFLICT)

        # Someone subscribing again (after cancelling, or after a lapsed
        # payment) keeps their Stripe customer, so their card, invoices and
        # payment history stay in one place.
        who = ({"customer": existing.stripe_customer_id} if existing and existing.stripe_customer_id
               else {"customer_email": request.user.email} if request.user.email else {})
        try:
            session = stripe.checkout.Session.create(
                payment_method_types=["card"],
                mode="subscription",
                line_items=[{"price_data": billing.line_item(plan, location_count, interval), "quantity": 1}],
                success_url=request.build_absolute_uri("/receptionist.html?billing=success"),
                cancel_url=request.build_absolute_uri("/receptionist.html?billing=cancelled"),
                **who,
                metadata=billing.metadata(tenant.id, plan, location_count, interval),
                subscription_data={"metadata": billing.metadata(tenant.id, plan, location_count, interval)},
            )
            # Same audit-trail pattern as registration's terms checkbox
            # (TermsAcceptance) - a second, more specific acceptance event
            # recorded at the moment of actually subscribing.
            TermsAcceptance.objects.create(
                user=request.user, version=CURRENT_TERMS_VERSION, ip_address=request.META.get("REMOTE_ADDR"),
            )
            return Response({"id": session.id, "url": session.url})
        except Exception:
            # Stripe's own error text can name configuration (key prefixes,
            # account state); the person subscribing gets a plain message.
            logger.exception("Stripe checkout session could not be created for tenant %s", tenant.id)
            return Response({"error": "Could not start checkout. Please try again, or contact support if this continues."},
                            status=status.HTTP_400_BAD_REQUEST)


class SubscriptionChangeView(APIView):
    """
    Upgrade, downgrade, or switch monthly <-> yearly on the existing
    subscription (owner only). Refused when the account would no longer fit
    the plan: more locations or team seats than it allows. Stripe prorates.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        from receptionist.platform import entitlements

        tenant = request.user.tenants.first()
        sub = getattr(tenant, "subscription", None) if tenant else None
        if not sub or not sub.stripe_subscription_id or sub.status not in ("active", "past_due"):
            return Response({"error": "There is no subscription to change. Choose a plan first."},
                            status=status.HTTP_400_BAD_REQUEST)
        data = {"plan": request.data.get("plan") or sub.plan,
                "interval": request.data.get("interval") or sub.billing_interval,
                "location_count": request.data.get("location_count") or sub.location_count}
        plan, location_count, interval, error = _billing_choice(data, tenant)
        if error:
            return error
        location_count = min(location_count, pricing.max_locations_for(plan))
        seats, cap = entitlements.seats_used(tenant), pricing.team_seats_max_for(plan)
        if cap is not None and seats > cap:
            return Response({"error": f"{pricing.plan_by_id(plan)['label']} includes {cap} team seats and this account "
                                      f"uses {seats}. Remove teammates or pending invites first."},
                            status=status.HTTP_400_BAD_REQUEST)
        if (plan, location_count, interval) == (sub.plan, sub.location_count, sub.billing_interval):
            return Response({"error": "That is already your plan."}, status=status.HTTP_400_BAD_REQUEST)
        if not request.data.get("confirmed"):
            # Show the new price before anything is charged.
            return Response({"confirm_required": True, **pricing.quote(plan, location_count, interval)},
                            status=status.HTTP_409_CONFLICT)
        try:
            billing.change_subscription(sub, plan, location_count, interval)
        except Exception:
            logger.exception("Stripe plan change failed for subscription %s", sub.pk)
            return Response({"error": "Billing could not be updated just now. Please try again, or contact support."},
                            status=status.HTTP_400_BAD_REQUEST)
        label = pricing.plan_by_id(plan)["label"]
        return Response({"detail": f"You're now on {label}, billed {'yearly' if interval == 'year' else 'monthly'}. "
                                   "Stripe adjusts your next invoice for the change.",
                         **pricing.quote(plan, location_count, interval)})


class BillingPortalView(APIView):
    """Owner only: a link to Stripe's page for the card, invoices and receipts."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        tenant = request.user.tenants.first()
        sub = getattr(tenant, "subscription", None) if tenant else None
        if not sub or not sub.stripe_customer_id:
            return Response({"error": "There are no payment details yet. Choose a plan first."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            url = billing.portal_url(sub, request.build_absolute_uri("/receptionist.html?page=billing"))
        except Exception:
            logger.exception("Stripe billing portal could not be opened for subscription %s", sub.pk)
            return Response({"error": "Could not open your payment details. Please try again, or contact support."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"url": url})


class CancelSubscriptionView(APIView):
    """
    Real self-serve cancellation, not "email support and wait." Cancels at
    the end of the current paid period - local status only flips once the
    corresponding Stripe webhook actually fires (see StripeWebhook), same
    as every other subscription state change.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        tenant = request.user.tenants.first()
        sub = getattr(tenant, "subscription", None) if tenant else None
        if not sub or not sub.stripe_subscription_id:
            return Response({"error": "No active subscription to cancel."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            billing.cancel_subscription(sub)
        except Exception:
            logger.exception("Stripe cancel failed for subscription %s", sub.pk)
            return Response({"error": "Billing could not be updated just now. Please try again, or contact support."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": "Your subscription will end at the close of your current billing period."})


class ResumeSubscriptionView(APIView):
    """
    Undoes a scheduled cancellation before it takes effect. Same
    Stripe-is-authority pattern as cancellation - this only calls Stripe;
    local cancel_at_period_end flips once the webhook confirms it.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        tenant = request.user.tenants.first()
        sub = getattr(tenant, "subscription", None) if tenant else None
        if not sub or not sub.stripe_subscription_id:
            return Response({"error": "No subscription to resume."}, status=status.HTTP_400_BAD_REQUEST)
        if not sub.cancel_at_period_end:
            return Response({"error": "This subscription isn't scheduled to cancel."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            billing.resume_subscription(sub)
        except Exception:
            logger.exception("Stripe resume failed for subscription %s", sub.pk)
            return Response({"error": "Billing could not be updated just now. Please try again, or contact support."},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": "Your subscription will keep renewing automatically."})


# ───────────────────────────────────────────────────────────────
# STRIPE WEBHOOK
# ───────────────────────────────────────────────────────────────

def _subscription_period_end(subscription_obj):
    """
    Newer Stripe API versions moved current_period_end off the Subscription
    object itself and onto each of its items (a subscription can have
    several items with different billing anchors) - checking the top level
    first keeps this working against older API versions too, falling back
    to the first item's value for the shape Stripe's current API actually
    returns.
    """
    top_level = subscription_obj.get("current_period_end")
    if top_level:
        return top_level
    items = (subscription_obj.get("items") or {}).get("data") or []
    return items[0].get("current_period_end") if items else None


@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhook(APIView):
    """
    Webhook that receives subscription updates from Stripe. Stripe's servers
    call this directly with no auth token, so it must stay open - signature
    verification against STRIPE_WEBHOOK_SECRET below is what actually
    authenticates the request instead.

    Every handler here only ever mirrors what Stripe reports - this is the
    one place local Subscription state is allowed to change, so our own
    database never has to guess whether a payment actually went through.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        payload = request.body
        sig_header = request.META.get("HTTP_STRIPE_SIGNATURE")
        endpoint_secret = settings.STRIPE_WEBHOOK_SECRET

        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, endpoint_secret
            )
        except ValueError:
            return Response(status=400)
        except stripe.SignatureVerificationError:
            return Response(status=400)

        event_type = event["type"]
        obj = event["data"]["object"]
        # Stripe does not guarantee webhook delivery order (retries, network
        # delays, etc. can reorder events) - event['created'] is when Stripe
        # itself generated the event, so comparing it against the last event
        # actually applied to this Subscription lets an out-of-order replay
        # be detected and skipped instead of silently reverting newer state
        # (found live: a stale "updated" event arriving after a "deleted"
        # event was resurrecting a cancelled subscription back to active).
        event_created_at = datetime.fromtimestamp(event["created"], tz=dt_timezone.utc)

        def _apply_if_newer(sub):
            if sub.last_stripe_event_at and event_created_at <= sub.last_stripe_event_at:
                logger.info(
                    "Ignoring stale Stripe event %s (%s) for subscription %s - already have a newer one.",
                    event.get("id"), event_type, sub.pk,
                )
                return False
            return True

        if event_type == "checkout.session.completed":
            tenant_id = int(obj["metadata"]["tenant_id"])
            plan = obj["metadata"].get("plan", "starter")
            location_count = int(obj["metadata"].get("location_count", 1))
            interval = obj["metadata"].get("interval") if obj["metadata"].get("interval") in pricing.INTERVALS else "month"
            subscription = stripe.Subscription.retrieve(obj["subscription"])
            period_end = _subscription_period_end(subscription)

            existing = Subscription.objects.filter(tenant_id=tenant_id).first()
            if not existing or _apply_if_newer(existing):
                Subscription.objects.update_or_create(
                    tenant_id=tenant_id,
                    defaults={
                        "plan": plan,
                        "location_count": location_count,
                        "billing_interval": interval,
                        "status": "active",
                        "cancel_at_period_end": bool(subscription.get("cancel_at_period_end")),
                        "stripe_customer_id": obj.get("customer") or "",
                        "stripe_subscription_id": subscription.id,
                        "current_period_end": datetime.fromtimestamp(period_end, tz=dt_timezone.utc) if period_end else None,
                        "last_stripe_event_at": event_created_at,
                    }
                )

        elif event_type == "customer.subscription.updated":
            sub = Subscription.objects.filter(stripe_subscription_id=obj["id"]).first()
            if sub and _apply_if_newer(sub):
                period_end = _subscription_period_end(obj)
                stripe_status = obj.get("status")
                sub.status = "active" if stripe_status in ("active", "trialing") else (
                    "past_due" if stripe_status == "past_due" else "cancelled" if stripe_status in ("canceled", "unpaid", "incomplete_expired") else sub.status
                )
                sub.current_period_end = datetime.fromtimestamp(period_end, tz=dt_timezone.utc) if period_end else sub.current_period_end
                sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
                sub.last_stripe_event_at = event_created_at
                fields = ["status", "current_period_end", "cancel_at_period_end", "last_stripe_event_at"]
                # A plan change made here (or in the Stripe dashboard with the
                # same metadata) is mirrored from what Stripe reports.
                meta = obj.get("metadata") or {}
                if pricing.plan_by_id(meta.get("plan")):
                    sub.plan = meta["plan"]
                    fields.append("plan")
                if meta.get("interval") in pricing.INTERVALS:
                    sub.billing_interval = meta["interval"]
                    fields.append("billing_interval")
                if str(meta.get("location_count", "")).isdigit():
                    sub.location_count = max(1, int(meta["location_count"]))
                    fields.append("location_count")
                sub.save(update_fields=fields)

        elif event_type == "customer.subscription.deleted":
            sub = Subscription.objects.filter(stripe_subscription_id=obj["id"]).first()
            if sub and _apply_if_newer(sub):
                sub.status = "cancelled"
                sub.last_stripe_event_at = event_created_at
                sub.save(update_fields=["status", "last_stripe_event_at"])

        elif event_type == "invoice.payment_failed":
            # API versions from 2025-03-31 moved the subscription id off the
            # invoice into parent.subscription_details; older ones keep it at
            # the top level.
            stripe_sub_id = obj.get("subscription") or (
                ((obj.get("parent") or {}).get("subscription_details") or {}).get("subscription"))
            if stripe_sub_id:
                sub = Subscription.objects.filter(stripe_subscription_id=stripe_sub_id).first()
                if sub and _apply_if_newer(sub):
                    sub.status = "past_due"
                    sub.last_stripe_event_at = event_created_at
                    sub.save(update_fields=["status", "last_stripe_event_at"])

        elif event_type in ("charge.refunded", "charge.dispute.created"):
            # Logged for now, not wired to an automated account action -
            # deciding what should *happen* on a dispute (auto-suspend?
            # flag for manual review?) is a policy call, not one to guess at.
            logger.warning("Stripe %s event for charge %s - no automated action taken.", event_type, obj.get("id"))

        return Response(status=200)


class BillingStatusView(APIView):
    """
    What the Billing page needs to render: current plan (or free-trial state
    with days remaining) plus the plan catalog, so the frontend doesn't have
    to hardcode prices.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        tenant = request.user.tenants.first()
        if not tenant:
            return Response({"error": "User is not linked to any Tenant."}, status=status.HTTP_403_FORBIDDEN)

        sub = getattr(tenant, "subscription", None)
        return Response({
            "plan": sub.plan if sub else None,
            "plan_display": sub.get_plan_display() if sub else ("Free Trial" if tenant.is_on_trial else "No active plan"),
            "status": sub.status if sub else None,
            "is_active_subscription": bool(sub and sub.is_active),
            "cancel_at_period_end": bool(sub and sub.cancel_at_period_end),
            "location_count": sub.location_count if sub else None,
            "billing_interval": sub.billing_interval if sub else None,
            "has_payment_details": bool(sub and sub.stripe_customer_id),
            "currency": pricing.currency(),
            "yearly_months_charged": pricing.YEARLY_MONTHS_CHARGED,
            "trial_max_seats": pricing.TRIAL_MAX_SEATS,
            "current_period_end": sub.current_period_end if sub else None,
            "is_trial": tenant.is_on_trial,
            "trial_expired": bool(tenant.trial_ends_at and not tenant.is_on_trial and not sub),
            "trial_ends_at": tenant.trial_ends_at,
            "trial_days_left": tenant.trial_days_left,
            "trial_max_locations": pricing.TRIAL_MAX_LOCATIONS,
            "trial_max_bots": pricing.TRIAL_MAX_BOTS,
            "plans": pricing.catalog_payload(),
        })


# ───────────────────────────────────────────────────────────────
# REGISTRATION
# ───────────────────────────────────────────────────────────────

class TenantRegistrationView(generics.CreateAPIView):
    """
    Registers a new User and automatically creates a linked Tenant record.
    """
    serializer_class = TenantRegistrationSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegisterIPThrottle]

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # 1. Create the User
        user = User.objects.create_user(
            username=serializer.validated_data["username"],
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )

        # 2. Create a Tenant for that User
        tenant = Tenant.objects.create(
            name=serializer.validated_data["tenant_name"],
            owner=user,
            is_active=True,
            trial_ends_at=timezone.now() + timedelta(days=TRIAL_PERIOD_DAYS),
        )

        # 3. Give the owner a membership row so they show up alongside
        #    teammates invited later (see TenantMembership).
        TenantMembership.objects.create(tenant=tenant, user=user, role='OWNER')

        # 4. Record acceptance of the Terms of Service / Privacy Policy
        #    checkbox (validated as required in the serializer above).
        TermsAcceptance.objects.create(
            user=user,
            version=CURRENT_TERMS_VERSION,
            ip_address=request.META.get("REMOTE_ADDR"),
        )

        # 5. Send a verification email - informational only (see
        #    EmailVerification's docstring), doesn't block anything below.
        verification = EmailVerification.objects.create(user=user, token=secrets.token_urlsafe(32))
        _send_verification_email(request, user, verification.token)

        return Response(
            {
                "detail":
                    "Registration successful. Use /api/auth/login/ to get your token."
            },
            status=status.HTTP_201_CREATED,
        )



# ───────────────────────────────────────────────────────────────
# LOGIN
# ───────────────────────────────────────────────────────────────

class CustomAuthToken(ObtainAuthToken):
    """
    Custom login that returns Tenant info and API Key.
    """

    throttle_classes = [LoginIPThrottle]

    def post(self, request, *args, **kwargs):
        # Brute-force protection (accounts/throttles.py): failed attempts per
        # username, on top of the per-IP throttle above.
        username = request.data.get('username')
        if login_locked(username):
            return Response({"error": "Too many failed sign-in attempts. Wait 15 minutes and try again, or reset your password."},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        serializer = self.serializer_class(data=request.data, context={'request': request})
        if not serializer.is_valid():
            record_login_failure(username)
            raise ValidationError(serializer.errors)
        user = serializer.validated_data['user']
        second_factor = UserTOTP.objects.filter(user=user, enabled=True).first()
        if second_factor:
            code = str(request.data.get('otp') or '').strip()
            if not code or not pyotp.TOTP(second_factor.secret).verify(code, valid_window=1):
                if code:
                    # A wrong code counts; the first step (no code yet) does not.
                    record_login_failure(username)
                return Response({"error": "Enter the current code from your authenticator app.", "requires_2fa": True}, status=400)
        clear_login_failures(username)
        # Retrieve tenant - owner or active member, not owner-only, otherwise
        # an invited team member can never log in at all (found live while
        # verifying the H3/M3 accessible_tenants fix end to end).
        tenant = accessible_tenants(user).first()

        if not tenant:
            return Response(
                {"error": "User is not linked to any Tenant."},
                status=status.HTTP_403_FORBIDDEN,
            )

        token = DeviceToken.objects.create(user=user, key=secrets.token_hex(32), user_agent=request.META.get('HTTP_USER_AGENT', '')[:300], ip=request.META.get('REMOTE_ADDR'))
        # Supersede the old shared login after a successful authenticated login.
        Token.objects.filter(user=user).delete()

        # Response
        login_data = {
            "username": user.username,
            "token": token.key,
            "tenant_name": tenant.name,
            "tenant_id": tenant.id,
            "api_key": tenant.api_key,
        }

        serializer = TenantLoginSerializer(login_data)
        return Response(serializer.data)


# ───────────────────────────────────────────────────────────────
# SOCIAL SIGN-IN (Google / Apple)
# ───────────────────────────────────────────────────────────────
from django.conf import settings as django_settings
from django.utils.text import slugify
from .social_auth import verify_google_id_token, verify_apple_id_token, SocialTokenError


def _unique_username(base):
    base = slugify(base).replace("-", "") or "user"
    username = base
    suffix = 1
    while User.objects.filter(username=username).exists():
        suffix += 1
        username = f"{base}{suffix}"
    return username


def _social_login_or_register(request, provider_info, terms_accepted, display_name=None):
    """
    Shared by GoogleAuthView/AppleAuthView: given a verified {email, name,
    provider_id} dict, either logs an existing user in or registers a brand
    new one (mirroring TenantRegistrationView) and returns the same
    token/tenant payload CustomAuthToken does.
    """
    email = provider_info["email"]
    user = User.objects.filter(email__iexact=email).first()

    if user is None:
        if not terms_accepted:
            return Response(
                {"error": "You must agree to the Terms of Service and Privacy Policy to sign up."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            name = display_name or provider_info.get("name") or email.split("@")[0]
            user = User.objects.create_user(
                username=_unique_username(email.split("@")[0]),
                email=email,
                first_name=(name or "").split(" ")[0][:150],
            )
            user.set_unusable_password()
            user.save()

            tenant = Tenant.objects.create(
                name=f"{name}'s Workspace",
                owner=user,
                is_active=True,
                trial_ends_at=timezone.now() + timedelta(days=TRIAL_PERIOD_DAYS),
            )
            TenantMembership.objects.create(tenant=tenant, user=user, role='OWNER')
            TermsAcceptance.objects.create(
                user=user,
                version=CURRENT_TERMS_VERSION,
                ip_address=request.META.get("REMOTE_ADDR"),
            )
            # Google/Apple have already confirmed the visitor owns this
            # email address as part of their own sign-in flow - sending our
            # own verification email on top would be redundant, so this
            # account starts pre-verified instead of pending.
            EmailVerification.objects.create(user=user, token=secrets.token_urlsafe(32), verified_at=timezone.now())

    tenant = accessible_tenants(user).first()
    if not tenant:
        return Response(
            {"error": "User is not linked to any Tenant."},
            status=status.HTTP_403_FORBIDDEN,
        )

    second_factor = UserTOTP.objects.filter(user=user, enabled=True).first()
    if second_factor:
        code = str(request.data.get('otp') or '').strip()
        if not code or not pyotp.TOTP(second_factor.secret).verify(code, valid_window=1):
            return Response({"error": "Enter your authenticator code, then retry social sign-in.", "requires_2fa": True}, status=400)

    token = DeviceToken.objects.create(user=user, key=secrets.token_hex(32), user_agent=request.META.get('HTTP_USER_AGENT', '')[:300], ip=request.META.get('REMOTE_ADDR'))
    Token.objects.filter(user=user).delete()
    login_data = {
        "username": user.username,
        "token": token.key,
        "tenant_name": tenant.name,
        "tenant_id": tenant.id,
        "api_key": tenant.api_key,
    }
    serializer = TenantLoginSerializer(login_data)
    return Response(serializer.data)


class SocialAuthConfigView(APIView):
    """
    Lets the static (non-templated) auth1.html discover which social
    providers are actually configured, since it can't read Django settings
    directly. Client IDs are not secret - they're the same values embedded
    in every Google/Apple sign-in button on the public web.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request, *args, **kwargs):
        return Response({
            "google_client_id": django_settings.GOOGLE_OAUTH_CLIENT_ID,
            "apple_client_id": django_settings.APPLE_OAUTH_CLIENT_ID,
            "apple_mobile_redirect_uri": request.build_absolute_uri("/api/auth/apple/mobile/callback/"),
        })


class GoogleAuthView(APIView):
    """
    Verifies the ID token from Google Identity Services' `credential`
    response and logs the user in, registering a new Client + Tenant on
    first sign-in.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [SocialIPThrottle]

    def post(self, request, *args, **kwargs):
        credential = request.data.get("credential")
        if not credential:
            return Response({"error": "Missing 'credential'."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            info = verify_google_id_token(credential, django_settings.GOOGLE_OAUTH_CLIENT_ID)
        except SocialTokenError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        terms_accepted = bool(request.data.get("terms_accepted"))
        return _social_login_or_register(request, info, terms_accepted)


class AppleAuthView(APIView):
    """
    Verifies the identity token from Sign in with Apple JS and logs the
    user in, registering a new Client + Tenant on first sign-in. Apple only
    ever sends the user's name in the client-side response on the very
    first authorization, so the frontend passes it along separately.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [SocialIPThrottle]

    def post(self, request, *args, **kwargs):
        id_token = request.data.get("id_token")
        if not id_token:
            return Response({"error": "Missing 'id_token'."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            info = verify_apple_id_token(id_token, django_settings.APPLE_OAUTH_CLIENT_ID)
        except SocialTokenError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        terms_accepted = bool(request.data.get("terms_accepted"))
        display_name = request.data.get("name")
        return _social_login_or_register(request, info, terms_accepted, display_name=display_name)


from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import api_view, permission_classes

class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True)

    def validate_new_password(self, value):
        validate_password(value)
        return value

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password(request):
    user = request.user
    serializer = PasswordChangeSerializer(data=request.data)
    if serializer.is_valid():
        if not user.check_password(serializer.validated_data["old_password"]):
            return Response({"error": "Old password is incorrect."}, status=400)
        user.set_password(serializer.validated_data["new_password"])
        user.save()
        return Response({"detail": "Password changed successfully."})
    return Response(serializer.errors, status=400)


# ───────────────────────────────────────────────────────────────
# PASSWORD RESET (forgot password) - self-serve, no support email needed.
# Deliberately its own token model/flow rather than Django's built-in
# PasswordResetForm - this app authenticates via DRF Token/DeviceToken, not
# Django sessions, so the built-in form's session-based plumbing doesn't
# fit; this mirrors the hand-rolled style already used for 2FA/team invites.
# ───────────────────────────────────────────────────────────────
from django.core.mail import send_mail
from .models import PasswordResetToken, EmailVerification


def _send_password_reset_email(request, user, token):
    reset_url = request.build_absolute_uri(f"/auth1.html?reset_token={token}")
    send_mail(
        subject="Reset your LeadGenius password",
        message=(
            "Someone requested a password reset for this LeadGenius account.\n\n"
            f"Reset your password: {reset_url}\n\n"
            "This link expires in 1 hour. If you didn't request this, you can safely ignore this email."
        ),
        from_email=None,
        recipient_list=[user.email],
    )


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([PasswordResetIPThrottle])
def request_password_reset(request):
    email = str(request.data.get("email") or "").strip().lower()
    user = User.objects.filter(email__iexact=email).first() if email else None
    if user:
        token = PasswordResetToken.objects.create(user=user, token=secrets.token_urlsafe(32))
        _send_password_reset_email(request, user, token.token)
    # Same response whether or not the email exists - confirming/denying
    # account existence here would let anyone enumerate registered emails.
    return Response({"detail": "If an account exists for that email, a password reset link has been sent."})


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True)

    def validate_new_password(self, value):
        validate_password(value)
        return value


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([VerifyIPThrottle])
def confirm_password_reset(request):
    serializer = PasswordResetConfirmSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=400)
    reset_token = PasswordResetToken.objects.filter(token=serializer.validated_data["token"]).first()
    if not reset_token or not reset_token.is_valid():
        return Response({"error": "This password reset link is invalid or has expired. Request a new one."}, status=400)
    user = reset_token.user
    user.set_password(serializer.validated_data["new_password"])
    user.save()
    reset_token.used_at = timezone.now()
    reset_token.save(update_fields=["used_at"])
    # A password reset is exactly the moment to invalidate every existing
    # login - if the reset was triggered because the old password leaked,
    # anyone already logged in with it (attacker included) is logged out too.
    DeviceToken.objects.filter(user=user).delete()
    Token.objects.filter(user=user).delete()
    return Response({"detail": "Password reset. You can now log in with your new password."})


# ───────────────────────────────────────────────────────────────
# EMAIL VERIFICATION - informational, not a login/trial gate (see
# EmailVerification's docstring). Sent at registration; Settings shows a
# "verify your email" prompt with a resend action until it's done.
# ───────────────────────────────────────────────────────────────

def _send_verification_email(request, user, token):
    verify_url = request.build_absolute_uri(f"/auth1.html?verify_token={token}")
    send_mail(
        subject="Verify your LeadGenius email address",
        message=(
            f"Hi {user.username},\n\n"
            f"Confirm this is your email address: {verify_url}\n\n"
            "If you didn't create a LeadGenius account, you can ignore this email."
        ),
        from_email=None,
        recipient_list=[user.email],
    )


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([VerifyIPThrottle])
def verify_email(request):
    token = str(request.data.get("token") or "").strip()
    verification = EmailVerification.objects.filter(token=token).first()
    if not verification:
        return Response({"error": "This verification link is invalid."}, status=400)
    if not verification.is_verified:
        verification.verified_at = timezone.now()
        verification.save(update_fields=["verified_at"])
    return Response({"detail": "Email verified.", "email": verification.user.email})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def email_verification_status(request):
    verification = getattr(request.user, "email_verification", None)
    return Response({
        "email": request.user.email,
        "verified": bool(verification and verification.is_verified),
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def resend_verification_email(request):
    verification, _ = EmailVerification.objects.get_or_create(
        user=request.user, defaults={"token": secrets.token_urlsafe(32)}
    )
    if verification.is_verified:
        return Response({"detail": "This email address is already verified."})
    if verification.last_sent_at and verification.last_sent_at > timezone.now() - timedelta(seconds=60):
        return Response({"error": "A verification email was just sent - check your inbox, or try again in a minute."}, status=429)
    verification.last_sent_at = timezone.now()
    verification.save(update_fields=["last_sent_at"])
    _send_verification_email(request, request.user, verification.token)
    return Response({"detail": "Verification email sent."})


# ───────────────────────────────────────────────────────────────
# TEAM / TENANT MEMBERSHIP  (Phase 1: invite a teammate to a Client account)
# ───────────────────────────────────────────────────────────────

from django.db.models import Q
from .tenancy import accessible_tenants


def _owned_or_member_tenant(user, tenant_id):
    """A user can manage a tenant if they own it or hold an active membership."""
    return accessible_tenants(user).filter(pk=tenant_id).first()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_team_members(request, tenant_id):
    tenant = _owned_or_member_tenant(request.user, tenant_id)
    if not tenant:
        return Response({"error": "Tenant not found or not accessible."}, status=404)
    members = TenantMembership.objects.filter(tenant=tenant, is_active=True)
    data = [
        {
            "user_id": m.user_id,
            "username": m.user.username,
            "email": m.user.email,
            "role": m.role,
        }
        for m in members
    ]
    return Response(data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_team_invite(request, tenant_id):
    tenant = _owned_or_member_tenant(request.user, tenant_id)
    if not tenant:
        return Response({"error": "Tenant not found or not accessible."}, status=404)

    from django.core.validators import validate_email
    from django.core.exceptions import ValidationError as EmailValidationError
    email = str(request.data.get("email") or "").strip().lower()
    try:
        validate_email(email)
    except EmailValidationError:
        return Response({"error": "Enter a valid email address."}, status=400)
    role = request.data.get("role", "MEMBER")
    if not email:
        return Response({"error": "email is required."}, status=400)
    if role not in dict(TenantMembership.ROLE_CHOICES):
        return Response({"error": "Invalid role."}, status=400)

    # Milestone 6.1: only the owner or an admin may invite, and only the owner
    # may hand out the OWNER or ADMIN role - a member could otherwise invite
    # a second account of their own as an admin.
    my_role = "OWNER" if tenant.owner_id == request.user.pk else (
        TenantMembership.objects.filter(tenant=tenant, user=request.user, is_active=True)
        .values_list("role", flat=True).first())
    if my_role not in ("OWNER", "ADMIN"):
        return Response({"error": "Only the account owner or an admin can invite teammates."}, status=403)
    if role in ("OWNER", "ADMIN") and my_role != "OWNER":
        return Response({"error": "Only the account owner can invite someone as an owner or admin."}, status=403)

    # Paid tiers advertise a team-seat allowance (owner included) - gated
    # here at invite-creation rather than at accept time, so the inviter
    # gets an immediate, clear answer instead of a teammate later finding
    # their invite silently can't be accepted. Trial/no-subscription
    # tenants aren't gated here - no trial seat cap has been defined,
    # matching the trial's other caps (locations/bots/conversations) which
    # are each explicit, deliberate limits rather than an inferred one.
    # The owner is counted by user id whether or not they hold an explicit
    # OWNER membership row (see receptionist/platform/entitlements.seats_used).
    from receptionist.platform import entitlements
    seat_error = entitlements.seat_limit_error(tenant)
    if seat_error:
        return Response({"error": seat_error}, status=403)

    invite = TenantInvite.objects.create(
        tenant=tenant,
        email=email,
        role=role,
        invited_by=request.user,
        token=secrets.token_urlsafe(32),
    )
    return Response(
        {
            "id": invite.id,
            "email": invite.email,
            "role": invite.role,
            "status": invite.status,
            "token": invite.token,
        },
        status=201,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def accept_team_invite(request, token):
    try:
        invite = TenantInvite.objects.get(token=token, status="PENDING")
    except TenantInvite.DoesNotExist:
        return Response({"error": "Invite not found or already used."}, status=404)

    if request.user.email.lower() != invite.email.lower():
        return Response({"error": "This invite was sent to a different email address."}, status=403)

    TenantMembership.objects.get_or_create(
        tenant=invite.tenant,
        user=request.user,
        defaults={"role": invite.role},
    )
    invite.status = "ACCEPTED"
    invite.accepted_at = timezone.now()
    invite.save()

    return Response({"detail": "Invite accepted.", "tenant_id": invite.tenant_id, "tenant_name": invite.tenant.name})

@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_device(request):
    if request.auth is not None:
        request.auth.delete()
    return Response({"detail": "Signed out."})
