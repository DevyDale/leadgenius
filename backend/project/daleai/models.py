"""
Dale AI - The Intelligent Background Assistant
Tracks insights, recommendations, actions, and learning for the AI assistant
"""
from django.db import models
from django.contrib.auth import get_user_model
from accounts.models import Tenant
from lead.models import Lead
from campaign.models import Campaign, CampaignStep

User = get_user_model()


class DaleInsight(models.Model):
    """
    Stores AI-generated insights and recommendations for users.
    These appear in the dashboard AI panel and as notifications.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='dale_insights')
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True,
                            related_name='dale_insights',
                            help_text="Specific user this insight is for, or null for tenant-wide")
    
    INSIGHT_TYPE_CHOICES = [
        ('LEAD_PRIORITY', 'Priority Lead Recommendation'),
        ('CAMPAIGN_OPT', 'Campaign Optimization'),
        ('SEND_TIME', 'Send Time Recommendation'),
        ('MESSAGE_IMPROVE', 'Message Improvement Suggestion'),
        ('CHANNEL_SWITCH', 'Channel Switch Recommendation'),
        ('AB_TEST_RESULT', 'A/B Test Result'),
        ('ENGAGEMENT_DROP', 'Engagement Drop Alert'),
        ('REPLY_OPPORTUNITY', 'High-Value Reply Detected'),
        ('MEETING_PREP', 'Meeting Preparation'),
        ('SEQUENCE_ADJUST', 'Sequence Adjustment'),
        ('DATA_QUALITY', 'Data Quality Issue'),
        ('COMPLIANCE', 'Compliance Alert'),
    ]
    insight_type = models.CharField(max_length=30, choices=INSIGHT_TYPE_CHOICES)
    
    PRIORITY_CHOICES = [
        ('LOW', 'Low'),
        ('MEDIUM', 'Medium'),
        ('HIGH', 'High'),
        ('CRITICAL', 'Critical'),
    ]
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES)
    
    # Content
    title = models.CharField(max_length=200)
    message = models.TextField()
    action_text = models.CharField(max_length=100, blank=True, help_text="e.g., 'Optimize Now', 'View Lead'")
    action_url = models.CharField(max_length=200, blank=True, help_text="Where to navigate when clicked")
    
    # Context References
    related_lead = models.ForeignKey(Lead, on_delete=models.CASCADE, null=True, blank=True)
    related_campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, null=True, blank=True)
    related_step = models.ForeignKey(CampaignStep, on_delete=models.CASCADE, null=True, blank=True)
    
    # Metadata
    metadata = models.JSONField(null=True, blank=True, help_text="Additional context data")
    
    # Status
    is_read = models.BooleanField(default=False)
    is_actioned = models.BooleanField(default=False)
    is_dismissed = models.BooleanField(default=False)
    
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    actioned_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', 'is_read', '-created_at']),
            models.Index(fields=['user', 'is_read', '-created_at']),
            models.Index(fields=['priority', '-created_at']),
            models.Index(fields=['insight_type', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.insight_type}: {self.title} - {self.tenant.name}"


class DaleAction(models.Model):
    """
    Logs every autonomous action taken by Dale AI.
    Provides audit trail and learning data.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='dale_actions')
    insight = models.ForeignKey(DaleInsight, on_delete=models.SET_NULL, null=True, blank=True,
                               help_text="The insight that triggered this action")
    
    ACTION_TYPE_CHOICES = [
        ('LEAD_SCORE', 'Lead Scoring'),
        ('LEAD_ENRICH', 'Lead Enrichment'),
        ('MESSAGE_GENERATE', 'Message Generation'),
        ('MESSAGE_PERSONALIZE', 'Message Personalization'),
        ('SEND_TIME_OPT', 'Send Time Optimization'),
        ('SEQUENCE_OPT', 'Sequence Optimization'),
        ('REPLY_ANALYZE', 'Reply Analysis'),
        ('REPLY_GENERATE', 'Auto-Reply Generation'),
        ('MEETING_BOOK', 'Meeting Booking'),
        ('AB_TEST_ANALYZE', 'A/B Test Analysis'),
        ('CHANNEL_SELECT', 'Channel Selection'),
        ('LEAD_QUALIFY', 'Lead Qualification'),
        ('ESCALATE_HUMAN', 'Escalated to Human'),
        ('UNSUBSCRIBE', 'Auto-Unsubscribe'),
    ]
    action_type = models.CharField(max_length=30, choices=ACTION_TYPE_CHOICES)
    
    # Context
    related_lead = models.ForeignKey(Lead, on_delete=models.CASCADE, null=True, blank=True)
    related_campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, null=True, blank=True)
    
    # Action Details
    input_data = models.JSONField(null=True, blank=True, help_text="Input data for the action")
    output_data = models.JSONField(null=True, blank=True, help_text="Result/output of the action")
    
    # AI Model Info
    model_used = models.CharField(max_length=50, blank=True, help_text="e.g., LLaMA-2-7B, GPT4All")
    confidence_score = models.FloatField(null=True, blank=True, help_text="0.0 to 1.0")
    
    # Outcome
    is_success = models.BooleanField(default=False)
    error_message = models.TextField(blank=True)
    
    # Performance Tracking
    processing_time_ms = models.IntegerField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', '-created_at']),
            models.Index(fields=['action_type', '-created_at']),
            models.Index(fields=['related_lead', '-created_at']),
            models.Index(fields=['related_campaign', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.action_type} - {self.tenant.name} at {self.created_at}"


class DaleLearning(models.Model):
    """
    Stores feedback and learning data to improve Dale AI recommendations over time.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='dale_learning')
    
    LEARNING_TYPE_CHOICES = [
        ('CAMPAIGN_OUTCOME', 'Campaign Performance Outcome'),
        ('MESSAGE_EFFECTIVENESS', 'Message Effectiveness'),
        ('SEND_TIME_RESULT', 'Send Time Result'),
        ('CHANNEL_PERFORMANCE', 'Channel Performance'),
        ('LEAD_CONVERSION', 'Lead Conversion'),
        ('USER_FEEDBACK', 'User Feedback'),
        ('AB_TEST_WINNER', 'A/B Test Winner'),
    ]
    learning_type = models.CharField(max_length=30, choices=LEARNING_TYPE_CHOICES)
    
    # What was recommended/predicted
    recommendation_data = models.JSONField(help_text="What Dale AI recommended")
    
    # What actually happened
    actual_outcome = models.JSONField(help_text="Actual result/outcome")
    
    # Performance Metrics
    success_rate = models.FloatField(null=True, blank=True)
    conversion_rate = models.FloatField(null=True, blank=True)
    engagement_score = models.FloatField(null=True, blank=True)
    
    # References
    related_campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, null=True, blank=True)
    related_action = models.ForeignKey(DaleAction, on_delete=models.SET_NULL, null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', 'learning_type', '-created_at']),
            models.Index(fields=['related_campaign', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.learning_type} - {self.tenant.name}"


class DaleConversation(models.Model):
    """
    Tracks conversations/interactions between users and Dale AI assistant.
    Used for chat history and context maintenance.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='dale_conversations')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dale_conversations')
    
    session_id = models.CharField(max_length=100, db_index=True, 
                                  help_text="Groups related messages in a conversation")
    
    ROLE_CHOICES = [
        ('USER', 'User'),
        ('DALE', 'Dale AI'),
        ('SYSTEM', 'System'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    
    message = models.TextField()
    
    # Context
    context_data = models.JSONField(null=True, blank=True, 
                                   help_text="Page context, related entities, etc.")
    
    # For Dale's responses
    confidence = models.FloatField(null=True, blank=True)
    sources = models.JSONField(null=True, blank=True, help_text="Data sources used for response")
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['session_id', 'created_at']
        indexes = [
            models.Index(fields=['session_id', 'created_at']),
            models.Index(fields=['user', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.role}: {self.message[:50]}..."


class DaleConfiguration(models.Model):
    """
    Stores Dale AI configuration and preferences per tenant/user.
    """
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name='dale_config')
    
    # Feature Toggles
    enable_proactive_suggestions = models.BooleanField(default=True)
    enable_auto_optimization = models.BooleanField(default=True)
    enable_voice_assistant = models.BooleanField(default=False)
    enable_auto_replies = models.BooleanField(default=False)
    
    # Notification Preferences
    notification_frequency = models.CharField(max_length=20, 
                                             choices=[
                                                 ('REALTIME', 'Real-time'),
                                                 ('HOURLY', 'Hourly Digest'),
                                                 ('DAILY', 'Daily Digest'),
                                                 ('WEEKLY', 'Weekly Summary'),
                                             ], default='REALTIME')
    
    min_priority_notify = models.CharField(max_length=10,
                                          choices=DaleInsight.PRIORITY_CHOICES, default='MEDIUM')
    
    # Language & Tone
    language = models.CharField(max_length=10, help_text="ISO language code", default='en')
    tone = models.CharField(max_length=20,
                           choices=[
                               ('PROFESSIONAL', 'Professional'),
                               ('CASUAL', 'Casual'),
                               ('FRIENDLY', 'Friendly'),
                               ('TECHNICAL', 'Technical'),
                           ], default='PROFESSIONAL')
    
    # AI Model Preferences
    preferred_model = models.CharField(max_length=50, help_text="Default AI model to use", default='llama-2-7b')
    
    # Learning & Optimization
    enable_learning = models.BooleanField(default=True, help_text="Allow Dale to learn from outcomes")
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"Dale Config - {self.tenant.name}"


class DaleMetric(models.Model):
    """
    Tracks Dale AI performance metrics and system health.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='dale_metrics')
    
    METRIC_TYPE_CHOICES = [
        ('RESPONSE_TIME', 'Response Time'),
        ('ACCURACY', 'Prediction Accuracy'),
        ('USER_SATISFACTION', 'User Satisfaction'),
        ('ACTION_SUCCESS_RATE', 'Action Success Rate'),
        ('RECOMMENDATION_ACCEPTANCE', 'Recommendation Acceptance Rate'),
    ]
    metric_type = models.CharField(max_length=30, choices=METRIC_TYPE_CHOICES)
    
    value = models.FloatField()
    unit = models.CharField(max_length=20, help_text="e.g., 'ms', '%', 'score'")
    
    # Time period
    period_start = models.DateTimeField()
    period_end = models.DateTimeField()
    
    metadata = models.JSONField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', 'metric_type', '-created_at']),
            models.Index(fields=['period_start', 'period_end']),
        ]
    
    def __str__(self):
        return f"{self.metric_type}: {self.value}{self.unit} - {self.tenant.name}"
