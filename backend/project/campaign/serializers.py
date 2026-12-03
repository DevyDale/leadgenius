from rest_framework import serializers
from .models import Campaign, CampaignSequence, CampaignStep, CampaignLead


class CampaignStepSerializer(serializers.ModelSerializer):
    """
    Serializer for individual campaign steps.
    """
    class Meta:
        model = CampaignStep
        fields = ('id', 'step_type', 'order', 'channel', 'subject', 'message_template',
                 'delay_days', 'delay_hours', 'condition_rules',
                 'total_sent', 'total_delivered', 'total_opened', 'total_clicked', 'total_replied')
        read_only_fields = ('id', 'total_sent', 'total_delivered', 'total_opened', 
                          'total_clicked', 'total_replied')


class CampaignSequenceSerializer(serializers.ModelSerializer):
    """
    Serializer for campaign sequences with steps.
    """
    steps = CampaignStepSerializer(many=True, read_only=True)
    step_count = serializers.SerializerMethodField()
    
    class Meta:
        model = CampaignSequence
        fields = ('id', 'name', 'is_default', 'variant', 'steps', 'step_count', 'created_at')
        read_only_fields = ('id', 'created_at', 'step_count')
    
    def get_step_count(self, obj):
        return obj.steps.count()


class CampaignSerializer(serializers.ModelSerializer):
    """
    Comprehensive serializer for campaigns with sequences and analytics.
    """
    sequences = CampaignSequenceSerializer(many=True, read_only=True)
    lead_count = serializers.SerializerMethodField()
    open_rate = serializers.SerializerMethodField()
    reply_rate = serializers.SerializerMethodField()
    meeting_rate = serializers.SerializerMethodField()
    active_leads_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Campaign
        fields = ('id', 'name', 'description', 'primary_channel', 'status',
                 'daily_limit', 'time_zone', 'send_window_start', 'send_window_end',
                 'enable_ab_test', 'ab_test_split',
                 'total_leads', 'total_sent', 'total_delivered', 'total_opened',
                 'total_clicked', 'total_replied', 'total_bounced', 'total_unsubscribed',
                 'total_meetings_booked', 'lead_count', 'active_leads_count',
                 'open_rate', 'reply_rate', 'meeting_rate',
                 'sequences', 'created_at', 'updated_at', 'started_at', 'completed_at')
        read_only_fields = ('id', 'total_leads', 'total_sent', 'total_delivered', 'total_opened',
                          'total_clicked', 'total_replied', 'total_bounced', 'total_unsubscribed',
                          'total_meetings_booked', 'lead_count', 'active_leads_count',
                          'open_rate', 'reply_rate', 'meeting_rate',
                          'created_at', 'updated_at', 'started_at', 'completed_at')

    def get_lead_count(self, obj):
        return obj.leads.count()
    
    def get_active_leads_count(self, obj):
        return obj.campaignlead_set.filter(status='ACTIVE').count()
    
    def get_open_rate(self, obj):
        if obj.total_sent > 0:
            return round((obj.total_opened / obj.total_sent) * 100, 2)
        return 0
    
    def get_reply_rate(self, obj):
        if obj.total_sent > 0:
            return round((obj.total_replied / obj.total_sent) * 100, 2)
        return 0
    
    def get_meeting_rate(self, obj):
        if obj.total_sent > 0:
            return round((obj.total_meetings_booked / obj.total_sent) * 100, 2)
        return 0


class CampaignLeadSerializer(serializers.ModelSerializer):
    """
    Serializer for tracking lead progress through campaigns.
    """
    lead_name = serializers.CharField(source='lead.get_full_name', read_only=True)
    lead_email = serializers.EmailField(source='lead.email', read_only=True)
    lead_company = serializers.CharField(source='lead.company', read_only=True)
    current_step_name = serializers.SerializerMethodField()
    
    class Meta:
        model = CampaignLead
        fields = ('id', 'lead', 'lead_name', 'lead_email', 'lead_company',
                 'status', 'current_step', 'current_step_name', 'current_step_order',
                 'next_scheduled_at', 'total_sent', 'total_opened', 'total_clicked',
                 'has_replied', 'added_at', 'updated_at', 'completed_at')
        read_only_fields = ('id', 'lead_name', 'lead_email', 'lead_company',
                          'current_step_name', 'added_at', 'updated_at', 'completed_at')
    
    def get_current_step_name(self, obj):
        if obj.current_step:
            return f"Step {obj.current_step.order}: {obj.current_step.step_type}"
        return None


class CampaignCreateSerializer(serializers.ModelSerializer):
    """
    Simplified serializer for creating campaigns. 'id' is included (and
    read-only) even though this is the "simple" serializer, because the
    create response is what the frontend uses to immediately open the new
    campaign's detail view - without it, that response has no id to open.
    """
    class Meta:
        model = Campaign
        fields = ('id', 'name', 'description', 'primary_channel', 'daily_limit',
                 'time_zone', 'send_window_start', 'send_window_end',
                 'enable_ab_test', 'ab_test_split')
        read_only_fields = ('id',)


class AddLeadsToCampaignSerializer(serializers.Serializer):
    """
    Serializer for bulk adding leads to a campaign.
    """
    lead_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True
    )
    sequence_variant = serializers.ChoiceField(
        choices=['A', 'B'],
        required=False
    )