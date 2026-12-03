"""
Pluggable passage reranking.

The built-in provider is a cross-encoder run locally through fastembed,
which the project already depends on (no new package, no per-query fee,
no customer text sent to a third party). It is OFF by default: on the
business Q&A evaluation in docs/RAG_ARCHITECTURE.md the small ms-marco
model below added ~100 ms per message and wrongly vetoed correct short or
tabular passages (price lists, one-line policies). Enable it, ideally with
a stronger model, once it measurably helps:

    Xenova/ms-marco-MiniLM-L-6-v2  ~80 MB ONNX, ~20-60 ms for 12 passages on CPU

A cross-encoder reads the question and passage together, so it can tell
"we're open 24/7" from "unblocking takes a few hours", which bi-encoder
cosine similarity and BM25 both struggle with.

Configure with settings / environment:

    RAG_RERANKER_PROVIDER = "none" (default) | "cross_encoder"
    RAG_RERANKER_MODEL    = any fastembed TextCrossEncoder model, e.g.
                            "BAAI/bge-reranker-base" (more accurate, ~1 GB) or
                            "jinaai/jina-reranker-v2-base-multilingual" (non-English sites)

A hosted provider (e.g. Cohere Rerank) can be added by registering a
class with a .score(query, passages) -> list[float in 0..1] method in
PROVIDERS; nothing else changes. Any provider failure (model download,
ONNX error, timeout) returns None, retrieval keeps its fused order, and
the provider is skipped for RETRY_AFTER_SECONDS rather than failing every
message.
"""
import logging
import math
import threading
import time

from django.conf import settings

logger = logging.getLogger("receptionist.knowledge.rerank")

DEFAULT_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
RETRY_AFTER_SECONDS = 300
MAX_PASSAGE_CHARS = 1500


class CrossEncoderReranker:
    name = "cross_encoder"

    def __init__(self, model_name):
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(model_name=model_name)

    def score(self, query, passages):
        logits = list(self._model.rerank(query, [p[:MAX_PASSAGE_CHARS] for p in passages]))
        # ms-marco / bge rerankers output unbounded relevance logits;
        # a sigmoid maps them to 0..1 (still not a probability of correctness).
        return [1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, float(x))))) for x in logits]


PROVIDERS = {
    "cross_encoder": CrossEncoderReranker,
}

_lock = threading.Lock()
_instance = None
_instance_key = None
_disabled_until = 0.0


def _config():
    provider = getattr(settings, "RAG_RERANKER_PROVIDER", "none") or "none"
    model = getattr(settings, "RAG_RERANKER_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL
    return provider.lower(), model


def _get_provider():
    global _instance, _instance_key, _disabled_until
    provider, model = _config()
    if provider == "none" or provider not in PROVIDERS:
        return None
    if time.monotonic() < _disabled_until:
        return None
    key = (provider, model)
    with _lock:
        if _instance is not None and _instance_key == key:
            return _instance
        try:
            started = time.perf_counter()
            _instance = PROVIDERS[provider](model)
            _instance_key = key
            logger.info("reranker_loaded", extra={"provider": provider, "model": model,
                                                  "elapsed_ms": round((time.perf_counter() - started) * 1000)})
            return _instance
        except Exception:
            _disabled_until = time.monotonic() + RETRY_AFTER_SECONDS
            logger.warning("reranker_unavailable", extra={"provider": provider, "model": model}, exc_info=True)
            return None


def score(query, passages):
    """Relevance in 0..1 per passage, or None when reranking is off or unavailable."""
    global _disabled_until
    if not passages:
        return None
    provider = _get_provider()
    if provider is None:
        return None
    try:
        scores = provider.score(query, passages)
        if len(scores) != len(passages):
            raise ValueError("reranker returned a different number of scores")
        return scores
    except Exception:
        _disabled_until = time.monotonic() + RETRY_AFTER_SECONDS
        logger.warning("reranker_failed", extra={"provider": getattr(provider, "name", "?")}, exc_info=True)
        return None


def reset():
    """Forget the loaded provider and any failure back-off (tests, settings changes)."""
    global _instance, _instance_key, _disabled_until
    with _lock:
        _instance, _instance_key, _disabled_until = None, None, 0.0


def status():
    provider, model = _config()
    return {
        "provider": provider,
        "model": model if provider != "none" else "",
        "loaded": _instance is not None,
        "backing_off": time.monotonic() < _disabled_until,
    }
