from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Subscription, Tenant, TenantMembership, User
from lead.models import Lead
from .models import Interaction, MeetingBooking
from .outbound_webhook_models import OutboundWebhook


class MeetingBookingTestCase(TestCase):
    """
    Meetings are internal-only scheduling (no Google Calendar OAuth client
    configured in this environment - see MeetingBookingViewSet's
    docstring). Regression coverage for a real bug found live: the
    serializer originally required host_email/calendar_provider/
    calendar_event_id/calendar_link, which perform_create fills in - but
    since those aren't read_only, is_valid() rejected the request before
    perform_create ever ran.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='meeting-owner', password='pw')
        self.tenant = Tenant.objects.create(name='Meeting Co', is_active=True, owner=self.owner)
        self.owner.tenants.add(self.tenant)
        self.client.force_authenticate(self.owner)
        self.lead = Lead.objects.create(tenant=self.tenant, first_name='Jamie', last_name='Lee', email='jamie@example.com')

    def _book(self, **overrides):
        payload = {
            'lead': self.lead.id, 'title': 'Intro call', 'meeting_datetime': '2026-10-15T14:00',
            'duration_minutes': 30, 'attendee_email': self.lead.email, 'attendee_name': 'Jamie Lee',
        }
        payload.update(overrides)
        return self.client.post(reverse('meeting-list'), payload, format='json')

    def test_booking_a_meeting_auto_fills_the_internal_calendar_fields(self):
        response = self._book()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['status'], 'SCHEDULED')
        self.assertEqual(response.data['host_email'], self.owner.email)
        self.assertEqual(response.data['calendar_provider'], 'GOOGLE')
        self.assertTrue(response.data['calendar_event_id'].startswith('internal-'))
        self.assertTrue(MeetingBooking.objects.filter(lead=self.lead, title='Intro call').exists())

    def test_a_client_cannot_override_the_internal_calendar_fields(self):
        response = self._book(calendar_event_id='fake-id', host_email='attacker@example.com', calendar_provider='OUTLOOK')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotEqual(response.data['calendar_event_id'], 'fake-id')
        self.assertEqual(response.data['host_email'], self.owner.email)
        self.assertEqual(response.data['calendar_provider'], 'GOOGLE')

    def test_cannot_book_a_meeting_for_a_lead_outside_your_tenant(self):
        other_owner = User.objects.create_user(username='other-meeting-owner', password='pw')
        other_tenant = Tenant.objects.create(name='Other Meeting Co', is_active=True, owner=other_owner)
        other_lead = Lead.objects.create(tenant=other_tenant, first_name='Not', last_name='Mine', email='notmine@example.com')
        response = self._book(lead=other_lead.id, attendee_email=other_lead.email)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(MeetingBooking.objects.filter(lead=other_lead).exists())

    def test_meetings_are_scoped_to_the_authenticated_tenant(self):
        self._book()
        other_owner = User.objects.create_user(username='listing-owner', password='pw')
        other_tenant = Tenant.objects.create(name='Listing Co', is_active=True, owner=other_owner)
        self.client.force_authenticate(other_owner)
        response = self.client.get(reverse('meeting-list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 0)
        self.assertEqual(response.data['results'], [])

    def test_cancelling_a_meeting_updates_its_status(self):
        created = self._book()
        meeting_id = created.data['id']
        response = self.client.patch(reverse('meeting-detail', args=[meeting_id]), {'status': 'CANCELLED'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(MeetingBooking.objects.get(pk=meeting_id).status, 'CANCELLED')


class InboundEmailWebhookTestCase(TestCase):
    """
    This is a public, unauthenticated endpoint (no signature verification
    from the email provider is configured) - the only thing standing
    between "anyone on the internet" and "attach a message to a lead's
    conversation history" is requiring an exact, resolvable
    to_email -> tenant_id -> lead match. It used to fall back to a
    cross-tenant, email-only lookup whenever to_email didn't resolve,
    which let anyone who knew a lead's email address (any tenant's) inject
    a fabricated inbound reply into that lead's history - complete with AI
    sentiment analysis and a suggested auto-reply - regardless of which
    tenant actually owned that lead.
    """

    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='inbound-owner', password='pw')
        self.tenant = Tenant.objects.create(name='Inbound Co', is_active=True, owner=self.owner)
        self.lead = Lead.objects.create(tenant=self.tenant, first_name='Robin', email='robin@example.com')

    def test_inbound_email_with_a_resolvable_tenant_creates_an_interaction(self):
        response = self.client.post(reverse('inbound_email_webhook'), {
            'from_email': 'robin@example.com', 'to_email': f'leads+{self.tenant.id}@leadgenius.app',
            'body': 'Sounds great, let'"'"'s talk!', 'subject': 'Re: following up', 'channel': 'EMAIL',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        interaction = Interaction.objects.get(lead=self.lead, direction='INBOUND')
        self.assertEqual(interaction.message_text, "Sounds great, let's talk!")

    def test_inbound_email_from_an_unknown_sender_is_rejected(self):
        response = self.client.post(reverse('inbound_email_webhook'), {
            'from_email': 'stranger@example.com', 'to_email': f'leads+{self.tenant.id}@leadgenius.app',
            'body': 'Hello?', 'channel': 'EMAIL',
        }, format='json')
        self.assertEqual(response.status_code, 404)

    def test_missing_to_email_is_rejected_rather_than_guessing_the_tenant(self):
        response = self.client.post(reverse('inbound_email_webhook'), {
            'from_email': 'robin@example.com', 'body': 'Hi!', 'channel': 'EMAIL',
        }, format='json')
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Interaction.objects.filter(lead=self.lead).exists())

    def test_a_real_leads_email_cannot_be_used_to_inject_a_message_into_another_tenant(self):
        """The exact attack from the audit: attacker knows a real lead's
        email address (any tenant's) and POSTs directly to this public
        endpoint, supplying an unrelated or wrong-tenant to_email, hoping
        the lookup falls back to matching by email alone across tenants."""
        other_owner = User.objects.create_user(username='other-inbound-owner', password='pw')
        other_tenant = Tenant.objects.create(name='Other Inbound Co', is_active=True, owner=other_owner)

        # No to_email at all.
        r1 = self.client.post(reverse('inbound_email_webhook'), {
            'from_email': 'robin@example.com', 'body': 'fabricated reply', 'channel': 'EMAIL',
        }, format='json')
        self.assertEqual(r1.status_code, 404)

        # to_email resolves to a DIFFERENT (real) tenant than the lead's own.
        r2 = self.client.post(reverse('inbound_email_webhook'), {
            'from_email': 'robin@example.com', 'to_email': f'leads+{other_tenant.id}@leadgenius.app',
            'body': 'fabricated reply', 'channel': 'EMAIL',
        }, format='json')
        self.assertEqual(r2.status_code, 404)

        self.assertFalse(Interaction.objects.filter(lead=self.lead).exists())


class InteractionSendEmailTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='interaction-owner', password='pw')
        self.tenant = Tenant.objects.create(name='Interaction Co', is_active=True, owner=self.owner)
        Subscription.objects.create(tenant=self.tenant, plan='scale', status='active')  # outbound is a Scale feature
        self.owner.tenants.add(self.tenant)
        self.client.force_authenticate(self.owner)
        self.lead = Lead.objects.create(tenant=self.tenant, first_name='Sam', email='sam@example.com')

    @patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
    def test_send_email_logs_a_successful_interaction(self, mock_send):
        response = self.client.post(reverse('interaction-send-email'), {
            'lead_id': self.lead.id, 'subject': 'Hi', 'html': '<p>Hello there</p>',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(Interaction.objects.filter(lead=self.lead, is_success=True).exists())

    @patch('interaction.services.KlaviyoEmailService.send_email', return_value=False)
    def test_send_email_logs_a_failed_interaction(self, mock_send):
        response = self.client.post(reverse('interaction-send-email'), {
            'lead_id': self.lead.id, 'subject': 'Hi', 'html': '<p>Hello there</p>',
        }, format='json')
        self.assertEqual(response.status_code, 500)
        self.assertTrue(Interaction.objects.filter(lead=self.lead, is_success=False).exists())

    def test_cannot_send_to_a_lead_outside_your_tenant(self):
        other_owner = User.objects.create_user(username='other-interaction-owner', password='pw')
        other_tenant = Tenant.objects.create(name='Other Interaction Co', is_active=True, owner=other_owner)
        other_lead = Lead.objects.create(tenant=other_tenant, first_name='Not', email='notmine2@example.com')
        response = self.client.post(reverse('interaction-send-email'), {
            'lead_id': other_lead.id, 'subject': 'Hi', 'html': '<p>Hello</p>',
        }, format='json')
        self.assertEqual(response.status_code, 404)


class OutboundWebhookTenantIsolationTestCase(TestCase):
    """
    Regression coverage for the audit's C1 finding: OutboundWebhookSerializer
    used to expose 'tenant' as a writable field with no perform_create
    override forcing it, so any authenticated user could register a webhook
    against an arbitrary tenant id and silently receive that tenant's real
    lead_reply/campaign_sent/interaction_created events (fired by
    interaction/signals.py on every real Interaction). This reproduces the
    exact live two-account attack from the audit against every verb.
    """

    def setUp(self):
        self.client = APIClient()
        self.victim_owner = User.objects.create_user(username='webhook-victim', password='pw')
        self.victim_tenant = Tenant.objects.create(name='Victim Co', is_active=True, owner=self.victim_owner)
        self.attacker_owner = User.objects.create_user(username='webhook-attacker', password='pw')
        self.attacker_tenant = Tenant.objects.create(name='Attacker Co', is_active=True, owner=self.attacker_owner)

        self.victim_client = APIClient()
        self.victim_client.force_authenticate(self.victim_owner)
        self.attacker_client = APIClient()
        self.attacker_client.force_authenticate(self.attacker_owner)

        self.victim_webhook = OutboundWebhook.objects.create(
            tenant=self.victim_tenant, url='https://victim.example.com/hook',
            event='interaction_created', is_active=True, secret='victim-secret',
        )

    # --- POST: creation can't be pointed at another tenant ---

    def test_create_ignores_a_client_supplied_tenant_and_uses_the_callers_own(self):
        response = self.attacker_client.post(reverse('outbound_webhook-list'), {
            'tenant': self.victim_tenant.id, 'url': 'https://attacker.example.com/collect',
            'event': 'interaction_created', 'is_active': True, 'secret': 'sneaky',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['tenant'], self.attacker_tenant.id)
        created = OutboundWebhook.objects.get(url='https://attacker.example.com/collect')
        self.assertEqual(created.tenant_id, self.attacker_tenant.id)
        self.assertNotEqual(created.tenant_id, self.victim_tenant.id)

    # --- GET: list and retrieve are tenant-scoped ---

    def test_list_never_includes_another_tenants_webhooks(self):
        response = self.attacker_client.get(reverse('outbound_webhook-list'))
        self.assertEqual(response.status_code, 200)
        ids = [w['id'] for w in response.data['results']] if isinstance(response.data, dict) else [w['id'] for w in response.data]
        self.assertNotIn(self.victim_webhook.id, ids)

    def test_retrieve_another_tenants_webhook_by_id_404s(self):
        response = self.attacker_client.get(reverse('outbound_webhook-detail', args=[self.victim_webhook.id]))
        self.assertEqual(response.status_code, 404)

    # --- PATCH / PUT: can't modify another tenant's webhook by guessing its id ---

    def test_patch_another_tenants_webhook_404s_and_leaves_it_unchanged(self):
        response = self.attacker_client.patch(
            reverse('outbound_webhook-detail', args=[self.victim_webhook.id]),
            {'url': 'https://attacker.example.com/hijacked'}, format='json',
        )
        self.assertEqual(response.status_code, 404)
        self.victim_webhook.refresh_from_db()
        self.assertEqual(self.victim_webhook.url, 'https://victim.example.com/hook')

    def test_put_another_tenants_webhook_404s_and_leaves_it_unchanged(self):
        response = self.attacker_client.put(
            reverse('outbound_webhook-detail', args=[self.victim_webhook.id]),
            {'url': 'https://attacker.example.com/hijacked', 'event': 'lead_reply', 'is_active': True},
            format='json',
        )
        self.assertEqual(response.status_code, 404)
        self.victim_webhook.refresh_from_db()
        self.assertEqual(self.victim_webhook.url, 'https://victim.example.com/hook')

    def test_patch_cannot_reassign_own_webhook_to_another_tenant(self):
        own_webhook = OutboundWebhook.objects.create(
            tenant=self.attacker_tenant, url='https://attacker.example.com/own',
            event='interaction_created', is_active=True,
        )
        response = self.attacker_client.patch(
            reverse('outbound_webhook-detail', args=[own_webhook.id]),
            {'tenant': self.victim_tenant.id}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        own_webhook.refresh_from_db()
        self.assertEqual(own_webhook.tenant_id, self.attacker_tenant.id)

    # --- DELETE: can't delete another tenant's webhook by guessing its id ---

    def test_delete_another_tenants_webhook_404s_and_it_still_exists(self):
        response = self.attacker_client.delete(reverse('outbound_webhook-detail', args=[self.victim_webhook.id]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(OutboundWebhook.objects.filter(pk=self.victim_webhook.id).exists())

    # --- Sanity: the legitimate owner can still fully manage their own webhook ---

    def test_owner_can_fully_manage_their_own_webhook(self):
        create = self.victim_client.post(reverse('outbound_webhook-list'), {
            'url': 'https://victim.example.com/second', 'event': 'lead_reply', 'is_active': True,
        }, format='json')
        self.assertEqual(create.status_code, 201, create.data)
        webhook_id = create.data['id']

        retrieve = self.victim_client.get(reverse('outbound_webhook-detail', args=[webhook_id]))
        self.assertEqual(retrieve.status_code, 200)

        patch = self.victim_client.patch(reverse('outbound_webhook-detail', args=[webhook_id]), {'is_active': False}, format='json')
        self.assertEqual(patch.status_code, 200)
        self.assertFalse(OutboundWebhook.objects.get(pk=webhook_id).is_active)

        delete = self.victim_client.delete(reverse('outbound_webhook-detail', args=[webhook_id]))
        self.assertEqual(delete.status_code, 204)
        self.assertFalse(OutboundWebhook.objects.filter(pk=webhook_id).exists())

    # --- Team membership: active members can manage tenant webhooks, inactive/unrelated cannot ---

    def test_active_team_member_can_access_the_tenants_webhooks(self):
        member = User.objects.create_user(username='webhook-member', password='pw')
        TenantMembership.objects.create(tenant=self.victim_tenant, user=member, role='MEMBER', is_active=True)
        member_client = APIClient()
        member_client.force_authenticate(member)

        response = member_client.get(reverse('outbound_webhook-detail', args=[self.victim_webhook.id]))
        self.assertEqual(response.status_code, 200)

    def test_inactive_team_member_is_denied(self):
        member = User.objects.create_user(username='webhook-inactive-member', password='pw')
        TenantMembership.objects.create(tenant=self.victim_tenant, user=member, role='MEMBER', is_active=False)
        member_client = APIClient()
        member_client.force_authenticate(member)

        response = member_client.get(reverse('outbound_webhook-detail', args=[self.victim_webhook.id]))
        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_request_is_denied(self):
        anon = APIClient()
        response = anon.get(reverse('outbound_webhook-detail', args=[self.victim_webhook.id]))
        self.assertIn(response.status_code, (401, 403))
