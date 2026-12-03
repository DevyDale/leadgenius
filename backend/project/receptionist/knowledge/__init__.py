"""
LeadGenius knowledge engine (Advanced RAG, milestone 1).

    extraction  - HTML/PDF/text -> normalised, structure-preserving text + metadata
    chunking    - heading-aware chunks that keep section context and page numbers
    indexing    - incremental ingestion: crawl, documents, re-index, job status
    retrieval   - per-business hybrid index (BM25 + dense vectors, RRF fusion)
    rerank      - pluggable cross-encoder reranking with graceful fallback
    confidence  - evidence assessment (HIGH / MODERATE / LOW) + conflict detection
    context     - token-budgeted, de-duplicated, source-labelled LLM context

receptionist.services remains the public entry point that views, tasks and
chatbot.py call; it delegates here. Everything in this package is scoped to
one Business at a time: no function accepts a bare id from a request.
See docs/RAG_ARCHITECTURE.md for design decisions.
"""
