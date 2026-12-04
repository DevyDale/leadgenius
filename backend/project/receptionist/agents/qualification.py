"""
Sales qualification (Phase 3, docs/AGENT_INTELLIGENCE.md §4).

* CATALOGUE - every detail a sales conversation may record. The
  record_qualification tool accepts these fields, so the model's tool
  schema stays fixed while each business asks about its own subset.
* PROFILES - which details matter per industry, with a weight and the
  question the agent should ask. A business can pick its own fields from the
  catalogue and reword the questions (AgentSetting(sales).options
  ['qualification']); unknown fields are refused.
* score() - a transparent completeness score: points for each detail the
  customer actually stated plus contact details, with the reason for every
  point stored next to it. It says how much the team knows about an
  enquiry. It is NOT a probability of buying and is never described as one.
  The AI's own impression ("purchase_intent") and "decision maker: UNKNOWN"
  earn no points.
* extract() - a conservative, rule-based safety net for when the model
  hands over without calling record_qualification: only details with an
  unmistakable form (an amount with a currency, "40 guests", "next Friday").
"""
import re

from django.utils import timezone

NOTE = ('A completeness score: how much of what the team needs to know the customer has told us. '
        'It is not a probability that they will buy.')
CONTACT_POINTS = {'phone_or_email': 15, 'name': 5}
FIELD_POINTS_TOTAL = 80
MAX_FIELDS = 8
MAX_QUESTION = 160

CATALOGUE = {
    'requirements': {'label': 'What they need', 'type': 'string', 'max_length': 500},
    'budget': {'label': 'Budget', 'type': 'string', 'max_length': 100},
    'timeline': {'label': 'When', 'type': 'string', 'max_length': 100},
    'quantity': {'label': 'How many', 'type': 'string', 'max_length': 60},
    'occasion': {'label': 'Occasion', 'type': 'string', 'max_length': 100},
    'delivery_method': {'label': 'Dine-in, collection or delivery', 'type': 'string', 'max_length': 60},
    'preferences': {'label': 'Preferences', 'type': 'string', 'max_length': 300},
    'property_type': {'label': 'Property type', 'type': 'string', 'max_length': 100},
    'location': {'label': 'Area or location', 'type': 'string', 'max_length': 100},
    'bedrooms': {'label': 'Bedrooms', 'type': 'string', 'max_length': 30},
    'financing': {'label': 'How they will pay', 'type': 'string', 'max_length': 100},
    'service_type': {'label': 'Service needed', 'type': 'string', 'max_length': 150},
    'current_situation': {'label': 'Their situation now', 'type': 'string', 'max_length': 300},
    'decision_maker': {'label': 'Decision maker', 'type': 'string', 'enum': ['YES', 'NO', 'UNKNOWN']},
    # The agent's impression, kept for the team but never scored as a fact.
    'purchase_intent': {'label': 'AI impression of readiness', 'type': 'string', 'enum': ['LOW', 'MEDIUM', 'HIGH']},
}
UNSCORED = frozenset({'purchase_intent'})


def _f(field, weight, question):
    return {'id': field, 'weight': weight, 'question': question}


PROFILES = {
    'general': ('General', (
        _f('requirements', 30, 'What are you looking for?'),
        _f('timeline', 20, 'When do you need it?'),
        _f('budget', 20, 'Do you have a budget in mind?'),
        _f('preferences', 15, 'Any preferences we should know about?'),
        _f('decision_maker', 15, 'Will you be making the decision, or someone else too?'),
    )),
    'restaurant': ('Restaurant (events, catering, private dining)', (
        _f('requirements', 20, 'What would you like - catering, a set menu, private dining?'),
        _f('quantity', 20, 'How many guests?'),
        _f('timeline', 20, 'Which date and time?'),
        _f('occasion', 10, 'What is the occasion?'),
        _f('budget', 15, 'Is there a budget per person you have in mind?'),
        _f('delivery_method', 5, 'Would that be here, collected or delivered?'),
        _f('preferences', 10, 'Any dietary needs or preferences?'),
    )),
    'real_estate': ('Real estate', (
        _f('property_type', 15, 'What kind of property are you looking for?'),
        _f('location', 15, 'Which area?'),
        _f('budget', 20, 'What budget are you working with?'),
        _f('bedrooms', 10, 'How many bedrooms?'),
        _f('timeline', 15, 'When are you hoping to move?'),
        _f('financing', 15, 'Will you be paying cash or arranging finance?'),
        _f('decision_maker', 10, 'Is anyone else involved in the decision?'),
    )),
    'professional_services': ('Professional services', (
        _f('service_type', 25, 'Which service do you need help with?'),
        _f('current_situation', 20, 'Can you tell me a little about your situation now?'),
        _f('timeline', 20, 'When do you need this done?'),
        _f('budget', 15, 'Do you have a budget for this?'),
        _f('decision_maker', 20, 'Will you be the one deciding?'),
    )),
    'retail': ('Retail', (
        _f('requirements', 30, 'Which products are you interested in?'),
        _f('quantity', 20, 'How many do you need?'),
        _f('budget', 20, 'Do you have a budget in mind?'),
        _f('timeline', 15, 'When do you need them?'),
        _f('delivery_method', 15, 'Collection or delivery?'),
    )),
}


def _industry_profile(business):
    key = getattr(business, 'industry', '') or 'general'
    if key == 'ecommerce':
        key = 'retail'
    return (key, PROFILES[key]) if key in PROFILES else ('general', PROFILES['general'])


def _options(business):
    from . import config
    setting = config._settings(business).get('sales')
    return ((setting.options or {}) if setting is not None else {}).get('qualification') or {}


def profile_for(business):
    """{'profile', 'name', 'customised', 'fields': [{'id', 'label', 'weight', 'question'}]}, weights summing
    to FIELD_POINTS_TOTAL."""
    key, (name, defaults) = _industry_profile(business)
    by_id = {f['id']: f for f in defaults}
    options = _options(business)
    chosen = options.get('fields')
    questions = options.get('questions') or {}
    if chosen:
        fields = [dict(by_id.get(fid) or _f(fid, 10, CATALOGUE[fid]['label'] + '?')) for fid in chosen if fid in CATALOGUE]
    else:
        fields = [dict(f) for f in defaults]
    for f in fields:
        f['label'] = CATALOGUE[f['id']]['label']
        if questions.get(f['id']):
            f['question'] = questions[f['id']]
    scored = [f for f in fields if f['id'] not in UNSCORED]
    total = sum(f['weight'] for f in scored) or 1
    for f in fields:
        f['weight'] = 0 if f['id'] in UNSCORED else round(f['weight'] * FIELD_POINTS_TOTAL / total)
    return {'profile': key, 'name': name, 'customised': bool(chosen or questions), 'fields': fields}


def validate_options(data):
    """Cleaned {'fields': [...], 'questions': {...}} or ValueError (for the agent settings API)."""
    if not isinstance(data, dict) or set(data) - {'fields', 'questions'}:
        raise ValueError('Qualification settings take "fields" and "questions".')
    cleaned = {}
    fields = data.get('fields')
    if fields is not None:
        if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
            raise ValueError('"fields" must be a list of detail ids.')
        unknown = [f for f in fields if f not in CATALOGUE]
        if unknown:
            raise ValueError(f'Unknown details: {", ".join(unknown)}.')
        fields = list(dict.fromkeys(fields))
        if not 1 <= len(fields) <= MAX_FIELDS:
            raise ValueError(f'Choose between 1 and {MAX_FIELDS} details.')
        cleaned['fields'] = fields
    questions = data.get('questions')
    if questions is not None:
        if not isinstance(questions, dict):
            raise ValueError('"questions" must map detail ids to a question.')
        out = {}
        for fid, text in questions.items():
            if fid not in CATALOGUE:
                raise ValueError(f'Unknown detail: {fid}.')
            if not isinstance(text, str) or len(text.strip()) > MAX_QUESTION:
                raise ValueError(f'Each question must be text of at most {MAX_QUESTION} characters.')
            if text.strip():
                out[fid] = text.strip()
        cleaned['questions'] = out
    return cleaned


def catalogue():
    return [{'id': k, 'label': v['label']} for k, v in CATALOGUE.items() if k not in UNSCORED]


def _known(value):
    return value not in (None, '', 'UNKNOWN')


def score(lead, profile):
    """The transparent completeness score for a lead under a profile."""
    known = (lead.details or {}).get('qualification') or {}
    points, reasons, missing = 0, [], []
    for f in profile['fields']:
        value = known.get(f['id'])
        if f['weight'] and _known(value):
            points += f['weight']
            shown = value if len(str(value)) <= 60 else str(value)[:57] + '...'
            reasons.append({'points': f['weight'], 'reason': f"{f['label']}: {shown}"})
        elif f['weight']:
            missing.append({'id': f['id'], 'label': f['label'], 'question': f['question']})
    if lead.phone or lead.email:
        points += CONTACT_POINTS['phone_or_email']
        reasons.append({'points': CONTACT_POINTS['phone_or_email'], 'reason': 'Phone or email given'})
    if lead.name:
        points += CONTACT_POINTS['name']
        reasons.append({'points': CONTACT_POINTS['name'], 'reason': 'Name given'})
    points = min(points, 100)
    band = 'well_qualified' if points >= 70 else 'developing' if points >= 40 else 'early'
    if not (lead.phone or lead.email):
        next_step = 'Ask for a phone number or email so the team can follow up.'
    elif missing:
        next_step = f"Ask: {missing[0]['question']}"
    else:
        next_step = 'Well qualified: the team can review it and decide whether to open a deal.'
    return {'score': points, 'band': band, 'reasons': reasons, 'missing': missing, 'next_step': next_step,
            'profile': profile['profile'], 'note': NOTE, 'computed_at': timezone.now().isoformat()}


def instructions(business):
    """The sales agent's per-business qualification block."""
    profile = profile_for(business)
    asks = '; '.join(f"{f['label'].lower()} ({f['question']})" for f in profile['fields'] if f['weight'])
    return (f"Details this business needs from a buyer, most important first: {asks}. Record each detail the "
            "customer states with record_qualification, using these field names: "
            f"{', '.join(f['id'] for f in profile['fields'])}. Never record a guess as something they said.")


# ── rule-based safety net ────────────────────────────────────────────────

_CURRENCY = r'(?:ugx|ushs?|shs?|usd|kes|tzs|rwf|eur|gbp|zar|ngn|\$|£|€|dollars?|shillings?|pounds?|euros?)'
_AMOUNT = r'\d[\d,.]*\s?(?:k|m|million|thousand|bn)?'
_BUDGET = re.compile(
    rf'(?:\b(?:budget|spend|afford)\b[^.?!\d]{{0,25}}(?:{_CURRENCY}\s?)?{_AMOUNT}(?:\s?{_CURRENCY})?)|'
    rf'(?:{_CURRENCY}\s?{_AMOUNT})|(?:\b{_AMOUNT}\s?{_CURRENCY}\b)', re.I)
_QUANTITY = re.compile(r'\b(\d{1,5})\s+(people|guests|persons|pax|adults|attendees|staff|employees|units|pieces|'
                       r'boxes|cakes|bedrooms?)\b', re.I)
_DAYS = r'(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)'
_MONTHS = r'(?:january|february|march|april|may|june|july|august|september|october|november|december)'
_TIMELINE = re.compile(
    rf'\b(?:today|tonight|tomorrow|this (?:week|weekend|month|year)|next (?:week|weekend|month|year|{_DAYS})|'
    rf'(?:on|this) {_DAYS}|in \d+ (?:days|weeks|months)|by the end of (?:the )?(?:week|month|year)|'
    rf'(?:on |by |in )?(?:the )?\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{_MONTHS}|{_MONTHS} \d{{1,2}}(?:st|nd|rd|th)?|'
    rf'(?:in |by ){_MONTHS}|\d{{4}}-\d{{2}}-\d{{2}})\b', re.I)
_NEGATED = re.compile(r'\b(not|no|never|without)\s+(\w+\s+){0,2}$', re.I)


def _first(pattern, text):
    for m in pattern.finditer(text):
        if not _NEGATED.search(text[:m.start()]):
            return m
    return None


def extract(message):
    """Details stated in one customer message, in forms that cannot be
    misread. Returns {field: value} (only fields the catalogue knows)."""
    text = (message or '')[:1000]
    found = {}
    m = _first(_BUDGET, text)
    if m:
        found['budget'] = re.sub(r'^(?:budget|spend|afford)\b\s*(?:is|of|:)?\s*', '', m.group(0).strip(), flags=re.I)[:100]
    m = _first(_QUANTITY, text)
    if m:
        if m.group(2).lower().startswith('bedroom'):
            found['bedrooms'] = m.group(1)
        else:
            found['quantity'] = f'{m.group(1)} {m.group(2).lower()}'
    m = _first(_TIMELINE, text)
    if m:
        found['timeline'] = m.group(0).strip()[:100]
    return found
