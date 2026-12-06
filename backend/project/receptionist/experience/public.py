"""
What the public customer page shows (docs/CUSTOMER_EXPERIENCE.md §3, §5).

The boundary is explicit: only the customer page settings and Knowledge
Centre entries someone marked public (is_public) are read here. Internal
entries, website pages, documents, staff, notes, CRM data and analytics are
never part of this payload. Every function takes a business that the caller
already resolved from the slug, so one business's page can only ever read
that business's rows.
"""
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Q
from django.utils import timezone

from ..knowledge.entries import DAYS
from . import branding, forms

CATALOGUE_KINDS = ('PRODUCT', 'SERVICE')
INFO_KINDS = ('FAQ', 'POLICY', 'HOURS', 'LOCATION', 'DELIVERY', 'PRICING', 'GENERAL')
PAGE_SIZE = 24
MAX_PAGE_SIZE = 50


def resolve(slug, user=None):
    """(business, settings) for a published page, or for an unpublished one
    when `user` belongs to the business (owner preview). None otherwise - the
    caller returns 404 either way, so an unpublished page is not revealed."""
    from ..models import CustomerExperienceSettings
    from ..platform import entitlements
    if not isinstance(slug, str) or not branding.SLUG.match(slug):
        return None
    row = (CustomerExperienceSettings.objects.select_related('business', 'business__tenant', 'logo', 'cover')
           .filter(slug=slug).first())
    if row is None or not row.business.tenant.is_active:
        return None
    business = row.business
    if not entitlements.allowed(business, 'customer_experience'):
        return None
    if row.published:
        return business, row
    if user is not None and user.is_authenticated:
        from ..roles import business_role
        if business_role(user, business):
            return business, row
    return None


def _zone(business):
    try:
        return ZoneInfo((business.profile or {}).get('timezone') or 'UTC')
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('UTC')


def _open_now(days, business):
    """True/False from the published hours, or None when today is not stated."""
    now = timezone.now().astimezone(_zone(business))
    day = DAYS[now.weekday()]
    if day not in days:
        return None
    hhmm = now.strftime('%H:%M')
    return any(p['open'] <= hhmm < p['close'] for p in days[day])


def _item(entry, show_prices, images=None):
    data = entry.data or {}
    out = {
        'id': entry.pk, 'kind': entry.kind, 'title': entry.title, 'description': entry.body,
        'category': entry.category, 'availability': data.get('availability', ''),
        'duration': data.get('duration', ''), 'specs': data.get('specs', []),
        'variants': [{k: v for k, v in variant.items() if show_prices or k != 'price'}
                     for variant in data.get('variants', [])],
        'images': [branding.image_ref(i) for i in (images if images is not None else entry.images.all())],
    }
    if show_prices:
        out.update({'price': data.get('price', ''), 'price_max': data.get('price_max', ''),
                    'currency': data.get('currency', ''), 'price_note': data.get('price_note', '')})
    else:
        out.update({'price': '', 'price_max': '', 'currency': '', 'price_note': ''})
    return out


def _info(entry):
    data = entry.data or {}
    allowed = {
        'HOURS': ('days',), 'LOCATION': ('address', 'city', 'phone', 'email', 'directions', 'map_url', 'hours_note'),
        'DELIVERY': ('areas', 'excluded_areas', 'fee', 'currency', 'fee_note', 'time'),
        'PRICING': ('items', 'currency'),
    }.get(entry.kind, ())
    return {'id': entry.pk, 'kind': entry.kind, 'title': entry.title, 'body': entry.body,
            'data': {k: data[k] for k in allowed if k in data}}


def public_entries(business):
    return business.knowledge_entries.filter(is_public=True)


def profile(business, row):
    entries = list(public_entries(business).filter(kind__in=INFO_KINDS).order_by('sort_order', 'kind', 'title'))
    hours = next((e for e in entries if e.kind == 'HOURS'), None) if row.show_hours else None
    days = (hours.data or {}).get('days', {}) if hours else {}
    catalogue = public_entries(business).filter(kind__in=CATALOGUE_KINDS)
    categories = sorted({c for c in catalogue.values_list('category', flat=True) if c})
    locations = []
    if row.show_locations:
        locations = [{'id': l.pk, 'name': l.name, 'address': l.address, 'city': l.city, 'country': l.country,
                      'phone': l.phone, 'hours': l.hours or {}}
                     for l in business.locations.filter(status='ACTIVE')]
    from ..agents import industries
    template = industries.template_for(business)
    chat_live = row.chat_enabled and business.status == 'LIVE'
    return {
        'slug': row.slug, 'published': row.published,
        'name': row.display_name or business.name, 'tagline': row.tagline, 'about': row.about,
        'welcome_message': row.welcome_message, 'industry': template.name,
        'branding': {'primary_color': row.primary_color, 'secondary_color': row.secondary_color,
                     'button_style': row.button_style, 'logo': branding.image_ref(row.logo),
                     'cover': branding.image_ref(row.cover)},
        'contact': {'phone': row.public_phone, 'email': row.public_email, 'website': row.website_url,
                    'social': row.social_links or {}},
        'hours': {'days': days, 'note': hours.body if hours else '',
                  'open_now': _open_now(days, business) if days else None} if hours else None,
        'locations': locations,
        'info': [_info(e) for e in entries if e.kind != 'HOURS'],
        'catalogue': {'products': catalogue.filter(kind='PRODUCT').count(),
                      'services': catalogue.filter(kind='SERVICE').count(), 'categories': categories},
        'offers': {
            'enquiries': row.enquiries_enabled, 'requests': row.requests_enabled, 'chat': chat_live,
            'portal': row.portal_enabled,
            # Restaurant pages also fetch b/<slug>/restaurant/ for what they take.
            'restaurant': (business.industry or 'general') == 'restaurant',
            # Customers can sign in by code only when there is a way to send it.
            'portal_sign_in': row.portal_enabled and _can_send_codes(business),
        },
        'forms': [forms.describe(t) for t in forms.enabled(business, row)
                  if (t.kind == 'ENQUIRY' and row.enquiries_enabled) or (t.kind != 'ENQUIRY' and row.requests_enabled)],
        'enquiry_categories': row.enquiry_categories or [],
        'acknowledgement_note': row.acknowledgement_note,
        'quick_replies': list((template.customer_experience or {}).get('quick_replies', [])),
        'business_id': business.pk if chat_live else None,   # the widget chat endpoint key
    }


def _can_send_codes(business):
    from ..models import Channel
    return Channel.objects.filter(business=business, channel_type__in=('EMAIL', 'SMS'), status='CONNECTED').exists()


def catalogue(business, row, params):
    qs = public_entries(business).filter(kind__in=CATALOGUE_KINDS)
    kind = (params.get('kind') or '').upper()
    if kind in CATALOGUE_KINDS:
        qs = qs.filter(kind=kind)
    category = params.get('category')
    if category:
        qs = qs.filter(category=category[:100])
    q = (params.get('q') or '').strip()[:100]
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(body__icontains=q) | Q(category__icontains=q))
    try:
        offset = max(0, int(params.get('offset') or 0))
        limit = min(MAX_PAGE_SIZE, max(1, int(params.get('limit') or PAGE_SIZE)))
    except (TypeError, ValueError):
        offset, limit = 0, PAGE_SIZE
    total = qs.count()
    rows = list(qs.order_by('sort_order', 'category', 'title').prefetch_related('images')[offset:offset + limit])
    return {'results': [_item(e, row.show_prices) for e in rows], 'count': total,
            'next_offset': offset + limit if offset + limit < total else None}


def catalogue_item(business, row, entry_id):
    entry = (public_entries(business).filter(kind__in=CATALOGUE_KINDS, pk=entry_id).prefetch_related('images')
             .first())
    return _item(entry, row.show_prices) if entry else None


def image_visible(image):
    """May this image be served to anyone with the link?"""
    from ..models import CustomerExperienceSettings
    row = CustomerExperienceSettings.objects.filter(business_id=image.business_id).first()
    if row is None or not row.published:
        return False
    if image.role == 'LOGO':
        return row.logo_id == image.pk
    if image.role == 'COVER':
        return row.cover_id == image.pk
    if image.role == 'MENU':
        item = image.menu_item
        return item is not None and item.visible and item.category.menu.visible and item.category.menu.active
    return image.entry_id is not None and image.entry.is_public and image.entry.kind in CATALOGUE_KINDS
