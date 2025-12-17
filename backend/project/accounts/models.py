from django.db import models
from django.conf import settings

class Tenant(models.Model):
    """
    Represents one business/client using the LeadGenius system.
    All system data (Leads, Campaigns, etc.) belongs to a Tenant.
    """
    name = models.CharField(
        max_length=100, 
        unique=True, 
        help_text="Business name of the tenant."
    )
    
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.PROTECT, 
        related_name='tenants',
        help_text="The main user linked to this Tenant account."
    )
    
    api_key = models.CharField(
        max_length=64, 
        unique=True, 
        blank=True, 
        null=True, 
        help_text="Unique key for external system API access (e.g., Lead Capture)."
    )

    brevo_subaccount_id = models.CharField(
        max_length=255, 
        blank=True, 
        null=True
    )
    
    brevo_api_key = models.CharField(
        max_length=255, 
        blank=True, 
        null=True
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Business Account (Tenant)"


class Subscription(models.Model):
    """
    Subscription plan for a Tenant. Each Tenant can have one active subscription.
    """
    PLAN_CHOICES = [
        ('basic', 'Basic ($99/mo)'),
        ('gold', 'Gold ($299/mo)'),
        ('platinum', 'Platinum ($799/mo)'),
    ]
    
    tenant = models.OneToOneField(
        Tenant, 
        on_delete=models.CASCADE, 
        related_name='subscription'
    )
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES, default='basic')
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    stripe_subscription_id = models.CharField(max_length=100, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.tenant.name} - {self.get_plan_display()}"

    def daily_email_limit(self):
        """
        Returns the maximum number of emails allowed per day for this plan.
        """
        return {
            'basic': 100,
            'gold': 500,
            'platinum': 9999
        }.get(self.plan, 100)