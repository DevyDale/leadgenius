"""
Knowing, without anyone pressing a button, that the chat is on a business's
website - so the owner never has to "check" anything.

Three ways the chat is noticed, all ending in mark_seen():
  1. The widget reports itself the first time it loads on the business's own
     website (POST businesses/<id>/widget-seen/, see widget_seen below).
  2. "Check my website" (and the web person's install page) reads the
     homepage and finds the code.
  3. watch() runs every hour from Celery beat and reads the homepage of
     businesses that are waiting for their chat to appear (added recently,
     or with an install invite out), so a site that nobody visits yet is
     still noticed.

The first time the chat is seen, the owner and admins get a WEBSITE alert
("Your chat is on yoursite.com") and any install invites are marked done.
"""
import logging
from datetime import timedelta
from urllib.parse import urlsplit

import requests
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

WATCH_DAYS = 30                       # how long a new business is watched
WATCH_BATCH = 200                     # homepages read per hourly run at most
LAST_SEEN_EVERY = timedelta(minutes=10)  # widget reports refresh last-seen this often


def _host(url):
    try:
        host = (urlsplit(url).hostname or '').lower().rstrip('.')
    except ValueError:
        return ''
    return host[4:] if host.startswith('www.') else host


def same_site(business, url):
    """True when `url` (an Origin header or a page address) is the business's
    own website. www. and http/https are treated as the same site."""
    own = _host(business.website_url or '')
    return bool(own) and _host(url or '') == own


def html_has_chat(html, business_id):
    return 'leadgenius-widget.js' in html and f'data-business-id="{business_id}"' in html


def mark_seen(business, url, now=None):
    """Record that the chat is on the website. Returns True the first time
    (and tells the owner), False when it was already known."""
    from .models import Business, InstallInvite
    now = now or timezone.now()
    url = (url or business.website_url or '')[:2048]
    first = Business.objects.filter(pk=business.pk, chat_seen_at__isnull=True).update(
        chat_seen_at=now, chat_last_seen_at=now, chat_seen_url=url)
    if not first:
        Business.objects.filter(pk=business.pk).filter(
            Q(chat_last_seen_at__isnull=True) | Q(chat_last_seen_at__lt=now - LAST_SEEN_EVERY)
        ).update(chat_last_seen_at=now)
        return False
    business.chat_seen_at = business.chat_last_seen_at = now
    business.chat_seen_url = url
    InstallInvite.objects.filter(business_id=business.pk, completed_at__isnull=True).update(completed_at=now)
    _tell_owner(business, url)
    return True


def _tell_owner(business, url):
    from .crm import alerts
    site = _host(url) or 'your website'
    created = []
    for user_id in alerts._curators(business):
        alert = alerts._record(business, user_id, 'WEBSITE', f'Your chat is on {site}',
                               'Visitors can now chat with your assistant there. New chats appear in your Inbox.',
                               period=timezone.localdate())
        if alert:
            created.append(alert)

    def push():
        for alert in created:
            alerts.deliver(alert)
    transaction.on_commit(push)


def check(business):
    """Read the homepage now. Returns {'found': bool, 'reason': str}."""
    from .safe_fetch import fetch_html
    if not business.website_url:
        return {'found': False, 'reason': 'no_website'}
    try:
        html = fetch_html(business.website_url, 'LeadGeniusInstaller/1.0')
    except (requests.RequestException, ValidationError, ValueError):
        return {'found': False, 'reason': 'unreachable'}
    if html_has_chat(html, business.pk):
        mark_seen(business, business.website_url)
        return {'found': True, 'reason': ''}
    return {'found': False, 'reason': 'not_seen'}


def waiting(now=None):
    """Businesses whose chat has not been seen yet and that are still worth
    watching: added in the last WATCH_DAYS, or with an unexpired invite."""
    from .models import Business, InstallInvite
    now = now or timezone.now()
    since = now - timedelta(days=WATCH_DAYS)
    invited = InstallInvite.objects.filter(created_at__gte=since, completed_at__isnull=True).values('business_id')
    return (Business.objects.filter(chat_seen_at__isnull=True).exclude(website_url='').exclude(status='PAUSED')
            .filter(Q(created_at__gte=since) | Q(pk__in=invited))
            .exclude(website_connection__state='CONNECTED')
            .order_by('-created_at'))


def watch(now=None):
    """One hourly pass. Returns counts."""
    checked = found = 0
    for business in waiting(now)[:WATCH_BATCH]:
        checked += 1
        try:
            found += check(business)['found']
        except Exception:  # one bad site never stops the rest
            logger.exception('Install watch failed for business %s', business.pk)
    return {'checked': checked, 'found': found}
