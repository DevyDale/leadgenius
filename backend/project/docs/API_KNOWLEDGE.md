# Knowledge API

Both `receptionist.html` and the Flutter app (`mobile/lib/services/dashboard_api.dart`) use these endpoints. Retrieval runs only on the server.

- **Base path:** `/api/receptionist/businesses/{id}/`
- **Authentication:** an owner token or session. A business outside the caller's tenant returns **404**.

## Status and jobs

### `GET knowledge/status`

```json
{
  "status": "INDEXED",                 // EMPTY | PENDING | PROCESSING | INDEXED | PARTIAL | FAILED
  "last_indexed_at": "2026-12-03T10:12:00Z",
  "latest_job": { "id": 7, "kind": "CRAWL", "status": "PARTIAL",
                  "stats": { "pages_found": 9, "pages_indexed": 2, "pages_unchanged": 6, "pages_failed": 1,
                             "chunks_embedded": 4, "embeddings_reused": 31, "elapsed_ms": 5400 },
                  "failures": [{ "url": "https://…/menu", "error": "HTTP 500" }], "error": "", "…": "…" },
  "last_successful_job": { "…": "…" },
  "job_in_progress": false,
  "crawl_in_progress": false, "crawl_error": "", "last_crawl_finished_at": "…",
  "chunk_count": 41, "source_count": 10,
  "sources_by_kind": { "WEBSITE": 8, "DOCUMENT": 1, "TEXT": 1 },
  "sources_by_status": { "INDEXED": 9, "FAILED": 1 },
  "failed_sources": [ /* KnowledgeSource */ ],
  "open_knowledge_gaps": 3,
  "retrieval": { "reranker": "none" }
}
```

### `GET knowledge/jobs`

Returns the last 20 `KnowledgeIngestionJob` objects, newest first.

A job has these fields: `id`, `kind` (CRAWL/DOCUMENT/REINDEX), `status` (PENDING/PROCESSING/SUCCEEDED/PARTIAL/FAILED), `source`, `stats`, `failures`, `error`, `created_at`, `started_at` and `finished_at`.

## Sources

A `KnowledgeSource` has these fields: `id`, `kind` (WEBSITE/DOCUMENT/TEXT), `url`, `title`, `file_name`, `mime_type`, `status`, `error`, `chunk_count`, `page_count`, `version`, `source_key`, `last_fetched_at`, `last_indexed_at`, `created_at` and `updated_at`.

| Method and path | Body | Response |
|---|---|---|
| `GET knowledge/sources` | — | `[KnowledgeSource]` |
| `POST knowledge/sources` | multipart `file` (pdf, txt, md, csv or html; max 10 MB; optional `title`), **or** JSON `{"title": "…", "text": "…"}` (title ≤300 characters, text ≤200k) | **202** `{"source": …, "job": …}`. **400** if the file is unreadable, encrypted, scanned or an unsupported type. **409** if the same content is already stored. **503** if the queue is unavailable. |
| `GET knowledge/sources/{sid}` | — | `KnowledgeSource` |
| `DELETE knowledge/sources/{sid}` | — | **204**. Its chunks are removed too. **409** while it is processing. |
| `POST knowledge/sources/{sid}/reindex` | — | **202** `KnowledgeIngestionJob`. **400** for WEBSITE sources: use `crawl` instead. |
| `POST knowledge/reindex` | — | **202** `KnowledgeIngestionJob`. Re-chunks stored text without fetching. Embeddings are reused for unchanged chunks; if the embedding model has changed, everything is re-embedded. **409** if a job is already running. **400** if nothing is stored. |
| `POST crawl` | — | **202**. Unchanged contract. It now also creates a CRAWL job. |

## Chunks

### `GET knowledge?source={sid}`

Existing endpoint. The optional `source` filter is new. Each chunk now also includes `source_id`, `heading`, `position`, `page_number` and `updated_at`.

## Test a question (owner only)

### `POST query`

```json
{ "query": "How much is a sourdough loaf?", "top_k": 3,
  "source_kinds": ["WEBSITE", "DOCUMENT"], "source_ids": [4], "url_prefix": "https://bakery.example/menu" }
```

Every key except `query` is optional. `top_k` must be between 1 and 10. Any `source_ids` that do not belong to this business are ignored.

```json
{ "query": "…",
  "results": [{ "chunk_id": 12, "text": "…", "source_url": "…", "title": "Menu", "heading": "Bread › Sourdough",
                "source_kind": "WEBSITE", "page_number": null, "score": 0.83,
                "signals": { "bm25": 4.1, "lexical_coverage": 1.0, "cosine": 0.74, "rerank": null, "fused": 0.032 } }],
  "confidence": { "level": "HIGH", "score": 0.83, "supporting_passages": 2,
                  "conflict": false, "conflict_detail": "", "reasons": [] } }
```

The public chat endpoint (`POST chat`, widget-key authenticated) is
**unchanged**. Its response contains neither the confidence data nor the retrieval signals.

## Knowledge Centre (Milestone 2)

### Permissions

| Role | Can do |
|---|---|
| Any member of the business's tenant | Read everything. Add and edit information (saved as *awaiting verification*). Answer unanswered questions. Delete their own unverified entries. |
| OWNER / ADMIN | Everything above, plus verify information, mark it outdated, resolve conflicts, delete any information, and change the trust policy. A member gets **403** (`"Only the business owner or an admin can do this."`). |

### Trust labels

These appear as `trust` on sources and entries. Each source shows the first label that applies, in this order:

1. `CONFLICTING` — in an open conflict.
2. `OUTDATED` — flagged as outdated, or older than `knowledge_review_days` without being re-confirmed or re-fetched.
3. `VERIFIED`
4. `AWAITING_VERIFICATION` — entries and pasted text.
5. `WEBSITE`
6. `DOCUMENT`

`trust_label` gives the plain-English text.

### Endpoints

| Method and path | Body | Response |
|---|---|---|
| `GET knowledge/centre` | — | `{trust: {LABEL: n}, entries_by_kind, entry_count, source_count, open_conflicts, unanswered_questions, unanswered_question_asks, needs_attention, policy: {review_days, prefer_verified}, can_curate}` |
| `GET knowledge/entries?kind=&trust=&q=` | — | `[KnowledgeEntry]` |
| `POST knowledge/entries` | `{kind, title, body, data, verify?}` | **202** `{entry, job}`. **400** `{error, fields: {field: message}}`. **409** for a duplicate (same content, or an FAQ with the same question). **503** if it could not be queued. |
| `GET knowledge/entries/{eid}` | — | `{entry, job: null}` |
| `PATCH knowledge/entries/{eid}` | any of `kind, title, body, data, verify` | **202** `{entry, job}` if the content changed; **200** `{entry, job: null}` if not. |
| `DELETE knowledge/entries/{eid}` | — | **204**. **403** unless the caller is OWNER/ADMIN or this is their own unverified entry. |
| `POST knowledge/sources/{sid}/verify` | `{verified: true\|false}` | `KnowledgeSource`. OWNER/ADMIN only. **409** if the source is not indexed yet. |
| `POST knowledge/sources/{sid}/outdated` | `{outdated: true\|false}` | `KnowledgeSource`. OWNER/ADMIN only. Marking a source outdated also removes its verification. |
| `GET knowledge/conflicts?status=OPEN\|RESOLVED\|DISMISSED\|ALL` | — | `[KnowledgeConflict]`. The default is `OPEN`. |
| `POST knowledge/conflicts/scan` | — | `{open, new, closed}` |
| `POST knowledge/conflicts/{cid}/resolve` | `{resolution: KEEP_A\|KEEP_B\|NEW_ANSWER\|DISMISSED, answer?}` | `{conflict, job}`. OWNER/ADMIN only. **400** if the conflict is already decided or `answer` is missing. |
| `POST knowledge-gaps/{gid}/answer` | `{answer, verify?}` | **202** `{gap, entry, job}`. Creates or updates the gap's FAQ entry and marks the gap resolved. Answering the same gap again updates that entry. **200** when nothing changed. |
| `PATCH /businesses/{id}/` | `{knowledge_review_days: 0–3650, prefer_verified_knowledge}` | OWNER/ADMIN only; a member gets **400** with a per-field message. |

### `KnowledgeEntry` fields

| Field | Meaning |
|---|---|
| `id` | Entry id. |
| `kind` | `FAQ`, `PRODUCT`, `SERVICE`, `POLICY`, `HOURS`, `PRICING`, `DELIVERY`, `LOCATION` or `GENERAL`. |
| `kind_label` | Plain-English name of the kind. |
| `title` | The question (FAQ) or the name. |
| `body` | The answer, description or policy text. |
| `data` | Structured fields for the kind (next table). |
| `source` | Id of the entry's own `KnowledgeSource`. |
| `status` | Indexing status of that source. |
| `error` | Indexing error, if any. |
| `trust`, `trust_label` | See "Trust labels" above. |
| `verified_at`, `verified_by_name` | Who verified it and when. |
| `created_from_gap` | The knowledge gap this answers, if any. |
| `updated_by_name` | Who last changed it. |
| `created_at`, `updated_at` | Timestamps. |

### `data` fields per kind

Unknown keys are dropped. Lengths are capped. Prices must be numbers, and a currency is required whenever a price is given.

| Kind | `data` |
|---|---|
| FAQ, POLICY, GENERAL | `{}`. The answer or text goes in `body`. |
| PRODUCT, SERVICE | `price`, `currency`, `price_note`, `availability`, plus `duration` for SERVICE |
| HOURS | `days: {mon..sun: [{open: "HH:MM", close: "HH:MM"}]}`. An empty list means *closed*; leave a day out for *not stated*. |
| PRICING | `currency`, `items: [{name, price, currency?, unit?}]` |
| DELIVERY | `areas` (list or comma-separated text), `excluded_areas`, `fee`, `currency`, `fee_note`, `time` |
| LOCATION | `address`, `city`, `phone`, `email`, `directions`, `map_url` (http/https only), `hours_note` |

### `KnowledgeConflict` fields

| Field | Meaning |
|---|---|
| `id` | Conflict id. |
| `kind` | `PRICE` or `HOURS`; `kind_label` is the plain-English name. |
| `subject` | What the sources disagree about, e.g. an item name or a day. |
| `status` | `OPEN`, `RESOLVED` or `DISMISSED`. |
| `resolution` | `KEEP_A`, `KEEP_B`, `NEW_ANSWER`, `DISMISSED` or `SOURCE_CHANGED`. |
| `source_a`, `source_b` | Each `{id, kind, title, url, file_name, verified_at}`. |
| `values_a`, `values_b` | The values each source states. |
| `excerpt_a`, `excerpt_b` | The line each value was found in. |
| `resolution_entry` | The entry created by a `NEW_ANSWER` resolution. |
| `resolved_by_name`, `resolved_at` | Who resolved it and when. |
| `last_detected_at`, `created_at` | Timestamps. |

### Additive changes to existing endpoints

- `knowledge/sources` items gain `trust`, `trust_label`, `verified_at`, `verified_by_name`, `outdated_flagged_at` and `entry_id`. Kind `ENTRY` is new; clients show those in the Knowledge Centre rather than the documents list.
- `knowledge/status` gains `open_knowledge_conflicts`.
- `knowledge-gaps` items gain `answer_entry_id`.
- Job `kind` can now be `ENTRY`.
- `knowledge/query` passages gain `trust` (`VERIFIED`, `STANDARD` or `OUTDATED`).
- `confidence.reasons` can include `verified_precedence`.
