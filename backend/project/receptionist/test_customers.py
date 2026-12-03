"""
LeadGenius 3.0 Phase 1 (Milestone 7): customer intelligence - profiles,
identity resolution, memory, consent, privacy, merge, scope and isolation.
"""
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.utils import timezone

from accounts.models import TenantMembership

from .customers import identity, memory as customer_memory, privacy
from .models import (
    BusinessCapabilitySetting, BusinessLocation, CapturedLead, ChatConversation, ChatMessage, Customer,
    CustomerContact, CustomerEvent, CustomerMemory, Department, DepartmentMembership, MemberAccess,
)
from .platform import access
from .test_platform import PlatformTestCase


class CustomerTestCase(PlatformTestCase):

    def capture(self, name='Sarah Lee', email='sarah@example.com', phone='0412 345 678', visitor='v-1',
                business=None, location=None, interest='Wedding cake', **extra):
        """A lead captured from a website chat, linked as in production (on commit)."""
        business = business or self.business
        conversation = ChatConversation.objects.create(business=business, visitor_id=visitor,
                                                       business_location=location)
        with self.captureOnCommitCallbacks(execute=True):
            lead = CapturedLead.objects.create(business=business, conversation=conversation, name=name, email=email,
                                               phone=phone, interest=interest, business_location=location, **extra)
        lead.refresh_from_db()
        conversation.refresh_from_db()
        return lead, conversation

    def curl(self, path='', business=None):
        return self.url(f'customers/{path}', business)


# ── identity resolution ───────────────────────────────────────────────────

class IdentityTests(CustomerTestCase):

    def test_normalisation(self):
        self.assertEqual(identity.normalize('EMAIL', '  Sarah@Example.COM '), 'sarah@example.com')
        self.assertEqual(identity.normalize('EMAIL', 'not-an-email'), '')
        self.assertEqual(identity.normalize('PHONE', '+61 (412) 345-678'), '+61412345678')
        self.assertEqual(identity.normalize('PHONE', '12'), '')

    def test_captured_lead_creates_a_profile_with_unverified_contacts_and_stated_memory(self):
        lead, conversation = self.capture(preferred_time='weekday mornings')
        customer = lead.customer
        self.assertIsNotNone(customer)
        self.assertEqual((customer.display_name, customer.source, customer.status), ('Sarah Lee', 'WEBSITE_CHAT', 'ACTIVE'))
        self.assertEqual(conversation.customer_id, customer.pk)
        contacts = {(c.kind, c.normalized, c.verified) for c in customer.contacts.all()}
        self.assertEqual(contacts, {('EMAIL', 'sarah@example.com', False), ('PHONE', '0412345678', False)})
        memories = {(m.key, m.fact, m.kind, m.verification_status) for m in customer.memories.all()}
        self.assertIn(('interest', 'Wedding cake', 'STATED', 'UNVERIFIED'), memories)
        self.assertIn(('preferred_time', 'weekday mornings', 'STATED', 'UNVERIFIED'), memories)
        self.assertTrue(all(m.confidence < 1 for m in customer.memories.all()))   # AI-extracted

    def test_linking_is_idempotent(self):
        lead, _ = self.capture()
        identity.sync_from_lead(lead.pk)
        identity.sync_from_lead(lead.pk)
        self.assertEqual(Customer.objects.filter(business=self.business).count(), 1)
        self.assertEqual(lead.customer.contacts.count(), 2)
        self.assertEqual(lead.customer.memories.filter(key='interest').count(), 1)

    def test_same_browser_returns_to_the_same_profile(self):
        first, _ = self.capture(visitor='same-browser')
        second, conversation = self.capture(visitor='same-browser', name='', email='', phone='', interest='Cupcakes')
        self.assertEqual(second.customer_id, first.customer_id)
        self.assertEqual(conversation.customer_id, first.customer_id)
        self.assertTrue(CustomerEvent.objects.filter(customer_id=first.customer_id, action='LINKED').exists())

    def test_a_typed_email_never_links_two_people(self):
        a, _ = self.capture(visitor='browser-a')
        b, _ = self.capture(visitor='browser-b', name='Someone Else')
        self.assertNotEqual(a.customer_id, b.customer_id)
        pairs = identity.duplicate_candidates(self.business)
        self.assertEqual(len(pairs), 1)
        self.assertEqual({pairs[0]['a'], pairs[0]['b']}, {a.customer_id, b.customer_id})

    def test_profiles_never_cross_businesses(self):
        a, _ = self.capture(visitor='shared')
        b, _ = self.capture(visitor='shared', business=self.other_business)
        self.assertNotEqual(a.customer_id, b.customer_id)
        self.assertEqual(b.customer.business_id, self.other_business.pk)
        self.assertEqual(identity.duplicate_candidates(self.business), [])

    def test_staff_edits_to_the_profile_are_not_overwritten(self):
        lead, _ = self.capture()
        Customer.objects.filter(pk=lead.customer_id).update(display_name='Sarah L. (VIP)')
        lead.name = 'S Lee'
        with self.captureOnCommitCallbacks(execute=True):
            lead.save()
        self.assertEqual(Customer.objects.get(pk=lead.customer_id).display_name, 'Sarah L. (VIP)')

    def test_linking_failure_never_breaks_lead_capture(self):
        from unittest.mock import patch
        conversation = ChatConversation.objects.create(business=self.business)
        with patch('receptionist.customers.identity.sync_from_lead', side_effect=RuntimeError('boom')):
            with self.captureOnCommitCallbacks(execute=True):
                lead = CapturedLead.objects.create(business=self.business, conversation=conversation, name='Ann')
        self.assertTrue(CapturedLead.objects.filter(pk=lead.pk).exists())


# ── API: directory, profile, scope and isolation ──────────────────────────

class DirectoryTests(CustomerTestCase):

    def test_list_search_and_filters(self):
        self.capture(name='Sarah Lee', email='sarah@example.com', phone='0412 345 678', visitor='1')
        self.capture(name='Tom Park', email='tom@example.com', phone='0499 000 111', visitor='2')
        client = self.api(self.member)
        body = client.get(self.curl()).json()
        self.assertEqual(body['count'], 2)
        self.assertEqual({r['name'] for r in body['results']}, {'Sarah Lee', 'Tom Park'})
        self.assertEqual([r['name'] for r in client.get(self.curl() + '?q=sarah').json()['results']], ['Sarah Lee'])
        self.assertEqual([r['name'] for r in client.get(self.curl() + '?q=TOM@EXAMPLE').json()['results']],
                         ['Tom Park'])
        self.assertEqual([r['name'] for r in client.get(self.curl() + '?q=0499 000').json()['results']],
                         ['Tom Park'])
        tom = Customer.objects.get(display_name='Tom Park')
        client.patch(self.curl(f'{tom.pk}/'), {'tags': ['VIP', 'catering']}, format='json')
        self.assertEqual([r['name'] for r in client.get(self.curl() + '?tag=vip').json()['results']], ['Tom Park'])
        page = client.get(self.curl() + '?page_size=1&page=2').json()
        self.assertEqual((page['count'], len(page['results'])), (2, 1))

    def test_staff_create_with_validation(self):
        client = self.api(self.member)
        self.assertEqual(client.post(self.curl(), {}, format='json').status_code, 400)
        bad = client.post(self.curl(), {'name': 'X', 'email': 'nope'}, format='json')
        self.assertEqual(bad.status_code, 400)
        self.assertIn('email', bad.json()['fields'])
        created = client.post(self.curl(), {'name': 'Walk-in Wendy', 'phone': '+61 400 111 222',
                                            'tags': ['Walk-in']}, format='json')
        self.assertEqual(created.status_code, 201, created.content)
        body = created.json()
        self.assertEqual((body['source'], body['phone'], body['phone_verified'], body['tags']),
                         ('STAFF', '+61 400 111 222', False, ['walk-in']))

    def test_profile_detail_and_edit(self):
        lead, _ = self.capture()
        client = self.api(self.member)
        detail = client.get(self.curl(f'{lead.customer_id}/')).json()
        self.assertEqual(detail['counts'], {'conversations': 1, 'leads': 1, 'won': 0})
        self.assertEqual(len(detail['contacts']), 2)
        self.assertEqual(detail['may_contact'], {'MARKETING': False, 'SERVICE': True})
        response = client.patch(self.curl(f'{lead.customer_id}/'), {'preferred_channel': 'SMS', 'status': 'ARCHIVED'},
                                format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(client.patch(self.curl(f'{lead.customer_id}/'), {'owner': 1}, format='json').status_code, 400)
        self.assertEqual(client.patch(self.curl(f'{lead.customer_id}/'), {'status': 'MERGED'},
                                      format='json').status_code, 400)

    def test_other_tenants_and_other_businesses_cannot_see_customers(self):
        lead, _ = self.capture()
        theirs, _ = self.capture(business=self.other_business, visitor='x')
        stranger = self.api(self.stranger)
        self.assertEqual(stranger.get(self.curl(f'{lead.customer_id}/')).status_code, 404)
        self.assertEqual(stranger.get(self.curl()).status_code, 404)
        # The customer id of another business, through this business's URL:
        self.assertEqual(self.api(self.owner).get(self.curl(f'{theirs.customer_id}/')).status_code, 404)
        self.assertEqual(self.api(self.owner).post(self.curl(f'{lead.customer_id}/merge/'),
                                                   {'other': theirs.customer_id}, format='json').status_code, 404)

    def test_switched_off_by_staff_restriction_is_refused(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='customer_management',
                                                 restricted=True)
        response = self.api(self.owner).get(self.curl())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'capability_unavailable')

    def test_navigation_lists_customers(self):
        ws = self.api(self.member).get(self.url('workspace/')).json()
        self.assertIn('customers', ws['navigation']['items'])


class ScopeTests(CustomerTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('scale', location_count=2)
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        self.membership = TenantMembership.objects.get(tenant=self.tenant, user=self.member)
        self.n_lead, _ = self.capture(name='North Nora', email='nora@example.com', phone='0400 000 001', visitor='n',
                                     location=self.north)
        self.s_lead, _ = self.capture(name='South Sam', email='sam@example.com', phone='0400 000 002', visitor='s',
                                     location=self.south)
        self.staff_made = Customer.objects.create(business=self.business, display_name='Unplaced Una', source='STAFF')

    def restrict(self, locations=None, departments=None):
        acc, _ = MemberAccess.objects.get_or_create(membership=self.membership)
        acc.location_scope = 'ALL' if locations is None else 'SELECTED'
        acc.department_scope = 'ALL' if departments is None else 'SELECTED'
        acc.save()
        acc.locations.set(list(locations or ()))

    def names(self, user=None):
        return {r['name'] for r in self.api(user or self.member).get(self.curl()).json()['results']}

    def test_unrestricted_member_sees_all(self):
        self.assertEqual(self.names(), {'North Nora', 'South Sam', 'Unplaced Una'})

    def test_location_specific_memory_is_seen_only_by_staff_covering_that_location(self):
        customer = Customer.objects.get(pk=self.n_lead.customer_id)
        north = CustomerMemory.objects.create(business=self.business, customer=customer, key='seating',
                                              fact='Window table', location=self.north)
        south = CustomerMemory.objects.create(business=self.business, customer=customer, key='seating',
                                              fact='Booth', location=self.south)
        self.restrict([self.north])
        client = self.api(self.member)
        facts = {m['fact'] for m in client.get(self.curl(f'{customer.pk}/')).json()['memories']}
        self.assertIn('Window table', facts)
        self.assertNotIn('Booth', facts)
        self.assertEqual(client.patch(self.curl(f'{customer.pk}/memories/{south.pk}/'), {'status': 'VERIFIED'},
                                      format='json').status_code, 404)
        self.assertEqual(client.patch(self.curl(f'{customer.pk}/memories/{north.pk}/'), {'status': 'VERIFIED'},
                                      format='json').status_code, 200)
        owner_facts = {m['fact'] for m in self.api(self.owner).get(self.curl(f'{customer.pk}/')).json()['memories']}
        self.assertEqual(owner_facts & {'Window table', 'Booth'}, {'Window table', 'Booth'})

    def test_location_restricted_member(self):
        self.restrict([self.north])
        self.assertEqual(self.names(), {'North Nora', 'Unplaced Una'})
        client = self.api(self.member)
        self.assertEqual(client.get(self.curl(f'{self.s_lead.customer_id}/')).status_code, 404)
        self.assertEqual(client.post(self.curl(f'{self.s_lead.customer_id}/notes/'), {'text': 'x'},
                                     format='json').status_code, 404)
        self.assertEqual(self.names(self.owner), {'North Nora', 'South Sam', 'Unplaced Una'})

    def test_restricted_member_only_sees_their_part_of_a_shared_customer(self):
        """A customer who visited both locations: visible, but the South
        conversation is not in the restricted member's timeline or counts."""
        self.restrict([self.north])
        conversation = ChatConversation.objects.create(business=self.business, visitor_id='n',
                                                       business_location=self.south)
        with self.captureOnCommitCallbacks(execute=True):
            CapturedLead.objects.create(business=self.business, conversation=conversation, name='North Nora',
                                        business_location=self.south)
        customer_id = self.n_lead.customer_id
        detail = self.api(self.member).get(self.curl(f'{customer_id}/')).json()
        self.assertEqual(detail['counts']['conversations'], 1)
        items = self.api(self.member).get(self.curl(f'{customer_id}/timeline/')).json()['items']
        self.assertNotIn(conversation.pk, [i['id'] for i in items if i['type'] == 'conversation'])
        owner_detail = self.api(self.owner).get(self.curl(f'{customer_id}/')).json()
        self.assertEqual(owner_detail['counts']['conversations'], 2)
        self.assertEqual({l['name'] for l in owner_detail['locations']}, {'North', 'South'})

    def test_selected_with_no_locations(self):
        self.restrict([])
        self.assertEqual(self.names(), {'Unplaced Una'})

    def test_department_restricted_member(self):
        kitchen = Department.objects.create(business=self.business, name='Kitchen')
        front = Department.objects.create(business=self.business, name='Front')
        DepartmentMembership.objects.create(department=kitchen, user=self.member)
        ChatConversation.objects.filter(customer_id=self.s_lead.customer_id).update(department=front)
        CapturedLead.objects.filter(customer_id=self.s_lead.customer_id).update(department=front)
        self.restrict(departments=[kitchen])
        self.assertEqual(self.names(), {'North Nora', 'Unplaced Una'})

    def test_restricted_member_files_new_customers_under_their_location(self):
        self.restrict([self.north])
        body = self.api(self.member).post(self.curl(), {'name': 'New Ned'}, format='json').json()
        self.assertEqual(body['primary_location'], self.north.pk)
        refused = self.api(self.member).post(self.curl(), {'name': 'Ned', 'primary_location': self.south.pk},
                                             format='json')
        self.assertEqual(refused.status_code, 400)

    def test_duplicates_only_between_visible_customers(self):
        self.capture(name='Nora again', email='sam@example.com', phone='', visitor='n2', location=self.north)
        self.restrict([self.north])
        pairs = self.api(self.member).get(self.curl('duplicates/')).json()['pairs']
        self.assertEqual(pairs, [])          # the match is with South Sam, whom they cannot see
        self.assertEqual(len(self.api(self.owner).get(self.curl('duplicates/')).json()['pairs']), 1)


# ── contacts, memory, consent, notes ──────────────────────────────────────

class ProfileDataTests(CustomerTestCase):

    def setUp(self):
        super().setUp()
        self.lead, _ = self.capture()
        self.customer = self.lead.customer
        self.email = self.customer.contacts.get(kind='EMAIL')

    def test_verifying_a_contact_needs_a_method_and_is_recorded(self):
        client = self.api(self.member)
        url = self.curl(f'{self.customer.pk}/contacts/{self.email.pk}/')
        self.assertEqual(client.patch(url, {'verified': True}, format='json').status_code, 400)
        response = client.patch(url, {'verified': True, 'method': 'Confirmed by phone'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['verified'])
        self.assertEqual(response.json()['verified_by'], self.member.username)
        self.assertTrue(CustomerEvent.objects.filter(customer=self.customer, action='CONTACT_VERIFIED',
                                                     actor=self.member).exists())

    def test_a_verified_value_belongs_to_one_customer(self):
        identity.verify_contact(self.email, self.owner, 'In person')
        other, _ = self.capture(visitor='other-browser', name='Impostor')
        twin = other.customer.contacts.get(kind='EMAIL')
        response = self.api(self.owner).patch(self.curl(f'{other.customer_id}/contacts/{twin.pk}/'),
                                              {'verified': True, 'method': 'Said so'}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['customer_id'], self.customer.pk)
        twin.refresh_from_db()
        self.assertFalse(twin.verified)

    def test_only_curators_remove_contacts_or_unverify(self):
        identity.verify_contact(self.email, self.owner, 'In person')
        url = self.curl(f'{self.customer.pk}/contacts/{self.email.pk}/')
        self.assertEqual(self.api(self.member).delete(url).status_code, 403)
        self.assertEqual(self.api(self.member).patch(url, {'verified': False}, format='json').status_code, 403)
        self.assertEqual(self.api(self.admin).delete(url).status_code, 204)

    def test_memory_rules(self):
        client = self.api(self.member)
        base = self.curl(f'{self.customer.pk}/memories/')
        stated = client.post(base, {'key': 'seating', 'fact': 'Prefers a window table'}, format='json').json()
        self.assertEqual((stated['kind'], stated['status'], stated['is_fact']), ('STATED', 'UNVERIFIED', True))
        inferred = client.post(base, {'key': 'likely_interest', 'fact': 'Probably plans events',
                                      'kind': 'INFERRED'}, format='json').json()
        self.assertEqual((inferred['kind'], inferred['is_fact']), ('INFERRED', False))
        self.assertIsNotNone(inferred['expires_at'])       # guesses decay
        sensitive = client.post(base, {'key': 'note', 'fact': 'Seems to be religious'}, format='json')
        self.assertEqual(sensitive.status_code, 400)
        verified = client.patch(f'{base}{inferred["id"]}/', {'status': 'VERIFIED'}, format='json').json()
        self.assertEqual((verified['status'], verified['is_fact'], verified['expires_at']), ('VERIFIED', True, None))
        self.assertTrue(CustomerEvent.objects.filter(action='MEMORY_VERIFIED', actor=self.member).exists())

    def test_expired_and_rejected_memories_are_never_shown(self):
        old = customer_memory.add(self.customer, 'old_guess', 'Likes jazz', self.owner, kind='INFERRED')
        CustomerMemory.objects.filter(pk=old.pk).update(expires_at=timezone.now() - timedelta(days=1))
        wrong = customer_memory.add(self.customer, 'wrong', 'Vegan', self.owner)
        customer_memory.set_status(wrong, 'REJECTED', self.owner)
        keys = {m['key'] for m in self.api(self.owner).get(self.curl(f'{self.customer.pk}/')).json()['memories']}
        self.assertNotIn('old_guess', keys)
        self.assertNotIn('wrong', keys)
        out = StringIO()
        call_command('purge_customer_memories', stdout=out)
        self.assertFalse(CustomerMemory.objects.filter(pk=old.pk).exists())

    def test_consent_history(self):
        client = self.api(self.member)
        url = self.curl(f'{self.customer.pk}/consents/')
        missing = client.post(url, {'purpose': 'MARKETING', 'status': 'GRANTED'}, format='json')
        self.assertEqual(missing.status_code, 400)          # granting needs evidence
        granted = client.post(url, {'purpose': 'MARKETING', 'status': 'GRANTED', 'channel': 'ANY',
                                    'evidence': 'Ticked the box at the counter'}, format='json')
        self.assertEqual(granted.json()['may_contact']['MARKETING'], True)
        withdrawn = client.post(url, {'purpose': 'MARKETING', 'status': 'WITHDRAWN', 'channel': 'EMAIL'},
                                format='json')
        self.assertEqual(withdrawn.status_code, 201)
        self.assertFalse(privacy.may_contact(self.customer, 'EMAIL', 'MARKETING'))   # channel overrides ANY
        self.assertTrue(privacy.may_contact(self.customer, 'SMS', 'MARKETING'))
        self.assertEqual(self.customer.consents.count(), 2)                          # history kept

    def test_notes_are_internal(self):
        response = self.api(self.member).post(self.curl(f'{self.customer.pk}/notes/'), {'text': 'Owes a refund'},
                                              format='json')
        self.assertEqual(response.status_code, 201)
        detail = self.api(self.member).get(self.curl(f'{self.customer.pk}/')).json()
        self.assertEqual(detail['notes'][0]['text'], 'Owes a refund')
        # Never reachable without a signed-in team member:
        from rest_framework.test import APIClient
        self.assertIn(APIClient().get(self.curl(f'{self.customer.pk}/')).status_code, (401, 403))


# ── merge, export, erase, backfill ────────────────────────────────────────

class MergeAndPrivacyTests(CustomerTestCase):

    def setUp(self):
        super().setUp()
        self.a, self.conv_a = self.capture(visitor='a', interest='Cakes')
        self.b, self.conv_b = self.capture(visitor='b', name='Sarah', phone='0499 999 999', interest='Catering')

    def test_merge_is_curator_only_moves_everything_and_can_be_undone(self):
        url = self.curl(f'{self.a.customer_id}/merge/')
        self.assertEqual(self.api(self.member).post(url, {'other': self.b.customer_id}, format='json').status_code, 403)
        response = self.api(self.admin).post(url, {'other': self.b.customer_id, 'reason': 'Same person'},
                                             format='json')
        self.assertEqual(response.status_code, 200, response.content)
        survivor = Customer.objects.get(pk=self.a.customer_id)
        merged = Customer.objects.get(pk=self.b.customer_id)
        self.assertEqual((merged.status, merged.merged_into_id), ('MERGED', survivor.pk))
        self.assertEqual(set(survivor.conversations.values_list('pk', flat=True)), {self.conv_a.pk, self.conv_b.pk})
        self.assertEqual(survivor.leads.count(), 2)
        self.assertEqual({c.normalized for c in survivor.contacts.all()},
                         {'sarah@example.com', '0412345678', '0499999999'})
        self.assertEqual(merged.contacts.count(), 1)     # the shared email stays behind, nothing deleted
        self.assertEqual(self.api(self.admin).get(self.curl(f'{merged.pk}/')).json()['merged_into'], survivor.pk)
        self.assertNotIn(merged.pk, [r['id'] for r in self.api(self.admin).get(self.curl()).json()['results']])
        # A new lead from the merged person's browser joins the survivor.
        again, _ = self.capture(visitor='b', name='', email='', phone='')
        self.assertEqual(again.customer_id, survivor.pk)

        merge_id = response.json()['merge_id']
        revert = self.api(self.member).post(self.curl(f'merges/{merge_id}/revert/'))
        self.assertEqual(revert.status_code, 403)
        revert = self.api(self.owner).post(self.curl(f'merges/{merge_id}/revert/'))
        self.assertEqual(revert.status_code, 200, revert.content)
        merged.refresh_from_db()
        self.assertEqual((merged.status, merged.merged_into_id), ('ACTIVE', None))
        self.assertEqual(set(merged.conversations.values_list('pk', flat=True)), {self.conv_b.pk})
        self.assertEqual(self.api(self.owner).post(self.curl(f'merges/{merge_id}/revert/')).status_code, 409)

    def test_cannot_merge_into_itself(self):
        url = self.curl(f'{self.a.customer_id}/merge/')
        self.assertEqual(self.api(self.owner).post(url, {'other': self.a.customer_id}, format='json').status_code, 400)

    def test_export_is_curator_only_and_complete(self):
        ChatMessage.objects.create(conversation=self.conv_a, role='VISITOR', text='Hi, I am Sarah')
        url = self.curl(f'{self.a.customer_id}/export/')
        self.assertEqual(self.api(self.member).get(url).status_code, 403)
        data = self.api(self.owner).get(url).json()
        self.assertEqual(data['profile']['id'], self.a.customer_id)
        self.assertEqual(data['conversations'][0]['messages'][0]['text'], 'Hi, I am Sarah')
        self.assertTrue(CustomerEvent.objects.filter(customer_id=self.a.customer_id, action='EXPORTED').exists())

    def test_erase_requires_confirmation_and_removes_personal_data(self):
        ChatMessage.objects.create(conversation=self.conv_a, role='VISITOR', text='Call me on 0412 345 678')
        ChatMessage.objects.create(conversation=self.conv_a, role='ASSISTANT', text='Thanks Sarah!')
        url = self.curl(f'{self.a.customer_id}/erase/')
        self.assertEqual(self.api(self.member).post(url, {'confirm': 'Sarah Lee'}, format='json').status_code, 403)
        self.assertEqual(self.api(self.owner).post(url, {'confirm': 'wrong'}, format='json').status_code, 400)
        response = self.api(self.owner).post(url, {'confirm': 'sarah lee'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        customer = Customer.objects.get(pk=self.a.customer_id)
        self.assertEqual((customer.status, customer.display_name), ('ERASED', ''))
        self.assertFalse(CustomerContact.objects.filter(customer=customer).exists())
        lead = CapturedLead.objects.get(pk=self.a.pk)
        self.assertEqual((lead.name, lead.email, lead.phone, lead.interest), ('', '', '', ''))
        self.assertTrue(all(privacy.ERASED_TEXT == m.text for m in self.conv_a.messages.all()))
        self.assertTrue(ChatConversation.objects.filter(pk=self.conv_a.pk).exists())   # counts stay correct
        # The lead can't be re-attached to the erased profile by a later save.
        with self.captureOnCommitCallbacks(execute=True):
            lead.save()
        self.assertEqual(Customer.objects.get(pk=customer.pk).contacts.count(), 0)
        self.assertEqual(self.api(self.owner).get(self.curl(f'{customer.pk}/export/')).status_code, 409)

    def test_backfill_links_existing_leads_and_can_be_undone(self):
        conversation = ChatConversation.objects.create(business=self.business, visitor_id='legacy')
        legacy = CapturedLead.objects.create(business=self.business, conversation=conversation, name='Legacy Lou',
                                             email='lou@example.com')       # no on-commit: like pre-M7 data
        self.assertIsNone(CapturedLead.objects.get(pk=legacy.pk).customer_id)
        call_command('backfill_customers', stdout=StringIO())
        call_command('backfill_customers', stdout=StringIO())                 # idempotent
        legacy.refresh_from_db()
        self.assertEqual(legacy.customer.display_name, 'Legacy Lou')
        self.assertEqual(Customer.objects.filter(display_name='Legacy Lou').count(), 1)
        self.api(self.owner).post(self.curl(f'{self.a.customer_id}/notes/'), {'text': 'keep me'}, format='json')
        call_command('backfill_customers', '--undo', stdout=StringIO())
        self.assertFalse(Customer.objects.filter(display_name='Legacy Lou').exists())
        self.assertTrue(Customer.objects.filter(pk=self.a.customer_id).exists())   # touched by staff: kept
        self.assertIsNone(CapturedLead.objects.get(pk=legacy.pk).customer_id)
        self.assertTrue(CapturedLead.objects.filter(pk=legacy.pk).exists())          # leads never deleted

    def test_scope_helper_matches_api(self):
        scope = access.scope_for(self.member, self.fresh())
        self.assertTrue(scope.unrestricted)
