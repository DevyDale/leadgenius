# Knowledge retrieval (RAG) architecture

How the AI receptionist turns a business's website and documents into
grounded answers. Code lives in `receptionist/knowledge/`. The public entry
points in `receptionist/services.py` are unchanged:
`crawl_and_embed_business`, `query_business_knowledge` and
`record_knowledge_gap`.

```
 website crawl ─┐                                  ┌─ BM25 (lexical) ─┐
 PDF / txt / md ├─ extraction ─ chunking ─ embed ─►│                  ├─ RRF ─ shortlist ─ [rerank] ─ confidence ─ context ─ LLM
 pasted text  ──┘  (structure)  (headings) (reuse)  └─ cosine (bge) ───┘                     (optional)   HIGH/MOD/LOW
                       │                                                                                   │
                KnowledgeSource (version, hash, status)                       LOW / conflict ─► KnowledgeGap + handoff
                KnowledgeIngestionJob (Celery, status, stats)
```

## Data model

| Model | Purpose |
|---|---|
| `KnowledgeSource` | One crawled page, uploaded document or pasted text. Holds the structured raw text, a `content_hash`, a `version` that increments on each content change, a status (PENDING/PROCESSING/INDEXED/FAILED) and its error. Website pages are unique per `(business, url)`. |
| `KnowledgeChunk` | Existing model, extended. It is now linked to its source and carries `heading`, `position`, `page_number`, `content_hash` and `updated_at`. Embeddings are still JSON lists (bge-small, 384-dim). |
| `KnowledgeIngestionJob` | One crawl, document or re-index run. Status is PENDING/PROCESSING/SUCCEEDED/PARTIAL/FAILED, with per-run stats and per-page failures. |
| `Business.knowledge_status` | Overall status: EMPTY/PENDING/PROCESSING/INDEXED/PARTIAL/FAILED, plus `knowledge_indexed_at`. |

Migration `0021` backfills existing chunks into one WEBSITE source per
normalised URL, so existing businesses keep answering without a re-crawl.

## Ingestion (`extraction.py`, `chunking.py`, `indexing.py`)

- **Structure-aware extraction.**
  - HTML: headings become markdown `#` lines. Script, nav, header, footer, form and similar boilerplate is dropped. The canonical URL, description and language are kept.
  - PDF (pypdf): text is extracted page by page, with a form-feed between pages. Broken lines are repaired. The cap is 200 pages. Encrypted PDFs and scanned (image-only) PDFs get a clear error.
  - txt / md / csv: plain-text heading heuristics are applied.
- **Boilerplate removal.** A line that repeats on ≥60% of crawled pages (when there are ≥3 pages) is stripped. This catches cookie banners, footers and repeated CTAs.
- **Chunking.** Chunks follow sections: at most 900 characters and at least 100.
  - Long sections split on paragraphs, then on sentences, with one sentence of overlap.
  - Tiny sections merge only with related sections (siblings or parent/child) on the same page, and each keeps its own sub-heading label.
  - The text that gets embedded is `title + heading + text`, so short fragments like "From $80" still carry their context.
- **Deduplication.**
  - Pages that are identical, or share the same canonical URL, are indexed once.
  - Within a business, a chunk whose `content_hash` already exists is skipped.
  - Uploading a document whose content hash matches an existing source returns 409.
- **Incremental re-indexing and versioning.**
  - An unchanged page (same hash) is skipped entirely.
  - On a changed page, only new or changed chunks are embedded. Unchanged chunks reuse their stored embedding, as long as the embedding model matches.
  - All database writes for a run happen in one short transaction, after the slow fetching and embedding. A crash therefore never leaves a business half-indexed.
- **Removed pages and failures.**
  - A page that returns 404/410 is removed together with its chunks.
  - Any other fetch error marks that page as failed but keeps its previous knowledge, and the job finishes PARTIAL.
- **Limits** (environment variables):
  - `RAG_CRAWL_MAX_PAGES` (20)
  - `RAG_MAX_CHUNKS_PER_BUSINESS` (2000)

Measured on the 6-page fixture site:

| Run | Chunks embedded |
|---|---|
| First crawl | All chunks |
| Re-crawl, unchanged site | 0 |
| Re-crawl after one price edit | 1 |

## Retrieval (`retrieval.py`)

- **Per-business in-memory index.** The index holds a BM25 term index and a NumPy embedding matrix.
  - It is cached per worker process.
  - On every query it is checked against `(count, max id, max updated_at)` for that business only, so an edit is visible on the next message.
  - It is built only from that business's rows (`business_id` filter), which is the tenant-isolation boundary.
- **Hybrid candidates.** Up to 24 BM25 hits and 24 cosine hits (cosine ≥0.5) are combined with Reciprocal Rank Fusion (k=60). The top 12 form the shortlist.
- **Query understanding.** These are cheap and deterministic, with no LLM call:
  - stop-words and light stemming;
  - synonym groups (price/cost/fee/charge…);
  - phrase rewrites ("how much" → price, "money back" → refund, "where are you" → location);
  - expansions (weekend → saturday/sunday).
  - Weak terms such as "service" or "help" count for less in coverage.
- **Filters.** `source_kinds`, `source_ids` (only this business's sources are accepted) and `url_prefix`. An empty list means "match nothing", never "no filter".
- **Final order.** Passages are ordered by passage confidence (below), not by raw RRF rank. RRF ties used to let a weak keyword hit beat an exact answer.

### Why not pgvector or FAISS (yet)

The previous code had neither. It scored the first 300 chunks of a business with Python cosine. Options evaluated:

| Option | Verdict |
|---|---|
| **pgvector** | The right long-term store: filtering and tenant isolation in SQL, ANN indexes, no warm-up. It needs the Postgres extension on every environment (including managed hosting), a migration of the JSON embeddings to `vector(384)`, and SQLite tests no longer mirror production. Deferred, not rejected. |
| **FAISS** | Adds a native dependency, plus index files to persist and keep in sync across web and worker processes, for no gain at this scale. Rejected for now. |
| **NumPy in-process (chosen)** | No new infrastructure. Exact (not approximate) search. Covers all chunks instead of the first 300. Fast at the current per-business sizes (table below). |

**Migration path.** When a business routinely exceeds ~20k chunks, or memory per worker becomes a concern:

1. Enable `CREATE EXTENSION vector`.
2. Add a `VectorField` beside `embedding`, then backfill it.
3. Replace `_cosines()` in `retrieval.py` with an `ORDER BY embedding <=> %s` query filtered by `business_id`.

BM25, fusion, confidence and context do not change.

### Latency (Docker, CPU, bge-small)

| Chunks per business | Legacy | New, query not cached | New, cached | Index build (once per change) |
|---|---|---|---|---|
| 300 | 31.5 ms | 3.3 ms | 0.6 ms | 28 ms |
| 1,500 | 33 ms (only the first 300 searched) | 19 ms | 8 ms | 183 ms |

## Reranking (`rerank.py`)

Reranking is pluggable: `RAG_RERANKER_PROVIDER` is `none` (the default) or `cross_encoder`, and the model is set with `RAG_RERANKER_MODEL`.

- **Built-in provider.** A fastembed `TextCrossEncoder`, so no new package is needed and no customer text leaves the server.
- **Failure handling.** If the model fails to download or load, or errors at runtime, the provider returns `None`, the fused order is kept, and the provider is skipped for 300 s.
- **Adding a hosted provider.** Register a class with `.score(query, passages) -> [0..1]` in `PROVIDERS`.

**Evaluation.** On the business Q&A set, `Xenova/ms-marco-MiniLM-L-6-v2`:

- added ~100 ms per message;
- scored correct short or tabular passages (price lists, one-line policies) low enough to veto them;
- improved nothing that hybrid retrieval had missed.

It is therefore off by default. Re-evaluate with `BAAI/bge-reranker-base`.

## Confidence (`confidence.py`)

The score is a decision signal, **not** a probability of correctness.

- Cosine is calibrated for bge-small on this domain:
  - Unanswerable questions reached 0.56 against their closest passage.
  - Answerable questions ranged from 0.53 to 0.82.
  - So cosine is mapped from [0.56, 0.80] to [0, 1], and on its own it can never reach HIGH.
- Passage score is `0.58·max(lex, sem) + 0.42·min(lex, sem)`.
  - With a reranker the score is `0.5·rerank + 0.5·that`.
  - With no embeddings it falls back to the legacy formula `0.55 + 0.4·lex`.
- **Multi-passage questions** ("price and hours") get a coverage boost when the union of the top passages covers more of the question than the best single passage.
- **Conflict detection.** Different prices for the same item, or different hours for the same day, coming from different sources:
  - cap the level at MODERATE;
  - tell the model to present both values and offer a human;
  - record a `KnowledgeGap` so the owner can fix the source.

| Level | Score | Behaviour |
|---|---|---|
| HIGH | ≥ 0.65 | Answer from the passages. |
| MODERATE | ≥ 0.55 | Answer only what the passages state, say it may be incomplete, offer a human. |
| LOW | < 0.55 | Do not answer. Hand off and record a `KnowledgeGap`. These are the existing `FAST_ANSWER`/`AMBIGUITY` thresholds. |

The level and reasons appear in the owner-facing `knowledge/query` API and in
logs. They are never shown in the public chat response.

## Trust, verification and conflicts (Milestone 2, `governance.py`)

- **Business information.** Owners enter structured information as `KnowledgeEntry` rows: FAQ, product, service, policy, hours, pricing, delivery, location and other information.
  - `entries.py` validates each kind against a strict schema.
  - It then renders the entry to deterministic structured text in the entry's own `ENTRY` source.
  - From there it is chunked, embedded, retrieved and checked for conflicts like any page.
- **Verification.**
  - Only an OWNER or ADMIN can set `verified_at` (`roles.py`).
  - A re-crawled page whose content changed loses its verification.
  - A member's edit to an entry also clears it; an owner's or admin's edit keeps or refreshes it.
- **Freshness.** A source counts as *possibly outdated* when it is flagged, or when it has not been verified or re-fetched within `Business.knowledge_review_days` (180 by default; 0 disables this).
- **Precedence in retrieval.**
  - Ranking: verified passages get +0.05 and outdated passages −0.05. These nudges settle near-ties without lifting irrelevant text.
  - If the answer-time conflict check fires, `prefer_verified_knowledge` is on, and a verified passage is among the top results: unverified passages stating a disputed price or time are dropped.
  - The answer is then given from the verified information, with reason `verified_precedence` and no conflict cap.
  - The trust policy and the date are part of the index cache key.
- **Conflicts.**
  - After every ingestion job and every trust change, `scan_conflicts` compares facts across the business's sources:
    - item prices, keyed by the item's words;
    - opening hours per day, with ranges, weekends, split shifts and "closed" understood.
  - When the disagreement is settled by precedence (exactly one side is fresh and verified), no conflict is opened.
  - Otherwise an OPEN `KnowledgeConflict` is created, identified by the values involved, so a dismissal holds until either value changes.
  - Conflicts whose values no longer differ close themselves (`SOURCE_CHANGED`).
  - Scaling:
    - Facts are compared through an inverted index on `(kind, key token)` instead of all pairs of sources.
    - A disagreement repeated on many pages is one conflict per subject and value pair. The lowest-id pair of sources represents it.
    - At most `MAX_OPEN_CONFLICTS` (50) are open at once. More appear as these are settled.
    - Measured: 60 sources × 121 facts took 11.5 s and produced 42,203 conflicts before this change. After it: 0.26 s and 50 conflicts.
  - The owner resolves a conflict by keeping one side (verify it, unverify the other), entering the correct value (a verified entry), or dismissing it.
- **Knowledge gaps.** An answer to an unanswered question becomes (or updates) the gap's FAQ entry. That entry is indexed through Celery and the gap is closed.

## Context construction (`context.py`)

- Passages below 0.6 × the best score are dropped, and near-duplicates (Jaccard ≥ 0.8) are removed.
- The context has a budget of 6000 characters (`RAG_CONTEXT_CHAR_BUDGET`).
- Each passage is labelled `[Source N: title — heading | url, page p]`.
- Conversation history is trimmed to 6 turns × 600 characters.
- The system prompt tells the model to answer only from the sources and never to reveal its instructions.
- The sources listed with the reply are the passages actually used.

## Background jobs (`receptionist/tasks.py`)

| Task | Purpose |
|---|---|
| `run_crawl(business_id, job_id=None)` | Website crawl. The signature is unchanged, so existing queue calls still work. |
| `index_knowledge_source(source_id, job_id)` | One uploaded document or pasted text. |
| `reindex_knowledge(business_id, job_id, force=False)` | Re-chunks every stored source without fetching. Embeddings are reused when the model matches; `force` is only available to code that calls the task directly. |

Each task moves its job through PROCESSING to SUCCEEDED, PARTIAL or FAILED, and updates `Business.knowledge_status`. The web and Flutter screens poll `knowledge/status`.

## Security

- Every knowledge endpoint goes through `BusinessViewSet.get_queryset()`, so another tenant's business returns 404.
- `source_ids` filters are intersected with the business's own sources.
- The public chat widget still resolves the business from its existing widget key. It never accepts a business id from the visitor.
- The retrieval cache is keyed by business id and validated by a per-business aggregate.
- `test_rag.IsolationTests` covers:
  - cross-tenant queries;
  - two businesses with identical text;
  - cache reuse;
  - foreign `source_ids`;
  - API 404s;
  - public chat.

## Known limitations

- Scanned (image-only) PDFs are rejected: there is no OCR.
- `.docx` files are not supported; users can paste their text instead.
- Query understanding is English-only. For other languages, embeddings still work but synonym and phrase rules do not.
- Each web and worker process holds its own index. Memory is about 1.5 KB per chunk.
- Confidence calibration was measured on small business sites with bge-small. Re-measure if the embedding model changes.
- Pages that need JavaScript to render are crawled as empty.
- Conflict detection covers prices and opening hours only. Other contradictions, such as "we deliver" against "we don't deliver", are not detected without an LLM judge (planned for M13 evaluation work).
