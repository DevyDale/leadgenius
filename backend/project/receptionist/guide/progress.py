"""
The setup checklist, derived only from real records: a step is done when
the database says so, never because the user clicked "next".

Each step names the feature that does it (catalog.FEATURES), so the apps can
explain it, take the user there and run the walkthrough step that checks it.
"""
from datetime import timedelta

from .. import roles
from .catalog import FEATURES

DEFAULT_GREETING = "Hi! I'm here to help — what can I answer for you today?"


def _business_profile(business):
    from ..platform import onboarding
    answers = business.onboarding or {}
    if answers.get('completed'):
        return True
    has_primary = business.locations.filter(is_primary=True).exists()
    return all(s['done'] for s in onboarding.steps(business, has_primary))


def _business_info(business):
    return business.knowledge_chunks.exists()


def _opening_hours(business):
    return business.knowledge_entries.filter(kind='HOURS').exists()


def _personality(business):
    """Saved by someone after the business was created. A brand-new business
    gets a default bot (name Ava, the default greeting) that nobody chose."""
    persona = business.personas.filter(is_default=True).first() or business.personas.first()
    if persona is None:
        return False
    return (persona.name != 'Ava' or persona.greeting != DEFAULT_GREETING or persona.tone != 'FRIENDLY'
            or persona.updated_at - persona.created_at > timedelta(seconds=5))


def _go_live(business):
    return business.status == 'LIVE'


def _website(business):
    connection = getattr(business, 'website_connection', None)
    if connection is not None and (connection.state == 'CONNECTED' or connection.last_seen_at):
        return True
    return business.conversations.filter(channel_type='WEBSITE', origin='').exists()


def _first_conversation(business):
    return business.conversations.exists()


# (id, label, feature, check, done detail, to-do detail, managers only)
STEPS = (
    ('business_profile', 'Business profile', 'business_setup', _business_profile,
     'Your business type and details are set.', 'Answer a few questions about your business.', True),
    ('business_info', 'Business information', 'business_entries', _business_info,
     'Your receptionist has information to answer from.', 'Add what you offer, or let it learn your website.', False),
    ('opening_hours', 'Opening hours', 'opening_hours', _opening_hours,
     'Your opening hours are saved.', 'Add your opening hours so it can answer "When are you open?".', False),
    ('personality', 'Personality & greeting', 'personality', _personality,
     'You chose how your receptionist sounds.', 'Choose its name, tone and greeting.', True),
    ('go_live', 'Assistant turned on', 'go_live', _go_live,
     'Your receptionist is answering customers.', 'Turn your receptionist on.', True),
    ('website', 'On your website', 'website_chat', _website,
     'The chat is on your website.', 'Put the chat on your website, or share its link.', True),
    ('first_conversation', 'First customer conversation', 'inbox', _first_conversation,
     'Customers are talking to your receptionist.', 'Your first customer conversation will show in the Inbox.',
     False),
)
STEP_IDS = tuple(s[0] for s in STEPS)


def checklist(business, user=None):
    """{'business_id', 'done', 'total', 'complete', 'next', 'steps': [...]}.
    `can_do` is False for a step only an owner or admin can complete."""
    is_manager = user is None or roles.business_role(user, business) in roles.CURATOR_ROLES
    steps = []
    for step_id, label, feature, check, done_text, todo_text, managers_only in STEPS:
        done = bool(check(business))
        f = FEATURES[feature]
        steps.append({'id': step_id, 'label': label, 'feature': feature, 'done': done,
                      'page': f.page, 'section': f.section, 'anchor': f.anchor,
                      'detail': done_text if done else todo_text,
                      'can_do': is_manager or not managers_only})
    done = sum(1 for s in steps if s['done'])
    pending = next((s for s in steps if not s['done']), None)
    return {'business_id': business.pk, 'done': done, 'total': len(steps), 'complete': pending is None,
            'next': pending['id'] if pending else None, 'steps': steps}


def is_done(business, step_id):
    for sid, _label, _feature, check, *_rest in STEPS:
        if sid == step_id:
            return bool(check(business))
    raise KeyError(step_id)
