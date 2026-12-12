
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status
from .models import Lead
from accounts.models import Subscription, Tenant, User

class LeadModelTest(TestCase):
	def setUp(self):
		self.owner = User.objects.create_user(username="owner1", password="pass")
		self.tenant = Tenant.objects.create(name="TestTenant", is_active=True, owner=self.owner)
		self.lead = Lead.objects.create(
			tenant=self.tenant,
			first_name="Test",
			last_name="Lead",
			email="test@example.com",
			is_enriched=False,
			is_verified=False,
			email_verified=False,
			phone_verified=False,
			score=50,
			intent_score=50,
			status="NEW",
			total_sent=0,
			total_opened=0,
			total_clicked=0,
			total_replied=0
		)

	def test_lead_str(self):
		self.assertIn("Test Lead", str(self.lead))

class LeadAPITest(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.owner = User.objects.create_user(username="owner2", password="pass")
		self.tenant = Tenant.objects.create(name="TestTenant", is_active=True, owner=self.owner)
		Subscription.objects.create(tenant=self.tenant, plan='scale', status='active')  # email verification is outbound, is a Scale feature
		self.user = User.objects.create_user(username="testuser", password="testpass")
		self.user.tenants.add(self.tenant)
		self.user.save()
		self.client.force_authenticate(user=self.user)
		self.lead = Lead.objects.create(
			tenant=self.tenant,
			first_name="Test",
			last_name="Lead",
			email="test@example.com",
			is_enriched=False,
			is_verified=False,
			email_verified=False,
			phone_verified=False,
			score=50,
			intent_score=50,
			status="NEW",
			total_sent=0,
			total_opened=0,
			total_clicked=0,
			total_replied=0
		)

	def test_list_leads(self):
		url = reverse('lead-list')
		response = self.client.get(url)
		self.assertEqual(response.status_code, status.HTTP_200_OK)
		self.assertTrue(any(l['email'] == 'test@example.com' for l in response.data['results'] if 'email' in l))

	def test_creating_a_lead_with_an_email_already_used_by_this_tenant_is_a_clean_400_not_a_500(self):
		# Regression: Lead's unique_together = ('tenant', 'email') isn't
		# visible to DRF's auto-validator (LeadSerializer never exposes
		# 'tenant' as a field - it's set server-side), so this used to hit
		# the database directly as an unhandled IntegrityError.
		url = reverse('lead-list')
		response = self.client.post(url, {'first_name': 'Duplicate', 'email': 'test@example.com'}, format='json')
		self.assertEqual(response.status_code, 400, response.data)
		self.assertIn('email', response.data)
		self.assertEqual(Lead.objects.filter(tenant=self.tenant, email='test@example.com').count(), 1)

	def test_verify_email_action(self):
		url = reverse('lead-verify-email', args=[self.lead.id])
		response = self.client.post(url)
		self.assertIn(response.status_code, [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST])


class LeadTenantIsolationTestCase(TestCase):
	"""
	LeadGeniusBaseViewSet now scopes through accounts.tenancy.accessible_tenants
	(owner or active member) instead of `user.tenants` (owned tenants only,
	which silently hid every Lead from an invited team member).
	"""

	def setUp(self):
		from accounts.models import TenantMembership
		self.TenantMembership = TenantMembership
		self.owner = User.objects.create_user(username="isolation-owner", password="pass")
		self.tenant = Tenant.objects.create(name="Isolation Co", is_active=True, owner=self.owner)
		self.lead = Lead.objects.create(
			tenant=self.tenant, first_name="Iso", last_name="Lead", email="iso@example.com",
			is_enriched=False, is_verified=False, email_verified=False, phone_verified=False,
			score=10, intent_score=10, status="NEW",
			total_sent=0, total_opened=0, total_clicked=0, total_replied=0,
		)

	def _client_for(self, user):
		client = APIClient()
		client.force_authenticate(user)
		return client

	def test_owner_can_access_the_lead(self):
		response = self._client_for(self.owner).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 200)

	def test_active_member_can_access_the_lead(self):
		member = User.objects.create_user(username="isolation-member", password="pass")
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
		response = self._client_for(member).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 200)

	def test_inactive_member_with_no_other_tenant_is_denied_at_the_permission_layer(self):
		# Zero accessible tenants at all -> IsTenantUser denies before the
		# request ever reaches queryset scoping.
		member = User.objects.create_user(username="isolation-inactive", password="pass")
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
		response = self._client_for(member).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 403)

	def test_inactive_member_with_another_tenant_is_denied_by_queryset_scoping(self):
		# Has *a* accessible tenant (so passes IsTenantUser) but the
		# inactive membership must not grant access to this lead specifically.
		member = User.objects.create_user(username="isolation-inactive2", password="pass")
		Tenant.objects.create(name="Inactive Member's Own Co", is_active=True, owner=member)
		self.TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
		response = self._client_for(member).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 404)

	def test_unrelated_user_with_no_tenant_is_denied_at_the_permission_layer(self):
		stranger = User.objects.create_user(username="isolation-stranger", password="pass")
		response = self._client_for(stranger).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 403)

	def test_unrelated_user_cannot_list_the_lead_by_guessing_ids(self):
		# A stranger has their own tenant (so IsTenantUser's has_permission
		# passes) but no relation to the victim's tenant at all.
		stranger = User.objects.create_user(username="isolation-stranger2", password="pass")
		Tenant.objects.create(name="Stranger Co", is_active=True, owner=stranger)
		response = self._client_for(stranger).get(reverse('lead-detail', args=[self.lead.id]))
		self.assertEqual(response.status_code, 404)
		listing = self._client_for(stranger).get(reverse('lead-list'))
		ids = [l['id'] for l in listing.data['results']]
		self.assertNotIn(self.lead.id, ids)
