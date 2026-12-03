"""
Structure-aware chunking.

Replaces the old fixed 800-character packing, which cut sections in half
and glued unrelated sections together. Here a chunk never crosses a
heading boundary unless sections are tiny, and every chunk carries:

* heading - its heading path ("Services › Drain unblocking"), so a passage
  that only says "From $120, same day" still knows what it is about;
* position - order within the source, for stable display and re-index diffs;
* page_number - the PDF page it starts on;
* content_hash - for de-duplication and embedding reuse.

Long sections are split on block, then sentence, boundaries with a one-
sentence overlap so a fact at a split point is never orphaned. Small
adjacent sections are merged (keeping their sub-heading as a line) so a
page of one-line facts does not become dozens of near-empty chunks.

The embedding input (embed_text) prefixes the document title and heading
path: "contextual" embeddings measurably improve recall for short passages
whose meaning depends on their section.
"""
import re
from dataclasses import dataclass

from .extraction import PAGE_BREAK, content_hash

CHUNK_MAX_CHARS = 900
CHUNK_MIN_CHARS = 100
HEADING_SEPARATOR = " › "
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


@dataclass
class Chunk:
    text: str
    heading: str
    position: int
    page_number: int | None
    content_hash: str
    embed_text: str


@dataclass
class _Section:
    heading_path: tuple
    page: int
    blocks: list


def _parse_sections(structured_text, paged):
    sections = []
    stack = []  # [(level, text)]
    current = None
    for page_index, page in enumerate(structured_text.split(PAGE_BREAK), start=1):
        for line in page.split("\n"):
            line = line.strip()
            if not line:
                continue
            match = re.match(r"^(#{1,6})\s+(.*)$", line)
            if match:
                level, text = len(match.group(1)), match.group(2).strip()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, text))
                current = None
                continue
            if current is None:
                current = _Section(tuple(text for _, text in stack), page_index if paged else None, [])
                sections.append(current)
            current.blocks.append(line)
    return sections


def _split_long(text, max_chars):
    """Split one over-long block on sentence boundaries (hard-splitting a
    single giant sentence as a last resort)."""
    sentences = _SENTENCE_SPLIT.split(text)
    pieces = []
    for sentence in sentences:
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            pieces.append(sentence)
    return pieces


def _last_sentence(text):
    sentences = _SENTENCE_SPLIT.split(text.strip())
    last = sentences[-1] if sentences else ""
    return last if len(last) < 200 else ""


def _pack_section(section, max_chars):
    """One section -> one or more texts, each <= max_chars, split at block
    or sentence boundaries, overlapping by one sentence."""
    units = []
    for block in section.blocks:
        units.extend([block] if len(block) <= max_chars else _split_long(block, max_chars))
    texts, current = [], ""
    for unit in units:
        if current and len(current) + 1 + len(unit) > max_chars:
            texts.append(current)
            overlap = _last_sentence(current)
            current = f"{overlap}\n{unit}" if overlap and len(overlap) + 1 + len(unit) <= max_chars else unit
        else:
            current = f"{current}\n{unit}" if current else unit
    if current:
        texts.append(current)
    return texts


def _common_prefix(paths):
    prefix = []
    for parts in zip(*paths):
        if len(set(parts)) != 1:
            break
        prefix.append(parts[0])
    return tuple(prefix)


def chunk_structured_text(structured_text, title="", max_chars=CHUNK_MAX_CHARS, min_chars=CHUNK_MIN_CHARS, paged=None):
    """Structured text (see extraction.py) -> list[Chunk]. paged: whether
    page numbers are meaningful (PDFs); inferred from page breaks if None."""
    if paged is None:
        paged = PAGE_BREAK in (structured_text or "")
    sections = _parse_sections(structured_text or "", paged)

    # (heading_path, page, text) candidates, before merging small ones.
    candidates = []
    for section in sections:
        for text in _pack_section(section, max_chars):
            candidates.append([section.heading_path, section.page, text])

    # Merge a tiny section into its neighbour only when they are siblings
    # (same parent heading) or one contains the other - never across
    # unrelated topics, which would dilute both in retrieval.
    merged = []
    for path, page, text in candidates:
        if merged:
            prev_paths, prev_page, prev_text = merged[-1]
            last = prev_paths[-1]
            related = path[:-1] == last[:-1] or path[:len(last)] == last or last[:len(path)] == path
            combined_len = len(prev_text) + len(text) + len(path[-1] if path else "") + len(last[-1] if last else "") + 4
            if (related and prev_page == page and combined_len <= max_chars
                    and (len(prev_text) < min_chars or len(text) < min_chars)):
                if len(prev_paths) == 1 and last and path != last and not prev_text.startswith(last[-1]):
                    prev_text = f"{last[-1]}:\n{prev_text}"
                label = path[-1] if path and path != last else ""
                addition = f"{label}:\n{text}" if label and not text.startswith(label) else text
                merged[-1] = [prev_paths + [path], prev_page, f"{prev_text}\n{addition}"]
                continue
        merged.append([[path], page, text])

    chunks = []
    for paths, page, text in merged:
        heading_parts = _common_prefix(paths) if len(paths) > 1 else paths[0]
        heading = HEADING_SEPARATOR.join(heading_parts)[:500]
        # Drop junk (stray symbols, a lone word) - but a short answer under
        # a heading that gives it meaning ("Do you open on Sundays?" / "No.")
        # is a complete fact, typical of FAQ entries and pasted Q&A.
        word_chars = len(re.sub(r"\W", "", text))
        if word_chars < 8 and (word_chars < 2 or not heading):
            continue
        context = "\n".join(part for part in (title, heading) if part)
        chunks.append(Chunk(
            text=text,
            heading=heading,
            position=len(chunks),
            page_number=page,
            content_hash=content_hash(f"{heading}\n{text}"),
            embed_text=f"{context}\n{text}" if context else text,
        ))
    return chunks
