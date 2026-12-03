from django.test import SimpleTestCase

from . import pricing


class PricingCatalogTests(SimpleTestCase):
    def test_tier_boundaries(self):
        self.assertEqual(pricing.tier_for_location_count(1)['id'], 'starter')
        self.assertEqual(pricing.tier_for_location_count(2)['id'], 'starter')
        self.assertEqual(pricing.tier_for_location_count(3)['id'], 'growth')
        self.assertEqual(pricing.tier_for_location_count(7)['id'], 'growth')
        self.assertEqual(pricing.tier_for_location_count(8)['id'], 'scale')
        self.assertEqual(pricing.tier_for_location_count(20)['id'], 'scale')

    def test_21st_location_has_no_self_serve_tier(self):
        self.assertIsNone(pricing.tier_for_location_count(21))
        self.assertIsNone(pricing.tier_for_location_count(50))

    def test_growth_price_matches_the_product_owner_worked_example(self):
        # 3 locations $129, 4 -> $149, 5 -> $169, 6 -> $189, 7 -> $209
        expected = {3: 12900, 4: 14900, 5: 16900, 6: 18900, 7: 20900}
        for count, cents in expected.items():
            self.assertEqual(pricing.price_cents_for('growth', count), cents, f'at {count} locations')

    def test_starter_and_scale_base_prices(self):
        self.assertEqual(pricing.price_cents_for('starter', 1), 4900)
        self.assertEqual(pricing.price_cents_for('scale', 8), 29900)

    def test_price_display_formats_whole_and_fractional_dollars(self):
        self.assertEqual(pricing.price_display(4900), '$49/mo')
        self.assertEqual(pricing.price_display(4999), '$49.99/mo')

    def test_catalog_payload_includes_enterprise_entry_with_no_price(self):
        payload = pricing.catalog_payload()
        ids = [p['id'] for p in payload]
        self.assertEqual(ids, ['starter', 'growth', 'scale', 'enterprise'])
        enterprise = payload[-1]
        self.assertTrue(enterprise['contact_sales'])
        self.assertEqual(enterprise['price'], 'Custom')
        growth = payload[1]
        self.assertTrue(growth['popular'])
        self.assertEqual(growth['price'], 'From $129/mo')
        # price_prefix/price_amount are what the web pricing card actually
        # renders (a small "From" label above a bold amount) - the combined
        # 'price' string clips on a narrow card, see the billing page CSS.
        self.assertEqual(growth['price_prefix'], 'From')
        self.assertEqual(growth['price_amount'], '$129/mo')
        self.assertIsNone(enterprise['price_prefix'])
        self.assertEqual(enterprise['price_amount'], 'Custom')

    def test_location_price_change_required_carries_the_quote(self):
        tier = pricing.tier_for_location_count(5)
        exc = pricing.LocationPriceChangeRequired(tier, 5)
        self.assertEqual(exc.status_code, 409)
        self.assertEqual(exc.detail['tier_id'], 'growth')
        self.assertEqual(int(exc.detail['location_count']), 5)
        self.assertEqual(int(exc.detail['price_cents']), 16900)
