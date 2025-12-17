# lead/serializers.py

from rest_framework import serializers
from .models import Lead, LeadEnrichmentLog, LeadUpload, DoNotContact

# --- 1. Lead Capture (External API/Webhook) ---

class LeadCaptureSerializer(serializers.ModelSerializer):
    """
    Serializer used by external systems (webhooks) to POST new leads.
    The tenant link will be handled in the view using the API key.
    """
    class Meta:
        model = Lead
        # Fields that an external system is expected to send
        fields = ('first_name', 'last_name', 'email', 'phone', 'company', 
                 'job_title', 'company_website', 'linkedin_url', 'source')
        
        # Ensure at least a unique identifier is required for capture
        extra_kwargs = {
            'email': {'required': True},
            'source': {'required': False, 'default': 'API/Webhook'}
        }


# --- 2. Internal Lead View (For Dashboard) ---

class LeadSerializer(serializers.ModelSerializer):
    """
    Comprehensive serializer for displaying all lead data in the dashboard.
    """
    # Calculated fields
    interaction_count = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    campaign_count = serializers.SerializerMethodField()
    last_interaction_type = serializers.SerializerMethodField()
    
    class Meta:
        model = Lead
        fields = (
            'id', 'full_name', 'first_name', 'last_name', 'email', 'phone',
            'company', 'job_title', 'company_size', 'industry', 'company_website',
            'linkedin_url', 'company_linkedin', 'location', 'timezone',
            'is_enriched', 'is_verified', 'email_verified', 'phone_verified',
            'score', 'intent_score', 'status', 'source', 'tags', 'custom_fields',
            'last_contacted', 'last_replied', 
            'total_sent', 'total_opened', 'total_clicked', 'total_replied',
            'interaction_count', 'campaign_count', 'last_interaction_type',
            'created_at', 'updated_at'
        )
        read_only_fields = ('id', 'is_enriched', 'is_verified', 'score', 'intent_score',
                          'last_contacted', 'last_replied', 'total_sent', 'total_opened',
                          'total_clicked', 'total_replied', 'created_at', 'updated_at',
                          'interaction_count', 'campaign_count', 'last_interaction_type', 'full_name')

    def get_full_name(self, obj):
        return obj.get_full_name()
    
    def get_interaction_count(self, obj):
        # Counts how many times the autonomous system has interacted with this lead
        return obj.interactions.count()
    
    def get_campaign_count(self, obj):
        # Count how many campaigns this lead is in
        return obj.campaigns.count()
    
    def get_last_interaction_type(self, obj):
        # Get the last interaction type
        last_interaction = obj.interactions.first()
        if last_interaction:
            return f"{last_interaction.direction} {last_interaction.channel}"
        return None


class LeadEnrichmentLogSerializer(serializers.ModelSerializer):
    """
    Serializer for enrichment logs.
    """
    class Meta:
        model = LeadEnrichmentLog
        fields = ('id', 'source', 'fields_enriched', 'is_success', 'error_message', 'created_at')
        read_only_fields = ('id', 'created_at')


class LeadUploadSerializer(serializers.ModelSerializer):
    """
    Serializer for tracking bulk lead uploads.
    """
    success_rate = serializers.SerializerMethodField()
    
    class Meta:
        model = LeadUpload
        fields = ('id', 'file_name', 'file_type', 'total_rows', 'imported_count', 
                 'failed_count', 'duplicate_count', 'status', 'success_rate',
                 'created_at', 'completed_at')
        read_only_fields = ('id', 'created_at', 'completed_at', 'success_rate')
    
    def get_success_rate(self, obj):
        if obj.total_rows > 0:
            return round((obj.imported_count / obj.total_rows) * 100, 2)
        return 0


class DoNotContactSerializer(serializers.ModelSerializer):
    """
    Serializer for DNC list management.
    """
    class Meta:
        model = DoNotContact
        fields = ('id', 'email', 'phone', 'reason', 'notes', 'created_at')
        read_only_fields = ('id', 'created_at')


# --- 3. Bulk Actions ---

class BulkLeadActionSerializer(serializers.Serializer):
    """
    Serializer for bulk lead actions (enrich, verify, add to campaign, etc.)
    """
    lead_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True
    )
    action = serializers.ChoiceField(
        choices=['enrich', 'verify_email', 'add_to_campaign', 'update_status', 'add_tags'],
        required=True
    )
    # Optional parameters depending on action
    campaign_id = serializers.IntegerField(required=False)
    status = serializers.CharField(required=False)
    tags = serializers.ListField(child=serializers.CharField(), required=False)