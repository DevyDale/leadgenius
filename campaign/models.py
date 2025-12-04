# campaign/models.py
from django.db import models
from lead.models import Lead
from accounts.models import Tenant # Need to import Lead

class Campaign(models.Model):
    """
    Defines the automated communication workflow.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='campaigns')
    name = models.CharField(max_length=150)
    
    CHANNEL_CHOICES = [
        ('EMAIL', 'Email'), ('SMS', 'SMS'), ('WHATSAPP', 'WhatsApp'), ('VOICE', 'Voice'),
    ]
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default='EMAIL')
    
    status = models.CharField(
        max_length=20, 
        choices=[('DRAFT', 'Draft'), ('ACTIVE', 'Active'), ('FINISHED', 'Finished')], 
        default='DRAFT'
    )
    
    message_template = models.TextField(help_text="The template for the initial message.")
    
    # M2M Field: Which leads are currently participating in this campaign
    leads = models.ManyToManyField(Lead, related_name='campaign_set', blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.tenant.name})"