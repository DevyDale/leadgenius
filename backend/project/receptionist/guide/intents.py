"""
Guide intelligence: what kind of help a message asks for, answered from
facts when facts are the answer.

  diagnose  "my assistant isn't answering"   -> diagnostic report
  progress  "what should I do next?"         -> checklist + recommendations
  guide     "walk me through setting up"     -> walkthrough offer
  compare   "difference between X and Y"     -> comparison card
  show      "where do I change my hours?"    -> take me there + highlight
  explain   "what is the knowledge centre?"  -> feature card
            "what does this page do?"

These answers need no AI model, so they are instant, cannot invent a
button, and still work when every AI provider is down. Anything else goes
to the conversational answer in dale_guide.py. route() returns None when
the message is not one of these.
"""
import re

from .. import roles
from . import diagnose, progress, recommend, state
from .catalog import FEATURES, WALKTHROUGHS, match_feature, match_walkthrough, page_feature

_DIAGNOSE = re.compile(
    r"(n[o']?t|never|stopped|won'?t|doesn'?t|isn'?t|can'?t|aren'?t)\s+(be\s+)?(work|working|respond|responding|"
    r"reply|replying|answer|answering|showing|loading|live)|broken|not working|went wrong|is wrong|"
    r"something wrong|any problems?|what'?s wrong|troubleshoot|no (replies|answers|responses)|"
    r"is (my|the) (assistant|receptionist|bot|chat|ai) (on|live|working)", re.I)
_PROGRESS = re.compile(
    r"what (should|do|can) i do (next|now|first)|what'?s next|what is next|what now|next steps?|"
    r"setup progress|my progress|how far|what'?s left|what is left|what remains|am i (done|finished|set up)|"
    r"finish (my )?set ?up|checklist|where (do|should) i (start|begin)|recommend", re.I)
_GUIDE = re.compile(
    r"walk me through|guide me|step by step|take me through|help me (set ?up|configure|get started|start)|"
    r"how (do|can) i (set ?up|configure|get started|start)|show me how|tour|tutorial|teach me", re.I)
_COMPARE = re.compile(r"difference between|differ(ent)? from|\bvs\.?\b|versus|compare|or should i use", re.I)
_SHOW = re.compile(
    r"show me|take me|bring me|go to|open (the|my)?|where (is|are|do|can|to|should)|how (do|can) i (find|get to|"
    r"reach|change|edit|add|update|set)|navigate|find (the|my)|can'?t find|cannot find|where'?s", re.I)
_EXPLAIN = re.compile(
    r"what (is|are|'s|does|do)|what'?s|explain|meaning|mean\b|tell me about|why (would|do|should) i|"
    r"what for|how does .* work|i don'?t understand|confused", re.I)
_THIS_PAGE = re.compile(r"this (page|screen|section|view)|where am i|what am i looking at|i don'?t understand "
                        r"(this|it)", re.I)


def _feature_card(feature, *, user=None, business=None, compact=False):
    card = {'type': 'feature', **feature.as_dict(),
            'show': {'type': 'navigate', 'feature': feature.id, 'page': feature.page, 'section': feature.section,
                     'anchor': feature.anchor, 'label': 'Show me'}}
    if feature.managers_only and user is not None and business is not None \
            and roles.business_role(user, business) not in roles.CURATOR_ROLES:
        card['notes'] = card['notes'] + ['Only an owner or admin of this business can change this.']
    walk = next((w for w in WALKTHROUGHS.values() if any(s.feature == feature.id for s in w.steps)), None)
    if walk and not compact:
        card['walkthrough'] = {'id': walk.id, 'title': walk.title}
    return card


def _industry(business):
    return (business.industry or 'general') if business is not None else 'general'


def _no_business():
    return {'intent': 'progress', 'subject': 'no_business',
            'reply': 'Your first step is to add your business. Press "Add a business" on Home and paste your '
                     'website address; LeadGenius learns it and sets up your receptionist.',
            'cards': [{'type': 'navigate', 'feature': 'home', 'page': 'home', 'section': '', 'anchor': '',
                       'label': 'Go to Home'}]}


def route(message, *, page='', user=None, business=None):
    text = message or ''
    if _DIAGNOSE.search(text):
        if business is None:
            return _no_business()
        report = diagnose.run(business, user)
        state.record(user, business, 'diagnose_run', subject='assistant', outcome=report['verdict']
                     if report['verdict'] != 'warn' else 'warn')
        return {'intent': 'diagnose', 'subject': 'assistant', 'reply': report['summary'],
                'cards': [{'type': 'diagnosis', **report}]}

    if _PROGRESS.search(text) and not _GUIDE.search(text):
        if business is None:
            return _no_business()
        checklist = progress.checklist(business, user)
        guide_state = state.get(user, business)
        recs = recommend.build(business, user, guide_state.dismissed, checklist)
        if checklist['complete']:
            reply = 'Your setup is complete.' + (' Here is what needs you now.' if recs else
                                                 ' Nothing needs you right now.')
        else:
            reply = f'{checklist["done"]} of {checklist["total"]} setup steps are done. ' + \
                (f'Next: {next(s["label"] for s in checklist["steps"] if not s["done"])}.')
        cards = [{'type': 'progress', **checklist}]
        if recs:
            cards.append({'type': 'recommendations', 'items': recs})
        return {'intent': 'progress', 'subject': 'setup', 'reply': reply, 'cards': cards}

    industry = _industry(business)
    feature = match_feature(text, industry=industry)

    if _GUIDE.search(text):
        walk = match_walkthrough(text)
        if walk is None and feature is not None:
            walk = next((w for w in WALKTHROUGHS.values() if any(s.feature == feature.id for s in w.steps)), None)
        if walk is None and re.search(r"assistant|receptionist|\bai\b|\bbot\b|chat|set ?up|get started", text, re.I):
            walk = WALKTHROUGHS['setup_assistant']
        if walk is not None:
            if business is None:
                return _no_business()
            is_manager = roles.business_role(user, business) in roles.CURATOR_ROLES
            card = {'type': 'walkthrough', **walk.as_dict()}
            if walk.id == 'setup_assistant':
                checklist = progress.checklist(business, user)
                card['progress'] = checklist
                for step in card['steps']:
                    step['done'] = bool(step['check']) and progress.is_done(business, step['check'])
            if walk.managers_only and not is_manager:
                return {'intent': 'guide', 'subject': walk.id, 'cards': [card | {'startable': False}],
                        'reply': 'Setting this up needs an owner or admin of this business. Here is what it '
                                 'involves, so you can ask them.'}
            remaining = [s for s in card['steps'] if not s.get('done')]
            reply = (f'I\'ll walk you through it: {len(card["steps"])} steps.' if not walk.id == 'setup_assistant'
                     else ('Everything in this walkthrough is already done.' if not remaining else
                           f'I\'ll walk you through it. {len(remaining)} of {len(card["steps"])} steps left; '
                           f'I\'ll check each one as you finish it.'))
            return {'intent': 'guide', 'subject': walk.id, 'reply': reply, 'cards': [card | {'startable': True}]}

    if _COMPARE.search(text):
        found = _two_features(text, industry)
        if found:
            a, b = found
            return {'intent': 'compare', 'subject': f'{a.id}|{b.id}'[:60],
                    'reply': f'{a.title.split(" (")[0]} and {b.title.split(" (")[0]} do different jobs:',
                    'cards': [{'type': 'compare', 'items': [_feature_card(a, compact=True),
                                                            _feature_card(b, compact=True)]}]}

    if feature is not None and _SHOW.search(text) and not re.match(r"\s*(what|why)\b", text, re.I):
        card = _feature_card(feature, user=user, business=business)
        where = feature.title.split(' (')[0]
        return {'intent': 'show', 'subject': feature.id,
                'reply': f'It\'s on {_page_title(feature.page)}. I\'ll take you there and point it out.'
                if where != _page_title(feature.page) else f'I\'ll take you to {where} and point it out.',
                'cards': [{'type': 'navigate', 'feature': feature.id, 'page': feature.page,
                           'section': feature.section, 'anchor': feature.anchor, 'label': 'Show me', 'auto': True},
                          card]}

    if _THIS_PAGE.search(text):
        here = page_feature(page) if page else None
        if here is not None:
            return {'intent': 'explain', 'subject': here.id, 'reply': here.what,
                    'cards': [_feature_card(here, user=user, business=business)]}

    if feature is not None and (_EXPLAIN.search(text) or len(text.split()) <= 4):
        return {'intent': 'explain', 'subject': feature.id, 'reply': feature.what,
                'cards': [_feature_card(feature, user=user, business=business)]}
    return None


def _page_title(page_id):
    f = page_feature(page_id)
    return f.title.split(' (')[0] if f else page_id


def _two_features(text, industry):
    """Two different features named in a comparison, in the order written."""
    parts = re.split(r"\band\b|\bvs\.?\b|versus|\bor\b|,|\bfrom\b", text, flags=re.I)
    found = []
    for part in parts:
        f = match_feature(part, industry=industry)
        if f is not None and f not in found:
            found.append(f)
    return tuple(found[:2]) if len(found) >= 2 else None


def explain_card(feature_id, *, user=None, business=None):
    feature = FEATURES.get(feature_id)
    return _feature_card(feature, user=user, business=business) if feature else None

