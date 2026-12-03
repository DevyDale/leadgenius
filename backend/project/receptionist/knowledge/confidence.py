"""
Evidence assessment: should the receptionist answer, answer cautiously,
or hand off?

None of these numbers is a probability that an answer is correct. A
cosine similarity says two texts are "about" similar things; BM25 says
they share rare words; a cross-encoder says a passage looks like it
answers the question. Each fails differently, so the score combines them,
and the thresholds were set against the behaviour the product needs
(see test_rag.py's scenario suite) rather than read as probabilities:

    HIGH      (>= 0.65)  answer from the passages
    MODERATE  (>= 0.55)  answer only what the passages state, flag the
                         uncertainty, offer a human; also used whenever
                         sources conflict
    LOW       (<  0.55)  do not answer; hand off and record a knowledge gap

These match chatbot.py's existing FAST_ANSWER / AMBIGUITY thresholds so
the tiering and every existing caller keep their meaning.
"""
import re
from dataclasses import dataclass, field

HIGH_THRESHOLD = 0.65
MODERATE_THRESHOLD = 0.55

# Cosine range mapped onto 0..1, measured for bge-small-en-v1.5 on business
# Q&A (docs/RAG_ARCHITECTURE.md, "Calibration"): unanswerable questions
# reached up to 0.56 against the closest passage, answerable ones ranged
# 0.53-0.82. Cosine therefore only adds confidence above the observed
# irrelevant ceiling, and on its own never reaches HIGH.
COSINE_FLOOR = 0.56
COSINE_CEILING = 0.80

_MONEY = re.compile(r"(?:[$£€]|\b(?:usd|ugx|kes|gbp|eur|aud|cad)\s?)\s?\d[\d,]*(?:\.\d{1,2})?|\b\d[\d,]*(?:\.\d{1,2})?\s?(?:dollars|euros|pounds|shillings)\b", re.I)
_TIME = re.compile(r"\b\d{1,2}(?::\d{2})?\s?(?:am|pm|a\.m\.|p\.m\.)|\b(?:24/7|24 hours|midnight|noon)\b", re.I)
_DAYS = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|\bweekdays?\b|\bweekends?\b", re.I)
_GENERIC_TERMS = {'price', 'hour', 'service', 'product', 'much', 'many', 'long', 'day', 'week', 'today'}


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def semantic_strength(cosine):
    if cosine is None:
        return None
    return _clamp((cosine - COSINE_FLOOR) / (COSINE_CEILING - COSINE_FLOOR))


def _blend(lexical, semantic):
    """Rewards one strong signal and more so two agreeing ones:
    both strong -> ~1.0; one perfect, other absent -> 0.58 (MODERATE:
    answer cautiously); both middling -> LOW."""
    return 0.58 * max(lexical, semantic) + 0.42 * min(lexical, semantic)


def passage_confidence(signals):
    """Evidence score for one passage from its retrieval signals."""
    lexical = signals.get('lexical_coverage') or 0.0
    semantic = semantic_strength(signals.get('cosine'))
    rerank = signals.get('rerank')
    if rerank is not None:
        # A cross-encoder is the most reliable single judge of "does this
        # passage answer this question", and a reliable veto when it does not.
        score = 0.5 * rerank + 0.5 * _blend(lexical, semantic if semantic is not None else lexical)
    elif semantic is not None:
        score = _blend(lexical, semantic)
    else:
        # Lexical-only (no embeddings available). Preserves the previous
        # overlap heuristic exactly, which the thresholds were tuned on.
        score = 0.55 + 0.4 * lexical if lexical else 0.0
    return round(_clamp(score), 4)


@dataclass
class Assessment:
    level: str
    score: float
    supporting_passages: int = 0
    conflict: bool = False
    conflict_detail: str = ''
    reasons: list = field(default_factory=list)

    @classmethod
    def empty(cls):
        return cls(level='LOW', score=0.0, reasons=['no_relevant_passages'])

    @classmethod
    def from_score(cls, score):
        """For callers that only have legacy {'score': ...} passages."""
        return cls(level=level_for(score), score=score, supporting_passages=1 if score else 0)

    def to_dict(self):
        return {
            'level': self.level, 'score': self.score, 'supporting_passages': self.supporting_passages,
            'conflict': self.conflict, 'conflict_detail': self.conflict_detail, 'reasons': self.reasons,
        }


def level_for(score):
    if score >= HIGH_THRESHOLD:
        return 'HIGH'
    if score >= MODERATE_THRESHOLD:
        return 'MODERATE'
    return 'LOW'


def _line_terms(line):
    from .retrieval import terms
    return set(terms(line))


def _values(pattern, line):
    return {re.sub(r"[\s,]", "", match.group(0).lower()).replace(".00", "") for match in pattern.finditer(line)}


def conflict_pattern(query, q_terms):
    """The value pattern a conflict for this question would be about, or None."""
    if 'price' in q_terms or '$' in (query or ''):
        return _MONEY
    if 'hour' in q_terms:
        return _TIME
    return None


def detect_conflict(query, q_terms, passages):
    """
    Do the supporting passages, from different sources, state different
    values for the same thing? Covers the two cases that matter most for a
    receptionist and that a model will otherwise silently "pick one" of:
    prices for the same item, and opening hours for the same day(s).
    Returns (bool, human-readable detail).
    """
    if 'price' in q_terms or '$' in (query or ''):
        pattern, kind = _MONEY, 'price'
    elif 'hour' in q_terms:
        pattern, kind = _TIME, 'hours'
    else:
        return False, ''
    entity = {t for t in q_terms if t not in _GENERIC_TERMS}
    # One shared entity term is enough to say two lines describe the same thing.
    by_source = {}
    for passage in passages:
        for line in re.split(r"\n|(?<=[.!?])\s+", passage['text']):
            values = _values(pattern, line)
            if not values:
                continue
            if kind == 'price':
                if not entity:
                    continue
                line_terms = _line_terms(f"{passage.get('heading', '')} {line}")
                if not entity & line_terms:
                    continue
                key = frozenset(entity & line_terms)
            else:
                key = frozenset(day[:3].lower() for day in _DAYS.findall(line)) or frozenset({'*'})
            by_source.setdefault(passage['source_url'], []).append((key, values))
    sources = list(by_source.items())
    for a in range(len(sources)):
        for b in range(a + 1, len(sources)):
            for key_a, values_a in sources[a][1]:
                for key_b, values_b in sources[b][1]:
                    if key_a & key_b and not values_a & values_b:
                        detail = (f"Different {kind} found in {sources[a][0]} "
                                  f"({', '.join(sorted(values_a))}) and {sources[b][0]} ({', '.join(sorted(values_b))}).")
                        return True, detail
    return False, ''


def assess(query, q_terms, passages, top_k=4, q_groups=None):
    """Set-level assessment over the ranked passages (each with 'score',
    'signals' and '_terms')."""
    if not passages:
        return Assessment.empty()
    top = passages[0]
    base = top['score']
    floor = max(MODERATE_THRESHOLD - 0.1, base - 0.2)
    supporting = [p for p in passages[:max(top_k, 3)] if p['score'] >= floor]
    reasons = []

    # A question spanning several facts ("compare A and B", "price and
    # hours") can be fully covered only by several passages together.
    score = base
    from .retrieval import content_groups
    wanted = content_groups(q_groups if q_groups is not None else [frozenset({t}) for t in q_terms])
    if len(supporting) > 1 and wanted:
        covered = set()
        for passage in supporting[:3]:
            covered |= {g for g in wanted if g & passage.get('_terms', set())}
        union = len(covered) / len(wanted)
        if union > (top['signals'].get('lexical_coverage') or 0):
            combined = passage_confidence({**top['signals'], 'lexical_coverage': union})
            if combined > score:
                score = combined
                reasons.append('multi_passage_coverage')

    conflict, detail = detect_conflict(query, q_terms, supporting)
    level = level_for(score)
    if conflict:
        reasons.append('conflicting_sources')
        if level == 'HIGH':
            level, score = 'MODERATE', min(score, HIGH_THRESHOLD - 0.01)
    if level == 'LOW':
        reasons.append('weak_evidence')
    return Assessment(level=level, score=round(score, 4), supporting_passages=len(supporting),
                      conflict=conflict, conflict_detail=detail, reasons=reasons)


def assess_legacy(passages):
    """Assessment for passages without retrieval signals (e.g. older code
    paths or test doubles that return plain {'text', 'source_url', 'score'})."""
    if not passages:
        return Assessment.empty()
    return Assessment.from_score(passages[0].get('score', 0.0))
