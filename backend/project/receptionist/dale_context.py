"""
What Dale can see: a short, read-only snapshot of the signed-in user's
account at the moment they ask (dale_guide.answer puts it in the prompt).

Dale is the in-app guide, so it must know what is actually going on - is the
receptionist live, did the website finish learning, is the chat on the site,
what is waiting in the inbox - to answer "why isn't my bot answering?" or
"what should I do next?" from facts instead of generalities.

Rules:
* Only businesses the user can open (accessible tenants), and only records
  their role and location/department scope let them see (platform/access.py)
  - the same numbers the Home dashboard shows them.
* Counts, states and a few short labels (lead names, gap questions) the user
  can already see in the app. No message bodies, contact details, billing,
  credentials or other users' data.
* Read-only: building it changes nothing. A section that fails is left out,
  so Dale still answers from the rest.
"""
import logging
from datetime import timedelta

from django.utils import timezone

from accounts.tenancy import accessible_tenants

logger = logging.getLogger(__name__)

MAX_BUSINESSES = 10

# Dashboard widget links -> where that is in the menu.
_WHERE = {
    'inbox': 'Inbox', 'leads': 'Customer opportunities', 'follow_ups': 'Tasks & reminders',
    'knowledge': 'Business information', 'approvals': 'Settings > AI approvals', 'requests': 'Table requests',
    'customer_requests': 'Customer support requests', 'sales': 'Sales', 'reports': 'Performance',
}
MAX_CHARS = 3500

_STATUS = {
    'DRAFT': 'not live yet (not answering customers)',
    'CRAWLING': 'learning from its website',
    'READY': 'ready but not live yet (not answering customers)',
    'LIVE': 'live (answering customers)',
    'PAUSED': 'paused by the team (not answering customers)',
}


def _ago(when, now):
    if not when:
        return 'never'
    minutes = int((now - when).total_seconds() // 60)
    if minutes < 2:
        return 'just now'
    if minutes < 120:
        return f'{minutes} minutes ago'
    if minutes < 48 * 60:
        return f'{minutes // 60} hours ago'
    return f'{minutes // 1440} days ago'


def businesses_for(user):
    from .models import Business
    return Business.objects.filter(tenant__in=accessible_tenants(user)).order_by('pk')


def selected_business(user, business_id=None):
    """The business the user is looking at, if they can open it; otherwise
    their first business; None when they have none."""
    try:
        wanted = int(business_id) if business_id not in (None, '') else None
    except (TypeError, ValueError):
        wanted = None
    if wanted is not None:
        found = businesses_for(user).filter(pk=wanted).first()
        if found:
            return found
    return businesses_for(user).first()


def snapshot(user, business_id=None):
    """Plain text for the prompt, or '' when the user has no business yet."""
    businesses = list(businesses_for(user)[:MAX_BUSINESSES + 1])
    if not businesses:
        return 'The user has not added a business yet. The first step is "Add a business" on Home.'
    current = selected_business(user, business_id) or businesses[0]
    lines = []
    if len(businesses) > 1:
        names = ', '.join(f'{b.name} ({_STATUS.get(b.status, b.status).split(" (")[0]})'
                          for b in businesses[:MAX_BUSINESSES])
        more = ' and more' if len(businesses) > MAX_BUSINESSES else ''
        lines.append(f'Businesses the user can open: {names}{more}.')
    lines.append(f'Selected business (the one the user is looking at): {current.name}.')
    for section in (_setup, _progress, _receptionist, _work, _channels, _role):
        try:
            lines.extend(section(current, user))
        except Exception:  # a failing section is left out, never fatal
            logger.exception('Dale snapshot section %s failed for business %s', section.__name__, current.pk)
    text = '\n'.join(f'- {line}' for line in lines if line)
    return text[:MAX_CHARS]


def _setup(business, user):
    from .models import KnowledgeChunk
    now = timezone.now()
    out = [f'Status: {_STATUS.get(business.status, business.status)}.']
    chunks = KnowledgeChunk.objects.filter(business=business).count()
    out.append(f'Website address: {business.website_url or "none added"}.')
    if business.crawl_started_at and not business.crawl_finished_at:
        out.append(f'Learning the website right now (started {_ago(business.crawl_started_at, now)}); it usually '
                   f'takes under a minute and the business goes live by itself when it finishes.')
    elif business.crawl_error:
        out.append(f'The last attempt to learn the website failed: {business.crawl_error[:200]}. It is safe to try '
                   f'again from Business information ("Learn website") or with a corrected address.')
    out.append(f'What the receptionist knows: {chunks} pieces of business information (knowledge status '
               f'{business.get_knowledge_status_display().lower()}).' if chunks else
               'The receptionist knows nothing about this business yet, so it cannot answer customers: add a '
               'website address or information under Business information.')
    if business.status in ('DRAFT', 'READY') and chunks:
        out.append('It has information but is not live: press "Go live" on the Website chat page.')
    if business.status == 'PAUSED':
        out.append('It was paused, so customers get no AI answers until someone presses "Resume" on the Website '
                   'chat page.')
    connection = getattr(business, 'website_connection', None)
    last_chat = business.conversations.filter(channel_type='WEBSITE', origin='').order_by('-created_at') \
        .values_list('created_at', flat=True).first()
    if connection is None and last_chat:
        out.append(f'Website chat: working - customers have chatted through it (latest chat started '
                   f'{_ago(last_chat, now)}).')
    elif connection is None:
        out.append('Website chat: not on a website yet - the Website chat page gives the code or connects the '
                   'site, and "Check my website" confirms it.')
    else:
        seen = connection.last_seen_at
        if connection.state == 'CONNECTED' or seen:
            out.append(f'Website chat: installed on {connection.site_url}; last seen on the site {_ago(seen, now)}.')
        else:
            out.append(f'Website chat: code created for {connection.site_url} but not seen on the site yet - the '
                       f'snippet still needs pasting into the site, then "Check my website".')
    return out


def _progress(business, user):
    from .guide import progress
    c = progress.checklist(business, user)
    if c['complete']:
        return [f'Setup checklist: all {c["total"]} steps done.']
    todo = ', '.join(s['label'] for s in c['steps'] if not s['done'])
    return [f'Setup checklist: {c["done"]} of {c["total"]} done; still to do: {todo}.']


def _receptionist(business, user):
    persona = business.personas.filter(is_default=True).first() or business.personas.first()
    if not persona:
        return []
    return [f'Receptionist: {persona.name}, {persona.get_tone_display().lower()} tone '
            f'({business.personas.count()} bot(s) in Personality & testing). It asks customers for their name and '
            f'phone number when they need help, so the team can follow up.']


def _work(business, user):
    from .models import CustomerRequest
    from .platform import access, dashboard, entitlements
    from .agents import industries
    scope = access.scope_for(user, business)
    if scope.role is None:
        return []
    now = timezone.now()
    out = []
    today = business.conversations.filter(scope.records_q(), created_at__gte=now - timedelta(hours=24)).count()
    out.append(f'Customer conversations in the last 24 hours: {today} (on Inbox).')
    evaluator = entitlements.evaluator_for(business)
    template = industries.template_for(business)
    for widget_id in ('open_conversations', 'new_leads', 'unassigned_leads', 'overdue_follow_ups',
                      'upcoming_follow_ups', 'unanswered_questions', 'reservation_requests', 'pending_approvals'):
        capability, fn = dashboard.WIDGETS[widget_id]
        if not evaluator.allowed(capability):
            continue
        if widget_id == 'reservation_requests' and business.industry != 'restaurant':
            continue
        data = fn(business, scope, template)
        if not data:
            continue
        line = f"{data['title']}: {data['value']}"
        items = [i['label'] + (f" ({i['sub']})" if i.get('sub') else '') for i in (data.get('items') or [])[:3]]
        if items and data['value']:
            line += ' - ' + '; '.join(items)
        where = _WHERE.get(data.get('link'))
        out.append(line + (f' (on {where}).' if where else '.'))
    if scope.is_manager_role:
        from collections import Counter
        from .models import ToolExecution
        pending = Counter(ToolExecution.objects.filter(business=business, status='AWAITING_APPROVAL')
                          .values_list('tool', flat=True)[:200])
        if pending:
            kinds = ', '.join(f"{n} {t.replace('create_', '').replace('_', ' ')}" for t, n in pending.most_common(4))
            out.append(f'The AI approvals waiting are: {kinds} (each needs Approve or Reject).')
    waiting = CustomerRequest.objects.filter(business=business, status__in=('REQUESTED', 'UNDER_REVIEW')).count()
    if waiting:
        out.append(f'Customer requests waiting for a decision: {waiting} (on Customer support requests).')
    return out


def _channels(business, user):
    channels = list(business.channels.all()[:20])
    if not channels:
        return ['Other channels (email, SMS, WhatsApp, Instagram, Messenger): none connected; website chat needs none.']
    parts = []
    for c in channels:
        state = c.get_status_display().lower()
        if c.status == 'ERROR' and c.last_error:
            state += f' - {c.last_error[:120]}'
        parts.append(f'{c.get_channel_type_display()}: {state}')
    return ['Channels: ' + '; '.join(parts) + '.']


def _role(business, user):
    from . import roles
    role = roles.business_role(user, business)
    if role in roles.CURATOR_ROLES:
        return [f'The user is {role.lower()} of this business and can change its settings.']
    if role:
        return ['The user is a team member: they can work on conversations and leads but cannot change the '
                'business settings, connect the website or go live - an owner or admin does that.']
    return []
