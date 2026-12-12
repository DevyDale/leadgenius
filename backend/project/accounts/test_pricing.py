from django.test import SimpleTestCase, override_settings

from . import pricing


@override_settings(STRIPE_CURRENCY='aud')
class PricingCatalogTests(SimpleTestCase):
    def test_launch_prices_in_australian_dollars(self):
        self.assertEqual(pricing.currency(), 'aud')
        self.assertEqual(pricing.price_cents_for('starter'), 4900)
        self.assertEqual(pricing.price_cents_for('growth'), 14900)
        self.assertEqual(pricing.price_cents_for('scale'), 34900)
        self.assertEqual(pricing.price_display(4900), 'A$49/mo')
        self.assertEqual(pricing.price_display(4999), 'A$49.99/mo')

    def test_every_plan_includes_one_location_and_more_are_an_add_on(self):
        self.assertEqual(pricing.price_cents_for('growth', 1), 14900)
        self.assertEqual(pricing.price_cents_for('growth', 3), 14900 + 2 * 2000)
        self.assertEqual(pricing.price_cents_for('scale', 20), 34900 + 19 * 2000)

    def test_yearly_is_ten_months(self):
        self.assertEqual(pricing.price_cents_for('starter', 1, 'year'), 49000)
        self.assertEqual(pricing.price_cents_for('growth', 3, 'year'), 10 * (14900 + 4000))
        self.assertEqual(pricing.price_display(49000, 'year'), 'A$490/yr')
        q = pricing.quote('starter', 1, 'year')
        self.assertEqual(q['yearly_saving_display'], 'A$98')
        with self.assertRaises(ValueError):
            pricing.price_cents_for('starter', 1, 'week')

    def test_location_limits_and_the_smallest_plan_that_fits(self):
        self.assertEqual(pricing.max_locations_for('starter'), 1)
        self.assertEqual(pricing.smallest_plan_for_locations(1)['id'], 'starter')
        self.assertEqual(pricing.smallest_plan_for_locations(2)['id'], 'growth')
        self.assertEqual(pricing.smallest_plan_for_locations(8)['id'], 'scale')
        self.assertIsNone(pricing.smallest_plan_for_locations(21))

    def test_unknown_currency_falls_back_to_the_launch_currency(self):
        with override_settings(STRIPE_CURRENCY='xyz'):
            self.assertEqual(pricing.currency(), 'aud')

    def test_catalog_lists_plans_then_enterprise(self):
        payload = pricing.catalog_payload()
        self.assertEqual([p['id'] for p in payload], ['starter', 'growth', 'scale', 'enterprise'])
        growth = payload[1]
        self.assertTrue(growth['popular'])
        self.assertEqual(growth['price_amount'], 'A$149/mo')
        self.assertEqual(growth['price_year_display'], 'A$1,490/yr')
        self.assertEqual(growth['includes_label'], 'Everything in Starter, plus')
        self.assertIn('AI Sales Agent', growth['features'])
        self.assertIn('Sales pipeline', growth['features'])
        self.assertNotIn('AI receptionist', growth['features'])   # listed once, on Starter
        self.assertIn('AI receptionist', payload[0]['features'])
        self.assertIn('Departments', payload[2]['features'])
        self.assertIsNone(payload[0]['extra_location_display'])     # Starter is one location
        enterprise = payload[-1]
        self.assertTrue(enterprise['contact_sales'])
        self.assertEqual(enterprise['price_amount'], 'Custom')

    def test_location_price_change_required_carries_the_quote(self):
        exc = pricing.LocationPriceChangeRequired(pricing.plan_by_id('growth'), 5, 'month')
        self.assertEqual(exc.status_code, 409)
        self.assertEqual(exc.detail['tier_id'], 'growth')
        self.assertEqual(int(exc.detail['location_count']), 5)
        self.assertEqual(int(exc.detail['price_cents']), 14900 + 4 * 2000)
