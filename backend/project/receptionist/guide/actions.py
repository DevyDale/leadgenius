"""
Actions the guide may offer to do for the user.

The guide never changes a record itself. Each action is one of the app's
existing endpoints, which already enforce the role (platform/enforcement.py),
the plan and every business rule; the app calls it only after the user
confirms in the guide card, then asks verify() whether the result is really
there before the guide says it worked. An action is offered only when the
user's role allows it and the business is in a state where it applies, so
the guide never suggests something the server would refuse.
"""
from .. import roles


def _role_ok(user, business):
    return roles.business_role(user, business) in roles.CURATOR_ROLES


ACTIONS = {
    'go_live': {
        'label': 'Turn it on', 'endpoint': 'go-live', 'method': 'POST', 'managers_only': True,
        'confirm': 'Turn your receptionist on? It will start answering customers from your business information.',
        'applies': lambda b: b.status in ('DRAFT', 'READY') and b.knowledge_chunks.exists(),
        'verify': lambda b: b.status == 'LIVE',
        'done': 'Your receptionist is on and answering customers.',
        'failed': 'It is not on yet. Open Website chat to see what it still needs.',
    },
    'resume_assistant': {
        'label': 'Turn back on', 'endpoint': 'reactivate', 'method': 'POST', 'managers_only': True,
        'confirm': 'Turn your receptionist back on? Customers will get AI answers again.',
        'applies': lambda b: b.status == 'PAUSED',
        'verify': lambda b: b.status in ('LIVE', 'READY'),
        'done': 'Your receptionist is back on.',
        'failed': 'It is still paused. Open Website chat to try again.',
    },
    'learn_website': {
        'label': 'Learn website again', 'endpoint': 'crawl', 'method': 'POST', 'managers_only': False,
        'confirm': 'Read your website again? It usually takes under a minute.',
        'applies': lambda b: bool(b.website_url) and not b.crawl_in_progress,
        'verify': lambda b: b.crawl_in_progress or (b.crawl_finished_at is not None and not b.crawl_error),
        'done': 'Learning your website has started. It usually takes under a minute.',
        'failed': 'Learning did not start. Open Business information to see the reason.',
    },
}


def available(user, business):
    """The actions this user may run on this business right now."""
    out = []
    for action_id, spec in ACTIONS.items():
        if spec['managers_only'] and not _role_ok(user, business):
            continue
        try:
            if not spec['applies'](business):
                continue
        except Exception:
            continue
        out.append(describe(action_id, business))
    return out


def describe(action_id, business):
    spec = ACTIONS[action_id]
    return {'type': 'action', 'id': action_id, 'label': spec['label'], 'confirm': spec['confirm'],
            'method': spec['method'], 'path': f'/api/receptionist/businesses/{business.pk}/{spec["endpoint"]}/'}


def offer(action_id, user, business):
    """describe() if the action applies and the user may run it, else None."""
    return next((a for a in available(user, business) if a['id'] == action_id), None)


def verify(action_id, business):
    """{'verified': bool, 'message'}: re-reads the business from the database."""
    spec = ACTIONS[action_id]
    business.refresh_from_db()
    ok = bool(spec['verify'](business))
    return {'action': action_id, 'verified': ok, 'message': spec['done'] if ok else spec['failed']}
