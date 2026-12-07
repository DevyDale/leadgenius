"""
Phase 5 customer experience API (docs/CUSTOMER_EXPERIENCE.md §14).

Public (no LeadGenius account), under /api/public/:

    GET   b/<slug>/                                   page: profile, hours, info, forms
    GET   b/<slug>/catalogue/?kind=&category=&q=&offset=
    GET   b/<slug>/catalogue/<id>/
    POST  b/<slug>/requests/                          enquiry / booking / service request
    POST  b/<slug>/sign-in/                           send a sign-in code (same answer for any contact)
    POST  b/<slug>/sign-in/confirm/                   code or link -> customer access token
    GET   images/<id>/                                published images only

Customer (header X-Customer-Token, scoped to one business):

    GET   b/<slug>/portal/                            own requests, conversations, updates
    POST  b/<slug>/portal/sign-out/
    PATCH b/<slug>/portal/profile/                    name (portal access)
    POST  b/<slug>/portal/contacts/                   add an email/phone (unverified)
    GET|PUT b/<slug>/portal/preferences/              service/marketing consent per channel
    GET   b/<slug>/portal/requests/<reference>/
    POST  b/<slug>/portal/requests/<reference>/cancel/
    GET   b/<slug>/portal/conversations/<id>/
    POST  b/<slug>/portal/conversations/<id>/messages/
    POST  b/<slug>/portal/privacy/                    ask the business for a copy / erasure

Workspace (BusinessViewSet, ExperienceActions below): customer page settings,
images, catalogue, public information, the request queue and analytics.
Everything a business configures is checked here, never only in a client.
"""
import json
import os

from django.conf import settings
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape
from rest_framework import permissions, status
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from . import roles
from .experience import (access as customer_access, branding, images, portal, public,
                         requests as request_service, stats)
from .messaging.attachments import open_stored
from .models import AISettingsChange, CustomerRequest, CustomerRequestEvent, KnowledgeEntry, PublicImage

MANAGERS_ONLY = 'Only the business owner or an admin can change the customer page.'


def _err(message, http_status=400, code=None, fields=None):
    body = {'error': message}
    if code:
        body['code'] = code
    if fields:
        body['fields'] = fields
    return Response(body, status=http_status)


# ── throttles: per IP (and per business where it matters) ─────────────────

class _IPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class PublicReadThrottle(_IPThrottle):
    scope, rate = 'cx_read', '120/min'


class SubmitMinuteThrottle(_IPThrottle):
    scope, rate = 'cx_submit_min', '5/min'


class SubmitHourThrottle(_IPThrottle):
    scope, rate = 'cx_submit_hour', '20/hour'


class SignInThrottle(_IPThrottle):
    scope, rate = 'cx_sign_in', '10/hour'


class CodeThrottle(_IPThrottle):
    scope, rate = 'cx_code', '20/hour'


class PortalThrottle(_IPThrottle):
    scope, rate = 'cx_portal', '120/min'


class PortalWriteThrottle(_IPThrottle):
    scope, rate = 'cx_portal_write', '15/min'


def _ip(request):
    return request.META.get('REMOTE_ADDR', '')


def _page(slug, request):
    found = public.resolve(slug, getattr(request, 'user', None))
    if found is None:
        raise Http404('No such page.')
    return found


def _portal_url(request, row):
    base = settings.PUBLIC_SITE_URL or request.build_absolute_uri('/').rstrip('/')
    return f'{base}/b/{row.slug}/portal'


# ── public page ──────────────────────────────────────────────────────────

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
def page(request, slug):
    business, row = _page(slug, request)
    if row.published:
        stats.record_view(business, 'PAGE_VIEW', _ip(request))
    return Response(public.profile(business, row))


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
def catalogue(request, slug):
    business, row = _page(slug, request)
    return Response(public.catalogue(business, row, request.query_params))


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
def catalogue_item(request, slug, entry_id):
    business, row = _page(slug, request)
    item = public.catalogue_item(business, row, entry_id)
    if item is None:
        raise Http404('No such item.')
    if row.published:
        stats.record_view(business, 'ITEM_VIEW', _ip(request), ref=item['id'])
    return Response(item)


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
def public_image(request, image_id):
    image = PublicImage.objects.select_related('entry').filter(pk=image_id).first()
    if image is None or not public.image_visible(image):
        raise Http404('No such image.')
    handle = open_stored(image.file)
    if handle is None:
        raise Http404('No such image.')
    response = FileResponse(handle, content_type=image.content_type)
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = "default-src 'none'"
    response['Cache-Control'] = 'public, max-age=3600'
    return response


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([SubmitMinuteThrottle, SubmitHourThrottle])
def submit_request(request, slug):
    business, row = _page(slug, request)
    if not row.published:
        return _err('This page is not published yet, so it cannot take requests.', 409, 'not_published')
    data = request.data
    files = []
    if hasattr(request, 'FILES') and request.FILES:
        files = request.FILES.getlist('attachments')
    if 'payload' in data and isinstance(data.get('payload'), str):    # multipart: JSON in "payload" + files
        try:
            data = json.loads(data['payload'])
        except ValueError:
            return _err('The form could not be read.')
    if not isinstance(data, dict):
        return _err('The form could not be read.')
    if (data.get('website') or '').strip() if isinstance(data.get('website'), str) else data.get('website'):
        return _err('The form could not be submitted.', code='rejected')     # honeypot field filled by a bot
    existing_access = customer_access.from_request(request, business)
    try:
        item, created = request_service.submit(business, row, data, files, access=existing_access)
    except request_service.RequestError as exc:
        return _err(exc.message, exc.status, exc.code, exc.fields)
    if not created and (existing_access is None or existing_access.request_id != item.pk):
        # A retried submission (same idempotency key): no second token for an
        # old request, and nothing about it is shown again.
        from django.utils import timezone
        if (timezone.now() - item.created_at).total_seconds() > 3600:
            return _err('This form was already submitted.', 409, 'duplicate')
    body = {'request': request_service.customer_dict(item), 'created': created,
            'message': _acknowledgement(item, row)}
    if existing_access is not None and existing_access.scope == 'PORTAL':
        body['access'] = None                         # they already have portal access
    else:
        token, access_row = customer_access.issue(business, 'REQUEST', 'SUBMISSION', customer=item.customer,
                                                  request=item)
        body['access'] = {'token': token, 'scope': 'REQUEST', 'expires_at': access_row.expires_at.isoformat()}
    return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _acknowledgement(item, row):
    """True to what happened: recorded and passed to the team - never "booked"."""
    what = {'ENQUIRY': 'enquiry', 'BOOKING': 'booking request', 'APPOINTMENT': 'appointment request',
            'SERVICE': 'service request'}[item.kind]
    text = (f'Your {what} was received (reference {item.reference}) and passed to the team.')
    if item.kind != 'ENQUIRY':
        text += ' It is not confirmed yet: you will see here when the business accepts or declines it.'
    if row.acknowledgement_note:
        text += f' {row.acknowledgement_note}'
    return text


# ── sign-in ──────────────────────────────────────────────────────────────

GENERIC_SIGN_IN = ('If this email address or phone number belongs to a customer of {name}, a sign-in code is on its '
                   'way. It expires in 30 minutes.')


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([SignInThrottle])
def sign_in(request, slug):
    business, row = _page(slug, request)
    if not row.portal_enabled:
        return _err('This business does not offer customer sign-in.', 409, 'portal_off')
    if not public._can_send_codes(business):
        return _err('This business cannot send sign-in codes yet. Use the link you got when you sent your request, '
                    'or contact the business.', 409, 'no_channel')
    try:
        ticket = customer_access.start_sign_in(business, request.data.get('contact'), _portal_url(request, row))
    except customer_access.AccessError as exc:
        return _err(exc.message, exc.status, exc.code)
    return Response({'ticket': ticket, 'message': GENERIC_SIGN_IN.format(name=row.display_name or business.name)})


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([CodeThrottle])
def sign_in_confirm(request, slug):
    business, row = _page(slug, request)
    if not row.portal_enabled:
        return _err('This business does not offer customer sign-in.', 409, 'portal_off')
    try:
        if request.data.get('link_token'):
            token, access_row = customer_access.confirm_link(business, str(request.data['link_token'])[:100])
        else:
            token, access_row = customer_access.confirm_code(business, str(request.data.get('ticket') or '')[:500],
                                                             str(request.data.get('code') or '')[:12])
    except customer_access.AccessError as exc:
        return _err(exc.message, exc.status, exc.code)
    return Response({'access': {'token': token, 'scope': 'PORTAL', 'expires_at': access_row.expires_at.isoformat()}})


# ── portal ───────────────────────────────────────────────────────────────

def _access(request, slug, portal_only=False):
    business, row = _page(slug, request)
    found = customer_access.from_request(request, business)
    if found is None:
        return business, row, None, _err('Your access has ended. Sign in again, or use the link from your request.',
                                         401, 'no_access')
    if portal_only and found.scope != 'PORTAL':
        return business, row, None, _err('Sign in to your customer page to do this.', 403, 'portal_required')
    return business, row, found, None


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalThrottle])
def portal_home(request, slug):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    stats.record_view(business, 'PORTAL_VIEW', _ip(request))
    return Response(portal.overview(found, business))


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalThrottle])
def portal_sign_out(request, slug):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    customer_access.revoke(found, 'signed_out')
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['PATCH'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_profile(request, slug):
    business, row, found, error = _access(request, slug, portal_only=True)
    if error:
        return error
    name = request.data.get('name')
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
        return _err('Enter your name (up to 150 characters).', fields={'name': 'Required.'})
    from .customers import identity
    customer = found.customer
    if customer.display_name != name.strip():
        customer.display_name = name.strip()
        customer.save(update_fields=['display_name', 'updated_at'])
        identity.record_event(customer, 'UPDATED', None, fields=['display_name'], by='customer_portal')
    return Response(portal.overview(found, business)['customer'])


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_contacts(request, slug):
    business, row, found, error = _access(request, slug, portal_only=True)
    if error:
        return error
    from .customers import identity
    kind = request.data.get('kind')
    if kind not in ('EMAIL', 'PHONE'):
        return _err('Choose email or phone.', fields={'kind': 'Choose EMAIL or PHONE.'})
    if found.customer.contacts.count() >= 10:
        return _err('You already have 10 contacts. Ask the business to remove old ones.', 409, 'too_many')
    try:
        contact, created = identity.add_contact(found.customer, kind, str(request.data.get('value') or '')[:254],
                                                source='CUSTOMER_PAGE')
    except identity.IdentityError as exc:
        return _err(exc.message, exc.status, exc.code)
    return Response({'kind': contact.kind, 'value': contact.value, 'verified': contact.verified,
                     'note': 'Added. It is unverified until you sign in with a code sent to it.'},
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(['GET', 'PUT'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_preferences(request, slug):
    business, row, found, error = _access(request, slug, portal_only=True)
    if error:
        return error
    if request.method == 'PUT':
        try:
            with transaction.atomic():
                portal.set_preferences(found.customer, request.data)
        except portal.PortalError as exc:
            return _err(exc.message, exc.status, exc.code)
    return Response(portal.preferences(found.customer))


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalThrottle])
def portal_request(request, slug, reference):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    item = portal.get_request(found, reference)
    if item is None:
        return _err('Not found.', 404, 'not_found')
    return Response(request_service.customer_dict(item))


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_request_cancel(request, slug, reference):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    item = portal.get_request(found, reference)
    if item is None:
        return _err('Not found.', 404, 'not_found')
    reason = request.data.get('reason') or ''
    if not isinstance(reason, str) or len(reason) > 1000:
        return _err('The reason must be text of up to 1000 characters.')
    try:
        with transaction.atomic():
            locked = CustomerRequest.objects.select_for_update().get(pk=item.pk)
            request_service.cancel_by_customer(locked, reason)
    except request_service.RequestError as exc:
        return _err(exc.message, exc.status, exc.code)
    return Response(request_service.customer_dict(CustomerRequest.objects.get(pk=item.pk)))


@api_view(['GET', 'POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_conversation(request, slug, conversation_id):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    conversation = portal.get_conversation(found, conversation_id)
    if conversation is None:
        return _err('Not found.', 404, 'not_found')
    name = row.display_name or business.name
    if request.method == 'POST':
        try:
            portal.post_message(found, conversation, request.data.get('message'))
        except portal.PortalError as exc:
            return _err(exc.message, exc.status, exc.code)
        conversation.refresh_from_db()
        return Response(portal.conversation_dict(conversation, name), status=status.HTTP_201_CREATED)
    return Response(portal.conversation_dict(conversation, name))


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
def portal_privacy(request, slug):
    """Ask the business for a copy of their data or to erase it. The business
    must act on it (export/erase are owner/admin actions on the profile)."""
    business, row, found, error = _access(request, slug, portal_only=True)
    if error:
        return error
    kind = request.data.get('kind')
    if kind not in ('EXPORT', 'ERASE'):
        return _err('Choose EXPORT (a copy of your data) or ERASE (delete your data).')
    note = request.data.get('note') or ''
    if not isinstance(note, str) or len(note) > 1000:
        return _err('The note must be text of up to 1000 characters.')
    from datetime import timedelta
    from django.utils import timezone
    from .customers import identity
    from .models import CustomerEvent, FollowUp
    customer = found.customer
    if CustomerEvent.objects.filter(customer=customer, action='PRIVACY_REQUEST',
                                    created_at__gte=timezone.now() - timedelta(days=1)).exists():
        return _err('You already sent a privacy request today. The business will reply.', 409, 'duplicate')
    with transaction.atomic():
        identity.record_event(customer, 'PRIVACY_REQUEST', None, kind=kind, note=note.strip()[:1000])
        FollowUp.objects.create(business=business, customer=customer, kind='TASK', source='PAGE',
                                title=('Privacy request: ' + ('send the customer a copy of their data' if kind == 'EXPORT'
                                                              else 'erase the customer\'s data'))[:200],
                                description=note.strip()[:2000], due_at=timezone.now() + timedelta(days=7),
                                priority='HIGH')
    return Response({'message': f'Your request was sent to {row.display_name or business.name}. They are '
                                f'responsible for answering it; LeadGenius does not erase data on its own.'},
                    status=status.HTTP_201_CREATED)


# ── the customer page itself (HTML shell) ────────────────────────────────

def page_shell(request, slug, rest=''):
    """Serves customer.html for /b/<slug>/... with the page title filled in
    server-side (escaped). Unknown or unpublished pages still get the shell;
    the API answers 404 and the page says so."""
    path = os.path.join(settings.FRONTEND_DIR, 'static/html/customer.html')
    with open(path, encoding='utf-8') as handle:
        html = handle.read()
    from .models import CustomerExperienceSettings
    row = CustomerExperienceSettings.objects.select_related('business').filter(slug=slug, published=True).first() \
        if branding.SLUG.match(slug or '') else None
    title = escape((row.display_name or row.business.name) if row else 'LeadGenius')
    description = escape((row.tagline or row.about[:150]) if row else '')
    html = html.replace('{{PAGE_TITLE}}', title).replace('{{PAGE_DESCRIPTION}}', description)
    response = HttpResponse(html, content_type='text/html; charset=utf-8')
    from project.page_security import apply_page_headers
    apply_page_headers(response)
    return response


# ── workspace (mixed into BusinessViewSet) ───────────────────────────────

class ExperienceActions:

    def _cx_scope(self, business):
        from .platform import access
        return access.scope_for(self.request.user, business)

    def _cx_manager(self, business):
        return roles.can_curate_knowledge(self.request.user, business)

    def _cx_require(self, business):
        from .platform import entitlements
        entitlements.require(business, 'customer_experience')

    def _cx_audit(self, business, action_name, detail):
        AISettingsChange.objects.create(business=business, user=self.request.user, action=action_name, detail=detail)

    # settings and branding

    @action(detail=True, methods=['get', 'patch'], url_path='customer-experience')
    def customer_experience(self, request, pk=None):
        business = self.get_object()
        self._cx_require(business)
        row = branding.for_business(business)
        if request.method == 'PATCH':
            if not self._cx_manager(business):
                return _err(MANAGERS_ONLY, 403)
            try:
                changed = branding.apply(row, request.data, request.user)
            except branding.SettingsError as exc:
                return _err('Please check the highlighted fields.', fields=exc.errors)
            if changed:
                publish = 'published' in changed
                self._cx_audit(business, 'EXPERIENCE_PUBLISHED' if publish else 'EXPERIENCE_UPDATED',
                               {'fields': sorted(set(changed)), **({'published': row.published} if publish else {})})
        payload = branding.payload(row, business)
        payload['can_manage'] = self._cx_manager(business)
        payload['sign_in_available'] = public._can_send_codes(business)
        payload['public_counts'] = {
            'catalogue': business.knowledge_entries.filter(is_public=True, kind__in=public.CATALOGUE_KINDS).count(),
            'info': business.knowledge_entries.filter(is_public=True, kind__in=public.INFO_KINDS).count()}
        return Response(payload)

    @action(detail=True, methods=['post', 'delete'], url_path=r'customer-experience/(?P<role>logo|cover)')
    def customer_experience_image(self, request, pk=None, role=None):
        business = self.get_object()
        self._cx_require(business)
        if not self._cx_manager(business):
            return _err(MANAGERS_ONLY, 403)
        row = branding.for_business(business)
        old = getattr(row, role)
        if request.method == 'POST':
            upload = request.FILES.get('image')
            if upload is None:
                return _err('Choose an image.')
            try:
                image = images.store(business, role.upper(), upload, request.user,
                                     alt_text=str(request.data.get('alt_text') or '')[:200])
            except images.ImageError as exc:
                return _err(str(exc))
            setattr(row, role, image)
        else:
            setattr(row, role, None)
        row.save(update_fields=[role, 'updated_at'])
        if old is not None:
            images.delete(old)
        self._cx_audit(business, 'EXPERIENCE_UPDATED', {'fields': [role]})
        return Response(branding.payload(row, business))

    @action(detail=True, methods=['get'], url_path=r'public-images/(?P<image_id>[0-9]+)')
    def public_image_preview(self, request, pk=None, image_id=None):
        """Members see images before they are published (the page preview)."""
        business = self.get_object()
        image = get_object_or_404(PublicImage, pk=image_id, business=business)
        handle = open_stored(image.file)
        if handle is None:
            return Response({'error': 'This image is no longer available.'}, status=status.HTTP_404_NOT_FOUND)
        response = FileResponse(handle, content_type=image.content_type)
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'private, no-store'
        return response

    @action(detail=True, methods=['get'], url_path='customer-experience/analytics')
    def customer_experience_analytics(self, request, pk=None):
        business = self.get_object()
        self._cx_require(business)
        try:
            days = min(365, max(7, int(request.query_params.get('days') or 30)))
        except ValueError:
            days = 30
        return Response(stats.summary(business, self._cx_scope(business), days))

    # catalogue (products and services are Knowledge Centre entries)

    def _catalogue_row(self, entry):
        data = public._item(entry, True)
        data.update({'is_public': entry.is_public, 'sort_order': entry.sort_order, 'data': entry.data or {},
                     'status': entry.source.status if entry.source_id else '',
                     'updated_at': entry.updated_at.isoformat()})
        return data

    @action(detail=True, methods=['get', 'post'], url_path='catalogue')
    def catalogue(self, request, pk=None):
        business = self.get_object()
        self._cx_require(business)
        if request.method == 'POST':
            kind = request.data.get('kind')
            if kind not in public.CATALOGUE_KINDS:
                return _err('Choose PRODUCT or SERVICE.', fields={'kind': 'Choose PRODUCT or SERVICE.'})
            if request.data.get('is_public') and not self._cx_manager(business):
                return _err('Only the business owner or an admin can publish items.', 403)
            response = self._save_entry(business, {'kind': kind, 'title': request.data.get('title', ''),
                                                   'body': request.data.get('body', ''),
                                                   'data': request.data.get('data') or {}})
            if response.status_code >= 300 and response.status_code != 503:
                return response
            entry = business.knowledge_entries.get(pk=(response.data.get('entry') or {})['id'])
            error = self._apply_catalogue_fields(business, entry, request.data)
            if error:
                return error
            return Response(self._catalogue_row(entry), status=status.HTTP_201_CREATED)
        qs = business.knowledge_entries.filter(kind__in=public.CATALOGUE_KINDS).select_related('source')
        params = request.query_params
        if params.get('kind') in public.CATALOGUE_KINDS:
            qs = qs.filter(kind=params['kind'])
        if params.get('category'):
            qs = qs.filter(category=params['category'][:100])
        if params.get('public') in ('1', '0'):
            qs = qs.filter(is_public=params['public'] == '1')
        if params.get('q'):
            from django.db.models import Q
            q = params['q'][:100]
            qs = qs.filter(Q(title__icontains=q) | Q(body__icontains=q) | Q(category__icontains=q))
        try:
            offset = max(0, int(params.get('offset') or 0))
        except ValueError:
            offset = 0
        total = qs.count()
        rows = list(qs.order_by('sort_order', 'category', 'title').prefetch_related('images')[offset:offset + 50])
        categories = sorted({c for c in business.knowledge_entries.filter(kind__in=public.CATALOGUE_KINDS)
                            .values_list('category', flat=True) if c})
        return Response({'results': [self._catalogue_row(e) for e in rows], 'count': total,
                         'next_offset': offset + 50 if offset + 50 < total else None, 'categories': categories,
                         'can_publish': self._cx_manager(business)})

    def _apply_catalogue_fields(self, business, entry, data):
        fields, errors = [], {}
        if 'category' in data:
            value = data['category']
            if not isinstance(value, str) or len(value.strip()) > 100:
                errors['category'] = 'At most 100 characters.'
            else:
                entry.category = value.strip()
                fields.append('category')
        if 'sort_order' in data:
            try:
                entry.sort_order = max(-10000, min(10000, int(data['sort_order'])))
                fields.append('sort_order')
            except (TypeError, ValueError):
                errors['sort_order'] = 'Must be a whole number.'
        if 'is_public' in data:
            if not isinstance(data['is_public'], bool):
                errors['is_public'] = 'Must be true or false.'
            elif data['is_public'] != entry.is_public:
                if not self._cx_manager(business):
                    return _err('Only the business owner or an admin can publish or unpublish items.', 403)
                entry.is_public = data['is_public']
                fields.append('is_public')
        if errors:
            return _err('Please check the highlighted fields.', fields=errors)
        if fields:
            KnowledgeEntry.objects.filter(pk=entry.pk).update(**{f: getattr(entry, f) for f in fields})
            self._cx_audit(business, 'CATALOGUE_UPDATED', {'entry': entry.pk, 'fields': fields,
                                                           **({'is_public': entry.is_public} if 'is_public' in fields
                                                              else {})})
        return None

    @action(detail=True, methods=['get', 'patch'], url_path=r'catalogue/(?P<entry_id>[0-9]+)')
    def catalogue_detail(self, request, pk=None, entry_id=None):
        business = self.get_object()
        self._cx_require(business)
        entry = get_object_or_404(KnowledgeEntry.objects.select_related('source'), pk=entry_id, business=business,
                                  kind__in=public.CATALOGUE_KINDS)
        if request.method == 'PATCH':
            if {'title', 'body', 'data'} & set(request.data):
                response = self._save_entry(business, {
                    'kind': entry.kind, 'title': request.data.get('title', entry.title),
                    'body': request.data.get('body', entry.body),
                    'data': request.data.get('data', entry.data or {})}, entry=entry)
                if response.status_code >= 300 and response.status_code != 503:
                    return response
                entry.refresh_from_db()
            error = self._apply_catalogue_fields(business, entry, request.data)
            if error:
                return error
            entry.refresh_from_db()
        return Response(self._catalogue_row(entry))

    @action(detail=True, methods=['post'], url_path=r'catalogue/(?P<entry_id>[0-9]+)/images')
    def catalogue_images(self, request, pk=None, entry_id=None):
        business = self.get_object()
        self._cx_require(business)
        entry = get_object_or_404(KnowledgeEntry, pk=entry_id, business=business, kind__in=public.CATALOGUE_KINDS)
        if entry.images.count() >= images.MAX_ITEM_IMAGES:
            return _err(f'An item can have up to {images.MAX_ITEM_IMAGES} images.', 409)
        upload = request.FILES.get('image')
        if upload is None:
            return _err('Choose an image.')
        try:
            image = images.store(business, 'ITEM', upload, request.user, entry=entry,
                                 alt_text=str(request.data.get('alt_text') or '')[:200])
        except images.ImageError as exc:
            return _err(str(exc))
        self._cx_audit(business, 'CATALOGUE_UPDATED', {'entry': entry.pk, 'image_added': image.pk})
        return Response(branding.image_ref(image), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'catalogue/images/(?P<image_id>[0-9]+)')
    def catalogue_image_detail(self, request, pk=None, image_id=None):
        business = self.get_object()
        self._cx_require(business)
        image = get_object_or_404(PublicImage, pk=image_id, business=business, role='ITEM')
        if request.method == 'DELETE':
            entry_id = image.entry_id
            images.delete(image)
            self._cx_audit(business, 'CATALOGUE_UPDATED', {'entry': entry_id, 'image_removed': int(image_id)})
            return Response(status=status.HTTP_204_NO_CONTENT)
        alt = request.data.get('alt_text')
        if not isinstance(alt, str) or len(alt) > 200:
            return _err('Alt text must be up to 200 characters.')
        image.alt_text = alt.strip()
        image.save(update_fields=['alt_text'])
        return Response(branding.image_ref(image))

    # public information (hours, location, policies, FAQs, ...)

    @action(detail=True, methods=['get'], url_path='public-info')
    def public_info(self, request, pk=None):
        business = self.get_object()
        self._cx_require(business)
        rows = business.knowledge_entries.filter(kind__in=public.INFO_KINDS).order_by('kind', 'sort_order', 'title')
        return Response({'results': [{'id': e.pk, 'kind': e.kind, 'kind_label': e.get_kind_display(), 'title': e.title,
                                      'is_public': e.is_public, 'sort_order': e.sort_order} for e in rows],
                         'can_publish': self._cx_manager(business)})

    @action(detail=True, methods=['patch'], url_path=r'public-info/(?P<entry_id>[0-9]+)')
    def public_info_detail(self, request, pk=None, entry_id=None):
        business = self.get_object()
        self._cx_require(business)
        if not self._cx_manager(business):
            return _err('Only the business owner or an admin can choose what is public.', 403)
        entry = get_object_or_404(KnowledgeEntry, pk=entry_id, business=business, kind__in=public.INFO_KINDS)
        error = self._apply_catalogue_fields(business, entry, {k: v for k, v in request.data.items()
                                                               if k in ('is_public', 'sort_order')})
        if error:
            return error
        entry.refresh_from_db()
        return Response({'id': entry.pk, 'kind': entry.kind, 'title': entry.title, 'is_public': entry.is_public,
                         'sort_order': entry.sort_order})

    # request queue

    def _requests_qs(self, business):
        scope = self._cx_scope(business)
        return CustomerRequest.objects.filter(business=business).filter(scope.records_q()).select_related(
            'item', 'decided_by')

    @action(detail=True, methods=['get'], url_path='customer-requests')
    def customer_requests(self, request, pk=None):
        business = self.get_object()
        self._cx_require(business)
        qs = self._requests_qs(business)
        params = request.query_params
        if params.get('status') in dict(CustomerRequest.STATUS_CHOICES):
            qs = qs.filter(status=params['status'])
        elif params.get('status') == 'OPEN':
            qs = qs.filter(status__in=request_service.OPEN)
        if params.get('kind') in dict(CustomerRequest.KIND_CHOICES):
            qs = qs.filter(kind=params['kind'])
        if params.get('location', '').isdigit():
            qs = qs.filter(business_location_id=int(params['location']))
        if params.get('q'):
            from django.db.models import Q
            q = params['q'][:100]
            qs = qs.filter(Q(reference__iexact=q) | Q(name__icontains=q) | Q(email__icontains=q) | Q(message__icontains=q))
        try:
            offset = max(0, int(params.get('offset') or 0))
        except ValueError:
            offset = 0
        total = qs.count()
        rows = list(qs.order_by('-created_at')[offset:offset + 50])
        open_count = self._requests_qs(business).filter(status__in=request_service.OPEN).count()
        return Response({'results': [request_service.staff_dict(r) for r in rows], 'count': total,
                         'next_offset': offset + 50 if offset + 50 < total else None, 'open': open_count,
                         'note': 'Requests are not bookings. Accept one only after the business has really agreed '
                                 'to it - the customer is told.'})

    @action(detail=True, methods=['get', 'patch'], url_path=r'customer-requests/(?P<request_id>[0-9]+)')
    def customer_request_detail(self, request, pk=None, request_id=None):
        business = self.get_object()
        self._cx_require(business)
        item = get_object_or_404(self._requests_qs(business), pk=request_id)
        if request.method == 'PATCH':
            to_status = request.data.get('status')
            note = request.data.get('note') or ''
            response_note = request.data.get('response_note')
            if not isinstance(note, str) or len(note) > 1000 or (
                    response_note is not None and (not isinstance(response_note, str) or len(response_note) > 1000)):
                return _err('Notes must be text of up to 1000 characters.')
            try:
                with transaction.atomic():
                    locked = CustomerRequest.objects.select_for_update().get(pk=item.pk)
                    if to_status:
                        request_service.transition(locked, to_status, user=request.user, actor='STAFF', note=note,
                                                   response_note=response_note)
                    elif note:
                        CustomerRequestEvent.objects.create(request=locked, kind='NOTE', actor='STAFF',
                                                            user=request.user, note=note.strip()[:1000])
                    else:
                        return _err('Give a status or a note.')
            except request_service.RequestError as exc:
                return _err(exc.message, exc.status, exc.code)
            item = CustomerRequest.objects.select_related('item', 'decided_by').get(pk=item.pk)
        return Response(request_service.staff_dict(item, events=True))

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/revoke-access')
    def customer_revoke_access(self, request, pk=None, customer_id=None):
        """Sign a customer out of their customer page everywhere (owners/admins)."""
        business = self.get_object()
        if not self._cx_manager(business):
            return _err('Only the business owner or an admin can do this.', 403)
        from .models import Customer
        customer = get_object_or_404(Customer, pk=customer_id, business=business)
        count = customer_access.revoke_customer(customer, 'revoked_by_staff')
        from .customers import identity
        identity.record_event(customer, 'UPDATED', request.user, portal_access='revoked', sessions=count)
        return Response({'revoked': count})
