"""
Knowledge ingestion: website crawls, uploaded documents, re-indexing.

What changed from the original "delete everything, re-embed everything"
crawl:

* Each crawled page and each uploaded document is a KnowledgeSource with
  its own chunks, content hash and version.
* Incremental: an unchanged page (same normalised content hash) keeps its
  chunks, including any owner corrections, and is not re-embedded.
* Embeddings are reused for any chunk whose content hash already exists
  for the business with the current embedding model, so editing one
  paragraph re-embeds one chunk, not the site.
* Duplicates: identical pages (/ vs /index.html, canonical URLs),
  site-wide boilerplate lines, and identical chunks across sources are
  stored once.
* Partial failure is a first-class outcome: pages that failed to fetch
  keep their previous knowledge and are listed on the job; the business is
  marked PARTIAL rather than the whole crawl failing.
* All database writes for a job happen in one short transaction after
  the slow work (fetching, embedding) is done, so a failure part-way
  through never leaves a half-replaced knowledge base, and no row locks
  are held while waiting on the network or the model.
"""
import logging
import re
import time
from collections import deque

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import extraction
from .chunking import chunk_structured_text
from .extraction import ExtractionError, normalize_url

logger = logging.getLogger("receptionist.knowledge.indexing")

CRAWL_MAX_DEPTH = 2
# safe_fetch reports status codes as "Website returned HTTP <code>."
_GONE = re.compile(r"HTTP (404|410)\b")


class CrawlError(Exception):
    """Raised for crawl outcomes that should be shown to the owner as-is."""


def crawl_max_pages():
    return int(getattr(settings, 'RAG_CRAWL_MAX_PAGES', 20))


def max_chunks_per_business():
    return int(getattr(settings, 'RAG_MAX_CHUNKS_PER_BUSINESS', 2000))


def _services():
    from .. import services  # embed_texts/_fetch/EMBEDDING_MODEL_NAME live there (and are the test seams)
    return services


# ── Job bookkeeping ───────────────────────────────────────────────────────

def start_job(job):
    from ..models import Business

    job.status = 'PROCESSING'
    job.started_at = timezone.now()
    job.save(update_fields=['status', 'started_at'])
    Business.objects.filter(pk=job.business_id).update(knowledge_status='PROCESSING')


def finish_job(job, status, stats=None, failures=None, error=''):
    job.status = status
    job.stats = stats or job.stats or {}
    job.failures = failures or []
    job.error = error[:2000]
    job.finished_at = timezone.now()
    job.save(update_fields=['status', 'stats', 'failures', 'error', 'finished_at'])
    refresh_business_status(job.business_id, job_status=status)
    logger.info('knowledge_job_finished', extra={
        'business_id': job.business_id, 'job_id': job.pk, 'kind': job.kind, 'status': status, 'stats': job.stats,
    })


def refresh_business_status(business_id, job_status=None):
    """Recompute Business.knowledge_status from its sources and chunks."""
    from ..models import Business, KnowledgeChunk, KnowledgeIngestionJob, KnowledgeSource

    if KnowledgeIngestionJob.objects.filter(business_id=business_id, status='PROCESSING').exists():
        status = 'PROCESSING'
    elif KnowledgeIngestionJob.objects.filter(business_id=business_id, status='PENDING').exists():
        status = 'PENDING'
    elif not KnowledgeChunk.objects.filter(business_id=business_id).exists():
        status = 'FAILED' if job_status == 'FAILED' else 'EMPTY'
    elif job_status == 'PARTIAL' or KnowledgeSource.objects.filter(business_id=business_id, status='FAILED').exists():
        status = 'PARTIAL'
    else:
        status = 'INDEXED'
    updates = {'knowledge_status': status}
    if job_status in ('SUCCEEDED', 'PARTIAL'):
        updates['knowledge_indexed_at'] = timezone.now()
    Business.objects.filter(pk=business_id).update(**updates)
    if status in ('INDEXED', 'PARTIAL'):
        # Instant go-live: once the assistant has learned anything it starts
        # answering, with no separate "Go live" step. A business its owner
        # paused stays paused; one mid-crawl is promoted when the crawl ends.
        Business.objects.filter(pk=business_id, status__in=('DRAFT', 'READY')).update(status='LIVE')
    return status


# ── Chunk planning (shared by crawl, documents, re-index) ─────────────────

class _EmbeddingPlan:
    """Collects chunks for several sources, reusing stored embeddings by
    content hash and skipping chunks duplicated across sources, then embeds
    everything that is genuinely new in one batch."""

    def __init__(self, business, exclude_source_ids=(), reuse=True):
        from ..models import KnowledgeChunk

        self.model_name = _services().EMBEDDING_MODEL_NAME
        self.reusable = {}
        if reuse:
            rows = (KnowledgeChunk.objects.filter(business=business, embedding_model=self.model_name)
                    .exclude(content_hash='').values_list('content_hash', 'embedding'))
            for digest, embedding in rows:
                if embedding:
                    self.reusable.setdefault(digest, embedding)
        # Hashes already present in sources this job is not rewriting:
        # a new chunk identical to one of those is a duplicate.
        self.taken = set(
            KnowledgeChunk.objects.filter(business=business).exclude(source_id__in=list(exclude_source_ids))
            .exclude(content_hash='').values_list('content_hash', flat=True)
        )
        self.entries = []  # (source_key, Chunk, embedding or None)
        self.duplicates_skipped = 0
        self.reused = 0

    def add(self, source_key, chunks):
        kept = 0
        for chunk in chunks:
            if chunk.content_hash in self.taken:
                self.duplicates_skipped += 1
                continue
            self.taken.add(chunk.content_hash)
            embedding = self.reusable.get(chunk.content_hash)
            if embedding is not None:
                self.reused += 1
            self.entries.append((source_key, chunk, embedding))
            kept += 1
        return kept

    def embed(self):
        missing = [i for i, (_, _, embedding) in enumerate(self.entries) if embedding is None]
        if not missing:
            return 0
        vectors = _services().embed_texts([self.entries[i][1].embed_text for i in missing])
        if len(vectors) != len(missing):
            raise ValueError('Incomplete embeddings')
        for i, vector in zip(missing, vectors):
            key, chunk, _ = self.entries[i]
            self.entries[i] = (key, chunk, list(vector))
        return len(missing)

    def chunks_for(self, source_key):
        return [(chunk, embedding) for key, chunk, embedding in self.entries if key == source_key]


def _chunk_rows(business, source, pairs, model_name):
    from ..models import KnowledgeChunk

    source_key = source.source_key
    return [
        KnowledgeChunk(
            business=business, source=source, source_url=source_key, text=chunk.text, heading=chunk.heading,
            position=chunk.position, page_number=chunk.page_number, content_hash=chunk.content_hash,
            embedding=embedding, embedding_model=model_name,
        )
        for chunk, embedding in pairs
    ]


# ── Website crawl ─────────────────────────────────────────────────────────

def _fetch_pages(business):
    """Breadth-first crawl of same-site pages. -> (pages, failures)."""
    services = _services()
    start_url = business.website_url
    try:
        homepage_html = services._fetch(start_url)
    except requests.RequestException as exc:
        raise CrawlError(f"Could not fetch {start_url}: {exc}")

    limit = crawl_max_pages()
    pages, failures = [], []
    seen = {normalize_url(start_url)}
    queue = deque()

    def enqueue_links(page, depth):
        if depth >= CRAWL_MAX_DEPTH:
            return
        for link in extraction.internal_links(page.url, page.links):
            key = normalize_url(link)
            if key not in seen and len(seen) < limit * 3:
                seen.add(key)
                queue.append((link, depth + 1))

    home = extraction.extract_html(homepage_html, start_url)
    pages.append(home)
    enqueue_links(home, 0)
    while queue and len(pages) < limit:
        url, depth = queue.popleft()
        try:
            page = extraction.extract_html(services._fetch(url), url)
        except requests.RequestException as exc:
            if _GONE.search(str(exc)):
                continue  # linked but no longer exists: treated as removed, not as a failure
            failures.append({'url': url, 'error': str(exc)[:300]})
            continue
        pages.append(page)
        enqueue_links(page, depth)
    return pages, failures


def _dedupe_pages(pages):
    """Drop pages that are the same document reached by another URL."""
    kept, seen_urls, seen_hashes, dropped = [], set(), set(), 0
    for page in pages:
        key = normalize_url(page.url)
        canonical = page.canonical_url
        digest = extraction.content_hash(page.text)
        if (canonical and canonical != key and canonical in seen_urls) or digest in seen_hashes or not page.text:
            dropped += 1
            continue
        seen_urls.update({key, canonical} - {''})
        seen_hashes.add(digest)
        kept.append(page)
    return kept, dropped


def crawl_website(business, job=None):
    """
    Crawl business.website_url, update its WEBSITE sources incrementally,
    and return stats. Raises CrawlError (knowledge unchanged) when nothing
    usable could be learned. Partial page failures do not raise; they are
    returned in stats['failures'].
    """
    from ..models import KnowledgeChunk, KnowledgeSource

    if not business.website_url:
        raise CrawlError("Business has no website_url set.")
    started = time.perf_counter()
    pages, failures = _fetch_pages(business)
    pages, duplicate_pages = _dedupe_pages(pages)
    extraction.strip_boilerplate(pages)

    existing = {normalize_url(s.url): s for s in KnowledgeSource.objects.filter(business=business, kind='WEBSITE')}
    model_name = _services().EMBEDDING_MODEL_NAME
    current_models = dict(
        KnowledgeChunk.objects.filter(business=business, source__kind='WEBSITE')
        .values_list('source_id', 'embedding_model').distinct()
    )

    unchanged, changed = [], []  # changed: (key, page, digest, chunks)
    for page in pages:
        key = normalize_url(page.url)
        digest = extraction.content_hash(page.text)
        source = existing.get(key)
        if (source and source.content_hash == digest and source.status == 'INDEXED'
                and source.chunk_count and current_models.get(source.pk) == model_name):
            unchanged.append(source)
            continue
        changed.append((key, page, digest, chunk_structured_text(page.text, title=page.title)))

    rewriting = [existing[key].pk for key, *_ in changed if key in existing]
    plan = _EmbeddingPlan(business, exclude_source_ids=rewriting)
    budget = max_chunks_per_business() - sum(s.chunk_count for s in unchanged)
    truncated = False
    for key, _page, _digest, chunks in changed:
        if budget <= 0:
            truncated = True
            break
        kept_before = len(plan.entries)
        plan.add(key, chunks[:budget])
        budget -= len(plan.entries) - kept_before

    if not unchanged and not plan.entries:
        raise CrawlError("No usable text content found on the site.")
    try:
        embedded = plan.embed()
    except Exception as exc:
        raise CrawlError("Could not prepare website knowledge. Your previous knowledge is unchanged.") from exc

    failed_keys = {normalize_url(f['url']) for f in failures}
    crawled_keys = {normalize_url(p.url) for p in pages}
    now = timezone.now()
    with transaction.atomic():
        for key, page, digest, _chunks in changed:
            source = existing.get(key)
            if source is None:
                source = KnowledgeSource(business=business, kind='WEBSITE', url=key)
            source.title = page.title
            source.raw_text = page.text
            source.metadata = page.metadata
            source.content_hash = digest
            source.version = (source.version or 0) + 1
            if source.verified_at:
                # The business confirmed the previous wording, not this one.
                source.verified_at = None
                source.verified_by = None
                source.metadata = {**(source.metadata or {}), 'verification_cleared': 'content changed on the website'}
            source.status = 'INDEXED'
            source.error = ''
            source.last_fetched_at = now
            source.last_indexed_at = now
            source.save()
            source.chunks.all().delete()
            rows = _chunk_rows(business, source, plan.chunks_for(key), model_name)
            KnowledgeChunk.objects.bulk_create(rows)
            if source.chunk_count != len(rows):
                source.chunk_count = len(rows)
                source.save(update_fields=['chunk_count'])
        if unchanged:
            KnowledgeSource.objects.filter(pk__in=[s.pk for s in unchanged]).update(last_fetched_at=now)
        # Pages no longer on the site lose their knowledge; pages that only
        # failed to fetch this time keep theirs.
        removed = [s.pk for key, s in existing.items() if key not in crawled_keys and key not in failed_keys]
        removed_chunks = KnowledgeChunk.objects.filter(source_id__in=removed).count()
        KnowledgeSource.objects.filter(pk__in=removed).delete()
        # Pre-source legacy rows (source is NULL) belong to the old full-replace crawl model.
        removed_chunks += KnowledgeChunk.objects.filter(business=business, source__isnull=True).delete()[0]
        KnowledgeSource.objects.filter(business=business, kind='WEBSITE', url__in=failed_keys).update(
            error='Could not be fetched during the last crawl; previous information kept.')

    from . import retrieval
    retrieval.invalidate(business.pk)
    return {
        'pages_found': len(pages) + len(failures),
        'pages_indexed': len(changed),
        'pages_unchanged': len(unchanged),
        'pages_failed': len(failures),
        'pages_removed': len(removed),
        'duplicate_pages_skipped': duplicate_pages,
        'chunks_created': len(plan.entries),
        'chunks_embedded': embedded,
        'embeddings_reused': plan.reused,
        'duplicate_chunks_skipped': plan.duplicates_skipped,
        'chunks_removed': removed_chunks,
        'truncated_at_chunk_limit': truncated,
        'elapsed_ms': round((time.perf_counter() - started) * 1000),
        'failures': failures,
    }


# ── Documents and re-indexing ─────────────────────────────────────────────

def index_source(source, reuse_embeddings=True):
    """(Re)chunk and (re)embed one source from its stored raw_text.
    Raises ExtractionError/Exception on failure; the caller records it."""
    from ..models import KnowledgeChunk, KnowledgeSource

    business = source.business
    chunks = chunk_structured_text(source.raw_text, title=source.title, paged=bool(source.page_count))
    if not chunks:
        raise ExtractionError("No usable text was found in this source.")
    plan = _EmbeddingPlan(business, exclude_source_ids=[source.pk], reuse=reuse_embeddings)
    room = max_chunks_per_business() - (KnowledgeChunk.objects.filter(business=business)
                                       .exclude(source_id=source.pk).count())
    if room <= 0:
        raise ExtractionError("This business has reached its knowledge limit. Remove a source and try again.")
    plan.add(source.pk, chunks[:room])
    embedded = plan.embed()
    model_name = _services().EMBEDDING_MODEL_NAME
    now = timezone.now()
    with transaction.atomic():
        locked = KnowledgeSource.objects.select_for_update().get(pk=source.pk)
        locked.chunks.all().delete()
        rows = _chunk_rows(business, locked, plan.chunks_for(source.pk), model_name)
        KnowledgeChunk.objects.bulk_create(rows)
        digest = extraction.content_hash(locked.raw_text)
        if digest != locked.content_hash:
            locked.version = (locked.version or 0) + 1
        locked.content_hash = digest
        locked.chunk_count = len(rows)
        locked.status = 'INDEXED'
        locked.error = ''
        locked.last_indexed_at = now
        locked.save()
    from . import retrieval
    retrieval.invalidate(business.pk)
    return {
        'chunks_created': len(rows), 'chunks_embedded': embedded, 'embeddings_reused': plan.reused,
        'duplicate_chunks_skipped': plan.duplicates_skipped, 'truncated_at_chunk_limit': len(chunks) > room,
    }


def mark_source_failed(source, error):
    from ..models import KnowledgeSource

    KnowledgeSource.objects.filter(pk=source.pk).update(status='FAILED', error=str(error)[:1000])


def reindex_business(business, force=False):
    """Re-chunk and re-embed every source from stored text (no re-crawl).
    force=True re-embeds everything (e.g. after changing the embedding
    model); otherwise unchanged chunks keep their stored vectors."""
    from ..models import KnowledgeSource

    totals = {'sources_indexed': 0, 'sources_failed': 0, 'chunks_created': 0, 'chunks_embedded': 0,
              'embeddings_reused': 0, 'failures': []}
    for source in KnowledgeSource.objects.filter(business=business).exclude(raw_text='').order_by('id'):
        try:
            stats = index_source(source, reuse_embeddings=not force)
        except Exception as exc:
            logger.warning('knowledge_reindex_source_failed', extra={'business_id': business.pk, 'source_id': source.pk},
                           exc_info=True)
            message = str(exc) if isinstance(exc, ExtractionError) else 'Could not re-index this source.'
            mark_source_failed(source, message)
            totals['sources_failed'] += 1
            totals['failures'].append({'source': source.title or source.url or source.file_name, 'error': message})
            continue
        totals['sources_indexed'] += 1
        for key in ('chunks_created', 'chunks_embedded', 'embeddings_reused'):
            totals[key] += stats[key]
    return totals
