# lead/admin.py
from django.contrib import admin
from .models import Lead, LeadEnrichmentLog, DoNotContact, LeadUpload

@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ('first_name', 'last_name', 'email', 'company', 'score', 'status', 
                   'is_enriched', 'is_verified', 'tenant', 'created_at')
    list_filter = ('status', 'is_enriched', 'is_verified', 'source', 'tenant', 'created_at')
    search_fields = ('first_name', 'last_name', 'email', 'phone', 'company', 'tenant__name')
    readonly_fields = ('created_at', 'updated_at', 'score', 'intent_score', 'is_enriched', 
                      'total_sent', 'total_opened', 'total_clicked', 'total_replied',
                      'last_contacted', 'last_replied')
    list_select_related = ('tenant',)
    
    fieldsets = (
        ("Contact Info", {
            "fields": ("first_name", "last_name", "email", "phone")
        }),
        ("Company Info", {
            "fields": ("company", "job_title", "company_size", "industry", "company_website")
        }),
        ("Social & Location", {
            "fields": ("linkedin_url", "company_linkedin", "location", "timezone"),
            "classes": ("collapse",)
        }),
        ("Enrichment & Verification", {
            "fields": ("is_enriched", "is_verified", "email_verified", "phone_verified"),
            "classes": ("collapse",)
        }),
        ("Scoring", {
            "fields": ("score", "intent_score"),
            "classes": ("collapse",)
        }),
        ("Engagement Metrics", {
            "fields": ("total_sent", "total_opened", "total_clicked", "total_replied", 
                      "last_contacted", "last_replied"),
            "classes": ("collapse",)
        }),
        ("System", {
            "fields": ("tenant", "source", "status", "tags", "custom_fields")
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",)
        }),
    )


@admin.register(LeadEnrichmentLog)
class LeadEnrichmentLogAdmin(admin.ModelAdmin):
    list_display = ('lead', 'source', 'is_success', 'created_at')
    list_filter = ('source', 'is_success', 'created_at')
    search_fields = ('lead__email', 'lead__company', 'error_message')
    readonly_fields = ('created_at', 'raw_response')
    date_hierarchy = 'created_at'
    
    def has_add_permission(self, request):
        return False


@admin.register(DoNotContact)
class DoNotContactAdmin(admin.ModelAdmin):
    list_display = ('email', 'phone', 'reason', 'tenant', 'created_at')
    list_filter = ('reason', 'tenant', 'created_at')
    search_fields = ('email', 'phone', 'notes')
    readonly_fields = ('created_at',)
    date_hierarchy = 'created_at'


@admin.register(LeadUpload)
class LeadUploadAdmin(admin.ModelAdmin):
    list_display = ('file_name', 'tenant', 'status', 'total_rows', 'imported_count', 
                   'failed_count', 'created_at')
    list_filter = ('status', 'tenant', 'created_at')
    search_fields = ('file_name', 'tenant__name')
    readonly_fields = ('created_at', 'completed_at', 'error_log')
    date_hierarchy = 'created_at'
    
    def has_add_permission(self, request):
        return False