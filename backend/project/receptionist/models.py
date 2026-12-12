import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from accounts.models import Tenant

# A real crawl here fetches at most MAX_PAGES (8, see services.py) pages,
# each with an 8s connect+read timeout, plus embedding - comfortably under
# a minute even in the worst case. This ceiling is several times that: long
# enough to never cut off a crawl that's genuinely still running, short
# enough that a business can't stay permanently locked out of retrying if
# the worker that was supposed to process its queued job crashed, was
# never running, or lost the message - found live while stress-testing
# worker interruption (queued a crawl with no worker running: crawl_in_progress
# stayed true and every retry 409'd forever with no recovery path).
#
# Raised from 300s when the crawl budget went from 8 to 20 pages (see
# knowledge/indexing.py's crawl_max_pages): 20 pages x 8s worst-case fetch
# is 160s before embedding, so 300s no longer left the margin described above.
CRAWL_STALE_AFTER_SECONDS = 600

KNOWLEDGE_STATUS_CHOICES = [
    ('EMPTY', 'No knowledge yet'),
    ('PENDING', 'Queued'),
    ('PROCESSING', 'Processing'),
    ('INDEXED', 'Indexed'),
    ('PARTIAL', 'Partially indexed'),
    ('FAILED', 'Failed'),
]


CHANNEL_TYPE_CHOICES = [('WEBSITE', 'Website chat'), ('EMAIL', 'Email'), ('WHATSAPP', 'WhatsApp'),
                        ('INSTAGRAM', 'Instagram'), ('MESSENGER', 'Facebook Messenger'), ('SMS', 'SMS')]


def _generate_visitor_id():
    return str(uuid.uuid4())


class Business(models.Model):
    """
    One business/website that gets its own AI receptionist chatbot.
    A Tenant (Client account) can own several Businesses (see doc 1's
    Multi-Business & Cross-Business support, and Phase 1 / Phase 8).
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='businesses')
    name = models.CharField(max_length=200)
    # URLField defaults to max_length=200, too short for a lot of
    # real-world URLs business owners actually paste in - a Google Ads
    # click-tracking link (google.com/aclk?...&adurl=<the real site plus
    # its own utm params>) alone runs past 500 characters. 2048 is the
    # commonly used "safe for any browser/server" ceiling. No change
    # needed to support this beyond the length itself: safe_fetch.py's
    # crawler already safely follows up to 5 redirect hops (re-validating
    # the target on each one), so a tracking/redirect URL like that
    # correctly ends up crawling the real destination site, not google.com.
    website_url = models.URLField(blank=True, max_length=2048, help_text="The site the receptionist will be crawled from / installed on.")

    STATUS_CHOICES = [
        ('DRAFT', 'Draft'),
        ('CRAWLING', 'Crawling'),
        ('READY', 'Ready to Install'),
        ('LIVE', 'Live'),
        ('PAUSED', 'Paused'),
    ]
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='DRAFT')

    # Proof the chat is on the business's own website, however it got there
    # (pasted code, a web person, a connector): the widget reporting itself
    # from the site, the homepage check, or the background watcher. See
    # receptionist/install_watch.py.
    chat_seen_at = models.DateTimeField(null=True, blank=True, help_text='First time the chat was seen on the website.')
    chat_last_seen_at = models.DateTimeField(null=True, blank=True)
    chat_seen_url = models.URLField(blank=True, max_length=2048)

    PUSH_URGENCY_CHOICES = [
        ('MEDIUM', 'Every question'),
        ('HIGH', 'High priority & above'),
        ('CRITICAL', 'Critical only'),
    ]
    push_min_urgency = models.CharField(
        max_length=10, choices=PUSH_URGENCY_CHOICES, default='HIGH',
        help_text="Minimum visitor-message urgency (see ChatMessage.URGENCY_CHOICES / "
                   "URGENCY_RANK below) that triggers a push notification to this "
                   "business's subscribed browsers/phones.",
    )

    # Website crawl/learn state. Deliberately NOT inferred from `status`
    # (status's own "CRAWLING" value is written inside
    # services.crawl_and_embed_business's @transaction.atomic block, so on
    # any failure path that transaction rolls back entirely - including
    # that write - leaving status reverted to whatever it was before the
    # attempt started, not a reliable "is a crawl currently running"
    # signal). These two fields are written independently, immediately,
    # outside that transaction, specifically so a concurrent request can
    # reliably tell whether a crawl is in progress and poll its outcome.
    crawl_started_at = models.DateTimeField(null=True, blank=True)
    crawl_finished_at = models.DateTimeField(null=True, blank=True)
    crawl_error = models.TextField(blank=True, default='')

    # Overall knowledge-base health across every source (website pages and
    # uploaded documents), denormalised here so business lists can show it
    # without an extra query per row. Written only by knowledge/indexing.py
    # when an ingestion job finishes; crawl_* above stays the crawl-specific
    # signal existing clients already poll.
    knowledge_status = models.CharField(max_length=12, choices=KNOWLEDGE_STATUS_CHOICES, default='EMPTY')
    knowledge_indexed_at = models.DateTimeField(null=True, blank=True,
                                                help_text="When an ingestion job last completed successfully or partially.")

    # Knowledge Centre policy (Milestone 2). Verified information takes
    # precedence over automatically extracted information while it is
    # fresh; anything not confirmed or re-fetched within review_days is
    # treated as possibly outdated (0 disables the age check).
    knowledge_review_days = models.PositiveIntegerField(
        default=180, help_text="Days after which unconfirmed or un-refreshed information is flagged as possibly outdated (0 = never).")
    prefer_verified_knowledge = models.BooleanField(
        default=True, help_text="When sources disagree, answer from business-verified information instead of flagging the conflict.")
    # Milestone 4 (docs/AI_TOOLS.md): off until an owner/admin turns it on, so
    # existing receptionists keep answering exactly as before.
    ai_actions_enabled = models.BooleanField(
        default=False, help_text="Let the AI receptionist take approved actions (capture leads, request appointments, hand off).")
    # Phase 3 (docs/AGENT_INTELLIGENCE.md): what customer-facing AI may use
    # from a returning customer's profile. Staff-facing agents always follow
    # the asking person's own access instead.
    AI_CUSTOMER_CONTEXT_CHOICES = [
        ('OFF', 'Do not use customer profiles in customer conversations'),
        ('PREFERENCES', "Use a returning customer's own stated and confirmed preferences"),
    ]
    ai_customer_context = models.CharField(max_length=12, choices=AI_CUSTOMER_CONTEXT_CHOICES, default='PREFERENCES',
                                           db_default='PREFERENCES')
    # Milestone 5 (docs/AGENTS.md): which industry template applies, and the
    # template's profile answers (validated by receptionist/agents/industries.py).
    industry = models.CharField(max_length=30, default='general', db_default='general')
    profile = models.JSONField(default=dict, db_default=models.Value({}, output_field=models.JSONField()), blank=True)
    # Milestone 6: progressive workspace setup answers (receptionist/platform/onboarding.py).
    onboarding = models.JSONField(default=dict, db_default=models.Value({}, output_field=models.JSONField()), blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'businesses'

    @property
    def crawl_in_progress(self):
        if not self.crawl_started_at:
            return False
        if self.crawl_finished_at is not None and self.crawl_finished_at >= self.crawl_started_at:
            return False
        stale_at = self.crawl_started_at + timedelta(seconds=CRAWL_STALE_AFTER_SECONDS)
        return timezone.now() < stale_at

    def __str__(self):
        return f"{self.name} ({self.tenant.name})"

    def get_default_persona(self):
        """
        The bot used when a visitor hasn't picked a department, or the
        business only has one bot (the common case). Auto-provisions one
        named "Ava" the first time a business is asked for it, preserving
        the old zero-config behavior from before multi-bot support.
        """
        persona = self.personas.filter(is_default=True).first()
        if persona:
            return persona
        persona = self.personas.first()
        if persona is None:
            persona = self.personas.create(is_default=True)
        elif not persona.is_default:
            persona.is_default = True
            persona.save(update_fields=['is_default'])
        return persona


class KnowledgeSource(models.Model):
    """
    One origin of knowledge for a Business: a crawled website page, an
    uploaded document (PDF/text), or pasted text. Owns its chunks, so a
    source can be refreshed, re-indexed or removed without touching any
    other source's knowledge. raw_text keeps the normalised, structure-
    preserving text (markdown-style headings, one block per line, form
    feeds between PDF pages) so re-indexing never needs the original file
    or a re-crawl. See knowledge/indexing.py.
    """
    KIND_CHOICES = [
        ('WEBSITE', 'Website page'),
        ('DOCUMENT', 'Uploaded document'),
        ('TEXT', 'Pasted text'),
        ('ENTRY', 'Business information'),
    ]
    STATUS_CHOICES = [
        ('PENDING', 'Queued'),
        ('PROCESSING', 'Processing'),
        ('INDEXED', 'Indexed'),
        ('FAILED', 'Failed'),
    ]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_sources')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='WEBSITE')
    url = models.URLField(max_length=2048, blank=True, help_text="Normalised page URL for WEBSITE sources.")
    title = models.CharField(max_length=300, blank=True)
    file_name = models.CharField(max_length=255, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    raw_text = models.TextField(blank=True)
    content_hash = models.CharField(max_length=64, blank=True, db_index=True)
    version = models.PositiveIntegerField(default=0, help_text="Incremented each time the content changes and is re-chunked.")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='PENDING')
    error = models.TextField(blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    last_fetched_at = models.DateTimeField(null=True, blank=True)
    last_indexed_at = models.DateTimeField(null=True, blank=True)
    # Trust (Milestone 2): verified_at is set only by an OWNER/ADMIN and is
    # cleared automatically when the content changes underneath it (a
    # re-crawled page, an edited entry by a non-admin).
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='verified_knowledge_sources')
    outdated_flagged_at = models.DateTimeField(null=True, blank=True,
                                               help_text="Set when someone marks this information as outdated.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    TRUST_CHOICES = [
        ('VERIFIED', 'Verified by the business'),
        ('AWAITING_VERIFICATION', 'Entered by the business, awaiting verification'),
        ('WEBSITE', 'Found on the website'),
        ('DOCUMENT', 'From an uploaded document'),
        ('OUTDATED', 'Possibly outdated'),
        ('CONFLICTING', 'Conflicts with other information'),
    ]

    class Meta:
        ordering = ['kind', 'url', 'id']
        indexes = [models.Index(fields=['business', 'kind'], name='kn_source_business_kind')]
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'kind', 'url'], condition=~models.Q(url=''),
                name='unique_business_source_url',
            ),
        ]

    @property
    def source_key(self):
        """The value stored on each chunk's source_url (and so in chat
        grounded_sources): the page URL, or a stable document:// key for
        uploads, which have no URL."""
        if self.url:
            return self.url
        from urllib.parse import quote
        if self.kind == 'ENTRY':
            return f"entry://{self.pk}/{quote(self.title or 'information')}"
        return f"document://{self.pk}/{quote(self.file_name or self.title or 'document')}"

    def freshness_reference(self):
        """When this information was last confirmed to be current."""
        return self.verified_at or self.last_fetched_at or self.last_indexed_at or self.updated_at

    def is_outdated(self, review_days=None, now=None):
        if self.outdated_flagged_at:
            return True
        days = self.business.knowledge_review_days if review_days is None else review_days
        reference = self.freshness_reference()
        if not days or reference is None:
            return False
        return reference < (now or timezone.now()) - timedelta(days=days)

    def base_trust(self):
        """Trust from how the information got here, ignoring age and conflicts."""
        if self.verified_at:
            return 'VERIFIED'
        if self.kind in ('ENTRY', 'TEXT'):
            return 'AWAITING_VERIFICATION'
        if self.kind == 'DOCUMENT':
            return 'DOCUMENT'
        return 'WEBSITE'

    def trust(self, conflicting_ids=(), review_days=None, now=None):
        """The single trust label shown to owners. Conflicts and staleness
        need attention first, so they take priority over the base label."""
        if self.pk in conflicting_ids:
            return 'CONFLICTING'
        if self.is_outdated(review_days=review_days, now=now):
            return 'OUTDATED'
        return self.base_trust()

    def __str__(self):
        return f"{self.business.name}: {self.title or self.url or self.file_name} [{self.status}]"


class KnowledgeChunk(models.Model):
    """
    One retrievable passage of a Business's knowledge, with its embedding
    vector, so the chatbot can ground its answers in real content instead
    of generic filler (see doc 2, "Crawl & learn"). source is null only for
    rows created before knowledge sources existed (migration 0021 links
    those where it can).
    """
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_chunks')
    source = models.ForeignKey(KnowledgeSource, on_delete=models.CASCADE, null=True, blank=True, related_name='chunks')
    source_url = models.URLField(max_length=2048)
    text = models.TextField()
    heading = models.CharField(max_length=500, blank=True, help_text="Heading path, e.g. 'Pricing › Drain services'.")
    position = models.PositiveIntegerField(default=0, help_text="Order of this chunk within its source.")
    page_number = models.PositiveIntegerField(null=True, blank=True, help_text="PDF page the chunk starts on.")
    content_hash = models.CharField(max_length=64, blank=True)
    embedding = models.JSONField(help_text="Dense vector from the embedding model, as a list of floats.")
    is_approved = models.BooleanField(default=True)
    embedding_model = models.CharField(max_length=100, default='BAAI/bge-small-en-v1.5')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['business', 'source_url', 'position']
        indexes = [
            models.Index(fields=['business', 'content_hash'], name='kn_chunk_business_hash'),
            models.Index(fields=['business', 'source'], name='kn_chunk_business_source'),
        ]

    def __str__(self):
        return f"{self.business.name}: {self.source_url} ({len(self.text)} chars)"


class ChatbotPersona(models.Model):
    """
    One named bot (name/tone/greeting) belonging to a Business (doc 2,
    "Persona generation"). A Business can have several - e.g. separate
    "Sales" and "Support" bots for different departments - all sharing the
    same business-level knowledge base. Exactly one per business is
    is_default, used when a visitor hasn't picked a department (or the
    business only has one bot, the common case).
    """
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='personas')
    is_default = models.BooleanField(default=False)
    name = models.CharField(max_length=100, default='Ava')

    TONE_CHOICES = [
        ('FRIENDLY', 'Friendly & Warm'),
        ('PROFESSIONAL', 'Professional'),
        ('CASUAL', 'Casual'),
        ('FORMAL', 'Formal'),
    ]
    tone = models.CharField(max_length=15, choices=TONE_CHOICES, default='FRIENDLY')

    # The language(s) this bot is allowed to reply to visitors in,
    # independent of whatever language the business's own crawled
    # knowledge base or dashboard happens to be written in. A bot can
    # support several at once - see chatbot.py's _generate_grounded_reply,
    # which detects which of these languages the visitor's own message is
    # written in and replies in kind, falling back to languages[0] (the
    # "primary" language - also what the deterministic, zero-AI-cost
    # canned replies in tone.py's CANNED_TRANSLATIONS always use, since
    # those never see the visitor's message to detect from) when nothing
    # matches. Extraction output (CapturedLead notes/summary) deliberately
    # stays in English regardless of this setting, since the owner-facing
    # dashboard/pipeline UI is English-only today - only the visitor-
    # facing conversation is multi-language.
    LANGUAGE_CHOICES = [
        ('en', 'English'),
        ('es', 'Spanish'),
        ('fr', 'French'),
        ('de', 'German'),
        ('pt', 'Portuguese'),
        ('it', 'Italian'),
        ('nl', 'Dutch'),
        ('ar', 'Arabic'),
        ('zh', 'Chinese (Simplified)'),
        ('hi', 'Hindi'),
    ]

    def _default_languages():
        return ['en']

    languages = models.JSONField(default=_default_languages)

    greeting = models.CharField(
        max_length=300,
        default="Hi! I'm here to help — what can I answer for you today?",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.business.name})"

    @property
    def primary_language(self):
        """The fallback/default language - used for canned replies (which
        never see a visitor message to detect from) and as the fallback
        when a grounded reply's language detection doesn't match any of
        this bot's configured languages. Defensive against a historical
        row somehow ending up with an empty list."""
        return self.languages[0] if self.languages else 'en'


class ChatConversation(models.Model):
    """One visitor's conversation with a Business's chatbot widget."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='conversations')
    visitor_id = models.CharField(max_length=64, default=_generate_visitor_id, db_index=True)
    persona = models.ForeignKey(
        'ChatbotPersona', on_delete=models.SET_NULL, null=True, blank=True, related_name='conversations',
        help_text="Which of the business's bots the visitor picked (or the default) when this conversation started.",
    )

    STATUS_CHOICES = [
        ('ACTIVE', 'Active'),
        ('ESCALATED', 'Escalated to Human'),
        ('CLOSED', 'Closed'),
    ]
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='receptionist_conversations')
    # Milestone 6: optional organisational placement (see docs/PLATFORM.md).
    business_location = models.ForeignKey('BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL, related_name='conversations')
    customer = models.ForeignKey('Customer', null=True, blank=True, on_delete=models.SET_NULL, related_name='conversations')
    department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.SET_NULL, related_name='conversations')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    # Milestone 5: the specialised agent currently answering (receptionist, sales, support).
    active_agent = models.CharField(max_length=40, blank=True, db_default='')

    # Phase 4 (docs/OMNICHANNEL.md): which channel the conversation runs on.
    # Existing rows are website chats (db_default), whose channel row stays
    # empty - the website chat is a built-in channel, not a Channel record.
    channel = models.ForeignKey('Channel', null=True, blank=True, on_delete=models.SET_NULL, related_name='conversations')
    channel_type = models.CharField(max_length=12, choices=CHANNEL_TYPE_CHOICES, default='WEBSITE', db_default='WEBSITE')
    # Phase 5: where a WEBSITE conversation started. '' = the chat widget (all
    # conversations before Phase 5); CUSTOMER_PAGE = an enquiry or request
    # from the business's LeadGenius customer page.
    origin = models.CharField(max_length=15, blank=True, db_default='',
                              choices=[('', 'Chat widget or channel'), ('CUSTOMER_PAGE', 'Customer page')])
    external_thread_id = models.CharField(max_length=255, blank=True, db_default='',
                                          help_text='Provider thread reference, e.g. the first email Message-ID.')
    contact_address = models.CharField(max_length=255, blank=True, db_default='',
                                       help_text="The customer's address on this channel (email, phone, platform user id).")
    contact_name = models.CharField(max_length=150, blank=True, db_default='')
    subject = models.CharField(max_length=300, blank=True, db_default='')
    PRIORITY_CHOICES = [('LOW', 'Low'), ('NORMAL', 'Normal'), ('HIGH', 'High'), ('URGENT', 'Urgent')]
    priority = models.CharField(max_length=8, choices=PRIORITY_CHOICES, default='NORMAL', db_default='NORMAL')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='assigned_conversations')
    taken_over_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    last_customer_message_at = models.DateTimeField(null=True, blank=True,
                                                    help_text="Start of the provider's reply window (WhatsApp, Messenger, Instagram).")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [models.Index(fields=['business', 'channel_type', '-updated_at'], name='conversation_channel_recent'),
                   models.Index(fields=['channel', 'contact_address'], name='conversation_contact')]

    def __str__(self):
        return f"Conversation {self.id} - {self.business.name} ({self.status})"


class ChatMessage(models.Model):
    """One turn in a ChatConversation."""
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name='messages')

    ROLE_CHOICES = [
        ('VISITOR', 'Visitor'),
        ('ASSISTANT', 'Assistant'),
        ('STAFF', 'Staff'),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    text = models.TextField()

    URGENCY_CHOICES = [
        ('LOW', 'Low'),
        ('MEDIUM', 'Medium'),
        ('HIGH', 'High'),
        ('CRITICAL', 'Critical'),
    ]
    urgency = models.CharField(max_length=10, choices=URGENCY_CHOICES, blank=True,
                                help_text="Set on VISITOR messages by the urgency classifier.")

    TIER_CHOICES = [
        ('TIER1_FAST', 'Tier 1 - Fast Model'),
        ('TIER2_ESCALATED', 'Tier 2 - Escalated Model'),
        ('TIER3_HUMAN', 'Tier 3 - Escalated to Human'),
    ]
    tier_used = models.CharField(max_length=20, choices=TIER_CHOICES, blank=True,
                                  help_text="Set on ASSISTANT messages by the router.")
    grounded_sources = models.JSONField(default=list, blank=True,
                                         help_text="source_urls of KnowledgeChunks used to ground this reply.")
    agent = models.CharField(max_length=40, blank=True, db_default='', help_text="Agent that wrote this ASSISTANT message.")

    # Phase 4: channel and delivery. Website messages need no delivery (the
    # widget reads them from the database), so their status stays ''.
    channel = models.ForeignKey('Channel', null=True, blank=True, on_delete=models.SET_NULL, related_name='messages')
    channel_type = models.CharField(max_length=12, choices=CHANNEL_TYPE_CHOICES, default='WEBSITE', db_default='WEBSITE')
    external_id = models.CharField(max_length=255, blank=True, db_default='', help_text='Provider message id.')
    DELIVERY_CHOICES = [('', 'Not applicable'), ('QUEUED', 'Queued'), ('SENDING', 'Sending'), ('SENT', 'Sent'),
                        ('DELIVERED', 'Delivered'), ('READ', 'Read'), ('FAILED', 'Failed'),
                        ('UNKNOWN', 'Unknown'), ('CANCELLED', 'Not sent')]
    delivery_status = models.CharField(max_length=10, choices=DELIVERY_CHOICES, blank=True, db_default='')
    delivery_error = models.CharField(max_length=300, blank=True, db_default='')
    delivery_attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    status_updated_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    metadata = models.JSONField(default=dict, blank=True, db_default=models.Value({}, output_field=models.JSONField()),
                                help_text='Channel details, e.g. email message_id/in_reply_to/subject, template name.')

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        constraints = [models.UniqueConstraint(fields=['channel', 'external_id'], name='unique_channel_message',
                                               condition=~models.Q(external_id='') & models.Q(channel__isnull=False))]

    def __str__(self):
        return f"{self.role}: {self.text[:50]}"


# Highest-to-lowest urgency, used for priority-queue ordering and for
# deciding whether a message is worth waking someone up over (compared
# against each Business's push_min_urgency).
URGENCY_RANK = {'CRITICAL': 3, 'HIGH': 2, 'MEDIUM': 1, 'LOW': 0}


class PushSubscription(models.Model):
    """
    A subscribed browser or phone (Web Push works on both — see doc 3
    Phase 5's "subscribed browser and a subscribed phone"). Registered via
    the browser's PushManager against VAPID_PUBLIC_KEY.
    """
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='push_subscriptions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              null=True, blank=True, related_name='push_subscriptions')
    endpoint = models.URLField(max_length=500)
    p256dh_key = models.CharField(max_length=200)
    auth_key = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'user', 'endpoint'], name='unique_business_user_push')]

    def __str__(self):
        return f"PushSubscription for {self.business.name} ({self.endpoint[:40]}...)"


class CapturedLead(models.Model):
    """
    A lead captured from a chatbot conversation — deliberately separate
    from lead.Lead (that model belongs to the outbound-campaign system;
    this one is the lighter-weight record of "someone chatted with the
    receptionist and left contact info").
    """
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='captured_leads')
    conversation = models.OneToOneField(ChatConversation, on_delete=models.CASCADE, related_name='captured_lead')

    name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    notes = models.TextField(blank=True)  # AI one-sentence summary of what they need (see chatbot.extract_lead_info)

    # Structured qualification, filled in by the same single extraction
    # call that already produces notes/name/email/phone (chatbot.
    # extract_lead_info) - never a second AI call just for these. Every
    # field stays blank rather than guessed when the transcript doesn't
    # say - see extract_lead_info's prompt.
    interest = models.CharField(max_length=200, blank=True)  # what service/product they're after
    location = models.CharField(max_length=150, blank=True)  # only if volunteered
    PREFERRED_CONTACT_CHOICES = [('EMAIL', 'Email'), ('PHONE', 'Phone'), ('EITHER', 'Either')]
    preferred_contact_method = models.CharField(max_length=10, blank=True, choices=PREFERRED_CONTACT_CHOICES)
    preferred_time = models.CharField(max_length=150, blank=True)  # free text - "ASAP", "weekday mornings", etc.

    # Deterministic, not AI-generated - see chatbot.recommend_next_action.
    # Computed from urgency + which contact method is already known, so
    # it's available immediately (the extraction call is async and may
    # still be running) and costs nothing to recompute.
    recommended_action = models.CharField(max_length=200, blank=True)

    ACTION_INTENT_CHOICES = [
        ('REQUEST_CALLBACK', 'Request callback'),
        ('REQUEST_QUOTE', 'Request quote'),
        ('GENERAL_ENQUIRY', 'General enquiry'),
        ('REQUEST_APPOINTMENT', 'Request appointment'),
        ('REQUEST_RESERVATION', 'Request table reservation'),
    ]
    # Deterministic keyword classification (chatbot.classify_action_intent),
    # same spirit as classify_urgency - not a claim that any external
    # action (booking, etc.) was actually performed.
    action_intent = models.CharField(max_length=20, blank=True, choices=ACTION_INTENT_CHOICES)

    # How many VISITOR messages existed the last time extract_lead_info
    # ran for this lead - lets capture_lead_from_conversation skip
    # re-running the extraction (and its AI call) when nothing new has
    # been said since, instead of re-extracting on every single
    # subsequent message in a long escalated thread.
    extraction_message_count = models.PositiveIntegerField(default=0)

    urgency = models.CharField(max_length=10, choices=ChatMessage.URGENCY_CHOICES, default='LOW')

    # Matches spec section 7.1's Lead Pipeline Kanban columns exactly.
    STATUS_CHOICES = [
        ('NEW', 'New'),
        ('CONTACTED', 'Contacted'),
        ('QUALIFIED', 'Qualified'),
        ('BOOKED', 'Booked'),
        ('WON', 'Won'),
        ('LOST', 'Lost'),
    ]
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='NEW')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='receptionist_leads')
    # Milestone 6: optional organisational placement (see docs/PLATFORM.md).
    business_location = models.ForeignKey('BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL, related_name='leads')
    customer = models.ForeignKey('Customer', null=True, blank=True, on_delete=models.SET_NULL, related_name='leads')
    department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.SET_NULL, related_name='leads')
    follow_up_at = models.DateTimeField(null=True, blank=True)
    estimated_value = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Milestone 5: structured facts agents recorded, e.g. {'qualification': {...}, 'reservation': {...}}.
    details = models.JSONField(default=dict, db_default=models.Value({}, output_field=models.JSONField()), blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name or self.email or self.phone or 'Lead'} - {self.business.name}"


class WebsiteConnection(models.Model):
    """One installation per business; private connection keys never reach visitors."""
    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name='website_connection')
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    site_url = models.URLField()
    platform = models.CharField(max_length=20, default='wordpress')
    state = models.CharField(max_length=15, default='PENDING', choices=[
        ('PENDING', 'Waiting for installation'), ('CONNECTED', 'Connected'), ('DISCONNECTED', 'Disconnected'),
    ])
    # A finer-grained view of the same lifecycle than `state`, purely
    # additive - drives the step-by-step install progress UI. `state` is
    # untouched and keeps meaning what it always has (auth/origin checks,
    # the connected/not-connected badge); `status` and `state` are allowed
    # to diverge, e.g. state=CONNECTED + status=VERIFY_FAILED means the
    # credential is valid but the widget wasn't found live yet.
    status = models.CharField(max_length=16, default='PENDING', choices=[
        ('PENDING', 'Website found'), ('AUTHORIZING', 'Connecting'), ('CONNECTED', 'Access granted'),
        ('INSTALLING', 'Installing receptionist'), ('INSTALLED', 'Receptionist installed'),
        ('VERIFYING', 'Checking installation'), ('VERIFIED', 'Ready'),
        ('AUTH_FAILED', 'Could not connect'), ('INSTALL_FAILED', 'Could not install'),
        ('VERIFY_FAILED', 'Could not verify'), ('DISCONNECTED', 'Disconnected'),
    ])
    brand_color = models.CharField(max_length=7, default='#06b6d4')
    bootstrap_digest = models.CharField(max_length=64, blank=True)
    bootstrap_expires_at = models.DateTimeField(null=True, blank=True)
    credential_digest = models.CharField(max_length=64, blank=True)
    # Generic fields for OAuth+API connectors (Webflow, and future ones) -
    # unlike WordPress's hashed-only credential, these need the plaintext
    # again for later API calls, so the token is encrypted, not hashed.
    external_site_id = models.CharField(max_length=64, blank=True)
    access_token_encrypted = models.TextField(blank=True)
    widget_install_id = models.CharField(max_length=64, blank=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class KnowledgeGap(models.Model):
    """
    A topic visitors keep asking about that the knowledge base can't
    confidently answer (chatbot.answer_question's 'no_matching_knowledge'
    handoff reason). Each row is a *group* of semantically similar
    questions, not one row per raw message - grouping is done by reusing
    the same embedding pipeline already paid for by KB ingestion
    (services.embed_texts/_cosine_similarity), matching a new question
    against this business's existing open gaps above a similarity
    threshold before creating a new one. This is a practical approximation,
    not guaranteed-accurate semantic clustering.
    """
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_gaps')
    representative_question = models.CharField(max_length=300)  # the first question that started this group
    embedding = models.JSONField()
    occurrence_count = models.PositiveIntegerField(default=1)
    last_seen_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)  # set once the business has addressed it (e.g. updated their site/KB)

    class Meta:
        ordering = ['-occurrence_count', '-last_seen_at']

    def __str__(self):
        return f"{self.business.name}: {self.representative_question} ({self.occurrence_count}x)"
    updated_at = models.DateTimeField(auto_now=True)


class KnowledgeIngestionJob(models.Model):
    """
    One background knowledge operation (website crawl, document indexing,
    or re-index) and its outcome, so the dashboard and mobile app can show
    pending / processing / indexed / partial / failed with the reason,
    rather than only "a crawl is or isn't running".
    """
    KIND_CHOICES = [
        ('CRAWL', 'Website crawl'),
        ('DOCUMENT', 'Document indexing'),
        ('REINDEX', 'Re-index'),
        ('ENTRY', 'Business information'),
    ]
    STATUS_CHOICES = [
        ('PENDING', 'Queued'),
        ('PROCESSING', 'Processing'),
        ('SUCCEEDED', 'Indexed'),
        ('PARTIAL', 'Partially indexed'),
        ('FAILED', 'Failed'),
    ]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_jobs')
    source = models.ForeignKey(KnowledgeSource, on_delete=models.SET_NULL, null=True, blank=True, related_name='jobs')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='knowledge_jobs')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='PENDING')
    stats = models.JSONField(default=dict, blank=True)
    failures = models.JSONField(default=list, blank=True, help_text="[{'url' or 'source', 'error'}] for partial failures.")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['business', '-created_at'], name='kn_job_business_created')]

    def __str__(self):
        return f"{self.business.name}: {self.kind} {self.status}"


class KnowledgeEntry(models.Model):
    """
    Business information entered directly by the owner or team (Milestone
    2): FAQs, products, services, policies, opening hours, pricing,
    delivery and locations. Structured fields live in `data` (validated per
    kind by KnowledgeEntrySerializer) and are rendered to text by
    knowledge/entries.py into the entry's own KnowledgeSource, so entries
    flow through exactly the same chunking, embedding, retrieval, trust and
    conflict handling as website pages and documents.
    """
    KIND_CHOICES = [
        ('FAQ', 'Question & answer'),
        ('PRODUCT', 'Product'),
        ('SERVICE', 'Service'),
        ('POLICY', 'Policy'),
        ('HOURS', 'Opening hours'),
        ('PRICING', 'Pricing'),
        ('DELIVERY', 'Delivery'),
        ('LOCATION', 'Location'),
        ('GENERAL', 'Other information'),
    ]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_entries')
    source = models.OneToOneField(KnowledgeSource, on_delete=models.CASCADE, related_name='entry')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    title = models.CharField(max_length=300, help_text="The question for an FAQ; the name for everything else.")
    body = models.TextField(blank=True, max_length=20000)
    data = models.JSONField(default=dict, blank=True)
    # Phase 5 (docs/CUSTOMER_EXPERIENCE.md §5): an entry is shown on the
    # business's public page only when someone chose to publish it. Nothing in
    # the Knowledge Centre is public by default.
    is_public = models.BooleanField(default=False, db_default=False)
    category = models.CharField(max_length=100, blank=True, db_default='',
                                help_text='Catalogue category for products and services, e.g. "Mains".')
    sort_order = models.IntegerField(default=0, db_default=0)
    created_from_gap = models.ForeignKey(KnowledgeGap, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='entries')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['kind', 'title', 'id']
        indexes = [models.Index(fields=['business', 'kind'], name='kn_entry_business_kind')]

    def __str__(self):
        return f"{self.business.name}: {self.get_kind_display()} - {self.title}"


class KnowledgeConflict(models.Model):
    """
    Two sources stating different values for the same thing (a price for
    the same item, opening hours for the same day), found by
    knowledge/governance.py after indexing. The owner resolves it by
    keeping one side (which verifies it and un-verifies the other), by
    writing the correct answer (a verified entry that outranks both), or by
    dismissing it. The fingerprint includes the values, so a dismissed
    conflict stays dismissed until either side changes.
    """
    KIND_CHOICES = [('PRICE', 'Price'), ('HOURS', 'Opening hours')]
    STATUS_CHOICES = [('OPEN', 'Needs a decision'), ('RESOLVED', 'Resolved'), ('DISMISSED', 'Dismissed')]
    RESOLUTION_CHOICES = [
        ('KEEP_A', 'Kept the first source'),
        ('KEEP_B', 'Kept the second source'),
        ('NEW_ANSWER', 'Entered the correct information'),
        ('DISMISSED', 'Not a real conflict'),
        ('SOURCE_CHANGED', 'The information changed and no longer conflicts'),
    ]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='knowledge_conflicts')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    subject = models.CharField(max_length=200, help_text="What the sources disagree about, e.g. 'sourdough loaf' or 'Saturday'.")
    source_a = models.ForeignKey(KnowledgeSource, on_delete=models.CASCADE, related_name='+')
    source_b = models.ForeignKey(KnowledgeSource, on_delete=models.CASCADE, related_name='+')
    values_a = models.JSONField(default=list)
    values_b = models.JSONField(default=list)
    excerpt_a = models.CharField(max_length=500, blank=True)
    excerpt_b = models.CharField(max_length=500, blank=True)
    fingerprint = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='OPEN')
    resolution = models.CharField(max_length=15, choices=RESOLUTION_CHOICES, blank=True)
    resolution_entry = models.ForeignKey(KnowledgeEntry, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    resolved_at = models.DateTimeField(null=True, blank=True)
    last_detected_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['status', '-last_detected_at']
        constraints = [models.UniqueConstraint(fields=['business', 'fingerprint'], name='unique_business_conflict')]
        indexes = [models.Index(fields=['business', 'status'], name='kn_conflict_business_status')]

    def __str__(self):
        return f"{self.business.name}: {self.kind} conflict about {self.subject} [{self.status}]"


# ── AI provider settings and usage (Milestone 3, docs/AI_PROVIDERS.md) ────

class AIProviderApproval(models.Model):
    """A business's explicit decision about one AI provider. Without a row the
    platform default applies (settings.AI_DEFAULT_APPROVED_PROVIDERS for
    providers that do not require explicit approval; never for those that do)."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='ai_provider_approvals')
    provider = models.CharField(max_length=40)
    approved = models.BooleanField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'provider'], name='unique_ai_provider_approval')]

    def __str__(self):
        return f"{self.business.name}: {self.provider} {'approved' if self.approved else 'blocked'}"


class AITaskPreference(models.Model):
    """A business's preferred model for one kind of AI work; tried first when
    it is configured, approved and capable, otherwise the default applies."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='ai_task_preferences')
    task = models.CharField(max_length=40)
    provider = models.CharField(max_length=40)
    model = models.CharField(max_length=120)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'task'], name='unique_ai_task_preference')]


class AISettingsChange(models.Model):
    """Audit trail of AI provider settings changes. Never holds credentials."""
    ACTIONS = [('PROVIDER_APPROVED', 'Provider approved'), ('PROVIDER_BLOCKED', 'Provider blocked'),
               ('PROVIDER_RESET', 'Provider returned to default'), ('TASK_MODEL_SET', 'Task model chosen'),
               ('TASK_MODEL_CLEARED', 'Task model returned to default'),
               ('ACTIONS_ENABLED', 'AI actions turned on'), ('ACTIONS_DISABLED', 'AI actions turned off'),
               ('TOOL_UPDATED', 'AI action settings changed'),
               ('AGENT_UPDATED', 'Agent settings changed'), ('PROFILE_UPDATED', 'Business profile updated'),
               # Milestone 6
               ('CAPABILITY_UPDATED', 'Feature switched on or off'), ('LOCATION_UPDATED', 'Location changed'),
               ('DEPARTMENT_UPDATED', 'Department changed'), ('ACCESS_UPDATED', 'Team member access changed'), ('CHANNEL_CONNECTED', 'Channel connected'),
               ('CHANNEL_UPDATED', 'Channel settings changed'), ('CHANNEL_DISCONNECTED', 'Channel disconnected'),
               ('COMMUNICATION_UPDATED', 'Communication settings changed'),
               ('ONBOARDING_UPDATED', 'Workspace setup answered'),
               # Phase 5
               ('EXPERIENCE_UPDATED', 'Customer page settings changed'),
               ('EXPERIENCE_PUBLISHED', 'Customer page published or unpublished'),
               ('CATALOGUE_UPDATED', 'Catalogue or public information changed'),
               ('RESTAURANT_UPDATED', 'Restaurant settings, floor or periods changed'),
               ('MENU_UPDATED', 'Menu changed')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='ai_settings_changes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    action = models.CharField(max_length=30, choices=ACTIONS)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['business', 'created_at'], name='ai_change_business_created')]


class AIUsageRecord(models.Model):
    """One attempt to call an AI model. Token counts are what the provider
    reported (null when it did not); cost uses the registry pricing named in
    pricing_version (null when usage or pricing is unknown - never estimated).
    Written in bulk by a Celery task, off the customer's request path."""
    request_id = models.UUIDField(db_index=True)
    attempt = models.PositiveSmallIntegerField(default=1)
    tenant = models.ForeignKey(Tenant, null=True, blank=True, on_delete=models.CASCADE, related_name='ai_usage_records')
    business = models.ForeignKey(Business, null=True, blank=True, on_delete=models.CASCADE, related_name='ai_usage_records')
    task = models.CharField(max_length=40)
    provider = models.CharField(max_length=40)
    model = models.CharField(max_length=120)
    success = models.BooleanField()
    status = models.CharField(max_length=40)
    error_class = models.CharField(max_length=30, blank=True)
    is_fallback = models.BooleanField(default=False)
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)
    total_tokens = models.PositiveIntegerField(null=True, blank=True)
    estimated_cost = models.DecimalField(max_digits=14, decimal_places=8, null=True, blank=True)
    currency = models.CharField(max_length=8, blank=True)
    pricing_version = models.CharField(max_length=60, blank=True)
    cost_status = models.CharField(max_length=20)  # calculated | pricing_unknown | usage_unavailable
    agent = models.CharField(max_length=40, blank=True, db_default='', db_index=True)  # Milestone 5: which agent made the call
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=['business', 'created_at'], name='ai_usage_business_created'),
            models.Index(fields=['tenant', 'created_at'], name='ai_usage_tenant_created'),
        ]

    def __str__(self):
        return f"{self.provider}/{self.model} {self.task} {'ok' if self.success else self.status}"


# ── AI tool execution (Milestone 4, docs/AI_TOOLS.md) ──────────────────────

class ToolSetting(models.Model):
    """A business's choice for one registered tool. Without a row the
    registry default applies."""
    APPROVAL_CHOICES = [('DEFAULT', 'Registry default'), ('ALWAYS', 'Always ask'), ('AUTO', 'Run automatically')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='tool_settings')
    tool = models.CharField(max_length=60)
    enabled = models.BooleanField(default=True)
    approval = models.CharField(max_length=10, choices=APPROVAL_CHOICES, default='DEFAULT')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'tool'], name='unique_business_tool_setting')]


class ToolExecution(models.Model):
    """One request to run a registered tool - its validated (redacted)
    arguments, who/what asked, the approval decision and the outcome.
    The idempotency key is unique per business, so a repeated request
    returns this record instead of running again."""
    STATUS_CHOICES = [
        ('REQUESTED', 'Requested'), ('AWAITING_APPROVAL', 'Awaiting approval'), ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'), ('RUNNING', 'Running'), ('COMPLETED', 'Completed'), ('FAILED', 'Failed'),
        ('CANCELLED', 'Cancelled'),
    ]
    RISK_CHOICES = [('LOW', 'Low'), ('MEDIUM', 'Medium'), ('HIGH', 'High')]
    ACTOR_CHOICES = [('RECEPTIONIST', 'AI receptionist'), ('USER', 'Team member'), ('SYSTEM', 'System'),
                     ('STAFF_AGENT', 'AI assistant (for a team member)')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name='tool_executions')
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='tool_executions')
    conversation = models.ForeignKey(ChatConversation, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='tool_executions')
    lead = models.ForeignKey(CapturedLead, null=True, blank=True, on_delete=models.SET_NULL, related_name='tool_executions')
    tool = models.CharField(max_length=60)
    arguments = models.JSONField(default=dict, blank=True)
    risk = models.CharField(max_length=6, choices=RISK_CHOICES)
    actor = models.CharField(max_length=12, choices=ACTOR_CHOICES)
    agent = models.CharField(max_length=40, blank=True, db_default='')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=120, blank=True)
    ai_request_id = models.CharField(max_length=40, blank=True)
    approval_required = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='REQUESTED')
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.CharField(max_length=300, blank=True)
    idempotency_key = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['business', 'idempotency_key'], name='unique_tool_idempotency')]
        indexes = [
            models.Index(fields=['business', 'status', 'created_at'], name='tool_exec_business_status'),
            models.Index(fields=['business', 'created_at'], name='tool_exec_business_created'),
        ]

    def __str__(self):
        return f"{self.tool} [{self.status}] {self.business.name}"


class LeadNote(models.Model):
    """An internal note on a captured lead (staff or AI). Never shown to the customer."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='lead_notes')
    lead = models.ForeignKey(CapturedLead, on_delete=models.CASCADE, related_name='internal_notes')
    text = models.TextField(max_length=2000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    execution = models.ForeignKey(ToolExecution, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    KIND_CHOICES = [('NOTE', 'Note'), ('SUPPORT_ISSUE', 'Support issue'), ('QUALIFICATION', 'Qualification')]
    kind = models.CharField(max_length=15, choices=KIND_CHOICES, default='NOTE', db_default='NOTE')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


# ── Milestone 5: specialised agents (docs/AGENTS.md) ──────────────────────

class AgentSetting(models.Model):
    """A business's configuration of one registered agent. Can only narrow
    what the registry allows (tools are intersected with the agent's list)."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='agent_settings')
    agent = models.CharField(max_length=40)
    enabled = models.BooleanField(default=True)
    instructions = models.TextField(blank=True, max_length=1500,
                                    help_text="Extra guidance from the business. Cannot override safety rules.")
    tools = models.JSONField(null=True, blank=True, help_text="Subset of the agent's tools; null = the agent's defaults.")
    escalation = models.JSONField(default=dict, blank=True, help_text="Toggles for the agent's configurable escalation rules.")
    # Phase 3: agent-specific options, validated by the agent's own module
    # (e.g. the sales agent's qualification fields, agents/qualification.py).
    options = models.JSONField(default=dict, blank=True, db_default=models.Value({}, output_field=models.JSONField()))
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'agent'], name='unique_agent_setting')]


class AgentHandover(models.Model):
    """One controlled handover between agents (or to a person) in a conversation."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='agent_handovers')
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name='agent_handovers')
    from_agent = models.CharField(max_length=40)
    to_agent = models.CharField(max_length=40)  # an agent id, or 'human'
    reason = models.CharField(max_length=40)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        indexes = [models.Index(fields=['business', 'created_at'], name='agent_handover_business')]


class AgentActivity(models.Model):
    """One agent turn (Phase 3, docs/AGENT_INTELLIGENCE.md): which agent
    answered, the detected intent, why that agent was chosen, what happened,
    which tools ran and what customer context was used. Records decisions,
    never the model's reasoning or the system instructions."""
    KIND_CHOICES = [('CUSTOMER', 'Customer conversation'), ('STAFF', 'Team question')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='agent_activities')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    agent = models.CharField(max_length=40)
    conversation = models.ForeignKey(ChatConversation, null=True, blank=True, on_delete=models.CASCADE,
                                     related_name='agent_activities')
    customer = models.ForeignKey('Customer', null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name='agent_activities')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+', help_text='The team member who asked (staff agents).')
    business_location = models.ForeignKey('BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='+')
    department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    intent = models.CharField(max_length=40, blank=True)
    intent_confidence = models.FloatField(null=True, blank=True)
    intents = models.JSONField(default=list, blank=True)
    selection = models.CharField(max_length=60, blank=True, help_text='Why this agent answered, e.g. kept, handover:purchase_intent.')
    outcome = models.CharField(max_length=40, blank=True)
    tier = models.CharField(max_length=20, blank=True)
    tools = models.JSONField(default=list, blank=True, help_text='[{tool, status}] for this turn.')
    customer_context = models.JSONField(default=dict, blank=True, help_text='What customer context was used (ids and basis only).')
    flags = models.JSONField(default=list, blank=True, help_text='Quality flags, e.g. unverified_numbers.')
    duration_ms = models.PositiveIntegerField(default=0)
    # AI reliability overhaul: where the turn's time went, e.g.
    # {"retrieval_ms": 40, "retrieval_calls": 1, "ai_ms": 980, "ai_calls": 1}
    # (receptionist/timing.py). Durations and counts only.
    stages = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['business', '-created_at'], name='agent_activity_recent'),
                   models.Index(fields=['business', 'agent', '-created_at'], name='agent_activity_agent')]


# ── Milestone 6: business platform foundation (docs/PLATFORM.md) ──────────

class BusinessLocation(models.Model):
    """A branch, office, store, campus or property of a Business. Optional: a
    business with no premises has none. Billing counts these (minimum one per
    Business - see receptionist/platform/entitlements.py)."""
    KIND_CHOICES = [('BRANCH', 'Branch'), ('OFFICE', 'Office'), ('STORE', 'Store'), ('CAMPUS', 'Campus'),
                    ('PROPERTY', 'Property'), ('OTHER', 'Other')]
    STATUS_CHOICES = [('ACTIVE', 'Active'), ('INACTIVE', 'Inactive')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='locations')
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, max_length=1000)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='BRANCH')
    address = models.CharField(max_length=500, blank=True)
    city = models.CharField(max_length=200, blank=True)
    country = models.CharField(max_length=100, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    timezone = models.CharField(max_length=60, blank=True)
    hours = models.JSONField(default=dict, blank=True, help_text='{"mon": [{"open": "09:00", "close": "17:00"}], "sun": []}')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    is_primary = models.BooleanField(default=False)
    config = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_primary', 'name']
        constraints = [models.UniqueConstraint(fields=['business'], condition=models.Q(is_primary=True),
                                               name='one_primary_location_per_business')]

    def __str__(self):
        return f"{self.name} ({self.business.name})"


class Department(models.Model):
    """A team inside a Business (Kitchen, Admissions, Sales...). Managers are
    DepartmentMembership rows with role MANAGER."""
    STATUS_CHOICES = [('ACTIVE', 'Active'), ('INACTIVE', 'Inactive')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='departments')
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, max_length=1000)
    location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL, related_name='departments')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    config = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['business', 'name'], name='unique_department_name')]

    def __str__(self):
        return f"{self.name} ({self.business.name})"


class DepartmentMembership(models.Model):
    ROLE_CHOICES = [('MEMBER', 'Member'), ('MANAGER', 'Manager')]

    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='department_memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='MEMBER')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['department', 'user'], name='unique_department_member')]


class MemberAccess(models.Model):
    """Optional restrictions on a team member (MEMBER role) within a tenant.
    No row, or ALL, means the member sees everything, as before Milestone 6."""
    SCOPE_CHOICES = [('ALL', 'All'), ('SELECTED', 'Only selected')]

    membership = models.OneToOneField('accounts.TenantMembership', on_delete=models.CASCADE, related_name='access')
    location_scope = models.CharField(max_length=10, choices=SCOPE_CHOICES, default='ALL')
    locations = models.ManyToManyField(BusinessLocation, blank=True, related_name='member_access')
    department_scope = models.CharField(max_length=10, choices=SCOPE_CHOICES, default='ALL',
                                        help_text='SELECTED = only the departments the member belongs to.')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)


class BusinessCapabilitySetting(models.Model):
    """A business's own on/off choice for a capability, and an optional
    restriction set by LeadGenius staff (Django admin) - never by the business."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='capability_settings')
    capability = models.CharField(max_length=50)
    enabled = models.BooleanField(default=True)
    restricted = models.BooleanField(default=False, help_text='Set by LeadGenius staff only.')
    restriction_reason = models.CharField(max_length=300, blank=True)
    config = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'capability'], name='unique_business_capability')]



# ── Customer intelligence (Milestone 7 / LeadGenius 3.0 Phase 1) ─────────
#
# One profile per person per business. Profiles are created from captured
# leads (see receptionist/customers/identity.py) and by staff. Nothing here is
# ever merged automatically: unverified contact details only *suggest*
# duplicates; a merge is a manual, audited, reversible staff action.
# docs/CUSTOMER_INTELLIGENCE.md describes the rules.

class Customer(models.Model):
    STATUS_CHOICES = [('ACTIVE', 'Active'), ('ARCHIVED', 'Archived'), ('MERGED', 'Merged'), ('ERASED', 'Erased')]
    CHANNEL_CHOICES = [('', 'No preference'), ('EMAIL', 'Email'), ('PHONE', 'Phone'), ('SMS', 'SMS'),
                       ('WHATSAPP', 'WhatsApp'), ('CHAT', 'Website chat'),
                       ('INSTAGRAM', 'Instagram'), ('MESSENGER', 'Facebook Messenger')]
    SOURCE_CHOICES = [('WEBSITE_CHAT', 'Website chat'), ('STAFF', 'Added by staff'), ('IMPORT', 'Import'),
                      ('OTHER', 'Other'), ('EMAIL', 'Email'), ('WHATSAPP', 'WhatsApp'), ('INSTAGRAM', 'Instagram'),
                      ('MESSENGER', 'Facebook Messenger'), ('SMS', 'SMS'), ('CUSTOMER_PAGE', 'Customer page')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customers')
    display_name = models.CharField(max_length=150, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    merged_into = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='merged_from')
    preferred_channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, blank=True, default='')
    primary_location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name='customers')
    source = models.CharField(max_length=15, choices=SOURCE_CHOICES, default='WEBSITE_CHAT')
    tags = models.JSONField(default=list, blank=True)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['business', 'status', '-last_seen_at'], name='customer_business_recent')]

    def __str__(self):
        return f"{self.display_name or 'Customer'} #{self.pk} ({self.business.name})"


class CustomerContact(models.Model):
    """An email address or phone number. `verified` is set only by an explicit
    staff action (or, later, a verified channel) - never by what a visitor
    typed. A verified value belongs to at most one customer per business."""
    KIND_CHOICES = [('EMAIL', 'Email'), ('PHONE', 'Phone')]
    SOURCE_CHOICES = [('CONVERSATION', 'Given in a conversation'), ('STAFF', 'Entered by staff'),
                      ('IMPORT', 'Import'), ('CUSTOMER_PAGE', 'Given on the customer page')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_contacts')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='contacts')
    kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    value = models.CharField(max_length=254, help_text='As given, for display.')
    normalized = models.CharField(max_length=254, db_index=True, help_text='Lower-case email / digits-only phone.')
    is_primary = models.BooleanField(default=False)
    verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+')
    verification_method = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=15, choices=SOURCE_CHOICES, default='CONVERSATION')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['customer', 'kind', 'normalized'], name='unique_contact_per_customer'),
            models.UniqueConstraint(fields=['business', 'kind', 'normalized'], condition=models.Q(verified=True),
                                    name='unique_verified_contact_per_business'),
        ]
        indexes = [models.Index(fields=['business', 'kind', 'normalized'], name='contact_lookup')]


class CustomerMemory(models.Model):
    """Something known about a customer. STATED = the customer said it (or
    staff recorded what the customer said); INFERRED = derived, a guess. An
    inferred fact only becomes VERIFIED through a named staff action, which
    is recorded - never silently. Expired memories are never shown or used."""
    KIND_CHOICES = [('STATED', 'Stated by the customer'), ('INFERRED', 'Inferred')]
    STATUS_CHOICES = [('UNVERIFIED', 'Unverified'), ('VERIFIED', 'Verified'), ('REJECTED', 'Rejected')]
    SOURCE_CHOICES = [('CONVERSATION', 'Conversation'), ('STAFF', 'Staff'), ('AI', 'AI'), ('IMPORT', 'Import')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_memories')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='memories')
    location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                 help_text='Set when the fact only applies at one location.')
    key = models.CharField(max_length=60, help_text="e.g. 'preferred_time', 'interest', 'seating'.")
    fact = models.CharField(max_length=500)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default='STATED')
    source = models.CharField(max_length=12, choices=SOURCE_CHOICES, default='CONVERSATION')
    source_ref = models.CharField(max_length=60, blank=True, help_text="e.g. 'lead:12', 'conversation:40'.")
    confidence = models.FloatField(default=1.0)
    verification_status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='UNVERIFIED')
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+')
    consent_basis = models.CharField(max_length=100, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['customer', 'key'], name='memory_customer_key')]


class CustomerConsent(models.Model):
    """Append-only consent history. The latest row per (channel, purpose) is
    the current state; no row means consent is unknown (treated as not given
    for marketing)."""
    CHANNEL_CHOICES = [('ANY', 'Any channel'), ('EMAIL', 'Email'), ('PHONE', 'Phone'), ('SMS', 'SMS'),
                       ('WHATSAPP', 'WhatsApp'), ('INSTAGRAM', 'Instagram'), ('MESSENGER', 'Facebook Messenger')]
    PURPOSE_CHOICES = [('MARKETING', 'Marketing'), ('SERVICE', 'Service updates')]
    STATUS_CHOICES = [('GRANTED', 'Granted'), ('WITHDRAWN', 'Withdrawn')]
    SOURCE_CHOICES = [('CUSTOMER', 'Customer, self-service'), ('STAFF', 'Recorded by staff'),
                      ('CONVERSATION', 'Said in a conversation'), ('IMPORT', 'Import')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_consents')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='consents')
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, default='ANY')
    purpose = models.CharField(max_length=10, choices=PURPOSE_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    source = models.CharField(max_length=12, choices=SOURCE_CHOICES, default='STAFF')
    evidence = models.CharField(max_length=300, blank=True, help_text='How it was given, e.g. "Asked by phone".')
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+')
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-recorded_at', '-pk']
        indexes = [models.Index(fields=['customer', 'channel', 'purpose', '-recorded_at'], name='consent_current')]


class CustomerNote(models.Model):
    """Internal staff note. Never shown to the customer or to customer-facing AI."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_notes')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='notes')
    text = models.TextField(max_length=2000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class CustomerMerge(models.Model):
    """A merge of `merged` into `survivor`, with what moved, so it can be undone."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_merges')
    survivor = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='merges_received')
    merged = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='merges_given')
    moved = models.JSONField(default=dict, help_text='Ids of rows moved, by model, for reverting.')
    reason = models.CharField(max_length=300, blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    performed_at = models.DateTimeField(auto_now_add=True)
    reverted_at = models.DateTimeField(null=True, blank=True)
    reverted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='+')


class CustomerEvent(models.Model):
    """Audit trail for customer records (also feeds the profile timeline)."""
    ACTIONS = [('CREATED', 'Profile created'), ('UPDATED', 'Profile updated'), ('CONTACT_ADDED', 'Contact added'),
               ('CONTACT_VERIFIED', 'Contact verified'), ('CONTACT_REMOVED', 'Contact removed'),
               ('MEMORY_ADDED', 'Memory added'), ('MEMORY_VERIFIED', 'Memory verified'),
               ('MEMORY_REJECTED', 'Memory rejected'), ('MEMORY_REMOVED', 'Memory removed'),
               ('CONSENT_RECORDED', 'Consent recorded'), ('NOTE_ADDED', 'Note added'), ('MERGED', 'Merged'),
               ('MERGE_REVERTED', 'Merge reverted'), ('EXPORTED', 'Data exported'), ('ERASED', 'Data erased'),
               ('LINKED', 'Conversation linked'), ('DEAL_DELETED', 'Deal deleted'),
               # Phase 5: the customer's own actions in the customer portal
               ('PORTAL_SIGN_IN', 'Signed in to the customer portal'),
               ('PRIVACY_REQUEST', 'Privacy request from the customer')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_events')
    customer = models.ForeignKey(Customer, null=True, on_delete=models.SET_NULL, related_name='events')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='+')
    action = models.CharField(max_length=20, choices=ACTIONS)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['customer', '-created_at'], name='customer_event_recent')]


# ── LeadGenius 3.0 Phase 2: CRM and sales (docs/CRM.md) ───────────────────

class Pipeline(models.Model):
    """A business's sales pipeline. Stage names are data, configured per
    business (seeded from crm/templates.py), never hardcoded in code paths."""
    STATUS_CHOICES = [('ACTIVE', 'Active'), ('ARCHIVED', 'Archived')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='pipelines')
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    industry = models.CharField(max_length=30, blank=True)   # the template it came from, if any
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ACTIVE')
    is_default = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_default', 'name']
        constraints = [models.UniqueConstraint(fields=['business'], condition=models.Q(is_default=True),
                                               name='one_default_pipeline_per_business')]


class PipelineStage(models.Model):
    CATEGORY_CHOICES = [('OPEN', 'In progress'), ('WON', 'Won'), ('LOST', 'Lost')]
    pipeline = models.ForeignKey(Pipeline, on_delete=models.CASCADE, related_name='stages')
    name = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True)
    position = models.PositiveIntegerField(default=0)
    color = models.CharField(max_length=7, blank=True)       # '#RRGGBB'
    category = models.CharField(max_length=4, choices=CATEGORY_CHOICES, default='OPEN')
    probability = models.PositiveSmallIntegerField(null=True, blank=True)   # 0-100, only if configured
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['position', 'pk']

    @property
    def is_won(self):
        return self.category == 'WON'

    @property
    def is_lost(self):
        return self.category == 'LOST'


class LostReason(models.Model):
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='lost_reasons')
    label = models.CharField(max_length=80)
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    requires_note = models.BooleanField(default=False)       # e.g. "Other"

    class Meta:
        ordering = ['position', 'pk']


class Deal(models.Model):
    """One commercial opportunity. Links to a Customer and (optionally) the
    CapturedLead it came from; never copies their contact details."""
    STATUS_CHOICES = [('OPEN', 'Open'), ('WON', 'Won'), ('LOST', 'Lost')]
    PRIORITY_CHOICES = [('LOW', 'Low'), ('MEDIUM', 'Medium'), ('HIGH', 'High')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='deals')
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True, max_length=2000)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name='deals')
    lead = models.ForeignKey(CapturedLead, null=True, blank=True, on_delete=models.SET_NULL, related_name='deals')
    business_location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='deals')
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL, related_name='deals')
    # RESTRICT, not PROTECT: a stage/pipeline/reason in use cannot be deleted on
    # its own, but deleting the whole business (or account) still works.
    pipeline = models.ForeignKey(Pipeline, on_delete=models.RESTRICT, related_name='deals')
    stage = models.ForeignKey(PipelineStage, on_delete=models.RESTRICT, related_name='deals')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='crm_deals')
    estimated_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    expected_close_date = models.DateField(null=True, blank=True)
    probability = models.PositiveSmallIntegerField(null=True, blank=True)   # overrides the stage's, 0-100
    source = models.CharField(max_length=40, blank=True)
    priority = models.CharField(max_length=6, choices=PRIORITY_CHOICES, default='MEDIUM')
    status = models.CharField(max_length=4, choices=STATUS_CHOICES, default='OPEN')
    # Closing. won_value is what the team recorded the deal closed at; it is
    # not verified revenue (no payment record backs it - see docs/CRM.md).
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name='+')
    won_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    lost_reason = models.ForeignKey(LostReason, null=True, blank=True, on_delete=models.RESTRICT, related_name='deals')
    lost_note = models.CharField(max_length=500, blank=True)
    closed_from_stage = models.ForeignKey(PipelineStage, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='+')
    version = models.PositiveIntegerField(default=1)          # bumped on every change; optimistic concurrency
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [models.Index(fields=['business', 'status', 'stage'], name='deal_business_status'),
                   models.Index(fields=['business', 'closed_at'], name='deal_business_closed')]
        constraints = [
            # A lead is converted at most once.
            models.UniqueConstraint(fields=['lead'], condition=models.Q(lead__isnull=False), name='one_deal_per_lead'),
            models.CheckConstraint(condition=models.Q(status='LOST', lost_reason__isnull=False) | ~models.Q(status='LOST'),
                                   name='lost_deal_has_reason'),
        ]


class DealContact(models.Model):
    """Further people on a deal (e.g. a co-buyer), each a customer profile."""
    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name='contacts')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='deal_roles')
    role = models.CharField(max_length=60, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['deal', 'customer'], name='unique_deal_contact')]


class DealActivity(models.Model):
    """Append-only history of a deal. Stage changes keep both stages."""
    KINDS = [('CREATED', 'Deal created'), ('CONVERTED', 'Created from a lead'), ('STAGE_CHANGED', 'Stage changed'),
             ('PIPELINE_CHANGED', 'Pipeline changed'), ('ASSIGNED', 'Assigned'), ('VALUE_CHANGED', 'Value changed'),
             ('CLOSE_DATE_CHANGED', 'Expected close date changed'), ('UPDATED', 'Details updated'),
             ('WON', 'Won'), ('LOST', 'Lost'), ('REOPENED', 'Reopened'), ('NOTE', 'Note'),
             ('PROPOSAL', 'Proposal recorded'), ('FOLLOW_UP_SCHEDULED', 'Follow-up scheduled'),
             ('FOLLOW_UP_COMPLETED', 'Follow-up completed'), ('CONTACT_ADDED', 'Contact added')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='deal_activities')
    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name='activities')
    kind = models.CharField(max_length=20, choices=KINDS)
    from_stage = models.ForeignKey(PipelineStage, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    to_stage = models.ForeignKey(PipelineStage, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='+')
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['deal', '-created_at'], name='deal_activity_recent')]


class FollowUp(models.Model):
    """The one follow-up/task system. CapturedLead.follow_up_at mirrors the
    lead's earliest open follow-up for older screens (crm/followups.py)."""
    KIND_CHOICES = [('CALL', 'Phone call'), ('EMAIL', 'Email'), ('MEETING', 'Meeting'), ('APPOINTMENT', 'Appointment'),
                    ('CHECK_IN', 'Customer check-in'), ('PROPOSAL', 'Proposal follow-up'), ('TASK', 'General task')]
    STATUS_CHOICES = [('OPEN', 'Open'), ('DONE', 'Done'), ('CANCELLED', 'Cancelled')]
    PRIORITY_CHOICES = Deal.PRIORITY_CHOICES
    SOURCE_CHOICES = [('STAFF', 'Team'), ('AI', 'AI'), ('LEGACY', 'Earlier follow-up date'),
                      ('PAGE', 'Customer page request')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='follow_ups')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, max_length=2000)
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name='follow_ups')
    lead = models.ForeignKey(CapturedLead, null=True, blank=True, on_delete=models.SET_NULL, related_name='follow_ups')
    deal = models.ForeignKey(Deal, null=True, blank=True, on_delete=models.SET_NULL, related_name='follow_ups')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='crm_follow_ups')
    business_location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='follow_ups')
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='follow_ups')
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default='TASK')
    priority = models.CharField(max_length=6, choices=PRIORITY_CHOICES, default='MEDIUM')
    status = models.CharField(max_length=9, choices=STATUS_CHOICES, default='OPEN')
    due_at = models.DateTimeField()
    remind_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='+')
    completion_notes = models.TextField(blank=True, max_length=2000)
    source = models.CharField(max_length=6, choices=SOURCE_CHOICES, default='STAFF')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due_at', 'pk']
        indexes = [models.Index(fields=['business', 'status', 'due_at'], name='follow_up_queue'),
                   models.Index(fields=['status', 'remind_at'], name='follow_up_reminders')]


class CrmSettings(models.Model):
    """Per-business follow-up alert settings. Defaults: reminders and overdue
    alerts on, no escalation, no daily summary."""
    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name='crm_settings')
    currency = models.CharField(max_length=3, blank=True)     # default for new deals, e.g. UGX
    overdue_alerts = models.BooleanField(default=True)
    escalate_after_hours = models.PositiveIntegerField(null=True, blank=True)   # None = no escalation
    daily_summary = models.BooleanField(default=False)
    daily_summary_hour = models.PositiveSmallIntegerField(default=8)             # business-local hour
    updated_at = models.DateTimeField(auto_now=True)


class CrmAlert(models.Model):
    """One notification to one person, recorded before it is pushed: the
    unique constraints make every alert idempotent (never sent twice), and
    the row is the in-app copy (mobile has no push yet)."""
    KIND_CHOICES = [('REMINDER', 'Reminder'), ('OVERDUE', 'Overdue'), ('ESCALATION', 'Escalation'),
                    ('DIGEST', 'Daily summary'), ('WEBSITE', 'Website chat')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='crm_alerts')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='crm_alerts')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    follow_up = models.ForeignKey(FollowUp, null=True, blank=True, on_delete=models.CASCADE, related_name='alerts')
    period = models.DateField(null=True, blank=True)        # DIGEST: the business-local day
    # The due/remind time the alert was about: rescheduling a follow-up makes
    # a new alert possible, re-running the scan never does.
    scheduled_for = models.DateTimeField(null=True, blank=True)
    title = models.CharField(max_length=150)
    body = models.CharField(max_length=500, blank=True)
    devices_delivered = models.PositiveSmallIntegerField(default=0)
    push_attempted_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['follow_up', 'user', 'kind', 'scheduled_for'],
                                    condition=models.Q(follow_up__isnull=False),
                                    name='one_alert_per_follow_up_kind'),
            models.UniqueConstraint(fields=['business', 'user', 'kind', 'period'],
                                    condition=models.Q(period__isnull=False), name='one_digest_per_day'),
        ]
        indexes = [models.Index(fields=['user', 'business', 'read_at'], name='crm_alert_inbox')]


# ── Phase 4: omnichannel communication (docs/OMNICHANNEL.md) ──────────────

def _webhook_key():
    import secrets as _secrets
    return _secrets.token_urlsafe(24)


class Channel(models.Model):
    """One connected account on one channel (an email address, a WhatsApp
    number, an Instagram account, a Facebook Page, an SMS number). Secrets
    live only in credentials_encrypted (Fernet, CREDENTIAL_ENCRYPTION_KEY) and
    are never returned by the API. The webhook URL carries webhook_key, so a
    provider event reaches exactly one channel and is checked with that
    channel's own signing secret."""
    STATUS_CHOICES = [('AWAITING_CREDENTIALS', 'Awaiting credentials'), ('CONNECTED', 'Connected'),
                      ('ERROR', 'Connection problem'), ('DISABLED', 'Disconnected')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='channels')
    channel_type = models.CharField(max_length=12, choices=CHANNEL_TYPE_CHOICES)
    provider = models.CharField(max_length=30)
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='AWAITING_CREDENTIALS')
    business_location = models.ForeignKey('BusinessLocation', null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='channels', help_text='New conversations are placed here.')
    department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='channels', help_text='New conversations are routed here.')
    default_assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name='+')
    ai_enabled = models.BooleanField(default=True, help_text='Let the AI agents answer on this channel.')
    config = models.JSONField(default=dict, blank=True, help_text='Non-secret settings, e.g. from address, phone number id.')
    credentials_encrypted = models.TextField(blank=True)
    credential_keys = models.JSONField(default=list, blank=True, help_text='Which secrets are stored (names only).')
    external_account_id = models.CharField(max_length=255, blank=True)
    external_channel_id = models.CharField(max_length=255, blank=True,
                                           help_text='The address/number/page/account id the provider uses.')
    webhook_key = models.CharField(max_length=64, unique=True, default=_webhook_key)
    health = models.JSONField(default=dict, blank=True)
    last_error = models.CharField(max_length=300, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    last_outbound_at = models.DateTimeField(null=True, blank=True)
    live_tested_at = models.DateTimeField(null=True, blank=True,
                                          help_text='When a real provider round trip last succeeded.')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    disconnected_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['channel_type', 'name']
        constraints = [models.UniqueConstraint(
            fields=['provider', 'external_channel_id'], name='unique_active_channel_account',
            condition=~models.Q(external_channel_id='') & ~models.Q(status='DISABLED'))]

    def __str__(self):
        return f'{self.get_channel_type_display()} {self.name} ({self.business_id})'


class CommunicationSettings(models.Model):
    """Business-wide communication settings; channels carry their own routing."""
    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name='communication_settings')
    business_hours = models.JSONField(default=dict, blank=True,
                                      help_text='{"mon": [["09:00", "17:00"]], ...}; empty means always open.')
    after_hours_message = models.CharField(max_length=500, blank=True)
    ai_outside_hours = models.BooleanField(default=True)
    continue_across_channels = models.BooleanField(
        default=True, help_text="A customer with a verified contact continues their open conversation on another channel.")
    default_department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    default_assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                         related_name='+')
    notify_new_conversations = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)


class ChannelIdentity(models.Model):
    """Someone's address on a channel (email, phone, WhatsApp id, Instagram or
    Messenger user id). Linked to a customer; `verified` only when the link
    rests on proof (a verified contact, a confirmed code, a staff decision) -
    never because a message arrived from that address."""
    LINK_CHOICES = [('NEW_PROFILE', 'New profile for a new sender'), ('VERIFIED_CONTACT', 'Matches a verified contact'),
                    ('STAFF', 'Linked by staff'), ('CODE', 'Confirmed with a code')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='channel_identities')
    channel_type = models.CharField(max_length=12, choices=CHANNEL_TYPE_CHOICES)
    address = models.CharField(max_length=255)
    display_name = models.CharField(max_length=150, blank=True)
    customer = models.ForeignKey('Customer', null=True, blank=True, on_delete=models.SET_NULL, related_name='channel_identities')
    verified = models.BooleanField(default=False)
    link_method = models.CharField(max_length=20, choices=LINK_CHOICES, default='NEW_PROFILE')
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'channel_type', 'address'], name='unique_channel_identity')]


class WebhookEvent(models.Model):
    """Every accepted provider event, keyed for replay protection: the same
    (provider, event_key) is processed once however often it is delivered."""
    STATUS_CHOICES = [('RECEIVED', 'Received'), ('PROCESSED', 'Processed'), ('IGNORED', 'Ignored'), ('FAILED', 'Failed')]
    provider = models.CharField(max_length=30)
    channel = models.ForeignKey(Channel, null=True, blank=True, on_delete=models.SET_NULL, related_name='webhook_events')
    event_key = models.CharField(max_length=255)
    kind = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='RECEIVED')
    error = models.CharField(max_length=300, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['provider', 'event_key'], name='unique_webhook_event')]
        indexes = [models.Index(fields=['channel', '-received_at'], name='webhook_event_recent')]


class ConversationNote(models.Model):
    """Internal note on a conversation - never a ChatMessage, so it can never
    reach the customer (the widget reads every message of its conversation)."""
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='conversation_notes')
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    text = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class ConversationEvent(models.Model):
    """Assignment, takeover and status history of a conversation."""
    KIND_CHOICES = [('ASSIGNED', 'Assigned'), ('UNASSIGNED', 'Unassigned'), ('TAKEN_OVER', 'Taken over'),
                    ('RELEASED', 'Handed back to AI'), ('STATUS', 'Status changed'), ('PRIORITY', 'Priority changed'),
                    ('ROUTED', 'Routed by channel settings'), ('IDENTITY', 'Customer linked'),
                    ('CHANNEL_JOINED', 'Continued on another channel')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='conversation_events')
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class ConversationRead(models.Model):
    """When a team member last read a conversation (per-person unread state)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    conversation = models.ForeignKey(ChatConversation, on_delete=models.CASCADE, related_name='reads')
    read_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'conversation'], name='unique_conversation_read')]


def _attachment_storage():
    from django.core.files.storage import FileSystemStorage
    return FileSystemStorage(location=settings.CHANNEL_ATTACHMENT_ROOT, base_url=None)


def _attachment_path(instance, filename):
    return f'{instance.business_id}/{uuid.uuid4().hex}'


class MessageAttachment(models.Model):
    """A file on a channel message. Stored outside MEDIA_ROOT, served only
    through the scoped download endpoint, always as a download."""
    STATUS_CHOICES = [('STORED', 'Stored'), ('PENDING', 'Waiting to be fetched'), ('REJECTED', 'Rejected'),
                      ('FAILED', 'Could not be fetched'), ('HELD', 'Held until the virus scan finishes')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='message_attachments')
    message = models.ForeignKey(ChatMessage, on_delete=models.CASCADE, related_name='attachment_files')
    file = models.FileField(storage=_attachment_storage, upload_to=_attachment_path, blank=True)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='STORED')
    reject_reason = models.CharField(max_length=200, blank=True)
    scan_status = models.CharField(max_length=12, default='NOT_SCANNED')
    external_ref = models.CharField(max_length=500, blank=True, help_text='Provider media id (never a signed URL).')
    created_at = models.DateTimeField(auto_now_add=True)


class ContactVerification(models.Model):
    """Proof that a customer controls an email address or phone number: a
    one-time code and link sent to it. Only hashes are stored; the contact is
    marked verified only after the code or link comes back."""
    STATUS_CHOICES = [('PENDING', 'Waiting for the customer'), ('VERIFIED', 'Verified'), ('EXPIRED', 'Expired'),
                      ('FAILED', 'Too many wrong codes'), ('CANCELLED', 'Cancelled'), ('NOT_SENT', 'Could not be sent')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='contact_verifications')
    customer = models.ForeignKey('Customer', on_delete=models.CASCADE, related_name='verifications')
    contact = models.ForeignKey('CustomerContact', on_delete=models.CASCADE, related_name='verifications')
    channel = models.ForeignKey(Channel, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    channel_type = models.CharField(max_length=12, choices=CHANNEL_TYPE_CHOICES)
    code_hash = models.CharField(max_length=64)
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    attempts = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField()
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    send_error = models.CharField(max_length=300, blank=True)
    provider_message_id = models.CharField(max_length=255, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_via = models.CharField(max_length=10, blank=True, help_text='code or link')
    # Phase 5: VERIFY = staff asked the customer to confirm a contact (Phase 4);
    # LOGIN = the customer asked for a code to open their customer portal.
    purpose = models.CharField(max_length=8, default='VERIFY', db_default='VERIFY',
                               choices=[('VERIFY', 'Contact verification'), ('LOGIN', 'Customer portal sign-in')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['contact', '-created_at'], name='verification_contact')]


# ── Phase 5: customer experience (docs/CUSTOMER_EXPERIENCE.md) ───────────

def _public_image_path(instance, filename):
    return f'public/{instance.business_id}/{uuid.uuid4().hex}'


class CustomerExperienceSettings(models.Model):
    """The business's customer page and portal: address (slug), branding and
    what is shown. Unpublished until an owner or admin publishes it."""
    BUTTON_CHOICES = [('rounded', 'Rounded'), ('pill', 'Pill'), ('square', 'Square')]
    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name='experience')
    slug = models.SlugField(max_length=60, unique=True)
    published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    display_name = models.CharField(max_length=150, blank=True)
    tagline = models.CharField(max_length=200, blank=True)
    about = models.TextField(max_length=3000, blank=True)
    welcome_message = models.CharField(max_length=300, blank=True)
    primary_color = models.CharField(max_length=7, default='#0e7490')
    secondary_color = models.CharField(max_length=7, default='#f59e0b')
    button_style = models.CharField(max_length=8, choices=BUTTON_CHOICES, default='rounded')
    public_phone = models.CharField(max_length=40, blank=True)
    public_email = models.EmailField(blank=True)
    website_url = models.URLField(blank=True, max_length=500)
    social_links = models.JSONField(default=dict, blank=True, help_text='{"facebook": "https://...", ...}')
    show_prices = models.BooleanField(default=True)
    show_hours = models.BooleanField(default=True)
    show_locations = models.BooleanField(default=False, help_text='Show active locations (name, address, phone).')
    enquiries_enabled = models.BooleanField(default=True)
    requests_enabled = models.BooleanField(default=True, help_text='Booking/appointment/service requests.')
    chat_enabled = models.BooleanField(default=True)
    portal_enabled = models.BooleanField(default=True)
    enquiry_categories = models.JSONField(default=list, blank=True,
                                          help_text='Extra categories offered on the enquiry form.')
    form_templates = models.JSONField(default=list, blank=True,
                                      help_text='Enquiry form templates switched on (ids from experience/forms.py).')
    notify_customers = models.BooleanField(default=True, help_text='Send customers service updates when possible.')
    notify_events = models.JSONField(default=list, blank=True,
                                     help_text='Events customers are told about; empty = every service event.')
    acknowledgement_note = models.CharField(max_length=300, blank=True,
                                            help_text='Extra line on the confirmation, e.g. when to expect a reply.')
    logo = models.ForeignKey('PublicImage', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    cover = models.ForeignKey('PublicImage', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class PublicImage(models.Model):
    """An image meant for the public page: logo, cover or catalogue photo.
    Re-encoded on upload (metadata stripped), stored privately, served only
    while the thing it belongs to is published."""
    ROLE_CHOICES = [('LOGO', 'Logo'), ('COVER', 'Cover'), ('ITEM', 'Catalogue image'), ('MENU', 'Menu item image')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='public_images')
    role = models.CharField(max_length=5, choices=ROLE_CHOICES)
    entry = models.ForeignKey(KnowledgeEntry, null=True, blank=True, on_delete=models.CASCADE, related_name='images')
    menu_item = models.ForeignKey('receptionist.MenuItem', null=True, blank=True, on_delete=models.CASCADE,
                                  related_name='images')
    file = models.FileField(storage=_attachment_storage, upload_to=_public_image_path)
    content_type = models.CharField(max_length=30)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    size = models.PositiveIntegerField(default=0)
    alt_text = models.CharField(max_length=200, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['position', 'pk']


class CustomerRequest(models.Model):
    """Something a customer asked for through the customer page: an enquiry,
    or a booking / appointment / service request. It sits on top of the
    existing CRM records (customer, conversation, lead); it is a request,
    never a confirmed booking. ACCEPTED is only set by an authorised person
    (or, later, a real operational system), never by the AI."""
    KIND_CHOICES = [('ENQUIRY', 'Enquiry'), ('BOOKING', 'Booking request'), ('APPOINTMENT', 'Appointment request'),
                    ('SERVICE', 'Service request')]
    STATUS_CHOICES = [('REQUESTED', 'Received'), ('UNDER_REVIEW', 'Under review'), ('ACCEPTED', 'Accepted'),
                      ('DECLINED', 'Declined'), ('CANCELLED', 'Cancelled'), ('CLOSED', 'Closed')]
    SOURCE_CHOICES = [('CUSTOMER_PAGE', 'Customer page'), ('PORTAL', 'Customer portal'), ('AI', 'AI receptionist'),
                      ('STAFF', 'Staff')]
    CONTACT_CHOICES = [('', 'No preference'), ('EMAIL', 'Email'), ('PHONE', 'Phone'), ('SMS', 'SMS'),
                       ('WHATSAPP', 'WhatsApp')]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_requests')
    reference = models.CharField(max_length=12, unique=True)
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='REQUESTED')
    source = models.CharField(max_length=14, choices=SOURCE_CHOICES, default='CUSTOMER_PAGE')
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name='requests')
    conversation = models.ForeignKey(ChatConversation, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='customer_requests')
    lead = models.ForeignKey(CapturedLead, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='customer_requests')
    item = models.ForeignKey(KnowledgeEntry, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                             help_text='The product or service it is about, when the customer chose one.')
    template = models.CharField(max_length=40, blank=True, help_text='Form template id (experience/forms.py).')
    category = models.CharField(max_length=100, blank=True)
    name = models.CharField(max_length=150, blank=True)
    email = models.CharField(max_length=254, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    message = models.TextField(max_length=5000, blank=True)
    fields = models.JSONField(default=dict, blank=True, help_text='Answers to the template\'s structured fields.')
    preferred_contact = models.CharField(max_length=10, choices=CONTACT_CHOICES, blank=True)
    preferred_date = models.DateField(null=True, blank=True)
    preferred_time = models.CharField(max_length=20, blank=True)
    party_size = models.PositiveSmallIntegerField(null=True, blank=True)
    business_location = models.ForeignKey(BusinessLocation, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name='customer_requests')
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='customer_requests')
    response_note = models.CharField(max_length=1000, blank=True,
                                     help_text='What the business told the customer with its decision (shown to them).')
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=64, blank=True)
    external_ref = models.CharField(max_length=100, blank=True,
                                    help_text='Reserved for an operational system (Phase 6) that confirms it.')
    # Phase 6: the real reservation this booking request became (restaurant/reservations.convert_request).
    reservation = models.ForeignKey('receptionist.Reservation', null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='customer_requests')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['business', 'idempotency_key'],
                                               condition=~models.Q(idempotency_key=''),
                                               name='unique_customer_request_idempotency')]
        indexes = [models.Index(fields=['business', 'status', '-created_at'], name='customer_request_queue'),
                   models.Index(fields=['customer', '-created_at'], name='customer_request_customer')]


class CustomerRequestEvent(models.Model):
    """History of a request. Events with visible_to_customer=False (internal
    notes, who looked at it) are never sent to the customer."""
    ACTOR_CHOICES = [('CUSTOMER', 'Customer'), ('STAFF', 'Staff'), ('SYSTEM', 'System')]
    request = models.ForeignKey(CustomerRequest, on_delete=models.CASCADE, related_name='events')
    kind = models.CharField(max_length=20, help_text='CREATED, STATUS, NOTE, MESSAGE, NOTIFIED')
    status = models.CharField(max_length=12, blank=True)
    actor = models.CharField(max_length=8, choices=ACTOR_CHOICES)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    note = models.CharField(max_length=1000, blank=True)
    visible_to_customer = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']


class CustomerAccess(models.Model):
    """A customer's access to their own information with one business. Only a
    keyed hash of the bearer token is stored. REQUEST access comes with a
    submitted request (that request and its conversation only); PORTAL access
    comes from a one-time code or link to a contact of the customer's (their
    requests, conversations and preferences with this business only)."""
    SCOPE_CHOICES = [('REQUEST', 'One request'), ('PORTAL', 'Customer portal')]
    VIA_CHOICES = [('SUBMISSION', 'Submitted a request'), ('CODE', 'One-time code'), ('LINK', 'One-time link')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_access')
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.CASCADE, related_name='access')
    request = models.ForeignKey(CustomerRequest, null=True, blank=True, on_delete=models.CASCADE, related_name='access')
    # Phase 6: REQUEST-scope access to one reservation or one order.
    reservation = models.ForeignKey('receptionist.Reservation', null=True, blank=True, on_delete=models.CASCADE,
                                    related_name='access')
    order = models.ForeignKey('receptionist.Order', null=True, blank=True, on_delete=models.CASCADE,
                              related_name='access')
    scope = models.CharField(max_length=8, choices=SCOPE_CHOICES)
    created_via = models.CharField(max_length=10, choices=VIA_CHOICES)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['customer', 'revoked_at'], name='customer_access_customer')]


class CustomerNotification(models.Model):
    """A service update for a customer (never marketing). Shown in their
    portal whatever happens; sent by email/SMS only when a channel is
    connected, they have not opted out and the business allows it. The status
    is what really happened: SENT means the provider accepted it."""
    EVENT_CHOICES = [('REQUEST_RECEIVED', 'Request received'), ('REQUEST_UPDATED', 'Request updated'),
                     ('REQUEST_ACCEPTED', 'Request accepted'), ('REQUEST_DECLINED', 'Request declined'),
                     ('REQUEST_CANCELLED', 'Request cancelled'), ('STAFF_REPLY', 'Reply from the team'),
                     # Phase 6 (restaurant)
                     ('RES_REQUESTED', 'Reservation received'), ('RES_CONFIRMED', 'Reservation confirmed'),
                     ('RES_CHANGED', 'Reservation changed'), ('RES_CANCELLED', 'Reservation cancelled'),
                     ('RES_DECLINED', 'Reservation declined'), ('WAITLIST_UPDATE', 'Waitlist update'),
                     ('ORDER_ACCEPTED', 'Order accepted'), ('ORDER_PREPARING', 'Order being prepared'),
                     ('ORDER_READY', 'Order ready'), ('ORDER_COMPLETED', 'Order completed'),
                     ('ORDER_CANCELLED', 'Order cancelled')]
    STATUS_CHOICES = [('PENDING', 'Waiting to send'), ('SENT', 'Sent (provider accepted it)'), ('FAILED', 'Failed'),
                      ('UNKNOWN', 'Delivery unknown'), ('NO_CHANNEL', 'No email/SMS channel connected'),
                      ('NO_CONTACT', 'No contact details'), ('OPTED_OUT', 'Customer opted out'),
                      ('DISABLED', 'Business turned these off'), ('PORTAL_ONLY', 'Shown in the portal only')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='customer_notifications')
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.CASCADE,
                                 related_name='notifications')
    request = models.ForeignKey(CustomerRequest, null=True, blank=True, on_delete=models.CASCADE,
                                related_name='notifications')
    reservation = models.ForeignKey('receptionist.Reservation', null=True, blank=True, on_delete=models.CASCADE,
                                    related_name='notifications')
    order = models.ForeignKey('receptionist.Order', null=True, blank=True, on_delete=models.CASCADE,
                              related_name='notifications')
    event = models.CharField(max_length=20, choices=EVENT_CHOICES)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=1000, blank=True)
    channel_type = models.CharField(max_length=12, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='PENDING')
    detail = models.CharField(max_length=300, blank=True)
    provider_message_id = models.CharField(max_length=255, blank=True)
    idempotency_key = models.CharField(max_length=100, unique=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']


class CustomerExperienceStat(models.Model):
    """Daily counters for the customer page. Counts only: no IP address,
    browser or person is stored."""
    METRIC_CHOICES = [('PAGE_VIEW', 'Page views'), ('ITEM_VIEW', 'Product/service views'),
                      ('ENQUIRY', 'Enquiries submitted'), ('REQUEST', 'Requests submitted'),
                      ('PORTAL_SIGN_IN', 'Portal sign-ins'), ('PORTAL_VIEW', 'Portal visits')]
    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name='experience_stats')
    day = models.DateField()
    metric = models.CharField(max_length=15, choices=METRIC_CHOICES)
    ref = models.PositiveIntegerField(default=0, help_text='Catalogue entry id for ITEM_VIEW; 0 otherwise.')
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['business', 'day', 'metric', 'ref'],
                                               name='unique_experience_stat')]


# Phase 6: restaurant operations (docs/RESTAURANT_OPERATIONS.md).
from .restaurant_models import *  # noqa: E402,F401,F403

# Dale's per-user conversation history (receptionist/dale_models.py).
from .dale_models import *  # noqa: E402,F401,F403

# Handing the website install to someone else, and watching for it
# (receptionist/install_models.py, receptionist/install_watch.py).
from .install_models import *  # noqa: E402,F401,F403
