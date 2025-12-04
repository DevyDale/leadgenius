from rest_framework import serializers
from .models import Interaction

class InteractionSerializer(serializers.ModelSerializer):
    """
    Serializer for viewing history of interactions. Read-only for API exposure.
    """
    lead_email = serializers.CharField(source='lead.email', read_only=True)
    campaign_name = serializers.CharField(source='campaign.name', read_only=True)

    class Meta:
        model = Interaction
        fields = (
            'id', 'lead', 'lead_email', 'campaign', 'campaign_name', 
            'direction', 'channel', 'message_text', 'is_success', 'timestamp'
        )
        read_only_fields = fields # Interactions are only created via autonomous tasks (Celery)