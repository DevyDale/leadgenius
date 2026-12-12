"""
Milestone 6 - business platform foundation: capability registry,
entitlements, navigation, locations, departments, member scoping,
onboarding, dashboard, request confirmation and the DaleAI deprecation.

Builds on test_tools.ToolTestCase (owner/admin/member in one tenant, a second
tenant for isolation, enqueue patched). That tenant has no trial date and no
subscription, i.e. plan 'expired' - which before Milestone 6 kept every
dashboard feature; tests that need another plan set it explicitly.
"""
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import pricing
from accounts.models import Subscription, TenantMembership
from daleai.models import DaleConversation

from .agents import config as agent_config
from .agents import industries
from .models import (
    AgentSetting, AISettingsChange, Business, BusinessCapabilitySetting, BusinessLocation, CapturedLead,
    ChatConversation, Department, DepartmentMembership, KnowledgeEntry, LeadNote, MemberAccess, PushSubscription,
    ToolExecution,
)
from .platform import access, capabilities, dashboard, entitlements, navigation, onboarding
from .test_tools import ToolTestCase
from .tools import engine
from .tools.context import ExecutionContext

User = get_user_model()


class PlatformTestCase(ToolTestCase):
    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def url(self, path='', business=None):
        return f'/api/receptionist/businesses/{(business or self.business).pk}/{path}'

    def subscribe(self, plan='starter', location_count=1):
        Subscription.objects.update_or_create(tenant=self.tenant, defaults={
            'plan': plan, 'status': 'active', 'location_count': location_count})
        self.tenant.refresh_from_db()
        self.business = Business.objects.get(pk=self.business.pk)

    def trial(self):
        self.tenant.trial_ends_at = timezone.now() + timedelta(days=10)
        self.tenant.save(update_fields=['trial_ends_at'])
        self.business = Business.objects.get(pk=self.business.pk)

    def fresh(self, business=None):
        return Business.objects.get(pk=(business or self.business).pk)


# ── Registry ──────────────────────────────────────────────────────────────

class CapabilityRegistryTests(PlatformTestCase):

    def test_every_capability_is_complete_and_dependencies_exist(self):
        ids = {c.id for c in capabilities.all_capabilities()}
        for cap in capabilities.all_capabilities():
            self.assertTrue(cap.name and cap.description and cap.category, cap.id)
            self.assertIn(cap.status, ('available', 'partial', 'request_only', 'planned'), cap.id)
            for dep in cap.depends_on:
                self.assertIn(dep, ids, f'{cap.id} depends on unknown {dep}')
            if cap.status != 'planned':
                self.assertTrue(cap.implemented_by, f'{cap.id} is offered but names no implementation')

    def test_planned_capabilities_are_never_entitled(self):
        self.subscribe('enterprise')
        for cap in capabilities.all_capabilities():
            if cap.status == 'planned':
                decision = entitlements.evaluate(self.business, cap.id)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.reason, 'not_available_yet')

    def test_request_capabilities_are_honest(self):
        # Phase 6 built table reservations (availability engine) and orders
        # (partial: no online payment); appointments are still requests only.
        self.assertEqual(capabilities.get('restaurant_reservations').status, 'available')
        self.assertEqual(capabilities.get('appointment_requests').status, 'request_only')
        self.assertEqual(capabilities.get('restaurant_orders').status, 'partial')
        self.assertIn('payment', capabilities.get('restaurant_orders').note.lower())

    def test_every_industry_module_points_at_a_registered_capability(self):
        for template in industries.TEMPLATES.values():
            for module in industries.modules_for(template):
                self.assertIsNotNone(capabilities.get(module.capability), module.id)

    def test_only_outbound_can_be_switched_off_generically(self):
        self.assertEqual({c.id for c in capabilities.all_capabilities() if c.business_can_disable},
                         {'outbound_prospecting'})


# ── Entitlements ─────────────────────────────────────────────────────────

class EntitlementTests(PlatformTestCase):

    def test_plan_state_comes_from_existing_records(self):
        self.assertEqual(entitlements.plan_state(self.tenant), 'expired')
        self.trial()
        self.assertEqual(entitlements.plan_state(self.business.tenant), 'trial')
        self.subscribe('growth')
        self.assertEqual(entitlements.plan_state(self.business.tenant), 'growth')
        # A failed card keeps the plan while Stripe retries...
        Subscription.objects.filter(tenant=self.tenant).update(status='past_due')
        self.assertEqual(entitlements.plan_state(self.fresh().tenant), 'growth')
        # ...a cancelled subscription does not.
        Subscription.objects.filter(tenant=self.tenant).update(status='cancelled')
        self.assertEqual(entitlements.plan_state(self.fresh().tenant), 'inactive')

    def test_plans_are_tiered_by_features(self):
        """Owner decision, December 2026: each plan adds features over the one before."""
        matrix = entitlements.plan_capabilities()
        essentials = {'knowledge_centre', 'inbox', 'lead_management', 'ai_receptionist', 'reports', 'team_management',
                      'ai_actions', 'appointment_requests', 'customer_management', 'customer_experience'}
        growth_only = {'ai_sales_agent', 'ai_support_agent', 'ai_follow_up_agent', 'ai_business_assistant',
                       'communication_integrations', 'deal_management', 'follow_ups', 'sales_reports',
                       'multiple_locations'}
        scale_only = {'department_management', 'member_access_control', 'multiple_pipelines', 'outbound_prospecting'}
        self.assertLessEqual(essentials, matrix['starter'])
        self.assertFalse(matrix['starter'] & (growth_only | scale_only))
        self.assertLessEqual(matrix['starter'] | growth_only, matrix['growth'])
        self.assertFalse(matrix['growth'] & scale_only)
        self.assertLessEqual(matrix['growth'] | scale_only, matrix['scale'])
        self.assertEqual(matrix['scale'], matrix['enterprise'])
        self.assertLess(matrix['starter'], matrix['growth'])
        self.assertLess(matrix['growth'], matrix['scale'])
        # The trial shows the full AI team at one location; an ended trial keeps Starter.
        self.assertEqual(matrix['trial'], matrix['growth'] - {'multiple_locations'})
        self.assertEqual(matrix['expired'], matrix['starter'])
        self.assertEqual(matrix['inactive'], matrix['starter'])

    def test_pricing_cards_list_only_what_the_plan_grants(self):
        from accounts import pricing
        matrix = entitlements.plan_capabilities()
        names = {c.name: c.id for c in capabilities.all_capabilities()}
        seen = set()
        for card in pricing.catalog_payload()[:3]:
            granted = {names[f] for f in card['features'] if f in names}
            self.assertLessEqual(granted, matrix[card['id']], card['id'])
            self.assertFalse(granted & seen, f"{card['id']} repeats a feature of a cheaper plan")
            seen |= granted

    def test_downgraded_account_keeps_records_but_not_growth_features(self):
        self.subscribe('starter')
        decision = entitlements.evaluate(self.business, 'deal_management')
        self.assertEqual(decision.reason, 'not_in_plan')
        self.assertEqual(decision.upgrade['plans'], ['growth', 'scale', 'enterprise'])
        response = self.api(self.owner).get(self.url('deals/'))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'capability_unavailable')

    def test_industry_capabilities_need_the_industry(self):
        decision = entitlements.evaluate(self.business, 'restaurant_reservations')
        self.assertEqual(decision.reason, 'not_for_industry')
        self.business.industry = 'restaurant'
        self.business.save()
        self.assertTrue(entitlements.allowed(self.fresh(), 'restaurant_reservations'))

    def test_not_in_plan_carries_an_upgrade_path(self):
        self.subscribe('growth')
        decision = entitlements.evaluate(self.business, 'department_management')
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, 'not_in_plan')
        self.assertEqual(decision.upgrade['plans'], ['scale', 'enterprise'])

    def test_staff_restriction_overrides_the_plan(self):
        self.subscribe('enterprise')
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_actions', restricted=True,
                                                 restriction_reason='Paused while we review your account.')
        decision = entitlements.evaluate(self.fresh(), 'ai_actions')
        self.assertEqual(decision.reason, 'restricted')
        self.assertIn('Paused', decision.message)

    def test_dependencies_are_followed(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_receptionist', restricted=True)
        decision = entitlements.evaluate(self.fresh(), 'ai_actions')
        self.assertEqual(decision.reason, 'dependency')

    def test_enforced_endpoint_returns_the_standard_403(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='lead_management', restricted=True)
        response = self.api(self.owner).get(self.url('leads/'))
        self.assertEqual(response.status_code, 403)
        body = response.json()
        self.assertEqual(body['code'], 'capability_unavailable')
        self.assertEqual(body['capability'], 'lead_management')
        self.assertEqual(body['reason'], 'restricted')
        self.assertIn('upgrade', body)

    def test_not_in_plan_endpoint_body_has_upgrade(self):
        self.subscribe('starter')
        response = self.api(self.owner).post(self.url('departments/'), {'name': 'Kitchen'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['reason'], 'not_in_plan')
        self.assertEqual(response.json()['upgrade']['plans'], ['scale', 'enterprise'])

    def test_agent_is_off_without_entitlement_and_cannot_be_switched_on(self):
        AgentSetting.objects.create(business=self.business, agent='sales', enabled=True)
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_sales_agent', restricted=True)
        business = self.fresh()
        effective = agent_config.effective(business, 'sales')
        self.assertTrue(effective.base_enabled)
        self.assertFalse(effective.entitled)
        self.assertFalse(effective.enabled)
        response = self.api(self.owner).patch(self.url('agents/sales/'), {'enabled': True}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'capability_unavailable')

    def test_ai_actions_cannot_be_turned_on_when_not_entitled(self):
        self.business.ai_actions_enabled = False
        self.business.save()
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_actions', restricted=True)
        response = self.api(self.owner).put(self.url('tools/'), {'actions_enabled': True}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.fresh().ai_actions_enabled)

    def test_tool_engine_refuses_tools_outside_the_plan(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_actions', restricted=True)
        conversation = ChatConversation.objects.get(pk=self.conversation.pk)
        context = ExecutionContext.for_receptionist(conversation)
        from .tools import registry as tool_registry
        self.assertEqual(engine.availability(tool_registry.get('create_lead'), context), 'not_in_plan')


# ── Limits unchanged ─────────────────────────────────────────────────────

class LimitTests(PlatformTestCase):

    def test_billable_locations_equals_business_count_without_branches(self):
        Business.objects.create(tenant=self.tenant, name='Second')
        self.assertEqual(entitlements.billable_locations(self.tenant), 2)

    def test_branches_count_and_no_premises_counts_once(self):
        BusinessLocation.objects.create(business=self.business, name='A', is_primary=True)
        BusinessLocation.objects.create(business=self.business, name='B')
        BusinessLocation.objects.create(business=self.business, name='C', status='INACTIVE')
        Business.objects.create(tenant=self.tenant, name='Online only')
        self.assertEqual(entitlements.billable_locations(self.tenant), 3)

    def test_trial_business_cap_message_unchanged(self):
        self.trial()
        response = self.api(self.owner).post('/api/receptionist/businesses/',
                                             {'name': 'Another', 'tenant_id': self.tenant.pk}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()['upgrade_required'])
        self.assertIn(f'covers {pricing.TRIAL_MAX_LOCATIONS} business', response.json()['detail'])

    def test_paid_business_add_needs_price_confirmation(self):
        self.subscribe('growth', location_count=1)
        response = self.api(self.owner).post('/api/receptionist/businesses/',
                                             {'name': 'Another', 'tenant_id': self.tenant.pk}, format='json')
        self.assertEqual(response.status_code, 409)

    def test_starter_covers_one_location_and_names_the_upgrade(self):
        self.subscribe('starter', location_count=1)
        response = self.api(self.owner).post('/api/receptionist/businesses/',
                                             {'name': 'Another', 'tenant_id': self.tenant.pk}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(str(response.json()['plan']), 'growth')
        self.assertIn('Upgrade to Growth', str(response.json()['detail']))

    def test_trial_and_unpaid_accounts_have_a_seat_cap(self):
        self.trial()
        for i in range(pricing.TRIAL_MAX_SEATS):
            u = User.objects.create_user(username=f'trialseat{i}', password='x')
            TenantMembership.objects.create(tenant=self.tenant, user=u, role='MEMBER')
        self.assertIn('Choose a plan', entitlements.seat_limit_error(self.fresh().tenant))

    def test_seat_cap_message_unchanged(self):
        self.subscribe('starter')
        cap = pricing.team_seats_max_for('starter')
        if cap is None:
            self.skipTest('Starter has no seat cap')
        for i in range(cap):
            u = User.objects.create_user(username=f'seat{i}', password='x')
            TenantMembership.objects.create(tenant=self.tenant, user=u, role='MEMBER')
        self.assertIn('team seats', entitlements.seat_limit_error(self.fresh().tenant))

    def test_trial_conversation_cap(self):
        self.trial()
        Business.objects.filter(pk=self.business.pk).update(status='LIVE')
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 1):
            self.assertIsNotNone(entitlements.conversation_limit_error(self.fresh()))
            response = APIClient().post(self.url('chat/'), {'message': 'hello'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('free trial conversation limit', response.json()['error'])


# ── Locations ────────────────────────────────────────────────────────────

class LocationTests(PlatformTestCase):

    def test_first_location_is_main_and_syncs_knowledge(self):
        response = self.api(self.owner).post(self.url('locations/'), {
            'name': 'Bakery', 'address': '1 High St', 'city': 'Kampala',
            'hours': {'mon': [{'open': '08:00', 'close': '17:00'}], 'sun': []}}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertTrue(body['is_primary'])
        entry = KnowledgeEntry.objects.get(business=self.business, kind='LOCATION')
        self.assertEqual(entry.data['city'], 'Kampala')
        self.assertTrue(KnowledgeEntry.objects.filter(business=self.business, kind='HOURS').exists())
        self.assertEqual(self.fresh().profile['_entries']['location'], entry.pk)

    def test_second_location_needs_the_plan(self):
        BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        self.trial()
        response = self.api(self.owner).post(self.url('locations/'), {'name': 'Branch 2', 'city': 'Entebbe'},
                                             format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['capability'], 'multiple_locations')

    def test_second_location_on_paid_plan_needs_price_confirmation(self):
        self.subscribe('growth', location_count=1)
        BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        response = self.api(self.owner).post(self.url('locations/'), {'name': 'Branch 2', 'city': 'Entebbe'},
                                             format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.business.locations.count(), 1)
        with patch('accounts.billing.update_subscription_price') as update:
            response = self.api(self.owner).post(self.url('locations/'), {
                'name': 'Branch 2', 'city': 'Entebbe', 'confirm_price_change': True}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        update.assert_called_once()
        self.assertEqual(update.call_args.args[2], 2)
        branch = BusinessLocation.objects.get(name='Branch 2')
        self.assertFalse(branch.is_primary)
        self.assertTrue(KnowledgeEntry.objects.filter(pk=branch.config['knowledge_entry_id']).exists())

    def test_members_cannot_manage_locations(self):
        for user in (self.member,):
            response = self.api(user).post(self.url('locations/'), {'name': 'X', 'city': 'Y'}, format='json')
            self.assertEqual(response.status_code, 403)

    def test_other_tenant_cannot_see_or_change_locations(self):
        loc = BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        client = self.api(self.stranger)
        self.assertEqual(client.get(self.url('locations/')).status_code, 404)
        self.assertEqual(client.patch(self.url(f'locations/{loc.pk}/'), {'name': 'Mine'}, format='json').status_code, 404)
        own = self.api(self.stranger).patch(self.url(f'locations/{loc.pk}/', business=self.other_business),
                                            {'name': 'Mine'}, format='json')
        self.assertEqual(own.status_code, 404)

    def test_main_location_cannot_be_deactivated_and_switching_main(self):
        self.subscribe('starter', location_count=2)
        main = BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        other = BusinessLocation.objects.create(business=self.business, name='Other', city='X')
        client = self.api(self.owner)
        self.assertEqual(client.patch(self.url(f'locations/{main.pk}/'), {'status': 'INACTIVE'},
                                      format='json').status_code, 400)
        response = client.patch(self.url(f'locations/{other.pk}/'), {'is_primary': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        main.refresh_from_db()
        self.assertFalse(main.is_primary)

    def test_linked_location_cannot_be_deleted(self):
        loc = BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        self.conversation.business_location = loc
        self.conversation.save()
        response = self.api(self.owner).delete(self.url(f'locations/{loc.pk}/'))
        self.assertEqual(response.status_code, 409)
        self.assertTrue(BusinessLocation.objects.filter(pk=loc.pk).exists())

    def test_deactivated_branch_is_removed_from_knowledge(self):
        self.subscribe('growth', location_count=2)
        BusinessLocation.objects.create(business=self.business, name='Main', is_primary=True)
        with patch('accounts.billing.update_subscription_price'):
            response = self.api(self.owner).post(self.url('locations/'), {
                'name': 'Branch', 'city': 'Jinja', 'confirm_price_change': True}, format='json')
        branch = BusinessLocation.objects.get(pk=response.json()['id'])
        entry_id = branch.config['knowledge_entry_id']
        response = self.api(self.owner).patch(self.url(f'locations/{branch.pk}/'), {'status': 'INACTIVE'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(KnowledgeEntry.objects.filter(pk=entry_id).exists())

    def test_invalid_fields_rejected(self):
        response = self.api(self.owner).post(self.url('locations/'), {
            'name': '', 'latitude': 200, 'email': 'nope', 'timezone': 'Mars/Base'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()['fields']), {'name', 'latitude', 'email', 'timezone'})

    def test_business_setup_screen_creates_the_main_location(self):
        response = self.api(self.owner).put(self.url('industry/'), {
            'industry': 'general', 'profile': {}, 'location': {'address': '5 Road', 'city': 'Gulu'}}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        primary = self.business.locations.get(is_primary=True)
        self.assertEqual(primary.city, 'Gulu')

    def test_business_setup_without_address_creates_no_location(self):
        self.api(self.owner).put(self.url('industry/'), {'industry': 'general', 'profile': {}}, format='json')
        self.assertFalse(self.business.locations.exists())


# ── Departments and member scope ─────────────────────────────────────────

class DepartmentAndScopeTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('scale', location_count=2)
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        self.kitchen = Department.objects.create(business=self.business, name='Kitchen')
        self.front = Department.objects.create(business=self.business, name='Front')
        self.membership = TenantMembership.objects.get(tenant=self.tenant, user=self.member)
        self.c_north = ChatConversation.objects.create(business=self.business, business_location=self.north)
        self.c_south = ChatConversation.objects.create(business=self.business, business_location=self.south)
        self.l_north = CapturedLead.objects.create(business=self.business, conversation=self.c_north, name='N',
                                                   business_location=self.north)
        self.l_south = CapturedLead.objects.create(business=self.business, conversation=self.c_south, name='S',
                                                   business_location=self.south)

    def restrict(self, locations=(), department_scope='ALL'):
        acc, _ = MemberAccess.objects.get_or_create(membership=self.membership)
        acc.location_scope = 'SELECTED' if locations is not None else 'ALL'
        acc.department_scope = department_scope
        acc.save()
        acc.locations.set(list(locations or ()))

    def test_unassigned_member_sees_everything(self):
        """Owner decision C."""
        scope = access.scope_for(self.member, self.fresh())
        self.assertTrue(scope.unrestricted)
        ids = {l['id'] for l in self.api(self.member).get(self.url('leads/')).json()}
        self.assertEqual(ids, {self.l_north.pk, self.l_south.pk})

    def test_location_restricted_member_sees_only_their_records(self):
        self.restrict([self.north])
        client = self.api(self.member)
        ids = {l['id'] for l in client.get(self.url('leads/')).json()}
        self.assertEqual(ids, {self.l_north.pk})
        queue = {c['conversation_id'] for c in client.get(self.url('priority-queue/')).json()}
        self.assertIn(self.c_north.pk, queue)
        self.assertNotIn(self.c_south.pk, queue)
        self.assertIn(self.conversation.pk, queue)    # never placed: still visible
        self.assertEqual(client.patch(self.url(f'leads/{self.l_south.pk}/'), {'status': 'WON'},
                                      format='json').status_code, 404)
        self.assertEqual(client.post(self.url(f'conversations/{self.c_south.pk}/reply/'), {'message': 'hi'},
                                     format='json').status_code, 404)
        self.assertEqual(client.get(self.url(f'conversations/{self.c_south.pk}/')).status_code, 403)
        csv = client.get(self.url('leads/export/')).content.decode()
        self.assertIn('N,', csv)
        self.assertNotIn('\r\nS,', csv)
        locations = {l['id'] for l in client.get(self.url('locations/')).json()['locations']}
        self.assertEqual(locations, {self.north.pk})
        summary = client.get(self.url('summary/')).json()
        self.assertEqual(summary['captured_leads'], 1)

    def test_cross_business_home_feeds_are_scoped(self):
        self.restrict([self.north])
        for c in (self.c_north, self.c_south):
            c.status = 'ESCALATED'
            c.save()
        client = self.api(self.member)
        feed = client.get('/api/receptionist/businesses/quick-actions/').json()
        self.assertEqual({i['conversation_id'] for i in feed['escalated']}, {self.c_north.pk})
        self.assertEqual({i['lead_id'] for i in feed['new_leads']}, {self.l_north.pk})
        overview = client.get('/api/receptionist/businesses/overview/').json()
        self.assertEqual(overview['captured_leads'], 1)
        owner = self.api(self.owner).get('/api/receptionist/businesses/overview/').json()
        self.assertEqual(owner['captured_leads'], 2)

    def test_department_restricted_member(self):
        DepartmentMembership.objects.create(department=self.kitchen, user=self.member)
        self.l_south.department = self.front
        self.l_south.save()
        self.restrict(None, department_scope='SELECTED')
        ids = {l['id'] for l in self.api(self.member).get(self.url('leads/')).json()}
        self.assertEqual(ids, {self.l_north.pk})

    def test_owner_and_admin_always_see_everything(self):
        for user in (self.owner, self.admin):
            ids = {l['id'] for l in self.api(user).get(self.url('leads/')).json()}
            self.assertEqual(ids, {self.l_north.pk, self.l_south.pk})

    def test_access_endpoint_restricts_and_audits(self):
        client = self.api(self.owner)
        response = client.patch(self.url(f'team/access/{self.membership.pk}/'), {
            'location_scope': 'SELECTED', 'location_ids': [self.south.pk]}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['location_ids'], [self.south.pk])
        self.assertTrue(AISettingsChange.objects.filter(business=self.business, action='ACCESS_UPDATED').exists())
        ids = {l['id'] for l in self.api(self.member).get(self.url('leads/')).json()}
        self.assertEqual(ids, {self.l_south.pk})

    def test_access_cannot_use_another_business_location(self):
        foreign = BusinessLocation.objects.create(business=self.other_business, name='Theirs', is_primary=True)
        response = self.api(self.owner).patch(self.url(f'team/access/{self.membership.pk}/'), {
            'location_scope': 'SELECTED', 'location_ids': [foreign.pk]}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_admins_cannot_be_restricted_and_members_cannot_change_access(self):
        admin_membership = TenantMembership.objects.get(tenant=self.tenant, user=self.admin)
        response = self.api(self.owner).patch(self.url(f'team/access/{admin_membership.pk}/'),
                                              {'location_scope': 'SELECTED'}, format='json')
        self.assertEqual(response.status_code, 400)
        response = self.api(self.member).patch(self.url(f'team/access/{self.membership.pk}/'),
                                               {'location_scope': 'ALL'}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_restriction_needs_plan_but_removing_does_not(self):
        self.restrict([self.north])
        Subscription.objects.filter(tenant=self.tenant).update(plan='growth')
        client = self.api(self.owner)
        response = client.patch(self.url(f'team/access/{self.membership.pk}/'),
                                {'department_scope': 'SELECTED'}, format='json')
        self.assertEqual(response.status_code, 403)
        response = client.patch(self.url(f'team/access/{self.membership.pk}/'),
                                {'location_scope': 'ALL'}, format='json')
        self.assertEqual(response.status_code, 200)

    def test_department_crud_and_manager_rules(self):
        client = self.api(self.owner)
        response = client.post(self.url('departments/'), {'name': 'Bar', 'location': self.north.pk}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        bar = Department.objects.get(pk=response.json()['id'])
        self.assertEqual(client.post(self.url('departments/'), {'name': 'bar'}, format='json').status_code, 400)
        # member cannot add people until made manager
        self.assertEqual(self.api(self.member).post(self.url(f'departments/{bar.pk}/members/'),
                                                    {'user_id': self.admin.pk}, format='json').status_code, 403)
        client.post(self.url(f'departments/{bar.pk}/members/'), {'user_id': self.member.pk, 'role': 'MANAGER'},
                    format='json')
        manager = self.api(self.member)
        self.assertEqual(manager.post(self.url(f'departments/{bar.pk}/members/'), {'user_id': self.admin.pk},
                                      format='json').status_code, 201)
        self.assertEqual(manager.post(self.url(f'departments/{bar.pk}/members/'),
                                      {'user_id': self.admin.pk, 'role': 'MANAGER'}, format='json').status_code, 403)
        self.assertEqual(manager.patch(self.url(f'departments/{bar.pk}/'), {'description': 'Drinks'},
                                       format='json').status_code, 200)
        self.assertEqual(manager.patch(self.url(f'departments/{bar.pk}/'), {'status': 'INACTIVE'},
                                       format='json').status_code, 403)
        self.assertEqual(manager.patch(self.url(f'departments/{self.kitchen.pk}/'), {'description': 'x'},
                                       format='json').status_code, 403)
        # strangers to the account cannot be added
        self.assertEqual(client.post(self.url(f'departments/{bar.pk}/members/'), {'user_id': self.stranger.pk},
                                     format='json').status_code, 400)

    def test_department_with_history_is_kept(self):
        self.l_north.department = self.kitchen
        self.l_north.save()
        response = self.api(self.owner).delete(self.url(f'departments/{self.kitchen.pk}/'))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.api(self.owner).delete(self.url(f'departments/{self.front.pk}/')).status_code, 204)

    def test_placement_moves_lead_and_conversation_together_and_notifies(self):
        DepartmentMembership.objects.create(department=self.kitchen, user=self.admin)
        PushSubscription.objects.create(business=self.business, user=self.admin, endpoint='https://push.example/1',
                                        p256dh_key='k', auth_key='a')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.owner).patch(self.url(f'leads/{self.l_north.pk}/placement/'), {
                'department': self.kitchen.pk, 'business_location': self.south.pk}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['department_notified'], 1)
        self.c_north.refresh_from_db()
        self.assertEqual(self.c_north.department_id, self.kitchen.pk)
        self.assertEqual(self.c_north.business_location_id, self.south.pk)
        self.assertTrue(self.queued('send_team_notification'))

    def test_restricted_member_cannot_place_outside_scope(self):
        self.restrict([self.north])
        response = self.api(self.member).patch(self.url(f'leads/{self.l_north.pk}/placement/'),
                                               {'business_location': self.south.pk}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_cross_business_placement_refused(self):
        foreign = Department.objects.create(business=self.other_business, name='Theirs')
        response = self.api(self.owner).patch(self.url(f'leads/{self.l_north.pk}/placement/'),
                                              {'department': foreign.pk}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_tool_engine_is_not_widened_by_scope(self):
        """AI tool context still checks roles itself; scope only narrows."""
        scope = access.scope_for(self.stranger, self.fresh())
        self.assertIsNone(scope.role)


# ── Navigation and workspace ─────────────────────────────────────────────

class NavigationTests(PlatformTestCase):

    def nav(self, user):
        return self.api(user).get(self.url('workspace/')).json()['navigation']

    def test_general_business_navigation(self):
        items = self.nav(self.owner)['items']
        for item in ('overview', 'inbox', 'leads', 'knowledge', 'ai_agents', 'business_setup', 'plan', 'team'):
            self.assertIn(item, items)
        self.assertNotIn('menu', items)
        self.assertNotIn('departments', items)         # not in this plan
        self.assertNotIn('locations', items)           # trial ended: no multiple locations

    def test_restaurant_navigation_shows_restaurant_orders_and_table_requests(self):
        # Phase 6: orders are built (no longer "coming later"); AI/page table
        # requests keep their own queue next to the reservation workspace.
        self.business.industry = 'restaurant'
        self.business.save()
        nav = self.nav(self.owner)
        for item in ('requests', 'menu', 'restaurant', 'orders'):
            self.assertIn(item, nav['items'])
        label = next(i['label'] for s in nav['sections'] for i in s['items'] if i['id'] == 'requests')
        self.assertEqual(label, 'Table requests')
        self.assertNotIn('orders', [c['id'] for c in nav['coming_later']])
        orders_item = next(i for s in nav['sections'] for i in s['items'] if i['id'] == 'orders')
        self.assertEqual(orders_item['status'], 'partial')

    def test_member_does_not_see_owner_items(self):
        items = self.nav(self.member)['items']
        self.assertNotIn('plan', items)
        self.assertNotIn('locations', items)

    def test_outbound_switched_off_leaves_navigation(self):
        response = self.api(self.owner).patch(self.url('capabilities/outbound_prospecting/'), {'enabled': False},
                                              format='json')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('campaigns', self.nav(self.owner)['items'])
        self.assertEqual(self.api(self.owner).patch(self.url('capabilities/inbox/'), {'enabled': False},
                                                    format='json').status_code, 400)
        self.assertEqual(self.api(self.member).patch(self.url('capabilities/outbound_prospecting/'), {'enabled': True},
                                                     format='json').status_code, 403)

    def test_scale_plan_shows_organisation_items(self):
        self.subscribe('scale')
        items = self.nav(self.owner)['items']
        self.assertIn('locations', items)
        self.assertIn('departments', items)

    def test_workspace_payload(self):
        body = self.api(self.owner).get(self.url('workspace/')).json()
        self.assertEqual(body['plan']['id'], 'expired')
        self.assertEqual(body['role'], 'OWNER')
        self.assertIn('limits', body)
        cap = next(c for c in body['capabilities'] if c['id'] == 'restaurant_orders')
        self.assertFalse(cap['entitled'])               # restaurant-only; this business is general
        self.assertEqual(cap['status'], 'partial')
        member = self.api(self.member).get(self.url('workspace/')).json()
        self.assertNotIn('limits', member)
        self.assertEqual(self.api(self.stranger).get(self.url('workspace/')).status_code, 404)


# ── Dashboard ────────────────────────────────────────────────────────────

class DashboardTests(PlatformTestCase):

    def test_widgets_from_real_records(self):
        self.subscribe('growth')
        lead = CapturedLead.objects.create(business=self.business, conversation=self.conversation, name='Ann')
        # Phase 2: a lead's follow-up date is a FollowUp record (docs/CRM.md).
        from .crm import followups
        followups.set_lead_follow_up(lead, timezone.now() - timedelta(days=1), self.owner)
        body = self.api(self.owner).get(self.url('dashboard/')).json()
        widgets = {w['id']: w for w in body['widgets']}
        self.assertEqual(widgets['new_leads']['value'], 1)
        self.assertEqual(widgets['overdue_follow_ups']['value'], 1)
        self.assertIn('pending_approvals', widgets)

    def test_member_gets_no_approvals_widget(self):
        ids = {w['id'] for w in self.api(self.member).get(self.url('dashboard/')).json()['widgets']}
        self.assertNotIn('pending_approvals', ids)

    def test_restaurant_reservation_widget_counts_only_unconfirmed_upcoming(self):
        self.business.industry = 'restaurant'
        self.business.save()
        future = (date.today() + timedelta(days=3)).isoformat()
        past = (date.today() - timedelta(days=3)).isoformat()
        for i, (day, state) in enumerate(((future, 'REQUESTED'), (future, 'CONFIRMED'), (past, 'REQUESTED'))):
            conv = ChatConversation.objects.create(business=self.business)
            CapturedLead.objects.create(business=self.business, conversation=conv, name=f'G{i}',
                                        action_intent='REQUEST_RESERVATION',
                                        details={'reservation': {'date': day, 'time': '19:00', 'party_size': 2,
                                                                 'status': state}})
        widgets = {w['id']: w for w in self.api(self.owner).get(self.url('dashboard/')).json()['widgets']}
        self.assertEqual(widgets['reservation_requests']['value'], 1)

    def test_widget_is_hidden_without_capability(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='reports', restricted=True)
        ids = {w['id'] for w in self.api(self.owner).get(self.url('dashboard/')).json()['widgets']}
        self.assertNotIn('ai_performance', ids)


# ── Requests (reservations / appointments) ───────────────────────────────

class RequestTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.business.industry = 'restaurant'
        self.business.save()
        self.lead = CapturedLead.objects.create(
            business=self.business, conversation=self.conversation, name='Grace', phone='0700',
            action_intent='REQUEST_RESERVATION', preferred_time='Fri at 19:00, party of 4',
            details={'reservation': {'date': '2030-01-04', 'time': '19:00', 'party_size': 4, 'status': 'REQUESTED',
                                     'confirmed': False}})

    def test_list_and_confirm(self):
        client = self.api(self.member)
        body = client.get(self.url('requests/')).json()
        self.assertEqual(body['kind'], 'reservation')
        self.assertEqual(body['requests'][0]['status'], 'REQUESTED')
        self.assertFalse(body['requests'][0]['confirmed'])
        self.assertIn('not', body['note'])
        response = client.patch(self.url(f'requests/{self.lead.pk}/'), {'status': 'CONFIRMED', 'note': 'Called her'},
                                format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['confirmed'])
        self.lead.refresh_from_db()
        self.assertTrue(self.lead.details['reservation']['confirmed'])
        note = LeadNote.objects.get(lead=self.lead)
        self.assertIn('confirmed by', note.text)
        self.assertIn('Called her', note.text)

    def test_bad_status_and_isolation(self):
        self.assertEqual(self.api(self.owner).patch(self.url(f'requests/{self.lead.pk}/'), {'status': 'BOOKED'},
                                                    format='json').status_code, 400)
        self.assertEqual(self.api(self.stranger).patch(self.url(f'requests/{self.lead.pk}/'), {'status': 'CONFIRMED'},
                                                       format='json').status_code, 404)

    def test_general_business_uses_appointments(self):
        self.business.industry = 'general'
        self.business.save()
        body = self.api(self.owner).get(self.url('requests/')).json()
        self.assertEqual(body['kind'], 'appointment')
        self.assertEqual(body['requests'], [])


# ── Onboarding ───────────────────────────────────────────────────────────

class OnboardingTests(PlatformTestCase):

    def test_get_offers_only_implemented_operations(self):
        body = self.api(self.owner).get(self.url('onboarding/')).json()
        ids = {o['id'] for o in body['operations']}
        self.assertIn('appointments', ids)
        self.assertNotIn('reservations', ids)
        self.assertEqual(body['total'], 5)

    def test_answers_switch_features_on_through_existing_switches(self):
        self.subscribe('growth')
        self.business.ai_actions_enabled = False
        self.business.save()
        response = self.api(self.owner).put(self.url('onboarding/'), {
            'industry': 'restaurant', 'team_size': '2_5', 'no_premises': False,
            'location': {'address': '3 Lake Rd', 'city': 'Kampala'},
            'operations': ['answer_questions', 'reservations', 'support'], 'completed': True}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        business = self.fresh()
        self.assertEqual(business.industry, 'restaurant')
        self.assertTrue(business.ai_actions_enabled)
        self.assertTrue(agent_config.effective(business, 'support').enabled)
        self.assertFalse(agent_config.effective(business, 'sales').enabled)
        self.assertTrue(business.locations.get(is_primary=True).city == 'Kampala')
        self.assertTrue(response.json()['completed'])
        self.assertTrue(all(s['done'] for s in response.json()['steps']))
        self.assertTrue(AISettingsChange.objects.filter(business=business, action='ONBOARDING_UPDATED').exists())

    def test_no_premises_creates_no_location(self):
        response = self.api(self.owner).put(self.url('onboarding/'), {'no_premises': True}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.business.locations.exists())
        step = next(s for s in response.json()['steps'] if s['id'] == 'location')
        self.assertTrue(step['done'])

    def test_operation_not_for_industry_rejected(self):
        response = self.api(self.owner).put(self.url('onboarding/'), {'operations': ['reservations']}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_operation_not_entitled_is_refused(self):
        BusinessCapabilitySetting.objects.create(business=self.business, capability='ai_sales_agent', restricted=True)
        response = self.api(self.owner).put(self.url('onboarding/'), {'operations': ['sales']}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['capability'], 'ai_sales_agent')
        self.assertIsNone((self.fresh().onboarding or {}).get('operations'))

    def test_members_cannot_answer(self):
        self.assertEqual(self.api(self.member).put(self.url('onboarding/'), {'team_size': 'just_me'},
                                                   format='json').status_code, 403)

    def test_unknown_fields_rejected(self):
        self.assertEqual(self.api(self.owner).put(self.url('onboarding/'), {'plan': 'enterprise'},
                                                  format='json').status_code, 400)


# ── DaleAI ask deprecation ───────────────────────────────────────────────

class DaleDeprecationTests(PlatformTestCase):

    def test_ask_returns_structured_deprecation_without_invented_figures(self):
        response = self.api(self.owner).post('/api/dale/conversations/ask/',
                                             {'question': 'How can I optimize my campaign?'}, format='json')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in ('session_id', 'question', 'answer', 'confidence'):
            self.assertIn(key, body)
        self.assertTrue(body['deprecated'])
        self.assertEqual(body['deprecation']['code'], 'endpoint_deprecated')
        self.assertIsNone(body['confidence'])
        self.assertNotRegex(body['answer'], r'\d+(\.\d+)?%|\b\d+ (leads|contacts)')
        self.assertEqual(response['Deprecation'], 'true')
        self.assertIn('Sunset', response)
        self.assertEqual(DaleConversation.objects.filter(user=self.owner).count(), 2)

    def test_ask_still_requires_sign_in(self):
        self.assertIn(APIClient().post('/api/dale/conversations/ask/', {'question': 'x'}, format='json').status_code,
                      (401, 403))


class OnboardingDefaultsTests(PlatformTestCase):

    def test_saving_the_untouched_form_changes_nothing(self):
        """Before any answer the form shows what is on today, so saving it as-is is a no-op."""
        self.subscribe('scale')
        client = self.api(self.owner)
        before = client.get(self.url('workspace/')).json()
        actives = {c['id']: c['active'] for c in before['capabilities']}
        ops = [o['id'] for o in client.get(self.url('onboarding/')).json()['operations'] if o['selected']]
        self.assertIn('outbound', ops)
        self.assertEqual(client.put(self.url('onboarding/'), {'operations': ops}, format='json').status_code, 200)
        after = {c['id']: c['active'] for c in client.get(self.url('workspace/')).json()['capabilities']}
        self.assertEqual(actives, after)
