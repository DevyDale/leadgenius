# lead/views.py

from rest_framework import viewsets, status
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied

from django.db.models import Q

from accounts.models import Tenant
from accounts.permissions import IsTenantUser

from .models import Lead
from .serializers import LeadSerializer, LeadCaptureSerializer


# ───────────────────────────────────────────────────────────────
# UNIFIED BASE VIEWSET (Tenant Isolation + Subscription System)
# ───────────────────────────────────────────────────────────────

class LeadGeniusBaseViewSet(viewsets.ModelViewSet):
    """
    Base class for all Lead-related viewsets.

    Provides:
    - Tenant data isolation
    - Subscription restrictions:
        * Basic plan = Max 1000 leads
        * Basic plan blocks SMS/WhatsApp/Voice channels
    - Ensures all operations apply only to the user's Tenant
    """
    permission_classes = [IsTenantUser]

    def get_queryset(self):
        user = self.request.user
        tenant = user.tenants.filter(is_active=True).first()

        if not tenant:
            return self.queryset.model.objects.none()

        # ================================
        # SUBSCRIPTION CHECK
        # ================================
        try:
            sub = tenant.subscription
            plan = sub.plan if sub and sub.is_active else "basic"
        except Exception:
            plan = "basic"

        lead_count = tenant.leads.count()

        # ================================
        # BASIC PLAN LEAD LIMIT
        # ================================
        if plan == "basic":
            if lead_count >= 1000:
                # Block creating new leads
                if self.request.method in ["POST", "PUT", "PATCH"]:
                    raise PermissionDenied(
                        "You reached the limit of 1,000 leads. "
                        "Upgrade to Gold ($299/month) to unlock unlimited leads."
                    )

                # Still allow retrieve/list but restrict view to first 1000
                if lead_count > 1000:
                    return tenant.leads.all()[:1000]

        # ================================
        # CHANNEL RESTRICTION
        # ================================
        if self.request.method == "POST":
            channel = self.request.data.get("channel", "").upper()
            if channel in ["SMS", "WHATSAPP", "VOICE"] and plan == "basic":
                raise PermissionDenied(
                    f"{channel} channel is only available on Gold or Platinum plans."
                )

        # Return filtered queryset normally
        return super().get_queryset().filter(tenant=tenant).order_by("-created_at")

    def perform_create(self, serializer):
        tenant = self.request.user.tenants.filter(is_active=True).first()
        if not tenant:
            raise PermissionDenied("No active Tenant is linked to this user.")
        serializer.save(tenant=tenant)


# ───────────────────────────────────────────────────────────────
# INTERNAL AUTHENTICATED DASHBOARD LEAD API
# ───────────────────────────────────────────────────────────────

class LeadViewSet(LeadGeniusBaseViewSet):
    """
    Internal dashboard API for tenants to manage leads.
    """
    queryset = Lead.objects.all()
    serializer_class = LeadSerializer


# ───────────────────────────────────────────────────────────────
# EXTERNAL API LEAD CAPTURE ENDPOINT (Webhook)
# ───────────────────────────────────────────────────────────────

@api_view(["POST"])
@permission_classes([])  # API Key only, no user authentication required
def external_lead_capture(request):
    """
    Public endpoint used by external systems (e.g., websites, forms)
    to capture leads using a Tenant API Key.
    """

    # Extract API Key from header
    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    api_key = auth_header.split("Token ")[-1].strip()

    if not api_key or len(api_key) < 10:
        return Response(
            {"detail": "Invalid or missing API Key."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # Find valid tenant
    try:
        tenant = Tenant.objects.get(api_key=api_key, is_active=True)
    except Tenant.DoesNotExist:
        return Response(
            {"detail": "Invalid or inactive API Key."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # Validate lead data
    serializer = LeadCaptureSerializer(data=request.data)

    if serializer.is_valid():
        lead = serializer.save(tenant=tenant, source="API/Webhook")

        # returned serialized lead
        return Response(LeadSerializer(lead).data, status=status.HTTP_201_CREATED)

    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)