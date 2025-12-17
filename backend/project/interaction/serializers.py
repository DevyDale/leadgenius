# interaction/serializers.py

from rest_framework import serializers
from .models import Interaction, AIReplyAction, MeetingBooking


class InteractionSerializer(serializers.ModelSerializer):
    """
    Comprehensive serializer for interaction history with AI analysis.
    """
    lead_name = serializers.CharField(source='lead.get_full_name', read_only=True)
    lead_email = serializers.EmailField(source='lead.email', read_only=True)
    campaign_name = serializers.CharField(source='campaign.name', read_only=True)
    step_info = serializers.SerializerMethodField()
    
    class Meta:
        model = Interaction
        fields = ('id', 'lead', 'lead_name', 'lead_email', 'campaign', 'campaign_name',
                 'campaign_step', 'step_info', 'direction', 'channel', 
                 'subject', 'message_text', 'message_html',
                 'ai_sentiment', 'ai_intent', 'ai_summary', 'ai_suggested_reply',
                 'meeting_requested', 'meeting_booked', 'meeting_datetime', 'calendar_event_id',
                 'is_success', 'is_delivered', 'is_opened', 'is_clicked',
                 'opened_at', 'clicked_at', 'external_id', 'thread_id',
                 'error_message', 'bounce_type', 'metadata', 'timestamp')
        read_only_fields = ('id', 'lead_name', 'lead_email', 'campaign_name', 'step_info',
                          'ai_sentiment', 'ai_intent', 'ai_summary', 'ai_suggested_reply',
                          'timestamp')
    
    def get_step_info(self, obj):
        if obj.campaign_step:
            return f"Step {obj.campaign_step.order}: {obj.campaign_step.step_type}"
        return None


class AIReplyActionSerializer(serializers.ModelSerializer):
    """
    Serializer for AI autonomous actions.
    """
    interaction_summary = serializers.CharField(source='interaction.ai_summary', read_only=True)
    lead_name = serializers.CharField(source='interaction.lead.get_full_name', read_only=True)
    
    class Meta:
        model = AIReplyAction
        fields = ('id', 'interaction', 'lead_name', 'interaction_summary',
                 'action_type', 'details', 'metadata', 'is_success', 'error_message', 'created_at')
        read_only_fields = ('id', 'lead_name', 'interaction_summary', 'created_at')


class MeetingBookingSerializer(serializers.ModelSerializer):
    """
    Serializer for meeting bookings with full details.
    """
    lead_name = serializers.CharField(source='lead.get_full_name', read_only=True)
    lead_email = serializers.EmailField(source='lead.email', read_only=True)
    lead_company = serializers.CharField(source='lead.company', read_only=True)
    campaign_name = serializers.CharField(source='campaign.name', read_only=True)
    days_until_meeting = serializers.SerializerMethodField()
    
    class Meta:
        model = MeetingBooking
        fields = ('id', 'lead', 'lead_name', 'lead_email', 'lead_company',
                 'campaign', 'campaign_name', 'title', 'description',
                 'meeting_datetime', 'duration_minutes', 'timezone',
                 'attendee_email', 'attendee_name', 'host_email',
                 'calendar_provider', 'calendar_event_id', 'calendar_link',
                 'status', 'reminder_sent', 'reminder_sent_at',
                 'days_until_meeting', 'created_at', 'updated_at')
        read_only_fields = ('id', 'lead_name', 'lead_email', 'lead_company',
                          'campaign_name', 'days_until_meeting', 'created_at', 'updated_at')
    
    def get_days_until_meeting(self, obj):
        from django.utils import timezone
        if obj.meeting_datetime:
            delta = obj.meeting_datetime - timezone.now()
            return delta.days
        return None


class InboundMessageSerializer(serializers.Serializer):
    """
    Serializer for receiving inbound messages from webhooks (Brevo, Twilio, etc.)
    """
    from_email = serializers.EmailField(required=False)
    from_phone = serializers.CharField(required=False)
    subject = serializers.CharField(required=False, allow_blank=True)
    body = serializers.CharField(required=True)
    channel = serializers.ChoiceField(
        choices=['EMAIL', 'SMS', 'WHATSAPP', 'LINKEDIN', 'VOICE']
    )
    external_id = serializers.CharField(required=False)
    thread_id = serializers.CharField(required=False)
    metadata = serializers.JSONField(required=False, default=dict)