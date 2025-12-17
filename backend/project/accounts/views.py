# accounts/views.py

import stripe
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.shortcuts import render

def index(request):
    return render(request, "index.html")

from rest_framework import generics, status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.authtoken.models import Token

from django.contrib.auth import get_user_model
from django.db import transaction

from .models import Tenant, Subscription
from .serializers import TenantRegistrationSerializer, TenantLoginSerializer

User = get_user_model()


# ───────────────────────────────────────────────────────────────
# STRIPE CONFIG
# ───────────────────────────────────────────────────────────────

stripe.api_key = settings.STRIPE_SECRET_KEY


class CreateCheckoutSession(APIView):
    """
    Creates a Stripe Checkout Session for tenant subscription upgrade.
    """

    def post(self, request):
        plan = request.data.get("plan")  # 'basic' | 'gold' | 'platinum'

        # Stripe Price IDs (from your Stripe dashboard)
        prices = {
            "basic": settings.STRIPE_BASIC_PRICE_ID,
            "gold": settings.STRIPE_GOLD_PRICE_ID,
            "platinum": settings.STRIPE_PLATINUM_PRICE_ID,
        }

        if plan not in prices:
            return Response({"error": "Invalid plan selected."},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            tenant = request.user.tenants.first()

            session = stripe.checkout.Session.create(
                payment_method_types=["card"],
                mode="subscription",
                line_items=[{"price": prices[plan], "quantity": 1}],
                success_url=request.build_absolute_uri("/dashboard?success=true"),
                cancel_url=request.build_absolute_uri("/pricing?cancel=true"),
                customer_email=request.user.email,
                metadata={"tenant_id": str(tenant.id) if tenant else "0"},
            )

            return Response({"id": session.id})

        except Exception as e:
            return Response({"error": str(e)},
                            status=status.HTTP_400_BAD_REQUEST)



# ───────────────────────────────────────────────────────────────
# STRIPE WEBHOOK
# ───────────────────────────────────────────────────────────────

@method_decorator(csrf_exempt, name="dispatch")
class StripeWebhook(APIView):
    """
    Webhook that receives subscription updates from Stripe.
    """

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
        except stripe.error.SignatureVerificationError:
            return Response(status=400)

        # Handle completed checkout
        if event["type"] == "checkout.session.completed":
            session = event["data"]["object"]
            tenant_id = int(session["metadata"]["tenant_id"])
            subscription = stripe.Subscription.retrieve(session["subscription"])

            # Reverse map Stripe price IDs → Your plan names
            plan_map = {
                settings.STRIPE_BASIC_PRICE_ID: "basic",
                settings.STRIPE_GOLD_PRICE_ID: "gold",
                settings.STRIPE_PLATINUM_PRICE_ID: "platinum",
            }

            price_id = subscription["items"]["data"][0]["price"]["id"]
            plan = plan_map.get(price_id, "basic")

            Subscription.objects.update_or_create(
                tenant_id=tenant_id,
                defaults={
                    "plan": plan,
                    "stripe_subscription_id": subscription.id,
                }
            )

        return Response(status=200)



# ───────────────────────────────────────────────────────────────
# REGISTRATION
# ───────────────────────────────────────────────────────────────

class TenantRegistrationView(generics.CreateAPIView):
    """
    Registers a new User and automatically creates a linked Tenant record.
    """
    serializer_class = TenantRegistrationSerializer
    permission_classes = [permissions.AllowAny]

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
        Tenant.objects.create(
            name=serializer.validated_data["tenant_name"],
            owner=user,
        )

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

    def post(self, request, *args, **kwargs):
        # Standard DRF token creation
        response = super().post(request, *args, **kwargs)
        token = Token.objects.get(key=response.data["token"])
        user = token.user

        # Retrieve tenant
        tenant = user.tenants.first()

        if not tenant:
            return Response(
                {"error": "User is not linked to any Tenant."},
                status=status.HTTP_403_FORBIDDEN,
            )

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