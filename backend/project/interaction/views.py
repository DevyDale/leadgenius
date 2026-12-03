import re

from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.tenancy import accessible_tenants
from lead.models import Lead
from lead.views import LeadGeniusBaseViewSet
from .models import Interaction, MeetingBooking
from .serializers import InboundMessageSerializer, InteractionSerializer, MeetingBookingSerializer


class InboundEmailWebhook(APIView):
    """Webhook endpoint for inbound emails (e.g. from Brevo)."""
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = InboundMessageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'error': 'Invalid payload', 'details': serializer.errors}, status=400)
        data = serializer.validated_data
        # Find lead by email (assumes inbound email is to leads+<tenantid>@leadgenius.app).
        #
        # This is a public, unauthenticated endpoint (no signature
        # verification from the email provider is configured in this
        # environment) - it used to fall back to searching for the sender's
        # email *across every tenant* whenever the tenant id couldn't be
        # parsed from to_email, with no tenant check at all. Anyone who
        # knew (or guessed) a real lead's email address could POST here
        # directly and inject a fabricated "inbound reply" - complete with
        # AI sentiment analysis and a suggested auto-reply - into that
        # lead's conversation history for a tenant they have no access to.
        # Requiring an exact, resolvable tenant match closes that; it does
        # not add real webhook-signature verification, which this provider
        # integration doesn't have configured to check against.
        to_email = request.data.get('to_email') or ''
        m = re.match(r"leads\+(\d+)@leadgenius.app", to_email)
        tenant_id = m.group(1) if m else None
        lead = None
        if data.get('from_email') and tenant_id:
            lead = Lead.objects.filter(email__iexact=data['from_email'], tenant_id=tenant_id).first()
        if not lead:
            return Response({'error': 'Lead not found for inbound email.'}, status=404)
        interaction = Interaction.objects.create(
            lead=lead,
            direction='INBOUND',
            channel=data.get('channel', 'EMAIL'),
            subject=data.get('subject', ''),
            message_text=data.get('body', ''),
            message_html=data.get('body', ''),
            external_id=data.get('external_id', ''),
            thread_id=data.get('thread_id', ''),
            metadata=data.get('metadata', {}),
            is_success=True,
        )
        return Response({'success': True, 'interaction_id': interaction.id})


class InteractionViewSet(LeadGeniusBaseViewSet):
    """API to view the history of communications for a specific Lead/Tenant."""
    serializer_class = InteractionSerializer
    # Allow viewing but prevent creating/updating directly via API except custom actions
    http_method_names = ['get', 'post']

    def get_queryset(self):
        tenants = accessible_tenants(self.request.user)
        return Interaction.objects.filter(lead__tenant__in=tenants).order_by('-timestamp')

    @action(detail=False, methods=['post'], url_path='send_email')
    def send_email(self, request):
        """
        Send a one-off email to a lead using Klaviyo (outside any campaign
        sequence) - POST body: {"lead_id": int, "subject": str, "html": str}
        """
        lead_id = request.data.get('lead_id')
        subject = request.data.get('subject')
        html = request.data.get('html')
        if not (lead_id and subject and html):
            return Response({"error": "lead_id, subject, and html are required."}, status=status.HTTP_400_BAD_REQUEST)
        lead = Lead.objects.filter(id=lead_id, tenant__in=accessible_tenants(request.user)).first()
        if not lead:
            return Response({"error": "Lead not found."}, status=status.HTTP_404_NOT_FOUND)
        from receptionist.platform.entitlements import require_outbound
        require_outbound(lead.tenant)
        from .services import KlaviyoEmailService
        sent = KlaviyoEmailService.send_email(to_email=lead.email, subject=subject, html_content=html)
        if sent:
            Interaction.objects.create(
                lead=lead, direction='OUTBOUND', channel='EMAIL', subject=subject,
                message_text=html, is_success=True, is_delivered=True,
            )
            return Response({"success": True, "message": f"Email sent to {lead.email}"})
        Interaction.objects.create(
            lead=lead, direction='OUTBOUND', channel='EMAIL', subject=subject,
            message_text=html, is_success=False,
        )
        return Response({"success": False, "error": "Failed to send email."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class MeetingBookingViewSet(LeadGeniusBaseViewSet):
    """
    Meetings booked through LeadGenius. Internal scheduling only for now -
    there's no Google Calendar OAuth client configured in this environment
    (same blocker as Apple Sign-In: needs a real production domain first),
    so calendar_event_id/calendar_link are internal placeholders rather
    than a real synced calendar event. The UI labels this clearly rather
    than claiming a calendar invite was actually sent.
    """
    serializer_class = MeetingBookingSerializer
    http_method_names = ['get', 'post', 'patch']

    def get_queryset(self):
        tenants = accessible_tenants(self.request.user)
        return MeetingBooking.objects.filter(tenant__in=tenants).order_by('meeting_datetime')

    def perform_create(self, serializer):
        import uuid
        from rest_framework.exceptions import ValidationError
        lead = serializer.validated_data.get('lead')
        # The meeting's tenant is derived from the lead being booked, not
        # picked independently - a user with access to more than one
        # tenant must still only ever create a meeting under the tenant
        # that actually owns the lead they selected.
        if not lead or not accessible_tenants(self.request.user).filter(pk=lead.tenant_id).exists():
            raise ValidationError({"lead": "Choose a lead that belongs to your account."})
        tenant = lead.tenant
        serializer.save(
            tenant=tenant,
            host_email=tenant.owner.email,
            calendar_provider='GOOGLE',
            calendar_event_id=f'internal-{uuid.uuid4().hex}',
            calendar_link='',
            status='SCHEDULED',
        )
