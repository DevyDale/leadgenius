# campaign/admin.py
from django.contrib import admin
from .models import Campaign, CampaignSequence, CampaignStep, CampaignLead

@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ('name', 'tenant', 'primary_channel', 'status', 'created_at', 'lead_count', 'total_sent', 'total_replied')
    list_filter = ('primary_channel', 'status', 'tenant', 'created_at')
    search_fields = ('name', 'tenant__name')
    readonly_fields = ('created_at', 'updated_at', 'started_at', 'completed_at', 
                      'total_sent', 'total_delivered', 'total_opened', 'total_clicked', 
                      'total_replied', 'total_bounced', 'total_unsubscribed', 'total_meetings_booked')
    
    fieldsets = (
        ('Basic Info', {
            'fields': ('name', 'description', 'tenant', 'primary_channel', 'status')
        }),
        ('Schedule Settings', {
            'fields': ('daily_limit', 'time_zone', 'send_window_start', 'send_window_end')
        }),
        ('A/B Testing', {
            'fields': ('enable_ab_test', 'ab_test_split'),
            'classes': ('collapse',)
        }),
        ('Analytics', {
            'fields': ('total_sent', 'total_delivered', 'total_opened', 'total_clicked', 
                      'total_replied', 'total_bounced', 'total_unsubscribed', 'total_meetings_booked'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at', 'started_at', 'completed_at'),
            'classes': ('collapse',)
        }),
    )
    
    def lead_count(self, obj):
        return obj.leads.count()
    lead_count.short_description = "Total Leads"


@admin.register(CampaignSequence)
class CampaignSequenceAdmin(admin.ModelAdmin):
    list_display = ('campaign', 'name', 'variant', 'is_default', 'step_count', 'created_at')
    list_filter = ('variant', 'is_default', 'campaign')
    search_fields = ('name', 'campaign__name')
    readonly_fields = ('created_at',)
    
    def step_count(self, obj):
        return obj.steps.count()
    step_count.short_description = "Steps"


@admin.register(CampaignStep)
class CampaignStepAdmin(admin.ModelAdmin):
    list_display = ('sequence', 'order', 'step_type', 'channel', 'total_sent', 'total_replied')
    list_filter = ('step_type', 'channel', 'sequence__campaign')
    search_fields = ('sequence__campaign__name', 'message_template')
    readonly_fields = ('created_at', 'total_sent', 'total_delivered', 'total_opened', 
                      'total_clicked', 'total_replied')
    ordering = ['sequence', 'order']
    
    fieldsets = (
        ('Step Info', {
            'fields': ('sequence', 'step_type', 'order')
        }),
        ('Message Content (if MESSAGE)', {
            'fields': ('channel', 'subject', 'message_template'),
            'classes': ('collapse',)
        }),
        ('Delay Settings (if DELAY)', {
            'fields': ('delay_days', 'delay_hours'),
            'classes': ('collapse',)
        }),
        ('Conditional Logic (if CONDITION)', {
            'fields': ('condition_rules',),
            'classes': ('collapse',)
        }),
        ('Analytics', {
            'fields': ('total_sent', 'total_delivered', 'total_opened', 'total_clicked', 'total_replied'),
            'classes': ('collapse',)
        }),
    )


@admin.register(CampaignLead)
class CampaignLeadAdmin(admin.ModelAdmin):
    list_display = ('lead_email', 'campaign', 'status', 'current_step_order', 'next_scheduled_at', 'total_sent', 'has_replied')
    list_filter = ('status', 'campaign', 'has_replied')
    search_fields = ('lead__email', 'lead__first_name', 'lead__last_name', 'campaign__name')
    readonly_fields = ('added_at', 'updated_at', 'completed_at', 'total_sent', 'total_opened', 'total_clicked')
    date_hierarchy = 'next_scheduled_at'
    
    def lead_email(self, obj):
        return obj.lead.email
    lead_email.short_description = "Lead Email"