from django.contrib import admin
from .models import (
    DaleInsight, DaleAction, DaleLearning, 
    DaleConversation, DaleConfiguration, DaleMetric
)


@admin.register(DaleInsight)
class DaleInsightAdmin(admin.ModelAdmin):
    list_display = ('title', 'tenant', 'insight_type', 'priority', 'is_read', 'created_at')
    list_filter = ('insight_type', 'priority', 'is_read', 'is_actioned', 'created_at')
    search_fields = ('title', 'message', 'tenant__name')
    readonly_fields = ('created_at', 'read_at', 'actioned_at')
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Basic Info', {
            'fields': ('tenant', 'user', 'insight_type', 'priority')
        }),
        ('Content', {
            'fields': ('title', 'message', 'action_text', 'action_url')
        }),
        ('References', {
            'fields': ('related_lead', 'related_campaign', 'related_step')
        }),
        ('Status', {
            'fields': ('is_read', 'is_actioned', 'is_dismissed', 'metadata')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'read_at', 'actioned_at')
        }),
    )


@admin.register(DaleAction)
class DaleActionAdmin(admin.ModelAdmin):
    list_display = ('action_type', 'tenant', 'is_success', 'confidence_score', 'created_at')
    list_filter = ('action_type', 'is_success', 'created_at')
    search_fields = ('tenant__name', 'model_used')
    readonly_fields = ('created_at',)
    date_hierarchy = 'created_at'


@admin.register(DaleLearning)
class DaleLearningAdmin(admin.ModelAdmin):
    list_display = ('learning_type', 'tenant', 'success_rate', 'created_at')
    list_filter = ('learning_type', 'created_at')
    search_fields = ('tenant__name',)
    readonly_fields = ('created_at',)
    date_hierarchy = 'created_at'


@admin.register(DaleConversation)
class DaleConversationAdmin(admin.ModelAdmin):
    list_display = ('session_id', 'user', 'role', 'message_preview', 'created_at')
    list_filter = ('role', 'created_at')
    search_fields = ('session_id', 'user__username', 'message')
    readonly_fields = ('created_at',)
    date_hierarchy = 'created_at'
    
    def message_preview(self, obj):
        return obj.message[:100] + '...' if len(obj.message) > 100 else obj.message
    message_preview.short_description = 'Message'


@admin.register(DaleConfiguration)
class DaleConfigurationAdmin(admin.ModelAdmin):
    list_display = ('tenant', 'enable_proactive_suggestions', 'notification_frequency', 'language')
    list_filter = ('enable_proactive_suggestions', 'enable_auto_optimization', 'language')
    search_fields = ('tenant__name',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(DaleMetric)
class DaleMetricAdmin(admin.ModelAdmin):
    list_display = ('metric_type', 'tenant', 'value', 'unit', 'period_start', 'created_at')
    list_filter = ('metric_type', 'created_at')
    search_fields = ('tenant__name',)
    readonly_fields = ('created_at',)
    date_hierarchy = 'created_at'
