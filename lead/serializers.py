# lead/serializers.py

from rest_framework import serializers
from .models import Lead

# --- 1. Lead Capture (External API/Webhook) ---

class LeadCaptureSerializer(serializers.ModelSerializer):
    """
    Serializer used by external systems (webhooks) to POST new leads.
    The tenant link will be handled in the view using the API key.
    """
    class Meta:
        model = Lead
        # Fields that an external system is expected to send
        fields = ('first_name', 'last_name', 'email', 'phone', 'source')
        
        # Ensure at least a unique identifier is required for capture
        extra_kwargs = {
            'email': {'required': True},
            'source': {'required': False, 'default': 'API/Webhook'}
        }


# --- 2. Internal Lead View (For Dashboard) ---

class LeadSerializer(serializers.ModelSerializer):
    """
    Serializer for displaying all lead data in the Project dashboard.
    """
    # Placeholder for displaying related data count (e.g., number of messages sent)
    interaction_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Lead
        fields = (
            'id', 'first_name', 'last_name', 'email', 'phone', 
            'status', 'source', 'created_at', 'updated_at', 'interaction_count'
        )
        read_only_fields = ('created_at', 'updated_at', 'interaction_count')


    def get_interaction_count(self, obj):
        # Counts how many times the autonomous system has interacted with this lead
        return obj.interactions.count()