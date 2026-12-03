# interaction/admin.py
from django.contrib import admin
from .models import Interaction, AIReplyAction, MeetingBooking, ConversationThread

@admin.register(ConversationThread)
class ConversationThreadAdmin(admin.ModelAdmin):
    list_display = ('thread_id', 'lead', 'channel', 'status', 'message_count', 'last_message_at')
    list_filter = ('channel', 'status', 'created_at')
    search_fields = ('thread_id', 'lead__email', 'lead__first_name', 'lead__last_name')
    readonly_fields = ('created_at', 'last_message_at', 'message_count')
    date_hierarchy = 'last_message_at'


@admin.register(Interaction)
class InteractionAdmin(admin.ModelAdmin):
    list_display = ('lead_email', 'campaign', 'channel', 'direction', 'ai_sentiment', 
                   'meeting_booked', 'is_success', 'timestamp')
    list_filter = ('channel', 'direction', 'ai_sentiment', 'meeting_booked', 
                  'is_success', 'timestamp')
    search_fields = ('lead__email', 'lead__first_name', 'campaign__name', 
                    'subject', 'message_text')
    readonly_fields = ('timestamp', 'ai_sentiment', 'ai_intent', 'ai_summary', 
                      'ai_suggested_reply', 'opened_at', 'clicked_at')
    date_hierarchy = 'timestamp'
    
    fieldsets = (
        ("Basic Info", {
            "fields": ("lead", "campaign", "campaign_step", "direction", "channel")
        }),
        ("Message Content", {
            "fields": ("subject", "message_text", "message_html")
        }),
        ("AI Analysis", {
            "fields": ("ai_sentiment", "ai_intent", "ai_summary", "ai_suggested_reply"),
            "classes": ("collapse",)
        }),
        ("Meeting", {
            "fields": ("meeting_requested", "meeting_booked", "meeting_datetime", "calendar_event_id"),
            "classes": ("collapse",)
        }),
        ("Tracking", {
            "fields": ("is_success", "is_delivered", "is_opened", "is_clicked", 
                      "opened_at", "clicked_at", "external_id", "thread_id"),
            "classes": ("collapse",)
        }),
        ("Errors", {
            "fields": ("error_message", "bounce_type"),
            "classes": ("collapse",)
        }),
    )
    
    def lead_email(self, obj):
        return obj.lead.email
    lead_email.short_description = "Lead"
    
    def has_add_permission(self, request):
        return False


@admin.register(AIReplyAction)
class AIReplyActionAdmin(admin.ModelAdmin):
    list_display = ('interaction', 'action_type', 'is_success', 'created_at')
    list_filter = ('action_type', 'is_success', 'created_at')
    search_fields = ('details', 'error_message')
    readonly_fields = ('created_at', 'metadata')
    date_hierarchy = 'created_at'
    
    def has_add_permission(self, request):
        return False


@admin.register(MeetingBooking)
class MeetingBookingAdmin(admin.ModelAdmin):
    list_display = ('attendee_name', 'attendee_email', 'meeting_datetime', 'status', 
                   'calendar_provider', 'created_at')
    list_filter = ('status', 'calendar_provider', 'created_at', 'meeting_datetime')
    search_fields = ('attendee_email', 'attendee_name', 'title', 'lead__email')
    readonly_fields = ('created_at', 'updated_at', 'calendar_event_id', 'calendar_link')
    date_hierarchy = 'meeting_datetime'
    
    fieldsets = (
        ("Lead Info", {
            "fields": ("lead", "campaign", "interaction", "tenant")
        }),
        ("Meeting Details", {
            "fields": ("title", "description", "meeting_datetime", "duration_minutes", "timezone")
        }),
        ("Attendees", {
            "fields": ("attendee_email", "attendee_name", "host_email")
        }),
        ("Calendar Integration", {
            "fields": ("calendar_provider", "calendar_event_id", "calendar_link"),
            "classes": ("collapse",)
        }),
        ("Status & Reminders", {
            "fields": ("status", "reminder_sent", "reminder_sent_at"),
            "classes": ("collapse",)
        }),
    )