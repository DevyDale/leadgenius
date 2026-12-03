# lead/views.py

from rest_framework import viewsets, status
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError

from django.db import IntegrityError, transaction
from django.db.models import Q

from accounts.models import Tenant
from accounts.permissions import IsTenantUser
from accounts.tenancy import accessible_tenants

from .models import Lead
from .serializers import LeadSerializer, LeadCaptureSerializer


# ───────────────────────────────────────────────────────────────
# UNIFIED BASE VIEWSET (Tenant Isolation + Subscription System)
# ───────────────────────────────────────────────────────────────

class LeadGeniusBaseViewSet(viewsets.ModelViewSet):
    """
    Base class for all Lead/Campaign/Interaction/Meeting viewsets shared by
    the outbound-campaigns product: tenant data isolation, full stop.

    This used to also gate a "basic plan" lead cap and a per-request
    channel restriction, but both were dead code - the plan ids they
    compared against ("basic"/"gold"/"platinum") were renamed to
    starter/growth/scale in the pricing overhaul, so the comparison never
    matched anything, and the channel check read request.data["channel"]
    on every POST to any subclass (Lead, Interaction, MeetingBooking...)
    even though only Campaign has a channel field - it would never have
    fired correctly even before the rename. No per-tier lead cap is
    defined anywhere in accounts/pricing.py, so removing this rather than
    inventing a number is the honest fix.

    Tenant scoping goes through accounts.tenancy.accessible_tenants, which
    covers both ownership and active team membership - this used to check
    only `user.tenants` (owned tenants only), which silently hid every
    Lead/Campaign/Interaction/Meeting from any invited team member even
    though they have full access to the same tenant's Businesses/Pipeline.
    """
    permission_classes = [IsTenantUser]

    def get_queryset(self):
        tenants = accessible_tenants(self.request.user)
        return super().get_queryset().filter(tenant__in=tenants).order_by("-created_at")

    def perform_create(self, serializer):
        # Matches the same "pick the first accessible tenant" default
        # already used for creating a Business (receptionist/views.py) -
        # a user with access to more than one tenant isn't asked to choose
        # one here, consistent with the rest of this app's single-tenant-
        # per-session assumption.
        tenant = accessible_tenants(self.request.user).first()
        if not tenant:
            raise PermissionDenied("No active Tenant is linked to this user.")
        try:
            with transaction.atomic():
                serializer.save(tenant=tenant)
        except IntegrityError:
            # Regression: Lead has unique_together = ('tenant', 'email'),
            # but LeadSerializer doesn't expose 'tenant' as a field (it's
            # set here, not by the client) - DRF can only auto-generate a
            # UniqueTogetherValidator when every field in the constraint is
            # present on the serializer, so this constraint was never
            # validated up front and instead reached the database as a raw,
            # unhandled IntegrityError (a 500) the first time someone added
            # a lead whose email already existed for their tenant.
            raise ValidationError({"email": "A lead with this email already exists."})


# ───────────────────────────────────────────────────────────────
# INTERNAL AUTHENTICATED DASHBOARD LEAD API
# ───────────────────────────────────────────────────────────────


from rest_framework.decorators import action

class LeadViewSet(LeadGeniusBaseViewSet):
    """
    Internal dashboard API for tenants to manage leads.
    """
    queryset = Lead.objects.all()
    serializer_class = LeadSerializer

    @action(detail=True, methods=['post'], url_path='verify_email')
    def verify_email(self, request, pk=None):
        """
        Verify the lead's email using NeverBounce.
        """
        from .services import EmailVerificationService
        from receptionist.platform.entitlements import require_outbound
        lead = self.get_object()
        require_outbound(lead.tenant)  # a paid third-party check that only outbound uses
        result = EmailVerificationService.verify_email(lead.email, lead)
        return Response(result)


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