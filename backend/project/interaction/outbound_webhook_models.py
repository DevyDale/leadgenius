from django.db import models
from django.conf import settings

class OutboundWebhook(models.Model):
    """
    Stores outbound webhook endpoints and configuration for tenants.
    """
    EVENT_CHOICES = [
        ("lead_reply", "Lead Reply"),
        ("campaign_sent", "Campaign Sent"),
        ("lead_created", "Lead Created"),
        ("interaction_created", "Interaction Created"),
    ]
    tenant = models.ForeignKey('accounts.Tenant', on_delete=models.CASCADE, related_name='outbound_webhooks')
    url = models.URLField()
    event = models.CharField(max_length=50, choices=EVENT_CHOICES)
    is_active = models.BooleanField(default=True)
    secret = models.CharField(max_length=128, blank=True, help_text="Optional secret for signing webhook payloads.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Webhook for {self.tenant} - {self.event} -> {self.url}"
