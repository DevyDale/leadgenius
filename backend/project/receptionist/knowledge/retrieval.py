"""
Hybrid retrieval over one Business's knowledge.

Pipeline (search()):

  1. Load (or reuse) the business's in-memory index: BM25 term statistics
     plus a normalised embedding matrix. The index is cached per process
     and validated on every call by one cheap aggregate query (count, max
     id, max updated_at) scoped to that business, so edits, deletions and
     re-crawls take effect on the very next message, and one business's
     cache entry can never answer for another (the key is the Business pk
     and the rows are loaded with business_id=... only).
  2. Lexical candidates: Okapi BM25 over heading + text, with synonym
     folding and light stemming.
  3. Semantic candidates: cosine similarity between the query embedding
     and every chunk vector. Unlike the previous implementation, a chunk
     no longer has to share a keyword with the question to be found
     ("Do you work weekends?" -> "Open Saturday 9-1").
  4. Reciprocal Rank Fusion of both lists (robust to their very different
     score scales), ties broken by keyword coverage.
  5. Optional metadata filters (source kind, source ids, URL prefix).
  6. Cross-encoder reranking of the fused shortlist (rerank.py), with a
     silent fallback to the fused order.
  7. Evidence assessment (confidence.py).

Why not pgvector / FAISS: see docs/RAG_ARCHITECTURE.md. In short, each
business has hundreds to low thousands of chunks; exact search over a
cached NumPy matrix is sub-millisecond at that size, needs no new
infrastructure, and works identically on the SQLite test database.
"""
import logging
import math
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from django.conf import settings
from datetime import timedelta

from django.db.models import Count, Max
from django.utils import timezone

try:  # numpy ships with fastembed; keep a pure-Python path for minimal environments.
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

from . import confidence as confidence_mod
from . import rerank as rerank_mod

logger = logging.getLogger("receptionist.knowledge.retrieval")

BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60
LEXICAL_CANDIDATES = 24
SEMANTIC_CANDIDATES = 24
# Below this cosine a chunk is not even a semantic *candidate*. bge-small
# puts unrelated same-language text around 0.35-0.55; whether a candidate
# above this is good enough to answer from is decided by confidence.py, not here.
SEMANTIC_CANDIDATE_FLOOR = 0.5
RERANK_SHORTLIST = 12
# Ordering nudges from source trust (governance.py). Small next to real
# relevance differences: they settle near-ties between an answer the
# business verified and one scraped from a page, they do not lift an
# irrelevant verified passage over a relevant one.
TRUST_ORDER_BONUS = {'VERIFIED': 0.05, 'STANDARD': 0.0, 'OUTDATED': -0.05}
INDEX_CACHE_SIZE = 128
QUERY_EMBEDDING_CACHE_SIZE = 512

STOP_WORDS = frozenset(
    "a an and are as at be can could do does for from have how i in is it me my of on or please tell that the "
    "their there this to us we what when where which who why will with would you your about any some there's "
    "i'm i'd you're our ours also just get got "
    # Task words of comparison/superlative questions carry no content to match.
    "compare comparison difference different between versus vs most least two both either much many".split()
)
# Generic verbs/nouns matched by almost every business page ("offer" folds
# into "service"): they count toward keyword coverage only when a question
# has nothing more specific.
WEAK_TERMS = frozenset({'service', 'work', 'sell', 'need', 'want', 'available', 'help', 'like', 'know', 'tell'})
# Folds common phrasings of the same intent onto one term. Applied to both
# chunks and questions, so it only ever widens matches.
SYNONYMS = {
    'cost': 'price', 'costs': 'price', 'pricing': 'price', 'prices': 'price', 'priced': 'price', 'charge': 'price',
    'charges': 'price', 'fee': 'price', 'fees': 'price', 'rate': 'price', 'rates': 'price', 'cheap': 'price',
    'cheapest': 'price', 'cheaper': 'price', 'expensive': 'price', 'affordable': 'price',
    'opening': 'hour', 'hours': 'hour', 'open': 'hour', 'opens': 'hour', 'closing': 'hour',
    'closes': 'hour', 'times': 'hour',
    'services': 'service', 'offering': 'service', 'offer': 'service', 'offers': 'service', 'provide': 'service',
    'plumbing': 'plumber', 'plumbers': 'plumber', 'booking': 'appointment', 'book': 'appointment',
    'appointments': 'appointment', 'reservation': 'appointment', 'reserve': 'appointment',
    'refund': 'refund', 'refunds': 'refund', 'return': 'refund', 'returns': 'refund', 'money-back': 'refund',
    'delivery': 'deliver', 'delivering': 'deliver', 'delivers': 'deliver', 'shipping': 'deliver', 'ship': 'deliver',
    'shipped': 'deliver',
    'products': 'product', 'items': 'product', 'item': 'product',
    'located': 'location', 'address': 'location',
    'phone': 'contact', 'email': 'contact', 'call': 'contact',
}
# Multi-word intents rewritten to their canonical term before tokenising
# (question side only - business text is never rewritten).
QUERY_PHRASES = [
    (re.compile(r"\bhow much\b|\$"), " price "),
    (re.compile(r"\bmoney back\b|\bchange (?:my|your|our) minds?\b|\bget (?:my|our) money\b"), " refund "),
    (re.compile(r"\bwhat (?:do you do|can you do)\b|\bhow can you help\b"), " service "),
    (re.compile(r"\bwhere are you\b|\bwhere is your\b|\bfind you\b"), " location "),
]
# A question term is satisfied by any member of its group: "weekends" is
# answered by a page that lists Saturday and Sunday.
QUERY_EXPANSIONS = {
    'weekend': ('saturday', 'sunday'),
    'weekday': ('monday', 'tuesday', 'wednesday', 'thursday', 'friday'),
    'tomorrow': ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'),
    'location': ('street', 'road', 'avenue', 'floor', 'plaza'),
}


def _stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    # "parking"/"park", "opening"/"open", "booking"/"book". Conservative:
    # only long words, never leaving fewer than four letters.
    if len(word) >= 7 and word.endswith("ing"):
        return word[:-3]
    return word


def terms(text):
    words = re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", (text or "").lower())
    result = []
    for word in words:
        if word in STOP_WORDS or len(word) < 2:
            continue
        word = SYNONYMS.get(word) or SYNONYMS.get(_stem(word)) or _stem(word)
        result.append(word)
    return result


def query_groups(query):
    """The question as a list of term groups (one per concept it asks
    about). A passage covers a group if it contains any of its terms."""
    lowered = " " + (query or "").lower() + " "
    for pattern, replacement in QUERY_PHRASES:
        lowered = pattern.sub(replacement, lowered)
    groups = {}
    for term in terms(lowered):
        groups.setdefault(term, frozenset((term,) + QUERY_EXPANSIONS.get(term, ())))
    return list(groups.values())


def query_terms(query):
    """Every term worth searching for (groups flattened)."""
    return set().union(*query_groups(query)) if (query or '').strip() else set()


# ── Embeddings ────────────────────────────────────────────────────────────

_query_cache = OrderedDict()
_query_cache_lock = threading.Lock()


def embed_query(text):
    """Query embedding with a small LRU cache: visitors ask the same few
    questions ("what are your hours?") constantly, and a cache hit saves a
    model forward pass per message. Keyed by the embedding function's
    identity too, so a swapped/patched embedder never sees stale vectors."""
    from .. import services  # services.embed_texts is the single embedding entry point (and test seam)

    embed = services.embed_texts
    key = (id(embed), " ".join((text or "").lower().split()))
    with _query_cache_lock:
        if key in _query_cache:
            _query_cache.move_to_end(key)
            return _query_cache[key]
    vector = embed([text])[0]
    vector = list(vector)
    with _query_cache_lock:
        _query_cache[key] = vector
        while len(_query_cache) > QUERY_EMBEDDING_CACHE_SIZE:
            _query_cache.popitem(last=False)
    return vector


def clear_caches():
    with _query_cache_lock:
        _query_cache.clear()
    with _index_lock:
        _index_cache.clear()


# ── Per-business index ────────────────────────────────────────────────────

@dataclass
class _Row:
    chunk_id: int
    text: str
    source_url: str
    heading: str
    title: str
    source_id: int | None
    source_kind: str
    page_number: int | None
    term_counts: Counter
    length: int
    trust: str = 'STANDARD'


@dataclass
class BusinessIndex:
    business_id: int
    signature: tuple
    rows: list
    df: Counter
    avg_length: float
    vectors: object = None  # np.ndarray (n x d), rows L2-normalised; or list of lists
    vector_ok: list = field(default_factory=list)
    dimension: int = 0
    built_at: float = 0.0


_index_cache = OrderedDict()
_index_lock = threading.Lock()


def _signature(business):
    from ..models import KnowledgeChunk

    agg = KnowledgeChunk.objects.filter(business_id=business.pk).aggregate(
        n=Count('id'), max_id=Max('id'), max_updated=Max('updated_at'),
    )
    # Trust depends on the business's review policy and on the date (a
    # source becomes outdated by ageing), so both are part of the key.
    policy = (getattr(business, 'knowledge_review_days', 0), getattr(business, 'prefer_verified_knowledge', True),
              timezone.now().date())
    return (agg['n'], agg['max_id'], agg['max_updated'], policy)


def _row_trust(item, review_days, now):
    if item.get('source__outdated_flagged_at'):
        return 'OUTDATED'
    reference = (item.get('source__verified_at') or item.get('source__last_fetched_at')
                 or item.get('source__last_indexed_at') or item.get('source__updated_at'))
    if review_days and reference is not None and reference < now - timedelta(days=review_days):
        return 'OUTDATED'
    return 'VERIFIED' if item.get('source__verified_at') else 'STANDARD'


def _build_index(business_id, signature, review_days=0):
    from ..models import KnowledgeChunk

    max_chunks = getattr(settings, 'RAG_MAX_INDEXED_CHUNKS', 5000)
    queryset = (KnowledgeChunk.objects.filter(business_id=business_id)
                .order_by('source_url', 'position', 'id')
                .values('id', 'text', 'source_url', 'heading', 'page_number', 'embedding',
                        'source_id', 'source__kind', 'source__title', 'source__verified_at',
                        'source__outdated_flagged_at', 'source__last_fetched_at', 'source__last_indexed_at',
                        'source__updated_at')[:max_chunks])
    now = timezone.now()
    rows, raw_vectors = [], []
    df = Counter()
    for item in queryset:
        counts = Counter(terms(f"{item['source__title'] or ''}\n{item['heading']}\n{item['text']}"))
        df.update(counts.keys())
        rows.append(_Row(
            chunk_id=item['id'], text=item['text'], source_url=item['source_url'], heading=item['heading'] or '',
            title=item['source__title'] or '', source_id=item['source_id'],
            source_kind=item['source__kind'] or 'WEBSITE', page_number=item['page_number'],
            term_counts=counts, length=sum(counts.values()),
            trust=_row_trust(item, review_days, now) if item['source_id'] else 'STANDARD',
        ))
        raw_vectors.append(item['embedding'] if isinstance(item['embedding'], list) else [])

    # The most common vector length is "the" dimension; rows of any other
    # length (legacy, corrupt, or from a different model) take no part in
    # semantic scoring but remain lexically searchable.
    lengths = Counter(len(v) for v in raw_vectors if v)
    dimension = lengths.most_common(1)[0][0] if lengths else 0
    vector_ok = [bool(v) and len(v) == dimension for v in raw_vectors]
    vectors = None
    if dimension:
        filled = [v if ok else [0.0] * dimension for v, ok in zip(raw_vectors, vector_ok)]
        if np is not None:
            matrix = np.asarray(filled, dtype=np.float32)
            norms = np.linalg.norm(matrix, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            vectors = matrix / norms
        else:  # pragma: no cover
            vectors = []
            for vector in filled:
                norm = math.sqrt(sum(x * x for x in vector)) or 1.0
                vectors.append([x / norm for x in vector])
    total = sum(row.length for row in rows)
    return BusinessIndex(
        business_id=business_id, signature=signature, rows=rows, df=df,
        avg_length=(total / len(rows)) if rows else 0.0, vectors=vectors, vector_ok=vector_ok,
        dimension=dimension, built_at=time.time(),
    )


def get_index(business):
    """The current index for exactly this business (never another's)."""
    business_id = business.pk
    signature = _signature(business)
    with _index_lock:
        cached = _index_cache.get(business_id)
        if cached is not None and cached.signature == signature:
            _index_cache.move_to_end(business_id)
            return cached
    index = _build_index(business_id, signature, review_days=getattr(business, 'knowledge_review_days', 0))
    with _index_lock:
        _index_cache[business_id] = index
        _index_cache.move_to_end(business_id)
        while len(_index_cache) > INDEX_CACHE_SIZE:
            _index_cache.popitem(last=False)
    return index


def invalidate(business_id):
    with _index_lock:
        _index_cache.pop(business_id, None)


# ── Scoring ───────────────────────────────────────────────────────────────

def _bm25_scores(index, q_terms):
    n = len(index.rows)
    scores = {}
    if not n or not q_terms:
        return scores
    avg = index.avg_length or 1.0
    for term in q_terms:
        df = index.df.get(term, 0)
        if not df:
            continue
        idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
        for i, row in enumerate(index.rows):
            tf = row.term_counts.get(term, 0)
            if not tf:
                continue
            denom = tf + BM25_K1 * (1 - BM25_B + BM25_B * row.length / avg)
            scores[i] = scores.get(i, 0.0) + idf * tf * (BM25_K1 + 1) / denom
    return scores


def _cosines(index, query_vector):
    """{row_index: cosine} for rows with a usable vector."""
    if not index.dimension or query_vector is None or len(query_vector) != index.dimension:
        return {}
    if np is not None:
        q = np.asarray(query_vector, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if not norm:
            return {}
        sims = index.vectors @ (q / norm)
        return {i: float(sims[i]) for i, ok in enumerate(index.vector_ok) if ok}
    norm = math.sqrt(sum(x * x for x in query_vector))  # pragma: no cover
    if not norm:
        return {}
    return {
        i: sum(a * b for a, b in zip(index.vectors[i], query_vector)) / norm
        for i, ok in enumerate(index.vector_ok) if ok
    }


def _passes_filters(row, filters):
    if not filters:
        return True
    # An explicitly empty list matches nothing (e.g. every requested source
    # id belonged to another business) - it must never mean "no filter".
    kinds = filters.get('source_kinds')
    if kinds is not None and row.source_kind not in kinds:
        return False
    source_ids = filters.get('source_ids')
    if source_ids is not None and row.source_id not in source_ids:
        return False
    prefix = filters.get('url_prefix')
    if prefix and not row.source_url.startswith(prefix):
        return False
    return True


def content_groups(groups):
    """Groups that carry the question's meaning (weak verbs dropped unless
    nothing else is left)."""
    specific = [g for g in groups if not (g & WEAK_TERMS)]
    return specific or list(groups)


def coverage(groups, text_terms):
    """Share of the question's concept groups present in a passage."""
    wanted = content_groups(groups)
    if not wanted:
        return 0.0
    return sum(1 for group in wanted if group & text_terms) / len(wanted)


class RetrievedPassages(list):
    """A plain list of passage dicts (so every existing caller and JSON
    serialisation keeps working) that also carries the evidence assessment."""

    assessment = None


def search(business, query, top_k=4, filters=None, rerank=True):
    started = time.perf_counter()
    result = RetrievedPassages()
    index = get_index(business)
    q_groups = query_groups(query)
    q_terms = set().union(*q_groups) if q_groups else set()
    if not index.rows or (not q_terms and not (query or '').strip()):
        result.assessment = confidence_mod.Assessment.empty()
        return result

    bm25 = _bm25_scores(index, q_terms)
    try:
        query_vector = embed_query(query) if index.dimension else None
    except Exception:
        logger.warning('query_embedding_failed', extra={'business_id': business.pk}, exc_info=True)
        query_vector = None
    cosines = _cosines(index, query_vector)

    allowed = [i for i in range(len(index.rows)) if _passes_filters(index.rows[i], filters)]
    lexical = sorted((i for i in allowed if bm25.get(i, 0) > 0), key=lambda i: -bm25[i])[:LEXICAL_CANDIDATES]
    semantic = sorted((i for i in allowed if cosines.get(i, -1) >= SEMANTIC_CANDIDATE_FLOOR),
                      key=lambda i: -cosines[i])[:SEMANTIC_CANDIDATES]
    if not lexical and not semantic:
        result.assessment = confidence_mod.Assessment.empty()
        return result

    fused = {}
    for rank, i in enumerate(lexical):
        fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)
    for rank, i in enumerate(semantic):
        fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank + 1)

    row_terms = {i: set(index.rows[i].term_counts) for i in fused}
    lex_cov = {i: coverage(q_groups, row_terms[i]) for i in fused}
    ordered = sorted(fused, key=lambda i: (-fused[i], -lex_cov[i], -cosines.get(i, 0.0), -bm25.get(i, 0.0)))
    shortlist = ordered[:max(RERANK_SHORTLIST, top_k)]

    rerank_probs = None
    if rerank:
        rerank_probs = rerank_mod.score(query, [_passage_text(index.rows[i]) for i in shortlist])
    prob = dict(zip(shortlist, rerank_probs)) if rerank_probs is not None else {}

    passages = []
    for i in shortlist:
        row = index.rows[i]
        signals = {
            'bm25': round(bm25.get(i, 0.0), 4),
            'lexical_coverage': round(lex_cov[i], 4),
            'cosine': round(cosines[i], 4) if i in cosines else None,
            'rerank': round(prob[i], 4) if i in prob else None,
            'fused': round(fused[i], 6),
        }
        passages.append({
            'chunk_id': row.chunk_id,
            'text': row.text,
            'source_url': row.source_url,
            'heading': row.heading,
            'title': row.title,
            'source_kind': row.source_kind,
            'page_number': row.page_number,
            'trust': row.trust,
            'score': confidence_mod.passage_confidence(signals),
            'signals': signals,
            '_terms': row_terms[i],
        })
    # RRF chose the shortlist (robust to the two lists' different scales);
    # the final order is by combined evidence, so a passage both signals
    # agree on beats one that merely ranks first on a single weak signal.
    passages.sort(key=lambda p: (-(p['score'] + TRUST_ORDER_BONUS.get(p['trust'], 0.0)), -p['signals']['fused']))

    assessment = confidence_mod.assess(query, q_terms, passages, top_k=top_k, q_groups=q_groups)
    if assessment.conflict and getattr(business, 'prefer_verified_knowledge', False):
        passages, assessment = _apply_verified_precedence(query, q_terms, q_groups, passages, assessment, top_k)
    for passage in passages:
        passage.pop('_terms', None)
    final = passages[:top_k]
    if final:
        final[0]['score'] = assessment.score
    result.extend(final)
    result.assessment = assessment
    logger.info('knowledge_retrieval', extra={
        'business_id': business.pk, 'candidates_lexical': len(lexical), 'candidates_semantic': len(semantic),
        'reranked': rerank_probs is not None, 'confidence': assessment.level, 'score': assessment.score,
        'conflict': assessment.conflict, 'elapsed_ms': round((time.perf_counter() - started) * 1000, 2),
    })
    return result


def _apply_verified_precedence(query, q_terms, q_groups, passages, assessment, top_k):
    """When sources disagree and the business verified one side, answer
    from the verified side: drop unverified passages that state a value of
    the disputed kind (a price or a time), keep everything else."""
    pattern = confidence_mod.conflict_pattern(query, q_terms)
    if pattern is None or not any(p['trust'] == 'VERIFIED' for p in passages[:max(top_k, 3)]):
        return passages, assessment
    kept = [p for p in passages if p['trust'] == 'VERIFIED' or not pattern.search(p['text'])]
    if not kept:
        return passages, assessment
    revised = confidence_mod.assess(query, q_terms, kept, top_k=top_k, q_groups=q_groups)
    if revised.conflict:
        return passages, assessment
    revised.reasons.append('verified_precedence')
    return kept, revised


def _passage_text(row):
    return f"{row.heading}\n{row.text}" if row.heading else row.text
