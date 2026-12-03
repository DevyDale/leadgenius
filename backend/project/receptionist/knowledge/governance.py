"""
Knowledge Centre rules (Milestone 2): trust, verification, freshness,
conflicts between sources, and turning an owner's answer to a knowledge
gap into indexed knowledge.

Trust is decided here and enforced in retrieval.py:

* VERIFIED information (confirmed by an OWNER/ADMIN and not past the
  business's review period) outranks everything else and, while the
  business keeps `prefer_verified_knowledge` on, silently wins when it
  disagrees with unverified information.
* Possibly OUTDATED information (flagged, or older than the review period
  without being re-confirmed or re-fetched) ranks below everything else.
* Two sources of equal standing that disagree are a KnowledgeConflict the
  owner has to decide; until then the receptionist answers cautiously
  (confidence capped at MODERATE, both values given, human offered).

Conflict detection is deliberately narrow: prices of the same item and
opening hours of the same day - the two facts a receptionist most often
gets asked and a model will otherwise quietly "pick one" of. A broader
semantic contradiction check would need an LLM judge; see the Milestone 2
report's limitations.
"""
import hashlib
import logging
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from . import entries as entries_mod
from . import extraction

logger = logging.getLogger("receptionist.knowledge.governance")

MAX_FACTS_PER_SOURCE = 300
# Showing an owner hundreds of disagreements helps no one; more appear as these are settled.
MAX_OPEN_CONFLICTS = 50

# ── Verification and freshness ────────────────────────────────────────────

def touch_sources(business_id, source_ids):
    """Trust lives on the source but the retrieval cache is keyed on chunk
    changes; bumping the chunks' updated_at makes every process rebuild."""
    from ..models import KnowledgeChunk
    from . import retrieval

    KnowledgeChunk.objects.filter(business_id=business_id, source_id__in=list(source_ids)).update(
        updated_at=timezone.now())
    retrieval.invalidate(business_id)


def set_verified(source, user, verified):
    from ..models import KnowledgeSource

    now = timezone.now()
    fields = {'verified_at': now if verified else None, 'verified_by': user if verified else None}
    if verified:
        fields['outdated_flagged_at'] = None  # confirming it is current is the opposite of outdated
    KnowledgeSource.objects.filter(pk=source.pk).update(**fields)
    for key, value in fields.items():
        setattr(source, key, value)
    touch_sources(source.business_id, [source.pk])
    return source


def set_outdated(source, outdated):
    from ..models import KnowledgeSource

    fields = {'outdated_flagged_at': timezone.now() if outdated else None}
    if outdated:
        fields.update(verified_at=None, verified_by=None)
    KnowledgeSource.objects.filter(pk=source.pk).update(**fields)
    for key, value in fields.items():
        setattr(source, key, value)
    touch_sources(source.business_id, [source.pk])
    return source


def conflicting_source_ids(business):
    ids = set()
    for a, b in business.knowledge_conflicts.filter(status='OPEN').values_list('source_a_id', 'source_b_id'):
        ids.update((a, b))
    return ids


def trust_summary(business):
    """Counts per trust label for dashboards ("3 items need attention")."""
    conflicting = conflicting_source_ids(business)
    now = timezone.now()
    counts = {key: 0 for key, _ in business.knowledge_sources.model.TRUST_CHOICES}
    for source in business.knowledge_sources.select_related('business').only(
            'id', 'kind', 'verified_at', 'outdated_flagged_at', 'last_fetched_at', 'last_indexed_at', 'updated_at',
            'business__knowledge_review_days'):
        counts[source.trust(conflicting, now=now)] += 1
    return counts


# ── Fact extraction for conflict detection ───────────────────────────────

_MONEY = re.compile(
    r"(?:(?:[$£€]|\b(?:usd|ugx|kes|tzs|rwf|gbp|eur|aud|cad|ngn|zar|ush|shs?)\.?)\s?(\d[\d,]*(?:\.\d{1,2})?)"
    r"|\b(\d[\d,]*(?:\.\d{1,2})?)\s?(?:/=|/-|(?:dollars|euros|pounds|shillings|ugx|usd|kes)\b))", re.I)
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s?(am|pm|a\.m\.|p\.m\.)", re.I)
_CLOCK24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_DAY = r"(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|sday|nesday|rsday|urday)?"
_DAY_RANGE = re.compile(rf"\b{_DAY}\s*(?:-|–|—|to|through|thru|until)\s*{_DAY}\b", re.I)
_DAY_SINGLE = re.compile(rf"\b{_DAY}\b", re.I)
_DAY_INDEX = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}
_DAY_KEYS = list(entries_mod.DAYS)
_GENERIC_PRICE_WORDS = {'price', 'cost', 'fee', 'from', 'only', 'just', 'per', 'each', 'start', 'starting',
                        'rate', 'charge', 'total', 'plus', 'vat', 'incl', 'including', 'about', 'around', 'approx'}


def _amount(text):
    try:
        value = Decimal(text.replace(',', ''))
    except InvalidOperation:
        return None
    return format(value.normalize(), 'f')


def _minutes(hour, minute, meridiem):
    hour, minute = int(hour), int(minute or 0)
    meridiem = (meridiem or '').lower().replace('.', '')
    if meridiem == 'pm' and hour != 12:
        hour += 12
    if meridiem == 'am' and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}"


def _times(line):
    """One canonical value per statement ("08:00-18:00", "closed", "24h"),
    so "8am-6pm" and "9am-6pm" differ even though they share a closing time."""
    found = [_minutes(h, m, mer) for h, m, mer in _CLOCK.findall(line)]
    if not found:
        found = [f"{int(h):02d}:{m}" for h, m in _CLOCK24.findall(line)]
    lowered = line.lower()
    if re.search(r"\bclosed\b", lowered) and not found:
        return frozenset({'closed'})
    if re.search(r"\b(24/7|24 hours|open all day)\b", lowered):
        return frozenset({'24h'})
    return frozenset({'-'.join(found)}) if found else frozenset()


def _days(text):
    lowered = text.lower()
    days = set()
    for start, end in _DAY_RANGE.findall(lowered):
        a, b = _DAY_INDEX[start[:3]], _DAY_INDEX[end[:3]]
        span = range(a, b + 1) if a <= b else list(range(a, 7)) + list(range(0, b + 1))
        days.update(_DAY_KEYS[i] for i in span)
    rest = _DAY_RANGE.sub(' ', lowered)
    if re.search(r"\bweekdays?\b", rest):
        days.update(_DAY_KEYS[:5])
    if re.search(r"\bweekends?\b", rest):
        days.update(('sat', 'sun'))
    if re.search(r"\b(daily|every day|7 days)\b", rest):
        days.update(_DAY_KEYS)
    days.update(match[:3] for match in _DAY_SINGLE.findall(rest))
    return days


_SEGMENT = re.compile(r"[;,]|\band\b|\s&\s", re.I)


def _hours_facts(line):
    """{day: times} for one line. "Mon-Fri 8am-6pm, Sat 9am-1pm" gives each
    day its own times; "Saturday and Sunday: 10am-4pm" carries the days
    named without times forward to the next times stated."""
    found, pending, last = {}, set(), set()
    for segment in _SEGMENT.split(line):
        days, times = _days(segment), _times(segment)
        if days and not times:
            pending |= days
        elif times and (days or pending):
            last = days | pending
            for day in last:
                found[day] = times
            pending = set()
        elif times and last:  # a second period for the same day(s): "9am-12pm, 2pm-5pm"
            for day in last:
                found[day] = frozenset({','.join(sorted(found[day] | times))})
    return found


def _item_key(text):
    from .retrieval import terms

    key = [t for t in terms(text) if t not in _GENERIC_PRICE_WORDS and not t.isdigit()]
    return tuple(sorted(set(key)))[:8]


def extract_facts(raw_text):
    """[(kind, key, label, values, excerpt)] from structured text."""
    facts = []
    heading = ''
    for raw_line in (raw_text or '').replace(extraction.PAGE_BREAK, '\n').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith('#'):
            heading = line.lstrip('#').strip()
            continue
        excerpt = line[:240]
        # Hours: day(s) with times or "closed", per segment of the line.
        for day, times in _hours_facts(line).items():
            facts.append(('HOURS', (day,), entries_mod.DAY_NAMES[day], times, excerpt))
        # Prices: text before the first price names the item; fall back to the heading.
        matches = list(_MONEY.finditer(line))
        if matches:
            values = frozenset(filter(None, (_amount(m.group(1) or m.group(2)) for m in matches)))
            label = re.sub(r"[\s:.\-–—|]+$", '', line[:matches[0].start()]).strip()
            key = _item_key(label)
            if not key:
                label, key = heading, _item_key(heading)
            if key and values:
                facts.append(('PRICE', key, label[:200] or heading[:200], values, excerpt))
        if len(facts) >= MAX_FACTS_PER_SOURCE:
            break
    return facts


def _keys_match(kind, key_a, key_b):
    if kind == 'HOURS':
        return key_a == key_b
    if key_a == key_b:
        return True
    smaller, larger = sorted((set(key_a), set(key_b)), key=len)
    return len(smaller) >= 2 and smaller <= larger


def _fingerprint(business_id, kind, key, source_a, source_b, values_a, values_b):
    raw = f"{business_id}|{kind}|{'+'.join(key)}|{source_a}|{source_b}|{','.join(sorted(values_a))}|{','.join(sorted(values_b))}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _needs_decision(business, a, b, now):
    """Precedence settles it when exactly one side is fresh verified information."""
    if not business.prefer_verified_knowledge:
        return True
    a_verified = a.base_trust() == 'VERIFIED' and not a.is_outdated(now=now)
    b_verified = b.base_trust() == 'VERIFIED' and not b.is_outdated(now=now)
    return a_verified == b_verified


def scan_conflicts(business):
    """Detect current conflicts across the business's indexed sources,
    open new ones, keep decided ones decided, and close open ones that no
    longer exist. Returns {'open': n, 'new': n, 'closed': n}."""
    from ..models import KnowledgeConflict

    now = timezone.now()
    sources = list(business.knowledge_sources.filter(status='INDEXED').exclude(raw_text='')
                   .select_related('business').order_by('id'))
    by_id = {s.pk: s for s in sources}
    # Flatten facts and index them by (kind, token). A matching pair always
    # shares the smaller key's first token, so looking up each fact's own
    # first token finds every pair from its smaller side - no all-pairs loop.
    flat = []
    index = {}
    for s in sources:
        for kind, key, label, values, excerpt in extract_facts(s.raw_text):
            n = len(flat)
            flat.append((s, kind, key, label, values, excerpt))
            for token in set(key):
                index.setdefault((kind, token), []).append(n)
    detected = {}
    seen_pairs = set()
    for i, (a, kind, key_a, label_a, values_a, excerpt_a) in enumerate(flat):
        for j in index.get((kind, key_a[0]), ()):
            if j == i:
                continue
            b, _, key_b, label_b, values_b, excerpt_b = flat[j]
            if a.pk == b.pk or values_a & values_b or not _keys_match(kind, key_a, key_b):
                continue
            first, second = (i, j) if (a.pk, i) < (b.pk, j) else (j, i)
            if (first, second) in seen_pairs:
                continue
            seen_pairs.add((first, second))
            sa, _, ka, la, va, ea = flat[first]
            sb, _, kb, lb, vb, eb = flat[second]
            if not _needs_decision(business, sa, sb, now):
                continue
            key = ka if len(ka) <= len(kb) else kb
            # One conflict per subject and pair of disagreeing values, however
            # many pages repeat them: sources are ordered, so the first pair
            # seen (lowest ids) represents the disagreement.
            subject_key = (kind, key, tuple(sorted(va)), tuple(sorted(vb)))
            if subject_key in detected:
                continue
            detected[subject_key] = dict(
                kind=kind, subject=(la if len(la) <= len(lb) else lb)[:200] or ' '.join(key),
                source_a=sa, source_b=sb, values_a=sorted(va), values_b=sorted(vb),
                excerpt_a=ea[:500], excerpt_b=eb[:500])
    detected = {_fingerprint(business.pk, f['kind'], k[1], f['source_a'].pk, f['source_b'].pk,
                             f['values_a'], f['values_b']): f
                for k, f in sorted(detected.items(), key=lambda kv: (kv[1]['source_a'].pk, kv[1]['source_b'].pk, kv[0]))}
    created = closed = 0
    with transaction.atomic():
        existing = {c.fingerprint: c for c in KnowledgeConflict.objects.select_for_update().filter(business=business)}
        open_now = sum(1 for f, c in existing.items() if c.status == 'OPEN' and f in detected)
        for fingerprint, fields in detected.items():
            conflict = existing.get(fingerprint)
            if conflict is None:
                if open_now >= MAX_OPEN_CONFLICTS:
                    continue  # the owner works through these first; the rest surface later
                open_now += 1
                KnowledgeConflict.objects.create(business=business, fingerprint=fingerprint, last_detected_at=now, **fields)
                created += 1
            elif conflict.status == 'OPEN':
                KnowledgeConflict.objects.filter(pk=conflict.pk).update(last_detected_at=now)
        stale = [c.pk for f, c in existing.items() if c.status == 'OPEN' and f not in detected]
        if stale:
            closed = KnowledgeConflict.objects.filter(pk__in=stale).update(
                status='RESOLVED', resolution='SOURCE_CHANGED', resolved_at=now)
    open_count = KnowledgeConflict.objects.filter(business=business, status='OPEN').count()
    if created or closed:
        logger.info('knowledge_conflicts_scanned', extra={'business_id': business.pk, 'open': open_count,
                                                          'new': created, 'closed': closed,
                                                          'sources': len(by_id)})
    return {'open': open_count, 'new': created, 'closed': closed}


def safe_scan(business):
    """Conflict scanning must never fail an ingestion job or a request."""
    try:
        return scan_conflicts(business)
    except Exception:
        logger.exception('Conflict scan failed for business %s', business.pk)
        return None


# ── Entries (structured business information) ────────────────────────────

class DuplicateKnowledge(Exception):
    def __init__(self, existing):
        super().__init__('This information is already in your knowledge base.')
        self.existing = existing


def _normal_question(text):
    return ' '.join(re.sub(r"[^\w\s]", ' ', (text or '').lower()).split())


def save_entry(business, user, kind, title, body, data, entry=None, verify=None, gap=None, curator=False):
    """
    Create or update a KnowledgeEntry and its KnowledgeSource. Returns
    (entry, content_changed). The caller queues indexing when content
    changed. Verification rules:

    * verify=True  - mark verified (curators only; ignored otherwise)
    * verify=False - mark unverified
    * verify=None  - a curator's edit keeps the current state; anyone
                     else's change to the content needs re-verification
    """
    from ..models import KnowledgeEntry, KnowledgeSource

    title, body, data = entries_mod.validate(kind, title, body, data)
    text = entries_mod.render(kind, title, body, data, business_name=business.name)
    digest = extraction.content_hash(text)
    now = timezone.now()

    others = business.knowledge_sources.filter(content_hash=digest).exclude(status='FAILED')
    if entry is not None:
        others = others.exclude(pk=entry.source_id)
    duplicate = others.first()
    if duplicate is not None:
        raise DuplicateKnowledge(duplicate)
    if entry is None and kind == 'FAQ':
        same_question = next((e for e in business.knowledge_entries.filter(kind='FAQ')
                              if _normal_question(e.title) == _normal_question(title)), None)
        if same_question is not None:
            raise DuplicateKnowledge(same_question.source)

    with transaction.atomic():
        if entry is None:
            source = KnowledgeSource.objects.create(
                business=business, kind='ENTRY', title=title[:300], raw_text=text, status='PENDING',
                content_hash=digest, version=1, metadata={'entry_kind': kind})
            entry = KnowledgeEntry.objects.create(
                business=business, source=source, kind=kind, title=title, body=body, data=data,
                created_from_gap=gap, created_by=user, updated_by=user)
            changed = True
        else:
            entry = KnowledgeEntry.objects.select_for_update().get(pk=entry.pk)
            source = KnowledgeSource.objects.select_for_update().get(pk=entry.source_id)
            changed = source.raw_text != text
            entry.kind, entry.title, entry.body, entry.data, entry.updated_by = kind, title, body, data, user
            if gap is not None and entry.created_from_gap_id is None:
                entry.created_from_gap = gap
            entry.save()
            source.title = title[:300]
            source.metadata = {**(source.metadata or {}), 'entry_kind': kind}
            if changed:
                source.raw_text = text
                source.content_hash = digest
                source.version = (source.version or 0) + 1
                source.status = 'PENDING'
                source.error = ''
            source.save()

        if verify is True and curator:
            source.verified_at, source.verified_by, source.outdated_flagged_at = now, user, None
        elif verify is False:
            source.verified_at, source.verified_by = None, None
        elif changed and not curator:
            source.verified_at, source.verified_by = None, None
        elif changed and curator and source.verified_at:
            source.verified_at, source.verified_by = now, user  # the curator's edit re-confirms it
        source.save(update_fields=['verified_at', 'verified_by', 'outdated_flagged_at', 'updated_at'])
    if not changed:
        touch_sources(business.pk, [source.pk])
    entry.source = source
    return entry, changed


def answer_gap(gap, user, answer, verify=None, curator=False):
    """An owner's answer to a question the receptionist could not answer
    becomes an FAQ entry (updating the one already made from this gap, or
    an FAQ with the same question, rather than adding a duplicate) and the
    gap is marked resolved."""
    business = gap.business
    entry = (gap.entries.order_by('id').first()
             or next((e for e in business.knowledge_entries.filter(kind='FAQ')
                      if _normal_question(e.title) == _normal_question(gap.representative_question)), None))
    try:
        entry, changed = save_entry(business, user, 'FAQ', gap.representative_question, answer, {},
                                    entry=entry, verify=verify, gap=gap, curator=curator)
    except DuplicateKnowledge as exc:
        # Exactly this question and answer already exist: nothing to add,
        # the gap is answered by that existing entry.
        existing = getattr(exc.existing, 'entry', None)
        if existing is None:
            raise
        entry, changed = existing, False
    gap.resolved_at = timezone.now()
    gap.save(update_fields=['resolved_at'])
    return entry, changed


def resolve_conflict(conflict, user, resolution, answer=''):
    """Apply an owner's decision. Raises ValueError for an invalid one."""
    from ..models import KnowledgeConflict

    if conflict.status != 'OPEN':
        raise ValueError('This conflict has already been dealt with.')
    business = conflict.business
    entry = None
    if resolution in ('KEEP_A', 'KEEP_B'):
        keep, drop = ((conflict.source_a, conflict.source_b) if resolution == 'KEEP_A'
                      else (conflict.source_b, conflict.source_a))
        set_verified(keep, user, True)
        if drop.verified_at:
            set_verified(drop, user, False)
    elif resolution == 'NEW_ANSWER':
        answer = (answer or '').strip()
        if not answer:
            raise ValueError('Write the correct information.')
        label = 'opening hours' if conflict.kind == 'HOURS' else 'price'
        title = f"{conflict.subject} {label}".strip()[:300]
        existing = business.knowledge_entries.filter(kind='GENERAL', title=title).first()
        entry, _ = save_entry(business, user, 'GENERAL', title, answer, {}, entry=existing, verify=True, curator=True)
    elif resolution != 'DISMISSED':
        raise ValueError('Choose which information is correct, enter the correct information, or dismiss.')
    KnowledgeConflict.objects.filter(pk=conflict.pk).update(
        status='DISMISSED' if resolution == 'DISMISSED' else 'RESOLVED', resolution=resolution,
        resolution_entry=entry, resolved_by=user, resolved_at=timezone.now())
    conflict.refresh_from_db()
    return conflict, entry
