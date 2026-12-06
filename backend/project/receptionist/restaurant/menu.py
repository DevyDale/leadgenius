"""
Menus (docs/RESTAURANT_OPERATIONS.md §3-5): menus, categories, items,
modifier groups and options, kitchen stations, item availability, the
public menu, and a one-time import of existing catalogue entries.

Allergens are structured. An item whose allergens are not stated
(allergens_known=False) is reported as "not stated - check with the
restaurant"; nothing here (or the AI reading it) may call it free of any
allergen.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from . import RestaurantError, config

MAX_PRICE = Decimal('99999999.99')


def money(value, field, errors, allow_negative=False, currency=None):
    """A Decimal with at most 2 places (none for currencies without minor
    units, such as UGX, when `currency` is given), or None (with an error
    recorded)."""
    if isinstance(value, bool) or isinstance(value, float):
        errors[field] = 'Send the amount as text, e.g. "15000" or "12.50".'
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        errors[field] = 'An amount such as 15000 or 12.50.'
        return None
    if not amount.is_finite() or amount != amount.quantize(Decimal('0.01')) or abs(amount) > MAX_PRICE:
        errors[field] = 'An amount with at most 2 decimals.'
        return None
    if amount < 0 and not allow_negative:
        errors[field] = 'Cannot be negative.'
        return None
    if currency:
        from .pricing import quantum
        if amount != amount.quantize(quantum(currency)):
            errors[field] = f'{currency} amounts have no decimal places.'
            return None
    return amount


def _text(data, key, limit, errors, required=False, current=''):
    value = data.get(key, current)
    if value is None:
        value = ''
    if not isinstance(value, str) or len(value.strip()) > limit:
        errors[key] = f'Text of up to {limit} characters.'
        return current
    value = value.strip()
    if required and not value:
        errors[key] = 'Required.'
    return value


def _bool(data, key, errors, current):
    if key not in data:
        return current
    if not isinstance(data[key], bool):
        errors[key] = 'Must be true or false.'
        return current
    return data[key]


def _int(data, key, errors, current, lo=-10000, hi=10000):
    if key not in data:
        return current
    v = data[key]
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        errors[key] = f'A whole number from {lo} to {hi}.'
        return current
    return v


def _periods(business, data, errors):
    from ..models import ServicePeriod
    ids = data.get('service_periods')
    if not isinstance(ids, list) or any(not isinstance(i, int) for i in ids):
        errors['service_periods'] = 'A list of service period ids.'
        return []
    found = list(ServicePeriod.objects.filter(business=business, pk__in=ids))
    if len(found) != len(set(ids)):
        errors['service_periods'] = 'Unknown service period.'
    return found


def _fail(errors):
    if errors:
        raise RestaurantError('Please check the highlighted fields.', fields=errors)


# ── stations, menus, categories ──────────────────────────────────────────

def save_station(business, data, station=None):
    from ..models import KitchenStation
    errors = {}
    name = _text(data, 'name', 60, errors, required=True, current=station.name if station else '')
    location = station.location if station else None
    if 'location' in data:
        try:
            location = config._location(business, data['location'])
        except RestaurantError as exc:
            errors.update(exc.fields)
    active = _bool(data, 'active', errors, station.active if station else True)
    order = _int(data, 'sort_order', errors, station.sort_order if station else 0)
    _fail(errors)
    station = station or KitchenStation(business=business)
    station.name, station.location, station.active, station.sort_order = name, location, active, order
    station.save()
    return station


def save_menu(business, data, menu=None):
    from ..models import Menu
    errors = {}
    name = _text(data, 'name', 100, errors, required=True, current=menu.name if menu else '')
    description = _text(data, 'description', 500, errors, current=menu.description if menu else '')
    visible = _bool(data, 'visible', errors, menu.visible if menu else False)
    active = _bool(data, 'active', errors, menu.active if menu else True)
    order = _int(data, 'sort_order', errors, menu.sort_order if menu else 0)
    location = menu.location if menu else None
    if 'location' in data:
        try:
            location = config._location(business, data['location'])
        except RestaurantError as exc:
            errors.update(exc.fields)
    periods = _periods(business, data, errors) if 'service_periods' in data else None
    _fail(errors)
    with transaction.atomic():
        menu = menu or Menu(business=business)
        menu.name, menu.description, menu.visible, menu.active, menu.sort_order = name, description, visible, active, order
        menu.location = location
        menu.save()
        if periods is not None:
            menu.service_periods.set(periods)
    return menu


def save_category(business, data, category=None):
    from ..models import Menu, MenuCategory
    errors = {}
    menu = category.menu if category else None
    if 'menu' in data or category is None:
        menu = Menu.objects.filter(business=business, pk=data.get('menu')).first() if str(data.get('menu', '')).isdigit() else None
        if menu is None:
            errors['menu'] = 'Choose a menu.'
    name = _text(data, 'name', 100, errors, required=True, current=category.name if category else '')
    description = _text(data, 'description', 500, errors, current=category.description if category else '')
    order = _int(data, 'sort_order', errors, category.sort_order if category else 0)
    _fail(errors)
    category = category or MenuCategory(business=business)
    category.menu, category.name, category.description, category.sort_order = menu, name, description, order
    category.save()
    return category


# ── items and modifiers ──────────────────────────────────────────────────

def _labels(data, key, allowed, errors, current):
    if key not in data:
        return current
    value = data[key]
    if not isinstance(value, list) or any(v not in allowed for v in value):
        errors[key] = f'Choose from: {", ".join(allowed)}.'
        return current
    return [v for v in allowed if v in value]


def save_item(business, data, item=None, availability_only=False):
    """Create or update an item. availability_only=True (kitchen / front of
    house) may change only status and paused_until."""
    from ..models import KitchenStation, MenuCategory, MenuItem
    errors = {}
    if availability_only:
        unknown = set(data) - {'status', 'paused_until'}
        if unknown:
            raise RestaurantError('You can only change whether this item is available.', 'forbidden', 403)
    status = data.get('status', item.status if item else 'AVAILABLE')
    if status not in ('AVAILABLE', 'UNAVAILABLE'):
        errors['status'] = 'AVAILABLE or UNAVAILABLE.'
    paused = item.paused_until if item else None
    if 'paused_until' in data:
        if data['paused_until'] in (None, ''):
            paused = None
        else:
            from django.utils.dateparse import parse_datetime
            paused = parse_datetime(str(data['paused_until']))
            if paused is None or timezone.is_naive(paused):
                errors['paused_until'] = 'A date and time with a time zone, e.g. 2027-01-31T18:00:00Z.'
                paused = None
    if availability_only:
        _fail(errors)
        item.status, item.paused_until = status, paused
        item.save(update_fields=['status', 'paused_until', 'updated_at'])
        return item

    category = item.category if item else None
    if 'category' in data or item is None:
        category = (MenuCategory.objects.filter(business=business, pk=data.get('category')).first()
                    if str(data.get('category', '')).isdigit() else None)
        if category is None:
            errors['category'] = 'Choose a category.'
    name = _text(data, 'name', 150, errors, required=True, current=item.name if item else '')
    description = _text(data, 'description', 2000, errors, current=item.description if item else '')
    price = item.price if item else None
    if 'price' in data or item is None:
        price = money(data.get('price', ''), 'price', errors, currency=config.get(business).currency)
    allergens = _labels(data, 'allergens', MenuItem.ALLERGENS, errors, item.allergens if item else [])
    allergens_known = _bool(data, 'allergens_known', errors, item.allergens_known if item else False)
    if allergens and 'allergens_known' not in data:
        allergens_known = True                                 # listing allergens states them
    allergen_note = _text(data, 'allergen_note', 300, errors, current=item.allergen_note if item else '')
    dietary = _labels(data, 'dietary', MenuItem.DIETARY, errors, item.dietary if item else [])
    prep = _text(data, 'preparation_note', 300, errors, current=item.preparation_note if item else '')
    visible = _bool(data, 'visible', errors, item.visible if item else True)
    order = _int(data, 'sort_order', errors, item.sort_order if item else 0)
    station = item.station if item else None
    if 'station' in data:
        station = None
        if data['station'] not in (None, ''):
            station = (KitchenStation.objects.filter(business=business, pk=data['station']).first()
                       if str(data['station']).isdigit() else None)
            if station is None:
                errors['station'] = 'Unknown station.'
    dates = {}
    for key in ('available_from', 'available_until'):
        dates[key] = getattr(item, key) if item else None
        if key in data:
            try:
                dates[key] = config.parse_day(data[key], key) if data[key] not in (None, '') else None
            except RestaurantError as exc:
                errors.update(exc.fields)
    if dates['available_from'] and dates['available_until'] and dates['available_until'] < dates['available_from']:
        errors['available_until'] = 'Must be on or after the start date.'
    periods = _periods(business, data, errors) if 'service_periods' in data else None
    _fail(errors)
    with transaction.atomic():
        item = item or MenuItem(business=business)
        item.category, item.name, item.description, item.price = category, name, description, price
        item.allergens, item.allergens_known, item.allergen_note, item.dietary = allergens, allergens_known, allergen_note, dietary
        item.preparation_note, item.visible, item.sort_order, item.station = prep, visible, order, station
        item.status, item.paused_until = status, paused
        item.available_from, item.available_until = dates['available_from'], dates['available_until']
        item.save()
        if periods is not None:
            item.service_periods.set(periods)
    return item


def save_modifier_group(business, item, data, group=None):
    """A group with its options, replaced as a whole: {name, min_select,
    max_select, options: [{id?, name, price_delta, available}]}."""
    from ..models import ModifierGroup, ModifierOption
    errors = {}
    name = _text(data, 'name', 80, errors, required=True, current=group.name if group else '')
    lo = _int(data, 'min_select', errors, group.min_select if group else 0, 0, 20)
    hi = _int(data, 'max_select', errors, group.max_select if group else 1, 1, 20)
    if lo > hi:
        errors['min_select'] = 'Cannot be more than the maximum.'
    options = data.get('options')
    clean = []
    if options is not None:
        if not isinstance(options, list) or not options or len(options) > 30:
            errors['options'] = 'Give 1 to 30 options.'
        else:
            for i, o in enumerate(options):
                if not isinstance(o, dict):
                    errors[f'options[{i}]'] = 'Must be an object.'
                    continue
                o_errors = {}
                o_name = _text(o, 'name', 80, o_errors, required=True)
                delta = money(o.get('price_delta', '0'), 'price_delta', o_errors, allow_negative=True,
                              currency=config.get(business).currency)
                avail = _bool(o, 'available', o_errors, True)
                for k, v in o_errors.items():
                    errors[f'options[{i}].{k}'] = v
                clean.append((o.get('id'), o_name, delta, avail))
    elif group is None:
        errors['options'] = 'Give 1 to 30 options.'
    if clean and hi > len(clean):
        hi = len(clean)
    if clean and lo > len(clean):
        errors['min_select'] = 'Cannot be more than the number of options.'
    _fail(errors)
    with transaction.atomic():
        group = group or ModifierGroup(business=business, item=item)
        group.name, group.min_select, group.max_select = name, lo, hi
        if 'sort_order' in data and isinstance(data['sort_order'], int):
            group.sort_order = data['sort_order']
        group.save()
        if options is not None:
            keep = []
            for pos, (oid, o_name, delta, avail) in enumerate(clean):
                row = group.options.filter(pk=oid).first() if isinstance(oid, int) else None
                row = row or ModifierOption(business=business, group=group)
                row.name, row.price_delta, row.available, row.sort_order = o_name, delta, avail, pos
                row.save()
                keep.append(row.pk)
            group.options.exclude(pk__in=keep).delete()
    return group


# ── availability ─────────────────────────────────────────────────────────

def item_state(item, business, location=None, moment=None):
    """(orderable: bool, reason: str). The single rule every client uses."""
    moment = moment or timezone.now()
    if not item.visible:
        return False, 'hidden'
    if item.status != 'AVAILABLE':
        return False, 'unavailable'
    if item.paused_until and item.paused_until > moment:
        return False, 'paused'
    local_day = moment.astimezone(config.zone_for(business, location)).date()
    if item.available_from and local_day < item.available_from:
        return False, 'not_yet'
    if item.available_until and local_day > item.available_until:
        return False, 'ended'
    menu = item.category.menu
    if not menu.active:
        return False, 'menu_inactive'
    item_periods = list(item.service_periods.all())
    menu_periods = list(menu.service_periods.all())
    periods = item_periods or menu_periods
    if periods:
        current = config.period_at(business, location, moment)
        if current is None or current.pk not in {p.pk for p in periods}:
            return False, 'not_served_now'
    return True, ''


STATE_TEXT = {'': 'Available', 'hidden': 'Not on the menu', 'unavailable': 'Not available today',
              'paused': 'Paused for now', 'not_yet': 'Not available yet', 'ended': 'No longer available',
              'menu_inactive': 'Menu not in use', 'not_served_now': 'Not served at this time'}


def allergen_info(item):
    if not item.allergens_known:
        return {'known': False, 'contains': [],
                'text': 'Allergens not stated. Please check with the restaurant before ordering.'}
    contains = list(item.allergens or [])
    text = ('Contains: ' + ', '.join(a.replace('_', ' ') for a in contains)) if contains else \
        'The restaurant states no listed allergens.'
    if item.allergen_note:
        text += f' {item.allergen_note}'
    return {'known': True, 'contains': contains, 'text': text}


def item_dict(item, business, location=None, staff=False, moment=None, show_price=True):
    orderable, reason = item_state(item, business, location, moment)
    from ..experience import branding
    from .pricing import fmt
    currency = config.get(business).currency
    out = {
        'id': item.pk, 'name': item.name, 'description': item.description, 'category': item.category_id,
        'price': fmt(item.price, currency) if show_price else None, 'dietary': item.dietary,
        'allergens': allergen_info(item), 'available': orderable, 'availability': STATE_TEXT[reason],
        'images': [branding.image_ref(i) for i in item.images.all()],
        'modifier_groups': [{
            'id': g.pk, 'name': g.name, 'min_select': g.min_select, 'max_select': g.max_select, 'required': g.required,
            'options': [{'id': o.pk, 'name': o.name, 'price_delta': fmt(o.price_delta, currency) if show_price else None,
                         'available': o.available} for o in g.options.all() if staff or o.available]}
            for g in item.modifier_groups.all()],
    }
    if staff:
        out.update({'status': item.status, 'paused_until': item.paused_until.isoformat() if item.paused_until else None,
                    'visible': item.visible, 'preparation_note': item.preparation_note,
                    'station': item.station_id, 'sort_order': item.sort_order,
                    'available_from': item.available_from.isoformat() if item.available_from else None,
                    'available_until': item.available_until.isoformat() if item.available_until else None,
                    'service_periods': [p.pk for p in item.service_periods.all()],
                    'allergens_known': item.allergens_known, 'allergen_list': item.allergens,
                    'allergen_note': item.allergen_note, 'reason': reason,
                    'source_entry': item.source_entry_id})
    return out


def menus_qs(business, location=None, public=False):
    from django.db.models import Prefetch, Q
    from ..models import MenuCategory, MenuItem, ModifierGroup
    qs = business.menus.all()
    if location is not None:
        qs = qs.filter(Q(location__isnull=True) | Q(location=location))
    if public:
        qs = qs.filter(visible=True, active=True)
    items = MenuItem.objects.select_related('category__menu').prefetch_related(
        'service_periods', 'category__menu__service_periods', 'images',
        Prefetch('modifier_groups', ModifierGroup.objects.prefetch_related('options')))
    if public:
        items = items.filter(visible=True)
    return qs.prefetch_related('service_periods', Prefetch('categories', MenuCategory.objects.prefetch_related(
        Prefetch('items', items))))


def menu_tree(business, location=None, public=False, show_price=True):
    out = []
    now = timezone.now()
    for menu in menus_qs(business, location, public):
        out.append({'id': menu.pk, 'name': menu.name, 'description': menu.description, 'visible': menu.visible,
                    'active': menu.active, 'location': menu.location_id,
                    'service_periods': [{'id': p.pk, 'name': p.name} for p in menu.service_periods.all()],
                    'categories': [{'id': c.pk, 'name': c.name, 'description': c.description,
                                    'items': [item_dict(i, business, location, staff=not public, moment=now,
                                                        show_price=show_price) for i in c.items.all()]}
                                   for c in menu.categories.all()]})
    return out


def find_items(business, query='', location=None, limit=20):
    """Items whose name or description match (for the AI and search)."""
    from django.db.models import Q
    from ..models import MenuItem
    qs = MenuItem.objects.filter(business=business, visible=True, category__menu__active=True,
                                 category__menu__visible=True).select_related('category__menu')
    if location is not None:
        qs = qs.filter(Q(category__menu__location__isnull=True) | Q(category__menu__location=location))
    if query:
        words = [w for w in query.lower().split() if len(w) > 2][:5] or [query.lower()]
        q = Q()
        for w in words:
            q |= Q(name__icontains=w) | Q(description__icontains=w) | Q(category__name__icontains=w)
        qs = qs.filter(q)
    return list(qs.prefetch_related('modifier_groups__options', 'service_periods', 'category__menu__service_periods',
                                    'images')[:limit])


# ── import from the catalogue (Phase 5 PRODUCT entries) ──────────────────

def import_catalogue(business, menu_id, user):
    """Copy PRODUCT knowledge entries that have a price into a menu, one
    category per catalogue category. Already-imported entries are skipped.
    Allergens are not guessed from the text: imported items start as
    'allergens not stated' until someone fills them in."""
    from ..models import Menu, MenuCategory, MenuItem
    menu = Menu.objects.filter(business=business, pk=menu_id).first()
    if menu is None:
        raise RestaurantError('Choose a menu.', fields={'menu': 'Choose a menu.'})
    done = set(MenuItem.objects.filter(business=business, source_entry__isnull=False)
               .values_list('source_entry_id', flat=True))
    created, skipped = 0, []
    with transaction.atomic():
        for entry in business.knowledge_entries.filter(kind='PRODUCT').exclude(pk__in=done).order_by('sort_order', 'title'):
            errors = {}
            price = money((entry.data or {}).get('price', ''), 'price', errors, currency=config.get(business).currency)
            if price is None:
                skipped.append({'id': entry.pk, 'title': entry.title, 'reason': 'No valid price.'})
                continue
            category, _ = MenuCategory.objects.get_or_create(business=business, menu=menu,
                                                             name=(entry.category or 'Other')[:100])
            MenuItem.objects.create(business=business, category=category, name=entry.title[:150],
                                    description=(entry.body or '')[:2000], price=price, source_entry=entry,
                                    allergens_known=False, visible=True)
            created += 1
    return {'created': created, 'skipped': skipped}
