"""
Phase 6 restaurant API (docs/RESTAURANT_OPERATIONS.md §23).

Workspace (BusinessViewSet, RestaurantActions below), under
/api/businesses/<id>/restaurant/...: settings, service periods, closures,
stations, menus, floor, tables, reservations, waitlist, walk-ins, sessions,
orders, kitchen and reports. Each endpoint checks the capability, the
user's restaurant duty and their location scope here; clients only display.

Public and customer endpoints (functions below, routed in
experience_urls.py) live under /api/public/b/<slug>/...
"""
import json
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from .experience import access as customer_access
from .experience_views import (PortalThrottle, PortalWriteThrottle, PublicReadThrottle, SubmitHourThrottle,
                               SubmitMinuteThrottle, _access, _err, _page)
from .restaurant import (RestaurantError, availability, config, menu, notify, orders, permissions as duty,
                         portal as restaurant_portal, reservations, sessions, stats, tables, waitlist)


def _fail(exc):
    body = {'error': exc.message, 'code': exc.code}
    if exc.fields:
        body['fields'] = exc.fields
    if exc.data:
        body.update(exc.data)
    return Response(body, status=exc.status)


def handles(fn):
    """Turn service errors into HTTP answers."""
    def wrapper(*args, **kwargs):
        from .experience.requests import RequestError
        try:
            return fn(*args, **kwargs)
        except RestaurantError as exc:
            return _fail(exc)
        except RequestError as exc:
            return _err(exc.message, exc.status, exc.code, exc.fields)
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


def _int_or_none(value):
    return int(value) if isinstance(value, str) and value.isdigit() else (value if isinstance(value, int) else None)


class RestaurantActions:
    """Workspace endpoints. self.get_object() already limits to businesses
    the user belongs to."""

    # helpers

    def _r(self, capability='restaurant_operations', need=None, location_id=None):
        from .platform import entitlements
        business = self.get_object()
        entitlements.require(business, capability)
        if need:
            duty.require(self.request.user, business, need, location_id)
        return business

    def _location(self, business, required=False):
        """?location= (checked against the user's scope) or the default."""
        raw = self.request.query_params.get('location') or (self.request.data.get('location')
                                                            if isinstance(self.request.data, dict) else None)
        loc = config._location(business, raw) if raw not in (None, '') else config.default_location(business)
        if loc is not None and not duty.access.scope_for(self.request.user, business).can_see_location(loc.pk):
            raise RestaurantError('Not found.', 'not_found', 404)
        return loc

    def _scoped(self, business, qs):
        return qs.filter(duty.location_filter(self.request.user, business))

    def _get(self, business, model, pk, **extra):
        obj = get_object_or_404(model, pk=pk, business=business, **extra)
        loc = getattr(obj, 'location_id', None)
        if loc is not None and not duty.access.scope_for(self.request.user, business).can_see_location(loc):
            raise RestaurantError('Not found.', 'not_found', 404)
        return obj

    def _audit(self, business, action_name, detail):
        from .models import AISettingsChange
        AISettingsChange.objects.create(business=business, user=self.request.user, action=action_name, detail=detail)

    # who am I / settings

    @action(detail=True, methods=['get'], url_path='restaurant/me')
    @handles
    def restaurant_me(self, request, pk=None):
        from .platform import entitlements
        business = self._r()
        settings = config.get(business)
        scope = duty.access.scope_for(request.user, business)
        locations = [{'id': loc.pk, 'name': loc.name} for loc in business.locations.filter(status='ACTIVE')
                     if scope.can_see_location(loc.pk)]
        return Response({
            'duties': sorted(duty.duties(request.user, business)),
            'capabilities': {c: entitlements.allowed(business, c) for c in
                             ('restaurant_operations', 'restaurant_menu', 'restaurant_reservations',
                              'restaurant_orders')},
            'locations': locations, 'default_location': (config.default_location(business).pk
                                                         if config.default_location(business) else None),
            'currency': settings.currency, 'reservations_enabled': settings.reservations_enabled,
            'orders_enabled': settings.orders_enabled, 'order_types': settings.order_types,
            'walk_ins_enabled': settings.walk_ins_enabled, 'waitlist_enabled': settings.waitlist_enabled,
            'today': config.local_now(business, config.default_location(business)).date().isoformat(),
            'restaurant_roles': list(duty.RESTAURANT_ROLES)})

    @action(detail=True, methods=['get', 'patch'], url_path='restaurant/settings')
    @handles
    def restaurant_settings(self, request, pk=None):
        business = self._r(need='configure' if request.method == 'PATCH' else None)
        row = config.get(business)
        if request.method == 'PATCH':
            changed = config.apply(row, request.data, request.user)
            if changed:
                self._audit(business, 'RESTAURANT_UPDATED', {'fields': sorted(changed)})
        from .models import ServicePeriod, RestaurantClosure
        return Response({'settings': config.as_dict(row),
                         'periods': [config.period_dict(p) for p in ServicePeriod.objects.filter(business=business)],
                         'closures': [config.closure_dict(c) for c in RestaurantClosure.objects.filter(
                             business=business, date__gte=timezone.now().date() - timedelta(days=1))],
                         'can_configure': 'configure' in duty.duties(request.user, business)})

    @action(detail=True, methods=['post'], url_path='restaurant/periods')
    @handles
    def restaurant_periods(self, request, pk=None):
        business = self._r(need='configure')
        period = config.save_period(business, request.data)
        self._audit(business, 'RESTAURANT_UPDATED', {'period_added': period.pk})
        return Response(config.period_dict(period), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/periods/(?P<period_id>[0-9]+)')
    @handles
    def restaurant_period_detail(self, request, pk=None, period_id=None):
        from .models import ServicePeriod
        business = self._r(need='configure')
        period = get_object_or_404(ServicePeriod, pk=period_id, business=business)
        if request.method == 'DELETE':
            if period.reservations.filter(status__in=reservations.OPEN, start_at__gte=timezone.now()).exists():
                return _err('Upcoming reservations are in this period. Turn it off (inactive) instead.', 409,
                            'in_use')
            period.delete()
            self._audit(business, 'RESTAURANT_UPDATED', {'period_removed': int(period_id)})
            return Response(status=status.HTTP_204_NO_CONTENT)
        period = config.save_period(business, request.data, period)
        self._audit(business, 'RESTAURANT_UPDATED', {'period_changed': period.pk})
        return Response(config.period_dict(period))

    @action(detail=True, methods=['post'], url_path='restaurant/closures')
    @handles
    def restaurant_closures(self, request, pk=None):
        business = self._r(need='configure')
        closure = config.save_closure(business, request.data)
        self._audit(business, 'RESTAURANT_UPDATED', {'closure_added': closure.date.isoformat()})
        return Response(config.closure_dict(closure), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['delete'], url_path=r'restaurant/closures/(?P<closure_id>[0-9]+)')
    @handles
    def restaurant_closure_detail(self, request, pk=None, closure_id=None):
        from .models import RestaurantClosure
        business = self._r(need='configure')
        get_object_or_404(RestaurantClosure, pk=closure_id, business=business).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    # menu

    @action(detail=True, methods=['get', 'post'], url_path='restaurant/menus')
    @handles
    def restaurant_menus(self, request, pk=None):
        from .models import KitchenStation
        business = self._r('restaurant_menu')
        if request.method == 'POST':
            duty.require(request.user, business, 'menu')
            m = menu.save_menu(business, request.data)
            self._audit(business, 'MENU_UPDATED', {'menu_added': m.pk})
            return Response({'id': m.pk}, status=status.HTTP_201_CREATED)
        loc = None
        if request.query_params.get('location'):
            loc = self._location(business)
        mine = duty.duties(request.user, business)
        return Response({'menus': menu.menu_tree(business, loc), 'currency': config.get(business).currency,
                         'stations': [{'id': s.pk, 'name': s.name, 'active': s.active, 'location': s.location_id}
                                      for s in KitchenStation.objects.filter(business=business)],
                         'allergens': _allergens(),
                         'dietary': _dietary(), 'can_edit': 'menu' in mine,
                         'can_change_availability': 'menu_availability' in mine})

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/menus/(?P<menu_id>[0-9]+)')
    @handles
    def restaurant_menu_detail(self, request, pk=None, menu_id=None):
        from .models import Menu
        business = self._r('restaurant_menu', 'menu')
        m = get_object_or_404(Menu, pk=menu_id, business=business)
        if request.method == 'DELETE':
            m.delete()
            self._audit(business, 'MENU_UPDATED', {'menu_removed': int(menu_id)})
            return Response(status=status.HTTP_204_NO_CONTENT)
        menu.save_menu(business, request.data, m)
        self._audit(business, 'MENU_UPDATED', {'menu_changed': m.pk})
        return Response({'id': m.pk})

    @action(detail=True, methods=['post'], url_path=r'restaurant/menus/(?P<menu_id>[0-9]+)/import-catalogue')
    @handles
    def restaurant_menu_import(self, request, pk=None, menu_id=None):
        business = self._r('restaurant_menu', 'menu')
        result = menu.import_catalogue(business, int(menu_id), request.user)
        self._audit(business, 'MENU_UPDATED', {'imported': result['created']})
        return Response(result)

    @action(detail=True, methods=['post'], url_path='restaurant/categories')
    @handles
    def restaurant_categories(self, request, pk=None):
        business = self._r('restaurant_menu', 'menu')
        c = menu.save_category(business, request.data)
        return Response({'id': c.pk}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/categories/(?P<category_id>[0-9]+)')
    @handles
    def restaurant_category_detail(self, request, pk=None, category_id=None):
        from .models import MenuCategory
        business = self._r('restaurant_menu', 'menu')
        c = get_object_or_404(MenuCategory, pk=category_id, business=business)
        if request.method == 'DELETE':
            if c.items.exists():
                return _err('Move or delete the dishes in this section first.', 409, 'not_empty')
            c.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        menu.save_category(business, request.data, c)
        return Response({'id': c.pk})

    @action(detail=True, methods=['post'], url_path='restaurant/stations')
    @handles
    def restaurant_stations(self, request, pk=None):
        business = self._r('restaurant_menu', 'menu')
        s = menu.save_station(business, request.data)
        return Response({'id': s.pk, 'name': s.name}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/stations/(?P<station_id>[0-9]+)')
    @handles
    def restaurant_station_detail(self, request, pk=None, station_id=None):
        from .models import KitchenStation
        business = self._r('restaurant_menu', 'menu')
        s = get_object_or_404(KitchenStation, pk=station_id, business=business)
        if request.method == 'DELETE':
            s.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        menu.save_station(business, request.data, s)
        return Response({'id': s.pk, 'name': s.name})

    @action(detail=True, methods=['post'], url_path='restaurant/items')
    @handles
    def restaurant_items(self, request, pk=None):
        business = self._r('restaurant_menu', 'menu')
        item = menu.save_item(business, request.data)
        self._audit(business, 'MENU_UPDATED', {'item_added': item.pk})
        return Response(menu.item_dict(item, business, staff=True), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get', 'patch', 'delete'], url_path=r'restaurant/items/(?P<item_id>[0-9]+)')
    @handles
    def restaurant_item_detail(self, request, pk=None, item_id=None):
        from .models import MenuItem
        business = self._r('restaurant_menu')
        item = get_object_or_404(MenuItem, pk=item_id, business=business)
        mine = duty.duties(request.user, business)
        if request.method == 'GET':
            return Response(menu.item_dict(item, business, staff=True))
        if request.method == 'DELETE':
            duty.require(request.user, business, 'menu')
            item.delete()
            self._audit(business, 'MENU_UPDATED', {'item_removed': int(item_id)})
            return Response(status=status.HTTP_204_NO_CONTENT)
        if 'menu' in mine:
            item = menu.save_item(business, request.data, item)
        elif 'menu_availability' in mine:
            item = menu.save_item(business, request.data, item, availability_only=True)
        else:
            raise RestaurantError('Your role in this restaurant does not allow this.', 'forbidden', 403)
        self._audit(business, 'MENU_UPDATED', {'item_changed': item.pk, 'fields': sorted(request.data.keys())[:20]})
        return Response(menu.item_dict(item, business, staff=True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/items/(?P<item_id>[0-9]+)/modifiers')
    @handles
    def restaurant_item_modifiers(self, request, pk=None, item_id=None):
        from .models import MenuItem
        business = self._r('restaurant_menu', 'menu')
        item = get_object_or_404(MenuItem, pk=item_id, business=business)
        menu.save_modifier_group(business, item, request.data)
        return Response(menu.item_dict(item, business, staff=True), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/modifiers/(?P<group_id>[0-9]+)')
    @handles
    def restaurant_modifier_detail(self, request, pk=None, group_id=None):
        from .models import ModifierGroup
        business = self._r('restaurant_menu', 'menu')
        group = get_object_or_404(ModifierGroup, pk=group_id, business=business)
        item = group.item
        if request.method == 'DELETE':
            group.delete()
        else:
            menu.save_modifier_group(business, item, request.data, group)
        return Response(menu.item_dict(item, business, staff=True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/items/(?P<item_id>[0-9]+)/images')
    @handles
    def restaurant_item_images(self, request, pk=None, item_id=None):
        from .experience import branding, images
        from .models import MenuItem
        business = self._r('restaurant_menu', 'menu')
        item = get_object_or_404(MenuItem, pk=item_id, business=business)
        if item.images.count() >= images.MAX_ITEM_IMAGES:
            return _err(f'A dish can have up to {images.MAX_ITEM_IMAGES} images.', 409)
        upload = request.FILES.get('image')
        if upload is None:
            return _err('Choose an image.')
        try:
            image = images.store(business, 'MENU', upload, request.user,
                                 alt_text=str(request.data.get('alt_text') or item.name)[:200])
        except images.ImageError as exc:
            return _err(str(exc))
        image.menu_item, image.position = item, item.images.count()
        image.save(update_fields=['menu_item', 'position'])
        return Response(branding.image_ref(image), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['delete'], url_path=r'restaurant/images/(?P<image_id>[0-9]+)')
    @handles
    def restaurant_image_detail(self, request, pk=None, image_id=None):
        from .experience import images
        from .models import PublicImage
        business = self._r('restaurant_menu', 'menu')
        images.delete(get_object_or_404(PublicImage, pk=image_id, business=business, role='MENU'))
        return Response(status=status.HTTP_204_NO_CONTENT)

    # floor and tables

    @action(detail=True, methods=['get'], url_path='restaurant/floor')
    @handles
    def restaurant_floor(self, request, pk=None):
        business = self._r()
        loc = self._location(business)
        day = config.parse_day(request.query_params['date']) if request.query_params.get('date') else None
        data = tables.floor(business, loc, request.user, day)
        data['can_configure'] = 'configure' in duty.duties(request.user, business)
        return Response(data)

    @action(detail=True, methods=['post'], url_path='restaurant/areas')
    @handles
    def restaurant_areas(self, request, pk=None):
        business = self._r(need='configure')
        area = tables.save_area(business, request.data)
        return Response({'id': area.pk}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/areas/(?P<area_id>[0-9]+)')
    @handles
    def restaurant_area_detail(self, request, pk=None, area_id=None):
        from .models import DiningArea
        business = self._r(need='configure')
        area = self._get(business, DiningArea, area_id)
        if request.method == 'DELETE':
            if area.tables.exists():
                return _err('Remove or move this area\'s tables first.', 409, 'not_empty')
            area.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        tables.save_area(business, request.data, area)
        return Response({'id': area.pk})

    @action(detail=True, methods=['post'], url_path='restaurant/tables')
    @handles
    def restaurant_tables(self, request, pk=None):
        business = self._r(need='configure')
        t = tables.save_table(business, request.data)
        return Response(tables.table_dict(t), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/tables/(?P<table_id>[0-9]+)')
    @handles
    def restaurant_table_detail(self, request, pk=None, table_id=None):
        from .models import RestaurantTable
        business = self._r(need='configure')
        t = self._get(business, RestaurantTable, table_id)
        if request.method == 'DELETE':
            if t.allocations.exists():
                # Its booking history stays: take it out of use instead.
                t.active = False
                t.save(update_fields=['active'])
                if t.allocations.filter(active=True, end_at__gt=timezone.now()).exists():
                    return _err('This table has upcoming bookings. It was made inactive; move those bookings.',
                                409, 'has_bookings')
                return Response(tables.table_dict(t))
            t.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        t = tables.save_table(business, request.data, t)
        return Response(tables.table_dict(t))

    @action(detail=True, methods=['post'], url_path=r'restaurant/tables/(?P<table_id>[0-9]+)/status')
    @handles
    def restaurant_table_status(self, request, pk=None, table_id=None):
        from .models import RestaurantTable
        business = self._r(need='service')
        t = self._get(business, RestaurantTable, table_id)
        force = request.data.get('force') is True
        if force or request.data.get('status') == 'OUT_OF_SERVICE':
            duty.require(request.user, business, 'front')
        t, affected = tables.set_status(t, request.data.get('status'), request.user, force=force)
        return Response({**tables.table_dict(t), 'affected': affected})

    @action(detail=True, methods=['post'], url_path='restaurant/combinations')
    @handles
    def restaurant_combinations(self, request, pk=None):
        business = self._r(need='configure')
        c = tables.save_combination(business, request.data)
        return Response({'id': c.pk}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'restaurant/combinations/(?P<combo_id>[0-9]+)')
    @handles
    def restaurant_combination_detail(self, request, pk=None, combo_id=None):
        from .models import TableCombination
        business = self._r(need='configure')
        c = self._get(business, TableCombination, combo_id)
        if request.method == 'DELETE':
            c.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        tables.save_combination(business, request.data, c)
        return Response({'id': c.pk})

    # availability and reservations

    @action(detail=True, methods=['get'], url_path='restaurant/availability')
    @handles
    def restaurant_availability(self, request, pk=None):
        business = self._r('restaurant_reservations', 'front')
        loc = self._location(business)
        day = config.parse_day(request.query_params.get('date'))
        party = _int_or_none(request.query_params.get('party_size'))
        if party is None:
            raise RestaurantError('Give the number of guests.', fields={'party_size': 'Required.'})
        found = availability.slots(business, loc, day, party, staff=True)
        return Response({'date': day.isoformat(), 'party_size': party,
                         'slots': [availability.slot_dict(s, staff=True) for s in found]})

    @action(detail=True, methods=['get', 'post'], url_path='restaurant/reservations')
    @handles
    def restaurant_reservations(self, request, pk=None):
        from django.db.models import Q
        from .models import Reservation
        business = self._r('restaurant_reservations', 'front')
        if request.method == 'POST':
            data = dict(request.data)
            if data.get('location') not in (None, ''):
                self._location(business)
            res, created, _ = reservations.create(business, data, source=data.get('source') if data.get('source') in
                                                  ('STAFF', 'PHONE') else 'STAFF', actor='STAFF', user=request.user)
            return Response(reservations.staff_dict(res, events=True),
                            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
        qs = self._scoped(business, Reservation.objects.filter(business=business)).select_related(
            'business', 'location', 'service_period')
        p = request.query_params
        if p.get('date'):
            qs = qs.filter(date=config.parse_day(p['date']))
        elif p.get('from') or p.get('to'):
            if p.get('from'):
                qs = qs.filter(date__gte=config.parse_day(p['from'], 'from'))
            if p.get('to'):
                qs = qs.filter(date__lte=config.parse_day(p['to'], 'to'))
        else:
            qs = qs.filter(date__gte=config.local_now(business).date())
        if p.get('status'):
            qs = qs.filter(status__in=p['status'].upper().split(','))
        if p.get('location'):
            qs = qs.filter(location=self._location(business))
        if p.get('q'):
            q = p['q'].strip()[:80]
            qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(email__icontains=q) |
                           Q(reference__iexact=q))
        rows = list(qs.order_by('start_at', 'pk').prefetch_related(reservations.active_allocations_prefetch())[:300])
        return Response({'results': [reservations.staff_dict(r) for r in rows],
                         'counts': _counts(rows)})

    @action(detail=True, methods=['get', 'patch'], url_path=r'restaurant/reservations/(?P<res_id>[0-9]+)')
    @handles
    def restaurant_reservation_detail(self, request, pk=None, res_id=None):
        from .models import Reservation
        business = self._r('restaurant_reservations', 'front')
        res = self._get(business, Reservation, res_id)
        if request.method == 'PATCH':
            res = reservations.reschedule(res, request.data, actor='STAFF', user=request.user)
        return Response(reservations.staff_dict(res, events=True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/reservations/(?P<res_id>[0-9]+)/action')
    @handles
    def restaurant_reservation_action(self, request, pk=None, res_id=None):
        from .models import Reservation
        business = self._r('restaurant_reservations', 'front')
        res = self._get(business, Reservation, res_id)
        act = request.data.get('action')
        note = str(request.data.get('note') or '')[:300]
        mapping = {'confirm': 'CONFIRMED', 'decline': 'DECLINED', 'cancel': 'CANCELLED', 'check_in': 'CHECKED_IN',
                   'no_show': 'NO_SHOW', 'mark_pending': 'PENDING'}
        if act in mapping:
            res = reservations.transition(res, mapping[act], actor='STAFF', user=request.user, note=note,
                                          reason=note if act in ('decline', 'cancel') else '')
        elif act == 'seat':
            sessions.seat(res, user=request.user, table_ids=request.data.get('tables'))
        elif act == 'complete':
            session = getattr(res, 'session', None)
            if session is None or res.status != 'SEATED':
                raise RestaurantError('Only a seated reservation can be completed.', 'not_allowed', 409)
            sessions.end(session, user=request.user)
        elif act == 'tables':
            reservations.assign_tables(res, request.data.get('tables'), user=request.user)
        elif act == 'note':
            reservations.add_note(res, request.data.get('note'), request.user)
        else:
            raise RestaurantError('Unknown action.', fields={'action': 'Unknown action.'})
        res.refresh_from_db()
        return Response(reservations.staff_dict(res, events=True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/convert-request/(?P<request_id>[0-9]+)')
    @handles
    def restaurant_convert_request(self, request, pk=None, request_id=None):
        from .models import CustomerRequest
        business = self._r('restaurant_reservations', 'front')
        cr = get_object_or_404(CustomerRequest, pk=request_id, business=business)
        if cr.business_location_id and not duty.access.scope_for(request.user, business).can_see_location(
                cr.business_location_id):
            raise RestaurantError('Not found.', 'not_found', 404)
        res = reservations.convert_request(cr, request.data, user=request.user)
        return Response(reservations.staff_dict(res, events=True), status=status.HTTP_201_CREATED)

    # waitlist, walk-ins and sessions

    @action(detail=True, methods=['get', 'post'], url_path='restaurant/waitlist')
    @handles
    def restaurant_waitlist(self, request, pk=None):
        from .models import WaitlistEntry
        business = self._r(need='front')
        if request.method == 'POST':
            entry = waitlist.join(business, request.data, source='STAFF', actor='STAFF', user=request.user)
            return Response(waitlist.entry_dict(entry, True), status=status.HTTP_201_CREATED)
        day = config.parse_day(request.query_params['date']) if request.query_params.get('date') else \
            config.local_now(business).date()
        qs = self._scoped(business, WaitlistEntry.objects.filter(business=business, date=day)).select_related(
            'business', 'location', 'reservation')
        active = request.query_params.get('all') != '1'
        if active:
            qs = qs.filter(status__in=waitlist.ACTIVE)
        return Response({'date': day.isoformat(), 'results': [waitlist.entry_dict(e, True) for e in qs[:100]]})

    @action(detail=True, methods=['post'], url_path=r'restaurant/waitlist/(?P<entry_id>[0-9]+)')
    @handles
    def restaurant_waitlist_detail(self, request, pk=None, entry_id=None):
        from .models import WaitlistEntry
        business = self._r(need='front')
        entry = self._get(business, WaitlistEntry, entry_id)
        if 'priority' in request.data:
            value = request.data['priority']
            if isinstance(value, bool) or not isinstance(value, int) or not -10 <= value <= 10:
                raise RestaurantError('Priority from -10 to 10.', fields={'priority': 'From -10 to 10.'})
            entry.priority = value
            entry.save(update_fields=['priority', 'updated_at'])
        if request.data.get('status'):
            entry = waitlist.set_status(entry, request.data['status'], user=request.user,
                                        outcome=str(request.data.get('outcome') or ''))
        return Response(waitlist.entry_dict(entry, True))

    @action(detail=True, methods=['post'], url_path='restaurant/walk-ins')
    @handles
    def restaurant_walk_ins(self, request, pk=None):
        business = self._r(need='front')
        if request.data.get('location') not in (None, ''):
            self._location(business)
        session = sessions.walk_in(business, request.data, user=request.user)
        return Response(sessions.session_dict(session), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='restaurant/sessions')
    @handles
    def restaurant_sessions(self, request, pk=None):
        from .models import DiningSession
        business = self._r(need='service')
        qs = self._scoped(business, DiningSession.objects.filter(business=business, status='SEATED')).select_related(
            'reservation', 'waiter')
        return Response({'results': [sessions.session_dict(s) for s in qs.order_by('seated_at')]})

    @action(detail=True, methods=['post'], url_path=r'restaurant/sessions/(?P<session_id>[0-9]+)/action')
    @handles
    def restaurant_session_action(self, request, pk=None, session_id=None):
        from .models import DiningSession
        business = self._r(need='front')
        s = self._get(business, DiningSession, session_id)
        act = request.data.get('action')
        if act == 'move':
            s = sessions.move(s, request.data.get('tables'), user=request.user)
        elif act == 'end':
            s = sessions.end(s, user=request.user)
        elif act == 'extend':
            s = sessions.extend(s, request.data.get('minutes'), user=request.user)
        else:
            raise RestaurantError('Unknown action.', fields={'action': 'Unknown action.'})
        s.refresh_from_db()
        return Response(sessions.session_dict(s))

    # orders and kitchen

    @action(detail=True, methods=['post'], url_path='restaurant/orders/quote')
    @handles
    def restaurant_order_quote(self, request, pk=None):
        business = self._r('restaurant_orders', 'service')
        staff_discount = 'payments' in duty.duties(request.user, business)
        return Response(orders.quote(business, request.data, staff=staff_discount))

    @action(detail=True, methods=['get', 'post'], url_path='restaurant/orders')
    @handles
    def restaurant_orders(self, request, pk=None):
        from .models import Order
        business = self._r('restaurant_orders', 'service')
        if request.method == 'POST':
            data = dict(request.data)
            if data.get('discount') and 'payments' not in duty.duties(request.user, business):
                raise RestaurantError('Your role does not allow discounts.', 'forbidden', 403)
            if data.get('location') not in (None, ''):
                self._location(business)
            order, created, _ = orders.create(business, data, source='STAFF', actor='STAFF', user=request.user)
            return Response(orders.staff_dict(order, True), status=status.HTTP_201_CREATED if created else 200)
        qs = self._scoped(business, Order.objects.filter(business=business)).select_related('session')
        p = request.query_params
        if p.get('status'):
            qs = qs.filter(status__in=p['status'].upper().split(','))
        elif p.get('all') != '1':
            qs = qs.exclude(status__in=('COMPLETED', 'CANCELLED')) | \
                self._scoped(business, Order.objects.filter(business=business, status__in=('COMPLETED', 'CANCELLED'),
                                                            updated_at__gte=timezone.now() - timedelta(hours=12)))
        if p.get('payment_status'):
            qs = qs.filter(payment_status__in=p['payment_status'].upper().split(','))
        if p.get('session'):
            qs = qs.filter(session_id=_int_or_none(p['session']))
        return Response({'results': [orders.staff_dict(o) for o in qs.order_by('-created_at')[:200]],
                         'currency': config.get(business).currency,
                         'can_take_payments': 'payments' in duty.duties(request.user, business)})

    @action(detail=True, methods=['get', 'patch'], url_path=r'restaurant/orders/(?P<order_id>[0-9]+)')
    @handles
    def restaurant_order_detail(self, request, pk=None, order_id=None):
        from .models import Order
        business = self._r('restaurant_orders', 'service')
        order = self._get(business, Order, order_id)
        if request.method == 'PATCH':
            if request.data.get('discount') and 'payments' not in duty.duties(request.user, business):
                raise RestaurantError('Your role does not allow discounts.', 'forbidden', 403)
            order = orders.replace_lines(order, request.data, user=request.user)
        return Response(orders.staff_dict(order, True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/orders/(?P<order_id>[0-9]+)/status')
    @handles
    def restaurant_order_status(self, request, pk=None, order_id=None):
        from .models import Order
        business = self._r('restaurant_orders')
        mine = duty.duties(request.user, business)
        to = request.data.get('status')
        need = 'kitchen' if to in ('IN_PREPARATION', 'READY') and 'service' not in mine else 'service'
        duty.require(request.user, business, need)
        order = self._get(business, Order, order_id)
        if to == 'CANCELLED' and order.payments.exists() and 'payments' not in mine:
            raise RestaurantError('Payments are recorded on this order; a manager must cancel it.', 'forbidden', 403)
        order = orders.transition(order, to, actor='STAFF', user=request.user,
                                  reason=str(request.data.get('reason') or ''))
        return Response(orders.staff_dict(order, True))

    @action(detail=True, methods=['post'], url_path=r'restaurant/orders/(?P<order_id>[0-9]+)/payments')
    @handles
    def restaurant_order_payments(self, request, pk=None, order_id=None):
        from .models import Order
        business = self._r('restaurant_orders', 'payments')
        order = self._get(business, Order, order_id)
        kind = 'REFUND' if request.data.get('kind') == 'REFUND' else 'PAYMENT'
        order = orders.record_payment(order, request.data, user=request.user, kind=kind)
        return Response(orders.staff_dict(order, True), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='restaurant/kitchen')
    @handles
    def restaurant_kitchen(self, request, pk=None):
        from .models import KitchenStation
        business = self._r('restaurant_orders', 'kitchen')
        loc = self._location(business) if request.query_params.get('location') else None
        station = _int_or_none(request.query_params.get('station'))
        board = orders.kitchen_board(business, location=loc, station=station)
        if request.query_params.get('version') and request.query_params['version'] == board['version']:
            return Response({'unchanged': True, 'version': board['version']})
        board['stations'] = [{'id': s.pk, 'name': s.name} for s in
                             KitchenStation.objects.filter(business=business, active=True)]
        board['poll_seconds'] = 5
        return Response(board)

    @action(detail=True, methods=['post'], url_path=r'restaurant/kitchen/lines/(?P<line_id>[0-9]+)')
    @handles
    def restaurant_kitchen_line(self, request, pk=None, line_id=None):
        from .models import OrderLine
        business = self._r('restaurant_orders')
        mine = duty.duties(request.user, business)
        to = request.data.get('status')
        duty.require(request.user, business, 'service' if to == 'SERVED' and 'kitchen' not in mine else 'kitchen')
        line = get_object_or_404(OrderLine, pk=line_id, business=business)
        if line.order.location_id and not duty.access.scope_for(request.user, business).can_see_location(
                line.order.location_id):
            raise RestaurantError('Not found.', 'not_found', 404)
        line = orders.set_line_status(line, to, user=request.user)
        return Response(orders.line_dict(line))

    @action(detail=True, methods=['get'], url_path='restaurant/reports')
    @handles
    def restaurant_reports(self, request, pk=None):
        business = self._r(need='reports')
        today = config.local_now(business).date()
        start = config.parse_day(request.query_params['from'], 'from') if request.query_params.get('from') else \
            today - timedelta(days=6)
        end = config.parse_day(request.query_params['to'], 'to') if request.query_params.get('to') else today
        if end < start or (end - start).days > 366:
            raise RestaurantError('Choose up to a year, with the end after the start.', fields={'to': 'Bad range.'})
        loc = self._location(business) if request.query_params.get('location') else None
        if loc is None and duty.access.scope_for(request.user, business).location_ids is not None:
            raise RestaurantError('Choose one of your locations.', fields={'location': 'Required.'})
        return Response(stats.summary(business, start, end, loc))


def _allergens():
    from .models import MenuItem
    return list(MenuItem.ALLERGENS)


def _dietary():
    from .models import MenuItem
    return list(MenuItem.DIETARY)


def _counts(rows):
    out = {'reservations': len(rows), 'covers': 0, 'by_status': {}}
    for r in rows:
        out['by_status'][r.status] = out['by_status'].get(r.status, 0) + 1
        if r.status not in ('CANCELLED', 'DECLINED', 'NO_SHOW'):
            out['covers'] += r.party_size
    return out


# ── public and customer endpoints ────────────────────────────────────────

def _restaurant_page(request, slug, capability='restaurant_operations'):
    from .platform import entitlements
    business, row = _page(slug, request)
    if (business.industry or 'general') != 'restaurant' or not entitlements.allowed(business, capability):
        raise RestaurantError('Not available.', 'not_available', 404)
    return business, row


def _json_body(request):
    data = request.data
    if not isinstance(data, dict):
        raise RestaurantError('The form could not be read.')
    website = data.get('website')
    if website:
        raise RestaurantError('The form could not be submitted.', 'rejected')    # honeypot
    return data


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
@handles
def public_restaurant(request, slug):
    from .models import DiningArea
    from .platform import entitlements
    business, row = _restaurant_page(request, slug)
    s = config.get(business)
    loc = config.default_location(business)
    return Response({
        'currency': s.currency, 'cuisine': s.cuisine,
        'reservations': {'enabled': s.reservations_enabled and entitlements.allowed(business, 'restaurant_reservations'),
                         'max_party_size': s.max_party_size, 'max_advance_days': s.max_advance_days,
                         'confirmation': s.confirmation_mode, 'policy': s.reservation_policy,
                         'cancellation_policy': s.cancellation_policy, 'late_arrival_policy': s.late_arrival_policy,
                         'cancellation_cutoff_minutes': s.cancellation_cutoff_minutes},
        'waitlist': {'enabled': s.waitlist_enabled},
        'orders': {'enabled': s.orders_enabled and s.online_orders_enabled and
                   entitlements.allowed(business, 'restaurant_orders'),
                   'types': [t for t in s.order_types if t != 'DINE_IN'], 'payment': 'Pay at the restaurant.',
                   'ready_in_minutes': s.kitchen_delay_minutes},
        'areas': [{'id': a.pk, 'name': a.name, 'description': a.description}
                  for a in DiningArea.objects.filter(business=business, location=loc, visible=True, active=True)],
        'today': config.local_now(business, loc).date().isoformat(),
        'location': {'id': loc.pk, 'name': loc.name} if loc else None})


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
@handles
def public_menu(request, slug):
    business, row = _restaurant_page(request, slug, 'restaurant_menu')
    loc = config.default_location(business)
    return Response({'menus': menu.menu_tree(business, loc, public=True, show_price=row.show_prices),
                     'currency': config.get(business).currency,
                     'allergen_notice': 'Allergen information is as stated by the restaurant. If you have an allergy, '
                                        'please tell the staff before ordering.'})


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
@handles
def public_availability(request, slug):
    business, row = _restaurant_page(request, slug, 'restaurant_reservations')
    loc = config.default_location(business)
    day = config.parse_day(request.query_params.get('date'))
    party = _int_or_none(request.query_params.get('party_size'))
    if party is None:
        raise RestaurantError('Give the number of guests.', fields={'party_size': 'Required.'})
    area = reservations._area(business, loc, request.query_params.get('area'))
    found = availability.slots(business, loc, day, party, area=area)
    return Response({'date': day.isoformat(), 'party_size': party, 'times': [availability.slot_dict(s) for s in found]})


def _published(row):
    if not row.published:
        raise RestaurantError('This page is not published yet.', 'not_published', 409)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([SubmitMinuteThrottle, SubmitHourThrottle])
@handles
def public_reserve(request, slug):
    business, row = _restaurant_page(request, slug, 'restaurant_reservations')
    _published(row)
    data = _json_body(request)
    found = customer_access.from_request(request, business)
    res, created, token = reservations.create(
        business, {k: v for k, v in data.items() if k != 'tables'},
        source='PORTAL' if found is not None and found.scope == 'PORTAL' else 'CUSTOMER_PAGE', actor='CUSTOMER',
        access=found, customer=found.customer if found is not None and found.scope == 'PORTAL' else None)
    if not created:
        if (timezone.now() - res.created_at).total_seconds() > 3600:
            return _err('This reservation was already made.', 409, 'duplicate')
        return Response({'reservation': reservations.customer_dict(res), 'created': False, 'access': None})
    body = {'reservation': reservations.customer_dict(res), 'created': True,
            'message': ('Your table is confirmed.' if res.status == 'CONFIRMED' else
                        'Your table is held. The restaurant will confirm your reservation.'),
            'access': {'token': token, 'scope': 'REQUEST'} if token else None}
    return Response(body, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([SubmitMinuteThrottle, SubmitHourThrottle])
@handles
def public_waitlist(request, slug):
    business, row = _restaurant_page(request, slug)
    _published(row)
    data = _json_body(request)
    found = customer_access.from_request(request, business)
    portal_customer = found.customer if found is not None and found.scope == 'PORTAL' else None
    entry = waitlist.join(business, data, source='PORTAL' if portal_customer else 'CUSTOMER_PAGE', actor='CUSTOMER',
                          customer=portal_customer, access=found)
    return Response({'waitlist': waitlist.customer_dict(entry)}, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PublicReadThrottle])
@handles
def public_order_quote(request, slug):
    business, row = _restaurant_page(request, slug, 'restaurant_orders')
    return Response(orders.quote(business, _json_body(request), public=True))


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([SubmitMinuteThrottle, SubmitHourThrottle])
@handles
def public_order(request, slug):
    business, row = _restaurant_page(request, slug, 'restaurant_orders')
    _published(row)
    data = _json_body(request)
    found = customer_access.from_request(request, business)
    portal_customer = found.customer if found is not None and found.scope == 'PORTAL' else None
    data = {k: v for k, v in data.items() if k not in ('discount', 'session', 'draft')}
    order, created, token = orders.create(business, data, source='PORTAL' if portal_customer else 'CUSTOMER_PAGE',
                                          actor='CUSTOMER', customer=portal_customer, access=found)
    if not created:
        if (timezone.now() - order.created_at).total_seconds() > 3600:
            return _err('This order was already placed.', 409, 'duplicate')
        return Response({'order': orders.customer_dict(order), 'created': False, 'access': None})
    return Response({'order': orders.customer_dict(order), 'created': True,
                     'message': 'Your order was sent to the restaurant. It is not accepted until they accept it. '
                                'Pay at the restaurant.',
                     'access': {'token': token, 'scope': 'REQUEST'} if token else None},
                    status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalThrottle])
@handles
def portal_reservation(request, slug, reference, op=None):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    res = restaurant_portal.get_reservation(found, reference)
    if res is None:
        return _err('Not found.', 404)
    if request.method == 'POST':
        if not PortalWriteThrottle().allow_request(request, None):
            return _err('Too many changes. Try again in a minute.', 429)
        if op == 'cancel':
            res = reservations.transition(res, 'CANCELLED', actor='CUSTOMER',
                                          reason=str(request.data.get('reason') or 'Cancelled by the customer')[:300])
        elif op == 'change':
            res = reservations.reschedule(res, {k: request.data[k] for k in ('date', 'time', 'party_size')
                                                if k in request.data}, actor='CUSTOMER')
        else:
            return _err('Not found.', 404)
    return Response({'reservation': reservations.customer_dict(res)})


@api_view(['GET', 'POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalThrottle])
@handles
def portal_order(request, slug, reference, op=None):
    business, row, found, error = _access(request, slug)
    if error:
        return error
    order = restaurant_portal.get_order(found, reference)
    if order is None:
        return _err('Not found.', 404)
    if request.method == 'POST':
        if op != 'cancel':
            return _err('Not found.', 404)
        if not PortalWriteThrottle().allow_request(request, None):
            return _err('Too many changes. Try again in a minute.', 429)
        order = orders.transition(order, 'CANCELLED', actor='CUSTOMER', reason='Cancelled by the customer')
    return Response({'order': orders.customer_dict(order)})


@api_view(['POST'])
@permission_classes([permissions.AllowAny])
@throttle_classes([PortalWriteThrottle])
@handles
def portal_waitlist_cancel(request, slug, entry_id):
    business, row, found, error = _access(request, slug, portal_only=True)
    if error:
        return error
    entry = restaurant_portal.waitlist_for(found).filter(pk=entry_id).first()
    if entry is None:
        return _err('Not found.', 404)
    entry = waitlist.set_status(entry, 'CANCELLED', actor='CUSTOMER', outcome='Cancelled by the customer')
    return Response({'waitlist': waitlist.customer_dict(entry)})
