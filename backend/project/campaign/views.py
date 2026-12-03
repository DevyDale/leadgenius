from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from accounts.tenancy import accessible_tenants
from lead.models import Lead
from lead.views import LeadGeniusBaseViewSet
from .models import Campaign, CampaignLead, CampaignSequence, CampaignStep
from .serializers import (
    AddLeadsToCampaignSerializer, CampaignCreateSerializer, CampaignLeadSerializer, CampaignSerializer,
)
from receptionist.platform.entitlements import outbound_error, require_outbound
from .tasks import assign_lead_to_campaign, process_due_campaign_leads


class CampaignViewSet(LeadGeniusBaseViewSet):
    """
    API for tenants to build and run outbound campaigns. Email-only for
    now - see UNSUPPORTED_CHANNELS in tasks.py: SMS/WhatsApp/LinkedIn/Voice
    can be selected as a campaign's primary_channel (kept for the UI's
    sake), but a step actually sent on one of those channels is logged as
    a failed Interaction rather than silently doing nothing.
    """
    queryset = Campaign.objects.all().order_by('-created_at')
    serializer_class = CampaignSerializer

    def get_serializer_class(self):
        if self.action == 'create':
            return CampaignCreateSerializer
        return CampaignSerializer

    @action(detail=True, methods=['put'], url_path='sequence')
    def set_sequence(self, request, pk=None):
        """
        Replaces the campaign's Variant A sequence with the given ordered
        list of steps - the sequence builder saves the whole step list in
        one call rather than exposing raw step CRUD. Body:
        {"steps": [{"step_type": "MESSAGE", "subject": "...", "message_template": "...",
                     "channel": "EMAIL"}, {"step_type": "DELAY", "delay_days": 2}, ...]}
        A/B variant B isn't exposed in the UI this pass (enable_ab_test
        stays available on the campaign itself for later).
        """
        campaign = self.get_object()
        steps_data = request.data.get('steps')
        if not isinstance(steps_data, list) or not steps_data:
            raise ValidationError({"steps": ["Provide at least one step."]})
        for i, step in enumerate(steps_data):
            if step.get('step_type') not in ('MESSAGE', 'DELAY'):
                raise ValidationError({"steps": [f"Step {i + 1}: step_type must be MESSAGE or DELAY."]})
            if step.get('step_type') == 'MESSAGE' and not (step.get('message_template') or '').strip():
                raise ValidationError({"steps": [f"Step {i + 1}: a message step needs message_template."]})
            if step.get('step_type') == 'DELAY' and not (step.get('delay_days') or step.get('delay_hours')):
                raise ValidationError({"steps": [f"Step {i + 1}: a delay step needs delay_days and/or delay_hours."]})

        sequence, _ = CampaignSequence.objects.get_or_create(
            campaign=campaign, variant='A', defaults={'name': 'Main sequence', 'is_default': True},
        )
        sequence.steps.all().delete()
        for i, step in enumerate(steps_data, start=1):
            CampaignStep.objects.create(
                sequence=sequence, step_type=step['step_type'], order=i,
                channel=step.get('channel', campaign.primary_channel) if step['step_type'] == 'MESSAGE' else '',
                subject=step.get('subject', ''), message_template=step.get('message_template', ''),
                delay_days=step.get('delay_days'), delay_hours=step.get('delay_hours'),
            )
        return Response(CampaignSerializer(campaign).data)

    @action(detail=True, methods=['post'], url_path='add-leads')
    def add_leads(self, request, pk=None):
        """Adds one or more leads to the campaign's Variant A sequence and sends each one's first step immediately."""
        campaign = self.get_object()
        require_outbound(campaign.tenant)  # adding a lead sends its first step now
        serializer = AddLeadsToCampaignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Scoped to the campaign's own tenant (already access-checked by
        # get_object() above via get_queryset()), not the user's own
        # "first accessible tenant" - those can differ for a user who
        # belongs to more than one tenant, and a lead must belong to the
        # same tenant as the campaign it's being added to regardless.
        lead_ids = Lead.objects.filter(id__in=serializer.validated_data['lead_ids'], tenant=campaign.tenant).values_list('id', flat=True)
        variant = serializer.validated_data.get('sequence_variant', 'A')
        results = [assign_lead_to_campaign(lead_id, campaign.id, variant) for lead_id in lead_ids]
        added = sum(1 for r in results if r.get('success'))
        return Response({
            'added': added, 'requested': len(serializer.validated_data['lead_ids']), 'results': results,
        })

    @action(detail=True, methods=['get'], url_path='leads')
    def leads(self, request, pk=None):
        campaign = self.get_object()
        qs = CampaignLead.objects.filter(campaign=campaign).select_related('lead', 'current_step').order_by('-added_at')
        return Response(CampaignLeadSerializer(qs, many=True).data)

    @action(detail=True, methods=['post'], url_path='start')
    def start(self, request, pk=None):
        # Every campaign has a sequence from the moment it's created (see
        # campaign.signals.initialize_campaign, which seeds a default
        # Variant A sequence+step) - set_sequence replaces its content,
        # it's never building the *first* one.
        campaign = self.get_object()
        require_outbound(campaign.tenant)
        campaign.status = 'ACTIVE'
        if not campaign.started_at:
            campaign.started_at = timezone.now()
        campaign.save(update_fields=['status', 'started_at'])
        return Response(CampaignSerializer(campaign).data)

    @action(detail=True, methods=['post'], url_path='pause')
    def pause(self, request, pk=None):
        campaign = self.get_object()
        campaign.status = 'PAUSED'
        campaign.save(update_fields=['status'])
        return Response(CampaignSerializer(campaign).data)

    @action(detail=False, methods=['post'], url_path='process-due')
    def process_due(self, request):
        """
        Sends every due step across all of this tenant's active campaigns
        right now - the substitute for a live Celery Beat scheduler (see
        tasks.process_due_campaign_leads). The Campaigns page calls this
        on load and via a manual "Check for sends" button.
        """
        tenants = accessible_tenants(request.user)
        # The Campaigns page calls this on every load, so a switched-off
        # account gets an honest "nothing sent, and why" rather than an error.
        refusals = [outbound_error(t) for t in tenants]
        results = process_due_campaign_leads(tenants=tenants)
        body = {'processed': len(results), 'results': results}
        if refusals and all(refusals):
            body['outbound_disabled'] = refusals[0]
        return Response(body)
