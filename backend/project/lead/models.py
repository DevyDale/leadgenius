from django.db import models
from django.core.validators import URLValidator

from accounts.models import Tenant


# Create your models here.

class Lead(models.Model):
    """
    Stores contact information and status for a potential customer (Lead).
    Enhanced with enrichment, verification, and scoring capabilities.
    """
    # Essential Link to Multi-Tenancy
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='leads')

    # Basic Lead Information
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True, null=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    
    # Company Information
    company = models.CharField(max_length=200, blank=True)
    job_title = models.CharField(max_length=150, blank=True)
    company_size = models.CharField(max_length=50, blank=True, help_text="e.g., 10-50, 50-200, 200-1000")
    industry = models.CharField(max_length=100, blank=True)
    company_website = models.URLField(blank=True, validators=[URLValidator()])
    
    # Enrichment Data
    linkedin_url = models.URLField(blank=True, validators=[URLValidator()])
    company_linkedin = models.URLField(blank=True, validators=[URLValidator()])
    location = models.CharField(max_length=200, blank=True)
    timezone = models.CharField(max_length=50, blank=True)
    
    # Enrichment & Verification Status
    is_enriched = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)
    email_verified = models.BooleanField(default=False)
    phone_verified = models.BooleanField(default=False)
    
    # Lead Scoring (0-100)
    score = models.IntegerField(default=0, help_text="AI-generated lead quality score (0-100)")
    intent_score = models.IntegerField(default=0, help_text="Buying intent score (0-100)")
    
    # Lead Metadata
    source = models.CharField(max_length=50, blank=True, help_text="e.g., Webhook, CSV, LinkedIn, API")
    tags = models.JSONField(null=True, blank=True, help_text="Custom tags for filtering")
    custom_fields = models.JSONField(null=True, blank=True, help_text="Additional custom data")
    
    # Lead Status (for autonomous flow)
    STATUS_CHOICES = [
        ('NEW', 'New'), 
        ('ENRICHING', 'Enriching'),
        ('READY', 'Ready'),
        ('ENGAGED', 'Engaged'), 
        ('REPLY', 'Replied'),
        ('MEETING_BOOKED', 'Meeting Booked'),
        ('CONVERTED', 'Converted'), 
        ('UNSUBSCRIBED', 'Unsubscribed'),
        ('DNC', 'Do Not Contact'),
        ('BOUNCED', 'Bounced'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='NEW')
    
    # Engagement Tracking
    last_contacted = models.DateTimeField(null=True, blank=True)
    last_replied = models.DateTimeField(null=True, blank=True)
    total_sent = models.IntegerField(default=0)
    total_opened = models.IntegerField(default=0)
    total_clicked = models.IntegerField(default=0)
    total_replied = models.IntegerField(default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.company or 'Unknown'}) - {self.tenant.name}"

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()
    
    def update_engagement(self, action):
        """Update engagement metrics based on action"""
        if action == 'sent':
            self.total_sent += 1
            self.last_contacted = models.functions.Now()
        elif action == 'opened':
            self.total_opened += 1
        elif action == 'clicked':
            self.total_clicked += 1
        elif action == 'replied':
            self.total_replied += 1
            self.last_replied = models.functions.Now()
            self.status = 'REPLY'
        self.save(update_fields=['total_sent', 'total_opened', 'total_clicked', 'total_replied', 'last_contacted', 'last_replied', 'status', 'updated_at'])

    class Meta:
        verbose_name = "Lead"
        verbose_name_plural = "Leads"
        # Unique constraint to prevent duplicate leads within a single tenant
        unique_together = ('tenant', 'email')
        indexes = [
            models.Index(fields=['tenant', 'status']),
            models.Index(fields=['tenant', 'score']),
            models.Index(fields=['email']),
            models.Index(fields=['company']),
        ]


class LeadEnrichmentLog(models.Model):
    """
    Tracks enrichment attempts and results for leads.
    """
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='enrichment_logs')
    
    ENRICHMENT_SOURCES = [
        ('CLEARBIT', 'Clearbit'),
        ('HUNTER', 'Hunter.io'),
        ('APOLLO', 'Apollo.io'),
        ('LINKEDIN', 'LinkedIn Scraper'),
        ('NEVERBOUNCE', 'NeverBounce'),
        ('INTERNAL_AI', 'Internal AI'),
    ]
    source = models.CharField(max_length=20, choices=ENRICHMENT_SOURCES)
    
    fields_enriched = models.JSONField(null=True, blank=True, help_text="List of fields that were enriched")
    raw_response = models.JSONField(null=True, blank=True, help_text="Raw API response")
    
    is_success = models.BooleanField(default=False)
    error_message = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['lead', '-created_at'])]


class DoNotContact(models.Model):
    """
    Global Do Not Contact (DNC) list for compliance.
    Prevents sending to unsubscribed or blocked contacts across all tenants.
    """
    email = models.EmailField(unique=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True, db_index=True)
    
    REASON_CHOICES = [
        ('UNSUBSCRIBE', 'Unsubscribed'),
        ('BOUNCE', 'Hard Bounce'),
        ('COMPLAINT', 'Spam Complaint'),
        ('MANUAL', 'Manually Added'),
        ('GDPR', 'GDPR Request'),
    ]
    reason = models.CharField(max_length=20, choices=REASON_CHOICES)
    
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, null=True, blank=True, 
                                help_text="If null, applies globally")
    notes = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Do Not Contact Entry"
        verbose_name_plural = "Do Not Contact List"
        indexes = [
            models.Index(fields=['email']),
            models.Index(fields=['phone']),
        ]
    
    def __str__(self):
        return f"{self.email or self.phone} - {self.reason}"


class LeadUpload(models.Model):
    """
    Tracks bulk lead imports from CSV, Excel, etc.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='lead_uploads')
    
    file_name = models.CharField(max_length=255)
    file_type = models.CharField(max_length=20, help_text="csv, xlsx, pdf")
    
    total_rows = models.IntegerField(default=0)
    imported_count = models.IntegerField(default=0)
    failed_count = models.IntegerField(default=0)
    duplicate_count = models.IntegerField(default=0)
    
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('PROCESSING', 'Processing'),
        ('COMPLETED', 'Completed'),
        ('FAILED', 'Failed'),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    
    error_log = models.JSONField(null=True, blank=True, help_text="List of errors encountered")
    
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.file_name} - {self.status}" 

