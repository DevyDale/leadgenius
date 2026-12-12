import csv
import logging
import secrets
import time
from datetime import timedelta
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone

logger = logging.getLogger(__name__)

import requests
from django.conf import settings
from django.db.models import Case, Count, IntegerField, Max, OuterRef, Q, Subquery, When
from django.shortcuts import get_object_or_404
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from accounts.models import Tenant
from accounts import pricing as account_pricing, billing as account_billing
from accounts.tenancy import accessible_tenants as _accessible_tenants
from . import ai_policy, chatbot, installations, services, tasks
from .knowledge import extraction as knowledge_extraction, indexing as knowledge_indexing
from .models import (
    CRAWL_STALE_AFTER_SECONDS, URGENCY_RANK, Business, CapturedLead, ChatbotPersona, ChatConversation, ChatMessage,
    KnowledgeGap, KnowledgeIngestionJob, KnowledgeSource, PushSubscription,
)
from .serializers import (
    BusinessSerializer, CapturedLeadSerializer, ChatbotPersonaSerializer, ChatConversationSerializer,
    ChatMessageSerializer, KnowledgeChunkSerializer, KnowledgeGapSerializer, SandboxRequestSerializer,
    KnowledgeIngestionJobSerializer, KnowledgeSourceSerializer, KnowledgeTextSourceSerializer,
)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def vapid_public_key(request):
    """The owner's dashboard needs this to call pushManager.subscribe(). Public: it's a public key."""
    return Response({"public_key": settings.VAPID_PUBLIC_KEY})


def _enforce_connected_origin(request, business):
    """
    Anyone who copies a business's id out of view-source can otherwise embed
    its live chatbot on an unrelated site for free (burning its AI budget,
    routing real leads into the wrong inbox) - the wildcard CORS on these
    endpoints (see middleware.PublicWidgetCorsMiddleware) only controls
    whether a *browser* will let the caller read the response, not whether
    the server processes the request at all.

    A business that hasn't gone through the WordPress connect flow has no
    verified domain to check against - it keeps working from anywhere,
    same as every competitor's un-restricted default (Intercom/Tawk.to both
    ship "any domain" as the default and gate real enforcement behind an
    opt-in allowlist). Once a business IS connected, though, we already
    know its real site (proven via the plugin's credential exchange), so
    it costs nothing to start enforcing it here too.
    """
    connection = getattr(business, 'website_connection', None)
    if not connection or connection.state != 'CONNECTED':
        return
    supplied_origin = request.headers.get('Origin', '')
    if supplied_origin and _own_customer_page(request, business, supplied_origin):
        return
    try:
        matched = supplied_origin and installations.origin(supplied_origin) == installations.origin(connection.site_url)
    except ValidationError:
        matched = False
    if not matched:
        raise PermissionDenied('This chatbot is not enabled for this website.')


def _own_customer_page(request, business, supplied_origin):
    """A page LeadGenius itself hosts for the business (same origin as this
    server): its chat page (/chat/<id>-<name>/, install_public.py) or its
    published customer page (Phase 5). Both are the business's own."""
    try:
        own = installations.origin(request.build_absolute_uri('/'))
        return installations.origin(supplied_origin) == own
    except ValidationError:
        return False


from .installation_views import InstallationActions
from .knowledge_views import KnowledgeCentreActions
from .ai_views import AISettingsActions
from .tool_views import ToolActions
from .agent_views import AgentActions
from .platform import access as platform_access, entitlements
from .platform_views import PlatformActions
from .customer_views import CustomerActions
from .crm_views import CrmActions
from .communication_views import CommunicationActions
from .experience_views import ExperienceActions
from .restaurant_views import RestaurantActions


# Cooldown between crawl attempts for the same business (in addition to
# the crawl_in_progress "already running" guard above) - each crawl fetches
# up to 8 pages and runs them through the embedding model, so nothing stops
# a tenant from spam-clicking "Learn website" back-to-back otherwise, which
# is uncontrolled compute on shared infrastructure for no benefit (the
# result would be identical to the crawl that just finished).
CRAWL_COOLDOWN_SECONDS = 60


PRIORITY_QUEUE_DEFAULT_LIMIT = 200
PRIORITY_QUEUE_MAX_LIMIT = 500


class ChatVisitorThrottle(SimpleRateThrottle):
    """
    Per-visitor-per-business: stops a single script/browser from hammering
    one business's bot (each message is a paid Groq call). Keyed on IP +
    business id so one abusive visitor on Business A can't also eat into
    Business B's quota, and a legitimate visitor moving between businesses'
    widgets on different sites isn't throttled by an unrelated one.
    """
    scope = 'chat_visitor'
    rate = '20/min'

    def get_cache_key(self, request, view):
        business_id = view.kwargs.get('pk')
        return self.cache_format % {'scope': self.scope, 'ident': f"{self.get_ident(request)}:{business_id}"}


class ChatBusinessThrottle(SimpleRateThrottle):
    """
    Per-business across every visitor combined: caps one business's total
    AI spend exposure even from a distributed/botnet-style attack that
    spreads requests across many IPs to duck ChatVisitorThrottle.
    """
    scope = 'chat_business'
    rate = '300/min'

    def get_cache_key(self, request, view):
        business_id = view.kwargs.get('pk')
        return self.cache_format % {'scope': self.scope, 'ident': business_id}


class ChatGlobalIPThrottle(SimpleRateThrottle):
    """
    Per-IP across every business, not just one - ChatVisitorThrottle and
    ChatBusinessThrottle are both keyed by business id, so a single IP can
    stay under both by rotating through business ids (they're plain
    sequential integers, and a business with no verified WordPress
    connection accepts chat from anywhere by design - see
    _enforce_connected_origin above). One IP hammering business 1, then 2,
    then 3, 20 times each, never trips either of them; it trips this one.
    Rate is deliberately generous (a real visitor legitimately chatting
    with two or three different businesses' widgets in one browsing
    session should never come close to it) - it exists to catch
    enumeration, not to rate-limit normal multi-tab browsing.
    """
    scope = 'chat_global_ip'
    rate = '60/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class BusinessViewSet(RestaurantActions, ExperienceActions, CommunicationActions, PlatformActions, CustomerActions, CrmActions, InstallationActions, KnowledgeCentreActions, AISettingsActions, ToolActions, AgentActions, viewsets.ModelViewSet):
    """
    CRUD for Businesses under the authenticated user's Client account(s).
    Phase 1: "an authenticated user creates a Client account, adds
    Businesses under it ... entirely via API calls."
    """
    serializer_class = BusinessSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Business.objects.filter(tenant__in=_accessible_tenants(self.request.user))

    def get_throttles(self):
        if self.action == 'chat':
            return [ChatVisitorThrottle(), ChatBusinessThrottle(), ChatGlobalIPThrottle()]
        return super().get_throttles()

    def perform_create(self, serializer):
        tenant_id = self.request.data.get('tenant_id') or self.request.data.get('tenant')
        if not tenant_id:
            tenant = _accessible_tenants(self.request.user).first()
            if not tenant:
                raise ValidationError({"tenant_id": "No accessible Tenant found; provide tenant_id."})
        else:
            tenant = _accessible_tenants(self.request.user).filter(pk=tenant_id).first()
            if not tenant:
                raise PermissionDenied("You do not have access to that tenant.")
        # Adding a business can change the bill: OWNER or ADMIN only (Milestone 6.1).
        from accounts.models import TenantMembership
        is_admin = tenant.owner_id == self.request.user.pk or TenantMembership.objects.filter(
            tenant=tenant, user=self.request.user, is_active=True, role__in=('OWNER', 'ADMIN')).exists()
        if not is_admin:
            raise PermissionDenied("Only the account owner or an admin can add a business.")
        self._enforce_location_allowance(tenant)
        business = serializer.save(tenant=tenant)
        # Adding a business with its website starts learning it straight
        # away; when that finishes the assistant goes live on its own.
        from .installation_views import _learn_new_website
        _learn_new_website(business, self.request.user)

    def _enforce_location_allowance(self, tenant):
        """
        Free trial: capped at account_pricing.TRIAL_MAX_LOCATIONS (currently
        1) so a trial can't be used as an unlimited free multi-business
        setup. Paying tenants: adding a business past the location count
        their subscription is currently billed for raises a 409 carrying
        the new tier/price quote instead of silently creating the business
        and charging more - the frontend shows that as a confirmation
        dialog and retries with confirm_price_change=true once the owner
        agrees (see accounts.pricing.LocationPriceChangeRequired).
        """
        confirmed = str(self.request.data.get('confirm_price_change', '')).lower() in ('true', '1')
        # Milestone 6: billing counts branches (at least one per business); a
        # new business adds one. Logic and messages live in platform/entitlements.py.
        entitlements.enforce_location_allowance(tenant, entitlements.billable_locations(tenant) + 1, confirmed)

    @action(detail=True, methods=['post'])
    def crawl(self, request, pk=None):
        """
        Phase 2: crawl the Business's website and (re)build its knowledge
        base. Also serves as "Retrain" (spec section 5's bot lifecycle
        controls) - retraining is just re-running the crawl against the
        live site.

        This used to run the whole fetch+chunk+embed pipeline synchronously
        inside the request - a real crawl (up to 8 pages, plus a one-time
        embedding-model load on a cold process) can take 20-40+ seconds,
        long enough to hit a production reverse proxy's request timeout and
        turn a normal crawl into a silent failure. It now just queues the
        work and returns immediately (202); the frontend polls this
        Business's crawl_in_progress/crawl_error fields (returned on every
        Business serialization) for the outcome. See tasks.run_crawl.
        """
        business = self.get_object()
        if not business.website_url:
            return Response({"error": "Add a website URL before learning it."}, status=status.HTTP_400_BAD_REQUEST)
        if business.crawl_in_progress:
            return Response({"error": "A crawl is already in progress for this business."}, status=status.HTTP_409_CONFLICT)
        if business.crawl_finished_at:
            seconds_since = (timezone.now() - business.crawl_finished_at).total_seconds()
            remaining = CRAWL_COOLDOWN_SECONDS - seconds_since
            if remaining > 0:
                return Response(
                    {"error": f"Please wait {int(remaining) + 1}s before learning this website again."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
        business.crawl_started_at = timezone.now()
        business.crawl_finished_at = None
        business.crawl_error = ''
        business.save(update_fields=['crawl_started_at', 'crawl_finished_at', 'crawl_error'])
        # Claimed by tasks.run_crawl (newest PENDING CRAWL job), which keeps
        # its (business_id,) queue signature for already-queued messages.
        job = KnowledgeIngestionJob.objects.create(business=business, kind='CRAWL', requested_by=request.user)
        Business.objects.filter(pk=business.pk).update(knowledge_status='PENDING')
        if not tasks.enqueue(tasks.run_crawl, business.id):
            job.status, job.error, job.finished_at = 'FAILED', 'Could not be queued.', timezone.now()
            job.save(update_fields=['status', 'error', 'finished_at'])
            knowledge_indexing.refresh_business_status(business.pk)
            # Unlike chatbot.py's fire-and-forget enqueue() calls (where a
            # visitor's chat reply must not fail just because background
            # work couldn't be queued), this request can still tell its
            # caller the truth - the broker was unreachable, so nothing
            # was actually queued. Roll the in-progress flag back rather
            # than returning 202 and leaving the business claiming a crawl
            # is running (self-healing after 5 minutes either way via
            # Business.crawl_in_progress's staleness ceiling, but there's
            # no reason to make the caller wait for that when we already
            # know right now that it failed).
            business.crawl_started_at = None
            business.save(update_fields=['crawl_started_at'])
            return Response(
                {"error": "Could not start the crawl right now. Please try again in a moment."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(BusinessSerializer(business).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        """
        Spec section 5: "archive a bot to pause it instantly (history, leads,
        and config preserved for later reactivation)." The /chat/ endpoint
        refuses new messages while PAUSED (see chat() below).
        """
        business = self.get_object()
        business.status = 'PAUSED'
        business.save(update_fields=['status', 'updated_at'])
        return Response(BusinessSerializer(business).data)

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        business = self.get_object()
        business.status = 'LIVE' if business.knowledge_chunks.exists() else 'READY'
        business.save(update_fields=['status', 'updated_at'])
        return Response(BusinessSerializer(business).data)

    @action(detail=True, methods=['post'])
    def query(self, request, pk=None):
        """
        Phase 2 acceptance check: returns relevant, grounded passages for a test query.
        """
        business = self.get_object()
        query = request.data.get('query')
        if not query or not isinstance(query, str) or len(query) > 2000:
            return Response({"error": "query is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            top_k = max(1, min(int(request.data.get('top_k', 3)), 10))
        except (TypeError, ValueError):
            top_k = 3
        filters = {}
        kinds = request.data.get('source_kinds')
        if isinstance(kinds, list):
            filters['source_kinds'] = [k for k in kinds if k in ('WEBSITE', 'DOCUMENT', 'TEXT')]
        source_ids = request.data.get('source_ids')
        if isinstance(source_ids, list):
            # Only ids of this business's own sources - an id belonging to
            # another business simply matches nothing in this business's index.
            filters['source_ids'] = list(business.knowledge_sources.filter(
                pk__in=[i for i in source_ids if isinstance(i, int)]).values_list('pk', flat=True))
        if isinstance(request.data.get('url_prefix'), str):
            filters['url_prefix'] = request.data['url_prefix']
        results = services.query_business_knowledge(business, query, top_k=top_k, filters=filters or None)
        assessment = getattr(results, 'assessment', None)
        return Response({
            "query": query,
            "results": list(results),
            "confidence": assessment.to_dict() if assessment else None,
        })

    @action(detail=True, methods=['patch'], url_path='knowledge/(?P<chunk_id>[0-9]+)')
    def update_knowledge(self, request, pk=None, chunk_id=None):
        business = self.get_object()
        chunk = get_object_or_404(business.knowledge_chunks, pk=chunk_id)
        serializer = KnowledgeChunkSerializer(chunk, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = {}
        if 'text' in serializer.validated_data and serializer.validated_data['text'] != chunk.text:
            try:
                changes['embedding'] = services.embed_texts([serializer.validated_data['text']])[0]
            except Exception:
                return Response({'error': 'Could not prepare this correction. Please try again.'}, status=503)
            changes['is_approved'] = True
        serializer.save(**changes)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='go-live')
    def go_live(self, request, pk=None):
        business = self.get_object()
        connection = getattr(business, 'website_connection', None)
        if connection and (connection.state != 'CONNECTED' or not connection.verified_at):
            return Response({'error': 'Connect and verify your website from Connect Website first.'}, status=400)
        if not business.knowledge_chunks.exists():
            return Response({'error': 'Crawl your website to add business knowledge first.'}, status=400)
        business.status = 'LIVE'
        business.save(update_fields=['status', 'updated_at'])
        return Response(BusinessSerializer(business).data)

    @action(detail=True, methods=['get'], url_path='knowledge')
    def knowledge(self, request, pk=None):
        business = self.get_object()
        chunks = business.knowledge_chunks.all()
        source_id = request.query_params.get('source')
        if source_id and source_id.isdigit():
            chunks = chunks.filter(source_id=int(source_id))
        return Response(KnowledgeChunkSerializer(chunks, many=True).data)

    # ── Knowledge sources, indexing status and re-indexing ────────────────
    # Shared by receptionist.html and the Flutter app (see docs/API_KNOWLEDGE.md).
    # Every action resolves the business through self.get_object() (tenant-
    # scoped queryset) and every source through business.knowledge_sources,
    # so an id from another business is a 404, never a cross-tenant read.

    def _active_jobs(self, business):
        cutoff = timezone.now() - timedelta(seconds=CRAWL_STALE_AFTER_SECONDS)
        return business.knowledge_jobs.filter(status__in=('PENDING', 'PROCESSING'), created_at__gte=cutoff)

    def _queue(self, business, kind, task, *args, source=None):
        """Create a PENDING job and queue its task; 503 if the broker is down."""
        job = KnowledgeIngestionJob.objects.create(business=business, kind=kind, source=source,
                                                   requested_by=self.request.user)
        Business.objects.filter(pk=business.pk).update(knowledge_status='PENDING')
        if not tasks.enqueue(task, *args, job.id):
            job.status, job.error, job.finished_at = 'FAILED', 'Could not be queued.', timezone.now()
            job.save(update_fields=['status', 'error', 'finished_at'])
            if source is not None:
                knowledge_indexing.mark_source_failed(source, 'Could not be queued. Please try again.')
            knowledge_indexing.refresh_business_status(business.pk)
            return None
        return job

    @action(detail=True, methods=['get'], url_path='knowledge/status')
    def knowledge_status(self, request, pk=None):
        """One call for the knowledge page header: overall status, counts,
        last successful index, the latest job and current failures."""
        business = self.get_object()
        sources = business.knowledge_sources.all()
        by_status = dict(sources.values_list('status').annotate(n=Count('id')))
        by_kind = dict(sources.values_list('kind').annotate(n=Count('id')))
        latest = business.knowledge_jobs.first()
        last_success = business.knowledge_jobs.filter(status__in=('SUCCEEDED', 'PARTIAL')).first()
        failed_sources = sources.filter(status='FAILED')[:20]
        from .knowledge import rerank as knowledge_rerank
        return Response({
            'status': business.knowledge_status,
            'last_indexed_at': business.knowledge_indexed_at,
            'last_successful_job': KnowledgeIngestionJobSerializer(last_success).data if last_success else None,
            'latest_job': KnowledgeIngestionJobSerializer(latest).data if latest else None,
            'job_in_progress': self._active_jobs(business).exists() or business.crawl_in_progress,
            'crawl_in_progress': business.crawl_in_progress,
            'crawl_error': business.crawl_error,
            'last_crawl_finished_at': business.crawl_finished_at,
            'chunk_count': business.knowledge_chunks.count(),
            'source_count': sum(by_kind.values()),
            'sources_by_kind': by_kind,
            'sources_by_status': by_status,
            'failed_sources': KnowledgeSourceSerializer(failed_sources, many=True).data,
            'open_knowledge_gaps': business.knowledge_gaps.filter(resolved_at__isnull=True).count(),
            'open_knowledge_conflicts': business.knowledge_conflicts.filter(status='OPEN').count(),
            'retrieval': {'reranker': knowledge_rerank.status()['provider']},
        })

    @action(detail=True, methods=['get', 'post'], url_path='knowledge/sources')
    def knowledge_sources(self, request, pk=None):
        """GET: list sources. POST: add a document - multipart `file` (PDF,
        TXT, MD, CSV, HTML; 10 MB max) or JSON {title, text} - indexed in the
        background (202 + job)."""
        business = self.get_object()
        if request.method == 'GET':
            sources = business.knowledge_sources.select_related('verified_by', 'business', 'entry')
            kind = request.query_params.get('kind')
            if kind:
                sources = sources.filter(kind=kind.upper())
            from .knowledge import governance
            return Response(KnowledgeSourceSerializer(
                sources, many=True, context={'conflicting_ids': governance.conflicting_source_ids(business)}).data)

        upload = request.FILES.get('file')
        try:
            if upload is not None:
                if upload.size > knowledge_extraction.MAX_DOCUMENT_BYTES:
                    raise knowledge_extraction.ExtractionError("Files are limited to 10 MB.")
                file_name = (upload.name or 'document')[:255]
                text, page_count, mime, meta = knowledge_extraction.extract_upload(file_name, upload.read())
                title = (request.data.get('title') or meta.get('title') or file_name)[:300]
                kind = 'DOCUMENT'
            else:
                serializer = KnowledgeTextSourceSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                file_name, page_count, mime, meta = '', None, 'text/plain', {}
                title = serializer.validated_data['title']
                text = knowledge_extraction.structure_plain_text(serializer.validated_data['text'])
                kind = 'TEXT'
        except knowledge_extraction.ExtractionError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if not text.strip():
            return Response({'error': 'No readable text was found.'}, status=status.HTTP_400_BAD_REQUEST)
        digest = knowledge_extraction.content_hash(text)
        duplicate = business.knowledge_sources.filter(content_hash=digest).exclude(status='FAILED').first()
        if duplicate:
            return Response({'error': f'This content is already in your knowledge base ("{duplicate.title or duplicate.url}").',
                             'source': KnowledgeSourceSerializer(duplicate).data}, status=status.HTTP_409_CONFLICT)
        source = KnowledgeSource.objects.create(
            business=business, kind=kind, title=title, file_name=file_name, mime_type=mime, raw_text=text,
            page_count=page_count, metadata=meta, status='PENDING',
        )
        job = self._queue(business, 'DOCUMENT', tasks.index_knowledge_source, source.id, source=source)
        if job is None:
            return Response({'error': 'Could not start processing right now. Please try again in a moment.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        source.refresh_from_db()
        return Response({'source': KnowledgeSourceSerializer(source).data,
                         'job': KnowledgeIngestionJobSerializer(job).data}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get', 'delete'], url_path=r'knowledge/sources/(?P<source_id>[0-9]+)')
    def knowledge_source_detail(self, request, pk=None, source_id=None):
        business = self.get_object()
        source = get_object_or_404(business.knowledge_sources, pk=source_id)
        if request.method == 'GET':
            return Response(KnowledgeSourceSerializer(source).data)
        from .roles import can_curate_knowledge
        if source.kind == 'ENTRY':
            entry = getattr(source, 'entry', None)
            own_unverified = entry is not None and entry.created_by_id == request.user.pk and not source.verified_at
            if not (can_curate_knowledge(request.user, business) or own_unverified):
                return Response({'error': 'Only the business owner or an admin can remove this information.'},
                                status=status.HTTP_403_FORBIDDEN)
        elif source.verified_at and not can_curate_knowledge(request.user, business):
            return Response({'error': 'This information was verified by the business. Only the owner or an admin '
                                      'can remove it.'}, status=status.HTTP_403_FORBIDDEN)
        if self._active_jobs(business).filter(source=source).exists():
            return Response({'error': 'This source is still being processed.'}, status=status.HTTP_409_CONFLICT)
        source.delete()  # cascades to its chunks (and its entry / conflicts, if any)
        knowledge_indexing.refresh_business_status(business.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path=r'knowledge/sources/(?P<source_id>[0-9]+)/reindex')
    def knowledge_source_reindex(self, request, pk=None, source_id=None):
        business = self.get_object()
        source = get_object_or_404(business.knowledge_sources, pk=source_id)
        if source.kind == 'WEBSITE':
            return Response({'error': 'Website pages are refreshed by learning the website again.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if self._active_jobs(business).filter(source=source).exists():
            return Response({'error': 'This source is already being processed.'}, status=status.HTTP_409_CONFLICT)
        KnowledgeSource.objects.filter(pk=source.pk).update(status='PENDING', error='')
        job = self._queue(business, 'ENTRY' if source.kind == 'ENTRY' else 'DOCUMENT', tasks.index_knowledge_source,
                          source.id, source=source)
        if job is None:
            return Response({'error': 'Could not start processing right now. Please try again in a moment.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(KnowledgeIngestionJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['post'], url_path='knowledge/reindex')
    def knowledge_reindex(self, request, pk=None):
        """Re-chunk and re-embed every stored source without re-crawling
        (e.g. after a chunking or embedding-model upgrade)."""
        business = self.get_object()
        if self._active_jobs(business).exists() or business.crawl_in_progress:
            return Response({'error': 'Knowledge is already being processed for this business.'},
                            status=status.HTTP_409_CONFLICT)
        if not business.knowledge_sources.exclude(raw_text='').exists():
            return Response({'error': 'There is no stored knowledge to re-index. Learn your website first.'},
                            status=status.HTTP_400_BAD_REQUEST)
        job = self._queue(business, 'REINDEX', tasks.reindex_knowledge, business.id)
        if job is None:
            return Response({'error': 'Could not start re-indexing right now. Please try again in a moment.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(KnowledgeIngestionJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'], url_path='knowledge/jobs')
    def knowledge_jobs(self, request, pk=None):
        business = self.get_object()
        return Response(KnowledgeIngestionJobSerializer(business.knowledge_jobs.all()[:20], many=True).data)

    def _require_owner(self, request, business):
        """Administrative change to a business (bots, personas, installation):
        OWNER or ADMIN of its account. Milestone 6.1: this used to accept any
        member; members keep read access and everything they use day to day."""
        if not request.user.is_authenticated or not _accessible_tenants(request.user).filter(pk=business.tenant_id).exists():
            raise PermissionDenied("You do not have access to this business.")
        from . import roles
        if roles.business_role(request.user, business) not in roles.CURATOR_ROLES:
            raise PermissionDenied("Only the business owner or an admin can change this.")

    def _public_default_persona(self, request, business):
        """The default bot for a public GET. Members of the business get it
        auto-provisioned as before; anyone else gets the unsaved default, so
        an anonymous request can never create rows (production readiness
        audit SEC-08: business ids are sequential, and every GET used to
        create a bot). The first chat message provisions it for real."""
        if request.user.is_authenticated and _accessible_tenants(request.user).filter(pk=business.tenant_id).exists():
            return business.get_default_persona()
        existing = business.personas.filter(is_default=True).first() or business.personas.first()
        return existing or ChatbotPersona(business=business, is_default=True)

    @action(detail=True, methods=['get', 'put'], permission_classes=[permissions.AllowAny])
    def persona(self, request, pk=None):
        """
        Deprecated alias for the business's default bot, kept only so any
        stale embed snippet still resolves to something sensible. New code
        (dashboard + widget) uses the bots/ actions below instead.
        """
        business = get_object_or_404(Business, pk=pk)
        if request.method == 'GET':
            return Response(ChatbotPersonaSerializer(self._public_default_persona(request, business)).data)
        persona = business.get_default_persona()

        self._require_owner(request, business)
        serializer = ChatbotPersonaSerializer(persona, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(detail=True, methods=['get', 'post'], url_path='bots', permission_classes=[permissions.AllowAny])
    def bots(self, request, pk=None):
        """
        GET is public — the widget needs each bot's name/greeting for any
        visitor (same as Intercom/Drift exposing app config unauthenticated)
        to build its department picker. POST (adding a new bot) is
        owner-only.
        """
        business = get_object_or_404(Business, pk=pk)
        if request.method == 'GET':
            personas = list(business.personas.all())
            if not personas:
                personas = [self._public_default_persona(request, business)]
            return Response(ChatbotPersonaSerializer(personas, many=True).data)

        self._require_owner(request, business)
        entitlements.enforce_bot_allowance(business)
        serializer = ChatbotPersonaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        is_first_bot = not business.personas.exists()
        serializer.save(business=business, is_default=is_first_bot)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get', 'put', 'delete'], url_path='bots/(?P<bot_id>[0-9]+)', permission_classes=[permissions.AllowAny])
    def bot_detail(self, request, pk=None, bot_id=None):
        business = get_object_or_404(Business, pk=pk)
        persona = get_object_or_404(ChatbotPersona, pk=bot_id, business=business)

        if request.method == 'GET':
            return Response(ChatbotPersonaSerializer(persona).data)

        self._require_owner(request, business)

        if request.method == 'DELETE':
            if business.personas.count() <= 1:
                return Response({"error": "A business needs at least one bot — add another before deleting this one."}, status=status.HTTP_400_BAD_REQUEST)
            was_default = persona.is_default
            persona.delete()
            if was_default:
                fallback = business.personas.first()
                if fallback:
                    fallback.is_default = True
                    fallback.save(update_fields=['is_default'])
            return Response(status=status.HTTP_204_NO_CONTENT)

        serializer = ChatbotPersonaSerializer(persona, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if request.data.get('is_default'):
            business.personas.exclude(pk=persona.pk).update(is_default=False)
        serializer.save()
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='install-snippet')
    def install_snippet(self, request, pk=None):
        """
        Doc 2 "Smart Install" tier 3 (copy-paste fallback): the single
        <script> tag an owner pastes before </body> on any site — including
        a WordPress site via its theme footer / a header-footer plugin,
        since that's just HTML too.
        """
        from . import install_public
        from .installations import guides
        business = self.get_object()
        api_base = request.build_absolute_uri('/').rstrip('/')
        platform = request.query_params.get('platform', '')
        return Response({
            "snippet": guides.snippet(api_base, business.id), "api_base": api_base,
            # Works the moment the assistant is live, with no website at all.
            "chat_url": install_public.base_url(request) + install_public.chat_path(business),
            "guide": guides.guide(platform),
            "chat_seen_at": business.chat_seen_at, "chat_seen_url": business.chat_seen_url,
        })

    @action(detail=True, methods=['post'], url_path='wp-inject/test')
    def wp_inject_test(self, request, pk=None):
        """
        Assisted Auto-Inject step 1: verify the owner's WordPress
        Application Password (a native WP feature since 5.6, generated
        under Users -> Profile -> Application Passwords - no plugin needed
        on their end) works, and list the widget areas we could inject into.
        """
        business = self.get_object()
        self._require_owner(request, business)
        site_url, username, app_password = self._wp_credentials(request)

        try:
            resp = requests.get(
                f'{site_url}/?rest_route=/wp/v2/sidebars',
                auth=(username, app_password), timeout=10,
            )
        except requests.RequestException as e:
            return Response({"error": f"Could not reach that site: {e}"}, status=status.HTTP_400_BAD_REQUEST)

        if resp.status_code == 401:
            return Response({"error": "WordPress rejected those credentials."}, status=status.HTTP_400_BAD_REQUEST)
        if not resp.ok:
            return Response({"error": f"WordPress returned {resp.status_code}."}, status=status.HTTP_400_BAD_REQUEST)

        sidebars = [{"id": s["id"], "name": s["name"]} for s in resp.json() if s.get("id") != "wp_inactive_widgets"]
        return Response({"sidebars": sidebars})

    @action(detail=True, methods=['post'], url_path='wp-inject/apply')
    def wp_inject_apply(self, request, pk=None):
        """
        Assisted Auto-Inject step 2: actually create a Custom HTML widget
        holding the install snippet in the chosen widget area via WordPress's
        own REST API (wp/v2/widgets, WP 5.8+) - no copy-pasting, no plugin
        install, the owner never touches their site's code.
        """
        business = self.get_object()
        self._require_owner(request, business)
        site_url, username, app_password = self._wp_credentials(request)
        sidebar_id = request.data.get('sidebar_id')
        if not sidebar_id:
            return Response({"error": "sidebar_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        api_base = request.build_absolute_uri('/').rstrip('/')
        snippet = (
            f'<script src="{api_base}/static/js/leadgenius-widget.js" '
            f'data-business-id="{business.id}" data-api-base="{api_base}" async></script>'
        )
        auth = (username, app_password)
        try:
            resp = requests.post(
                f'{site_url}/?rest_route=/wp/v2/widgets',
                auth=auth, timeout=10,
                json={
                    "id_base": "custom_html",
                    "sidebar": sidebar_id,
                    "instance": {"raw": {"title": "", "content": snippet}},
                },
            )
        except requests.RequestException as e:
            return Response({"error": f"Could not reach that site: {e}"}, status=status.HTTP_400_BAD_REQUEST)

        if not resp.ok:
            return Response({"error": f"WordPress rejected the widget ({resp.status_code}): {resp.text[:200]}"}, status=status.HTTP_400_BAD_REQUEST)

        widget_id = resp.json().get('id')

        # Creating a widget with a "sidebar" doesn't reliably register it into
        # that sidebar's own widget order (WordPress still leaves it out of
        # sidebars_widgets in some setups) - explicitly setting the sidebar's
        # widget list is what actually makes it render on the site.
        try:
            current = requests.get(f'{site_url}/?rest_route=/wp/v2/sidebars/{sidebar_id}', auth=auth, timeout=10)
            current.raise_for_status()
            widget_ids = current.json().get('widgets', [])
            if widget_id and widget_id not in widget_ids:
                widget_ids = widget_ids + [widget_id]
            assign = requests.patch(
                f'{site_url}/?rest_route=/wp/v2/sidebars/{sidebar_id}',
                auth=auth, timeout=10, json={"widgets": widget_ids},
            )
            assign.raise_for_status()
        except requests.RequestException as e:
            return Response({"error": f"Widget was created but could not be placed in the sidebar: {e}"}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"detail": "Installed - the chat widget is now live on your site."})

    def _wp_credentials(self, request):
        site_url = (request.data.get('site_url') or '').strip().rstrip('/')
        username = (request.data.get('username') or '').strip()
        app_password = (request.data.get('app_password') or '').strip()
        if not site_url.startswith(('http://', 'https://')):
            raise ValidationError("Site URL must start with http:// or https://")
        if not username or not app_password:
            raise ValidationError("WordPress username and Application Password are required.")
        return site_url, username, app_password

    @action(detail=True, methods=['get'], url_path='sandbox-info')
    def sandbox_info(self, request, pk=None):
        business = self.get_object()
        from . import tone
        return Response({
            'tone_greetings': {key: value['hello'] for key, value in tone.TEXT.items()},
            'default_greeting': tone.DEFAULT_GREETING,
            'learned_passages': business.knowledge_chunks.count(),
            'approved_passages': business.knowledge_chunks.count(),
            'ai_configured': bool(ai_policy.plan('simple_question', business=business, include_runtime=False)[0]),
        })

    @action(detail=True, methods=['post'], url_path='check-ai')
    def check_ai(self, request, pk=None):
        business = self.get_object()
        from . import ai_client
        ai_client.reset_status()
        reply = chatbot._call_groq(settings.RECEPTIONIST_FAST_MODEL, [{'role': 'user', 'content': 'Reply with OK.'}],
                                   max_tokens=512, business=business, task='simple_question')
        # Status, provider, model and timing only - never usage internals or errors.
        return Response({'connected': bool(reply), **ai_client.public_status()})

    @action(detail=True, methods=['post'], url_path='sandbox')
    def sandbox(self, request, pk=None):
        started = time.perf_counter()
        business = self.get_object()
        serializer = SandboxRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        persona = get_object_or_404(ChatbotPersona, pk=data['bot_id'], business=business)
        # Preview unsaved settings in memory; do not change the live bot.
        for field in ('name', 'tone', 'greeting'):
            if field in data:
                setattr(persona, field, data[field])
        result = chatbot.answer_question(business, persona, data['message'], history=data.get('history', []), include_unapproved=data['include_unapproved'])
        from . import ai_client
        return Response({
            **result, 'tone': persona.tone, 'preview_only': True,
            'includes_drafts': data['include_unapproved'],
            'ai': ai_client.public_status(), 'elapsed_ms': round((time.perf_counter()-started)*1000),
        })

    @action(detail=True, methods=['post'], permission_classes=[permissions.AllowAny])
    def chat(self, request, pk=None):
        """
        Phase 3: the actual chatbot the website widget talks to. Public by
        design — a website visitor is never an authenticated tenant user.
        Business id doubles as the widget key; for a business that has
        completed the WordPress connect flow, _enforce_connected_origin
        additionally requires the call to actually come from that verified
        site, closing off drive-by use of a copied business id. Throttled
        by get_throttles() below (ChatVisitorThrottle + ChatBusinessThrottle)
        since every message here is a paid AI call from an unauthenticated
        caller.

        Deliberately NOT wrapped in one @transaction.atomic spanning the
        whole view: chatbot.route_and_respond does the actual AI call
        (chatbot.answer_question -> Groq, several seconds worst case) and
        owns its own short, phased transactions around it instead, so this
        request never holds a conversation row locked (or a DB connection
        tied up) for the duration of that network call - see its
        docstring. The lookup below is lock-free on purpose: route_and_respond's
        own phase 1 re-locks the same row by id before writing anything.
        """
        business = get_object_or_404(Business, pk=pk)
        if business.status == 'PAUSED':
            return Response({"error": "This chatbot is currently paused."}, status=status.HTTP_403_FORBIDDEN)
        is_preview = request.user.is_authenticated and _accessible_tenants(request.user).filter(pk=business.tenant_id).exists()
        if business.status != 'LIVE' and not is_preview:
            return Response({'error': 'This receptionist is not live yet.'}, status=403)
        if not is_preview:
            _enforce_connected_origin(request, business)
        message = request.data.get('message')
        if not isinstance(message, str) or not message.strip() or len(message) > 4000:
            return Response({'error': 'Enter a message between 1 and 4000 characters.'}, status=400)

        visitor_id = request.data.get('visitor_id')
        if visitor_id is not None and (not isinstance(visitor_id, str) or len(visitor_id) > 64):
            return Response({'error': 'Invalid visitor session.'}, status=400)
        conversation = None
        if visitor_id:
            conversation = business.conversations.filter(visitor_id=visitor_id).exclude(status='CLOSED').first()
        if conversation is None:
            # The free trial caps total conversations across every business
            # under the tenant, not per-business, so it can't be used as
            # free unlimited AI traffic by spreading load across
            # businesses - only checked for *new* conversations; one
            # already in progress can still be replied to past the cap.
            # Trial: total across the tenant; paid: rolling 30-day allowance
            # (platform/entitlements.conversation_limit_error, unchanged rules).
            limit_error = entitlements.conversation_limit_error(business)
            if limit_error:
                return Response({'error': limit_error}, status=403)
            # bot_id is which department the visitor picked in the widget
            # (see the bots/ actions above); falls back to the business's
            # default bot for single-bot businesses or an unrecognized id.
            bot_id = request.data.get('bot_id')
            persona = business.personas.filter(pk=bot_id).first() if bot_id else None
            if persona is None:
                persona = business.get_default_persona()
            conversation = ChatConversation.objects.create(
                business=business, persona=persona
            )

        conversation, visitor_message, assistant_message = chatbot.route_and_respond(conversation, message)

        return Response({
            "conversation_id": conversation.id,
            "visitor_id": conversation.visitor_id,
            "reply": assistant_message.text if assistant_message else "",
            "urgency": visitor_message.urgency,
            "tier_used": assistant_message.tier_used if assistant_message else "TIER3_HUMAN",
            "escalated": conversation.status == 'ESCALATED',
            "sources": assistant_message.grounded_sources if assistant_message else [],
        })

    @action(detail=True, methods=['get'], url_path='conversations/(?P<conversation_id>[0-9]+)',
            permission_classes=[permissions.AllowAny])
    def conversation_detail(self, request, pk=None, conversation_id=None):
        business = get_object_or_404(Business, pk=pk)
        conversation = get_object_or_404(ChatConversation, pk=conversation_id, business=business)
        member = request.user.is_authenticated and _accessible_tenants(request.user).filter(pk=business.tenant_id).exists()
        if member and not self._scope(business).can_see(conversation):
            member = False   # restricted to other locations/departments (Milestone 6)
        visitor_key = request.headers.get('X-Visitor-ID', '')
        if not member and not (visitor_key and secrets.compare_digest(visitor_key, conversation.visitor_id)):
            raise PermissionDenied("This conversation is private.")
        return Response(ChatConversationSerializer(conversation).data)

    @action(detail=True, methods=['get', 'post', 'delete'], url_path='push-subscribe')
    def push_subscribe(self, request, pk=None):
        """
        Owner-facing: registers a browser/phone's Web Push subscription
        (from pushManager.subscribe()) so it gets notified on high-urgency
        conversations for this business (Phase 5).
        """
        business = self.get_object()
        endpoint = request.data.get('endpoint')
        if request.method == 'GET':
            endpoint = request.query_params.get('endpoint')
            return Response({'enabled': PushSubscription.objects.filter(business=business, user=request.user, endpoint=endpoint).exists()})
        if request.method == 'DELETE':
            PushSubscription.objects.filter(business=business, user=request.user, endpoint=endpoint).delete()
            return Response(status=204)
        keys = request.data.get('keys') or {}
        p256dh, auth = keys.get('p256dh'), keys.get('auth')
        if not endpoint or not p256dh or not auth:
            return Response({"error": "endpoint and keys.p256dh/keys.auth are required."},
                             status=status.HTTP_400_BAD_REQUEST)

        subscription, _ = PushSubscription.objects.update_or_create(
            endpoint=endpoint, business=business, user=request.user,
            defaults={
                'p256dh_key': p256dh,
                'auth_key': auth,
                'user_agent': request.META.get('HTTP_USER_AGENT', '')[:300],
            },
        )
        return Response({"id": subscription.id, "business": business.id}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='priority-queue')
    def priority_queue(self, request, pk=None):
        """
        Owner-facing: conversations ranked by their highest urgency tag,
        most recent first within the same urgency — the "Priority Feed"
        from doc 1's mobile sitemap (Phase 5).
        """
        business = self.get_object()
        urgency_rank_case = Case(
            *[When(messages__urgency=level, then=rank) for level, rank in URGENCY_RANK.items()],
            default=0, output_field=IntegerField(),
        )
        conversations = (
            business.conversations.filter(self._scope(business).records_q())
            .select_related('persona', 'handled_by')
            .annotate(max_urgency_rank=Max(urgency_rank_case))
            .order_by('-max_urgency_rank', '-updated_at')
        )
        # Most urgent and most recent first, capped (production readiness
        # audit PERF-02: a long-lived business returned every conversation it
        # ever had). ?limit= up to PRIORITY_QUEUE_MAX_LIMIT.
        try:
            limit = int(request.query_params.get('limit', PRIORITY_QUEUE_DEFAULT_LIMIT))
        except ValueError:
            limit = PRIORITY_QUEUE_DEFAULT_LIMIT
        limit = max(1, min(limit, PRIORITY_QUEUE_MAX_LIMIT))
        conversations = list(conversations[:limit])
        # The newest message per conversation in one query (it used to be
        # one query per conversation; production readiness audit PERF-01).
        # Same message as messages.last(): ChatMessage has no default
        # ordering, so "last" is the highest id.
        last_text = dict(
            ChatMessage.objects.filter(pk__in=Subquery(
                ChatMessage.objects.filter(conversation_id=OuterRef('conversation_id'))
                .order_by('-pk').values('pk')[:1]
            ), conversation_id__in=[c.pk for c in conversations]).values_list('conversation_id', 'text')
        )
        rank_to_label = {v: k for k, v in URGENCY_RANK.items()}
        results = []
        for conversation in conversations:
            results.append({
                "conversation_id": conversation.id,
                "visitor_id": conversation.visitor_id,
                "status": conversation.status,
                "urgency": rank_to_label.get(conversation.max_urgency_rank, 'LOW'),
                "last_message": last_text.get(conversation.id, ''),
                "updated_at": conversation.updated_at,
                # Who's actually talking to this visitor right now - the AI
                # bot persona, or a staff member who's taken the
                # conversation over. Lets the Inbox tile say which.
                "persona_name": conversation.persona.name if conversation.persona else None,
                "handled_by_username": conversation.handled_by.username if conversation.handled_by else None,
            })
        return Response(results)

    @action(detail=True, methods=['post'], url_path='conversations/(?P<conversation_id>[0-9]+)/reply')
    def conversation_reply(self, request, pk=None, conversation_id=None):
        """
        Phase 6: the owner replying to a visitor themselves — the "reply"
        half of "watch leads arrive, reply, book" from the dashboard's
        Unified Inbox. Owner-only (default IsAuthenticated + get_object()
        scoping), unlike the visitor-facing /chat/ endpoint.

        LeadGenius 3.0 Phase 4: the same reply as inbox/{id}/reply/ - on a
        channel conversation it is delivered through the channel adapter
        (communication_views.staff_reply); the response shape is unchanged.
        """
        business = self.get_object()
        result = self.staff_reply(business, self._scope(business), conversation_id, request)
        if isinstance(result, Response):
            return result
        return Response(ChatMessageSerializer(result).data, status=status.HTTP_201_CREATED)

    def _records_in_scope(self, businesses):
        """Milestone 6: Q() over leads/conversations of these businesses that the
        signed-in user may see (location/department scope, see platform/access.py)."""
        q = Q(pk__in=[])
        for business in businesses:
            q |= Q(business_id=business.pk) & platform_access.scope_for(self.request.user, business).records_q()
        return q

    @action(detail=False, methods=['get'], url_path='overview')
    def overview(self, request):
        businesses = list(self.get_queryset().order_by('name').values('id', 'name', 'status'))
        ids = [b['id'] for b in businesses]
        in_scope = self._records_in_scope(self.get_queryset().select_related('tenant'))
        conversations = {row['business_id']: row for row in ChatConversation.objects.filter(in_scope, business_id__in=ids).values('business_id').annotate(total=Count('id'), waiting=Count('id', filter=Q(status='ESCALATED')))}
        stages = {}
        for row in CapturedLead.objects.filter(in_scope, business_id__in=ids).values('business_id', 'status').annotate(total=Count('id')):
            stages.setdefault(row['business_id'], {})[row['status']] = row['total']
        overdue = dict(CapturedLead.objects.filter(in_scope, business_id__in=ids, follow_up_at__lt=timezone.now()).exclude(status__in=['WON', 'LOST']).values_list('business_id').annotate(total=Count('id')))
        totals = dict(total_conversations=0, escalated_conversations=0, captured_leads=0, new_leads=0, overdue_follow_ups=0, lead_stages={})
        for business in businesses:
            counts = conversations.get(business['id'], {})
            lead_stages = stages.get(business['id'], {})
            business.update(total_conversations=counts.get('total', 0), escalated_conversations=counts.get('waiting', 0), captured_leads=sum(lead_stages.values()), new_leads=lead_stages.get('NEW', 0), overdue_follow_ups=overdue.get(business['id'], 0), lead_stages=lead_stages)
            for key in ('total_conversations', 'escalated_conversations', 'captured_leads', 'new_leads', 'overdue_follow_ups'):
                totals[key] += business[key]
            for stage, count in lead_stages.items():
                totals['lead_stages'][stage] = totals['lead_stages'].get(stage, 0) + count
        businesses.sort(key=lambda b: (-(b['escalated_conversations'] + b['overdue_follow_ups']), -b['new_leads'], b['name'].lower()))
        return Response({**totals, 'businesses': businesses, 'live_businesses': sum(b['status'] == 'LIVE' for b in businesses)})

    @action(detail=False, methods=['get'], url_path='quick-actions')
    def quick_actions(self, request):
        """
        The actual items behind the Home dashboard's "Across your
        businesses" counts — not just a count to click through to the
        Pipeline for, but the real escalated conversations / new leads /
        overdue follow-ups across every business under the tenant, ranked
        by urgency, so the owner can act (reply / mark contacted / snooze)
        straight from Home without picking a business first.
        """
        businesses = dict(self.get_queryset().values_list('id', 'name'))
        ids = list(businesses)
        in_scope = self._records_in_scope(self.get_queryset().select_related('tenant'))
        urgency_rank_case = Case(
            *[When(messages__urgency=level, then=rank) for level, rank in URGENCY_RANK.items()],
            default=0, output_field=IntegerField(),
        )
        rank_to_label = {v: k for k, v in URGENCY_RANK.items()}

        escalated = []
        conversations = (
            ChatConversation.objects.filter(in_scope, business_id__in=ids, status='ESCALATED')
            .annotate(max_urgency_rank=Max(urgency_rank_case))
            .order_by('-max_urgency_rank', 'updated_at')[:6]
        )
        for conversation in conversations:
            last_message = conversation.messages.last()
            escalated.append({
                "business_id": conversation.business_id,
                "business_name": businesses.get(conversation.business_id, ''),
                "conversation_id": conversation.id,
                "visitor_id": conversation.visitor_id,
                "urgency": rank_to_label.get(conversation.max_urgency_rank, 'LOW'),
                "last_message": last_message.text if last_message else '',
                "waiting_since": conversation.updated_at,
            })

        new_leads = []
        leads_qs = (
            CapturedLead.objects.filter(in_scope, business_id__in=ids, status='NEW')
            .order_by('-created_at')[:24]
        )
        rank_order = {level: rank for level, rank in URGENCY_RANK.items()}
        for lead in sorted(leads_qs, key=lambda lead: (-rank_order.get(lead.urgency, 0), -lead.created_at.timestamp()))[:6]:
            new_leads.append({
                "business_id": lead.business_id,
                "business_name": businesses.get(lead.business_id, ''),
                "lead_id": lead.id,
                "name": lead.name or lead.email or lead.phone or 'New lead',
                "contact": lead.email or lead.phone or '',
                "urgency": lead.urgency,
                "estimated_value": lead.estimated_value,
                "created_at": lead.created_at,
            })

        overdue = []
        overdue_qs = (
            CapturedLead.objects.filter(in_scope, business_id__in=ids, follow_up_at__lt=timezone.now())
            .exclude(status__in=['WON', 'LOST'])
            .order_by('follow_up_at')[:6]
        )
        for lead in overdue_qs:
            overdue.append({
                "business_id": lead.business_id,
                "business_name": businesses.get(lead.business_id, ''),
                "lead_id": lead.id,
                "name": lead.name or lead.email or lead.phone or 'Lead',
                "contact": lead.email or lead.phone or '',
                "status": lead.status,
                "follow_up_at": lead.follow_up_at,
            })

        return Response({"escalated": escalated, "new_leads": new_leads, "overdue": overdue})

    @action(detail=True, methods=['get'])
    def summary(self, request, pk=None):
        """
        Phase 6: the numbers behind "check ROI" on the Home Dashboard —
        deliberately simple (counts, not attributed revenue) since that's
        as far as the data model goes today.
        """
        business = self.get_object()
        scope_q = self._scope(business).records_q()
        conversations = business.conversations.filter(scope_q)
        leads = business.captured_leads.filter(scope_q)
        total_conversations = conversations.count()
        total_leads = leads.count()
        return Response({
            "business_status": business.status,
            "total_conversations": total_conversations,
            "escalated_conversations": conversations.filter(status='ESCALATED').count(),
            "captured_leads": total_leads,
            "lead_stages": dict(leads.values_list("status").annotate(total=Count("id"))),
            "new_leads": leads.filter(status='NEW').count(),
            "overdue_follow_ups": leads.filter(follow_up_at__lt=timezone.now()).exclude(status__in=['WON', 'LOST']).count(),
            "pending_knowledge": 0,
            "knowledge_chunks": business.knowledge_chunks.count(),
            "push_subscriptions": business.push_subscriptions.count(),
            # Business-outcome metrics (Phase 10) - counts only, never a
            # fabricated revenue figure; estimated_value stays owner-entered.
            "high_intent_leads": leads.filter(urgency__in=['HIGH', 'CRITICAL']).count(),
            "qualified_leads": leads.filter(status='QUALIFIED').count(),
            "won_leads": leads.filter(status='WON').count(),
            "conversion_rate": round(100 * total_leads / total_conversations, 1) if total_conversations else 0,
            "action_intent_breakdown": dict(leads.exclude(action_intent='').values_list("action_intent").annotate(total=Count("id"))),
            "open_knowledge_gaps": business.knowledge_gaps.filter(resolved_at__isnull=True).count(),
        })

    @action(detail=True, methods=['get'], url_path='briefing')
    def briefing(self, request, pk=None):
        """
        Phase 8: a plain-language activity summary for a period - built
        entirely from data already captured elsewhere (conversations,
        leads, knowledge gaps). No new AI calls, no invented revenue
        attribution - estimated_value is owner-entered, never implied here.
        ?days=1 (default) covers the last 24 hours.
        """
        business = self.get_object()
        try:
            days = max(1, int(request.query_params.get('days', 1)))
        except (TypeError, ValueError):
            days = 1
        since = timezone.now() - timedelta(days=days)

        scope_q = self._scope(business).records_q()
        conversations = business.conversations.filter(scope_q, created_at__gte=since)
        leads = business.captured_leads.filter(scope_q, created_at__gte=since)
        total_conversations = conversations.count()
        total_leads = leads.count()

        top_interest = (
            leads.exclude(interest='').values('interest').annotate(total=Count('id')).order_by('-total').first()
        )
        new_gaps = business.knowledge_gaps.filter(created_at__gte=since)

        return Response({
            "period_days": days,
            "conversations": total_conversations,
            "leads_generated": total_leads,
            "high_intent_leads": leads.filter(urgency__in=['HIGH', 'CRITICAL']).count(),
            "leads_not_contacted": leads.filter(status='NEW').count(),
            "conversion_rate": round(100 * total_leads / total_conversations, 1) if total_conversations else 0,
            "most_common_topic": top_interest['interest'] if top_interest else None,
            "new_knowledge_gaps": new_gaps.count(),
            "top_open_knowledge_gaps": KnowledgeGapSerializer(
                business.knowledge_gaps.filter(resolved_at__isnull=True).order_by('-occurrence_count')[:3], many=True
            ).data,
        })

    @action(detail=True, methods=['get'], url_path='leads')
    def leads(self, request, pk=None):
        """Spec section 7.1's Lead Pipeline: Kanban columns New/Qualified/Booked/Won/Lost."""
        business = self.get_object()
        leads = business.captured_leads.filter(self._scope(business).records_q())
        return Response(CapturedLeadSerializer(leads.prefetch_related('internal_notes__author'), many=True).data)

    @action(detail=True, methods=['get'], url_path='leads/export')
    def export_leads(self, request, pk=None):
        """CSV download of every captured lead - the Lead Pipeline's own
        columns/filters cover on-screen triage, but a business owner
        importing into a CRM/spreadsheet needs the raw rows."""
        business = self.get_object()
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{business.name}-leads.csv"'
        writer = csv.writer(response)
        writer.writerow(['Name', 'Email', 'Phone', 'Status', 'Urgency', 'Estimated value', 'Follow-up', 'Notes', 'Created'])
        for lead in business.captured_leads.filter(self._scope(business).records_q()).order_by('-created_at'):
            writer.writerow([
                lead.name, lead.email, lead.phone, lead.get_status_display(), lead.get_urgency_display(),
                lead.estimated_value if lead.estimated_value is not None else '',
                lead.follow_up_at.isoformat() if lead.follow_up_at else '',
                lead.notes, lead.created_at.isoformat(),
            ])
        return response

    @action(detail=True, methods=['get'], url_path='conversations/export')
    def export_conversations(self, request, pk=None):
        """CSV download of every conversation as one row per message, so a
        transcript can be reviewed/archived outside the dashboard."""
        business = self.get_object()
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{business.name}-conversations.csv"'
        writer = csv.writer(response)
        writer.writerow(['Conversation ID', 'Visitor', 'Status', 'Role', 'Message', 'Urgency', 'Sent'])
        messages = ChatMessage.objects.filter(self._scope(business).records_q('conversation__'), conversation__business=business).select_related('conversation').order_by('conversation_id', 'created_at')
        for message in messages:
            writer.writerow([
                message.conversation_id, message.conversation.visitor_id, message.conversation.status,
                message.get_role_display(), message.text, message.urgency, message.created_at.isoformat(),
            ])
        return response

    @action(detail=True, methods=['patch'], url_path='leads/(?P<lead_id>[0-9]+)')
    @transaction.atomic
    def update_lead(self, request, pk=None, lead_id=None):
        """Drag-a-card-to-a-column: update a lead's pipeline stage or deal value."""
        business = self.get_object()
        lead = get_object_or_404(CapturedLead.objects.select_for_update().filter(self._scope(business).records_q()),
                                 pk=lead_id, business=business)
        data = {k: request.data[k] for k in request.data}
        follow_up_given = 'follow_up_at' in data
        follow_up_at = data.pop('follow_up_at', None)
        serializer = CapturedLeadSerializer(lead, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if follow_up_given:
            # Phase 2: the follow-up date is a FollowUp record (docs/CRM.md).
            from .crm import CrmError, followups
            try:
                followups.set_lead_follow_up(lead, follow_up_at or None, request.user)
            except CrmError as e:
                transaction.set_rollback(True)
                return Response({'error': e.message, 'code': e.code, 'fields': e.fields}, status=e.status)
            lead.refresh_from_db()
            serializer = CapturedLeadSerializer(lead)
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='knowledge-gaps')
    def knowledge_gaps(self, request, pk=None):
        """Topics visitors keep asking about that the knowledge base
        can't confidently answer (see services.record_knowledge_gap).
        Unresolved by default; ?include_resolved=true for the full history."""
        business = self.get_object()
        gaps = business.knowledge_gaps.all()
        if request.query_params.get('include_resolved') != 'true':
            gaps = gaps.filter(resolved_at__isnull=True)
        return Response(KnowledgeGapSerializer(gaps, many=True).data)

    @action(detail=True, methods=['patch'], url_path='knowledge-gaps/(?P<gap_id>[0-9]+)')
    def update_knowledge_gap(self, request, pk=None, gap_id=None):
        """Mark a knowledge gap resolved (e.g. after updating the website/KB) or reopen it."""
        business = self.get_object()
        gap = get_object_or_404(KnowledgeGap, pk=gap_id, business=business)
        resolved = request.data.get('resolved')
        if resolved is not None:
            gap.resolved_at = timezone.now() if resolved else None
            gap.save(update_fields=['resolved_at'])
        return Response(KnowledgeGapSerializer(gap).data)
