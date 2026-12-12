
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status
from .models import Campaign
from accounts.models import Subscription, Tenant, User
from interaction.models import Interaction

class CampaignModelTest(TestCase):
	def setUp(self):
		self.owner = User.objects.create_user(username="owner3", password="pass")
		self.tenant = Tenant.objects.create(name="TestTenant", is_active=True, owner=self.owner)
		self.campaign = Campaign.objects.create(
			tenant=self.tenant,
			name="Test Campaign",
			description="Desc",
			primary_channel="EMAIL",
			status="DRAFT",
			daily_limit=10,
			time_zone="UTC",
			send_window_start="09:00",
			send_window_end="18:00",
			enable_ab_test=False,
			total_leads=0,
			total_sent=0,
			total_delivered=0,
			total_opened=0,
			total_clicked=0,
			total_replied=0,
			total_bounced=0,
			total_unsubscribed=0,
			total_meetings_booked=0
		)

	def test_campaign_str(self):
		self.assertIn("Test Campaign", str(self.campaign))

class CampaignAPITest(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.owner = User.objects.create_user(username="owner4", password="pass")
		self.tenant = Tenant.objects.create(name="TestTenant", is_active=True, owner=self.owner)
		self.user = User.objects.create_user(username="testuser", password="testpass")
		self.user.tenants.add(self.tenant)
		self.user.save()
		self.client.force_authenticate(user=self.user)
		self.campaign = Campaign.objects.create(
			tenant=self.tenant,
			name="Test Campaign",
			description="Desc",
			primary_channel="EMAIL",
			status="DRAFT",
			daily_limit=10,
			time_zone="UTC",
			send_window_start="09:00",
			send_window_end="18:00",
			enable_ab_test=False,
			total_leads=0,
			total_sent=0,
			total_delivered=0,
			total_opened=0,
			total_clicked=0,
			total_replied=0,
			total_bounced=0,
			total_unsubscribed=0,
			total_meetings_booked=0
		)

	def test_list_campaigns(self):
		url = reverse('campaign-list')
		response = self.client.get(url)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertTrue(any(c['name'] == 'Test Campaign' for c in response.data['results'] if 'name' in c))

	def test_create_response_includes_id_so_the_frontend_can_open_it_immediately(self):
		# Regression: CampaignCreateSerializer originally had no 'id' field,
		# so the create response's id was undefined and the frontend's
		# "open the new campaign right after creating it" flow 404'd on
		# GET /api/campaigns/undefined/.
		url = reverse('campaign-list')
		response = self.client.post(url, {'name': 'Brand New Campaign', 'primary_channel': 'EMAIL', 'daily_limit': 50}, format='json')
		self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
		self.assertIn('id', response.data)
		self.assertIsNotNone(response.data['id'])
		follow_up = self.client.get(reverse('campaign-detail', args=[response.data['id']]))
		self.assertEqual(follow_up.status_code, 200)


from unittest.mock import patch

from lead.models import Lead
from .models import CampaignLead, CampaignSequence


class CampaignSequenceBuilderTestCase(TestCase):
	"""set_sequence: the whole-step-list save behind the sequence builder UI."""

	def setUp(self):
		self.client = APIClient()
		self.owner = User.objects.create_user(username='seq-owner', password='pw')
		self.tenant = Tenant.objects.create(name='Sequence Co', is_active=True, owner=self.owner)
		Subscription.objects.create(tenant=self.tenant, plan='scale', status='active')  # outbound is a Scale feature
		self.owner.tenants.add(self.tenant)
		self.client.force_authenticate(self.owner)
		self.campaign = Campaign.objects.create(tenant=self.tenant, name='Welcome Series', primary_channel='EMAIL')

	def test_saving_a_valid_step_list_creates_the_sequence_and_steps(self):
		url = reverse('campaign-set-sequence', args=[self.campaign.id])
		response = self.client.put(url, {
			'steps': [
				{'step_type': 'MESSAGE', 'subject': 'Hi {{first_name}}', 'message_template': 'Welcome!'},
				{'step_type': 'DELAY', 'delay_days': 2},
				{'step_type': 'MESSAGE', 'subject': 'Following up', 'message_template': 'Just checking in.'},
			],
		}, format='json')
		self.assertEqual(response.status_code, 200, response.data)
		sequence = CampaignSequence.objects.get(campaign=self.campaign, variant='A')
		self.assertTrue(sequence.is_default)
		steps = list(sequence.steps.order_by('order'))
		self.assertEqual(len(steps), 3)
		self.assertEqual(steps[0].step_type, 'MESSAGE')
		self.assertEqual(steps[1].delay_days, 2)

	def test_saving_again_replaces_the_previous_steps_rather_than_appending(self):
		url = reverse('campaign-set-sequence', args=[self.campaign.id])
		self.client.put(url, {'steps': [{'step_type': 'MESSAGE', 'message_template': 'v1'}]}, format='json')
		self.client.put(url, {'steps': [{'step_type': 'MESSAGE', 'message_template': 'v2'}, {'step_type': 'DELAY', 'delay_hours': 6}]}, format='json')
		sequence = CampaignSequence.objects.get(campaign=self.campaign, variant='A')
		self.assertEqual(sequence.steps.count(), 2)
		self.assertEqual(sequence.steps.order_by('order').first().message_template, 'v2')

	def test_a_message_step_without_a_template_is_rejected(self):
		# campaign.signals.initialize_campaign already seeded a default
		# sequence+step when self.campaign was created - a rejected save
		# must leave that untouched, not just "no sequence at all".
		original_step_text = self.campaign.sequences.get(variant='A').steps.first().message_template
		url = reverse('campaign-set-sequence', args=[self.campaign.id])
		response = self.client.put(url, {'steps': [{'step_type': 'MESSAGE'}]}, format='json')
		self.assertEqual(response.status_code, 400)
		sequence = CampaignSequence.objects.get(campaign=self.campaign, variant='A')
		self.assertEqual(sequence.steps.first().message_template, original_step_text)

	def test_starting_a_campaign_uses_its_default_sequence_if_never_customized(self):
		# Every campaign gets a default sequence+step at creation time (see
		# campaign.signals.initialize_campaign) - starting one never needs
		# to be blocked for "no sequence yet".
		url = reverse('campaign-start', args=[self.campaign.id])
		response = self.client.post(url)
		self.assertEqual(response.status_code, 200, response.data)
		self.campaign.refresh_from_db()
		self.assertEqual(self.campaign.status, 'ACTIVE')
		self.assertIsNotNone(self.campaign.started_at)


class CampaignSendPipelineTestCase(TestCase):
	"""
	The real send/advance engine (campaign.tasks.send_step_message) with
	every external provider mocked - Klaviyo/NeverBounce/Hunter/Groq calls
	never actually hit the network in tests.
	"""

	def setUp(self):
		self.client = APIClient()
		self.owner = User.objects.create_user(username='send-owner', password='pw')
		self.tenant = Tenant.objects.create(name='Send Co', is_active=True, owner=self.owner)
		Subscription.objects.create(tenant=self.tenant, plan='scale', status='active')  # outbound is a Scale feature
		self.owner.tenants.add(self.tenant)
		self.client.force_authenticate(self.owner)
		self.campaign = Campaign.objects.create(tenant=self.tenant, name='Outreach', primary_channel='EMAIL', daily_limit=100)
		self.client.put(reverse('campaign-set-sequence', args=[self.campaign.id]), {
			'steps': [
				{'step_type': 'MESSAGE', 'subject': 'Hello', 'message_template': 'Hi {{first_name}}'},
				{'step_type': 'DELAY', 'delay_days': 3},
				{'step_type': 'MESSAGE', 'subject': 'Follow up', 'message_template': 'Following up'},
			],
		}, format='json')
		self.lead = Lead.objects.create(tenant=self.tenant, first_name='Jordan', email='jordan@example.com')

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hello Jordan', 'Hi Jordan, welcome!'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': True, 'result': 'valid'})
	def test_add_leads_sends_the_first_step_and_schedules_the_next(self, mock_verify, mock_ai, mock_send):
		response = self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data['added'], 1)
		mock_send.assert_called_once()

		campaign_lead = CampaignLead.objects.get(campaign=self.campaign, lead=self.lead)
		self.assertEqual(campaign_lead.status, 'ACTIVE')
		self.assertEqual(campaign_lead.total_sent, 1)
		self.assertIsNotNone(campaign_lead.next_scheduled_at)
		# Landed on the second MESSAGE step (past the DELAY), scheduled ~3 days out.
		self.assertEqual(campaign_lead.current_step.step_type, 'MESSAGE')
		self.assertGreater(campaign_lead.next_scheduled_at, timezone.now() + timedelta(days=2))

		self.campaign.refresh_from_db()
		self.assertEqual(self.campaign.total_sent, 1)
		self.assertTrue(Interaction.objects.filter(lead=self.lead, is_success=True).exists())

		# Regression (H1): Lead.total_sent used to be incremented twice per
		# successful send - once explicitly in send_step_message, and again
		# by interaction.signals.update_lead_engagement (a post_save on the
		# Interaction that same call creates). Exactly one real send here
		# must mean exactly one increment.
		self.lead.refresh_from_db()
		self.assertEqual(self.lead.total_sent, 1)
		self.assertIsNotNone(self.lead.last_contacted)

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hi', 'Hi there'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': True, 'result': 'valid'})
	def test_completing_the_last_step_marks_the_campaign_lead_completed(self, mock_verify, mock_ai, mock_send):
		self.client.put(reverse('campaign-set-sequence', args=[self.campaign.id]), {
			'steps': [{'step_type': 'MESSAGE', 'message_template': 'Only step'}],
		}, format='json')
		self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		campaign_lead = CampaignLead.objects.get(campaign=self.campaign, lead=self.lead)
		self.assertEqual(campaign_lead.status, 'COMPLETED')
		self.assertIsNotNone(campaign_lead.completed_at)
		self.assertIsNone(campaign_lead.next_scheduled_at)

	def test_an_unsupported_channel_fails_cleanly_instead_of_pretending_to_send(self):
		sms_campaign = Campaign.objects.create(tenant=self.tenant, name='SMS blast', primary_channel='SMS', daily_limit=100)
		self.client.put(reverse('campaign-set-sequence', args=[sms_campaign.id]), {
			'steps': [{'step_type': 'MESSAGE', 'message_template': 'Hey'}],
		}, format='json')
		response = self.client.post(reverse('campaign-add-leads', args=[sms_campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		self.assertEqual(response.data['added'], 0)
		campaign_lead = CampaignLead.objects.get(campaign=sms_campaign, lead=self.lead)
		self.assertEqual(campaign_lead.status, 'FAILED')
		interaction = Interaction.objects.get(lead=self.lead, campaign=sms_campaign)
		self.assertFalse(interaction.is_success)
		self.assertIn("isn't connected", interaction.message_text.lower())

	def test_a_lead_already_on_the_dnc_list_is_never_added_or_sent_to(self):
		from lead.models import DoNotContact
		DoNotContact.objects.create(email=self.lead.email, reason='UNSUBSCRIBE', tenant=self.tenant)
		with patch('interaction.services.KlaviyoEmailService.send_email') as mock_send:
			response = self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		self.assertEqual(response.data['added'], 0)
		mock_send.assert_not_called()
		self.assertFalse(CampaignLead.objects.filter(campaign=self.campaign, lead=self.lead).exists())

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hi', 'Hi there'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': True, 'result': 'valid'})
	def test_a_lead_added_to_dnc_after_joining_a_campaign_is_unsubscribed_on_its_next_due_send(self, mock_verify, mock_ai, mock_send):
		from lead.models import DoNotContact
		self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		DoNotContact.objects.create(email=self.lead.email, reason='UNSUBSCRIBE', tenant=self.tenant)
		campaign_lead = CampaignLead.objects.get(campaign=self.campaign, lead=self.lead)
		CampaignLead.objects.filter(pk=campaign_lead.pk).update(next_scheduled_at=timezone.now() - timedelta(minutes=1))

		mock_send.reset_mock()
		response = self.client.post(reverse('campaign-process-due'))
		self.assertEqual(response.data['processed'], 1)
		mock_send.assert_not_called()
		campaign_lead.refresh_from_db()
		self.assertEqual(campaign_lead.status, 'UNSUBSCRIBED')

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hi', 'Hi there'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': False, 'result': 'invalid'})
	def test_an_unverifiable_email_is_not_sent_to(self, mock_verify, mock_ai, mock_send):
		response = self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		self.assertEqual(response.data['added'], 0)
		mock_send.assert_not_called()

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hi', 'Hi there'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': True, 'result': 'valid'})
	def test_the_daily_limit_reschedules_instead_of_sending(self, mock_verify, mock_ai, mock_send):
		self.campaign.daily_limit = 0
		self.campaign.save(update_fields=['daily_limit'])
		response = self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		self.assertEqual(response.data['added'], 0)
		mock_send.assert_not_called()
		campaign_lead = CampaignLead.objects.get(campaign=self.campaign, lead=self.lead)
		self.assertEqual(campaign_lead.status, 'ACTIVE')
		self.assertGreater(campaign_lead.next_scheduled_at, timezone.now())

	@patch('interaction.services.KlaviyoEmailService.send_email', return_value=True)
	@patch('interaction.services.AIMessageGenerator.generate_personalized_message', return_value=('Hi', 'Hi there'))
	@patch('lead.services.EmailVerificationService.verify_email', return_value={'valid': True, 'result': 'valid'})
	def test_process_due_sends_a_campaign_lead_whose_time_has_come(self, mock_verify, mock_ai, mock_send):
		self.client.put(reverse('campaign-set-sequence', args=[self.campaign.id]), {
			'steps': [{'step_type': 'MESSAGE', 'message_template': 'Step A'}, {'step_type': 'DELAY', 'delay_hours': 1}, {'step_type': 'MESSAGE', 'message_template': 'Step B'}],
		}, format='json')
		self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [self.lead.id]}, format='json')
		campaign_lead = CampaignLead.objects.get(campaign=self.campaign, lead=self.lead)
		# Force it "due" - the DELAY step would otherwise schedule it ~1h out.
		CampaignLead.objects.filter(pk=campaign_lead.pk).update(next_scheduled_at=timezone.now() - timedelta(minutes=1))

		response = self.client.post(reverse('campaign-process-due'))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data['processed'], 1)
		self.assertEqual(mock_send.call_count, 2)  # once from add-leads, once from process-due
		campaign_lead.refresh_from_db()
		self.assertEqual(campaign_lead.status, 'COMPLETED')

	def test_add_leads_is_scoped_to_the_authenticated_tenant(self):
		other_owner = User.objects.create_user(username='other-owner', password='pw')
		other_tenant = Tenant.objects.create(name='Other Co', is_active=True, owner=other_owner)
		other_lead = Lead.objects.create(tenant=other_tenant, first_name='Not Mine', email='notmine@example.com')
		response = self.client.post(reverse('campaign-add-leads', args=[self.campaign.id]), {'lead_ids': [other_lead.id]}, format='json')
		self.assertEqual(response.data['added'], 0)
		self.assertFalse(CampaignLead.objects.filter(lead=other_lead).exists())


class CampaignTenantIsolationTestCase(TestCase):
	"""
	CampaignViewSet (via LeadGeniusBaseViewSet) now scopes through
	accounts.tenancy.accessible_tenants (owner or active member).
	"""

	def setUp(self):
		from accounts.models import TenantMembership
		self.TenantMembership = TenantMembership
		self.owner = User.objects.create_user(username='campaign-iso-owner', password='pw')
		self.tenant = Tenant.objects.create(name='Campaign Iso Co', is_active=True, owner=self.owner)
		Subscription.objects.create(tenant=self.tenant, plan='scale', status='active')  # outbound is a Scale feature
		self.campaign = Campaign.objects.create(tenant=self.tenant, name='Iso Campaign', primary_channel='EMAIL')

	def _client_for(self, user):
		client = APIClient()
		client.force_authenticate(user)
		return client

	def test_owner_can_access_the_campaign(self):
		response = self._client_for(self.owner).get(reverse('campaign-detail', args=[self.campaign.id]))
		self.assertEqual(response.status_code, 200)

	def test_active_member_can_access_the_campaign(self):
		member = User.objects.create_user(username='campaign-iso-member', password='pw')
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
		response = self._client_for(member).get(reverse('campaign-detail', args=[self.campaign.id]))
		self.assertEqual(response.status_code, 200)
		# Custom actions (get_object()-based) are covered by the same fix.
		start = self._client_for(member).post(reverse('campaign-start', args=[self.campaign.id]))
		self.assertEqual(start.status_code, 200, start.data)

	def test_inactive_member_with_no_other_tenant_is_denied_at_the_permission_layer(self):
		member = User.objects.create_user(username='campaign-iso-inactive', password='pw')
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
		response = self._client_for(member).get(reverse('campaign-detail', args=[self.campaign.id]))
		self.assertEqual(response.status_code, 403)

	def test_inactive_member_with_another_tenant_is_denied_by_queryset_scoping(self):
		member = User.objects.create_user(username='campaign-iso-inactive2', password='pw')
		Tenant.objects.create(name="Inactive Campaign Member's Own Co", is_active=True, owner=member)
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
		response = self._client_for(member).get(reverse('campaign-detail', args=[self.campaign.id]))
		self.assertEqual(response.status_code, 404)

	def test_unrelated_user_is_denied(self):
		stranger = User.objects.create_user(username='campaign-iso-stranger', password='pw')
		Tenant.objects.create(name='Campaign Stranger Co', is_active=True, owner=stranger)
		response = self._client_for(stranger).get(reverse('campaign-detail', args=[self.campaign.id]))
		self.assertEqual(response.status_code, 404)
		# Guessing the id on a custom action is denied the same way.
		pause = self._client_for(stranger).post(reverse('campaign-pause', args=[self.campaign.id]))
		self.assertEqual(pause.status_code, 404)
