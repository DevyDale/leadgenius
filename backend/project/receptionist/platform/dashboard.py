"""
Dashboard widgets (Milestone 6): a small registry of widgets computed from
real records only. Each industry template lists the widgets it wants
(IndustryTemplate.dashboard_widgets); a widget is shown only when the
business is entitled to its capability and the user may see it. Counts
respect the user's location/department scope.

Adding a widget = one function + one WIDGETS entry; the clients render any
widget generically (title, value, detail, link, items).
"""
from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone

from ..agents import industries

DEFAULT_WIDGETS = ('new_leads', 'open_conversations', 'overdue_follow_ups', 'pending_approvals', 'ai_performance')


def _leads(business, scope):
    return business.captured_leads.filter(scope.records_q())


def _conversations(business, scope):
    return business.conversations.filter(scope.records_q())


def _name(lead):
    return lead.name or lead.phone or lead.email or 'Unnamed customer'


def new_leads(business, scope, template):
    since = timezone.now() - timedelta(days=7)
    qs = _leads(business, scope).filter(created_at__gte=since).filter(~Q(name='') | ~Q(email='') | ~Q(phone=''))
    word = template.terminology.get('leads', 'leads')
    return {'title': f'New {word}', 'value': qs.count(), 'detail': 'Last 7 days, with contact details.',
            'link': 'leads', 'items': [{'label': _name(l), 'sub': l.get_status_display()} for l in qs.order_by('-created_at')[:5]]}


def open_conversations(business, scope, template):
    qs = _conversations(business, scope).filter(status='ESCALATED', handled_by__isnull=True)
    return {'title': 'Waiting for your team', 'value': qs.count(),
            'detail': 'Conversations the AI handed to a person that nobody has taken yet.', 'link': 'inbox'}


def overdue_follow_ups(business, scope, template):
    # Phase 2: counted from FollowUp records (lead follow-up dates are among them).
    from ..models import FollowUp
    qs = FollowUp.objects.filter(scope.records_q(), business=business, status='OPEN', due_at__lt=timezone.now())
    return {'title': 'Overdue follow-ups', 'value': qs.count(), 'detail': 'Due date has passed and not done.',
            'link': 'follow_ups',
            'items': [{'label': f.title[:80], 'sub': f.due_at.date().isoformat()} for f in qs.order_by('due_at')[:5]]}


def upcoming_follow_ups(business, scope, template):
    from ..models import FollowUp
    now = timezone.now()
    qs = FollowUp.objects.filter(scope.records_q(), business=business, status='OPEN', due_at__gte=now,
                                 due_at__lt=now + timedelta(days=7))
    return {'title': 'Follow-ups this week', 'value': qs.count(), 'detail': 'Due in the next 7 days.',
            'link': 'follow_ups',
            'items': [{'label': f.title[:80], 'sub': f.due_at.date().isoformat()} for f in qs.order_by('due_at')[:5]]}


def _money_line(rows):
    return ' · '.join(f"{r['currency'] or ''} {r['amount']}".strip() for r in rows) or 'No values recorded'


def active_pipeline(business, scope, template):
    from ..crm import reports
    from ..models import Deal
    deals = list(Deal.objects.filter(scope.records_q(), business=business, status='OPEN'))
    estimated = reports._money((d.currency, d.estimated_value) for d in deals)
    missing = sum(1 for d in deals if d.estimated_value is None)
    return {'title': 'Open deals', 'value': len(deals),
            'detail': f'Estimated value: {_money_line(estimated)}' + (f' ({missing} without a value)' if missing else '')
                      + '. Estimates, not revenue.', 'link': 'sales'}


def deals_closed(business, scope, template):
    from ..models import Deal
    since = timezone.now() - timedelta(days=30)
    qs = Deal.objects.filter(scope.records_q(), business=business, closed_at__gte=since)
    won, lost = qs.filter(status='WON').count(), qs.filter(status='LOST').count()
    return {'title': 'Deals won (30 days)', 'value': won,
            'detail': f'{won} won · {lost} lost in the last 30 days.', 'link': 'sales'}


def unassigned_leads(business, scope, template):
    qs = _leads(business, scope).exclude(status__in=('WON', 'LOST')).filter(assigned_to__isnull=True)
    return {'title': 'Not assigned to anyone', 'value': qs.count(), 'detail': 'Open leads with no owner.', 'link': 'leads'}


def pending_approvals(business, scope, template):
    if not scope.is_manager_role:
        return None
    from ..models import ToolExecution
    qs = ToolExecution.objects.filter(business=business, status='AWAITING_APPROVAL')
    return {'title': 'Waiting for your approval', 'value': qs.count(), 'detail': 'AI actions that need your OK.',
            'link': 'approvals'}


def ai_performance(business, scope, template):
    from ..agents import metrics
    s = metrics.business_summary(business, 7)
    return {'title': 'AI receptionist this week', 'value': s['answered_by_ai'],
            'detail': f"{s['answered_by_ai']} answered · {s['resolved_by_ai']} resolved by AI · "
                      f"{s['handed_to_team']} handed to your team", 'link': 'reports',
            'definition': s['definitions']['resolved_by_ai']}


def reservation_requests(business, scope, template):
    today = date.today().isoformat()
    qs = _leads(business, scope).filter(action_intent='REQUEST_RESERVATION')
    waiting = [l for l in qs.order_by('-created_at')[:200]
               if (l.details or {}).get('reservation', {}).get('status', 'REQUESTED') == 'REQUESTED'
               and (l.details or {}).get('reservation', {}).get('date', today) >= today]
    items = [{'label': _name(l), 'sub': ' '.join(filter(None, [
        l.details['reservation'].get('date'), l.details['reservation'].get('time'),
        f"· {l.details['reservation'].get('party_size')} guests" if l.details['reservation'].get('party_size') else '']))}
        for l in waiting[:5]]
    return {'title': 'Table requests to confirm', 'value': len(waiting),
            'detail': 'Upcoming requests nobody has confirmed with the customer yet.', 'link': 'requests',
            'items': items}


def unanswered_questions(business, scope, template):
    qs = business.knowledge_gaps.filter(resolved_at__isnull=True)
    return {'title': 'Questions the AI could not answer', 'value': qs.count(),
            'detail': 'Add the answers so the receptionist can help next time.', 'link': 'knowledge',
            'items': [{'label': g.representative_question[:80], 'sub': f'asked {g.occurrence_count}×'}
                      for g in qs.order_by('-occurrence_count')[:3]]}


# id -> (capability, function)
WIDGETS = {
    'new_leads': ('lead_management', new_leads),
    'open_conversations': ('inbox', open_conversations),
    'overdue_follow_ups': ('follow_ups', overdue_follow_ups),
    'upcoming_follow_ups': ('follow_ups', upcoming_follow_ups),
    'active_pipeline': ('deal_management', active_pipeline),
    'deals_closed': ('deal_management', deals_closed),
    'unassigned_leads': ('lead_management', unassigned_leads),
    'pending_approvals': ('ai_actions', pending_approvals),
    'ai_performance': ('reports', ai_performance),
    'reservation_requests': ('restaurant_reservations', reservation_requests),
    'unanswered_questions': ('knowledge_centre', unanswered_questions),
}


def widget_ids(business):
    return [w for w in (industries.template_for(business).dashboard_widgets or DEFAULT_WIDGETS) if w in WIDGETS]


def build(business, evaluator, scope):
    template = industries.template_for(business)
    out = []
    for widget_id in widget_ids(business):
        capability, fn = WIDGETS[widget_id]
        if not evaluator.allowed(capability):
            continue
        data = fn(business, scope, template)
        if data is not None:
            out.append({'id': widget_id, 'items': [], **data})
    return out
