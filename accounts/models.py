# accounts/models.py
from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _

class Tenant(models.Model):
    """
    Represents one business/client using the Project system (Lead Genius). 
    All system data (Leads, Campaigns) belongs to a Tenant.
    """
    name = models.CharField(max_length=100, unique=True, help_text="Business name of the tenant.")
    
    # Link to the User who owns/manages this Tenant account
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.PROTECT, 
        related_name='tenants',
        help_text="The main user linked to this Tenant account."
    )
    
    # API Key for external lead capture (Webhooks)
    api_key = models.CharField(
        max_length=64, 
        unique=True, 
        blank=True, 
        null=True, 
        help_text="Unique key for external system API access (e.g., Lead Capture)."
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Business Account (Tenant)"