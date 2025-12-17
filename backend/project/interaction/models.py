from django.db import models
from django.contrib.postgres.fields import ArrayField

from campaign.models import Campaign, CampaignStep
from lead.models import Lead


class Interaction(models.Model):
    """
    Logs every message sent, received, and any autonomous action taken.
    Enhanced with AI reply parsing and meeting booking capabilities.
    """
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='interactions')
    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, null=True, blank=True)
    campaign_step = models.ForeignKey(CampaignStep, on_delete=models.SET_NULL, null=True, blank=True)
    
    DIRECTION_CHOICES = [('OUTBOUND', 'Outbound'), ('INBOUND', 'Inbound')]
    direction = models.CharField(max_length=10, choices=DIRECTION_CHOICES)
    
    CHANNEL_CHOICES = [
        ('EMAIL', 'Email'),
        ('SMS', 'SMS'),
        ('WHATSAPP', 'WhatsApp'),
        ('LINKEDIN', 'LinkedIn'),
        ('VOICE', 'Voice'),
    ]
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    
    # Message Content
    subject = models.CharField(max_length=300, blank=True)
    message_text = models.TextField()
    message_html = models.TextField(blank=True, help_text="HTML version for emails")
    
    # AI Analysis (for inbound messages)
    ai_sentiment = models.CharField(max_length=20, blank=True, 
                                    choices=[('POSITIVE', 'Positive'), ('NEUTRAL', 'Neutral'), 
                                            ('NEGATIVE', 'Negative'), ('INTERESTED', 'Interested')])
    ai_intent = models.CharField(max_length=50, blank=True, 
                                 help_text="e.g., 'meeting_request', 'objection', 'question'")
    ai_summary = models.TextField(blank=True, help_text="AI-generated summary of the message")
    ai_suggested_reply = models.TextField(blank=True)
    
    # Meeting Booking
    meeting_requested = models.BooleanField()
    meeting_booked = models.BooleanField()
    meeting_datetime = models.DateTimeField(null=True, blank=True)
    calendar_event_id = models.CharField(max_length=200, blank=True)
    
    # Tracking & Delivery
    is_success = models.BooleanField()
    is_delivered = models.BooleanField()
    is_opened = models.BooleanField()
    is_clicked = models.BooleanField()
    
    opened_at = models.DateTimeField(null=True, blank=True)
    clicked_at = models.DateTimeField(null=True, blank=True)
    
    # External IDs
    external_id = models.CharField(max_length=200, blank=True, 
                                   help_text="ID from email provider, Twilio, etc.")
    thread_id = models.CharField(max_length=200, blank=True, db_index=True,
                                help_text="For grouping related messages")
    
    # Error Handling
    error_message = models.TextField(blank=True)
    bounce_type = models.CharField(max_length=20, blank=True, 
                                   choices=[('HARD', 'Hard Bounce'), ('SOFT', 'Soft Bounce')])
    
    # Metadata
    metadata = models.JSONField(null=True, blank=True)
    
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['lead', '-timestamp']),
            models.Index(fields=['campaign', '-timestamp']),
            models.Index(fields=['direction', 'channel']),
            models.Index(fields=['thread_id']),
        ]

    def __str__(self):
        return f"{self.direction} {self.channel} - {self.lead.email} at {self.timestamp}"


class AIReplyAction(models.Model):
    """
    Tracks autonomous AI actions taken in response to inbound messages.
    """
    interaction = models.ForeignKey(Interaction, on_delete=models.CASCADE, related_name='ai_actions')
    
    ACTION_CHOICES = [
        ('REPLY_SENT', 'Reply Sent'),
        ('MEETING_BOOKED', 'Meeting Booked'),
        ('LEAD_QUALIFIED', 'Lead Qualified'),
        ('FOLLOW_UP_SCHEDULED', 'Follow-up Scheduled'),
        ('HUMAN_ESCALATION', 'Escalated to Human'),
        ('UNSUBSCRIBED', 'Unsubscribed'),
    ]
    action_type = models.CharField(max_length=30, choices=ACTION_CHOICES)
    
    details = models.TextField(blank=True)
    metadata = models.JSONField(null=True, blank=True)
    
    is_success = models.BooleanField()
    error_message = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.action_type} for {self.interaction.lead.email}"


class MeetingBooking(models.Model):
    """
    Tracks meetings booked through the AI system.
    """
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='meetings')
    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, null=True, blank=True)
    interaction = models.ForeignKey(Interaction, on_delete=models.SET_NULL, null=True, blank=True)
    
    tenant = models.ForeignKey('accounts.Tenant', on_delete=models.CASCADE)
    
    # Meeting Details
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    meeting_datetime = models.DateTimeField()
    duration_minutes = models.IntegerField()
    timezone = models.CharField(max_length=50, blank=True)
    
    # Attendees
    attendee_email = models.EmailField()
    attendee_name = models.CharField(max_length=200)
    host_email = models.EmailField()
    
    # Calendar Integration
    calendar_provider = models.CharField(max_length=20, 
                                        choices=[('GOOGLE', 'Google Calendar'), 
                                                ('OUTLOOK', 'Outlook'), 
                                                ('CALENDLY', 'Calendly')])
    calendar_event_id = models.CharField(max_length=200, unique=True)
    calendar_link = models.URLField()
    
    # Status
    STATUS_CHOICES = [
        ('SCHEDULED', 'Scheduled'),
        ('CONFIRMED', 'Confirmed'),
        ('CANCELLED', 'Cancelled'),
        ('COMPLETED', 'Completed'),
        ('NO_SHOW', 'No Show'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    
    # Reminders
    reminder_sent = models.BooleanField()
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['meeting_datetime']
        indexes = [
            models.Index(fields=['tenant', 'meeting_datetime']),
            models.Index(fields=['status', 'meeting_datetime']),
        ]
    
    def __str__(self):
        return f"Meeting with {self.attendee_name} on {self.meeting_datetime}"