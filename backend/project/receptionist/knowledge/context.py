"""
LLM context construction.

Given ranked passages, decide which ones the model actually sees:

* drop passages far weaker than the best one (they add noise and invite
  the model to answer from tangential text);
* drop near-duplicates (same facts repeated across pages);
* stay inside a character budget (RAG_CONTEXT_CHAR_BUDGET, ~4 chars/token),
  trimming the last passage at a sentence boundary rather than mid-word;
* label each passage with its source title, section and page so the model
  can say where a fact comes from and keep facts from different pages apart.

Works with full retrieval passages and with the plain
{'text', 'source_url', 'score'} dicts older callers/tests provide.
"""
import re

from django.conf import settings

DEFAULT_CHAR_BUDGET = 6000
RELATIVE_FLOOR = 0.6       # keep passages scoring >= 60% of the best one
DUPLICATE_JACCARD = 0.8
HISTORY_TURNS = 6
HISTORY_CHARS_PER_TURN = 600


def _word_set(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _trim(text, limit):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    boundary = max(cut.rfind(". "), cut.rfind("\n"))
    return (cut[:boundary + 1] if boundary > limit * 0.5 else cut.rsplit(" ", 1)[0]).rstrip() + " …"


TRUST_NOTES = {
    'VERIFIED': 'verified by the business',
    'OUTDATED': 'may be out of date',
    'CONFLICTING': 'conflicts with another source',
}


def _label(index, passage):
    parts = []
    title = passage.get('title') or ''
    heading = passage.get('heading') or ''
    if title:
        parts.append(title)
    if heading and heading != title:
        parts.append(heading)
    location = passage.get('source_url', '')
    if passage.get('page_number'):
        location += f", page {passage['page_number']}"
    described = " — ".join(parts)
    # Production readiness (AI and knowledge reliability): the model is told
    # which passages the business verified and which are out of date or in
    # conflict, so it can prefer the first and qualify the others
    # (chatbot._grounded_messages explains these notes).
    note = TRUST_NOTES.get(passage.get('trust') or '')
    if note:
        location = f"{location} | {note}" if location else note
    return f"[Source {index}: {described} | {location}]" if described else f"[Source {index}: {location}]"


def select_passages(passages, budget=None):
    """Return the passages to send, in ranked order, within budget."""
    budget = budget or getattr(settings, 'RAG_CONTEXT_CHAR_BUDGET', DEFAULT_CHAR_BUDGET)
    if not passages:
        return []
    best = passages[0].get('score', 0.0) or 0.0
    selected, seen_words, used = [], [], 0
    for position, passage in enumerate(passages):
        score = passage.get('score', 0.0) or 0.0
        if position and best and score < best * RELATIVE_FLOOR:
            continue
        words = _word_set(passage['text'])
        if any(_jaccard(words, other) >= DUPLICATE_JACCARD for other in seen_words):
            continue
        remaining = budget - used
        if remaining < 200 and selected:
            break
        text = _trim(passage['text'], remaining)
        selected.append({**passage, 'text': text})
        seen_words.append(words)
        used += len(text) + 80  # label overhead
    return selected


def build_context(passages, budget=None):
    """-> (context string, selected passages)."""
    selected = select_passages(passages, budget)
    blocks = [f"{_label(i, p)}\n{p['text']}" for i, p in enumerate(selected, start=1)]
    return "\n\n".join(blocks), selected


def trim_history(history):
    """Most recent turns only, each bounded, so long conversations never
    crowd the reference passages out of the model's context window."""
    if not history:
        return []
    recent = history[-HISTORY_TURNS:]
    return [{**turn, 'content': _trim(turn.get('content', ''), HISTORY_CHARS_PER_TURN)} for turn in recent]
