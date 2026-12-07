"""
Milestone 2 (Knowledge Centre) tests: structured business information,
trust levels and verification, outdated information, conflict detection and
resolution, verified-first precedence in retrieval, answering knowledge gaps,
role permissions, tenant isolation and failure handling.

Builds on test_rag's deterministic embedder and bakery fixture site.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import tasks
from .knowledge import entries, governance
from .models import (
    Business, KnowledgeConflict, KnowledgeEntry, KnowledgeGap, KnowledgeIngestionJob, KnowledgeSource,
)
from .test_rag import PAGES, SITE, RagTestCase

User = get_user_model()


def run_now(task, *args):
    """Stand-in for tasks.enqueue that runs the Celery task inline."""
    task(*args)
    return True


# ── Structured entries: validation and rendering ─────────────────────────

class EntryValidationTests(RagTestCase):
    def test_faq_requires_answer(self):
        with self.assertRaises(entries.EntryValidationError) as ctx:
            entries.validate('FAQ', 'Do you deliver?', '', {})
        self.assertIn('body', ctx.exception.errors)

    def test_product_price_normalised_and_needs_currency(self):
        _, _, data = entries.validate('PRODUCT', 'Sourdough', '', {'price': '15,000', 'currency': 'ugx'})
        self.assertEqual(data, {'price': '15000', 'currency': 'UGX'})
        with self.assertRaises(entries.EntryValidationError) as ctx:
            entries.validate('PRODUCT', 'Sourdough', '', {'price': '15000'})
        self.assertIn('currency', ctx.exception.errors)
        with self.assertRaises(entries.EntryValidationError):
            entries.validate('PRODUCT', 'Sourdough', '', {'price': 'cheap', 'currency': 'UGX'})

    def test_hours_validated_and_rendered_per_day(self):
        _, _, data = entries.validate('HOURS', '', '', {'days': {
            'mon': [{'open': '9:00', 'close': '17:30'}], 'sun': [], 'sat': [{'open': '08:00', 'close': '13:00'}]}})
        text = entries.render('HOURS', 'Opening hours', '', data)
        self.assertIn('Monday: 9am - 5:30pm', text)
        self.assertIn('Saturday: 8am - 1pm', text)
        self.assertIn('Sunday: Closed', text)
        self.assertNotIn('Tuesday', text)  # not stated is not "closed"
        for bad in ({'funday': []}, {'mon': [{'open': '25:00', 'close': '17:00'}]}, {'mon': 'all day'}, {}):
            with self.assertRaises(entries.EntryValidationError, msg=bad):
                entries.validate('HOURS', '', '', {'days': bad})

    def test_unknown_keys_dropped_and_lengths_capped(self):
        _, _, data = entries.validate('LOCATION', 'Main shop', '', {'address': 'Plot 1 Main St', 'city': 'Kampala',
                                                                   'evil': '<script>', 'map_url': 'https://maps.example'})
        self.assertNotIn('evil', data)
        with self.assertRaises(entries.EntryValidationError):
            entries.validate('LOCATION', 'Main shop', '', {'address': 'x' * 501})
        with self.assertRaises(entries.EntryValidationError):
            entries.validate('LOCATION', 'Main shop', '', {'city': 'Kampala', 'map_url': 'javascript:alert(1)'})

    def test_pricing_and_delivery_render(self):
        _, _, data = entries.validate('PRICING', 'Cakes', '', {'currency': 'UGX', 'items': [
            {'name': 'Birthday cake', 'price': 80000, 'unit': 'cake'}]})
        self.assertIn('Birthday cake: UGX 80,000 per cake', entries.render('PRICING', 'Cakes', '', data))
        _, _, data = entries.validate('DELIVERY', 'Delivery', '', {'areas': 'Kampala, Entebbe', 'fee': 10000,
                                                                   'currency': 'UGX', 'time': 'Same day'})
        text = entries.render('DELIVERY', 'Delivery', '', data)
        self.assertIn('We deliver to: Kampala, Entebbe.', text)
        self.assertIn('Delivery fee: UGX 10,000', text)

    def test_rendering_is_deterministic(self):
        args = ('PRODUCT', 'Croissant', 'Butter croissant.', {'price': '2.5', 'currency': '$'})
        self.assertEqual(entries.render(*args), entries.render(*args))
        self.assertIn('Croissant price: $2.50', entries.render(*args))


# ── Conflict fact extraction ─────────────────────────────────────────────

class FactExtractionTests(RagTestCase):
    def facts(self, text):
        return sorted((kind, key, sorted(values)) for kind, key, _, values, _ in governance.extract_facts(text))

    def test_hours_per_segment_and_ranges(self):
        facts = self.facts('Mon-Fri 8am - 6pm, Sat 9am-1pm, Sunday closed')
        self.assertIn(('HOURS', ('mon',), ['08:00-18:00']), facts)
        self.assertIn(('HOURS', ('sat',), ['09:00-13:00']), facts)
        self.assertIn(('HOURS', ('sun',), ['closed']), facts)
        self.assertEqual(self.facts('Saturday and Sunday: 10:00 am - 4 pm'),
                         [('HOURS', ('sat',), ['10:00-16:00']), ('HOURS', ('sun',), ['10:00-16:00'])])
        self.assertEqual(self.facts('Monday: 9am - 12pm, 2pm - 5pm'),
                         [('HOURS', ('mon',), ['09:00-12:00,14:00-17:00'])])

    def test_prices_keyed_by_item_or_heading(self):
        self.assertEqual(self.facts('Classic sourdough loaf | $6.00'),
                         [('PRICE', ('classic', 'loaf', 'sourdough'), ['6'])])
        self.assertEqual(self.facts('# Haircut\nFrom 25,000/='), [('PRICE', ('haircut',), ['25000'])])
        self.assertEqual(self.facts('Call 0772 123456 today'), [])


# ── API: entries, trust and permissions ──────────────────────────────────

@patch('receptionist.tasks.enqueue', side_effect=run_now)
class KnowledgeEntryApiTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.member = User.objects.create_user(username='assistant', password='pw', email='assistant@example.com')
        TenantMembership.objects.create(tenant=self.tenant, user=self.member, role='MEMBER')
        self.base = f'/api/receptionist/businesses/{self.business.id}/knowledge'
        self.owner_client = APIClient()
        self.owner_client.force_authenticate(self.owner)
        self.member_client = APIClient()
        self.member_client.force_authenticate(self.member)

    def create(self, client=None, **payload):
        return (client or self.owner_client).post(f'{self.base}/entries/', payload, format='json')

    def test_owner_creates_verified_faq_and_it_becomes_searchable(self, _):
        response = self.create(kind='FAQ', title='Is there parking?', body='Yes, free parking behind the shop.',
                               verify=True)
        self.assertEqual(response.status_code, 202, response.data)
        entry = response.data['entry']
        self.assertEqual(entry['trust'], 'VERIFIED')
        self.assertEqual(response.data['job']['kind'], 'ENTRY')
        source = KnowledgeSource.objects.get(pk=entry['source'])
        self.assertEqual((source.kind, source.status, source.version), ('ENTRY', 'INDEXED', 1))
        self.assertTrue(source.source_key.startswith('entry://'))
        results = self.search('Where can I park?')
        self.assertEqual(results[0]['source_kind'], 'ENTRY')
        self.assertEqual(results[0]['trust'], 'VERIFIED')

    def test_member_entry_awaits_verification_and_cannot_self_verify(self, _):
        response = self.create(self.member_client, kind='POLICY', title='Returns', body='Returns within 7 days.',
                               verify=True)
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data['entry']['trust'], 'AWAITING_VERIFICATION')
        source_id = response.data['entry']['source']
        self.assertEqual(self.member_client.post(f'{self.base}/sources/{source_id}/verify/', {}).status_code, 403)
        verified = self.owner_client.post(f'{self.base}/sources/{source_id}/verify/', {'verified': True}, format='json')
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.data['trust'], 'VERIFIED')
        self.assertEqual(verified.data['verified_by_name'], 'baker@example.com')

    def test_member_edit_clears_verification_curator_edit_keeps_it(self, _):
        entry_id = self.create(kind='FAQ', title='Do you cater?', body='Yes, for up to 50 people.', verify=True).data['entry']['id']
        response = self.owner_client.patch(f'{self.base}/entries/{entry_id}/', {'body': 'Yes, for up to 80 people.'},
                                           format='json')
        self.assertEqual(response.data['entry']['trust'], 'VERIFIED')
        self.assertEqual(KnowledgeEntry.objects.get(pk=entry_id).source.version, 2)
        response = self.member_client.patch(f'{self.base}/entries/{entry_id}/', {'body': 'Yes, for up to 100 people.'},
                                            format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['entry']['trust'], 'AWAITING_VERIFICATION')
        # Saving without a change neither re-indexes nor touches verification.
        response = self.member_client.patch(f'{self.base}/entries/{entry_id}/', {'body': 'Yes, for up to 100 people.'},
                                            format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['job'])

    def test_validation_errors_are_field_level(self, _):
        response = self.create(kind='PRODUCT', title='Cake', data={'price': 'abc'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('price', response.data['fields'])
        self.assertEqual(self.create(kind='NOPE', title='x', body='y').status_code, 400)
        self.assertFalse(KnowledgeSource.objects.filter(business=self.business).exists())

    def test_duplicates_rejected(self, _):
        self.assertEqual(self.create(kind='FAQ', title='Do you open on Sundays?', body='No.').status_code, 202)
        again = self.create(kind='FAQ', title='Do you open on sundays', body='We are closed on Sundays.')
        self.assertEqual(again.status_code, 409)
        # Identical text is the same knowledge whatever kind it is filed under.
        self.assertEqual(self.create(kind='GENERAL', title='Do you open on Sundays?', body='No.').status_code, 409)
        self.assertEqual(self.create(kind='GENERAL', title='Sunday trading', body='Closed all day.').status_code, 202)
        self.assertEqual(self.create(kind='GENERAL', title='Sunday trading', body='Closed all day.').status_code, 409)

    def test_delete_permissions(self, _):
        own = self.create(self.member_client, kind='GENERAL', title='Wifi', body='Free wifi for customers.').data['entry']
        verified = self.create(kind='GENERAL', title='Parking', body='Free parking.', verify=True).data['entry']
        self.assertEqual(self.member_client.delete(f"{self.base}/entries/{verified['id']}/").status_code, 403)
        self.assertEqual(self.member_client.delete(f"{self.base}/sources/{verified['source']}/").status_code, 403)
        self.assertEqual(self.member_client.delete(f"{self.base}/entries/{own['id']}/").status_code, 204)
        self.assertEqual(self.owner_client.delete(f"{self.base}/entries/{verified['id']}/").status_code, 204)
        self.assertFalse(KnowledgeSource.objects.filter(business=self.business).exists())
        self.assertEqual(len(self.search('parking wifi')), 0)

    def test_outdated_flag_and_ageing(self, _):
        source_id = self.create(kind='GENERAL', title='Parking', body='Free parking.', verify=True).data['entry']['source']
        self.assertEqual(self.member_client.post(f'{self.base}/sources/{source_id}/outdated/', {}).status_code, 403)
        response = self.owner_client.post(f'{self.base}/sources/{source_id}/outdated/', {'outdated': True}, format='json')
        self.assertEqual(response.data['trust'], 'OUTDATED')
        self.assertIsNone(response.data['verified_at'])
        self.assertEqual(self.search('parking')[0]['trust'], 'OUTDATED')
        # Re-verifying clears the flag; ageing past the review period makes it outdated again.
        self.owner_client.post(f'{self.base}/sources/{source_id}/verify/', {}, format='json')
        KnowledgeSource.objects.filter(pk=source_id).update(verified_at=timezone.now() - timedelta(days=200))
        source = KnowledgeSource.objects.get(pk=source_id)
        self.assertEqual(source.trust(), 'OUTDATED')
        self.business.knowledge_review_days = 0
        self.business.save()
        source.refresh_from_db()
        self.assertEqual(source.trust(), 'VERIFIED')

    def test_policy_is_curator_only(self, _):
        url = f'/api/receptionist/businesses/{self.business.id}/'
        # Milestone 6.1: members can no longer edit the business at all (403), which
        # now refuses this before the serializer's curator check (400) is reached.
        self.assertEqual(self.member_client.patch(url, {'knowledge_review_days': 30}, format='json').status_code, 403)
        self.business.refresh_from_db()
        self.assertNotEqual(self.business.knowledge_review_days, 30)
        response = self.owner_client.patch(url, {'knowledge_review_days': 30, 'prefer_verified_knowledge': False},
                                           format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['knowledge_review_days'], 30)
        self.assertEqual(self.owner_client.patch(url, {'knowledge_review_days': 99999}, format='json').status_code, 400)
        # Milestone 6.1: business details (name, website source, alert level) are
        # an owner/admin change too; members keep crawling and the knowledge centre.
        self.assertEqual(self.member_client.patch(url, {'name': 'Riverside'}, format='json').status_code, 403)
        self.assertNotEqual(self.member_client.post(f'{url}crawl/').status_code, 403)

    def test_centre_summary(self, _):
        self.create(kind='FAQ', title='Parking?', body='Free parking.', verify=True)
        self.create(self.member_client, kind='GENERAL', title='Wifi', body='Free wifi.')
        KnowledgeGap.objects.create(business=self.business, representative_question='Do you sell gluten free bread?',
                                    embedding=[0.0], occurrence_count=3)
        data = self.owner_client.get(f'{self.base}/centre/').data
        self.assertEqual(data['entry_count'], 2)
        self.assertEqual(data['trust']['VERIFIED'], 1)
        self.assertEqual(data['trust']['AWAITING_VERIFICATION'], 1)
        self.assertEqual((data['unanswered_questions'], data['unanswered_question_asks']), (1, 3))
        self.assertTrue(data['can_curate'])
        self.assertFalse(self.member_client.get(f'{self.base}/centre/').data['can_curate'])

    def test_queue_failure_is_reported_not_hidden(self, enqueue):
        enqueue.side_effect = None
        enqueue.return_value = False
        response = self.create(kind='FAQ', title='Parking?', body='Free parking.')
        self.assertEqual(response.status_code, 503)
        source = KnowledgeSource.objects.get(business=self.business)
        self.assertEqual(source.status, 'FAILED')
        self.assertEqual(KnowledgeIngestionJob.objects.get(business=self.business).status, 'FAILED')

    def test_indexing_failure_marks_source_failed(self, _):
        with patch('receptionist.knowledge.indexing.index_source', side_effect=RuntimeError('boom')):
            response = self.create(kind='FAQ', title='Parking?', body='Free parking.')
        self.assertEqual(response.status_code, 202)
        source = KnowledgeSource.objects.get(business=self.business)
        self.assertEqual(source.status, 'FAILED')
        self.assertEqual(self.owner_client.get(f"{self.base}/entries/").data[0]['status'], 'FAILED')


# ── Knowledge gaps answered from the dashboard ───────────────────────────

@patch('receptionist.tasks.enqueue', side_effect=run_now)
class KnowledgeGapAnswerTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.gap = KnowledgeGap.objects.create(business=self.business, representative_question='Do you deliver to Entebbe?',
                                               embedding=[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0], occurrence_count=4)
        self.url = f'/api/receptionist/businesses/{self.business.id}/knowledge-gaps/{self.gap.id}/answer/'

    @patch('receptionist.chatbot._call_groq', return_value='Yes - we deliver to Entebbe on Tuesdays and Fridays.')
    def test_answer_becomes_indexed_knowledge_the_receptionist_uses(self, ai, _):
        visitor = APIClient()
        before = visitor.post(f'/api/receptionist/businesses/{self.business.id}/chat/',
                              {'message': 'Do you deliver to Entebbe?'}, format='json')
        # Not answered from the knowledge: passed to the team (AI reliability
        # overhaul: without escalating), and no AI answer is made up.
        self.assertFalse(before.data['escalated'])
        self.assertEqual(before.data['tier_used'], 'TIER3_HUMAN')
        self.assertIn('passed your question to our team', before.data['reply'])
        ai.assert_not_called()

        response = self.client.post(self.url, {'answer': 'Yes, we deliver to Entebbe on Tuesdays and Fridays for UGX 10,000.',
                                               'verify': True}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertIsNotNone(response.data['gap']['resolved_at'])
        self.assertEqual(response.data['gap']['answer_entry_id'], response.data['entry']['id'])
        entry = KnowledgeEntry.objects.get(pk=response.data['entry']['id'])
        self.assertEqual((entry.kind, entry.title, entry.created_from_gap_id), ('FAQ', 'Do you deliver to Entebbe?', self.gap.id))
        self.assertEqual(entry.source.status, 'INDEXED')
        self.assertEqual(entry.source.trust(), 'VERIFIED')

        cache_clear = __import__('django.core.cache', fromlist=['cache']).cache
        cache_clear.clear()
        after = visitor.post(f'/api/receptionist/businesses/{self.business.id}/chat/',
                             {'message': 'Do you deliver to Entebbe?'}, format='json')
        self.assertFalse(after.data['escalated'], after.data)
        self.assertTrue(after.data['sources'][0].startswith('entry://'))
        self.assertIn('Entebbe on Tuesdays and Fridays', ai.call_args.args[1][0]['content'])

    def test_answering_again_updates_the_same_entry(self, _):
        first = self.client.post(self.url, {'answer': 'Yes, on Tuesdays.'}, format='json').data['entry']['id']
        second = self.client.post(self.url, {'answer': 'Yes, on Tuesdays and Fridays.'}, format='json')
        self.assertEqual(second.data['entry']['id'], first)
        self.assertEqual(KnowledgeEntry.objects.filter(business=self.business).count(), 1)
        self.assertEqual(KnowledgeSource.objects.filter(business=self.business).count(), 1)
        # Same answer again: nothing to re-index.
        third = self.client.post(self.url, {'answer': 'Yes, on Tuesdays and Fridays.'}, format='json')
        self.assertEqual(third.status_code, 200)
        self.assertIsNone(third.data['job'])

    def test_existing_faq_with_same_question_is_reused(self, _):
        self.client.post(f'/api/receptionist/businesses/{self.business.id}/knowledge/entries/',
                         {'kind': 'FAQ', 'title': 'do you deliver to entebbe', 'body': 'Not yet.'}, format='json')
        response = self.client.post(self.url, {'answer': 'Yes, from next month.'}, format='json')
        self.assertEqual(KnowledgeEntry.objects.filter(business=self.business).count(), 1)
        self.assertIn('from next month', KnowledgeEntry.objects.get(business=self.business).body)
        self.assertEqual(response.status_code, 202)

    def test_empty_answer_and_member_verification(self, _):
        self.assertEqual(self.client.post(self.url, {'answer': '  '}, format='json').status_code, 400)
        member = User.objects.create_user(username='m', email='m@example.com')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER')
        client = APIClient()
        client.force_authenticate(member)
        response = client.post(self.url, {'answer': 'Yes we do.', 'verify': True}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['entry']['trust'], 'AWAITING_VERIFICATION')


# ── Conflicts: detection, precedence, resolution ─────────────────────────

@patch('receptionist.tasks.enqueue', side_effect=run_now)
class KnowledgeConflictTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f'/api/receptionist/businesses/{self.business.id}/knowledge'

    def add_price(self, price, verify=False):
        return self.client.post(f'{self.base}/entries/', {
            'kind': 'PRODUCT', 'title': 'Classic sourdough loaf', 'body': 'Our 48-hour white sourdough.',
            'data': {'price': price, 'currency': '$'}, 'verify': verify}, format='json').data['entry']

    def test_unverified_disagreement_opens_conflict_and_caps_confidence(self, _):
        entry = self.add_price('8')
        conflicts = self.client.get(f'{self.base}/conflicts/').data
        self.assertEqual(len(conflicts), 1)
        conflict = conflicts[0]
        self.assertEqual((conflict['kind'], conflict['status']), ('PRICE', 'OPEN'))
        self.assertEqual({conflict['source_a']['id'], conflict['source_b']['id']},
                         {entry['source'], KnowledgeSource.objects.get(url=SITE + '/menu').pk})
        self.assertEqual(sorted(conflict['values_a'] + conflict['values_b']), ['6', '8'])
        trusts = {s['id']: s['trust'] for s in self.client.get(f'{self.base}/sources/').data}
        self.assertEqual(trusts[entry['source']], 'CONFLICTING')
        results = self.search('How much is the classic sourdough loaf?')
        self.assertTrue(results.assessment.conflict)
        self.assertNotEqual(results.assessment.level, 'HIGH')

    def test_verified_information_wins_without_a_conflict(self, _):
        entry = self.add_price('8', verify=True)
        self.assertEqual(KnowledgeConflict.objects.filter(business=self.business, status='OPEN').count(), 0)
        results = self.search('How much is the classic sourdough loaf?')
        self.assertFalse(results.assessment.conflict)
        self.assertIn('verified_precedence', results.assessment.reasons)
        self.assertEqual(results[0]['source_url'], KnowledgeSource.objects.get(pk=entry['source']).source_key)
        self.assertFalse(any('$6.00' in p['text'] for p in results))

    def test_policy_off_keeps_conflict_visible(self, _):
        self.business.prefer_verified_knowledge = False
        self.business.save()
        self.add_price('8', verify=True)
        self.assertEqual(KnowledgeConflict.objects.filter(business=self.business, status='OPEN').count(), 1)
        self.assertTrue(self.search('How much is the classic sourdough loaf?').assessment.conflict)

    def test_resolve_keep_one_side(self, _):
        entry = self.add_price('8')
        conflict = KnowledgeConflict.objects.get(business=self.business)
        keep = 'KEEP_A' if conflict.source_a_id == entry['source'] else 'KEEP_B'
        response = self.client.post(f'{self.base}/conflicts/{conflict.id}/resolve/', {'resolution': keep}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data['conflict']['status'], response.data['conflict']['resolution']), ('RESOLVED', keep))
        self.assertEqual(KnowledgeSource.objects.get(pk=entry['source']).trust(), 'VERIFIED')
        self.assertIn('verified_precedence', self.search('How much is the classic sourdough loaf?').assessment.reasons)
        again = self.client.post(f'{self.base}/conflicts/{conflict.id}/resolve/', {'resolution': keep}, format='json')
        self.assertEqual(again.status_code, 400)

    def test_resolve_with_new_answer(self, _):
        self.add_price('8')
        conflict = KnowledgeConflict.objects.get(business=self.business)
        response = self.client.post(f'{self.base}/conflicts/{conflict.id}/resolve/',
                                    {'resolution': 'NEW_ANSWER', 'answer': 'A classic sourdough loaf costs $7.'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        new_entry = KnowledgeEntry.objects.get(pk=response.data['conflict']['resolution_entry'])
        self.assertEqual(new_entry.source.trust(), 'VERIFIED')
        self.assertEqual(new_entry.source.status, 'INDEXED')
        results = self.search('How much is the classic sourdough loaf?')
        self.assertIn('$7', results[0]['text'])
        self.assertEqual(self.client.post(f'{self.base}/conflicts/{conflict.id}/resolve/',
                                          {'resolution': 'NEW_ANSWER'}, format='json').status_code, 400)

    def test_dismissed_stays_dismissed_until_values_change(self, _):
        entry = self.add_price('8')
        conflict = KnowledgeConflict.objects.get(business=self.business)
        self.client.post(f'{self.base}/conflicts/{conflict.id}/resolve/', {'resolution': 'DISMISSED'}, format='json')
        self.client.post(f'{self.base}/conflicts/scan/')
        self.assertEqual(KnowledgeConflict.objects.get(pk=conflict.id).status, 'DISMISSED')
        self.assertEqual(KnowledgeConflict.objects.filter(business=self.business, status='OPEN').count(), 0)
        self.client.patch(f"{self.base}/entries/{entry['id']}/", {'data': {'price': '9', 'currency': '$'}}, format='json')
        self.assertEqual(KnowledgeConflict.objects.filter(business=self.business, status='OPEN').count(), 1)

    def test_fixing_the_source_closes_the_conflict(self, _):
        entry = self.add_price('8')
        self.client.patch(f"{self.base}/entries/{entry['id']}/", {'data': {'price': '6', 'currency': '$'}}, format='json')
        conflict = KnowledgeConflict.objects.get(business=self.business)
        self.assertEqual((conflict.status, conflict.resolution), ('RESOLVED', 'SOURCE_CHANGED'))

    def test_hours_conflict(self, _):
        self.client.post(f'{self.base}/entries/', {'kind': 'HOURS', 'data': {'days': {
            'sat': [{'open': '09:00', 'close': '14:00'}], 'mon': [{'open': '07:00', 'close': '18:00'}]}}}, format='json')
        conflicts = KnowledgeConflict.objects.filter(business=self.business, status='OPEN')
        self.assertEqual([(c.kind, c.subject) for c in conflicts], [('HOURS', 'Saturday')])

    def test_members_cannot_resolve(self, _):
        self.add_price('8')
        conflict = KnowledgeConflict.objects.get(business=self.business)
        member = User.objects.create_user(username='m2', email='m2@example.com')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER')
        client = APIClient()
        client.force_authenticate(member)
        self.assertEqual(client.get(f'{self.base}/conflicts/').status_code, 200)
        self.assertEqual(client.post(f'{self.base}/conflicts/{conflict.id}/resolve/', {'resolution': 'DISMISSED'},
                                     format='json').status_code, 403)
        admin = User.objects.create_user(username='a2', email='a2@example.com')
        TenantMembership.objects.create(tenant=self.tenant, user=admin, role='ADMIN')
        client.force_authenticate(admin)
        self.assertEqual(client.post(f'{self.base}/conflicts/{conflict.id}/resolve/', {'resolution': 'DISMISSED'},
                                     format='json').status_code, 200)

    def test_recrawl_with_changed_page_clears_verification(self, _):
        menu = KnowledgeSource.objects.get(url=SITE + '/menu')
        governance.set_verified(menu, self.owner, True)
        self.crawl()
        self.assertIsNotNone(KnowledgeSource.objects.get(pk=menu.pk).verified_at)  # unchanged page keeps it
        changed = dict(PAGES)
        changed[SITE + '/menu'] = PAGES[SITE + '/menu'].replace('$6.00', '$6.50')
        self.crawl(pages=changed)
        menu.refresh_from_db()
        self.assertIsNone(menu.verified_at)
        self.assertEqual(menu.metadata.get('verification_cleared'), 'content changed on the website')

    def test_scan_failure_never_breaks_indexing(self, _):
        with patch('receptionist.knowledge.governance.scan_conflicts', side_effect=RuntimeError('boom')):
            response = self.client.post(f'{self.base}/entries/', {'kind': 'FAQ', 'title': 'Parking?', 'body': 'Free.'},
                                        format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(KnowledgeSource.objects.get(pk=response.data['entry']['source']).status, 'INDEXED')

    def _price_pages(self, count, items, price_for):
        for p in range(count):
            text = '# Prices\n' + '\n'.join(f'{item} | UGX {price_for(p, i)}' for i, item in enumerate(items))
            KnowledgeSource.objects.create(business=self.business, kind='TEXT', title=f'Price list {p}',
                                           raw_text=text, status='INDEXED')

    def test_repeated_disagreement_is_one_conflict_not_one_per_page(self, _):
        # Five copies of an old price list and five of a new one: one decision to make.
        self._price_pages(10, ['Banana cake'], lambda p, i: 1000 if p < 5 else 2000)
        governance.scan_conflicts(self.business)
        cakes = KnowledgeConflict.objects.filter(business=self.business, status='OPEN', subject='Banana cake')
        self.assertEqual(cakes.count(), 1)
        self.assertEqual(sorted(cakes[0].values_a + cakes[0].values_b), ['1000', '2000'])

    def test_open_conflicts_are_capped_and_more_surface_as_they_are_settled(self, _):
        items = [f'Cake number{i} flavour{i}' for i in range(governance.MAX_OPEN_CONFLICTS + 20)]
        self._price_pages(2, items, lambda p, i: 1000 + p)
        open_ = KnowledgeConflict.objects.filter(business=self.business, status='OPEN')
        result = governance.scan_conflicts(self.business)
        self.assertEqual(result['open'], governance.MAX_OPEN_CONFLICTS)
        self.assertEqual(open_.count(), governance.MAX_OPEN_CONFLICTS)
        first = open_.order_by('id').first()
        governance.resolve_conflict(first, self.owner, 'DISMISSED')
        result = governance.scan_conflicts(self.business)
        self.assertEqual((result['open'], result['new']), (governance.MAX_OPEN_CONFLICTS, 1))


# ── Tenant and business isolation ────────────────────────────────────────

@patch('receptionist.tasks.enqueue', side_effect=run_now)
class KnowledgeCentreIsolationTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.other_owner = User.objects.create_user(username='rival', email='rival@example.com')
        self.other_tenant = Tenant.objects.create(name='Rival', owner=self.other_owner, is_active=True)
        self.other = Business.objects.create(tenant=self.other_tenant, name='Rival Bakery')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.rival = APIClient()
        self.rival.force_authenticate(self.other_owner)
        self.entry = self.client.post(f'/api/receptionist/businesses/{self.business.id}/knowledge/entries/',
                                      {'kind': 'PRODUCT', 'title': 'Classic sourdough loaf', 'body': 'Secret recipe.',
                                       'data': {'price': '8', 'currency': '$'}}, format='json').data['entry']

    def test_other_tenant_gets_404_everywhere(self, _):
        base = f'/api/receptionist/businesses/{self.business.id}'
        gap = KnowledgeGap.objects.create(business=self.business, representative_question='Do you deliver?', embedding=[0.0])
        for method, path, body in (
                ('get', '/knowledge/entries/', None), ('post', '/knowledge/entries/', {'kind': 'FAQ', 'title': 'x', 'body': 'y'}),
                ('get', f"/knowledge/entries/{self.entry['id']}/", None),
                ('patch', f"/knowledge/entries/{self.entry['id']}/", {'body': 'hijack'}),
                ('delete', f"/knowledge/entries/{self.entry['id']}/", None),
                ('post', f"/knowledge/sources/{self.entry['source']}/verify/", {}),
                ('post', f"/knowledge/sources/{self.entry['source']}/outdated/", {}),
                ('get', '/knowledge/conflicts/', None), ('post', '/knowledge/conflicts/scan/', {}),
                ('get', '/knowledge/centre/', None), ('post', f'/knowledge-gaps/{gap.id}/answer/', {'answer': 'x'})):
            response = getattr(self.rival, method)(base + path, body, format='json') if body is not None else \
                getattr(self.rival, method)(base + path)
            self.assertEqual(response.status_code, 404, f'{method} {path}')
        self.assertEqual(KnowledgeEntry.objects.get(pk=self.entry['id']).body, 'Secret recipe.')

    def test_ids_from_another_business_are_404_within_own_business(self, _):
        other_base = f'/api/receptionist/businesses/{self.other.id}'
        self.assertEqual(self.rival.get(f"{other_base}/knowledge/entries/{self.entry['id']}/").status_code, 404)
        self.assertEqual(self.rival.post(f"{other_base}/knowledge/sources/{self.entry['source']}/verify/", {}).status_code, 404)

    def test_entries_and_conflicts_never_cross_businesses(self, _):
        self.rival.post(f'/api/receptionist/businesses/{self.other.id}/knowledge/entries/',
                        {'kind': 'PRODUCT', 'title': 'Classic sourdough loaf', 'body': 'Ours.',
                         'data': {'price': '5', 'currency': '$'}}, format='json')
        self.assertEqual(KnowledgeConflict.objects.count(), 0)  # $8 vs $5, but different businesses
        results = self.search('classic sourdough loaf price', business=self.other)
        self.assertTrue(results)
        self.assertTrue(all('Secret recipe' not in p['text'] for p in results))
        self.assertTrue(all('$8' not in p['text'] for p in results))
