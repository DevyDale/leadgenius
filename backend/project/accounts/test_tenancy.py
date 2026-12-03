"""
Direct unit coverage for accounts.tenancy.accessible_tenants - the single
canonical "which tenants can this user touch" check every tenant-scoped
API (receptionist, lead, campaign, interaction, daleai, outbound webhooks)
is expected to use instead of keeping its own (previously inconsistent,
sometimes owner-only) copy.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Tenant, TenantMembership
from .tenancy import accessible_tenants

User = get_user_model()


class AccessibleTenantsTestCase(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='tenancy-owner', password='pw')
        self.tenant = Tenant.objects.create(name='Tenancy Co', owner=self.owner, is_active=True)

    def test_owner_can_access_their_own_tenant(self):
        self.assertIn(self.tenant, accessible_tenants(self.owner))

    def test_active_member_can_access_the_tenant(self):
        member = User.objects.create_user(username='tenancy-member', password='pw')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
        self.assertIn(self.tenant, accessible_tenants(member))

    def test_inactive_member_cannot_access_the_tenant(self):
        member = User.objects.create_user(username='tenancy-inactive-member', password='pw')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
        self.assertNotIn(self.tenant, accessible_tenants(member))

    def test_unrelated_user_cannot_access_the_tenant(self):
        stranger = User.objects.create_user(username='tenancy-stranger', password='pw')
        self.assertNotIn(self.tenant, accessible_tenants(stranger))
        self.assertEqual(accessible_tenants(stranger).count(), 0)

    def test_a_user_who_owns_one_tenant_and_belongs_to_another_sees_both(self):
        member = User.objects.create_user(username='tenancy-multi', password='pw')
        their_own_tenant = Tenant.objects.create(name='Multi Co', owner=member, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
        result = accessible_tenants(member)
        self.assertIn(their_own_tenant, result)
        self.assertIn(self.tenant, result)
        self.assertEqual(result.count(), 2)

    def test_anonymous_user_gets_no_tenants(self):
        from django.contrib.auth.models import AnonymousUser
        result = accessible_tenants(AnonymousUser())
        self.assertEqual(result.count(), 0)

    def test_none_user_gets_no_tenants(self):
        self.assertEqual(accessible_tenants(None).count(), 0)
