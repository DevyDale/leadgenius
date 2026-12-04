"""
Structured intent detection for customer messages (Phase 3,
docs/AGENT_INTELLIGENCE.md §3).

Deterministic first: rules with a confidence per intent, typo tolerance,
negation handling and short-reply context, with no AI call. A model is
consulted only when the rules find nothing specific in a longer message,
and only if settings.AI_INTENT_MODEL_FALLBACK is on (off by default: the
chat path stays one model call). Model-derived intents are capped below
ACTION_THRESHOLD, so they can route a conversation but never trigger an
automatic action.

Mentioning a product is not purchase intent: "how much is X" is a pricing
question the receptionist answers; buying needs a buying signal.
"""
import difflib
import json
import re
from dataclasses import dataclass, field

ROUTE_THRESHOLD = 0.65     # may change which agent answers
ACTION_THRESHOLD = 0.8     # may trigger an automatic step (e.g. escalation)
MODEL_CONFIDENCE_CAP = 0.75

# Highest priority first: when several intents are present, the first one
# found in this order is the primary.
LABELS = (
    'human_request', 'complaint', 'support_request', 'cancellation', 'reservation_change', 'quote_request',
    'purchase_intent', 'reservation_request', 'follow_up_request', 'service_request', 'comparison',
    'pricing_question', 'product_question', 'contact_details', 'information', 'affirmation', 'negation',
    'greeting', 'thanks',
)
LABEL_TEXT = {
    'human_request': 'asked to speak to a person', 'complaint': 'is unhappy about something',
    'support_request': 'needs help with a problem', 'cancellation': 'wants to cancel',
    'reservation_change': 'wants to change a booking', 'quote_request': 'asked for a quote',
    'purchase_intent': 'wants to buy', 'reservation_request': 'wants to book',
    'follow_up_request': 'asked to be contacted', 'service_request': 'needs a service',
    'comparison': 'is comparing options', 'pricing_question': 'asked about prices',
    'product_question': 'asked about a product or service', 'contact_details': 'gave contact details',
    'information': 'asked a question', 'affirmation': 'agreed', 'negation': 'declined',
    'greeting': 'said hello', 'thanks': 'said thanks',
}
# Labels that move the conversation to another agent (orchestrator.py).
PROBLEM_LABELS = ('complaint', 'support_request')
SALES_LABELS = ('purchase_intent', 'quote_request', 'service_request')

_CONTRACTIONS = (
    (r"\bdon'?t\b", 'do not'), (r"\bdoesn'?t\b", 'does not'), (r"\bdidn'?t\b", 'did not'),
    (r"\bcan'?t\b", 'can not'), (r"\bcannot\b", 'can not'), (r"\bwon'?t\b", 'will not'),
    (r"\bisn'?t\b", 'is not'), (r"\bwasn'?t\b", 'was not'), (r"\baren'?t\b", 'are not'),
    (r"\bweren'?t\b", 'were not'), (r"\bi'?m\b", 'i am'), (r"\bi'?d\b", 'i would'), (r"\bi'?ll\b", 'i will'),
    (r"\bwe'?d\b", 'we would'), (r"\bit'?s\b", 'it is'), (r"\bthat'?s\b", 'that is'), (r"\bnope\b", 'no'),
)

# Words worth correcting when misspelt (long enough that a near match is
# meaningful). Typos of these become the word before the rules run.
VOCABULARY = (
    'refund', 'complaint', 'complain', 'reservation', 'reserve', 'booking', 'cancel', 'cancellation', 'appointment',
    'quote', 'quotation', 'purchase', 'price', 'prices', 'pricing', 'catering', 'delivery', 'deliver', 'delivered',
    'order', 'ordered', 'broken', 'damaged', 'missing', 'manager', 'human', 'person', 'someone', 'schedule',
    'reschedule', 'available', 'availability', 'compare', 'difference', 'subscribe', 'wholesale', 'terrible',
    'disappointed', 'horrible', 'awful', 'overcharged', 'charged', 'invoice', 'warranty', 'replacement', 'wedding',
    'birthday', 'corporate', 'interested', 'buying', 'estimate', 'package', 'packages', 'callback', 'tomorrow',
    'waiting', 'arrived', 'working', 'problem', 'issue', 'unhappy', 'speak', 'table', 'tables', 'people', 'guests',
    'recommend', 'which', 'better', 'cheaper', 'expensive', 'representative', 'receptionist', 'apartment', 'house',
    'property', 'bedroom', 'bedrooms', 'rental', 'service', 'services', 'install', 'repair',
)
_COMMON = frozenset((
    'about', 'after', 'again', 'also', 'always', 'another', 'because', 'before', 'being', 'could', 'every', 'first',
    'friday', 'monday', 'saturday', 'sunday', 'thursday', 'tuesday', 'wednesday', 'great', 'hello', 'their',
    'there', 'these', 'thing', 'think', 'those', 'today', 'tonight', 'under', 'until', 'would', 'should', 'please',
    'thanks', 'thank', 'where', 'while', 'your', 'yours', 'other', 'still', 'never', 'maybe', 'later', 'night',
    'morning', 'evening', 'afternoon', 'menu', 'family', 'office', 'party', 'event', 'right', 'really', 'cold',
    'late', 'what', 'when', 'have', 'with', 'from', 'want', 'need', 'like', 'some', 'many', 'much', 'more',
    # Real words close to a trigger word: never "correct" them.
    'compliment', 'compliments', 'complimentary', 'complete', 'completed', 'happy', 'looking', 'cooking',
    'booked', 'bookings', 'quiet', 'quite', 'prize', 'prized', 'pricey', 'ordinary', 'orders', 'person',
    'personal', 'proper', 'property', 'reverse', 'reserved', 'deliver', 'delicious', 'issues', 'cancer',
))
_NEGATORS = re.compile(r'\b(not|no|never|without|no longer|neither|nor|rather not|instead of)\b')

R = lambda pattern: re.compile(pattern, re.I)  # noqa: E731
RULES = {
    'human_request': (0.95, R(
        r'\b(talk|speak|chat|connect me|put me through)\b[^.?!]{0,20}\b(to|with)\b[^.?!]{0,12}\b(a |an |the |your |real |actual )?'
        r'(human|person|someone|somebody|manager|staff|representative|agent|owner|team member)\b|'
        r'\breal person\b|\bhuman agent\b|\b(are you|is this) (a )?(bot|robot|real|human)\b')),
    'complaint': (0.85, R(
        r"\bcomplain|\brefund|\bwrong (order|item|dish|food|size|colou?r)\b|"
        r"\b(was|were|came|arrived)\b(?:(?!\b(?:not|never)\b)[^.?!]){0,30}\b(late|cold|stale|burnt|raw|spoil(ed|t))\b|"
        r"\b(an?|\d+) (hour|hours|minutes?) late\b|still waiting|never (arrived|came|showed|turned up)|"
        r"damaged|undercooked|\bcold food\b|\brude\b|disappointed|\b(not|was not|is not) happy\b|unhappy|"
        r"terrible|awful|horrible|bad experience|food poisoning|got sick|overcharged|charged twice|"
        r"\b(the )?food was cold\b|not acceptable|unacceptable")),
    'support_request': (0.75, R(
        r"\bproblem\b|\bissue\b|broken|not working|does not work|stopped working|\bmissing\b|faulty|"
        r"\bhelp (me )?with (my|an?|the) (order|booking|account|delivery|payment|bill)\b|where is my (order|delivery)|"
        r"\bcan not (log ?in|sign in|pay|access)\b|\berror\b")),
    'cancellation': (0.85, R(
        r"\bcancel(l?ed|l?ing|lation)?\b|\bcall (it )?off\b|\bno longer (need|want|coming)\b")),
    'reservation_change': (0.8, R(
        r"\b(change|move|reschedule|modify|amend|update|push back|bring forward|postpone)\b[^.?!]{0,25}"
        r"\b(booking|reservation|table|appointment|time|date|day)\b|\breschedule\b|"
        r"\b(make it|move it to|change it to)\b[^.?!]{0,15}\b(\d{1,2}(:\d\d)?\s?(am|pm)?|tomorrow|monday|tuesday|"
        r"wednesday|thursday|friday|saturday|sunday)\b")),
    'quote_request': (0.85, R(
        r"\bquot(e|es|ation)\b|\b(send|give|get)\b[^.?!]{0,15}\b(estimate|price list|proposal)\b|"
        r"\bprice for \d+\b|\bhow much (would|will) it (cost|be) (for|to)\b")),
    'purchase_intent': (0.8, R(
        r"\b(buy|purchase|sign up|subscribe|place an order|interested in buying|ready to (buy|order|book))\b|"
        r"\b(want|like|would like|need|looking) to (order|buy|get|purchase|hire)\b|"
        r"\b(bulk|wholesale|catering)\b|\bcost (us|me)\b|"
        r"\b(order|ordering)\b[^.?!]{0,60}\b(for|of) (\d+|twenty|thirty|forty|fifty|a hundred) "
        r"(people|guests|persons|pax)\b|\b(office|corporate|company|birthday|wedding) (party|event|function|lunch)\b")),
    'reservation_request': (0.8, R(
        r"\b(book|reserve)\b[^.?!]{0,20}\b(table|room|appointment|slot|session|seat|a time)\b|"
        r"\btable for (\d+|two|three|four|five|six|seven|eight|ten)\b|\b(make|have) a (reservation|booking)\b|"
        r"\bbook (an? )?appointment\b|\bcan i book\b|\bdo you have (a table|availability|any (slots|tables))\b")),
    'follow_up_request': (0.85, R(
        r"\b(call|ring|phone|email|text|contact) me\b|\bcall ?back\b|\bget back to me\b|\breach (out to )?me\b|"
        r"\bgive (me|us) a (call|ring)\b")),
    'service_request': (0.7, R(
        r"\bi (need|am looking for|would like) (a|an|someone to|some(one)? who)\b|"
        r"\bcan (you|someone) (fix|install|repair|deliver|clean|come)\b|\blooking for (a|an)\b")),
    'comparison': (0.7, R(
        r"\bdifference between\b|\bcompare\b|\b(which|what) (one )?is (better|cheaper|best)\b|\bvs\.?\b|"
        r"\bversus\b|\bor\b[^.?!]{0,30}\bwhich\b")),
    'pricing_question': (0.7, R(
        r"\bhow much\b|\bprices?\b|\bpricing\b|\bcost(s)?\b|\brates?\b|\bfees?\b|\bcharge for\b")),
    'product_question': (0.6, R(
        r"\bdo you (have|sell|offer|stock|serve|make|do)\b|\bis (the |your )?\w+ available\b|"
        r"\bwhat (kind|kinds|types?|sizes?) of\b|\bdo you deliver\b")),
}
_EMAIL = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+(\.[\w-]+)+")
_AFFIRM = re.compile(r'^(yes|yeah|yep|yup|sure|ok|okay|alright|sounds good|please|yes please|correct|that is right|'
                     r'perfect|great|fine)\b', re.I)
_DECLINE = re.compile(r'^(no|not now|no thanks|no thank you|maybe later|not really)\b', re.I)
_GREETING = re.compile(r'^(hi|hello|hey|good (morning|afternoon|evening)|hiya|howdy)\b', re.I)
_THANKS = re.compile(r'^(thanks|thank you|cheers|much appreciated)\b', re.I)
_QUESTION_START = re.compile(r'^(what|how|when|where|why|who|which|can|could|do|does|is|are|will|would|should)\b', re.I)
_SHORT_DETAIL = re.compile(r'^\s*(\d+|for \d+|\d+ (people|guests|pax|persons)|(mon|tue|wed|thu|fri|sat|sun)\w*|'
                           r'tomorrow|tonight|next \w+|\d{1,2}(:\d\d)?\s?(am|pm)|around \S+)\b', re.I)


@dataclass
class Intent:
    label: str
    confidence: float
    evidence: str = ''
    negated: bool = False

    def as_dict(self):
        return {'label': self.label, 'confidence': round(self.confidence, 2), 'evidence': self.evidence[:60],
                'negated': self.negated}


@dataclass
class IntentResult:
    intents: list = field(default_factory=list)   # present, not negated, best first
    negated: list = field(default_factory=list)   # mentioned but negated ("I don't want to buy")
    source: str = 'rules'                          # rules | context | model
    text: str = ''

    @property
    def primary(self):
        return self.intents[0] if self.intents else None

    @property
    def label(self):
        return self.primary.label if self.primary else ''

    @property
    def confidence(self):
        return self.primary.confidence if self.primary else 0.0

    def has(self, label, threshold=ROUTE_THRESHOLD):
        return any(i.label == label and i.confidence >= threshold for i in self.intents)

    def any_of(self, labels, threshold=ROUTE_THRESHOLD):
        return next((i for i in self.intents if i.label in labels and i.confidence >= threshold), None)

    def as_list(self):
        return [i.as_dict() for i in self.intents] + [i.as_dict() for i in self.negated]


def normalise(text):
    t = (text or '').lower().replace('’', "'").replace('‘', "'")
    for pattern, repl in _CONTRACTIONS:
        t = re.sub(pattern, repl, t)
    return re.sub(r'\s+', ' ', t).strip()


def _one_swap(a, b):
    """b is a with two neighbouring letters swapped."""
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def correct_typos(text):
    """Replace near-misses of trigger words ("refnd", "resevation", "cancle")."""
    def fix(match):
        word = match.group(0)
        if len(word) < 5 or word in VOCABULARY or word in _COMMON:
            return word
        # Same first letter and similar length: "refnd" -> refund, but never
        # "happy" -> unhappy or "looking" -> booking.
        candidates = [v for v in VOCABULARY if v[0] == word[0] and abs(len(v) - len(word)) <= 2]
        swapped = next((v for v in candidates if len(v) == len(word) and _one_swap(word, v)), None)
        if swapped:
            return swapped              # "tabel" -> table
        close = difflib.get_close_matches(word, candidates, n=1, cutoff=0.82)
        return close[0] if close else word
    return re.sub(r'[a-z]+', fix, text)


def _negated(text, start, match_text):
    if _NEGATORS.search(match_text):
        return False                    # "not working", "never arrived": the negation IS the signal
    window = ' '.join(text[:start].split()[-4:])
    clause = re.split(r'[.,;!?]| but ', window)[-1]
    return bool(_NEGATORS.search(clause))


def _rules(text, extra_rules=None):
    found, negated = {}, {}
    rules = dict(RULES)
    for label, pattern in (extra_rules or {}).items():
        if label in rules and pattern:
            confidence, base = rules[label]
            rules[label] = (confidence, re.compile(f'(?:{base.pattern})|(?:{pattern})', re.I))
    for label, (confidence, pattern) in rules.items():
        for m in pattern.finditer(text):
            target = negated if _negated(text, m.start(), m.group(0)) else found
            if label not in target:
                target[label] = Intent(label, confidence, m.group(0), negated=target is negated)
    for label in list(negated):
        if label in found:
            del negated[label]          # also stated positively elsewhere
    return found, negated


def _order(intents):
    return sorted(intents, key=lambda i: (LABELS.index(i.label), -i.confidence))


def classify(message, history=None, extra_rules=None):
    """IntentResult for a customer message. `history` is the conversation
    so far ([{'role': 'user'|'assistant', 'content'}], oldest first), used
    only to interpret short replies. `extra_rules` are an industry's own
    patterns per label (agents/industries.py)."""
    raw = (message or '').strip()
    text = correct_typos(normalise(raw))
    found, negated = _rules(text, extra_rules)
    stripped = text.strip(' .!?')
    words = stripped.split()
    if _EMAIL.search(raw) or len(re.sub(r'\D', '', raw)) >= 7 and len(words) <= 25:
        found.setdefault('contact_details', Intent('contact_details', 0.8, 'contact details'))
    if not found:
        if _THANKS.match(stripped):
            found['thanks'] = Intent('thanks', 0.9, words[0])
        elif _GREETING.match(stripped) and len(words) <= 4:
            found['greeting'] = Intent('greeting', 0.9, words[0])
        elif _DECLINE.match(stripped) and len(words) <= 4:
            found['negation'] = Intent('negation', 0.8, stripped)
        elif _AFFIRM.match(stripped) and len(words) <= 4:
            found['affirmation'] = Intent('affirmation', 0.8, stripped)
        elif '?' in raw or _QUESTION_START.match(stripped):
            found['information'] = Intent('information', 0.5, 'question')
    result = IntentResult(_order(found.values()), _order(negated.values()), 'rules', raw)
    # A short reply ("yes", "8 people", "saturday") continues what the
    # customer was asking about a moment ago.
    if history and len(words) <= 5 and (not result.intents or result.label in (
            'affirmation', 'information', 'contact_details') or _SHORT_DETAIL.match(stripped)):
        previous = next((m['content'] for m in reversed(history) if m.get('role') == 'user'
                         and m.get('content', '').strip() != raw), '')
        if previous:
            earlier = classify(previous, extra_rules=extra_rules)
            carry = [i for i in earlier.intents if i.label not in ('information', 'affirmation', 'negation',
                                                                     'greeting', 'thanks', 'contact_details')]
            if carry and result.label != 'negation':
                carried = [Intent(i.label, round(i.confidence * 0.85, 2), f'continues: {i.evidence}') for i in carry]
                result = IntentResult(_order(carried + [i for i in result.intents if i.label not in
                                                         {c.label for c in carried}]), result.negated, 'context', raw)
    return result


def needs_model(result, message):
    """The rules found nothing specific in a message long enough to mean something."""
    return (not result.intents or result.label == 'information') and len((message or '').split()) >= 6


def classify_with_model(message, history, business):
    """Optional fallback (settings.AI_INTENT_MODEL_FALLBACK). One short call
    through the existing provider layer with the 'intent_classification'
    task; strict JSON with known labels only; confidences capped. Returns an
    IntentResult, or None if the model is unavailable or answers badly."""
    from .. import ai_providers
    labels = ', '.join(l for l in LABELS if l not in ('affirmation', 'negation', 'greeting', 'thanks'))
    recent = ' | '.join(m['content'][:200] for m in (history or [])[-2:] if m.get('role') == 'user')
    prompt = [
        {'role': 'system', 'content': (
            'Classify what the customer wants. Reply with JSON only: {"intents": [{"label": "...", "confidence": 0.0}]}'
            f' using only these labels: {labels}. Mentioning a product is not purchase intent. Use an empty list if '
            'unsure.')},
        {'role': 'user', 'content': (f'Earlier: {recent}\n' if recent else '') + f'Message: {message[:500]}'},
    ]
    result = ai_providers.run('intent_classification', prompt, 120, business=business)
    if not result.ok:
        return None
    try:
        data = json.loads(re.search(r'\{.*\}', result.text or '', re.S).group(0))
        found = {}
        for item in data.get('intents', [])[:4]:
            label, conf = item.get('label'), float(item.get('confidence', 0))
            if label in LABELS and 0 < conf <= 1 and label not in found:
                found[label] = Intent(label, min(conf, MODEL_CONFIDENCE_CAP), 'model')
    except (AttributeError, ValueError, TypeError):
        return None
    return IntentResult(_order(found.values()), [], 'model', message)


def detect(message, history=None, business=None, extra_rules=None):
    """The entry point for the chat path: rules, then the optional model."""
    from django.conf import settings
    result = classify(message, history, extra_rules)
    if business is not None and getattr(settings, 'AI_INTENT_MODEL_FALLBACK', False) and needs_model(result, message):
        try:
            modelled = classify_with_model(message, history, business)
        except Exception:
            modelled = None
        if modelled is not None and modelled.intents:
            return modelled
    return result


def wants_human(message):
    """A clear, not negated, request for a person ("I don't need a human" is not one)."""
    return classify(message).has('human_request', ACTION_THRESHOLD)
