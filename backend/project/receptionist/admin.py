from django.contrib import admin

from .models import (
    Business, CapturedLead, ChatbotPersona, ChatConversation, ChatMessage, KnowledgeChunk,
    KnowledgeConflict, KnowledgeEntry, KnowledgeIngestionJob, KnowledgeSource, PushSubscription,
)


@admin.register(Business)
class BusinessAdmin(admin.ModelAdmin):
    list_display = ('name', 'tenant', 'website_url', 'status', 'created_at')
    list_filter = ('status',)
    search_fields = ('name', 'tenant__name', 'website_url')


@admin.register(KnowledgeChunk)
class KnowledgeChunkAdmin(admin.ModelAdmin):
    list_display = ('business', 'source_url', 'embedding_model', 'created_at')
    search_fields = ('business__name', 'source_url', 'text')
    readonly_fields = ('embedding',)


@admin.register(KnowledgeSource)
class KnowledgeSourceAdmin(admin.ModelAdmin):
    list_display = ('business', 'kind', 'title', 'url', 'status', 'version', 'chunk_count', 'verified_at', 'last_indexed_at')
    list_filter = ('kind', 'status')
    search_fields = ('business__name', 'url', 'title', 'file_name')
    readonly_fields = ('raw_text', 'content_hash', 'version', 'created_at', 'updated_at')


@admin.register(KnowledgeEntry)
class KnowledgeEntryAdmin(admin.ModelAdmin):
    list_display = ('business', 'kind', 'title', 'updated_at')
    list_filter = ('kind',)
    search_fields = ('business__name', 'title', 'body')


@admin.register(KnowledgeConflict)
class KnowledgeConflictAdmin(admin.ModelAdmin):
    list_display = ('business', 'kind', 'subject', 'status', 'resolution', 'last_detected_at')
    list_filter = ('kind', 'status')
    search_fields = ('business__name', 'subject')


@admin.register(KnowledgeIngestionJob)
class KnowledgeIngestionJobAdmin(admin.ModelAdmin):
    list_display = ('business', 'kind', 'status', 'created_at', 'finished_at')
    list_filter = ('kind', 'status')
    search_fields = ('business__name', 'error')
    readonly_fields = ('stats', 'failures', 'created_at', 'started_at', 'finished_at')


@admin.register(ChatbotPersona)
class ChatbotPersonaAdmin(admin.ModelAdmin):
    list_display = ('business', 'name', 'tone', 'updated_at')
    search_fields = ('business__name', 'name')


class ChatMessageInline(admin.TabularInline):
    model = ChatMessage
    extra = 0
    readonly_fields = ('role', 'text', 'urgency', 'tier_used', 'grounded_sources', 'created_at')


@admin.register(ChatConversation)
class ChatConversationAdmin(admin.ModelAdmin):
    list_display = ('id', 'business', 'visitor_id', 'status', 'updated_at')
    list_filter = ('status',)
    search_fields = ('business__name', 'visitor_id')
    inlines = [ChatMessageInline]


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ('business', 'user', 'user_agent', 'created_at')
    search_fields = ('business__name', 'user__username', 'endpoint')
    readonly_fields = ('endpoint', 'p256dh_key', 'auth_key')


@admin.register(CapturedLead)
class CapturedLeadAdmin(admin.ModelAdmin):
    list_display = ('business', 'name', 'email', 'phone', 'urgency', 'status', 'created_at')
    list_filter = ('status', 'urgency')
    search_fields = ('business__name', 'name', 'email', 'phone')


# ── AI provider settings and usage (Milestone 3) ──────────────────────────
from .models import AIProviderApproval, AISettingsChange, AITaskPreference, AIUsageRecord  # noqa: E402
from .models import LeadNote, ToolExecution, ToolSetting  # noqa: E402


@admin.register(AIProviderApproval)
class AIProviderApprovalAdmin(admin.ModelAdmin):
    list_display = ('business', 'provider', 'approved', 'updated_by', 'updated_at')
    list_filter = ('provider', 'approved')


@admin.register(AITaskPreference)
class AITaskPreferenceAdmin(admin.ModelAdmin):
    list_display = ('business', 'task', 'provider', 'model', 'updated_at')


@admin.register(AISettingsChange)
class AISettingsChangeAdmin(admin.ModelAdmin):
    list_display = ('business', 'action', 'user', 'created_at')
    readonly_fields = ('business', 'user', 'action', 'detail', 'created_at')


@admin.register(AIUsageRecord)
class AIUsageRecordAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'business', 'task', 'provider', 'model', 'success', 'total_tokens',
                    'estimated_cost', 'currency', 'latency_ms')
    list_filter = ('provider', 'task', 'success', 'cost_status')
    date_hierarchy = 'created_at'

    def has_change_permission(self, request, obj=None):
        return False  # usage is an accounting record


@admin.register(ToolSetting)
class ToolSettingAdmin(admin.ModelAdmin):
    list_display = ('business', 'tool', 'enabled', 'approval', 'updated_by', 'updated_at')
    list_filter = ('tool', 'enabled', 'approval')


@admin.register(ToolExecution)
class ToolExecutionAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'business', 'tool', 'risk', 'actor', 'status', 'error_code', 'decided_by')
    list_filter = ('status', 'tool', 'risk', 'actor')
    date_hierarchy = 'created_at'

    def has_change_permission(self, request, obj=None):
        return False  # executions are an audit record; decisions go through the engine

    def has_add_permission(self, request):
        return False


@admin.register(LeadNote)
class LeadNoteAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'business', 'lead', 'author')
    readonly_fields = ('execution',)


# ── Milestone 6: business platform ────────────────────────────────────────

from .models import (  # noqa: E402
    BusinessCapabilitySetting, BusinessLocation, Department, DepartmentMembership, MemberAccess,
)


@admin.register(BusinessCapabilitySetting)
class BusinessCapabilitySettingAdmin(admin.ModelAdmin):
    """Where LeadGenius staff restrict a feature for one business ('restricted').
    'enabled' is the business's own choice and is changed from its dashboard."""
    list_display = ('business', 'capability', 'enabled', 'restricted', 'restriction_reason', 'updated_at')
    list_filter = ('restricted', 'capability')
    search_fields = ('business__name', 'capability')


@admin.register(BusinessLocation)
class BusinessLocationAdmin(admin.ModelAdmin):
    list_display = ('name', 'business', 'kind', 'city', 'status', 'is_primary')
    list_filter = ('status', 'kind')
    search_fields = ('name', 'business__name', 'city')


class DepartmentMembershipInline(admin.TabularInline):
    model = DepartmentMembership
    extra = 0


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'business', 'location', 'status')
    list_filter = ('status',)
    search_fields = ('name', 'business__name')
    inlines = [DepartmentMembershipInline]


@admin.register(MemberAccess)
class MemberAccessAdmin(admin.ModelAdmin):
    list_display = ('membership', 'location_scope', 'department_scope', 'updated_by', 'updated_at')
    filter_horizontal = ('locations',)
