import re
from urllib.parse import urlsplit, urlunsplit, parse_qs

from rest_framework import serializers

from .models import (
    Business, CapturedLead, ChatbotPersona, ChatConversation, ChatMessage, KnowledgeChunk, KnowledgeConflict,
    KnowledgeEntry, KnowledgeGap, KnowledgeIngestionJob, KnowledgeSource,
)


def _unwrap_google_ads_click_url(url):
    """
    A URL copied from a Google Ads result (google.com/aclk?...&adurl=<real
    destination>) isn't the business's actual website - it's a
    click-tracking redirect, and fetching it outside a real ad-click
    browser session often returns Google's own "Redirect Notice"
    interstitial page instead of following through (confirmed live), so
    crawling it verbatim would learn Google's page, not the business's.
    The real destination is right there in the `adurl` parameter, so this
    extracts it. Deliberately narrow and specific to this one well-known,
    stable Google Ads URL shape (not a general redirect-unwrapping
    heuristic) - a generic "look for a URL-shaped query param" rule would
    risk misfiring on a legitimate site that happens to have its own
    `?url=`-style parameter. Returns the original URL unchanged if it
    doesn't match.
    """
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    if parsed.hostname != 'www.google.com' and parsed.hostname != 'google.com':
        return url
    if parsed.path != '/aclk':
        return url
    adurl = parse_qs(parsed.query).get('adurl')
    return adurl[0] if adurl else url


# A real, live-confirmed failure mode: a business owner pastes a search
# engine's own results-page URL (e.g. copied from their browser while
# googling "plumbing near me") instead of their business's actual
# website. The crawler doesn't crash on this - it "succeeds" and quietly
# learns whatever Google itself served (confirmed live: a no-JS results
# page redirects to Google's own "Enable JavaScript to use search"
# interstitial, which then became the business's entire "knowledge
# base" - the bot would cite google.com as its source for anything
# related). Unlike the Ads click-tracking case above, there's no
# recoverable real destination embedded in a bare search URL - the
# right behavior is to reject it with a clear message, not guess what
# business the visitor was searching for.
_SEARCH_ENGINE_HOSTNAMES = (
    'google.com', 'bing.com', 'duckduckgo.com', 'search.yahoo.com', 'yahoo.com',
)


def _strip_host_trailing_dot(url):
    """'https://example.com.' (a full stop copied from a sentence) is the same
    site, but the trailing dot makes the HTTPS certificate check fail, so
    reading the website would error. Drop it."""
    if not isinstance(url, str):
        return url
    parts = urlsplit(url.strip())
    netloc = re.sub(r'\.+(?=(:\d+)?$)', '', parts.netloc)
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _is_search_engine_url(url):
    try:
        hostname = (urlsplit(url).hostname or '').lower()
    except ValueError:
        return False
    hostname = hostname.removeprefix('www.')
    return any(hostname == h or hostname.endswith('.' + h) for h in _SEARCH_ENGINE_HOSTNAMES)


class BusinessSerializer(serializers.ModelSerializer):
    knowledge_chunk_count = serializers.SerializerMethodField()
    knowledge_page_count = serializers.SerializerMethodField()
    bot_count = serializers.SerializerMethodField()
    crawl_in_progress = serializers.BooleanField(read_only=True)
    # The business's IANA time zone (stored in profile['timezone']). Dates
    # such as a restaurant's "today", bookings and follow-ups use it; without
    # one they fall back to UTC. The apps send the device's zone when a
    # business is created, and fill it once for a business that has none.
    timezone = serializers.CharField(required=False, allow_blank=False, max_length=60)

    class Meta:
        model = Business
        fields = [
            'id', 'tenant', 'name', 'website_url', 'status', 'push_min_urgency', 'created_at', 'updated_at',
            'knowledge_chunk_count', 'knowledge_page_count', 'bot_count',
            'crawl_in_progress', 'crawl_started_at', 'crawl_finished_at', 'crawl_error',
            'knowledge_status', 'knowledge_indexed_at', 'knowledge_review_days', 'prefer_verified_knowledge',
            'industry', 'chat_seen_at', 'chat_seen_url', 'timezone',
        ]
        read_only_fields = [
            'id', 'tenant', 'status', 'created_at', 'updated_at',
            'crawl_in_progress', 'crawl_started_at', 'crawl_finished_at', 'crawl_error',
            'knowledge_status', 'knowledge_indexed_at', 'chat_seen_at', 'chat_seen_url',
        ]

    def validate_industry(self, value):
        from .agents import industries
        if value not in industries.TEMPLATES:
            raise serializers.ValidationError('Choose one of the available business types.')
        if self.instance is not None and value != self.instance.industry:
            request = self.context.get('request')
            from .roles import can_manage_ai
            if request is None or not can_manage_ai(request.user, self.instance):
                raise serializers.ValidationError('Only the business owner or an admin can change the business type.')
        return value

    def validate_timezone(self, value):
        from .agents import industries
        if not industries._valid_timezone(value):
            raise serializers.ValidationError('Choose a time zone from the list.')
        if self.instance is not None:
            request = self.context.get('request')
            from .roles import can_manage_ai
            if request is None or not can_manage_ai(request.user, self.instance):
                raise serializers.ValidationError('Only the business owner or an admin can change the time zone.')
        return value

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['timezone'] = (instance.profile or {}).get('timezone') or ''
        return data

    def _store_timezone(self, instance, zone):
        if zone:
            instance.profile = {**(instance.profile or {}), 'timezone': zone}
            instance.save(update_fields=['profile', 'updated_at'])

    def create(self, validated_data):
        zone = validated_data.pop('timezone', None)
        instance = super().create(validated_data)
        self._store_timezone(instance, zone)
        return instance

    def update(self, instance, validated_data):
        zone = validated_data.pop('timezone', None)
        instance = super().update(instance, validated_data)
        self._store_timezone(instance, zone)
        return instance

    def validate_knowledge_review_days(self, value):
        if value > 3650:
            raise serializers.ValidationError("Use 3650 days (10 years) or fewer, or 0 to never flag by age.")
        return value

    def validate(self, attrs):
        # Knowledge trust policy is an OWNER/ADMIN decision, like verifying information.
        policy = {'knowledge_review_days', 'prefer_verified_knowledge'} & set(attrs)
        request = self.context.get('request')
        if policy and self.instance is not None and request is not None:
            from .roles import can_curate_knowledge
            if not can_curate_knowledge(request.user, self.instance):
                raise serializers.ValidationError(
                    {field: "Only the business owner or an admin can change this." for field in policy})
        return attrs

    def validate_website_url(self, value):
        value = _strip_host_trailing_dot(_unwrap_google_ads_click_url(value))
        if _is_search_engine_url(value):
            raise serializers.ValidationError(
                "That looks like a search engine results page, not your business's website. "
                "Please enter your actual website address (e.g. https://yourbusiness.com)."
            )
        return value

    def get_knowledge_chunk_count(self, obj):
        return obj.knowledge_chunks.count()

    def get_knowledge_page_count(self, obj):
        return obj.knowledge_chunks.values('source_url').distinct().count()

    def get_bot_count(self, obj):
        return obj.personas.count()


class KnowledgeChunkSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeChunk
        fields = ['id', 'source_url', 'text', 'is_approved', 'embedding_model', 'created_at',
                  'source_id', 'heading', 'position', 'page_number', 'updated_at']
        read_only_fields = ['id', 'source_url', 'is_approved', 'embedding_model', 'created_at',
                            'source_id', 'heading', 'position', 'page_number', 'updated_at']


def _user_name(user):
    if user is None:
        return ''
    full = f"{user.first_name} {user.last_name}".strip()
    return full or user.email or user.username


class KnowledgeSourceSerializer(serializers.ModelSerializer):
    """Pass context={'conflicting_ids': set} (governance.conflicting_source_ids)
    to label sources in an open conflict; without it trust ignores conflicts."""
    source_key = serializers.CharField(read_only=True)
    trust = serializers.SerializerMethodField()
    trust_label = serializers.SerializerMethodField()
    verified_by_name = serializers.SerializerMethodField()
    entry_id = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeSource
        fields = ['id', 'kind', 'url', 'title', 'file_name', 'mime_type', 'status', 'error', 'chunk_count',
                  'page_count', 'version', 'source_key', 'last_fetched_at', 'last_indexed_at', 'created_at',
                  'updated_at', 'trust', 'trust_label', 'verified_at', 'verified_by_name', 'outdated_flagged_at',
                  'entry_id']
        read_only_fields = fields

    def get_trust(self, obj):
        return obj.trust(self.context.get('conflicting_ids', ()))

    def get_trust_label(self, obj):
        return dict(KnowledgeSource.TRUST_CHOICES)[self.get_trust(obj)]

    def get_verified_by_name(self, obj):
        return _user_name(obj.verified_by) if obj.verified_at else ''

    def get_entry_id(self, obj):
        if obj.kind != 'ENTRY':
            return None
        entry = getattr(obj, 'entry', None)
        return entry.pk if entry else None


class KnowledgeEntrySerializer(serializers.ModelSerializer):
    """Read shape of a KnowledgeEntry with its source's indexing state and trust."""
    source = serializers.SerializerMethodField()
    status = serializers.CharField(source='source.status', read_only=True)
    error = serializers.CharField(source='source.error', read_only=True)
    trust = serializers.SerializerMethodField()
    trust_label = serializers.SerializerMethodField()
    verified_at = serializers.DateTimeField(source='source.verified_at', read_only=True)
    verified_by_name = serializers.SerializerMethodField()
    updated_by_name = serializers.SerializerMethodField()
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = KnowledgeEntry
        fields = ['id', 'kind', 'kind_label', 'title', 'body', 'data', 'source', 'status', 'error', 'trust',
                  'trust_label', 'verified_at', 'verified_by_name', 'created_from_gap', 'updated_by_name',
                  'created_at', 'updated_at']
        read_only_fields = fields

    def get_source(self, obj):
        return obj.source_id

    def get_trust(self, obj):
        return obj.source.trust(self.context.get('conflicting_ids', ()))

    def get_trust_label(self, obj):
        return dict(KnowledgeSource.TRUST_CHOICES)[self.get_trust(obj)]

    def get_verified_by_name(self, obj):
        return _user_name(obj.source.verified_by) if obj.source.verified_at else ''

    def get_updated_by_name(self, obj):
        return _user_name(obj.updated_by)


class KnowledgeEntryInputSerializer(serializers.Serializer):
    """Write shape; per-kind validation of `data` is knowledge/entries.validate."""
    kind = serializers.ChoiceField(choices=[k for k, _ in KnowledgeEntry.KIND_CHOICES])
    title = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')
    body = serializers.CharField(max_length=20000, required=False, allow_blank=True, default='', trim_whitespace=True)
    data = serializers.DictField(required=False, default=dict)
    verify = serializers.BooleanField(required=False, allow_null=True, default=None)


class _ConflictSourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeSource
        fields = ['id', 'kind', 'title', 'url', 'file_name', 'verified_at']
        read_only_fields = fields


class KnowledgeConflictSerializer(serializers.ModelSerializer):
    source_a = _ConflictSourceSerializer(read_only=True)
    source_b = _ConflictSourceSerializer(read_only=True)
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)
    resolved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeConflict
        fields = ['id', 'kind', 'kind_label', 'subject', 'status', 'resolution', 'source_a', 'source_b', 'values_a',
                  'values_b', 'excerpt_a', 'excerpt_b', 'resolution_entry', 'resolved_by_name', 'resolved_at',
                  'last_detected_at', 'created_at']
        read_only_fields = fields

    def get_resolved_by_name(self, obj):
        return _user_name(obj.resolved_by)


class KnowledgeIngestionJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeIngestionJob
        fields = ['id', 'kind', 'status', 'source', 'stats', 'failures', 'error', 'created_at', 'started_at',
                  'finished_at']
        read_only_fields = fields


class KnowledgeTextSourceSerializer(serializers.Serializer):
    """Pasted text (FAQ, policies, price list) added as its own source."""
    title = serializers.CharField(max_length=300)
    text = serializers.CharField(max_length=200_000, trim_whitespace=True)


class KnowledgeGapSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeGap
        fields = ['id', 'representative_question', 'occurrence_count', 'last_seen_at', 'created_at', 'resolved_at',
                  'answer_entry_id']
        read_only_fields = ['id', 'representative_question', 'occurrence_count', 'last_seen_at', 'created_at',
                            'answer_entry_id']

    answer_entry_id = serializers.SerializerMethodField()

    def get_answer_entry_id(self, obj):
        entry = obj.entries.order_by('id').first()
        return entry.pk if entry else None


class ChatbotPersonaSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatbotPersona
        fields = ['id', 'name', 'tone', 'languages', 'greeting', 'is_default', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_languages(self, value):
        if not value:
            raise serializers.ValidationError("Choose at least one language.")
        valid_codes = {code for code, _ in ChatbotPersona.LANGUAGE_CHOICES}
        invalid = [code for code in value if code not in valid_codes]
        if invalid:
            raise serializers.ValidationError(f"Unsupported language code(s): {', '.join(invalid)}")
        # Preserve order but drop duplicates - a bot listing 'en' twice has
        # no meaning and would just confuse the primary-language fallback
        # (languages[0]) if a duplicate ever ended up first.
        seen = []
        for code in value:
            if code not in seen:
                seen.append(code)
        return seen


class ChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatMessage
        fields = ['id', 'role', 'text', 'urgency', 'tier_used', 'grounded_sources', 'created_at']
        read_only_fields = fields


class ChatConversationSerializer(serializers.ModelSerializer):
    messages = ChatMessageSerializer(many=True, read_only=True)
    # Human-readable labels for the conversation list/room header - which
    # bot persona answered (None once a human has taken over and there was
    # never a bot persona assigned) and which staff member took it over, if
    # any. The raw `handled_by` FK id alone isn't enough for the UI to show
    # "handled by you" vs. the AI bot's name.
    persona_name = serializers.SerializerMethodField()
    handled_by_username = serializers.SerializerMethodField()

    def get_persona_name(self, obj):
        return obj.persona.name if obj.persona else None

    def get_handled_by_username(self, obj):
        return obj.handled_by.username if obj.handled_by else None

    class Meta:
        model = ChatConversation
        fields = [
            'id', 'visitor_id', 'status', 'handled_by', 'persona_name',
            'handled_by_username', 'created_at', 'updated_at', 'messages',
        ]
        read_only_fields = fields


class CapturedLeadSerializer(serializers.ModelSerializer):
    internal_notes = serializers.SerializerMethodField()

    def get_internal_notes(self, lead):
        # Notes the team (or an approved AI action) added; newest first.
        notes = sorted(lead.internal_notes.all(), key=lambda n: n.created_at, reverse=True)[:20]
        return [{'id': n.pk, 'text': n.text, 'author': (n.author.get_full_name() or n.author.username) if n.author else '',
                 'by_ai': n.execution_id is not None, 'created_at': n.created_at} for n in notes]

    def validate_assigned_to(self, user):
        if user is not None:
            tenant = self.instance.business.tenant
            if user.pk != tenant.owner_id and not tenant.memberships.filter(user=user, is_active=True).exists():
                raise serializers.ValidationError("Choose an active member of this business's team.")
        return user

    class Meta:
        model = CapturedLead
        fields = [
            'id', 'conversation', 'name', 'email', 'phone', 'notes',
            'interest', 'location', 'preferred_contact_method', 'preferred_time',
            'recommended_action', 'action_intent',
            'urgency', 'status', 'estimated_value', 'assigned_to', 'follow_up_at', 'created_at', 'updated_at',
            'internal_notes',
        ]
        read_only_fields = [
            'id', 'conversation', 'name', 'email', 'phone', 'urgency', 'created_at', 'updated_at',
            'interest', 'location', 'preferred_contact_method', 'preferred_time',
            'recommended_action', 'action_intent',
        ]


class SandboxTurnSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=['user', 'assistant'])
    content = serializers.CharField(max_length=4000)


class SandboxRequestSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=4000)
    bot_id = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=100, required=False)
    tone = serializers.ChoiceField(choices=ChatbotPersona.TONE_CHOICES, required=False)
    greeting = serializers.CharField(max_length=300, required=False, allow_blank=True)
    history = SandboxTurnSerializer(many=True, required=False, max_length=8)
    include_unapproved = serializers.BooleanField(default=True)
