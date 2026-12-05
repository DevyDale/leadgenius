"""
Customer page settings and branding (docs/CUSTOMER_EXPERIENCE.md §3-4).

Structured settings, not a website builder: name, tagline, about, welcome
message, two brand colours, button style, logo, cover, contact details and
social links, plus switches for what the page offers. Defaults come from what
the business already told LeadGenius (profile description, phone, email,
widget colour), so nothing new has to be typed before publishing - but the
page stays unpublished until an owner or admin publishes it.
"""
import re

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify

from . import forms

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,58}[a-z0-9])$")
RESERVED = {'admin', 'api', 'static', 'media', 'login', 'portal', 'b', 'www', 'leadgenius', 'help', 'support',
            'settings', 'account', 'new', 'edit', 'null', 'undefined'}
SOCIAL = {
    'facebook': ('facebook.com', 'fb.com'), 'instagram': ('instagram.com',), 'x': ('x.com', 'twitter.com'),
    'tiktok': ('tiktok.com',), 'linkedin': ('linkedin.com',), 'youtube': ('youtube.com', 'youtu.be'),
    'whatsapp': ('wa.me', 'whatsapp.com'),
}
NOTIFY_EVENTS = ('REQUEST_RECEIVED', 'REQUEST_UPDATED', 'REQUEST_ACCEPTED', 'REQUEST_DECLINED', 'REQUEST_CANCELLED',
                 'STAFF_REPLY')
TEXT_LIMITS = {'display_name': 150, 'tagline': 200, 'about': 3000, 'welcome_message': 300, 'public_phone': 40,
               'acknowledgement_note': 300}
BOOLS = ('show_prices', 'show_hours', 'show_locations', 'enquiries_enabled', 'requests_enabled', 'chat_enabled',
         'portal_enabled', 'notify_customers')


class SettingsError(ValueError):
    def __init__(self, errors):
        super().__init__('; '.join(f'{k}: {v}' for k, v in errors.items()))
        self.errors = errors


def _unique_slug(base, exclude_pk=None):
    from ..models import CustomerExperienceSettings
    base = (slugify(base) or 'business')[:50].strip('-') or 'business'
    if len(base) < 3:
        base = f'{base}-shop'
    if base in RESERVED:
        base = f'{base}-business'
    candidate, n = base, 2
    qs = CustomerExperienceSettings.objects.all()
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    while qs.filter(slug=candidate).exists():
        candidate, n = f'{base}-{n}', n + 1
    return candidate


def for_business(business):
    """The business's settings row, created unpublished on first use."""
    from ..models import CustomerExperienceSettings
    row = CustomerExperienceSettings.objects.filter(business=business).select_related('logo', 'cover').first()
    if row is not None:
        return row
    profile = business.profile or {}
    connection = getattr(business, 'website_connection', None) if hasattr(business, 'website_connection') else None
    color = getattr(connection, 'brand_color', '') or '#0e7490'
    for _ in range(3):
        try:
            with transaction.atomic():
                return CustomerExperienceSettings.objects.create(
                    business=business, slug=_unique_slug(business.name),
                    about=str(profile.get('description') or '')[:3000],
                    public_phone=str(profile.get('phone') or '')[:40],
                    public_email=str(profile.get('email') or '')[:254] if '@' in str(profile.get('email') or '') else '',
                    website_url=(business.website_url or '')[:500],
                    primary_color=color if HEX.match(color) else '#0e7490')
        except IntegrityError:
            existing = CustomerExperienceSettings.objects.filter(business=business).first()
            if existing is not None:
                return existing
    raise RuntimeError('Could not create customer page settings')


def _url(value, field, errors, hosts=None):
    value = (value or '').strip() if isinstance(value, str) else None
    if value is None:
        errors[field] = 'Must be text.'
        return ''
    if not value:
        return ''
    if len(value) > 500 or not re.match(r"^https://[^\s/$.?#][^\s]*$", value):
        errors[field] = 'Use a full https:// address.'
        return ''
    if hosts:
        host = re.sub(r"^https://", '', value).split('/')[0].split(':')[0].lower().removeprefix('www.')
        if not any(host == h or host.endswith('.' + h) for h in hosts):
            errors[field] = f'Use a {hosts[0]} address.'
            return ''
    return value


def apply(row, data, user):
    """Validate and apply a PATCH. Returns the changed field names. The slug,
    publishing and everything else are owner/admin decisions; the view checks
    the role before calling this."""
    if not isinstance(data, dict):
        raise SettingsError({'settings': 'Must be an object.'})
    errors, changed = {}, []
    for field, limit in TEXT_LIMITS.items():
        if field in data:
            value = data[field]
            if not isinstance(value, str):
                errors[field] = 'Must be text.'
                continue
            value = value.strip()
            if len(value) > limit:
                errors[field] = f'At most {limit} characters.'
                continue
            setattr(row, field, value)
            changed.append(field)
    if 'public_email' in data:
        value = data['public_email']
        if not isinstance(value, str) or (value.strip() and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value.strip())):
            errors['public_email'] = 'Enter a valid email address or leave it empty.'
        else:
            row.public_email = value.strip()[:254]
            changed.append('public_email')
    if 'website_url' in data:
        value = _url(data['website_url'], 'website_url', errors)
        if 'website_url' not in errors:
            row.website_url = value
            changed.append('website_url')
    for field in ('primary_color', 'secondary_color'):
        if field in data:
            value = data[field]
            if not isinstance(value, str) or not HEX.match(value.strip()):
                errors[field] = 'Use a colour like #0e7490.'
            else:
                setattr(row, field, value.strip().lower())
                changed.append(field)
    if 'button_style' in data:
        if data['button_style'] not in dict(row.BUTTON_CHOICES):
            errors['button_style'] = 'Choose rounded, pill or square.'
        else:
            row.button_style = data['button_style']
            changed.append('button_style')
    for field in BOOLS:
        if field in data:
            if not isinstance(data[field], bool):
                errors[field] = 'Must be true or false.'
            else:
                setattr(row, field, data[field])
                changed.append(field)
    if 'social_links' in data:
        links = data['social_links']
        if not isinstance(links, dict):
            errors['social_links'] = 'Must be an object.'
        else:
            clean = {}
            for key, value in links.items():
                if key not in SOCIAL:
                    errors[f'social_links.{key}'] = 'Unknown network.'
                    continue
                url = _url(value, f'social_links.{key}', errors, SOCIAL[key])
                if url:
                    clean[key] = url
            row.social_links = clean
            changed.append('social_links')
    if 'enquiry_categories' in data:
        cats = data['enquiry_categories']
        if not isinstance(cats, list) or len(cats) > 20 or not all(isinstance(c, str) for c in cats):
            errors['enquiry_categories'] = 'Give up to 20 categories as text.'
        else:
            clean = []
            for c in cats:
                c = c.strip()[:100]
                if c and c not in clean:
                    clean.append(c)
            row.enquiry_categories = clean
            changed.append('enquiry_categories')
    if 'form_templates' in data:
        ids = data['form_templates']
        if not isinstance(ids, list) or not ids or any(i not in forms.TEMPLATES for i in ids):
            errors['form_templates'] = 'Choose at least one of the available forms.'
        else:
            row.form_templates = list(dict.fromkeys(ids))
            changed.append('form_templates')
    if 'notify_events' in data:
        events = data['notify_events']
        if not isinstance(events, list) or any(e not in NOTIFY_EVENTS for e in events):
            errors['notify_events'] = 'Unknown event.'
        else:
            row.notify_events = list(dict.fromkeys(events))
            changed.append('notify_events')
    if 'slug' in data:
        value = data['slug']
        if not isinstance(value, str) or not SLUG.match(value.strip().lower()):
            errors['slug'] = 'Use 3-60 lower-case letters, numbers and dashes.'
        elif value.strip().lower() in RESERVED:
            errors['slug'] = 'That address is reserved. Choose another.'
        else:
            from ..models import CustomerExperienceSettings
            value = value.strip().lower()
            if CustomerExperienceSettings.objects.exclude(pk=row.pk).filter(slug=value).exists():
                errors['slug'] = 'That address is already taken.'
            else:
                row.slug = value
                changed.append('slug')
    if 'published' in data:
        if not isinstance(data['published'], bool):
            errors['published'] = 'Must be true or false.'
        else:
            if data['published'] and not row.published:
                row.published_at = timezone.now()
                changed.append('published_at')
            row.published = data['published']
            changed.append('published')
    if errors:
        raise SettingsError(errors)
    row.updated_by = user
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        raise SettingsError({'slug': 'That address is already taken.'})
    return changed


def payload(row, business):
    """The workspace view of the settings (owners/admins and members)."""
    return {
        'slug': row.slug, 'published': row.published, 'published_at': row.published_at.isoformat() if row.published_at else None,
        'public_path': f'/b/{row.slug}/',
        'display_name': row.display_name, 'name': row.display_name or business.name, 'tagline': row.tagline,
        'about': row.about, 'welcome_message': row.welcome_message,
        'primary_color': row.primary_color, 'secondary_color': row.secondary_color, 'button_style': row.button_style,
        'public_phone': row.public_phone, 'public_email': row.public_email, 'website_url': row.website_url,
        'social_links': row.social_links or {},
        **{field: getattr(row, field) for field in BOOLS},
        'enquiry_categories': row.enquiry_categories or [],
        'form_templates': [t.id for t in forms.enabled(business, row)],
        'available_forms': [forms.describe(t) for t in forms.TEMPLATES.values()],
        'notify_events': row.notify_events or list(NOTIFY_EVENTS),
        'acknowledgement_note': row.acknowledgement_note,
        'logo': image_ref(row.logo), 'cover': image_ref(row.cover),
        'updated_at': row.updated_at.isoformat() if row.updated_at else None,
    }


def image_ref(image):
    if image is None:
        return None
    return {'id': image.pk, 'url': f'/api/public/images/{image.pk}/', 'width': image.width, 'height': image.height,
            'alt_text': image.alt_text}
