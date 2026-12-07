"""
Site crawler + knowledge base for the AI receptionist (doc 2, "Crawl & learn").

Public entry points used by views, tasks and chatbot.py. The engine lives in
receptionist/knowledge/ (see that package's docstring and
docs/RAG_ARCHITECTURE.md):

  crawl_and_embed_business  incremental, structure-aware website ingestion
  query_business_knowledge  hybrid BM25 + vector retrieval, reranking and an
                            evidence assessment, scoped to one business
  record_knowledge_gap      groups unanswerable questions for the owner

embed_texts and _fetch stay here deliberately: they are the single
embedding / network entry points, and the seams the test suite patches.
"""
import logging
import math

from . import timing
from .knowledge import indexing, retrieval
from .knowledge.indexing import CrawlError  # noqa: F401  (re-exported: tasks/tests catch services.CrawlError)

logger = logging.getLogger(__name__)

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
USER_AGENT = "LeadGeniusBot/0.1 (+https://leadgenius.example.com/bot)"
FETCH_TIMEOUT = 8

_embedding_model = None


def _get_embedding_model():
    """Lazily load the embedding model once per process (loading it is slow)."""
    global _embedding_model
    if _embedding_model is None:
        from fastembed import TextEmbedding
        _embedding_model = TextEmbedding(model_name=EMBEDDING_MODEL_NAME)
    return _embedding_model


def embed_texts(texts):
    """Returns a list of embedding vectors (as python lists) for the given texts."""
    model = _get_embedding_model()
    return [vec.tolist() for vec in model.embed(texts)]


def _cosine_similarity(a, b, norm_a=None):
    dot = sum(x * y for x, y in zip(a, b))
    if norm_a is None:
        norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


def _fetch(url):
    from .safe_fetch import fetch_html
    return fetch_html(url, USER_AGENT, FETCH_TIMEOUT)


def crawl_and_embed_business(business, job=None):
    """
    Crawls business.website_url (up to settings.RAG_CRAWL_MAX_PAGES same-site
    pages, two links deep) and updates its website knowledge incrementally.
    Returns the job stats dict (see knowledge.indexing.crawl_website).
    Raises CrawlError, leaving existing knowledge untouched, when nothing
    usable could be learned.
    """
    from .models import Business

    previous_status = business.status
    Business.objects.filter(pk=business.pk).update(status='CRAWLING')
    try:
        stats = indexing.crawl_website(business, job=job)
    except Exception:
        Business.objects.filter(pk=business.pk).update(status=previous_status)
        business.status = previous_status
        raise
    business.status = previous_status if previous_status in ('LIVE', 'PAUSED') else 'READY'
    Business.objects.filter(pk=business.pk).update(status=business.status)
    return stats


@timing.timed('retrieval')
def query_business_knowledge(business, query, top_k=3, include_unapproved=False, filters=None, rerank=True):
    """Ranked passages from this business's knowledge only.

    Returns a list of dicts with at least text, source_url and score (the
    shape every caller has always used); passages[0]['score'] is the
    overall evidence score chatbot.py's thresholds compare against, and the
    returned list's .assessment carries the full confidence assessment.
    filters: optional {'source_kinds': [...], 'source_ids': [...], 'url_prefix': str}.
    include_unapproved is retained for compatibility; all stored knowledge is usable.
    """
    return retrieval.search(business, query, top_k=top_k, filters=filters, rerank=rerank)


# Tighter than KB retrieval's own thresholds - this only merges genuinely
# similar questions into one group, not just "both about the business"
# generically. A practical approximation of semantic clustering, not a
# guarantee of accuracy.
KNOWLEDGE_GAP_SIMILARITY_THRESHOLD = 0.82


def record_knowledge_gap(business, question_text):
    """
    Called when the chatbot cannot answer confidently (low evidence, the
    model's own HANDOFF, or conflicting sources). Groups the question into
    an existing open KnowledgeGap for this business if it's a close match,
    or starts a new group. Reuses the query-embedding cache, so a question
    retrieval just embedded is not embedded again. Best-effort: never lets
    a failure here break the visitor's chat response.
    """
    from .models import KnowledgeGap

    text = (question_text or '').strip()[:500]
    if not text:
        return
    try:
        embedding = retrieval.embed_query(text)
        existing = list(KnowledgeGap.objects.filter(business=business, resolved_at__isnull=True))
        best, best_score = None, 0.0
        for gap in existing:
            score = _cosine_similarity(embedding, gap.embedding)
            if score > best_score:
                best, best_score = gap, score
        if best and best_score >= KNOWLEDGE_GAP_SIMILARITY_THRESHOLD:
            best.occurrence_count += 1
            best.save(update_fields=['occurrence_count', 'last_seen_at'])
        else:
            KnowledgeGap.objects.create(business=business, representative_question=text[:300], embedding=embedding)
    except Exception:
        logger.exception('Could not record knowledge gap for business %s', business.id)
