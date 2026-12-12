"""Follow-up reminders, overdue alerts, escalation and daily summaries.

Run by Celery beat (tasks.crm_follow_up_alerts every 5 minutes,
tasks.crm_daily_summaries hourly). Each alert is first written as a CrmAlert
row; unique constraints make a second scan a no-op, so nobody gets the same
alert twice. The row is also the in-app copy (the mobile app has no push
yet). Delivery is Web Push through the existing LeadPulse path, only to
people who may see the follow-up (access.allowed_recipients), and the number
of devices reached is recorded - an alert with no devices is still in-app.
"""
import logging
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from .. import push
from ..models import CrmAlert, CrmSettings, DepartmentMembership, FollowUp, PushSubscription
from ..platform import access
from .followups import business_zone, day_bounds

logger = logging.getLogger(__name__)

REMINDER_WINDOW = timedelta(days=1)    # a reminder older than this is not worth sending
OVERDUE_WINDOW = timedelta(days=7)     # old backlog (e.g. migrated dates) does not flood people


def _settings(business_id, cache):
    if business_id not in cache:
        cache[business_id] = CrmSettings.objects.filter(business_id=business_id).first() or CrmSettings(
            business_id=business_id)
    return cache[business_id]


def _curators(business):
    from accounts.models import TenantMembership
    ids = set(TenantMembership.objects.filter(tenant_id=business.tenant_id, is_active=True,
                                              role__in=('OWNER', 'ADMIN')).values_list('user_id', flat=True))
    return ids | {business.tenant.owner_id}


def _record(business, user_id, kind, title, body, follow_up=None, scheduled_for=None, period=None):
    """Create the alert unless it exists. Returns the new alert or None."""
    try:
        with transaction.atomic():
            return CrmAlert.objects.create(business=business, user_id=user_id, kind=kind, follow_up=follow_up,
                                           scheduled_for=scheduled_for, period=period, title=title[:150],
                                           body=body[:500])
    except IntegrityError:
        return None


def deliver(alert):
    """Push one alert once. Never raises: the in-app copy is the fallback."""
    with transaction.atomic():
        alert = CrmAlert.objects.select_for_update(skip_locked=True).filter(pk=alert.pk,
                                                                            push_attempted_at__isnull=True).first()
        if alert is None:
            return 0
        alert.push_attempted_at = timezone.now()
        alert.save(update_fields=['push_attempted_at'])
    record = alert.follow_up
    if record is not None and not access.allowed_recipients(alert.business, [alert.user_id], record):
        return 0
    page = 'install' if alert.kind == 'WEBSITE' else 'follow_ups'
    payload = {'title': alert.title, 'body': alert.body, 'urgency': 'MEDIUM',
               'url': f'/receptionist.html?business={alert.business_id}&page={page}'}
    delivered = 0
    for sub in PushSubscription.objects.filter(business_id=alert.business_id, user_id=alert.user_id):
        try:
            delivered += bool(push.dispatch_push(sub, payload))
        except push.TransientPushError:
            logger.info('Push service busy for alert %s', alert.pk)
        except Exception:
            logger.exception('Push failed for alert %s', alert.pk)
    CrmAlert.objects.filter(pk=alert.pk).update(devices_delivered=delivered)
    return delivered


def _recipients(fu, escalation=False):
    business = fu.business
    if escalation:
        ids = _curators(business)
        if fu.department_id:
            ids |= set(DepartmentMembership.objects.filter(department_id=fu.department_id, role='MANAGER')
                       .values_list('user_id', flat=True))
    elif fu.assigned_to_id:
        ids = {fu.assigned_to_id}
    else:
        ids = _curators(business)
    return access.allowed_recipients(business, ids, fu)


def _when(fu):
    zone = business_zone(fu.business)
    return fu.due_at.astimezone(zone).strftime('%d %b %H:%M')


def scan(now=None):
    """One pass: reminders, overdue alerts, escalations. Returns counts."""
    now = now or timezone.now()
    created = {'REMINDER': 0, 'OVERDUE': 0, 'ESCALATION': 0}
    new_alerts, cache = [], {}
    base = FollowUp.objects.filter(status='OPEN').select_related('business__tenant', 'assigned_to')

    for fu in base.filter(remind_at__lte=now, remind_at__gt=now - REMINDER_WINDOW):
        for uid in _recipients(fu):
            alert = _record(fu.business, uid, 'REMINDER', f'Reminder: {fu.title}', f'Due {_when(fu)}.',
                            follow_up=fu, scheduled_for=fu.remind_at)
            if alert:
                created['REMINDER'] += 1
                new_alerts.append(alert)

    for fu in base.filter(due_at__lt=now, due_at__gt=now - OVERDUE_WINDOW):
        settings = _settings(fu.business_id, cache)
        if settings.overdue_alerts:
            for uid in _recipients(fu):
                alert = _record(fu.business, uid, 'OVERDUE', f'Overdue: {fu.title}', f'Was due {_when(fu)}.',
                                follow_up=fu, scheduled_for=fu.due_at)
                if alert:
                    created['OVERDUE'] += 1
                    new_alerts.append(alert)
        hours = settings.escalate_after_hours
        if hours and fu.due_at < now - timedelta(hours=hours):
            who = (fu.assigned_to.get_full_name() or fu.assigned_to.username) if fu.assigned_to else 'nobody'
            for uid in _recipients(fu, escalation=True):
                alert = _record(fu.business, uid, 'ESCALATION', f'Still overdue: {fu.title}',
                                f'Due {_when(fu)}, assigned to {who}, not done after {hours} hours.',
                                follow_up=fu, scheduled_for=fu.due_at)
                if alert:
                    created['ESCALATION'] += 1
                    new_alerts.append(alert)

    for alert in new_alerts:
        deliver(alert)
    return created


def daily_summaries(now=None):
    """Once per business-local day, at the business's chosen hour, a summary
    to each person with overdue or due-today follow-ups assigned to them."""
    from accounts.models import TenantMembership
    now = now or timezone.now()
    sent = 0
    for settings in CrmSettings.objects.filter(daily_summary=True).select_related('business__tenant'):
        business = settings.business
        local = now.astimezone(business_zone(business))
        if local.hour != settings.daily_summary_hour:
            continue
        start, end = day_bounds(business, now)
        members = set(TenantMembership.objects.filter(tenant_id=business.tenant_id, is_active=True)
                      .values_list('user_id', flat=True)) | {business.tenant.owner_id}
        users = get_user_model().objects.filter(pk__in=access.allowed_recipients(business, members))
        for user in users:
            uid = user.pk
            scope = access.scope_for(user, business)        # count only what they may see
            mine = FollowUp.objects.filter(scope.records_q(), business=business, status='OPEN', assigned_to_id=uid)
            overdue = mine.filter(due_at__lt=now).count()
            today = mine.filter(due_at__gte=now, due_at__lt=end).count()
            if not overdue and not today:
                continue
            parts = [f'{overdue} overdue' if overdue else '', f'{today} due today' if today else '']
            alert = _record(business, uid, 'DIGEST', 'Your follow-ups today', ', '.join(p for p in parts if p) + '.',
                            period=local.date())
            if alert:
                sent += 1
                deliver(alert)
    return sent


def alert_dict(a):
    return {'id': a.id, 'kind': a.kind, 'title': a.title, 'body': a.body, 'follow_up': a.follow_up_id,
            'created_at': a.created_at.isoformat(), 'read': a.read_at is not None,
            'devices_delivered': a.devices_delivered}


