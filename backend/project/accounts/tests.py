
import time

from django.test import TestCase
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model
from .models import UserTOTP

User = get_user_model()


class _FakeStripeObject(dict):
    """Minimal stand-in for a real Stripe SDK object, which (unlike a plain
    dict) supports both subscription['id'] and subscription.id access."""
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key)


class AccountWorkflowTestCase(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.user = User.objects.create_user(username='testuser', password='testpass', email='test@example.com')
		self.client.force_authenticate(user=self.user)

	def test_2fa_setup_and_verify(self):
		# Setup 2FA
		response = self.client.post('/api/auth/2fa/setup/')
		self.assertEqual(response.status_code, 200)
		secret = response.data['secret']
		uri = response.data['uri']
		self.assertTrue(secret)
		self.assertTrue(uri)

		# Generate valid TOTP token
		import pyotp
		token = pyotp.TOTP(secret).now()
		# Verify 2FA
		response = self.client.post('/api/auth/2fa/verify/', {'token': token})
		self.assertEqual(response.status_code, 200)
		self.assertIn('detail', response.data)

	def test_2fa_disable(self):
		# Setup 2FA
		response = self.client.post('/api/auth/2fa/setup/')
		secret = response.data['secret']
		import pyotp
		token = pyotp.TOTP(secret).now()
		self.client.post('/api/auth/2fa/verify/', {'token': token})
		# Disable 2FA
		response = self.client.post('/api/auth/2fa/disable/')
		self.assertEqual(response.status_code, 200)
		self.assertIn('detail', response.data)

	def test_list_sessions(self):
		response = self.client.get('/api/auth/sessions/')
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.data, list)

	def test_revoke_session(self):
		# Create a session for the user
		from django.contrib.sessions.models import Session
		session = self.client.session
		session['_auth_user_id'] = str(self.user.id)
		session['user_agent'] = 'test-agent'
		session['ip'] = '127.0.0.1'
		session.save()
		key = session.session_key
		response = self.client.post('/api/auth/sessions/revoke/', {'session_key': key})
		self.assertEqual(response.status_code, 200)
		self.assertIn('detail', response.data)

	def test_integration_crud(self):
		# Create integration in an owned workspace.
		from .models import Tenant
		Tenant.objects.create(owner=self.user, name='Integration workspace', is_active=True)
		data = {'name': 'Test Integration', 'config': {'api_key': '123'}, 'enabled': True}
		response = self.client.post('/api/auth/integrations/', data, format='json')
		self.assertEqual(response.status_code, 201)
		integration_id = response.data['id']
		# List integrations
		response = self.client.get('/api/auth/integrations/')
		self.assertEqual(response.status_code, 200)
		self.assertTrue(any(i['id'] == integration_id for i in response.data.get('results', response.data)))
		# Update integration
		response = self.client.patch(f'/api/auth/integrations/{integration_id}/', {'enabled': False}, format='json')
		self.assertEqual(response.status_code, 200)
		# Delete integration
		response = self.client.delete(f'/api/auth/integrations/{integration_id}/')
		self.assertEqual(response.status_code, 204)

	def test_account_deletion_request_and_confirm(self):
		# Request account deletion
		response = self.client.post('/api/auth/account/delete/request/')
		self.assertEqual(response.status_code, 200)
		# Confirm account deletion
		response = self.client.post('/api/auth/account/delete/confirm/')
		self.assertEqual(response.status_code, 200)

from django.test import TestCase
from rest_framework.test import APIClient
from django.contrib.auth import get_user_model
from .models import UserTOTP

User = get_user_model()

class TwoFATestCase(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.user = User.objects.create_user(username='testuser', password='testpass', email='test@example.com')
		self.client.force_authenticate(user=self.user)

	def test_2fa_setup_and_verify(self):
		# Setup 2FA
		response = self.client.post('/api/auth/2fa/setup/')
		self.assertEqual(response.status_code, 200)
		secret = response.data['secret']
		uri = response.data['uri']
		self.assertTrue(secret)
		self.assertTrue(uri)

		# Generate valid TOTP token
		import pyotp
		token = pyotp.TOTP(secret).now()
		# Verify 2FA
		response = self.client.post('/api/auth/2fa/verify/', {'token': token})
		self.assertEqual(response.status_code, 200)
		self.assertIn('detail', response.data)

	def test_2fa_disable(self):
		# Setup 2FA
		response = self.client.post('/api/auth/2fa/setup/')
		secret = response.data['secret']
		import pyotp
		token = pyotp.TOTP(secret).now()
		self.client.post('/api/auth/2fa/verify/', {'token': token})
		# Disable 2FA
		response = self.client.post('/api/auth/2fa/disable/')
		self.assertEqual(response.status_code, 200)
		self.assertIn('detail', response.data)


class TermsAcceptanceTestCase(TestCase):
	"""
	terms.html's own "How These Documents Are Used at Signup" section: a
	single required checkbox at registration, with a timestamped record of
	which version each user agreed to.
	"""

	def setUp(self):
		self.client = APIClient()

	def _payload(self, **overrides):
		payload = {
			'username': 'termsuser',
			'email': 'termsuser@example.com',
			'password': 'StrongPass123',
			'tenant_name': "Terms User Co",
			'terms_accepted': True,
		}
		payload.update(overrides)
		return payload

	def test_registration_requires_terms_accepted_field(self):
		payload = self._payload()
		del payload['terms_accepted']
		response = self.client.post('/api/auth/register/', payload)
		self.assertEqual(response.status_code, 400)
		self.assertFalse(User.objects.filter(username='termsuser').exists())

	def test_registration_rejects_unchecked_terms(self):
		response = self.client.post('/api/auth/register/', self._payload(terms_accepted=False))
		self.assertEqual(response.status_code, 400)
		self.assertFalse(User.objects.filter(username='termsuser').exists())

	def test_registration_with_accepted_terms_records_acceptance(self):
		from .models import TermsAcceptance, CURRENT_TERMS_VERSION

		response = self.client.post('/api/auth/register/', self._payload())
		self.assertEqual(response.status_code, 201, response.data)

		user = User.objects.get(username='termsuser')
		acceptance = TermsAcceptance.objects.get(user=user)
		self.assertEqual(acceptance.version, CURRENT_TERMS_VERSION)
		self.assertIsNotNone(acceptance.accepted_at)

	def test_registration_sends_a_verification_email_and_starts_unverified(self):
		from django.core import mail
		from .models import EmailVerification

		response = self.client.post('/api/auth/register/', self._payload())
		self.assertEqual(response.status_code, 201, response.data)
		user = User.objects.get(username='termsuser')

		verification = EmailVerification.objects.get(user=user)
		self.assertFalse(verification.is_verified)
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn(verification.token, mail.outbox[0].body)
		self.assertEqual(mail.outbox[0].to, [user.email])


class EmailVerificationTestCase(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.user = User.objects.create_user(username='verifyuser', email='verifyuser@example.com', password='pw12345678')

	def test_status_defaults_to_unverified_without_a_verification_row(self):
		# A user created directly (bypassing registration) has no
		# EmailVerification row at all - status should degrade gracefully
		# to "unverified", not error.
		self.client.force_authenticate(self.user)
		response = self.client.get('/api/auth/email/status/')
		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.data['verified'])

	def test_resend_creates_a_token_and_sends_an_email_then_rate_limits(self):
		from django.core import mail
		self.client.force_authenticate(self.user)

		first = self.client.post('/api/auth/email/resend-verification/')
		self.assertEqual(first.status_code, 200, first.data)
		self.assertEqual(len(mail.outbox), 1)

		second = self.client.post('/api/auth/email/resend-verification/')
		self.assertEqual(second.status_code, 429)
		self.assertEqual(len(mail.outbox), 1)

	def test_verify_with_valid_token_marks_verified(self):
		from .models import EmailVerification
		verification = EmailVerification.objects.create(user=self.user, token='a-real-token')

		response = self.client.post('/api/auth/email/verify/', {'token': 'a-real-token'})
		self.assertEqual(response.status_code, 200, response.data)
		verification.refresh_from_db()
		self.assertTrue(verification.is_verified)

		self.client.force_authenticate(self.user)
		status_response = self.client.get('/api/auth/email/status/')
		self.assertTrue(status_response.data['verified'])

	def test_verify_with_bad_token_is_rejected(self):
		response = self.client.post('/api/auth/email/verify/', {'token': 'not-a-real-token'})
		self.assertEqual(response.status_code, 400)

	def test_resend_is_a_no_op_once_already_verified(self):
		from django.core import mail
		from django.utils import timezone
		from .models import EmailVerification
		EmailVerification.objects.create(user=self.user, token='already-verified-token', verified_at=timezone.now())

		self.client.force_authenticate(self.user)
		response = self.client.post('/api/auth/email/resend-verification/')
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(mail.outbox), 0)


class PasswordResetTestCase(TestCase):
	def setUp(self):
		self.client = APIClient()
		self.user = User.objects.create_user(username='forgetful', email='forgetful@example.com', password='OldPassword123')

	def test_request_for_existing_email_sends_a_reset_link(self):
		from django.core import mail
		from .models import PasswordResetToken

		response = self.client.post('/api/auth/password/reset/request/', {'email': 'forgetful@example.com'})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(mail.outbox), 1)
		token = PasswordResetToken.objects.get(user=self.user)
		self.assertIn(token.token, mail.outbox[0].body)

	def test_request_for_unknown_email_gives_the_same_response_without_sending_anything(self):
		from django.core import mail

		response = self.client.post('/api/auth/password/reset/request/', {'email': 'nobody-here@example.com'})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.data['detail'], 'If an account exists for that email, a password reset link has been sent.')
		self.assertEqual(len(mail.outbox), 0)

	def test_confirm_with_valid_token_changes_password_and_logs_out_every_device(self):
		from .models import PasswordResetToken
		from .models import DeviceToken
		from rest_framework.authtoken.models import Token

		DeviceToken.objects.create(user=self.user, key='some-device-key')
		# create_user() already auto-creates a Token via a post_save signal.
		Token.objects.get_or_create(user=self.user)
		reset_token = PasswordResetToken.objects.create(user=self.user, token='reset-me-token')

		response = self.client.post('/api/auth/password/reset/confirm/', {
			'token': 'reset-me-token', 'new_password': 'BrandNewPassword456',
		})
		self.assertEqual(response.status_code, 200, response.data)

		self.user.refresh_from_db()
		self.assertTrue(self.user.check_password('BrandNewPassword456'))
		reset_token.refresh_from_db()
		self.assertIsNotNone(reset_token.used_at)
		self.assertFalse(DeviceToken.objects.filter(user=self.user).exists())
		self.assertFalse(Token.objects.filter(user=self.user).exists())

	def test_confirm_rejects_an_already_used_token(self):
		from django.utils import timezone
		from .models import PasswordResetToken
		reset_token = PasswordResetToken.objects.create(user=self.user, token='one-time-token', used_at=timezone.now())

		response = self.client.post('/api/auth/password/reset/confirm/', {
			'token': 'one-time-token', 'new_password': 'BrandNewPassword456',
		})
		self.assertEqual(response.status_code, 400)
		self.user.refresh_from_db()
		self.assertTrue(self.user.check_password('OldPassword123'))

	def test_confirm_rejects_an_expired_token(self):
		from datetime import timedelta
		from django.utils import timezone
		from .models import PasswordResetToken
		reset_token = PasswordResetToken.objects.create(user=self.user, token='stale-token')
		PasswordResetToken.objects.filter(pk=reset_token.pk).update(created_at=timezone.now() - timedelta(hours=2))

		response = self.client.post('/api/auth/password/reset/confirm/', {
			'token': 'stale-token', 'new_password': 'BrandNewPassword456',
		})
		self.assertEqual(response.status_code, 400)

	def test_confirm_enforces_password_strength_rules(self):
		from .models import PasswordResetToken
		PasswordResetToken.objects.create(user=self.user, token='weak-pw-token')

		response = self.client.post('/api/auth/password/reset/confirm/', {
			'token': 'weak-pw-token', 'new_password': '123',
		})
		self.assertEqual(response.status_code, 400)


from unittest.mock import patch
from django.test import override_settings


class SocialAuthTestCase(TestCase):
	"""
	Google/Apple buttons on auth1.html post a provider-signed identity token
	to these endpoints. Token *verification* (signature/issuer/audience) is
	mocked here since it talks to Google's/Apple's live JWKS - what these
	tests cover is the find-or-create-user/tenant + token-issuing logic that
	runs once a token is trusted.
	"""

	def setUp(self):
		self.client = APIClient()

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='')
	def test_google_login_rejected_when_not_configured(self):
		response = self.client.post('/api/auth/google/', {'credential': 'whatever'})
		self.assertEqual(response.status_code, 400)
		self.assertIn('not configured', response.data['error'])

	def test_google_missing_credential_rejected(self):
		response = self.client.post('/api/auth/google/', {})
		self.assertEqual(response.status_code, 400)

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='test-client-id')
	@patch('accounts.views.verify_google_id_token')
	def test_google_new_user_requires_terms_accepted(self, mock_verify):
		mock_verify.return_value = {'email': 'new.google.user@example.com', 'name': 'New User', 'provider_id': 'g-1'}
		response = self.client.post('/api/auth/google/', {'credential': 'signed-token'})
		self.assertEqual(response.status_code, 400)
		self.assertFalse(User.objects.filter(email='new.google.user@example.com').exists())

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='test-client-id')
	@patch('accounts.views.verify_google_id_token')
	def test_google_new_user_creates_user_tenant_and_token(self, mock_verify):
		from .models import Tenant, TermsAcceptance

		mock_verify.return_value = {'email': 'new.google.user@example.com', 'name': 'New User', 'provider_id': 'g-1'}
		response = self.client.post('/api/auth/google/', {'credential': 'signed-token', 'terms_accepted': True})
		self.assertEqual(response.status_code, 200, response.data)
		self.assertIn('token', response.data)

		user = User.objects.get(email='new.google.user@example.com')
		self.assertTrue(Tenant.objects.filter(owner=user).exists())
		self.assertTrue(TermsAcceptance.objects.filter(user=user).exists())
		self.assertFalse(user.has_usable_password())

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='test-client-id')
	@patch('accounts.views.verify_google_id_token')
	def test_google_existing_user_logs_in_without_terms(self, mock_verify):
		from .models import Tenant, TenantMembership

		existing = User.objects.create_user(username='existinggoogleuser', email='existing@example.com', password='whatever123')
		Tenant.objects.create(name='Existing Co', owner=existing, is_active=True)
		TenantMembership.objects.create(tenant=Tenant.objects.get(owner=existing), user=existing, role='OWNER')

		mock_verify.return_value = {'email': 'existing@example.com', 'name': 'Existing', 'provider_id': 'g-2'}
		response = self.client.post('/api/auth/google/', {'credential': 'signed-token'})
		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data['username'], 'existinggoogleuser')

	@override_settings(APPLE_OAUTH_CLIENT_ID='')
	def test_apple_login_rejected_when_not_configured(self):
		response = self.client.post('/api/auth/apple/', {'id_token': 'whatever'})
		self.assertEqual(response.status_code, 400)
		self.assertIn('not configured', response.data['error'])

	@override_settings(APPLE_OAUTH_CLIENT_ID='test-services-id')
	@patch('accounts.views.verify_apple_id_token')
	def test_apple_new_user_uses_client_supplied_name(self, mock_verify):
		mock_verify.return_value = {'email': 'new.apple.user@example.com', 'name': None, 'provider_id': 'a-1'}
		response = self.client.post('/api/auth/apple/', {
			'id_token': 'signed-token', 'name': 'Apple Person', 'terms_accepted': True,
		})
		self.assertEqual(response.status_code, 200, response.data)
		user = User.objects.get(email='new.apple.user@example.com')
		self.assertTrue(user.tenants.filter(name='Apple Person\'s Workspace').exists())

	@override_settings(GOOGLE_OAUTH_CLIENT_ID='test-client-id')
	@patch('accounts.views.verify_google_id_token')
	def test_google_signup_username_collision_gets_suffixed(self, mock_verify):
		User.objects.create_user(username='collide', email='someone-else@example.com', password='x')
		mock_verify.return_value = {'email': 'collide@example.com', 'name': 'Collide', 'provider_id': 'g-3'}
		response = self.client.post('/api/auth/google/', {'credential': 'signed-token', 'terms_accepted': True})
		self.assertEqual(response.status_code, 200, response.data)
		new_user = User.objects.get(email='collide@example.com')
		self.assertNotEqual(new_user.username, 'collide')
		self.assertTrue(new_user.username.startswith('collide'))

	def test_social_config_endpoint_reports_configured_state(self):
		with override_settings(GOOGLE_OAUTH_CLIENT_ID='abc', APPLE_OAUTH_CLIENT_ID=''):
			response = self.client.get('/api/auth/social-config/')
			self.assertEqual(response.status_code, 200)
			self.assertEqual(response.data['google_client_id'], 'abc')
			self.assertEqual(response.data['apple_client_id'], '')


class BillingTestCase(TestCase):
	"""
	Every new signup gets a 28-day free trial (Tenant.trial_ends_at); the
	Billing page reads that + any paid Subscription via BillingStatusView.
	"""

	def setUp(self):
		self.client = APIClient()

	def _register_and_login(self, username):
		payload = {
			'username': username,
			'email': f'{username}@example.com',
			'password': 'StrongPass123',
			'tenant_name': f"{username} Co",
			'terms_accepted': True,
		}
		reg = self.client.post('/api/auth/register/', payload)
		self.assertEqual(reg.status_code, 201, reg.data)
		login = self.client.post('/api/auth/login/', {'username': username, 'password': 'StrongPass123'})
		self.assertEqual(login.status_code, 200, login.data)
		return login.data['token']

	def test_registration_sets_28_day_trial(self):
		from datetime import timedelta
		from django.utils import timezone
		from .models import Tenant

		self._register_and_login('trialuser')
		tenant = Tenant.objects.get(name='trialuser Co')
		self.assertIsNotNone(tenant.trial_ends_at)
		delta = tenant.trial_ends_at - timezone.now()
		self.assertTrue(timedelta(days=27) < delta <= timedelta(days=28))
		self.assertTrue(tenant.is_on_trial)
		self.assertEqual(tenant.trial_days_left, 27)

	def test_billing_status_requires_auth(self):
		response = self.client.get('/api/auth/billing/status/')
		self.assertEqual(response.status_code, 401)

	def test_billing_status_reports_trial_for_new_tenant(self):
		token = self._register_and_login('trialstatususer')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.get('/api/auth/billing/status/')
		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data['is_trial'])
		self.assertFalse(response.data['is_active_subscription'])
		self.assertIsNone(response.data['plan'])
		self.assertEqual(response.data['plan_display'], 'Free Trial')
		self.assertEqual(response.data['trial_days_left'], 27)
		self.assertEqual(len(response.data['plans']), 4)  # starter, growth, scale, enterprise

	def test_billing_status_reports_active_subscription(self):
		from .models import Tenant, Subscription

		token = self._register_and_login('paiduser')
		tenant = Tenant.objects.get(name='paiduser Co')
		Subscription.objects.create(tenant=tenant, plan='growth', status='active', location_count=3)

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.get('/api/auth/billing/status/')
		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data['is_active_subscription'])
		self.assertFalse(response.data['is_trial'])
		self.assertEqual(response.data['plan'], 'growth')

	def test_create_checkout_session_rejects_invalid_plan(self):
		token = self._register_and_login('checkoutuser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/create-checkout/', {'plan': 'not-a-real-plan'})
		self.assertEqual(response.status_code, 400)

	def test_create_checkout_session_requires_auth(self):
		response = self.client.post('/api/auth/create-checkout/', {'plan': 'starter'})
		self.assertEqual(response.status_code, 401)

	def test_stripe_webhook_does_not_require_auth(self):
		# Stripe calls this directly with no auth token; it must not 401/403
		# before signature verification even gets a chance to run - it should
		# reach construct_event and reject on bad signature (400) instead.
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json',
			HTTP_STRIPE_SIGNATURE='bogus',
		)
		self.assertEqual(response.status_code, 400)

	def test_billing_quote_computes_price_for_location_count(self):
		from . import pricing

		token = self._register_and_login('quoteuser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.get('/api/auth/billing/quote/', {'plan': 'growth', 'location_count': 5})
		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data['tier_id'], 'growth')
		self.assertEqual(response.data['price_cents'], pricing.price_cents_for('growth', 5))
		self.assertEqual(response.data['price_display'], 'A$229/mo')
		yearly = self.client.get('/api/auth/billing/quote/', {'plan': 'growth', 'location_count': 5, 'interval': 'year'})
		self.assertEqual(yearly.data['price_cents'], 10 * pricing.price_cents_for('growth', 5))
		# Starter is one location: asking for more names the plan that fits.
		starter = self.client.get('/api/auth/billing/quote/', {'plan': 'starter', 'location_count': 2})
		self.assertEqual(starter.status_code, 400)
		self.assertEqual(starter.data['upgrade_plan'], 'growth')

	def test_billing_quote_reports_contact_sales_past_20_locations(self):
		token = self._register_and_login('quoteuser2')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.get('/api/auth/billing/quote/', {'location_count': 21})
		self.assertEqual(response.status_code, 400)
		self.assertTrue(response.data['contact_sales_required'])

	def test_create_checkout_requires_terms_accepted(self):
		token = self._register_and_login('noconsentuser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/create-checkout/', {'plan': 'starter', 'location_count': 1})
		self.assertEqual(response.status_code, 400)
		self.assertIn('Terms', response.data['error'])

	@patch('accounts.views.stripe')
	def test_create_checkout_session_uses_dynamic_price_data_and_records_consent(self, mock_stripe):
		from . import pricing
		from .models import TermsAcceptance

		mock_stripe.checkout.Session.create.return_value = type('S', (), {'id': 'cs_test_123', 'url': 'https://stripe.test/checkout'})()
		token = self._register_and_login('dynamicpriceuser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		acceptances_before = TermsAcceptance.objects.count()

		response = self.client.post('/api/auth/create-checkout/', {
			'plan': 'growth', 'location_count': 5, 'terms_accepted': True,
		})
		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data['url'], 'https://stripe.test/checkout')

		_, kwargs = mock_stripe.checkout.Session.create.call_args
		price_data = kwargs['line_items'][0]['price_data']
		self.assertEqual(price_data['unit_amount'], pricing.price_cents_for('growth', 5))
		self.assertEqual(kwargs['metadata']['plan'], 'growth')
		self.assertEqual(kwargs['metadata']['location_count'], '5')
		self.assertEqual(kwargs['metadata']['interval'], 'month')
		self.assertEqual(price_data['currency'], 'aud')
		self.assertEqual(price_data['recurring'], {'interval': 'month'})
		self.assertEqual(kwargs['subscription_data']['metadata']['plan'], 'growth')
		self.assertEqual(TermsAcceptance.objects.count(), acceptances_before + 1)

	@patch('accounts.views.stripe')
	def test_create_checkout_session_rejects_location_count_mismatched_to_plan(self, mock_stripe):
		token = self._register_and_login('mismatchuser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/create-checkout/', {
			'plan': 'starter', 'location_count': 5, 'terms_accepted': True,
		})
		self.assertEqual(response.status_code, 400)
		mock_stripe.checkout.Session.create.assert_not_called()

	def test_cancel_subscription_requires_an_existing_subscription(self):
		token = self._register_and_login('nocanceluser')
		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/subscription/cancel/')
		self.assertEqual(response.status_code, 400)

	@patch('accounts.billing.stripe')
	def test_cancel_subscription_calls_stripe_and_does_not_flip_status_synchronously(self, mock_stripe):
		from .models import Tenant, Subscription

		token = self._register_and_login('canceluser')
		tenant = Tenant.objects.get(name='canceluser Co')
		Subscription.objects.create(tenant=tenant, plan='starter', status='active', location_count=1, stripe_subscription_id='sub_test_1')

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/subscription/cancel/')
		self.assertEqual(response.status_code, 200, response.data)
		mock_stripe.Subscription.modify.assert_called_once_with('sub_test_1', cancel_at_period_end=True)
		# Status only actually changes once the webhook fires - Stripe stays
		# the authority, this view doesn't set it directly.
		tenant.subscription.refresh_from_db()
		self.assertEqual(tenant.subscription.status, 'active')

	def test_resume_subscription_requires_a_scheduled_cancellation(self):
		from .models import Tenant, Subscription

		token = self._register_and_login('noresumeuser')
		tenant = Tenant.objects.get(name='noresumeuser Co')
		Subscription.objects.create(tenant=tenant, plan='starter', status='active', location_count=1, stripe_subscription_id='sub_test_2', cancel_at_period_end=False)

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/subscription/resume/')
		self.assertEqual(response.status_code, 400, response.data)

	@patch('accounts.billing.stripe')
	def test_resume_subscription_calls_stripe_and_does_not_flip_locally(self, mock_stripe):
		from .models import Tenant, Subscription

		token = self._register_and_login('resumeuser')
		tenant = Tenant.objects.get(name='resumeuser Co')
		Subscription.objects.create(tenant=tenant, plan='starter', status='active', location_count=1, stripe_subscription_id='sub_test_3', cancel_at_period_end=True)

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.post('/api/auth/subscription/resume/')
		self.assertEqual(response.status_code, 200, response.data)
		mock_stripe.Subscription.modify.assert_called_once_with('sub_test_3', cancel_at_period_end=False)
		tenant.subscription.refresh_from_db()
		self.assertTrue(tenant.subscription.cancel_at_period_end)  # still true until the webhook confirms it

	def test_billing_status_reports_scheduled_cancellation(self):
		from .models import Tenant, Subscription

		token = self._register_and_login('scheduleduser')
		tenant = Tenant.objects.get(name='scheduleduser Co')
		Subscription.objects.create(tenant=tenant, plan='starter', status='active', location_count=1, cancel_at_period_end=True)

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		response = self.client.get('/api/auth/billing/status/')
		self.assertEqual(response.status_code, 200, response.data)
		self.assertTrue(response.data['is_active_subscription'])
		self.assertTrue(response.data['cancel_at_period_end'])

	@patch('accounts.views.stripe')
	def test_webhook_subscription_updated_syncs_cancel_at_period_end(self, mock_stripe):
		token, tenant, sub = self._fresh_tenant_and_subscription('cancelsyncuser', cancel_at_period_end=False)
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.subscription.updated',
			'created': int(time.time()),
			'data': {'object': {'id': 'sub_webhook_test', 'status': 'active', 'cancel_at_period_end': True, 'current_period_end': None}},
		}
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok',
		)
		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertTrue(sub.cancel_at_period_end)
		self.assertEqual(sub.status, 'active')

	@patch('accounts.views.stripe')
	def test_a_stale_updated_event_cannot_resurrect_a_cancelled_subscription(self, mock_stripe):
		"""
		Regression for a live-confirmed defect: Stripe does not guarantee
		webhook delivery order. A "subscription.updated" event generated
		BEFORE a cancellation, but delivered AFTER it (network delay, retry,
		etc.), used to blindly overwrite status back to "active" - silently
		un-cancelling a subscription that should no longer have access.
		last_stripe_event_at now gates every status-mutating handler on the
		Stripe event's own `created` timestamp, so an out-of-order replay is
		ignored rather than applied.
		"""
		token, tenant, sub = self._fresh_tenant_and_subscription('oooresurrect')
		now = int(time.time())

		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.subscription.deleted',
			'created': now,
			'data': {'object': {'id': 'sub_webhook_test'}},
		}
		deleted = self.client.post('/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok')
		self.assertEqual(deleted.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.status, 'cancelled')

		# A stale "updated" event, generated BEFORE the deletion, arrives after it.
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.subscription.updated',
			'created': now - 60,
			'data': {'object': {'id': 'sub_webhook_test', 'status': 'active', 'cancel_at_period_end': False, 'current_period_end': None}},
		}
		stale = self.client.post('/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok')
		self.assertEqual(stale.status_code, 200)  # not an error - just ignored
		sub.refresh_from_db()
		self.assertEqual(sub.status, 'cancelled')

	@patch('accounts.views.stripe')
	def test_signed_but_unhandled_event_type_is_a_clean_no_op(self, mock_stripe):
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.created',
			'created': int(time.time()),
			'data': {'object': {'id': 'cus_irrelevant'}},
		}
		response = self.client.post('/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok')
		self.assertEqual(response.status_code, 200)

	def _owner_with_subscription(self, username, **sub_kwargs):
		"""An owner signed in without the login endpoint (which is rate limited
		across the whole test run), with a Starter subscription."""
		from django.contrib.auth.models import User
		from .models import Tenant, TenantMembership, Subscription
		user = User.objects.create_user(username, email=f'{username}@example.com', password='StrongPass123')
		tenant = Tenant.objects.create(name=f'{username} Co', owner=user, is_active=True)
		TenantMembership.objects.create(tenant=tenant, user=user, role='OWNER')
		fields = {'plan': 'starter', 'status': 'active', 'location_count': 1, 'stripe_subscription_id': 'sub_webhook_test'}
		fields.update(sub_kwargs)
		sub = Subscription.objects.create(tenant=tenant, **fields) if fields.pop('create', True) else None
		self.client.force_authenticate(user)
		return user, tenant, sub

	def _fresh_tenant_and_subscription(self, username, **sub_kwargs):
		from .models import Tenant, Subscription
		token = self._register_and_login(username)
		tenant = Tenant.objects.get(name=f'{username} Co')
		sub = Subscription.objects.create(tenant=tenant, plan='starter', status='active', location_count=1, stripe_subscription_id='sub_webhook_test', **sub_kwargs)
		return token, tenant, sub

	@patch('accounts.views.stripe')
	def test_webhook_checkout_completed_stores_plan_and_location_count_from_metadata(self, mock_stripe):
		from .models import Tenant, Subscription

		token = self._register_and_login('webhookuser')
		tenant = Tenant.objects.get(name='webhookuser Co')
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'checkout.session.completed',
			'created': int(time.time()),
			'data': {'object': {
				'metadata': {'tenant_id': str(tenant.id), 'plan': 'growth', 'location_count': '5'},
				'subscription': 'sub_new_123', 'customer': 'cus_123',
			}},
		}
		# Regression: current Stripe API versions report current_period_end
		# per subscription item, not on the Subscription object itself -
		# confirmed against a real sandbox Subscription during live testing.
		mock_stripe.Subscription.retrieve.return_value = _FakeStripeObject(
			current_period_end=None, id='sub_new_123',
			items={'data': [_FakeStripeObject(current_period_end=1793107989)]},
		)
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok',
		)
		self.assertEqual(response.status_code, 200)
		sub = Subscription.objects.get(tenant=tenant)
		self.assertEqual(sub.plan, 'growth')
		self.assertEqual(sub.location_count, 5)
		self.assertEqual(sub.status, 'active')
		self.assertIsNotNone(sub.current_period_end)

	@patch('accounts.views.stripe')
	def test_webhook_payment_failed_marks_past_due(self, mock_stripe):
		token, tenant, sub = self._fresh_tenant_and_subscription('pastdueuser')
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'invoice.payment_failed',
			'created': int(time.time()),
			'data': {'object': {'subscription': 'sub_webhook_test'}},
		}
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok',
		)
		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.status, 'past_due')

	@patch('accounts.views.stripe')
	def test_webhook_payment_failed_reads_the_new_invoice_shape(self, mock_stripe):
		# API 2025-03-31 and later: the subscription id is under parent.
		token, tenant, sub = self._fresh_tenant_and_subscription('pastdueuser2')
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'invoice.payment_failed',
			'created': int(time.time()),
			'data': {'object': {'parent': {'type': 'subscription_details',
										   'subscription_details': {'subscription': 'sub_webhook_test'}}}},
		}
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok',
		)
		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.status, 'past_due')

	@patch('accounts.views.stripe')
	def test_subscribing_again_keeps_the_same_stripe_customer(self, mock_stripe):
		mock_stripe.checkout.Session.create.return_value = type('S', (), {'id': 'cs_2', 'url': 'https://stripe.test/c'})()
		self._owner_with_subscription('comebackuser', status='cancelled', stripe_customer_id='cus_old')
		response = self.client.post('/api/auth/create-checkout/', {'plan': 'starter', 'terms_accepted': True}, format='json')
		self.assertEqual(response.status_code, 200, response.data)
		_, kwargs = mock_stripe.checkout.Session.create.call_args
		self.assertEqual(kwargs['customer'], 'cus_old')
		self.assertNotIn('customer_email', kwargs)

	@patch('accounts.views.stripe')
	def test_webhook_subscription_deleted_marks_cancelled(self, mock_stripe):
		token, tenant, sub = self._fresh_tenant_and_subscription('deleteduser')
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.subscription.deleted',
			'created': int(time.time()),
			'data': {'object': {'id': 'sub_webhook_test'}},
		}
		response = self.client.post(
			'/api/auth/stripe-webhook/', data=b'{}', content_type='application/json', HTTP_STRIPE_SIGNATURE='ok',
		)
		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual(sub.status, 'cancelled')


	@patch('accounts.billing.stripe')
	def test_plan_change_quotes_first_then_reprices_stripe(self, mock_stripe):
		_, tenant, sub = self._owner_with_subscription('upgradeuser', stripe_customer_id='cus_1')
		mock_stripe.Subscription.retrieve.return_value = {'items': {'data': [{'id': 'si_1'}]}}
		mock_stripe.Product.create.return_value = {'id': 'prod_new'}
		first = self.client.post('/api/auth/subscription/change/', {'plan': 'growth', 'interval': 'year'}, format='json')
		self.assertEqual(first.status_code, 409, first.data)
		self.assertTrue(first.data['confirm_required'])
		self.assertEqual(first.data['price_display'], 'A$1,490/yr')
		mock_stripe.Subscription.modify.assert_not_called()

		done = self.client.post('/api/auth/subscription/change/', {'plan': 'growth', 'interval': 'year', 'confirmed': True},
								format='json')
		self.assertEqual(done.status_code, 200, done.data)
		_, kwargs = mock_stripe.Subscription.modify.call_args
		self.assertEqual(kwargs['items'][0]['price_data']['unit_amount'], 149000)
		self.assertEqual(kwargs['items'][0]['price_data']['recurring'], {'interval': 'year'})
		# Stripe refuses product_data on a subscription item (checked against
		# Stripe test mode): the price must name an existing product.
		self.assertEqual(kwargs['items'][0]['price_data']['product'], 'prod_new')
		self.assertNotIn('product_data', kwargs['items'][0]['price_data'])
		self.assertEqual(mock_stripe.Product.create.call_args.kwargs['name'], 'LeadGenius Growth (1 location, yearly)')
		self.assertEqual(kwargs['metadata']['plan'], 'growth')
		sub.refresh_from_db()
		self.assertEqual((sub.plan, sub.billing_interval), ('growth', 'year'))

	@patch('accounts.billing.stripe')
	def test_downgrade_is_refused_while_the_account_does_not_fit(self, mock_stripe):
		from django.contrib.auth.models import User
		from .models import TenantMembership
		_, tenant, sub = self._owner_with_subscription('downgradeuser')
		sub.plan = 'growth'
		sub.save()
		for i in range(3):
			TenantMembership.objects.create(tenant=tenant, user=User.objects.create_user(f'dg{i}', password='x'),
											role='MEMBER')
		response = self.client.post('/api/auth/subscription/change/', {'plan': 'starter', 'confirmed': True},
									format='json')
		self.assertEqual(response.status_code, 400)
		self.assertIn('team seats', response.data['error'])
		mock_stripe.Subscription.modify.assert_not_called()

	def test_only_an_owner_with_a_subscription_can_change_plan(self):
		self._owner_with_subscription('noplanuser', create=False)
		response = self.client.post('/api/auth/subscription/change/', {'plan': 'growth'}, format='json')
		self.assertEqual(response.status_code, 400)

	@patch('accounts.billing.stripe')
	def test_billing_portal_opens_stripes_card_and_invoice_page(self, mock_stripe):
		mock_stripe.billing_portal.Session.create.return_value = type('P', (), {'url': 'https://billing.stripe.test/p'})()
		self._owner_with_subscription('portaluser', stripe_customer_id='cus_portal')
		response = self.client.post('/api/auth/billing/portal/')
		self.assertEqual(response.status_code, 200, response.data)
		self.assertEqual(response.data['url'], 'https://billing.stripe.test/p')
		self.assertEqual(mock_stripe.billing_portal.Session.create.call_args.kwargs['customer'], 'cus_portal')

	def test_billing_portal_needs_payment_details(self):
		self._owner_with_subscription('noportaluser', create=False)
		self.assertEqual(self.client.post('/api/auth/billing/portal/').status_code, 400)

	@patch('accounts.views.stripe')
	def test_webhook_mirrors_a_plan_change_from_stripe_metadata(self, mock_stripe):
		_, tenant, sub = self._owner_with_subscription('mirroruser')
		mock_stripe.Webhook.construct_event.return_value = {
			'type': 'customer.subscription.updated', 'created': int(time.time()),
			'data': {'object': {'id': 'sub_webhook_test', 'status': 'active', 'cancel_at_period_end': False,
								'metadata': {'plan': 'scale', 'interval': 'year', 'location_count': '4'}}},
		}
		response = self.client.post('/api/auth/stripe-webhook/', data=b'{}', content_type='application/json',
									HTTP_STRIPE_SIGNATURE='ok')
		self.assertEqual(response.status_code, 200)
		sub.refresh_from_db()
		self.assertEqual((sub.plan, sub.billing_interval, sub.location_count), ('scale', 'year', 4))


class SettingsPageBackendTestCase(TestCase):
	"""
	Real, working Settings-page features: 2FA status (setup_2fa always
	rotates the secret, so a separate read-only check is needed), sessions
	created by login being listable/revocable, and account deletion
	correctly refusing rather than crashing for a tenant owner.
	"""

	def setUp(self):
		self.client = APIClient()

	def test_2fa_status_defaults_to_disabled(self):
		user = User.objects.create_user(username='totpuser', password='pw', email='totpuser@example.com')
		self.client.force_authenticate(user=user)
		response = self.client.get('/api/auth/2fa/status/')
		self.assertEqual(response.status_code, 200)
		self.assertFalse(response.data['enabled'])

	def test_2fa_status_reflects_enabled_after_verify(self):
		import pyotp
		user = User.objects.create_user(username='totpuser2', password='pw', email='totpuser2@example.com')
		self.client.force_authenticate(user=user)
		setup = self.client.post('/api/auth/2fa/setup/')
		token = pyotp.TOTP(setup.data['secret']).now()
		self.client.post('/api/auth/2fa/verify/', {'token': token})

		response = self.client.get('/api/auth/2fa/status/')
		self.assertTrue(response.data['enabled'])

	def test_login_creates_a_listable_and_revocable_session(self):
		from .models import Tenant, TenantMembership

		user = User.objects.create_user(username='sessionuser', password='StrongPass123', email='sessionuser@example.com')
		tenant = Tenant.objects.create(name='Session User Co', owner=user, is_active=True)
		TenantMembership.objects.create(tenant=tenant, user=user, role='OWNER')

		login = self.client.post('/api/auth/login/', {'username': 'sessionuser', 'password': 'StrongPass123'})
		self.assertEqual(login.status_code, 200, login.data)
		token = login.data['token']

		self.client.credentials(HTTP_AUTHORIZATION=f'Token {token}')
		listing = self.client.get('/api/auth/sessions/')
		self.assertEqual(listing.status_code, 200)
		self.assertEqual(len(listing.data), 1)
		session_key = listing.data[0]['session_key']

		revoke = self.client.post('/api/auth/sessions/revoke/', {'session_key': session_key})
		self.assertEqual(revoke.status_code, 200)

		listing_after = self.client.get('/api/auth/sessions/')
		self.assertEqual(listing_after.status_code, 401)

	def test_active_team_member_can_log_in_not_just_the_tenant_owner(self):
		# CustomAuthToken used to resolve the tenant via user.tenants.first()
		# (owned tenants only), so an invited, active team member could
		# never log in at all - found live while verifying the H3/M3
		# accessible_tenants fix end to end. Login must resolve the same
		# way every other tenant-scoped endpoint does.
		from .models import Tenant, TenantMembership

		owner = User.objects.create_user(username='teamowner', password='pw', email='teamowner@example.com')
		member = User.objects.create_user(username='teammember', password='StrongPass123', email='teammember@example.com')
		tenant = Tenant.objects.create(name='Team Co', owner=owner, is_active=True)
		TenantMembership.objects.create(tenant=tenant, user=owner, role='OWNER')
		TenantMembership.objects.create(tenant=tenant, user=member, role='MEMBER', is_active=True)

		login = self.client.post('/api/auth/login/', {'username': 'teammember', 'password': 'StrongPass123'})
		self.assertEqual(login.status_code, 200, login.data)
		self.assertEqual(login.data['tenant_id'], tenant.id)

	def test_inactive_team_member_still_cannot_log_in(self):
		from .models import Tenant, TenantMembership

		owner = User.objects.create_user(username='teamowner2', password='pw', email='teamowner2@example.com')
		member = User.objects.create_user(username='teammember2', password='StrongPass123', email='teammember2@example.com')
		tenant = Tenant.objects.create(name='Team Co 2', owner=owner, is_active=True)
		TenantMembership.objects.create(tenant=tenant, user=owner, role='OWNER')
		TenantMembership.objects.create(tenant=tenant, user=member, role='MEMBER', is_active=False)

		login = self.client.post('/api/auth/login/', {'username': 'teammember2', 'password': 'StrongPass123'})
		self.assertEqual(login.status_code, 403)

	def test_account_deletion_succeeds_for_sole_tenant_owner_and_deletes_the_tenant(self):
		# Registration always gives a user exactly one owned Tenant, so a
		# solo owner (no other active members) must still be able to
		# delete their account - Tenant.owner is PROTECT, so this only
		# works if confirm_account_deletion resolves ownership first. With
		# no one left to hand the tenant to, it's deleted along with the
		# account.
		from .models import Tenant

		user = User.objects.create_user(username='ownerdeleter', password='pw', email='ownerdeleter@example.com')
		tenant = Tenant.objects.create(name='Owner Deleter Co', owner=user, is_active=True)
		self.client.force_authenticate(user=user)

		self.client.post('/api/auth/account/delete/request/')
		response = self.client.post('/api/auth/account/delete/confirm/')

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='ownerdeleter').exists())
		self.assertFalse(Tenant.objects.filter(pk=tenant.pk).exists())

	def test_account_deletion_transfers_ownership_to_active_teammate(self):
		from .models import Tenant, TenantMembership

		owner = User.objects.create_user(username='ownerdeleter2', password='pw', email='ownerdeleter2@example.com')
		mate = User.objects.create_user(username='matesurvivor', password='pw', email='matesurvivor@example.com')
		tenant = Tenant.objects.create(name='Owner Deleter Co 2', owner=owner, is_active=True)
		TenantMembership.objects.create(tenant=tenant, user=owner, role='OWNER')
		TenantMembership.objects.create(tenant=tenant, user=mate, role='MEMBER')
		self.client.force_authenticate(user=owner)

		self.client.post('/api/auth/account/delete/request/')
		response = self.client.post('/api/auth/account/delete/confirm/')

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='ownerdeleter2').exists())
		tenant.refresh_from_db()
		self.assertEqual(tenant.owner_id, mate.id)
		self.assertEqual(TenantMembership.objects.get(tenant=tenant, user=mate).role, 'OWNER')

	def test_account_deletion_succeeds_for_non_owner(self):
		user = User.objects.create_user(username='plainuser', password='pw', email='plainuser@example.com')
		self.client.force_authenticate(user=user)

		self.client.post('/api/auth/account/delete/request/')
		response = self.client.post('/api/auth/account/delete/confirm/')

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='plainuser').exists())

class FunctionalAccountRegressionTests(TestCase):
    def setUp(self):
        from .models import Tenant
        self.user = User.objects.create_user(username='owner-regression', email='owner@example.com', password='testpass123')
        self.tenant = Tenant.objects.create(owner=self.user, name='Workspace', is_active=True)
        self.client = APIClient()

    def test_login_requires_second_factor_before_issuing_token(self):
        import pyotp
        from rest_framework.authtoken.models import Token
        secret = pyotp.random_base32()
        UserTOTP.objects.create(user=self.user, secret=secret, enabled=True)
        Token.objects.filter(user=self.user).delete()
        credentials = {'username': self.user.username, 'password': 'testpass123'}
        response = self.client.post('/api/auth/login/', credentials)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data['requires_2fa'])
        self.assertFalse(Token.objects.filter(user=self.user).exists())
        response = self.client.post('/api/auth/login/', {**credentials, 'otp': pyotp.TOTP(secret).now()})
        self.assertEqual(response.status_code, 200)

    def test_session_cannot_be_revoked_by_another_user(self):
        from django.contrib.sessions.backends.db import SessionStore
        from django.contrib.sessions.models import Session
        session = SessionStore()
        session['_auth_user_id'] = '999999'
        session.save()
        self.client.force_authenticate(self.user)
        response = self.client.post('/api/auth/sessions/revoke/', {'session_key': session.session_key})
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Session.objects.filter(session_key=session.session_key).exists())

    def test_invite_validation_and_acceptance_grants_business_access(self):
        from receptionist.models import Business
        business = Business.objects.create(tenant=self.tenant, name='Shared business')
        self.client.force_authenticate(self.user)
        url = f'/api/auth/tenants/{self.tenant.id}/team/invite/'
        self.assertEqual(self.client.post(url, {'email': 'invalid'}).status_code, 400)
        response = self.client.post(url, {'email': ' Teammate@Example.com '})
        self.assertEqual(response.status_code, 201)
        token = response.data['token']
        self.assertEqual(self.client.post(f'/api/auth/team/invite/{token}/accept/').status_code, 403)
        teammate = User.objects.create_user(username='teammate-regression', email='teammate@example.com', password='testpass123')
        self.client.force_authenticate(teammate)
        self.assertEqual(self.client.post(f'/api/auth/team/invite/{token}/accept/').status_code, 200)
        self.assertEqual(self.client.get(f'/api/receptionist/businesses/{business.id}/').status_code, 200)
        self.assertEqual(self.client.post(f'/api/auth/team/invite/{token}/accept/').status_code, 404)

    def test_team_invite_is_blocked_once_a_paid_plans_seat_cap_is_reached(self):
        from .models import Tenant, Subscription
        Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1)
        self.client.force_authenticate(self.user)
        url = f'/api/auth/tenants/{self.tenant.id}/team/invite/'
        # Starter's team_seats_max is 2 - the owner's own OWNER membership
        # (created automatically on Tenant creation) already counts as 1.
        first = self.client.post(url, {'email': 'teammate-a@example.com'})
        self.assertEqual(first.status_code, 201, first.data)
        blocked = self.client.post(url, {'email': 'teammate-b@example.com'})
        self.assertEqual(blocked.status_code, 403)
        self.assertIn('Starter', blocked.data['error'])
        # A trial (no subscription) tenant isn't gated by this cap at all.
        trial_tenant = Tenant.objects.create(owner=self.user, name='Trial Workspace', is_active=True)
        trial_url = f'/api/auth/tenants/{trial_tenant.id}/team/invite/'
        self.assertEqual(self.client.post(trial_url, {'email': 'trial-a@example.com'}).status_code, 201)
        self.assertEqual(self.client.post(trial_url, {'email': 'trial-b@example.com'}).status_code, 201)

    def test_revoking_one_device_preserves_the_other_and_logout_revokes_token(self):
        credentials = {'username': self.user.username, 'password': 'testpass123'}
        first = self.client.post('/api/auth/login/', credentials).data['token']
        second = self.client.post('/api/auth/login/', credentials).data['token']
        self.assertNotEqual(first, second)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {first}')
        listing = self.client.get('/api/auth/sessions/').data
        self.assertEqual(len(listing), 2)
        self.assertEqual(sum(item['is_current'] for item in listing), 1)
        other = next(item for item in listing if not item['is_current'])
        self.assertEqual(self.client.post('/api/auth/sessions/revoke/', {'session_key': other['session_key']}).status_code, 200)
        other_client = APIClient()
        other_client.credentials(HTTP_AUTHORIZATION=f'Token {second}')
        self.assertEqual(other_client.get('/api/auth/sessions/').status_code, 401)
        self.assertEqual(self.client.get('/api/auth/sessions/').status_code, 200)
        self.assertEqual(self.client.post('/api/auth/logout/').status_code, 200)
        self.assertEqual(self.client.get('/api/auth/sessions/').status_code, 401)

    def test_push_subscription_is_independent_for_each_business(self):
        from receptionist.models import Business, PushSubscription
        first = Business.objects.create(tenant=self.tenant, name='First')
        second = Business.objects.create(tenant=self.tenant, name='Second')
        self.client.force_authenticate(self.user)
        payload = {'endpoint': 'https://push.example.test/device', 'keys': {'p256dh': 'key', 'auth': 'auth'}}
        first_url = f'/api/receptionist/businesses/{first.pk}/push-subscribe/'
        second_url = f'/api/receptionist/businesses/{second.pk}/push-subscribe/'
        self.assertEqual(self.client.post(first_url, payload, format='json').status_code, 201)
        self.assertEqual(self.client.post(second_url, payload, format='json').status_code, 201)
        self.assertEqual(PushSubscription.objects.filter(user=self.user).count(), 2)
        self.assertTrue(self.client.get(first_url, {'endpoint': payload['endpoint']}).data['enabled'])
        self.assertEqual(self.client.delete(first_url, {'endpoint': payload['endpoint']}, format='json').status_code, 204)
        self.assertFalse(self.client.get(first_url, {'endpoint': payload['endpoint']}).data['enabled'])
        self.assertTrue(self.client.get(second_url, {'endpoint': payload['endpoint']}).data['enabled'])

    def test_social_login_cannot_bypass_two_factor(self):
        import pyotp
        from unittest.mock import patch
        secret = pyotp.random_base32()
        UserTOTP.objects.create(user=self.user, secret=secret, enabled=True)
        with patch('accounts.views.verify_google_id_token', return_value={'email': self.user.email, 'name': 'Owner'}):
            response = self.client.post('/api/auth/google/', {'credential': 'fixture'})
            self.assertEqual(response.status_code, 400)
            self.assertTrue(response.data['requires_2fa'])
            response = self.client.post('/api/auth/google/', {'credential': 'fixture', 'otp': pyotp.TOTP(secret).now()})
            self.assertEqual(response.status_code, 200)

    def test_setup_does_not_disable_existing_two_factor(self):
        import pyotp
        factor = UserTOTP.objects.create(user=self.user, secret=pyotp.random_base32(), enabled=True)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post('/api/auth/2fa/setup/').status_code, 400)
        factor.refresh_from_db()
        self.assertTrue(factor.enabled)


PRODUCTION_AUTH_RATES = {'auth_login': '30/min', 'auth_register': '30/hour', 'auth_reset': '10/hour',
                         'auth_verify': '30/hour', 'auth_social': '30/min'}


class AuthBruteForceProtectionTestCase(TestCase):
    """Production readiness audit (SEC-03): sign-in guessing is limited per
    username (failures only) and per IP on every public auth endpoint."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user(username='guarded', password='Correct-Horse-9', email='g@example.com')
        from .models import Tenant
        Tenant.objects.create(owner=self.user, name='Guarded', is_active=True)

    def login(self, password, **extra):
        return self.client.post('/api/auth/login/', {'username': 'guarded', 'password': password, **extra},
                                content_type='application/json')

    def test_ten_failures_lock_the_username_even_for_the_right_password(self):
        from accounts.throttles import LOGIN_FAILURE_LIMIT
        for i in range(LOGIN_FAILURE_LIMIT):
            self.assertEqual(self.login(f'wrong-{i}').status_code, 400)
        response = self.login('Correct-Horse-9')
        self.assertEqual(response.status_code, 429)
        self.assertNotIn('token', response.json())

    def test_a_successful_sign_in_clears_earlier_failures(self):
        for i in range(5):
            self.login(f'wrong-{i}')
        self.assertEqual(self.login('Correct-Horse-9').status_code, 200)
        for i in range(9):
            self.assertEqual(self.login(f'wrong-again-{i}').status_code, 400)
        self.assertEqual(self.login('Correct-Horse-9').status_code, 200)

    def test_wrong_two_factor_codes_count_as_failures(self):
        import pyotp
        from accounts.models import UserTOTP
        from accounts.throttles import LOGIN_FAILURE_LIMIT
        secret = pyotp.random_base32()
        UserTOTP.objects.create(user=self.user, secret=secret, enabled=True)
        first = self.login('Correct-Horse-9')                  # step one: no code yet, not a failure
        self.assertTrue(first.json().get('requires_2fa'))
        good = pyotp.TOTP(secret).now()
        wrong = '000000' if good != '000000' else '111111'
        for _ in range(LOGIN_FAILURE_LIMIT):
            self.login('Correct-Horse-9', otp=wrong)
        self.assertEqual(self.login('Correct-Horse-9', otp=good).status_code, 429)

    def test_the_lockout_is_per_username(self):
        from accounts.throttles import LOGIN_FAILURE_LIMIT
        from .models import Tenant
        other = User.objects.create_user(username='neighbour', password='Other-Pass-77')
        Tenant.objects.create(owner=other, name='N', is_active=True)
        for i in range(LOGIN_FAILURE_LIMIT):
            self.login(f'wrong-{i}')
        response = self.client.post('/api/auth/login/', {'username': 'neighbour', 'password': 'Other-Pass-77'},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200)

    def test_the_production_rates_match_the_settings_defaults(self):
        from project import settings as production
        self.assertEqual(production.AUTH_THROTTLE_RATES, PRODUCTION_AUTH_RATES)

    def test_password_reset_requests_are_throttled_per_ip(self):
        from django.test import override_settings
        with override_settings(AUTH_THROTTLE_RATES=PRODUCTION_AUTH_RATES):
            self._reset_requests()

    def _reset_requests(self):
        statuses = [self.client.post('/api/auth/password/reset/request/', {'email': 'g@example.com'},
                                     content_type='application/json').status_code for _ in range(12)]
        self.assertEqual(statuses[:10], [200] * 10)
        self.assertEqual(statuses[10:], [429, 429])

    def test_sign_in_is_throttled_per_ip(self):
        from django.test import override_settings
        with override_settings(AUTH_THROTTLE_RATES=PRODUCTION_AUTH_RATES):
            self._many_sign_ins()

    def _many_sign_ins(self):
        statuses = set()
        for i in range(35):
            statuses.add(self.client.post('/api/auth/login/', {'username': f'nobody-{i}', 'password': 'x'},
                                          content_type='application/json').status_code)
        self.assertIn(429, statuses)


class SingleSubscriptionCheckoutTestCase(TestCase):
    """Production readiness audit (BILL-01): an account with a live Stripe
    subscription cannot start a second checkout."""

    def setUp(self):
        from .models import Subscription, Tenant
        self.user = User.objects.create_user(username='payer', password='x', email='p@example.com')
        self.tenant = Tenant.objects.create(owner=self.user, name='Payer', is_active=True)
        self.sub = Subscription.objects.create(tenant=self.tenant, plan='starter', status='active', location_count=1,
                                               stripe_subscription_id='sub_live_1')
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def checkout(self):
        return self.client.post('/api/auth/create-checkout/', {'plan': 'starter', 'location_count': 1,
                                                                'terms_accepted': True}, format='json')

    def test_an_active_subscription_blocks_a_second_checkout(self):
        from unittest.mock import patch
        with patch('accounts.views.stripe') as stripe:
            response = self.checkout()
        self.assertEqual(response.status_code, 409)
        stripe.checkout.Session.create.assert_not_called()

    def test_a_past_due_subscription_also_blocks_it(self):
        from unittest.mock import patch
        self.sub.status = 'past_due'
        self.sub.save()
        with patch('accounts.views.stripe') as stripe:
            self.assertEqual(self.checkout().status_code, 409)
        stripe.checkout.Session.create.assert_not_called()

    def test_a_cancelled_subscription_may_subscribe_again(self):
        from unittest.mock import patch
        self.sub.status = 'cancelled'
        self.sub.save()
        with patch('accounts.views.stripe') as stripe:
            stripe.checkout.Session.create.return_value = type('S', (), {'id': 'cs_1', 'url': 'https://stripe.test/c'})()
            self.assertEqual(self.checkout().status_code, 200)

    def test_stripe_errors_are_not_shown_to_the_customer(self):
        from unittest.mock import patch
        self.sub.status = 'cancelled'
        self.sub.save()
        with patch('accounts.views.stripe') as stripe:
            stripe.checkout.Session.create.side_effect = Exception('Invalid API Key provided: sk_live_****abcd')
            response = self.checkout()
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('sk_live', response.json()['error'])
