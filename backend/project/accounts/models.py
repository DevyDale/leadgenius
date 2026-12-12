
from django.db import models
from django.conf import settings
import pyotp
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.utils import timezone

User = get_user_model()

# 2FA Model
class UserTOTP(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='totp')
    secret = models.CharField(max_length=32)
    enabled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def get_uri(self):
        return pyotp.totp.TOTP(self.secret).provisioning_uri(name=self.user.email, issuer_name="LeadGenius")

# Integration config (simple key-value for now)
class IntegrationConfig(models.Model):
    tenant = models.ForeignKey('Tenant', on_delete=models.CASCADE, related_name='integrations')
    name = models.CharField(max_length=64)
    config = models.JSONField(default=dict)
    enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

# Account deletion request
class AccountDeletionRequest(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    requested_at = models.DateTimeField(auto_now_add=True)
    confirmed = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)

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

    is_active = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    trial_ends_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Free trial end date. Set at signup; billing/BillingStatusView "
                   "treats a tenant with no paid Subscription as 'on trial' until this passes."
    )

    def __str__(self):
        return self.name

    @property
    def is_on_trial(self):
        return bool(self.trial_ends_at and self.trial_ends_at > timezone.now() and not getattr(self, 'subscription', None))

    @property
    def trial_days_left(self):
        if not self.trial_ends_at:
            return 0
        return max(0, (self.trial_ends_at - timezone.now()).days)

    class Meta:
        verbose_name = "Business Account (Tenant)"


class Subscription(models.Model):
    """
    Subscription plan for a Tenant. Each Tenant can have one subscription -
    the actual pricing (base price, per-location increment, feature list)
    lives in accounts/pricing.py, not here; this model only tracks which
    tier a tenant is on and what Stripe currently reports about it.
    """
    PLAN_CHOICES = [
        ('starter', 'Starter'),
        ('growth', 'Growth'),
        ('scale', 'Scale'),
    ]

    # Mirrors Stripe's own subscription status vocabulary, since this field
    # is only ever set from what a verified Stripe webhook event reports -
    # our database never decides "payment succeeded, therefore active" on
    # its own (see StripeWebhook). 'past_due' means Stripe couldn't collect
    # payment but hasn't cancelled yet; 'cancelled' covers both an explicit
    # cancellation and Stripe giving up after repeated failures.
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('past_due', 'Past due'),
        ('cancelled', 'Cancelled'),
    ]

    tenant = models.OneToOneField(
        Tenant,
        on_delete=models.CASCADE,
        related_name='subscription'
    )
    plan = models.CharField(max_length=10, choices=PLAN_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='active')
    # The location count this subscription is currently billed for - not
    # necessarily equal to tenant.businesses.count() at every instant, since
    # adding a business past this number requires the owner to confirm the
    # resulting price change first (see BusinessViewSet.perform_create).
    location_count = models.PositiveIntegerField(default=1)
    # 'month' or 'year' (yearly = ten months' price, accounts/pricing.py).
    billing_interval = models.CharField(max_length=5, default='month',
                                        choices=[('month', 'Monthly'), ('year', 'Yearly')])
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    stripe_subscription_id = models.CharField(max_length=100, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    # True once the owner has requested cancellation - Stripe still
    # considers the subscription 'active' (status stays 'active') until
    # current_period_end actually passes, so this needs its own field
    # rather than overloading status: the billing page shows "Cancels on
    # <date>" instead of "Renews automatically" while this is true, and
    # offers "Resume subscription" instead of "Cancel subscription".
    cancel_at_period_end = models.BooleanField(default=False)
    # The `created` timestamp of the most recent Stripe webhook event that
    # actually changed this record - Stripe does not guarantee delivery
    # order, so without this a stale "subscription.updated" event (status
    # still "active") arriving after a newer "subscription.deleted" event
    # would silently resurrect a cancelled subscription. Any status-mutating
    # handler in StripeWebhook must check this before applying an event and
    # skip (not error - the event isn't invalid, just superseded) anything
    # older than what's already been applied.
    last_stripe_event_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.tenant.name} - {self.get_plan_display()} ({self.status})"

    @property
    def is_active(self):
        return self.status == 'active'

    def daily_email_limit(self):
        """
        Dead code from the old outbound-campaign product (unused - nothing
        in the live receptionist product calls this) - keys renamed to
        match the current plan ids while this file's already being touched.
        """
        return {
            'starter': 100,
            'growth': 500,
            'scale': 9999
        }.get(self.plan, 100)


class TenantMembership(models.Model):
    """
    Membership of a User in a Tenant (Client account), beyond just the owner.
    Created automatically for the owner on Tenant creation; created for
    teammates when they accept a TenantInvite.
    """
    ROLE_CHOICES = [
        ('OWNER', 'Owner'),
        ('ADMIN', 'Admin'),
        ('MEMBER', 'Member'),
    ]

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tenant_memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='MEMBER')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('tenant', 'user')

    def __str__(self):
        return f"{self.user} - {self.tenant.name} ({self.role})"


class TenantInvite(models.Model):
    """
    A pending invitation for someone to join a Tenant (Client account) as a teammate.
    """
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('ACCEPTED', 'Accepted'),
        ('REVOKED', 'Revoked'),
    ]

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='invites')
    email = models.EmailField()
    role = models.CharField(max_length=10, choices=TenantMembership.ROLE_CHOICES, default='MEMBER')
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sent_invites')
    token = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Invite {self.email} -> {self.tenant.name} ({self.status})"


# Bumped whenever the documents in frontend/static/html/terms.html materially
# change; TermsAcceptance rows record which version a user agreed to, per
# that document's own "Changes to These Terms" section.
CURRENT_TERMS_VERSION = "v1.0-2026-09-28"


class TermsAcceptance(models.Model):
    """
    A timestamped record that a user checked "I agree to the Terms of
    Service and Privacy Policy" at signup — see terms.html's "How These
    Documents Are Used at Signup". One row per acceptance event, so
    re-accepting a later version doesn't erase the history of the earlier one.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='terms_acceptances')
    version = models.CharField(max_length=32, default=CURRENT_TERMS_VERSION)
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['-accepted_at']

    def __str__(self):
        return f"{self.user} accepted terms {self.version} at {self.accepted_at}"

class DeviceToken(models.Model):
    """Independent, revocable API login for each browser or mobile device."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='device_tokens')
    key = models.CharField(max_length=64, unique=True)
    user_agent = models.CharField(max_length=300, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    last_activity = models.DateTimeField(default=timezone.now)


PASSWORD_RESET_TOKEN_LIFETIME = timezone.timedelta(hours=1)


class PasswordResetToken(models.Model):
    """
    A one-time, time-limited token emailed to a user who requests a
    password reset. Deliberately its own model rather than reusing
    DeviceToken/Token - those are login credentials, this is a short-lived
    proof of email ownership that expires and gets marked used_at once
    spent, and multiple outstanding tokens for the same user are fine
    (e.g. clicking "forgot password" twice) since each is checked
    independently.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='password_reset_tokens')
    token = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    def is_valid(self):
        return self.used_at is None and self.created_at >= timezone.now() - PASSWORD_RESET_TOKEN_LIFETIME

    def __str__(self):
        return f"Password reset token for {self.user} (created {self.created_at})"


class EmailVerification(models.Model):
    """
    Tracks whether a user has proven ownership of the email address they
    registered with. Deliberately informational rather than a login gate -
    login, trial, and billing all still work for an unverified address, so
    this can't accidentally lock anyone out; it exists so the account/
    trial-abuse story (a real gap - see product notes) has something to
    build on, and so Settings can show a clear "verify your email" prompt.
    """
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='email_verification')
    token = models.CharField(max_length=64, unique=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Deliberately not auto_now_add - that would stamp "now" the instant the
    # row is created (e.g. by get_or_create in resend_verification_email)
    # even though registration's own send hasn't gone through this field at
    # all, which would make the very first resend look like a repeat and
    # 429 immediately. None means "no resend has happened yet".
    last_sent_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_verified(self):
        return self.verified_at is not None

    def __str__(self):
        return f"Email verification for {self.user} ({'verified' if self.is_verified else 'pending'})"
