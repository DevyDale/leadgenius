from rest_framework import serializers
from .models import Campaign

class CampaignSerializer(serializers.ModelSerializer):
    """
    Serializer for creating and viewing Campaigns.
    """
    lead_count = serializers.SerializerMethodField()

    class Meta:
        model = Campaign
        # Exclude the 'leads' M2M field for creation/update in Phase 1
        fields = ('id', 'name', 'channel', 'status', 'message_template', 'created_at', 'lead_count')
        read_only_fields = ('lead_count', 'created_at')

    def get_lead_count(self, obj):
        # Counts the number of leads assigned to this campaign
        return obj.leads.count()