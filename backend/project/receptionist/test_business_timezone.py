"""A business's time zone: set by the apps on create, filled once when
missing, only by an owner or admin, and used for the restaurant's "today"."""
from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

from .models import Business
from .restaurant import config
from .test_platform import PlatformTestCase
from .test_tools import give_plan

BUSINESSES = '/api/receptionist/businesses/'


class BusinessTimezoneTests(PlatformTestCase):
    def setUp(self):
        super().setUp()
        give_plan(self.tenant, 'scale', location_count=6)
        self.owner_api = self.api(self.owner)
        self.member_api = self.api(self.member)

    def test_a_new_business_keeps_the_device_time_zone(self):
        res = self.owner_api.post(BUSINESSES, {'name': 'Bondi Cafe', 'website_url': '', 'timezone': 'Australia/Sydney'},
                                  format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['timezone'], 'Australia/Sydney')
        self.assertEqual(Business.objects.get(pk=res.data['id']).profile['timezone'], 'Australia/Sydney')

    def test_without_one_the_business_says_so(self):
        self.business.profile = {}
        self.business.save()
        res = self.owner_api.get(f'{BUSINESSES}{self.business.pk}/')
        self.assertEqual(res.data['timezone'], '')

    def test_an_unknown_zone_is_refused(self):
        res = self.owner_api.patch(f'{BUSINESSES}{self.business.pk}/', {'timezone': 'Mars/Olympus'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('timezone', res.data)

    def test_only_an_owner_or_admin_can_set_it_and_other_profile_answers_stay(self):
        self.business.profile = {'phone': '0400 000 000'}
        self.business.save()
        res = self.member_api.patch(f'{BUSINESSES}{self.business.pk}/', {'timezone': 'Australia/Perth'}, format='json')
        self.assertIn(res.status_code, (400, 403))
        res = self.owner_api.patch(f'{BUSINESSES}{self.business.pk}/', {'timezone': 'Australia/Perth'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.business.refresh_from_db()
        self.assertEqual(self.business.profile, {'phone': '0400 000 000', 'timezone': 'Australia/Perth'})

    def test_the_restaurant_today_follows_the_business_not_utc(self):
        self.business.profile = {'timezone': 'Australia/Sydney'}
        # 22:30 UTC on 12 December is 09:30 on 13 December in Sydney.
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 12, 22, 30, tzinfo=dt_timezone.utc)):
            self.assertEqual(config.local_now(self.business).date().isoformat(), '2026-12-13')
