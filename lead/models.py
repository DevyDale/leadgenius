from django.db import models

from accounts.models import Tenant


# Create your models here.

class Lead(models.Model):
    """
    Stores contact information and status for a potential customer (Lead).
    """
    # Essential Link to Multi-Tenancy
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='leads')

    # Lead Information
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True, null=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    source = models.CharField(max_length=50, default='Manual', help_text="e.g., Webhook, CSV, Campaign X")
    
    # Lead Status (for autonomous flow)
    STATUS_CHOICES = [
        ('NEW', 'New'), ('ENGAGED', 'Engaged'), ('REPLY', 'Replied'),
        ('CONVERTED', 'Converted'), ('UNSUBSCRIBED', 'Unsubscribed'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='NEW')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.tenant.name})"

    class Meta:
        verbose_name = "Potential Lead"
        # Unique constraint to prevent duplicate leads within a single tenant
        unique_together = ('tenant', 'email') 

