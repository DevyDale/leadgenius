"""
Dale AI Serializers
Comprehensive serializers for AI insights, actions, and configuration
"""
from rest_framework import serializers
from .models import (
    DaleInsight, DaleAction, DaleLearning, 
    DaleConversation, DaleConfiguration, DaleMetric
)


class DaleInsightSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI insights and recommendations
    """
    age = serializers.SerializerMethodField()
    related_lead_name = serializers.SerializerMethodField()
    related_campaign_name = serializers.SerializerMethodField()
    
    class Meta:
        model = DaleInsight
        fields = (
            'id', 'insight_type', 'priority', 'title', 'message',
            'action_text', 'action_url', 'related_lead', 'related_lead_name',
            'related_campaign', 'related_campaign_name', 'related_step',
            'metadata', 'is_read', 'is_actioned', 'is_dismissed',
            'created_at', 'read_at', 'actioned_at', 'age'
        )
        read_only_fields = ('id', 'created_at', 'age', 'related_lead_name', 'related_campaign_name')
    
    def get_age(self, obj):
        """Calculate how long ago the insight was created"""
        from django.utils import timezone
        delta = timezone.now() - obj.created_at
        if delta.days > 0:
            return f"{delta.days}d ago"
        elif delta.seconds >= 3600:
            return f"{delta.seconds // 3600}h ago"
        else:
            return f"{delta.seconds // 60}m ago"
    
    def get_related_lead_name(self, obj):
        if obj.related_lead:
            return obj.related_lead.get_full_name()
        return None
    
    def get_related_campaign_name(self, obj):
        if obj.related_campaign:
            return obj.related_campaign.name
        return None


class DaleActionSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI actions log
    """
    processing_time_seconds = serializers.SerializerMethodField()
    
    class Meta:
        model = DaleAction
        fields = (
            'id', 'action_type', 'related_lead', 'related_campaign',
            'input_data', 'output_data', 'model_used', 'confidence_score',
            'is_success', 'error_message', 'processing_time_ms',
            'processing_time_seconds', 'created_at'
        )
        read_only_fields = ('id', 'created_at', 'processing_time_seconds')
    
    def get_processing_time_seconds(self, obj):
        if obj.processing_time_ms:
            return round(obj.processing_time_ms / 1000, 2)
        return None


class DaleLearningSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI learning data
    """
    improvement_percentage = serializers.SerializerMethodField()
    
    class Meta:
        model = DaleLearning
        fields = (
            'id', 'learning_type', 'recommendation_data', 'actual_outcome',
            'success_rate', 'conversion_rate', 'engagement_score',
            'improvement_percentage', 'related_campaign', 'related_action',
            'created_at'
        )
        read_only_fields = ('id', 'created_at', 'improvement_percentage')
    
    def get_improvement_percentage(self, obj):
        """Calculate improvement if we have both success rate and conversion rate"""
        if obj.success_rate and obj.conversion_rate:
            return round(((obj.conversion_rate - obj.success_rate) / obj.success_rate) * 100, 2)
        return None


class DaleConversationSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI conversation history
    """
    user_name = serializers.SerializerMethodField()
    
    class Meta:
        model = DaleConversation
        fields = (
            'id', 'session_id', 'role', 'message', 'context_data',
            'confidence', 'sources', 'user_name', 'created_at'
        )
        read_only_fields = ('id', 'created_at', 'user_name')
    
    def get_user_name(self, obj):
        if obj.user:
            return obj.user.get_full_name() or obj.user.username
        return None


class DaleConfigurationSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI configuration
    """
    class Meta:
        model = DaleConfiguration
        fields = (
            'id', 'enable_proactive_suggestions', 'enable_auto_optimization',
            'enable_voice_assistant', 'enable_auto_replies',
            'notification_frequency', 'min_priority_notify',
            'language', 'tone', 'preferred_model', 'enable_learning',
            'created_at', 'updated_at'
        )
        read_only_fields = ('id', 'created_at', 'updated_at')


class DaleMetricSerializer(serializers.ModelSerializer):
    """
    Serializer for Dale AI performance metrics
    """
    formatted_value = serializers.SerializerMethodField()
    
    class Meta:
        model = DaleMetric
        fields = (
            'id', 'metric_type', 'value', 'unit', 'formatted_value',
            'period_start', 'period_end', 'metadata', 'created_at'
        )
        read_only_fields = ('id', 'created_at', 'formatted_value')
    
    def get_formatted_value(self, obj):
        """Format value with unit for display"""
        return f"{obj.value}{obj.unit}"


class DaleInsightActionSerializer(serializers.Serializer):
    """
    Serializer for acting on Dale insights (mark as read, dismissed, actioned)
    """
    action = serializers.ChoiceField(
        choices=['read', 'dismiss', 'action'],
        required=True
    )
    insight_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True
    )


class DaleAskSerializer(serializers.Serializer):
    """
    Serializer for asking Dale AI questions
    """
    question = serializers.CharField(max_length=1000, required=True)
    context = serializers.JSONField(required=False, help_text="Additional context for the question")
    session_id = serializers.CharField(max_length=100, required=False)


class DaleRecommendationRequestSerializer(serializers.Serializer):
    """
    Serializer for requesting specific Dale AI recommendations
    """
    type = serializers.ChoiceField(
        choices=[
            'lead_priority', 'campaign_optimization', 'send_time',
            'message_improvement', 'channel_recommendation'
        ],
        required=True
    )
    entity_id = serializers.IntegerField(required=False, help_text="ID of lead, campaign, etc.")
    params = serializers.JSONField(required=False)
