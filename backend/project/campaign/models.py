# campaign/models.py
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from lead.models import Lead
from accounts.models import Tenant

class Campaign(models.Model):
    """
    Defines the automated communication workflow with multi-step sequences.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='campaigns')
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    
    CHANNEL_CHOICES = [
        ('EMAIL', 'Email'), 
        ('SMS', 'SMS'), 
        ('WHATSAPP', 'WhatsApp'), 
        ('LINKEDIN', 'LinkedIn'),
        ('VOICE', 'Voice'),
    ]
    primary_channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    
    STATUS_CHOICES = [
        ('DRAFT', 'Draft'), 
        ('ACTIVE', 'Active'), 
        ('PAUSED', 'Paused'),
        ('COMPLETED', 'Completed'),
        ('ARCHIVED', 'Archived'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='DRAFT')
    
    # Campaign Settings
    daily_limit = models.IntegerField(validators=[MinValueValidator(1)], help_text="Max contacts per day", default=100)
    time_zone = models.CharField(max_length=50, blank=True, help_text="Campaign timezone (e.g. 'America/New_York')")
    send_window_start = models.TimeField(null=True, blank=True, help_text="Start sending at (local time)")
    send_window_end = models.TimeField(null=True, blank=True, help_text="Stop sending at (local time)")
    
    # A/B Testing
    enable_ab_test = models.BooleanField(default=False)
    ab_test_split = models.IntegerField(validators=[MinValueValidator(10), MaxValueValidator(90)],
                                       help_text="Percentage for variant A (10-90%)", null=True, blank=True)
    
    # Tracking & Analytics
    total_leads = models.IntegerField(default=0)
    total_sent = models.IntegerField(default=0)
    total_delivered = models.IntegerField(default=0)
    total_opened = models.IntegerField(default=0)
    total_clicked = models.IntegerField(default=0)
    total_replied = models.IntegerField(default=0)
    total_bounced = models.IntegerField(default=0)
    total_unsubscribed = models.IntegerField(default=0)
    total_meetings_booked = models.IntegerField(default=0)
    
    # M2M Field: Which leads are currently participating in this campaign
    leads = models.ManyToManyField(Lead, through='CampaignLead', related_name='campaigns')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.name} ({self.tenant.name})"
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['tenant', 'status']),
            models.Index(fields=['status', '-created_at']),
        ]


class CampaignSequence(models.Model):
    """
    A sequence of steps within a campaign (e.g., Initial Email -> Follow-up 1 -> Follow-up 2).
    """
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name='sequences')
    
    name = models.CharField(max_length=150)
    is_default = models.BooleanField(default=False)
    
    # For A/B testing
    variant = models.CharField(max_length=1, choices=[('A', 'Variant A'), ('B', 'Variant B')])
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['campaign', 'variant']
    
    def __str__(self):
        return f"{self.campaign.name} - {self.name} (Variant {self.variant})"


class CampaignStep(models.Model):
    """
    Individual step in a campaign sequence (e.g., Email 1, Wait 2 days, Email 2).
    """
    sequence = models.ForeignKey(CampaignSequence, on_delete=models.CASCADE, related_name='steps')
    
    STEP_TYPE_CHOICES = [
        ('MESSAGE', 'Send Message'),
        ('DELAY', 'Wait/Delay'),
        ('CONDITION', 'Conditional Branch'),
    ]
    step_type = models.CharField(max_length=20, choices=STEP_TYPE_CHOICES)
    
    order = models.IntegerField()
    
    # Message Content (if step_type = MESSAGE)
    channel = models.CharField(max_length=20, choices=Campaign.CHANNEL_CHOICES, blank=True)
    subject = models.CharField(max_length=300, blank=True, help_text="For email only")
    message_template = models.TextField(blank=True, help_text="Message body with variables {{first_name}}, etc.")
    
    # Delay Settings (if step_type = DELAY)
    delay_days = models.IntegerField(null=True, blank=True)
    delay_hours = models.IntegerField(null=True, blank=True)
    
    # Conditional Logic (if step_type = CONDITION)
    condition_rules = models.JSONField(null=True, blank=True, 
                                       help_text="e.g., {'if_opened': true, 'next_step': 5}")
    
    # Tracking
    total_sent = models.IntegerField(default=0)
    total_delivered = models.IntegerField(default=0)
    total_opened = models.IntegerField(default=0)
    total_clicked = models.IntegerField(default=0)
    total_replied = models.IntegerField(default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['sequence', 'order']
        indexes = [models.Index(fields=['sequence', 'order'])]
    
    def __str__(self):
        return f"Step {self.order}: {self.step_type} - {self.sequence.campaign.name}"


class CampaignLead(models.Model):
    """
    Junction table tracking a lead's progress through a campaign.
    """
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE)
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE)
    sequence = models.ForeignKey(CampaignSequence, on_delete=models.SET_NULL, null=True)
    
    current_step = models.ForeignKey(CampaignStep, on_delete=models.SET_NULL, null=True, blank=True)
    current_step_order = models.IntegerField(default=0)
    
    STATUS_CHOICES = [
        ('QUEUED', 'Queued'),
        ('ACTIVE', 'Active'),
        ('PAUSED', 'Paused'),
        ('COMPLETED', 'Completed'),
        ('REPLIED', 'Replied'),
        ('UNSUBSCRIBED', 'Unsubscribed'),
        ('BOUNCED', 'Bounced'),
        ('FAILED', 'Failed'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='QUEUED')
    
    next_scheduled_at = models.DateTimeField(null=True, blank=True, 
                                            help_text="When to send the next message")
    
    # Tracking
    total_sent = models.IntegerField(default=0)
    total_opened = models.IntegerField(default=0)
    total_clicked = models.IntegerField(default=0)
    has_replied = models.BooleanField(default=False)
    
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        unique_together = ('campaign', 'lead')
        indexes = [
            models.Index(fields=['campaign', 'status']),
            models.Index(fields=['status', 'next_scheduled_at']),
        ]
    
    def __str__(self):
        return f"{self.lead.get_full_name()} in {self.campaign.name}"