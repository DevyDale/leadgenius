"""
The next useful things for this user in this business, from real records
only (the setup checklist, the same dashboard counts the user can already
see, open knowledge gaps), most important first, minus what the user
dismissed. Every item says why it is shown and where to act.
"""
import logging

from django.utils import timezone

from .. import roles
from . import progress
from .catalog import FEATURES

logger = logging.getLogger(__name__)

MAX_ITEMS = 3


def _go(feature_id, label=None):
    f = FEATURES[feature_id]
    return {'type': 'navigate', 'feature': f.id, 'page': f.page, 'section': f.section, 'anchor': f.anchor,
            'label': label or f'Open {f.title.split(" (")[0]}'}


def _counts(business, user):
    """The dashboard widget values this user can see (platform/dashboard.py)."""
    from ..agents import industries
    from ..platform import access, dashboard, entitlements
    scope = access.scope_for(user, business)
    if scope.role is None:
        return {}
    evaluator = entitlements.evaluator_for(business)
    template = industries.template_for(business)
    out = {}
    for widget_id in ('open_conversations', 'overdue_follow_ups', 'unanswered_questions', 'pending_approvals'):
        capability, fn = dashboard.WIDGETS[widget_id]
        if not evaluator.allowed(capability):
            continue
        try:
            data = fn(business, scope, template)
        except Exception:
            logger.exception('Guide recommendation count %s failed for business %s', widget_id, business.pk)
            continue
        if data and data.get('value'):
            out[widget_id] = int(data['value'])
    return out


def _plural(n, one, many):
    return f'{n} {one if n == 1 else many}'


def build(business, user, dismissed=None, checklist=None):
    """[{id, kind, priority, title, detail, why, action}] - at most MAX_ITEMS."""
    dismissed = dismissed or {}
    now = timezone.now().isoformat()
    is_manager = roles.business_role(user, business) in roles.CURATOR_ROLES
    items = []
    checklist = checklist or progress.checklist(business, user)
    pending = [s for s in checklist['steps'] if not s['done'] and s['can_do'] and s['id'] != 'first_conversation']
    if pending:
        step = pending[0]
        items.append({
            'id': f'setup:{step["id"]}', 'kind': 'setup', 'priority': 10,
            'title': f'Next setup step: {step["label"]}', 'detail': step['detail'],
            'why': f'{checklist["done"]} of {checklist["total"]} setup steps are done.',
            'action': {'type': 'walkthrough', 'id': 'setup_assistant', 'label': 'Guide me'}
            if is_manager else _go(step['feature'], 'Show me'),
        })
    counts = _counts(business, user)
    if counts.get('open_conversations'):
        n = counts['open_conversations']
        items.append({'id': 'inbox_waiting', 'kind': 'attention', 'priority': 20,
                      'title': f'{_plural(n, "customer is", "customers are")} waiting for a person',
                      'detail': 'The AI handed these conversations to your team and nobody has taken them yet.',
                      'why': 'From your Inbox.', 'action': _go('inbox', 'Open Inbox')})
    if counts.get('pending_approvals') and is_manager:
        n = counts['pending_approvals']
        items.append({'id': 'approvals', 'kind': 'attention', 'priority': 25,
                      'title': f'{_plural(n, "AI action is", "AI actions are")} waiting for approval',
                      'detail': 'Approve or reject them so customers are not kept waiting.',
                      'why': 'From AI approvals.', 'action': _go('ai_approvals', 'Review approvals')})
    if counts.get('overdue_follow_ups'):
        n = counts['overdue_follow_ups']
        items.append({'id': 'overdue_follow_ups', 'kind': 'attention', 'priority': 30,
                      'title': f'{_plural(n, "follow-up is", "follow-ups are")} overdue',
                      'detail': 'Customers your team promised to get back to.',
                      'why': 'From Tasks & reminders.', 'action': _go('follow_ups', 'Open tasks')})
    gaps = counts.get('unanswered_questions') or business.knowledge_gaps.filter(resolved_at__isnull=True).count()
    if gaps:
        items.append({'id': 'knowledge_gaps', 'kind': 'improve', 'priority': 40,
                      'title': f'{_plural(gaps, "customer question", "customer questions")} went unanswered',
                      'detail': 'Answer them once and your receptionist will use the answer from then on.',
                      'why': 'From Business information.', 'action': _go('knowledge_gaps', 'Answer them')})
    broken = [c for c in business.channels.all()[:20] if c.status == 'ERROR']
    if broken and is_manager:
        items.append({'id': 'channel_problem', 'kind': 'attention', 'priority': 15,
                      'title': f'{broken[0].get_channel_type_display()} has a problem',
                      'detail': 'Messages on this channel may not be answered until it is fixed.',
                      'why': 'From Channels.', 'action': _go('channels', 'Open Channels')})
    visible = [i for i in items if (dismissed.get(i['id']) or '') <= now]
    visible.sort(key=lambda i: i['priority'])
    return visible[:MAX_ITEMS]
