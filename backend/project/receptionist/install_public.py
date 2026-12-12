"""
The public pages that make the website install hands-off for the owner:

  /chat/<id>-<name>/    The business's own chat page, live the moment the
                        assistant is. Works with no website at all: share it
                        on WhatsApp, Instagram, Google Business, a QR code.
  /install/<token>/     The page emailed to the owner's web person: the exact
                        steps for their platform, the code, and a check that
                        runs by itself and says "done" when the chat appears.

Both are plain server-rendered shells (escaped values only); the install
page reads /api/public/install/<token>/ for its data.
"""
import os
import re

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.html import escape
from django.utils.text import slugify
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from . import install_watch
from .installations import guides
from .models import Business, InstallInvite

TOKEN = re.compile(r'^[A-Za-z0-9_-]{16,64}$')


class _IPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class InstallReadThrottle(_IPThrottle):
    scope, rate = 'install_read', '60/min'


class InstallCheckThrottle(_IPThrottle):
    scope, rate = 'install_check', '6/min'


def base_url(request):
    return getattr(settings, 'PUBLIC_SITE_URL', '') or request.build_absolute_uri('/').rstrip('/')


def chat_path(business):
    return f'/chat/{business.pk}-{slugify(business.name)[:40] or "chat"}/'


def brand_color(business):
    connection = getattr(business, 'website_connection', None)
    color = getattr(connection, 'brand_color', '') or ''
    return color if re.fullmatch(r'#[0-9a-fA-F]{6}', color) else '#06b6d4'


def _shell(name, values):
    path = os.path.join(settings.FRONTEND_DIR, 'static/html', name)
    with open(path, encoding='utf-8') as handle:
        html = handle.read()
    for key, value in values.items():
        html = html.replace('{{' + key + '}}', escape(value))
    response = HttpResponse(html, content_type='text/html; charset=utf-8')
    from project.page_security import apply_page_headers
    apply_page_headers(response)
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    return response


def chat_page(request, pk, rest=''):
    """Only a live business shows who it is. Ids are sequential, so any
    other id (draft, paused, missing) gets the same nameless page and 404:
    walking the ids reveals nothing that isn't already public."""
    business = Business.objects.filter(pk=pk, status='LIVE').select_related('website_connection').first()
    if business is None:
        response = _shell('chat.html', {'BUSINESS_NAME': 'Chat', 'BUSINESS_ID': '', 'API_BASE': '',
                                        'BRAND': '#06b6d4', 'STATE': 'unavailable', 'WEBSITE': '',
                                        'WIDGET_VERSION': ''})
        response.status_code = 404
        return response
    return _shell('chat.html', {
        'BUSINESS_NAME': business.name,
        'BUSINESS_ID': str(business.pk),
        'API_BASE': request.build_absolute_uri('/').rstrip('/'),
        'BRAND': brand_color(business),
        'STATE': 'live',
        'WEBSITE': business.website_url or '',
        'WIDGET_VERSION': _widget_version(),
    })


def _widget_version():
    """The widget file's change time, so the chat page always loads the
    current widget instead of a copy the browser kept."""
    try:
        return str(int(os.path.getmtime(os.path.join(settings.FRONTEND_DIR, 'static/js/leadgenius-widget.js'))))
    except OSError:
        return '1'


def install_page(request, token):
    if not TOKEN.match(token or ''):
        raise Http404('No such page.')
    return _shell('install-guide.html', {})


def _invite(token):
    if not TOKEN.match(token or ''):
        raise Http404('No such page.')
    invite = get_object_or_404(InstallInvite.objects.select_related('business', 'created_by'), token=token)
    if invite.expired:
        raise Http404('This link has expired.')
    return invite


def _invite_data(request, invite):
    business = invite.business
    seen = business.chat_seen_at is not None or getattr(
        getattr(business, 'website_connection', None), 'state', '') == 'CONNECTED'
    owner = invite.created_by
    return {
        'business': business.name,
        'website': business.website_url,
        'from_name': (owner.get_full_name() or owner.first_name or '') if owner else '',
        'name': invite.name,
        'note': invite.note,
        'snippet': guides.snippet(request.build_absolute_uri('/').rstrip('/'), business.pk),
        'guide': guides.guide(invite.platform),
        'platforms': [{'id': k, 'label': v} for k, v in guides.LABELS.items()],
        'guides': {k: guides.guide(k) for k in guides.STEPS},
        'done': seen,
    }


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([InstallReadThrottle])
def invite_detail(request, token):
    invite = _invite(token)
    if invite.opened_at is None:
        InstallInvite.objects.filter(pk=invite.pk, opened_at__isnull=True).update(opened_at=timezone.now())
    response = Response(_invite_data(request, invite))
    response['Cache-Control'] = 'no-store'
    return response


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([InstallCheckThrottle])
def invite_check(request, token):
    invite = _invite(token)
    business = invite.business
    if business.chat_seen_at is not None:
        return Response({'found': True, 'reason': ''})
    result = install_watch.check(business)
    return Response(result)


def invite_email(invite, url):
    """(subject, text, html) for the email to the web person."""
    business, owner = invite.business, invite.created_by
    who = (owner.get_full_name() or owner.first_name) if owner else ''
    who = who or f'The team at {business.name}'
    hello = f'Hi {invite.name},' if invite.name else 'Hi,'
    guide = guides.guide(invite.platform)
    site = business.website_url or 'the website'
    subject = f'{who} asked you to add a chat to {business.name}\'s website'
    note = f'\n\nTheir note: "{invite.note}"' if invite.note else ''
    text = (f'{hello}\n\n{who} uses LeadGenius to answer customer questions, and would like the chat '
            f'on {site}.{note}\n\nIt is one line of code and takes about two minutes. Everything you need, '
            f'with steps for {guide["label"]}, is here:\n\n{url}\n\nThe page tells you when it is working, '
            f'and {business.name} is told automatically. The link works for {InstallInvite.EXPIRES_DAYS} days.'
            f'\n\nThank you!\nLeadGenius')
    e = escape
    note_html = f'<p style="margin:0 0 16px;color:#475569">Their note: “{e(invite.note)}”</p>' if invite.note else ''
    html = f'''<div style="font-family:Inter,Arial,sans-serif;max-width:520px;margin:0 auto;color:#0f172a">
<p style="margin:0 0 16px">{e(hello)}</p>
<p style="margin:0 0 16px">{e(who)} uses LeadGenius to answer customer questions, and would like the chat on
<b>{e(site)}</b>.</p>{note_html}
<p style="margin:0 0 20px">It is one line of code and takes about two minutes. The page below has the steps for
<b>{e(guide["label"])}</b>, the code, and tells you when it is working.</p>
<p style="margin:0 0 24px"><a href="{e(url)}" style="background:#06b6d4;color:#fff;padding:12px 20px;border-radius:10px;
text-decoration:none;font-weight:700;display:inline-block">Open the install steps</a></p>
<p style="margin:0;color:#64748b;font-size:13px">{e(business.name)} is told automatically when it is done.
The link works for {InstallInvite.EXPIRES_DAYS} days.</p></div>'''
    return subject, text, html
