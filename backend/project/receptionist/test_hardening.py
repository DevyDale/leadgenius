"""
Milestone 6.1 - platform hardening: administrative permissions, notification
scoping, outbound switch enforcement, AI usage limits for unpaid accounts and
location billing reconciliation.

Built on test_platform.PlatformTestCase (owner/admin/member in one tenant, a
stranger in a second tenant, plan 'expired' unless a test sets another).
"""
from datetime import timedelta
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.contrib.auth.models import AnonymousUser
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import pricing
from accounts.models import Subscription, Tenant, TenantInvite, TenantMembership
from campaign.models import Campaign, CampaignLead, CampaignStep
from campaign import tasks as campaign_tasks
from daleai.models import DaleConfiguration
from interaction.models import Interaction
from lead.models import Lead

from . import tasks
from .models import (
    Business, BusinessCapabilitySetting, BusinessLocation, CapturedLead, ChatConversation, ChatbotPersona,
    Department, DepartmentMembership, KnowledgeChunk, MemberAccess, PushSubscription,
)
from .platform import access, entitlements
from .test_platform import PlatformTestCase
from .tools import engine


# ── Task 1: administrative changes are OWNER/ADMIN only ───────────────────

class AdministrativePermissionTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('growth')   # room in the team for the invite tests
        self.second_bot = ChatbotPersona.objects.create(business=self.business, name='Second')

    def assert_refused(self, response):
        self.assertEqual(response.status_code, 403, getattr(response, 'content', b''))

    def assert_allowed(self, response, codes=(200, 201, 204)):
        self.assertIn(response.status_code, codes, getattr(response, 'content', b''))

    # bots and personas
    def test_owner_and_admin_can_manage_bots_and_personas(self):
        for user in (self.owner, self.admin):
            client = self.api(user)
            self.assert_allowed(client.put(self.url('persona/'), {'name': f'By {user.username}'}, format='json'))
            created = client.post(self.url('bots/'), {'name': f'Bot {user.username}'}, format='json')
            self.assert_allowed(created)
            self.assert_allowed(client.put(self.url(f'bots/{created.json()["id"]}/'), {'name': 'Renamed'},
                                           format='json'))
            self.assert_allowed(client.delete(self.url(f'bots/{created.json()["id"]}/')))

    def test_member_cannot_change_bots_or_personas_but_can_read_them(self):
        client = self.api(self.member)
        self.assert_refused(client.put(self.url('persona/'), {'name': 'Hijacked'}, format='json'))
        self.assert_refused(client.post(self.url('bots/'), {'name': 'Extra'}, format='json'))
        self.assert_refused(client.put(self.url(f'bots/{self.second_bot.pk}/'), {'greeting': 'x'}, format='json'))
        self.assert_refused(client.delete(self.url(f'bots/{self.second_bot.pk}/')))
        self.assertTrue(ChatbotPersona.objects.filter(pk=self.second_bot.pk, name='Second').exists())
        self.assertEqual(client.get(self.url('bots/')).status_code, 200)
        self.assertEqual(client.get(self.url('persona/')).status_code, 200)

    def test_inactive_admin_and_other_tenants_cannot_change_bots(self):
        TenantMembership.objects.filter(tenant=self.tenant, user=self.admin).update(is_active=False)
        self.assert_refused(self.api(self.admin).put(self.url(f'bots/{self.second_bot.pk}/'), {'name': 'x'},
                                                     format='json'))
        self.assert_refused(self.api(self.stranger).put(self.url(f'bots/{self.second_bot.pk}/'), {'name': 'x'},
                                                        format='json'))
        self.assert_refused(self.api(self.stranger).post(self.url('bots/'), {'name': 'x'}, format='json'))
        response = APIClient().put(self.url('persona/'), {'name': 'Anon'}, format='json')
        self.assertIn(response.status_code, (401, 403))

    # business-level administration
    def test_member_cannot_edit_archive_or_publish_the_business(self):
        client = self.api(self.member)
        self.assert_refused(client.patch(self.url(), {'name': 'Renamed'}, format='json'))
        self.assert_refused(client.delete(self.url()))
        for action in ('archive/', 'reactivate/', 'go-live/'):
            self.assert_refused(client.post(self.url(action)))
        self.assert_refused(client.patch(self.url('knowledge/999999/'), {'text': 'x'}, format='json'))
        self.assert_refused(client.post(self.url('disconnect-website/')))
        business = self.fresh()
        self.assertEqual((business.name, business.status), ('Bakery', 'DRAFT'))

    def test_admin_can_edit_and_archive_the_business(self):
        client = self.api(self.admin)
        self.assert_allowed(client.patch(self.url(), {'name': 'Bakery & Co'}, format='json'))
        self.assert_allowed(client.post(self.url('archive/')))
        self.assertEqual(self.fresh().status, 'PAUSED')
        self.assert_allowed(client.post(self.url('reactivate/')))
        self.assertEqual(client.patch(self.url('knowledge/999999/'), {'text': 'x'}, format='json').status_code,
                         404)   # past the role check: the chunk just doesn't exist

    def test_knowledge_chunk_edit_is_admin_only(self):
        chunk = KnowledgeChunk.objects.create(business=self.business, text='Open 9-5',
                                              source_url='https://bakery.example/', embedding=[0.0] * 3)
        self.assert_refused(self.api(self.member).patch(self.url(f'knowledge/{chunk.pk}/'), {'text': 'Closed'},
                                                        format='json'))
        chunk.refresh_from_db()
        self.assertEqual(chunk.text, 'Open 9-5')

    def test_member_cannot_create_a_business(self):
        self.assert_refused(self.api(self.member).post('/api/receptionist/businesses/', {'name': 'Side shop'}))
        self.assertFalse(Business.objects.filter(name='Side shop').exists())
        # The owner reaches the plan check instead (no plan here: upgrade required).
        response = self.api(self.owner).post('/api/receptionist/businesses/', {'name': 'Side shop'})
        self.assertNotEqual(response.status_code, 403)

    def test_other_tenants_cannot_see_or_change_the_business(self):
        client = self.api(self.stranger)
        self.assertEqual(client.patch(self.url(), {'name': 'Mine now'}, format='json').status_code, 404)
        self.assertEqual(client.post(self.url('archive/')).status_code, 404)

    # team invitations (privilege escalation)
    def invite(self, user, role):
        return self.api(user).post(f'/api/auth/tenants/{self.tenant.pk}/team/invite/',
                                   {'email': f'{role.lower()}-{user.username}@example.com', 'role': role},
                                   format='json')

    def test_member_cannot_invite_anyone(self):
        for role in ('MEMBER', 'ADMIN', 'OWNER'):
            self.assert_refused(self.invite(self.member, role))
        self.assertFalse(TenantInvite.objects.filter(tenant=self.tenant).exists())

    def test_admin_can_invite_members_but_not_admins_or_owners(self):
        self.assert_allowed(self.invite(self.admin, 'MEMBER'))
        self.assert_refused(self.invite(self.admin, 'ADMIN'))
        self.assert_refused(self.invite(self.admin, 'OWNER'))

    def test_owner_can_invite_admins(self):
        self.assert_allowed(self.invite(self.owner, 'ADMIN'))

    def test_stranger_cannot_invite_into_another_tenant(self):
        self.assertEqual(self.invite(self.stranger, 'MEMBER').status_code, 404)

    # business-level AI settings (legacy DaleAI account configuration)
    def test_dale_configuration_is_admin_only_to_change(self):
        config, _ = DaleConfiguration.objects.get_or_create(tenant=self.tenant)
        before = config.enable_auto_replies
        url = f'/api/dale/config/{config.pk}/'
        member = self.api(self.member)
        self.assertEqual(member.get(url).status_code, 200)
        self.assert_refused(member.patch(url, {'enable_auto_replies': not before}, format='json'))
        self.assert_refused(member.post(url + 'toggle_feature/', {'feature': 'auto_replies'}, format='json'))
        self.assert_refused(member.delete(url))
        config.refresh_from_db()
        self.assertEqual(config.enable_auto_replies, before)
        self.assert_allowed(self.api(self.admin).patch(url, {'enable_auto_replies': not before}, format='json'))
        config.refresh_from_db()
        self.assertEqual(config.enable_auto_replies, not before)
        self.assertEqual(self.api(self.stranger).patch(url, {'enable_auto_replies': before},
                                                       format='json').status_code, 404)
        self.assertEqual(self.api(self.owner).post('/api/dale/config/', {}, format='json').status_code, 405)

    # members keep their everyday work
    def test_member_keeps_everyday_access(self):
        lead = CapturedLead.objects.create(business=self.business, conversation=self.conversation, name='Ann')
        client = self.api(self.member)
        self.assertEqual(client.get(self.url('leads/')).status_code, 200)
        self.assertEqual(client.patch(self.url(f'leads/{lead.pk}/'), {'status': 'CONTACTED'},
                                      format='json').status_code, 200)
        self.assertEqual(client.get(self.url('priority-queue/')).status_code, 200)
        self.assertEqual(client.get(self.url('workspace/')).status_code, 200)
        self.assertEqual(client.get('/api/receptionist/businesses/').status_code, 200)
        self.assertEqual(client.get(self.url('knowledge/jobs/')).status_code, 200)


# ── Task 2: notifications follow the same access as the REST APIs ─────────

class NotificationScopeTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('scale', location_count=3)
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        self.east = BusinessLocation.objects.create(business=self.business, name='East')
        self.kitchen = Department.objects.create(business=self.business, name='Kitchen')
        self.front = Department.objects.create(business=self.business, name='Front')
        self.bar = Department.objects.create(business=self.business, name='Bar')
        self.membership = TenantMembership.objects.get(tenant=self.tenant, user=self.member)
        self.c_north = ChatConversation.objects.create(business=self.business, business_location=self.north)
        self.c_south = ChatConversation.objects.create(business=self.business, business_location=self.south)
        self.c_east = ChatConversation.objects.create(business=self.business, business_location=self.east)
        self.c_kitchen = ChatConversation.objects.create(business=self.business, department=self.kitchen)
        self.c_front = ChatConversation.objects.create(business=self.business, department=self.front)
        self.c_bar = ChatConversation.objects.create(business=self.business, department=self.bar)
        self.devices = {}
        for user in (self.owner, self.admin, self.member):
            self.devices[user.pk] = PushSubscription.objects.create(
                business=self.business, user=user, endpoint=f'https://push.example/{user.username}',
                p256dh_key='k', auth_key='a')
        dispatch = patch('receptionist.push.dispatch_push', return_value=True)
        self.dispatch = dispatch.start()
        self.addCleanup(dispatch.stop)

    def restrict(self, locations=None, departments=None):
        acc, _ = MemberAccess.objects.get_or_create(membership=self.membership)
        acc.location_scope = 'ALL' if locations is None else 'SELECTED'
        acc.department_scope = 'ALL' if departments is None else 'SELECTED'
        acc.save()
        acc.locations.set(list(locations or ()))
        for dep in departments or ():
            DepartmentMembership.objects.get_or_create(department=dep, user=self.member)

    def priority_recipients(self, conversation):
        self.dispatch.reset_mock()
        tasks.send_priority_push_notification(self.business.pk, conversation.pk, 'HIGH', 'Customer message')
        return {call.args[0].user_id for call in self.dispatch.call_args_list}

    def team_delivered(self, user, conversation):
        return tasks.send_team_notification(self.business.pk, user.pk, 'Look at this',
                                            conversation.pk if conversation else None).get('delivered', 0)

    def rest_can_open(self, conversation):
        return self.api(self.member).get(self.url(f'conversations/{conversation.pk}/')).status_code == 200

    def member_gets(self, conversation):
        got = self.member.pk in self.priority_recipients(conversation)
        # Same answer as the REST API, the in-app team notification and the helper.
        self.assertEqual(got, self.rest_can_open(conversation), conversation)
        self.assertEqual(got, bool(self.team_delivered(self.member, conversation)), conversation)
        self.assertEqual(got, access.can_receive(self.member, self.fresh(), conversation))
        return got

    def test_full_access_member_receives_everything(self):
        for conversation in (self.c_north, self.c_south, self.c_kitchen, self.conversation):
            self.assertTrue(self.member_gets(conversation))

    def test_one_location(self):
        self.restrict(locations=[self.north])
        self.assertTrue(self.member_gets(self.c_north))
        self.assertFalse(self.member_gets(self.c_south))
        self.assertFalse(self.member_gets(self.c_east))
        self.assertTrue(self.member_gets(self.conversation))    # not placed anywhere: visible, as in the REST API

    def test_multiple_locations(self):
        self.restrict(locations=[self.north, self.east])
        self.assertTrue(self.member_gets(self.c_north))
        self.assertTrue(self.member_gets(self.c_east))
        self.assertFalse(self.member_gets(self.c_south))

    def test_one_department(self):
        self.restrict(departments=[self.kitchen])
        self.assertTrue(self.member_gets(self.c_kitchen))
        self.assertFalse(self.member_gets(self.c_front))
        self.assertFalse(self.member_gets(self.c_bar))

    def test_multiple_departments(self):
        self.restrict(departments=[self.kitchen, self.front])
        self.assertTrue(self.member_gets(self.c_kitchen))
        self.assertTrue(self.member_gets(self.c_front))
        self.assertFalse(self.member_gets(self.c_bar))

    def test_selected_scope_with_no_locations_receives_nothing_placed(self):
        self.restrict(locations=[])
        for conversation in (self.c_north, self.c_south, self.c_east):
            self.assertFalse(self.member_gets(conversation))

    def test_owner_and_admin_always_receive(self):
        self.restrict(locations=[self.north])
        recipients = self.priority_recipients(self.c_south)
        self.assertEqual(recipients, {self.owner.pk, self.admin.pk})

    def test_removed_member_receives_nothing(self):
        TenantMembership.objects.filter(pk=self.membership.pk).update(is_active=False)
        self.assertNotIn(self.member.pk, self.priority_recipients(self.conversation))
        self.assertEqual(self.team_delivered(self.member, self.conversation), 0)
        self.assertEqual(self.team_delivered(self.member, None), 0)

    def test_devices_without_a_known_person_or_from_another_tenant_get_nothing(self):
        PushSubscription.objects.create(business=self.business, user=None, endpoint='https://push.example/anon',
                                        p256dh_key='k', auth_key='a')
        PushSubscription.objects.create(business=self.business, user=self.stranger,
                                        endpoint='https://push.example/stranger', p256dh_key='k', auth_key='a')
        recipients = self.priority_recipients(self.conversation)
        self.assertEqual(recipients, {self.owner.pk, self.admin.pk, self.member.pk})
        self.assertEqual(self.team_delivered(self.stranger, self.conversation), 0)

    def test_conversation_from_another_business_is_never_sent(self):
        result = tasks.send_priority_push_notification(self.business.pk, self.other_conversation.pk, 'HIGH', 'x')
        self.assertEqual(result['delivered'], 0)
        self.assertEqual(self.team_delivered(self.owner, self.other_conversation), 0)
        self.dispatch.assert_not_called()

    def test_ai_cannot_notify_a_member_about_a_conversation_they_cannot_see(self):
        self.restrict(locations=[self.north])
        execution = engine.request(self.ai(self.c_south), 'notify_team_member',
                                   {'team_member': 'mo', 'message': 'Hot lead'}).execution
        done = engine.approve(execution, self.owner).execution
        self.assertEqual((done.status, done.error_code), ('FAILED', 'not_permitted'))
        execution = engine.request(self.ai(self.c_north), 'notify_team_member',
                                   {'team_member': 'mo', 'message': 'Hot lead'}).execution
        with self.captureOnCommitCallbacks(execute=True):
            done = engine.approve(execution, self.owner).execution
        self.assertEqual(done.status, 'COMPLETED')

    def test_department_notification_skips_members_outside_the_location(self):
        self.restrict(locations=[self.north])
        DepartmentMembership.objects.create(department=self.kitchen, user=self.member)
        l_south = CapturedLead.objects.create(business=self.business, conversation=self.c_south, name='S',
                                              business_location=self.south)
        l_north = CapturedLead.objects.create(business=self.business, conversation=self.c_north, name='N',
                                              business_location=self.north)
        client = self.api(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            response = client.patch(self.url(f'leads/{l_south.pk}/placement/'), {'department': self.kitchen.pk},
                                    format='json')
        self.assertEqual(response.json()['department_notified'], 0)
        with self.captureOnCommitCallbacks(execute=True):
            response = client.patch(self.url(f'leads/{l_north.pk}/placement/'), {'department': self.kitchen.pk},
                                    format='json')
        self.assertEqual(response.json()['department_notified'], 1)

    def test_tool_approval_goes_to_active_owners_and_admins_only(self):
        execution = engine.request(self.ai(), 'create_appointment_request', {'requested_time': 'Fri 3pm'}).execution
        self.dispatch.reset_mock()
        tasks.notify_tool_approval(execution.pk)
        self.assertEqual({c.args[0].user_id for c in self.dispatch.call_args_list}, {self.owner.pk, self.admin.pk})
        TenantMembership.objects.filter(tenant=self.tenant, user=self.admin).update(is_active=False)
        self.dispatch.reset_mock()
        tasks.notify_tool_approval(execution.pk)
        self.assertEqual({c.args[0].user_id for c in self.dispatch.call_args_list}, {self.owner.pk})


@override_settings(CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}})
class DashboardSocketTests(PlatformTestCase):
    """interaction.consumers.DashboardConsumer is not mounted today; if it ever
    is, it must refuse anyone who may not see account-wide outbound activity."""

    def connect(self, user):
        """Drives DashboardConsumer.connect() directly (channels.testing needs
        daphne, which this project does not install) and returns whether it
        accepted, the group it joined, and an event sent to this account."""
        from unittest.mock import AsyncMock

        from channels.layers import get_channel_layer
        from interaction.consumers import DashboardConsumer

        async def run():
            layer = get_channel_layer()
            consumer = DashboardConsumer()
            consumer.scope = {'type': 'websocket', 'user': user}
            consumer.channel_layer = layer
            consumer.channel_name = await layer.new_channel()
            consumer.accept, consumer.close = AsyncMock(), AsyncMock()
            await consumer.connect()
            accepted = consumer.accept.await_count == 1
            event = None
            if accepted:
                await layer.group_send(f'dashboard_{self.tenant.pk}', {
                    'type': 'send_realtime_update', 'update_type': 'message_sent', 'message': {'lead_id': 1}})
                try:
                    import asyncio
                    event = await asyncio.wait_for(layer.receive(consumer.channel_name), timeout=0.3)
                except Exception:   # nothing arrived
                    event = None
                await consumer.disconnect(1000)
            else:
                consumer.close.assert_awaited_once_with(code=4403)
            return accepted, consumer.dashboard_group_name, event

        # channels.db.database_sync_to_async calls close_old_connections()
        # around every query. Inside a TestCase transaction autocommit is off,
        # so Django treats the test's own connection as obsolete and closes it
        # mid-transaction; on PostgreSQL that leaves a dead handle that breaks
        # every later test (SQLite in-memory never really closes). Django's
        # test client disconnects the same hook for the same reason.
        with patch('channels.db.close_old_connections'):
            return async_to_sync(run)()

    def test_anonymous_member_and_stranger_are_refused_or_isolated(self):
        self.assertFalse(self.connect(AnonymousUser())[0])
        self.assertFalse(self.connect(self.member)[0])
        connected, group, event = self.connect(self.stranger)   # owner of another tenant: only their own group
        self.assertTrue(connected)
        self.assertEqual(group, f'dashboard_{self.other_tenant.pk}')
        self.assertIsNone(event)

    def test_owner_and_admin_receive_their_account_events(self):
        for user in (self.owner, self.admin):
            connected, group, event = self.connect(user)
            self.assertTrue(connected)
            self.assertEqual(group, f'dashboard_{self.tenant.pk}')
            self.assertEqual(event['update_type'], 'message_sent')


# ── Task 3: outbound switches are enforced on the server ──────────────────

class OutboundSwitchTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        # Outbound prospecting is a Scale feature.
        self.subscribe('scale')
        Subscription.objects.create(tenant=self.other_tenant, plan='scale', status='active')
        self.campaign = Campaign.objects.create(tenant=self.tenant, name='Spring', primary_channel='EMAIL')
        self.lead = Lead.objects.create(tenant=self.tenant, first_name='Pat', email='pat@example.com')
        sequence = self.campaign.sequences.get(variant='A')
        step = sequence.steps.filter(step_type='MESSAGE').first() or CampaignStep.objects.create(
            sequence=sequence, step_type='MESSAGE', order=1, channel='EMAIL', message_template='Hi')
        self.campaign_lead = CampaignLead.objects.create(
            campaign=self.campaign, lead=Lead.objects.create(tenant=self.tenant, email='due@example.com'),
            sequence=sequence, current_step=step, current_step_order=step.order, status='ACTIVE',
            next_scheduled_at=timezone.now() - timedelta(minutes=5))

    def switch_off(self, business=None, restricted=False):
        BusinessCapabilitySetting.objects.update_or_create(
            business=business or self.business, capability='outbound_prospecting',
            defaults={'enabled': restricted, 'restricted': restricted})

    def test_enabled_by_default_and_allowed(self):
        self.assertIsNone(entitlements.outbound_error(self.tenant))
        response = self.api(self.owner).post(f'/api/campaigns/{self.campaign.pk}/start/')
        self.assertEqual(response.status_code, 200, response.content)

    @patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
    def test_enabled_one_off_email_sends(self, send):
        response = self.api(self.member).post('/api/interactions/send_email/', {
            'lead_id': self.lead.pk, 'subject': 'Hi', 'html': '<p>Hi</p>'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        send.assert_called_once()

    @patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
    @patch('lead.services.EmailVerificationService.verify_email', return_value={'status': 'valid'})
    def test_disabled_refuses_every_outbound_operation(self, verify, send):
        self.switch_off()
        client = self.api(self.owner)
        for response in (
            client.post(f'/api/campaigns/{self.campaign.pk}/start/'),
            client.post(f'/api/campaigns/{self.campaign.pk}/add-leads/', {'lead_ids': [self.lead.pk]}, format='json'),
            client.post('/api/interactions/send_email/', {'lead_id': self.lead.pk, 'subject': 'Hi',
                                                          'html': '<p>Hi</p>'}, format='json'),
            client.post(f'/api/leads/{self.lead.pk}/verify_email/'),
        ):
            self.assertEqual(response.status_code, 403, response.content)
            self.assertEqual(response.json()['code'], 'outbound_disabled')
        send.assert_not_called()
        verify.assert_not_called()
        self.assertFalse(Interaction.objects.filter(lead__tenant=self.tenant).exists())
        self.assertEqual(Campaign.objects.get(pk=self.campaign.pk).status, 'DRAFT')

    def test_disabled_still_allows_reading_and_stopping(self):
        self.switch_off()
        client = self.api(self.owner)
        self.assertEqual(client.get('/api/campaigns/').status_code, 200)
        self.assertEqual(client.get('/api/leads/').status_code, 200)
        self.assertEqual(client.get(f'/api/campaigns/{self.campaign.pk}/leads/').status_code, 200)
        self.assertEqual(client.post(f'/api/campaigns/{self.campaign.pk}/pause/').status_code, 200)

    @patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
    def test_disabled_scheduled_sends_are_held_not_failed(self, send):
        self.switch_off()
        response = self.api(self.owner).post('/api/campaigns/process-due/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['processed'], 0)
        self.assertIn('switched off', response.json()['outbound_disabled'])
        self.assertEqual(campaign_tasks.process_due_campaign_leads(), [])      # the scheduler path too
        result = campaign_tasks.send_step_message(self.campaign_lead.pk)        # a task already queued
        self.assertTrue(result['skipped'])
        self.assertEqual(campaign_tasks.assign_lead_to_campaign(self.lead.pk, self.campaign.pk)['success'], False)
        send.assert_not_called()
        self.campaign_lead.refresh_from_db()
        self.assertEqual(self.campaign_lead.status, 'ACTIVE')                   # resumes when switched back on
        self.assertFalse(Interaction.objects.filter(lead__tenant=self.tenant).exists())

    def test_restricted_by_staff_is_refused(self):
        self.switch_off(restricted=True)
        self.assertIsNotNone(entitlements.outbound_error(self.tenant))

    def test_one_business_with_outbound_on_is_enough(self):
        self.switch_off()
        Business.objects.create(tenant=self.tenant, name='Second')
        self.assertIsNone(entitlements.outbound_error(self.tenant))
        self.assertEqual(self.api(self.owner).post(f'/api/campaigns/{self.campaign.pk}/start/').status_code, 200)

    def test_account_without_businesses_follows_the_plan(self):
        lone = Tenant.objects.create(name='Outbound only', owner=self.stranger, is_active=True)
        self.assertIn('not included', entitlements.outbound_error(lone))
        Subscription.objects.create(tenant=lone, plan='scale', status='active')
        self.assertIsNone(entitlements.outbound_error(Tenant.objects.get(pk=lone.pk)))

    def test_one_account_switching_off_does_not_affect_another(self):
        self.switch_off()
        other_campaign = Campaign.objects.create(tenant=self.other_tenant, name='Theirs', primary_channel='EMAIL')
        self.assertIsNone(entitlements.outbound_error(self.other_tenant))
        self.assertEqual(self.api(self.stranger).post(f'/api/campaigns/{other_campaign.pk}/start/').status_code,
                         200)
        self.assertEqual(self.api(self.stranger).post(f'/api/campaigns/{self.campaign.pk}/start/').status_code,
                         404)

    def test_unsupported_channels_stay_unsupported(self):
        self.assertEqual(campaign_tasks.UNSUPPORTED_CHANNELS, {'SMS', 'WHATSAPP', 'LINKEDIN', 'VOICE'})


# ── Task 4: AI conversation limits for unpaid accounts ────────────────────

class ConversationLimitTests(PlatformTestCase):

    def fill(self, n):
        for i in range(n):
            ChatConversation.objects.create(business=self.business)

    def limit(self):
        return entitlements.conversation_limit_error(self.fresh())

    def test_active_trial_unchanged(self):
        self.trial()
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 3):
            self.fill(1)       # + setUp's conversation = 2
            self.assertIsNone(self.limit())
            self.fill(1)
            self.assertIn('free trial', self.limit())

    def test_expired_trial_is_capped_at_the_trial_allowance(self):
        self.tenant.trial_ends_at = timezone.now() - timedelta(days=1)
        self.tenant.save(update_fields=['trial_ends_at'])
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 3):
            self.fill(1)
            self.assertIsNone(self.limit())
            self.fill(1)
            self.assertIn('no active plan', self.limit())

    def test_account_with_no_trial_date_and_no_subscription_cannot_bypass(self):
        self.assertIsNone(self.tenant.trial_ends_at)
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 2):
            self.fill(1)
            self.assertIsNotNone(self.limit())

    def test_old_conversations_still_count_without_a_plan(self):
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 2):
            self.fill(1)
            ChatConversation.objects.filter(business=self.business).update(
                created_at=timezone.now() - timedelta(days=90))
            self.assertIsNotNone(self.limit())    # no monthly reset for unpaid accounts

    def test_cancelled_subscription_falls_back_to_the_trial_allowance(self):
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='cancelled', location_count=1)
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 2):
            self.fill(1)
            self.assertIsNotNone(self.limit())

    def test_past_due_keeps_the_paid_plan_allowance(self):
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='past_due', location_count=1)
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 1):
            self.fill(3)
            self.assertIsNone(self.limit())
        with patch.object(pricing, 'ai_conversations_max_for', return_value=2):
            self.assertIn('plan', self.limit())

    def test_active_subscription_unchanged(self):
        self.subscribe('starter')
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 1):
            self.fill(3)
            self.assertIsNone(self.limit())
        with patch.object(pricing, 'ai_conversations_max_for', return_value=4):
            self.assertIn('Starter', self.limit())
        ChatConversation.objects.update(created_at=timezone.now() - timedelta(days=40))
        with patch.object(pricing, 'ai_conversations_max_for', return_value=4):
            self.assertIsNone(self.limit())    # rolling 30 days, as before

    def test_workspace_reports_the_enforced_allowance(self):
        summary = entitlements.limits_summary(self.fresh())['ai_conversations']
        self.assertEqual((summary['max'], summary['period']), (pricing.TRIAL_MAX_CONVERSATIONS, 'without a plan'))
        self.subscribe('starter')
        summary = entitlements.limits_summary(self.fresh())['ai_conversations']
        self.assertEqual(summary['max'], pricing.ai_conversations_max_for('starter'))

    @patch('receptionist.chatbot._call_groq', return_value='Happy to help!')
    @patch('receptionist.services.query_business_knowledge', return_value=[])
    def test_chat_endpoint_enforces_it_without_cutting_off_existing_chats(self, kb, groq):
        Business.objects.filter(pk=self.business.pk).update(status='LIVE')
        self.tenant.trial_ends_at = timezone.now() - timedelta(days=1)
        self.tenant.save(update_fields=['trial_ends_at'])
        ChatConversation.objects.create(business=self.business, persona=self.persona, visitor_id='regular')
        anon = APIClient()
        with patch.object(pricing, 'TRIAL_MAX_CONVERSATIONS', 2):
            blocked = anon.post(self.url('chat/'), {'message': 'hello', 'visitor_id': 'newcomer'})
            self.assertEqual(blocked.status_code, 403, blocked.content)
            reply = anon.post(self.url('chat/'), {'message': 'still there?', 'visitor_id': 'regular'})
            self.assertNotEqual(reply.status_code, 403)


# ── Task 5: location deactivation never changes billing by itself ─────────

@patch('accounts.billing.update_subscription_price')
class LocationBillingTests(PlatformTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('scale', location_count=3)
        self.north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        self.south = BusinessLocation.objects.create(business=self.business, name='South')
        self.east = BusinessLocation.objects.create(business=self.business, name='East')

    def sub(self):
        return Subscription.objects.get(tenant=self.tenant)

    def test_deactivating_keeps_the_billed_count_and_says_so(self, stripe_update):
        response = self.api(self.owner).patch(self.url(f'locations/{self.east.pk}/'), {'status': 'INACTIVE'},
                                              format='json')
        self.assertEqual(response.status_code, 200, response.content)
        billing = response.json()['billing']
        self.assertEqual((billing['billed_locations'], billing['active_locations']), (3, 2))
        self.assertIn('contact support', billing['note'])
        self.assertEqual(self.sub().location_count, 3)
        stripe_update.assert_not_called()

    def test_reactivating_within_the_paid_count_costs_nothing(self, stripe_update):
        client = self.api(self.owner)
        client.patch(self.url(f'locations/{self.east.pk}/'), {'status': 'INACTIVE'}, format='json')
        response = client.patch(self.url(f'locations/{self.east.pk}/'), {'status': 'ACTIVE'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['billing']['note'], '')
        stripe_update.assert_not_called()

    def test_confirmed_add_below_the_billed_count_never_lowers_billing(self, stripe_update):
        Subscription.objects.filter(tenant=self.tenant).update(location_count=5)
        self.api(self.owner).patch(self.url(f'locations/{self.east.pk}/'), {'status': 'INACTIVE'}, format='json')
        response = self.api(self.owner).post(self.url('locations/'), {'name': 'West', 'confirm_price_change': True},
                                             format='json')
        self.assertEqual(response.status_code, 201, response.content)
        stripe_update.assert_not_called()       # before 6.1 this pushed 3 locations to Stripe: an instant credit
        self.assertEqual(self.sub().location_count, 5)

    def test_going_above_the_billed_count_still_needs_confirmation_and_raises_billing(self, stripe_update):
        client = self.api(self.owner)
        quote = client.post(self.url('locations/'), {'name': 'West'}, format='json')
        self.assertEqual(quote.status_code, 409)
        stripe_update.assert_not_called()
        confirmed = client.post(self.url('locations/'), {'name': 'West', 'confirm_price_change': True}, format='json')
        self.assertEqual(confirmed.status_code, 201, confirmed.content)
        stripe_update.assert_called_once()
        self.assertEqual(stripe_update.call_args.args[2], 4)

    def test_members_cannot_change_location_status(self, stripe_update):
        response = self.api(self.member).patch(self.url(f'locations/{self.east.pk}/'), {'status': 'INACTIVE'},
                                               format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(BusinessLocation.objects.get(pk=self.east.pk).status, 'ACTIVE')
