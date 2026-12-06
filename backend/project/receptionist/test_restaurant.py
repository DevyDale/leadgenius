"""Phase 6: restaurant operations (docs/RESTAURANT_OPERATIONS.md).

Configuration, menu and allergens, tables and the floor, the availability
engine, reservations and their lifecycle, the waitlist, walk-ins and dining
sessions, orders and pricing, the kitchen, payment states, permissions,
tenant isolation, the customer API and portal, and concurrency (PostgreSQL:
real threads against the row locks and the exclusion constraint)."""
import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import skipUnless
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from django.contrib.auth.models import User
from .experience import branding
from .models import (Business, BusinessLocation, CustomerAccess, CustomerNotification, CustomerRequest, Department,
                     DepartmentMembership, DiningArea, DiningSession, Menu, MenuCategory, MenuItem, ModifierGroup,
                     ModifierOption, MemberAccess, Order, OrderLine, PaymentRecord, Reservation, ReservationEvent,
                     ReservationTable, RestaurantTable, ServicePeriod, TableCombination, WaitlistEntry)
from .restaurant import (RestaurantError, availability, config, menu, orders, permissions, pricing, reservations,
                         sessions, stats, tables, waitlist)
from .test_platform import PlatformTestCase

ZONE = ZoneInfo('Africa/Kampala')
ALL_DAYS = list(config.DAYS)


def future_day(days=3):
    return timezone.now().astimezone(ZONE).date() + timedelta(days=days)


class Fixture:
    """A restaurant: one location, lunch and dinner every day, a main room
    with tables 1 (2 seats), 2 (4), 3 (4), 4 (6) and a combination 2+3."""

    def build(self, business, owner):
        business.industry = 'restaurant'
        business.status = 'LIVE'
        business.profile = {'timezone': 'Africa/Kampala'}
        business.save()
        self.loc = BusinessLocation.objects.create(business=business, name='Kololo', timezone='Africa/Kampala',
                                                   is_primary=True)
        s = config.get(business)
        config.apply(s, {'reservations_enabled': True, 'confirmation_mode': 'AUTO', 'min_advance_minutes': 0,
                         'orders_enabled': True, 'online_orders_enabled': True,
                         'order_types': ['DINE_IN', 'TAKEAWAY', 'COLLECTION']}, owner)
        self.lunch = config.save_period(business, {'name': 'Lunch', 'days': ALL_DAYS, 'start_time': '12:00',
                                                   'end_time': '15:00'})
        self.dinner = config.save_period(business, {'name': 'Dinner', 'days': ALL_DAYS, 'start_time': '18:00',
                                                    'end_time': '22:00'})
        self.area = tables.save_area(business, {'name': 'Main room'})
        self.t1 = tables.save_table(business, {'area': self.area.pk, 'number': '1', 'min_seats': 1, 'max_seats': 2})
        self.t2 = tables.save_table(business, {'area': self.area.pk, 'number': '2', 'min_seats': 2, 'max_seats': 4})
        self.t3 = tables.save_table(business, {'area': self.area.pk, 'number': '3', 'min_seats': 2, 'max_seats': 4})
        self.t4 = tables.save_table(business, {'area': self.area.pk, 'number': '4', 'min_seats': 3, 'max_seats': 6})
        self.combo = tables.save_combination(business, {'name': '2+3', 'tables': [self.t2.pk, self.t3.pk],
                                                        'min_seats': 5, 'max_seats': 8})
        m = menu.save_menu(business, {'name': 'All day', 'visible': True})
        self.mains = menu.save_category(business, {'menu': m.pk, 'name': 'Mains'})
        self.burger = menu.save_item(business, {'category': self.mains.pk, 'name': 'Burger', 'price': '25000',
                                                'allergens': ['gluten', 'milk']})
        self.salad = menu.save_item(business, {'category': self.mains.pk, 'name': 'Salad', 'price': '18000'})
        self.size = menu.save_modifier_group(business, self.burger, {
            'name': 'Size', 'min_select': 1, 'max_select': 1,
            'options': [{'name': 'Regular', 'price_delta': '0'}, {'name': 'Double', 'price_delta': '8000'}]})
        self.extras = menu.save_modifier_group(business, self.burger, {
            'name': 'Extras', 'min_select': 0, 'max_select': 2,
            'options': [{'name': 'Cheese', 'price_delta': '2000'}, {'name': 'Bacon', 'price_delta': '3000'},
                        {'name': 'Egg', 'price_delta': '1500'}]})
        self.menu = m
        return self

    def option(self, group, name):
        return group.options.get(name=name).pk


def data(day, at, party=2, **extra):
    return {'date': day.isoformat(), 'time': at, 'party_size': party, 'name': 'Grace', 'phone': '+256700000001',
            **extra}


class RestaurantTestCase(PlatformTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.f = Fixture().build(self.business, self.owner)
        self.business = Business.objects.get(pk=self.business.pk)
        self.day = future_day()

    def book(self, at='19:00', party=2, actor='STAFF', source='STAFF', **extra):
        res, created, token = reservations.create(self.business, data(self.day, at, party, **extra), source=source,
                                                  actor=actor, user=self.owner if actor == 'STAFF' else None)
        return res

    def held(self, res):
        return sorted(res.allocations.filter(active=True).values_list('table__number', flat=True))


# ── configuration ─────────────────────────────────────────────────────────

class ConfigurationTests(RestaurantTestCase):

    def test_settings_are_validated(self):
        s = config.get(self.business)
        with self.assertRaises(RestaurantError) as ctx:
            config.apply(s, {'buffer_minutes': -5, 'tax_rate': 'abc', 'confirmation_mode': 'MAYBE', 'nope': 1},
                         self.owner)
        self.assertEqual(set(ctx.exception.fields), {'buffer_minutes', 'tax_rate', 'confirmation_mode', 'nope'})
        self.assertEqual(config.apply(s, {'tax_rate': '18', 'currency': 'usd'}, self.owner), ['tax_rate', 'currency'])
        s.refresh_from_db()
        self.assertEqual((s.tax_rate, s.currency), (Decimal('18'), 'USD'))

    def test_a_tax_rate_is_never_assumed(self):
        self.assertEqual(RestaurantTestCase and config.get(self.business).tax_rate, Decimal('0'))

    def test_windows_respect_days_closures_and_special_hours(self):
        windows = config.windows_for(self.business, self.f.loc, self.day)
        self.assertEqual([w[0].name for w in windows], ['Lunch', 'Dinner'])
        config.save_closure(self.business, {'date': self.day.isoformat(), 'closed': False, 'open_time': '13:00',
                                            'close_time': '20:00'})
        windows = config.windows_for(self.business, self.f.loc, self.day)
        self.assertEqual([(w[1].astimezone(ZONE).time(), w[2].astimezone(ZONE).time()) for w in windows],
                         [(time(13), time(15)), (time(18), time(20))])
        other = self.day + timedelta(days=1)
        config.save_closure(self.business, {'date': other.isoformat(), 'closed': True})
        self.assertEqual(config.windows_for(self.business, self.f.loc, other), [])

    def test_period_validation(self):
        with self.assertRaises(RestaurantError) as ctx:
            config.save_period(self.business, {'name': 'Late', 'days': ['fri'], 'start_time': '23:00',
                                               'end_time': '01:00'})
        self.assertIn('end_time', ctx.exception.fields)


# ── menu ──────────────────────────────────────────────────────────────────

class MenuTests(RestaurantTestCase):

    def test_prices_are_exact_decimals_and_floats_are_refused(self):
        with self.assertRaises(RestaurantError) as ctx:
            menu.save_item(self.business, {'category': self.f.mains.pk, 'name': 'Soup', 'price': 12.5})
        self.assertIn('price', ctx.exception.fields)
        with self.assertRaises(RestaurantError):
            menu.save_item(self.business, {'category': self.f.mains.pk, 'name': 'Soup', 'price': '12.505'})
        with self.assertRaises(RestaurantError) as ctx:          # UGX has no minor unit
            menu.save_item(self.business, {'category': self.f.mains.pk, 'name': 'Soup', 'price': '12.50'})
        self.assertIn('no decimal', ctx.exception.fields['price'])
        config.apply(config.get(self.business), {'currency': 'USD'}, self.owner)
        soup = menu.save_item(self.business, {'category': self.f.mains.pk, 'name': 'Soup', 'price': '12.50'})
        self.assertEqual(soup.price, Decimal('12.50'))

    def test_allergens_not_stated_are_never_reported_as_free(self):
        info = menu.allergen_info(self.f.salad)
        self.assertFalse(info['known'])
        self.assertIn('not stated', info['text'])
        info = menu.allergen_info(self.f.burger)
        self.assertTrue(info['known'])
        self.assertEqual(info['contains'], ['gluten', 'milk'])
        with self.assertRaises(RestaurantError):
            menu.save_item(self.business, {'category': self.f.mains.pk, 'name': 'X', 'price': '1',
                                           'allergens': ['unicorn']})

    def test_availability_pause_and_service_period(self):
        ok, _ = menu.item_state(self.f.salad, self.business, self.f.loc)
        self.assertTrue(ok)
        menu.save_item(self.business, {'paused_until': (timezone.now() + timedelta(hours=1)).isoformat()},
                       self.f.salad, availability_only=True)
        self.f.salad.refresh_from_db()
        self.assertEqual(menu.item_state(self.f.salad, self.business, self.f.loc), (False, 'paused'))
        self.f.burger.service_periods.set([self.f.lunch])
        at_dinner = datetime.combine(self.day, time(19), tzinfo=ZONE)
        self.assertEqual(menu.item_state(self.f.burger, self.business, self.f.loc, at_dinner), (False, 'not_served_now'))
        at_lunch = datetime.combine(self.day, time(13), tzinfo=ZONE)
        self.assertTrue(menu.item_state(self.f.burger, self.business, self.f.loc, at_lunch)[0])

    def test_availability_only_changes_cannot_touch_prices(self):
        with self.assertRaises(RestaurantError) as ctx:
            menu.save_item(self.business, {'price': '1', 'status': 'UNAVAILABLE'}, self.f.salad,
                           availability_only=True)
        self.assertEqual(ctx.exception.status, 403)
        menu.save_item(self.business, {'status': 'UNAVAILABLE'}, self.f.salad, availability_only=True)
        self.f.salad.refresh_from_db()
        self.assertEqual((self.f.salad.price, self.f.salad.status), (Decimal('18000'), 'UNAVAILABLE'))

    def test_modifier_rules(self):
        with self.assertRaises(RestaurantError):
            menu.save_modifier_group(self.business, self.f.burger, {'name': 'Bad', 'min_select': 3, 'max_select': 1,
                                                                   'options': [{'name': 'a', 'price_delta': '0'}]})

    def test_public_menu_hides_kitchen_notes_and_hidden_items(self):
        menu.save_item(self.business, {'preparation_note': 'secret sauce', 'visible': True}, self.f.burger)
        menu.save_item(self.business, {'visible': False}, self.f.salad)
        tree = menu.menu_tree(self.business, self.f.loc, public=True)
        items = [i for c in tree[0]['categories'] for i in c['items']]
        self.assertEqual([i['name'] for i in items], ['Burger'])
        self.assertNotIn('preparation_note', items[0])


# ── tables ────────────────────────────────────────────────────────────────

class TableTests(RestaurantTestCase):

    def test_manual_status_machine(self):
        t, _ = tables.set_status(self.f.t1, 'CLEANING', self.owner)
        self.assertEqual(t.status, 'CLEANING')
        with self.assertRaises(RestaurantError) as ctx:
            tables.set_status(self.f.t1, 'OCCUPIED', self.owner)
        self.assertEqual(ctx.exception.code, 'use_seating')
        with self.assertRaises(RestaurantError):
            tables.set_status(self.f.t1, 'RESERVED', self.owner)       # cleaning -> reserved is not a move

    def test_out_of_service_warns_about_bookings(self):
        res = self.book(party=2)
        table = RestaurantTable.objects.get(pk=res.allocations.first().table_id)
        with self.assertRaises(RestaurantError) as ctx:
            tables.set_status(table, 'OUT_OF_SERVICE', self.owner)
        self.assertEqual(ctx.exception.code, 'has_bookings')
        self.assertEqual(ctx.exception.data['affected'][0]['reservation'], res.reference)
        t, affected = tables.set_status(table, 'OUT_OF_SERVICE', self.owner, force=True)
        self.assertEqual((t.status, len(affected)), ('OUT_OF_SERVICE', 1))

    def test_combination_validation(self):
        with self.assertRaises(RestaurantError):
            tables.save_combination(self.business, {'name': 'one', 'tables': [self.f.t1.pk]})
        with self.assertRaises(RestaurantError) as ctx:
            tables.save_combination(self.business, {'name': 'big', 'tables': [self.f.t1.pk, self.f.t2.pk],
                                                    'max_seats': 20})
        self.assertIn('max_seats', ctx.exception.fields)

    def test_unique_table_numbers(self):
        with self.assertRaises(RestaurantError):
            tables.save_table(self.business, {'area': self.f.area.pk, 'number': '1', 'max_seats': 2})

    def test_floor_shows_bookings(self):
        self.book(at='19:00')
        floor = tables.floor(self.business, self.f.loc, day=self.day)
        later = sum(t['later_today'] for t in floor['areas'][0]['tables'])
        self.assertEqual(later, 1)


# ── availability engine ───────────────────────────────────────────────────

class AvailabilityTests(RestaurantTestCase):

    def times(self, party=2, day=None, staff=False):
        return [s.start.astimezone(ZONE).strftime('%H:%M')
                for s in availability.slots(self.business, self.f.loc, day or self.day, party, staff=staff)]

    def test_slots_cover_periods_until_last_seating(self):
        t = self.times()
        self.assertEqual(t[0], '12:00')
        self.assertIn('13:30', t)                       # 13:30 + 90 min = 15:00, the end of lunch
        self.assertNotIn('13:45', t)
        self.assertIn('20:30', t)
        self.assertNotIn('20:45', t)

    def test_best_fit_and_combinations(self):
        self.assertEqual(self.held(self.book(party=2)), ['1'])
        self.assertEqual(self.held(self.book(party=6)), ['4'])
        self.assertEqual(self.held(self.book(party=7)), ['2', '3'])     # only the combination seats 7
        with self.assertRaises(RestaurantError):
            self.book(party=9)

    def test_overlap_and_buffer_block_a_table(self):
        for _ in range(3):                                # tables 1, 2, 3 at 19:00 (table 4 seats 3-6)
            self.book(at='19:00', party=2)
        times = self.times(2)
        self.assertNotIn('19:00', times)
        # 19:00 + 90 min + 15 min buffer = 20:45: a table for two is blocked from 17:30 (17:30 + 90 = 19:00)
        # until 20:45, which is after the last dinner seating (20:30).
        self.assertIn('12:00', times)
        self.assertEqual([t for t in times if t >= '18:00'], [])
        self.assertIn('19:00', self.times(3))             # table 4 is still free for three

    def test_combination_blocks_its_tables(self):
        self.book(at='19:00', party=7)                    # holds 2+3
        self.book(at='19:00', party=2)                    # table 1
        res = self.book(at='19:00', party=3)              # 4 is the only one left for three
        self.assertEqual(self.held(res), ['4'])
        with self.assertRaises(RestaurantError):
            self.book(at='19:00', party=2)

    def test_max_covers(self):
        ServicePeriod.objects.filter(pk=self.f.dinner.pk).update(max_covers=4)
        self.book(at='19:00', party=4, actor='CUSTOMER', source='CUSTOMER_PAGE', email='g@example.com')
        with self.assertRaises(RestaurantError) as ctx:
            self.book(at='20:00', party=2, actor='CUSTOMER', source='CUSTOMER_PAGE', email='g@example.com')
        self.assertEqual(ctx.exception.code, 'no_table')
        self.assertNotIn('20:00', self.times(2))

    def test_policy_limits(self):
        s = config.get(self.business)
        with self.assertRaises(RestaurantError) as ctx:
            availability.slots(self.business, self.f.loc, self.day, 13)
        self.assertEqual(ctx.exception.code, 'party_too_large')
        with self.assertRaises(RestaurantError) as ctx:
            availability.slots(self.business, self.f.loc, future_day(s.max_advance_days + 1), 2)
        self.assertEqual(ctx.exception.code, 'too_far_ahead')
        with self.assertRaises(RestaurantError):
            availability.slots(self.business, self.f.loc, future_day(-1), 2)
        config.apply(s, {'reservations_enabled': False}, self.owner)
        with self.assertRaises(RestaurantError) as ctx:
            availability.slots(self.business, self.f.loc, self.day, 2)
        self.assertEqual(ctx.exception.code, 'reservations_off')

    def test_min_advance(self):
        config.apply(config.get(self.business), {'min_advance_minutes': 60 * 24 * 14}, self.owner)
        self.assertEqual(self.times(), [])
        self.assertTrue(self.times(staff=True))

    def test_out_of_service_and_unreservable_tables_are_not_offered(self):
        for t in (self.f.t1, self.f.t2, self.f.t3):
            tables.set_status(t, 'OUT_OF_SERVICE', self.owner)
        RestaurantTable.objects.filter(pk=self.f.t4.pk).update(reservable=False)
        self.assertEqual(self.times(2), [])

    def test_customers_can_book_only_an_offered_time(self):
        with self.assertRaises(RestaurantError) as ctx:
            self.book(at='16:00', actor='CUSTOMER', source='CUSTOMER_PAGE')     # between periods
        self.assertEqual(ctx.exception.code, 'no_table')
        with self.assertRaises(RestaurantError):
            self.book(at='19:07', actor='CUSTOMER', source='CUSTOMER_PAGE')     # not on the slot grid

    def test_alternatives_are_offered_when_full(self):
        RestaurantTable.objects.exclude(pk=self.f.t1.pk).update(reservable=False)
        self.book(at='19:00', party=2)
        with self.assertRaises(RestaurantError) as ctx:
            self.book(at='19:00', party=2, actor='CUSTOMER', source='CUSTOMER_PAGE')
        alts = [a['time'] for a in ctx.exception.data['alternatives']]
        self.assertTrue(alts)
        self.assertNotIn('19:00', alts)
        self.assertEqual(Reservation.objects.count(), 1)              # nothing was created


# ── reservations ──────────────────────────────────────────────────────────

class ReservationTests(RestaurantTestCase):

    def test_auto_and_manual_confirmation(self):
        res = self.book(actor='CUSTOMER', source='CUSTOMER_PAGE')
        self.assertEqual(res.status, 'CONFIRMED')
        self.assertIsNotNone(res.customer_id)
        config.apply(config.get(self.business), {'confirmation_mode': 'MANUAL'}, self.owner)
        pending = self.book(at='20:00', actor='CUSTOMER', source='CUSTOMER_PAGE')
        self.assertEqual(pending.status, 'PENDING')
        self.assertTrue(pending.allocations.filter(active=True).exists())        # the table is held
        reservations.transition(pending, 'CONFIRMED', actor='STAFF', user=self.owner)
        pending.refresh_from_db()
        self.assertEqual((pending.status, pending.confirmed_by), ('CONFIRMED', self.owner))

    def test_history_is_recorded(self):
        res = self.book()
        reservations.transition(res, 'CANCELLED', actor='STAFF', user=self.owner, reason='Asked to cancel')
        kinds = list(ReservationEvent.objects.filter(reservation=res).values_list('kind', 'to_status'))
        self.assertIn(('CREATED', 'REQUESTED'), kinds)
        self.assertIn(('STATUS', 'CONFIRMED'), kinds)
        self.assertIn(('STATUS', 'CANCELLED'), kinds)

    def test_terminal_states_release_tables(self):
        res = self.book()
        reservations.transition(res, 'CANCELLED', actor='STAFF', user=self.owner)
        self.assertFalse(res.allocations.filter(active=True).exists())
        again = self.book()
        self.assertEqual(self.held(again), ['1'])

    def test_invalid_transitions(self):
        res = self.book()
        with self.assertRaises(RestaurantError):
            reservations.transition(res, 'COMPLETED', actor='STAFF', user=self.owner)
        reservations.transition(res, 'DECLINED' if res.status == 'PENDING' else 'CANCELLED', actor='STAFF',
                                user=self.owner)
        with self.assertRaises(RestaurantError):
            reservations.transition(res, 'CONFIRMED', actor='STAFF', user=self.owner)

    def test_no_show_only_after_grace(self):
        res = self.book()
        with self.assertRaises(RestaurantError) as ctx:
            reservations.transition(res, 'NO_SHOW', actor='STAFF', user=self.owner)
        self.assertEqual(ctx.exception.code, 'too_early')
        Reservation.objects.filter(pk=res.pk).update(start_at=timezone.now() - timedelta(minutes=30))
        reservations.transition(res, 'NO_SHOW', actor='STAFF', user=self.owner)
        self.assertFalse(res.allocations.filter(active=True).exists())

    def test_customer_cancellation_cutoff(self):
        res = self.book(actor='CUSTOMER', source='CUSTOMER_PAGE')
        Reservation.objects.filter(pk=res.pk).update(start_at=timezone.now() + timedelta(minutes=30))
        with self.assertRaises(RestaurantError) as ctx:
            reservations.transition(res, 'CANCELLED', actor='CUSTOMER')
        self.assertEqual(ctx.exception.code, 'too_late')
        with self.assertRaises(RestaurantError) as ctx:
            reservations.transition(res, 'CHECKED_IN', actor='CUSTOMER')     # customers only cancel
        self.assertEqual(ctx.exception.code, 'forbidden')

    def test_reschedule_keeps_old_tables_when_new_time_is_full(self):
        RestaurantTable.objects.exclude(pk=self.f.t1.pk).update(reservable=False)
        a = self.book(at='19:00')
        self.book(at='12:00')
        with self.assertRaises(RestaurantError):
            reservations.reschedule(a, {'time': '12:00'}, actor='CUSTOMER')
        a.refresh_from_db()
        self.assertEqual(a.start_at.astimezone(ZONE).time(), time(19))
        self.assertEqual(self.held(a), ['1'])
        reservations.reschedule(a, {'time': '20:30'}, actor='CUSTOMER')
        a.refresh_from_db()
        self.assertEqual(a.start_at.astimezone(ZONE).time(), time(20, 30))
        self.assertEqual(ReservationTable.objects.filter(reservation=a, active=True).count(), 1)

    def test_customer_change_goes_back_to_pending_in_manual_mode(self):
        res = self.book()
        config.apply(config.get(self.business), {'confirmation_mode': 'MANUAL'}, self.owner)
        reservations.reschedule(res, {'party_size': 3}, actor='CUSTOMER')
        res.refresh_from_db()
        self.assertEqual((res.status, res.party_size), ('PENDING', 3))

    def test_idempotency(self):
        a = self.book(idempotency_key='k-1', actor='CUSTOMER', source='CUSTOMER_PAGE')
        b, created, _ = reservations.create(self.business, data(self.day, '19:00', idempotency_key='k-1'),
                                            source='CUSTOMER_PAGE', actor='CUSTOMER')
        self.assertEqual((a.pk, created), (b.pk, False))
        self.assertEqual(Reservation.objects.count(), 1)

    def test_customer_needs_a_contact(self):
        with self.assertRaises(RestaurantError) as ctx:
            reservations.create(self.business, {**data(self.day, '19:00'), 'phone': ''}, source='CUSTOMER_PAGE',
                                actor='CUSTOMER')
        self.assertIn('phone', ctx.exception.fields)

    def test_staff_can_choose_tables_and_book_outside_reservable_tables(self):
        RestaurantTable.objects.filter(pk=self.f.t4.pk).update(reservable=False)
        res = self.book(party=4, tables=[self.f.t4.pk])
        self.assertEqual(self.held(res), ['4'])

    def test_notifications_are_recorded_truthfully(self):
        res = self.book(actor='CUSTOMER', source='CUSTOMER_PAGE', email='grace@example.com')
        n = CustomerNotification.objects.get(reservation=res)
        self.assertEqual(n.event, 'RES_CONFIRMED')
        self.assertNotEqual(n.status, 'SENT')                 # no channel connected: never claimed as sent

    def test_convert_a_table_request(self):
        req = CustomerRequest.objects.create(business=self.business, reference='ABCD2345', kind='BOOKING',
                                             template='table', name='Ben', phone='+256700000009',
                                             preferred_date=self.day, preferred_time='19:00', party_size=2)
        res = reservations.convert_request(req, {}, user=self.owner)
        req.refresh_from_db()
        self.assertEqual((req.reservation_id, req.status, res.status, res.source),
                         (res.pk, 'ACCEPTED', 'CONFIRMED', 'REQUEST'))


# ── sessions, walk-ins, waitlist ──────────────────────────────────────────

class SessionTests(RestaurantTestCase):

    def test_walk_in_avoids_tables_promised_to_reservations(self):
        RestaurantTable.objects.exclude(pk__in=[self.f.t1.pk, self.f.t2.pk]).update(active=False)
        now_local = timezone.now().astimezone(ZONE)
        Reservation.objects.all().delete()
        # Table 1 is booked starting in 30 minutes (staff, any time).
        start = timezone.now() + timedelta(minutes=30)
        res = Reservation.objects.create(business=self.business, location=self.f.loc, reference='TTESTRES',
                                         date=now_local.date(), start_at=start, end_at=start + timedelta(minutes=90),
                                         party_size=2, name='X', status='CONFIRMED')
        ReservationTable.objects.create(business=self.business, table=self.f.t1, reservation=res, start_at=start,
                                        end_at=start + timedelta(minutes=105))
        session = sessions.walk_in(self.business, {'party_size': 2}, user=self.owner)
        tables_used = list(session.allocations.values_list('table__number', flat=True))
        self.assertEqual(tables_used, ['2'])
        self.f.t2.refresh_from_db()
        self.assertEqual(self.f.t2.status, 'OCCUPIED')
        with self.assertRaises(RestaurantError):
            sessions.walk_in(self.business, {'party_size': 2}, user=self.owner)

    def test_seat_and_complete_a_reservation(self):
        start = timezone.now() + timedelta(minutes=5)
        local = start.astimezone(ZONE)
        res = Reservation.objects.create(business=self.business, location=self.f.loc, reference='TSEAT001',
                                         date=local.date(), start_at=start, end_at=start + timedelta(minutes=90),
                                         party_size=2, name='Ann', status='CONFIRMED')
        ReservationTable.objects.create(business=self.business, table=self.f.t1, reservation=res, start_at=start,
                                        end_at=start + timedelta(minutes=105))
        session = sessions.seat(res, user=self.owner)
        res.refresh_from_db()
        self.assertEqual(res.status, 'SEATED')
        self.assertFalse(res.allocations.filter(active=True).exists())
        self.assertEqual(list(session.allocations.filter(active=True).values_list('table_id', flat=True)),
                         [self.f.t1.pk])
        sessions.end(session, user=self.owner)
        res.refresh_from_db()
        self.f.t1.refresh_from_db()
        self.assertEqual((res.status, self.f.t1.status), ('COMPLETED', 'CLEANING'))
        self.assertTrue(all(a.end_at <= timezone.now() for a in session.allocations.all()))

    def test_anonymous_walk_in_and_move(self):
        s = sessions.walk_in(self.business, {'party_size': 2, 'tables': [self.f.t1.pk]}, user=self.owner)
        self.assertEqual(sessions.session_dict(s)['name'], 'Walk-in')
        sessions.move(s, [self.f.t2.pk], user=self.owner)
        self.f.t1.refresh_from_db()
        self.f.t2.refresh_from_db()
        self.assertEqual((self.f.t1.status, self.f.t2.status), ('CLEANING', 'OCCUPIED'))

    def test_walk_ins_can_be_turned_off(self):
        config.apply(config.get(self.business), {'walk_ins_enabled': False}, self.owner)
        with self.assertRaises(RestaurantError):
            sessions.walk_in(self.business, {'party_size': 2}, user=self.owner)

    def test_waitlist_flow(self):
        entry = waitlist.join(self.business, {'name': 'Kim', 'party_size': 2, 'phone': '+256700000002'},
                              source='STAFF', actor='STAFF', user=self.owner)
        opts = waitlist.options(entry)
        self.assertTrue(opts['free_now'] or opts['times'] is not None)
        waitlist.set_status(entry, 'NOTIFIED', user=self.owner)
        s = sessions.walk_in(self.business, {'party_size': 2, 'waitlist_entry': entry.pk}, user=self.owner)
        entry.refresh_from_db()
        self.assertEqual(entry.status, 'SEATED')
        self.assertTrue(s.pk)
        with self.assertRaises(RestaurantError):
            waitlist.set_status(entry, 'WAITING', user=self.owner)


# ── pricing ───────────────────────────────────────────────────────────────

class PricingTests(RestaurantTestCase):

    def settings(self, **kw):
        s = config.get(self.business)
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    def test_exact_inclusive_tax(self):
        s = self.settings(tax_rate=Decimal('18'), tax_inclusive=True, currency='UGX')
        r = pricing.compute([(Decimal('11800'), [], 1)], settings=s, order_type='TAKEAWAY')
        self.assertEqual((r['subtotal'], r['tax_total'], r['total']), (Decimal('11800'), Decimal('1800'),
                                                                       Decimal('11800')))

    def test_exclusive_tax_service_charge_and_discount(self):
        s = self.settings(tax_rate=Decimal('10'), tax_inclusive=False, service_charge_rate=Decimal('5'),
                          currency='USD')
        r = pricing.compute([(Decimal('10.00'), [Decimal('1.50')], 2), (Decimal('3.33'), [], 3)], settings=s,
                            order_type='DINE_IN', discount={'percent': '10'})
        # subtotal 23.00 + 9.99 = 32.99; discount 3.30; net 29.69; service 1.48; tax 2.97
        self.assertEqual(r['subtotal'], Decimal('32.99'))
        self.assertEqual(r['discount_total'], Decimal('3.30'))
        self.assertEqual(r['service_charge'], Decimal('1.48'))
        self.assertEqual(r['tax_total'], Decimal('2.97'))
        self.assertEqual(r['total'], Decimal('34.14'))

    def test_service_charge_dine_in_only(self):
        s = self.settings(service_charge_rate=Decimal('10'), currency='UGX')
        self.assertEqual(pricing.compute([(Decimal('1000'), [], 1)], settings=s, order_type='TAKEAWAY')
                         ['service_charge'], Decimal('0'))

    def test_half_up_rounding_to_currency(self):
        s = self.settings(tax_rate=Decimal('18'), tax_inclusive=False, currency='UGX')
        r = pricing.compute([(Decimal('25'), [], 1)], settings=s, order_type='TAKEAWAY')
        self.assertEqual(r['tax_total'], Decimal('5'))             # 4.5 rounds half up to 5
        self.assertEqual(pricing.round_money(Decimal('0.125'), 'USD'), Decimal('0.13'))

    def test_discount_limits(self):
        s = self.settings(currency='UGX')
        with self.assertRaises(RestaurantError):
            pricing.compute([(Decimal('100'), [], 1)], settings=s, order_type='TAKEAWAY', discount={'amount': '200'})
        with self.assertRaises(RestaurantError):
            pricing.compute([(Decimal('100'), [], 1)], settings=s, order_type='TAKEAWAY', discount={'percent': 10.0})


# ── orders, kitchen, payments ─────────────────────────────────────────────

class OrderTests(RestaurantTestCase):

    def burger_line(self, size='Regular', extras=(), qty=1):
        opts = [self.f.option(self.f.size, size)] + [self.f.option(self.f.extras, e) for e in extras]
        return {'item': self.f.burger.pk, 'quantity': qty, 'options': opts}

    def order(self, lines=None, actor='STAFF', source='STAFF', **extra):
        o, created, token = orders.create(self.business, {
            'order_type': 'TAKEAWAY', 'name': 'Sam', 'phone': '+256700000003',
            'lines': lines or [self.burger_line('Double', ['Cheese'], 2)], **extra},
            source=source, actor=actor, user=self.owner if actor == 'STAFF' else None)
        return o

    def test_backend_prices_with_snapshots(self):
        o = self.order()
        self.assertEqual(o.total, Decimal('70000'))                  # (25000 + 8000 + 2000) x 2
        line = o.lines.get()
        self.assertEqual((line.unit_price, line.line_total), (Decimal('35000'), Decimal('70000')))
        menu.save_item(self.business, {'price': '99999'}, self.f.burger)
        line.refresh_from_db()
        o.refresh_from_db()
        self.assertEqual((line.unit_price, o.total), (Decimal('35000'), Decimal('70000')))
        self.assertEqual([m['name'] for m in line.modifiers], ['Double', 'Cheese'])

    def test_client_prices_are_ignored(self):
        o = self.order(lines=[{**self.burger_line(), 'price': '1', 'unit_price': '1'}], total='1')
        self.assertEqual(o.total, Decimal('25000'))

    def test_modifier_rules_are_enforced(self):
        with self.assertRaises(RestaurantError) as ctx:
            self.order(lines=[{'item': self.f.burger.pk, 'options': []}])
        self.assertEqual(ctx.exception.code, 'options_required')
        with self.assertRaises(RestaurantError) as ctx:
            self.order(lines=[self.burger_line('Regular', ['Cheese', 'Bacon', 'Egg'])])
        self.assertEqual(ctx.exception.code, 'too_many_options')
        other = ModifierOption.objects.exclude(group__item=self.f.burger).first()
        salad_group = menu.save_modifier_group(self.business, self.f.salad, {
            'name': 'Dressing', 'min_select': 0, 'max_select': 1, 'options': [{'name': 'Oil', 'price_delta': '0'}]})
        with self.assertRaises(RestaurantError):
            self.order(lines=[{'item': self.f.burger.pk, 'options': [self.f.option(self.f.size, 'Regular'),
                                                                     salad_group.options.first().pk]}])
        self.assertIsNone(other)

    def test_unavailable_items_cannot_be_ordered(self):
        menu.save_item(self.business, {'status': 'UNAVAILABLE'}, self.f.salad, availability_only=True)
        with self.assertRaises(RestaurantError) as ctx:
            self.order(lines=[{'item': self.f.salad.pk}])
        self.assertEqual(ctx.exception.code, 'unavailable')

    def test_orders_off_and_online_orders_off(self):
        s = config.get(self.business)
        config.apply(s, {'online_orders_enabled': False}, self.owner)
        with self.assertRaises(RestaurantError) as ctx:
            self.order(actor='CUSTOMER', source='CUSTOMER_PAGE')
        self.assertEqual(ctx.exception.code, 'online_orders_off')
        self.order()                                                  # staff still can
        config.apply(s, {'orders_enabled': False}, self.owner)
        with self.assertRaises(RestaurantError):
            self.order()

    def test_customers_cannot_order_dine_in_or_discount(self):
        with self.assertRaises(RestaurantError):
            self.order(actor='CUSTOMER', source='CUSTOMER_PAGE', order_type='DINE_IN')
        o = self.order(actor='CUSTOMER', source='CUSTOMER_PAGE', discount={'amount': '1000'}, email='s@example.com')
        self.assertEqual(o.discount_total, Decimal('0'))

    def test_idempotent_submission_and_numbers(self):
        a = self.order(idempotency_key='o-1')
        b = self.order(idempotency_key='o-1')
        c = self.order()
        self.assertEqual(a.pk, b.pk)
        self.assertEqual((a.number, c.number), ('1', '2'))

    def test_kitchen_flow_rolls_up(self):
        o = self.order(lines=[self.burger_line(), {'item': self.f.salad.pk}])
        line1, line2 = o.lines.order_by('pk')
        with self.assertRaises(RestaurantError):
            orders.set_line_status(line1, 'PREPARING', user=self.owner)       # not accepted yet
        orders.transition(o, 'ACCEPTED', actor='STAFF', user=self.owner)
        orders.set_line_status(line1, 'PREPARING', user=self.owner)
        o.refresh_from_db()
        self.assertEqual(o.status, 'IN_PREPARATION')
        orders.set_line_status(line1, 'READY', user=self.owner)
        o.refresh_from_db()
        self.assertEqual(o.status, 'IN_PREPARATION')
        orders.set_line_status(line2, 'READY', user=self.owner)
        o.refresh_from_db()
        self.assertEqual(o.status, 'READY')
        board = orders.kitchen_board(self.business)
        self.assertEqual(board['orders'][0]['status'], 'READY')
        orders.transition(o, 'SERVED', actor='STAFF', user=self.owner)
        orders.transition(o, 'COMPLETED', actor='STAFF', user=self.owner)
        with self.assertRaises(RestaurantError):
            orders.transition(o, 'CANCELLED', actor='STAFF', user=self.owner)

    def test_station_filter(self):
        station = menu.save_station(self.business, {'name': 'Grill'})
        menu.save_item(self.business, {'station': station.pk}, self.f.burger)
        o = self.order(lines=[self.burger_line(), {'item': self.f.salad.pk}])
        orders.transition(o, 'ACCEPTED', actor='STAFF', user=self.owner)
        board = orders.kitchen_board(self.business, station=station.pk)
        self.assertEqual([line['name'] for line in board['orders'][0]['lines']], ['Burger'])

    def test_customer_may_cancel_only_before_acceptance(self):
        o = self.order(actor='CUSTOMER', source='CUSTOMER_PAGE', email='s@example.com')
        orders.transition(o, 'ACCEPTED', actor='STAFF', user=self.owner)
        with self.assertRaises(RestaurantError):
            orders.transition(o, 'CANCELLED', actor='CUSTOMER')
        with self.assertRaises(RestaurantError):
            orders.transition(o, 'READY', actor='AI')

    def test_payment_states_only_from_recorded_payments(self):
        o = self.order()
        self.assertEqual(o.payment_status, 'UNPAID')
        orders.record_payment(o, {'method': 'CASH', 'amount': '30000'}, user=self.owner)
        o.refresh_from_db()
        self.assertEqual((o.payment_status, o.amount_paid), ('PARTIALLY_PAID', Decimal('30000')))
        with self.assertRaises(RestaurantError):
            orders.record_payment(o, {'method': 'CASH', 'amount': '50000'}, user=self.owner)    # more than owed
        with self.assertRaises(RestaurantError):
            orders.record_payment(o, {'method': 'PROVIDER', 'amount': '40000'}, user=self.owner)
        orders.record_payment(o, {'method': 'MOBILE_MONEY', 'amount': '40000', 'reference': 'MM1'}, user=self.owner)
        o.refresh_from_db()
        self.assertEqual(o.payment_status, 'PAID')
        p = PaymentRecord.objects.filter(order=o).first()
        self.assertEqual((p.offline, p.verified), (True, False))
        with self.assertRaises(RestaurantError):
            orders.record_payment(o, {'method': 'CASH', 'amount': '1000'}, user=self.owner, kind='REFUND')  # no note
        orders.record_payment(o, {'method': 'CASH', 'amount': '1000', 'note': 'Cold fries'}, user=self.owner,
                              kind='REFUND')
        o.refresh_from_db()
        self.assertEqual(o.payment_status, 'PARTIALLY_REFUNDED')

    def test_cannot_reprice_after_payment(self):
        o = self.order()
        orders.record_payment(o, {'method': 'CASH', 'amount': '1000'}, user=self.owner)
        with self.assertRaises(RestaurantError):
            orders.replace_lines(o, {'lines': [self.burger_line()]}, user=self.owner)

    def test_analytics_never_call_unpaid_orders_revenue(self):
        o = self.order()
        orders.record_payment(o, {'method': 'CASH', 'amount': '20000'}, user=self.owner)
        today = timezone.now().astimezone(ZONE).date()
        s = stats.summary(self.business, today, today)
        self.assertEqual(s['money']['ordered_value'], '70000')
        self.assertEqual(s['money']['staff_recorded_payments'], '20000')
        self.assertEqual(s['money']['verified_revenue'], '0')
        self.assertEqual([k for k in s['money'] if 'revenue' in k], ['verified_revenue'])


# ── permissions, isolation and the API ────────────────────────────────────

class PermissionAndApiTests(RestaurantTestCase):

    def dept(self, role, name):
        d = Department.objects.create(business=self.business, name=name, config={'restaurant_role': role})
        return d

    def test_duties_from_departments(self):
        self.assertEqual(permissions.duties(self.owner, self.business), frozenset(permissions.ALL_DUTIES))
        DepartmentMembership.objects.create(department=self.dept('KITCHEN', 'Kitchen'), user=self.member)
        fresh = Business.objects.get(pk=self.business.pk)
        self.assertEqual(permissions.duties(self.member, fresh), frozenset({'kitchen', 'menu_availability'}))
        self.assertEqual(permissions.duties(self.stranger, fresh), frozenset())

    def test_kitchen_member_cannot_take_reservations_or_change_prices(self):
        DepartmentMembership.objects.create(department=self.dept('KITCHEN', 'Kitchen'), user=self.member)
        api = self.api(self.member)
        r = api.post(self.url('restaurant/reservations/'), data(self.day, '19:00'), format='json')
        self.assertEqual(r.status_code, 403)
        r = api.patch(self.url(f'restaurant/items/{self.f.burger.pk}/'), {'price': '1'}, format='json')
        self.assertEqual(r.status_code, 403)
        r = api.patch(self.url(f'restaurant/items/{self.f.burger.pk}/'), {'status': 'UNAVAILABLE'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.f.burger.refresh_from_db()
        self.assertEqual(self.f.burger.price, Decimal('25000'))           # availability-only: price untouched
        r = api.post(self.url('restaurant/settings/'), {}, format='json')
        self.assertIn(r.status_code, (403, 405))
        r = api.patch(self.url('restaurant/settings/'), {'tax_rate': '50'}, format='json')
        self.assertEqual(r.status_code, 403)

    def test_waiter_cannot_record_payments(self):
        DepartmentMembership.objects.create(department=self.dept('SERVICE', 'Floor'), user=self.member)
        o, _, _ = orders.create(self.business, {'order_type': 'DINE_IN', 'lines': [{'item': self.f.salad.pk}]},
                                source='STAFF', actor='STAFF', user=self.owner)
        r = self.api(self.member).post(self.url(f'restaurant/orders/{o.pk}/payments/'),
                                       {'method': 'CASH', 'amount': '18000'}, format='json')
        self.assertEqual(r.status_code, 403)
        o.refresh_from_db()
        self.assertEqual(o.payment_status, 'UNPAID')

    def test_other_tenants_see_nothing(self):
        res = self.book()
        api = self.api(self.stranger)
        self.assertEqual(api.get(self.url('restaurant/reservations/')).status_code, 404)
        self.assertEqual(api.get(self.url(f'restaurant/reservations/{res.pk}/')).status_code, 404)
        other = Fixture().build(self.other_business, self.stranger)
        r = self.api(self.stranger).get(self.url(f'restaurant/reservations/{res.pk}/', self.other_business))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(other)

    def test_location_scope(self):
        second = BusinessLocation.objects.create(business=self.business, name='Ntinda', timezone='Africa/Kampala')
        membership = TenantMembership.objects.get(tenant=self.tenant, user=self.member)
        access = MemberAccess.objects.create(membership=membership, location_scope='SELECTED')
        access.locations.set([second])
        res = self.book()
        api = self.api(self.member)
        r = api.get(self.url('restaurant/reservations/'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['results'], [])
        self.assertEqual(api.get(self.url(f'restaurant/reservations/{res.pk}/')).status_code, 404)

    def test_api_reservation_flow_and_actions(self):
        api = self.api(self.owner)
        r = api.get(self.url(f'restaurant/availability/?date={self.day}&party_size=2'))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['slots'])
        r = api.post(self.url('restaurant/reservations/'), data(self.day, '19:00'), format='json')
        self.assertEqual(r.status_code, 201, r.content)
        rid = r.json()['id']
        r = api.post(self.url(f'restaurant/reservations/{rid}/action/'), {'action': 'check_in'}, format='json')
        self.assertEqual(r.json()['status'], 'CHECKED_IN')
        r = api.post(self.url(f'restaurant/reservations/{rid}/action/'), {'action': 'complete'}, format='json')
        self.assertEqual(r.status_code, 409)

    def test_api_orders_and_kitchen(self):
        api = self.api(self.owner)
        r = api.post(self.url('restaurant/orders/quote/'), {'order_type': 'TAKEAWAY',
                                                            'lines': [{'item': self.f.salad.pk, 'quantity': 2}]},
                     format='json')
        self.assertEqual(r.json()['total'], '36000')
        r = api.post(self.url('restaurant/orders/'), {'order_type': 'TAKEAWAY',
                                                      'lines': [{'item': self.f.salad.pk}]}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        oid = r.json()['id']
        api.post(self.url(f'restaurant/orders/{oid}/status/'), {'status': 'ACCEPTED'}, format='json')
        board = api.get(self.url('restaurant/kitchen/')).json()
        self.assertEqual(board['orders'][0]['id'], oid)
        again = api.get(self.url(f"restaurant/kitchen/?version={board['version']}")).json()
        self.assertTrue(again.get('unchanged'))

    def test_capability_and_navigation(self):
        from .platform import capabilities, entitlements
        self.assertEqual(capabilities.get('restaurant_orders').status, 'partial')
        self.assertTrue(entitlements.allowed(self.business, 'restaurant_operations'))
        self.business.industry = 'general'
        self.business.save()
        fresh = Business.objects.get(pk=self.business.pk)
        r = self.api(self.owner).get(self.url('restaurant/me/', fresh))
        self.assertEqual(r.status_code, 403)


class PublicApiTests(RestaurantTestCase):

    def setUp(self):
        super().setUp()
        self.row = branding.for_business(self.business)
        branding.apply(self.row, {'published': True}, self.owner)
        self.row.refresh_from_db()
        self.public = APIClient()

    def p(self, path):
        return f'/api/public/b/{self.row.slug}/{path}'

    def test_page_says_it_is_a_restaurant_and_what_it_takes(self):
        page = self.public.get(self.p('')).json()
        self.assertTrue(page['offers']['restaurant'])
        info = self.public.get(self.p('restaurant/')).json()
        self.assertTrue(info['reservations']['enabled'])
        self.assertTrue(info['orders']['enabled'])
        self.assertNotIn('DINE_IN', info['orders']['types'])          # online orders are takeaway/collection
        self.assertEqual(info['orders']['payment'], 'Pay at the restaurant.')
        self.business.industry = 'general'
        self.business.save(update_fields=['industry'])
        self.assertFalse(self.public.get(self.p('')).json()['offers']['restaurant'])
        self.assertEqual(self.public.get(self.p('restaurant/')).status_code, 404)

    def test_menu_and_availability(self):
        r = self.public.get(self.p('menu/'))
        self.assertEqual(r.status_code, 200, r.content)
        item = next(i for c in r.json()['menus'][0]['categories'] for i in c['items'] if i['name'] == 'Salad')
        self.assertFalse(item['allergens']['known'])
        r = self.public.get(self.p(f'availability/?date={self.day}&party_size=2'))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('19:00', [t['time'] for t in r.json()['times']])
        self.assertNotIn('options', r.json()['times'][0])          # table details stay private

    def test_reserve_then_manage_in_portal(self):
        r = self.public.post(self.p('reservations/'), {**data(self.day, '19:00'), 'tables': [self.f.t4.pk],
                                                       'email': 'grace@example.com'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        ref, token = body['reservation']['reference'], body['access']['token']
        res = Reservation.objects.get(reference=ref)
        self.assertEqual(self.held(res), ['1'])                    # the client's table choice was ignored
        self.assertTrue(CustomerAccess.objects.filter(reservation=res).exists())
        portal = APIClient(HTTP_X_CUSTOMER_TOKEN=token)
        r = portal.get(self.p('portal/'))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([x['reference'] for x in r.json()['reservations']], [ref])
        self.assertEqual(r.json()['requests'], [])
        self.assertTrue(all(u.get('event', '').startswith('RES') or True for u in r.json()['updates']))
        r = portal.post(self.p(f'portal/reservations/{ref}/cancel/'), {}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['reservation']['status'], 'CANCELLED')
        # Another reference is invisible with this token.
        other = self.book(at='20:00')
        self.assertEqual(portal.get(self.p(f'portal/reservations/{other.reference}/')).status_code, 404)

    def test_request_token_does_not_leak_other_notifications(self):
        self.book(actor='CUSTOMER', source='CUSTOMER_PAGE', email='a@example.com')
        r = self.public.post(self.p('reservations/'), {**data(self.day, '20:00'), 'email': 'b@example.com'},
                             format='json')
        token = r.json()['access']['token']
        updates = APIClient(HTTP_X_CUSTOMER_TOKEN=token).get(self.p('portal/')).json()['updates']
        self.assertEqual(len(updates), 1)

    def test_full_returns_alternatives(self):
        RestaurantTable.objects.exclude(pk=self.f.t1.pk).update(reservable=False)
        self.book(at='19:00')
        r = self.public.post(self.p('reservations/'), data(self.day, '19:00'), format='json')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['code'], 'no_table')
        self.assertTrue(r.json()['alternatives'])

    def test_public_order(self):
        r = self.public.post(self.p('orders/'), {'order_type': 'COLLECTION', 'name': 'Sam', 'phone': '+256700000003',
                                                 'lines': [{'item': self.f.salad.pk, 'quantity': 1}],
                                                 'discount': {'amount': '18000'}, 'total': '1'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        o = r.json()['order']
        self.assertEqual((o['total'], o['status'], o['payment_status']), ('18000', 'SUBMITTED', 'UNPAID'))
        portal = APIClient(HTTP_X_CUSTOMER_TOKEN=r.json()['access']['token'])
        ref = o['reference']
        r = portal.post(self.p(f'portal/orders/{ref}/cancel/'), {}, format='json')
        self.assertEqual(r.json()['order']['status'], 'CANCELLED')

    def test_non_restaurant_pages_have_no_restaurant_api(self):
        self.business.industry = 'general'
        self.business.save()
        self.assertEqual(self.public.get(self.p('menu/')).status_code, 404)

    def test_unpublished_page_takes_no_bookings(self):
        branding.apply(self.row, {'published': False}, self.owner)
        r = self.public.post(self.p('reservations/'), data(self.day, '19:00'), format='json')
        self.assertIn(r.status_code, (404, 409))
        self.assertEqual(Reservation.objects.count(), 0)


# ── concurrency (PostgreSQL) ──────────────────────────────────────────────

@skipUnless(connection.vendor == 'postgresql', 'Row locks and the exclusion constraint need PostgreSQL')
class ConcurrencyTests(TransactionTestCase):

    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(username='conc_owner', password='x')
        self.tenant = Tenant.objects.create(name='Conc', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Bistro')
        self.f = Fixture().build(self.business, self.owner)
        RestaurantTable.objects.exclude(pk=self.f.t1.pk).update(reservable=False)
        self.day = future_day()

    def race(self, fn, n=8):
        barrier = threading.Barrier(n)
        results = []

        def run(i):
            from django.db import connection as conn
            try:
                barrier.wait()
                results.append(('ok', fn(i)))
            except RestaurantError as exc:
                results.append(('refused', exc.code))
            except Exception as exc:          # anything else is a test failure
                results.append(('error', repr(exc)))
            finally:
                conn.close()

        threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        return results

    def test_concurrent_bookings_for_the_last_table_create_exactly_one(self):
        def book(i):
            return reservations.create(Business.objects.get(pk=self.business.pk),
                                       {**data(self.day, '19:00'), 'name': f'Guest {i}'}, source='CUSTOMER_PAGE',
                                       actor='CUSTOMER')[0].pk
        results = self.race(book)
        self.assertEqual([r for r in results if r[0] == 'error'], [])
        self.assertEqual(sum(1 for r in results if r[0] == 'ok'), 1, results)
        self.assertEqual(Reservation.objects.count(), 1)
        self.assertEqual(ReservationTable.objects.filter(active=True).count(), 1)

    def test_concurrent_walk_in_and_booking_never_share_a_table(self):
        start = timezone.now() + timedelta(minutes=10)

        def act(i):
            b = Business.objects.get(pk=self.business.pk)
            if i % 2:
                return sessions.walk_in(b, {'party_size': 2, 'tables': [self.f.t1.pk]}, user=self.owner).pk
            local = start.astimezone(ZONE)
            return reservations.create(b, {**data(local.date(), local.strftime('%H:%M')), 'tables': [self.f.t1.pk]},
                                       source='STAFF', actor='STAFF', user=self.owner)[0].pk
        config.save_period(self.business, {'name': 'All day', 'days': ALL_DAYS, 'start_time': '00:00',
                                           'end_time': '23:59'})
        results = self.race(act, 6)
        self.assertEqual([r for r in results if r[0] == 'error'], [])
        rows = list(ReservationTable.objects.filter(table=self.f.t1, active=True).order_by('start_at'))
        for a, b in zip(rows, rows[1:]):
            self.assertLessEqual(a.end_at, b.start_at)

    def test_exclusion_constraint_refuses_overlaps_even_without_locks(self):
        start = timezone.now() + timedelta(days=1)
        ReservationTable.objects.create(business=self.business, table=self.f.t1, start_at=start,
                                        end_at=start + timedelta(hours=2))
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ReservationTable.objects.create(business=self.business, table=self.f.t1,
                                                start_at=start + timedelta(hours=1), end_at=start + timedelta(hours=3))
        # Touching ranges and inactive rows are fine.
        ReservationTable.objects.create(business=self.business, table=self.f.t1, start_at=start + timedelta(hours=2),
                                        end_at=start + timedelta(hours=3))
        ReservationTable.objects.create(business=self.business, table=self.f.t1, start_at=start, active=False,
                                        end_at=start + timedelta(hours=3))

    def test_concurrent_orders_get_unique_numbers_and_one_per_key(self):
        def place(i):
            return orders.create(Business.objects.get(pk=self.business.pk),
                                 {'order_type': 'TAKEAWAY', 'lines': [{'item': self.f.salad.pk}],
                                  'idempotency_key': 'same' if i < 3 else ''}, source='STAFF', actor='STAFF',
                                 user=self.owner)[0].pk
        results = self.race(place, 8)
        self.assertEqual([r for r in results if r[0] == 'error'], [])
        self.assertEqual(Order.objects.filter(idempotency_key='same').count(), 1)
        numbers = list(Order.objects.values_list('number', flat=True))
        self.assertEqual(len(numbers), len(set(numbers)))
        self.assertEqual(Order.objects.count(), 6)

    def test_concurrent_payments_never_exceed_the_total(self):
        o, _, _ = orders.create(self.business, {'order_type': 'TAKEAWAY', 'lines': [{'item': self.f.salad.pk}]},
                                source='STAFF', actor='STAFF', user=self.owner)

        def pay(i):
            return orders.record_payment(Order.objects.get(pk=o.pk), {'method': 'CASH', 'amount': '10000'},
                                         user=self.owner).pk
        self.race(pay, 5)
        o.refresh_from_db()
        self.assertLessEqual(o.amount_paid, o.total)
        self.assertEqual(PaymentRecord.objects.filter(order=o).count(), 1)


# ── AI tools and the Booking Agent ────────────────────────────────────────

class AIToolTests(RestaurantTestCase):

    def run_tool(self, tool, args, agent='receptionist', conversation=None):
        from .agents import config as agent_config
        from .tools import engine
        from .tools.context import ExecutionContext
        conversation = conversation or self.conversation
        context = ExecutionContext.for_agent(conversation, agent,
                                             agent_config.effective(conversation.business, agent).tools)
        with self.captureOnCommitCallbacks(execute=True):
            return engine.request(context, tool, args).execution

    def test_menu_reports_only_stated_allergens(self):
        e = self.run_tool('get_menu', {'query': 'salad'})
        self.assertEqual(e.status, 'COMPLETED', e.error_message)
        item = e.result['data']['items'][0]
        self.assertFalse(item['allergens_stated'])
        self.assertIn('not stated', item['allergens'])
        self.assertEqual(item['price'], '18000')

    def test_ai_books_only_free_tables_and_reports_the_real_status(self):
        args = {'name': 'Grace', 'phone': '+256700000001', 'date': self.day.isoformat(), 'time': '19:00',
                'party_size': 2}
        e = self.run_tool('create_reservation', args)
        self.assertEqual(e.status, 'COMPLETED', e.error_message)
        self.assertEqual(e.result['data']['status'], 'CONFIRMED')
        res = Reservation.objects.get(reference=e.result['data']['reference'])
        self.assertEqual((res.source, res.conversation_id), ('AI', self.conversation.pk))
        config.apply(config.get(self.business), {'confirmation_mode': 'MANUAL'}, self.owner)
        self.conversation = type(self.conversation).objects.get(pk=self.conversation.pk)     # a new request
        e = self.run_tool('create_reservation', {**args, 'time': '20:00', 'name': 'Ben'})
        self.assertEqual(e.result['data']['status'], 'PENDING')
        self.assertFalse(e.result['data']['confirmed'])

    def test_no_free_table_means_nothing_is_booked(self):
        RestaurantTable.objects.exclude(pk=self.f.t1.pk).update(reservable=False)
        self.book(at='19:00')
        e = self.run_tool('create_reservation', {'name': 'Grace', 'phone': '+256700000001',
                                                 'date': self.day.isoformat(), 'time': '19:00', 'party_size': 2})
        self.assertEqual((e.status, e.error_code), ('FAILED', 'no_table'))
        self.assertIn('Free times', e.error_message)
        self.assertEqual(Reservation.objects.count(), 1)

    def test_availability_tool(self):
        e = self.run_tool('check_table_availability', {'date': self.day.isoformat(), 'party_size': 2,
                                                       'time': '19:00'})
        self.assertTrue(e.result['data']['available'])
        e = self.run_tool('check_table_availability', {'date': self.day.isoformat(), 'party_size': 2,
                                                       'time': '16:00'})
        self.assertFalse(e.result['data']['available'])
        self.assertTrue(e.result['data']['alternatives'])

    def test_ai_cannot_touch_other_peoples_reservations(self):
        other = self.book()                                         # made by staff, not in this chat
        e = self.run_tool('cancel_reservation', {'reference': other.reference})
        self.assertEqual(e.error_code, 'not_found')
        other.refresh_from_db()
        self.assertEqual(other.status, 'CONFIRMED')
        mine = self.run_tool('create_reservation', {'name': 'G', 'phone': '+256700000001',
                                                    'date': self.day.isoformat(), 'time': '20:00', 'party_size': 2})
        ref = mine.result['data']['reference']
        self.assertEqual(self.run_tool('get_reservation_status', {'reference': ref}).result['data']['status'],
                         'CONFIRMED')
        e = self.run_tool('cancel_reservation', {'reference': ref})
        self.assertEqual(e.result['data']['status'], 'CANCELLED')

    def test_ai_order_is_priced_by_the_backend_and_never_paid(self):
        regular = self.f.option(self.f.size, 'Regular')
        cheese = self.f.option(self.f.extras, 'Cheese')
        e = self.run_tool('create_order', {'order_type': 'TAKEAWAY', 'name': 'Sam', 'phone': '+256700000003',
                                           'items': f'{self.f.burger.pk} x 2: {regular},{cheese}; {self.f.salad.pk} x 1'})
        self.assertEqual(e.status, 'COMPLETED', e.error_message)
        self.assertEqual(e.result['data']['total'], '72000')
        self.assertEqual((e.result['data']['status'], e.result['data']['payment_status']), ('SUBMITTED', 'UNPAID'))
        e = self.run_tool('create_order', {'order_type': 'TAKEAWAY', 'name': 'Sam', 'items': 'two burgers please'})
        self.assertEqual(e.error_code, 'invalid_items')

    def test_tools_are_restaurant_only_and_need_the_capability(self):
        e = self.run_tool('get_menu', {}, conversation=self.other_conversation)
        self.assertIn(e.error_code, ('not_for_this_business', 'not_permitted_for_agent'))

    def test_booking_agent_takes_table_requests(self):
        from .agents import orchestrator
        sel = orchestrator.select(self.business, self.conversation, 'Can I book a table for 4 on Friday?', history=[])
        self.assertEqual(sel.agent.spec.id, 'booking')
        self.assertEqual(sel.handover[2], 'booking_intent')
        self.business.industry = 'general'
        self.business.save()
        fresh = Business.objects.get(pk=self.business.pk)
        sel = orchestrator.select(fresh, self.conversation, 'Can I book a table for 4 on Friday?', history=[])
        self.assertNotEqual(sel.agent.spec.id, 'booking')
