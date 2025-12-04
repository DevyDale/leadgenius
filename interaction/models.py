from django.db import models

from campaign.models import Campaign
from lead.models import Lead

# Create your models here.

class Interaction(models.Model):
    """
    Logs every message sent, received, and any autonomous action taken.
    """
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='interactions')
    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, null=True)
    
    DIRECTION_CHOICES = [('OUTBOUND', 'Outbound'), ('INBOUND', 'Inbound')]
    direction = models.CharField(max_length=10, choices=DIRECTION_CHOICES)
    
    channel = models.CharField(max_length=20, choices=Campaign.CHANNEL_CHOICES)
    message_text = models.TextField()
    
    # Tracking
    is_success = models.BooleanField(default=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.direction} on {self.channel} for {self.lead.email}"