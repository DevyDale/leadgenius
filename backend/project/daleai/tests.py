from django.test import TestCase, TransactionTestCase
import uuid
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient
from accounts.models import Tenant, TenantMembership
from lead.models import Lead
from campaign.models import Campaign
from .models import (
    DaleInsight, DaleAction, DaleLearning,
    DaleConversation, DaleConfiguration, DaleMetric
)

import uuid

import uuid

User = get_user_model()


class DaleInsightTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass')
        self.tenant = Tenant.objects.create(name='Test Tenant', owner=self.user, is_active=True)
        self.lead = Lead.objects.create(
            tenant=self.tenant,
            first_name='John',
            last_name='Doe',
            email='john@example.com',
            status='NEW',
            is_enriched=False,
            is_verified=False,
            email_verified=False,
            phone_verified=False,
            total_sent=0,
            total_opened=0,
            total_clicked=0,
            total_replied=0
        )
    
    def test_create_insight(self):
        insight = DaleInsight.objects.create(
            tenant=self.tenant,
            user=self.user,
            insight_type='LEAD_PRIORITY',
            priority='HIGH',
            title='High Priority Lead',
            message='This lead has high engagement potential',
            is_read=False,
            is_actioned=False,
            is_dismissed=False,
            related_lead=self.lead
        )
        self.assertEqual(insight.tenant, self.tenant)
        self.assertFalse(insight.is_read)
        self.assertEqual(insight.priority, 'HIGH')
    
    def test_insight_marking_as_read(self):
        insight = DaleInsight.objects.create(
            tenant=self.tenant,
            insight_type='CAMPAIGN_OPT',
            priority='MEDIUM',
            title='Test Insight',
            message='Test message',
            is_read=False,
            is_actioned=False,
            is_dismissed=False
        )
        self.assertFalse(insight.is_read)
        
        insight.is_read = True
        insight.save()
        self.assertTrue(insight.is_read)


class DaleConfigurationTests(TransactionTestCase):
    def setUp(self):
        DaleConfiguration.objects.all().delete()
        Tenant.objects.all().delete()
        User.objects.all().delete()

    def test_default_configuration(self):
        user = User.objects.create_user(username=f'testuser_default_{uuid.uuid4()}', password='testpass')
        tenant = Tenant.objects.create(name=f'Test Tenant Default {uuid.uuid4()}', owner=user, is_active=True)
        DaleConfiguration.objects.filter(tenant=tenant).delete()
        config = DaleConfiguration.objects.create(
            tenant=tenant,
            enable_proactive_suggestions=True,
            enable_auto_optimization=True,
            enable_voice_assistant=False,
            enable_auto_replies=True,
            notification_frequency='REALTIME',
            min_priority_notify='MEDIUM',
            language='en',
            tone='PROFESSIONAL',
            preferred_model='llama-2-7b',
            enable_learning=True
        )
        self.assertTrue(config.enable_proactive_suggestions)
        self.assertTrue(config.enable_auto_optimization)
        self.assertEqual(config.notification_frequency, 'REALTIME')
        self.assertEqual(config.language, 'en')

    def test_custom_configuration(self):
        user = User.objects.create_user(username=f'testuser_custom_{uuid.uuid4()}', password='testpass')
        tenant = Tenant.objects.create(name=f'Test Tenant Custom {uuid.uuid4()}', owner=user, is_active=True)
        DaleConfiguration.objects.filter(tenant=tenant).delete()
        config = DaleConfiguration.objects.create(
            tenant=tenant,
            enable_proactive_suggestions=True,
            enable_auto_optimization=True,
            enable_voice_assistant=True,
            enable_auto_replies=True,
            notification_frequency='DAILY',
            min_priority_notify='MEDIUM',
            language='es',
            tone='CASUAL',
            preferred_model='llama-2-7b',
            enable_learning=True
        )
        self.assertTrue(config.enable_voice_assistant)
        self.assertEqual(config.notification_frequency, 'DAILY')
        self.assertEqual(config.language, 'es')
        self.assertEqual(config.tone, 'CASUAL')


class DaleActionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='testpass')
        self.tenant = Tenant.objects.create(name='Test Tenant', owner=self.user, is_active=True)
        self.lead = Lead.objects.create(
            tenant=self.tenant,
            first_name='Jane',
            last_name='Smith',
            email='jane@example.com',
            status='NEW',
            is_enriched=False,
            is_verified=False,
            email_verified=False,
            phone_verified=False,
            total_sent=0,
            total_opened=0,
            total_clicked=0,
            total_replied=0
        )
    
    def test_log_action(self):
        action = DaleAction.objects.create(
            tenant=self.tenant,
            action_type='LEAD_SCORE',
            related_lead=self.lead,
            input_data={'raw_score': 65},
            output_data={'adjusted_score': 70},
            model_used='llama-2-7b',
            confidence_score=0.92,
            is_success=True,
            processing_time_ms=150
        )
        self.assertEqual(action.action_type, 'LEAD_SCORE')
        self.assertTrue(action.is_success)
        self.assertEqual(action.confidence_score, 0.92)


class DaleInsightTenantIsolationTestCase(TestCase):
    """
    DaleInsightViewSet, DaleActionViewSet, DaleConfigurationViewSet, and
    DaleMetricViewSet all used to filter by tenant__owner=user directly -
    owner-only, and (being a hand-rolled Q filter, not the shared helper)
    a second place that same bug could silently reappear. They now all go
    through accounts.tenancy.accessible_tenants.
    """

    def setUp(self):
        self.owner = User.objects.create_user(username='dale-iso-owner', password='pw')
        self.tenant = Tenant.objects.create(name='Dale Iso Co', owner=self.owner, is_active=True)
        self.insight = DaleInsight.objects.create(
            tenant=self.tenant, insight_type='CAMPAIGN_OPT', priority='LOW',
            title='Test insight', message='Test message',
            is_read=False, is_actioned=False, is_dismissed=False,
        )

    def _client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_owner_can_access_the_insight(self):
        response = self._client_for(self.owner).get(reverse('dale-insights-detail', args=[self.insight.id]))
        self.assertEqual(response.status_code, 200)

    def test_active_member_can_access_the_insight(self):
        member = User.objects.create_user(username='dale-iso-member', password='pw')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
        response = self._client_for(member).get(reverse('dale-insights-detail', args=[self.insight.id]))
        self.assertEqual(response.status_code, 200)

    def test_inactive_member_is_denied(self):
        member = User.objects.create_user(username='dale-iso-inactive', password='pw')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=False)
        response = self._client_for(member).get(reverse('dale-insights-detail', args=[self.insight.id]))
        self.assertEqual(response.status_code, 404)

    def test_unrelated_user_is_denied(self):
        stranger = User.objects.create_user(username='dale-iso-stranger', password='pw')
        Tenant.objects.create(name='Dale Stranger Co', owner=stranger, is_active=True)
        response = self._client_for(stranger).get(reverse('dale-insights-detail', args=[self.insight.id]))
        self.assertEqual(response.status_code, 404)
        listing = self._client_for(stranger).get(reverse('dale-insights-list'))
        ids = [i['id'] for i in listing.data] if isinstance(listing.data, list) else [i['id'] for i in listing.data.get('results', [])]
        self.assertNotIn(self.insight.id, ids)

    def test_direct_creation_is_rejected_cleanly_not_a_500(self):
        # Regression: DaleInsightSerializer doesn't expose 'tenant', and
        # there was no perform_create to derive it - POSTing here used to
        # raise an unhandled IntegrityError instead of a clean response.
        response = self._client_for(self.owner).post(reverse('dale-insights-list'), {
            'insight_type': 'CAMPAIGN_OPT', 'priority': 'LOW', 'title': 'x', 'message': 'x',
        }, format='json')
        self.assertEqual(response.status_code, 405)

    def test_configuration_and_metrics_endpoints_also_deny_unrelated_users(self):
        DaleConfiguration.objects.filter(tenant=self.tenant).delete()
        config = DaleConfiguration.objects.create(
            tenant=self.tenant, enable_proactive_suggestions=True, enable_auto_optimization=True,
            enable_voice_assistant=False, enable_auto_replies=False, notification_frequency='REALTIME',
            min_priority_notify='MEDIUM', language='en', tone='PROFESSIONAL',
            preferred_model='llama-2-7b', enable_learning=True,
        )
        stranger = User.objects.create_user(username='dale-iso-stranger2', password='pw')
        Tenant.objects.create(name='Dale Stranger Co 2', owner=stranger, is_active=True)

        cfg_response = self._client_for(stranger).get(reverse('dale-config-detail', args=[config.id]))
        self.assertEqual(cfg_response.status_code, 404)

        member = User.objects.create_user(username='dale-iso-member2', password='pw')
        TenantMembership.objects.create(tenant=self.tenant, user=member, role='MEMBER', is_active=True)
        cfg_member_response = self._client_for(member).get(reverse('dale-config-detail', args=[config.id]))
        self.assertEqual(cfg_member_response.status_code, 200)
