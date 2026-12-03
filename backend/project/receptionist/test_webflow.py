"""
WebflowConnector tests - mocked against Webflow's HTTP API (same convention
as the WordPress tests mocking fetch_html/wp_remote_post-equivalent calls),
since real credentials require a Webflow Data Client app registered on
Webflow's own developer dashboard (external, manual, not testable here).
"""
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Tenant
from . import installations
from .installations import security
from .installations.connectors.webflow import WebflowConnector
from .models import Business, WebsiteConnection


class MockWebflowResponse:
    """Stand-in for requests.Response, properly attaching itself to
    raise_for_status()'s exception so status-code-specific handling
    (e.g. a 403 plan restriction) is actually testable."""

    def __init__(self, status_code=200, json_data=None, text=''):
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self._json = json_data if json_data is not None else {}
        self.text = text or str(self._json)

    def json(self):
        return self._json

    def raise_for_status(self):
        if not self.ok:
            error = requests.HTTPError(f'{self.status_code} error')
            error.response = self
            raise error


FAKE_SITE_ID = 'wf-site-123'
FAKE_TOKEN = 'wf-access-token-abc123'


def sites_list_response(hostname='example.com', site_id=FAKE_SITE_ID):
    return MockWebflowResponse(200, {'sites': [{
        'id': site_id, 'displayName': 'Test Site',
        'customDomains': [{'id': 'domain-1', 'url': hostname}],
    }]})


@override_settings(DEBUG=True, WEBFLOW_CLIENT_ID='test-client-id', WEBFLOW_CLIENT_SECRET='test-client-secret')
class WebflowConnectorTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='webflow-owner')
        self.tenant = Tenant.objects.create(owner=self.owner, name='Webflow Co', is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name='Webflow Biz', website_url='https://example.com')
        self.client_api = APIClient()
        self.client_api.force_authenticate(self.owner)
        self.base = f'/api/receptionist/businesses/{self.business.pk}'
        self.connector = WebflowConnector()

    def connected_connection(self):
        """A CONNECTED webflow connection, bypassing the OAuth dance itself
        for tests that only care about what happens after."""
        connection = WebsiteConnection.objects.create(
            business=self.business, site_url='https://example.com', platform='webflow',
            state='CONNECTED', status='CONNECTED',
            external_site_id=FAKE_SITE_ID, access_token_encrypted=security.encrypt_secret(FAKE_TOKEN),
        )
        return connection

    # ---- start_authorization ----

    def test_start_authorization_builds_a_valid_webflow_authorize_url(self):
        response = self.client_api.post(self.base + '/webflow-connect-start/', {'site_url': 'https://example.com'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        parsed = urlsplit(response.data['authorize_url'])
        self.assertEqual(f'{parsed.scheme}://{parsed.netloc}{parsed.path}', 'https://webflow.com/oauth/authorize')
        params = parse_qs(parsed.query)
        self.assertEqual(params['client_id'], ['test-client-id'])
        self.assertEqual(params['response_type'], ['code'])
        self.assertIn('custom_code:write', params['scope'][0])
        connection = WebsiteConnection.objects.get(business=self.business)
        self.assertEqual(connection.platform, 'webflow')
        self.assertEqual(connection.status, 'PENDING')
        self.assertTrue(params['state'][0].startswith(str(connection.public_id)))

    def test_start_authorization_is_tenant_scoped(self):
        outsider = get_user_model().objects.create_user(username='webflow-outsider')
        self.client_api.force_authenticate(outsider)
        response = self.client_api.post(self.base + '/webflow-connect-start/', {'site_url': 'https://example.com'}, format='json')
        self.assertEqual(response.status_code, 404)

    # ---- callback / handle_callback ----

    @patch('receptionist.installations.connectors.webflow.requests.post')
    @patch('receptionist.installations.connectors.webflow.requests.get')
    @patch('receptionist.installations.connectors.webflow.requests.put')
    def test_callback_exchanges_code_matches_domain_and_stores_encrypted_token(self, mock_put, mock_get, mock_post):
        start = self.client_api.post(self.base + '/webflow-connect-start/', {'site_url': 'https://example.com'}, format='json')
        state = parse_qs(urlsplit(start.data['authorize_url']).query)['state'][0]

        mock_post.side_effect = lambda url, **kw: {
            'https://api.webflow.com/oauth/access_token': MockWebflowResponse(200, {'access_token': FAKE_TOKEN}),
            f'https://api.webflow.com/v2/sites/{FAKE_SITE_ID}/registered_scripts/hosted': MockWebflowResponse(201, {'id': 'script-1'}),
            f'https://api.webflow.com/v2/sites/{FAKE_SITE_ID}/publish': MockWebflowResponse(202, {}),
        }[url]
        mock_get.side_effect = lambda url, **kw: {
            'https://api.webflow.com/v2/sites': sites_list_response(),
            f'https://api.webflow.com/v2/sites/{FAKE_SITE_ID}': MockWebflowResponse(200, {'customDomains': [{'id': 'domain-1', 'url': 'example.com'}]}),
        }[url]
        mock_put.return_value = MockWebflowResponse(200, {})

        response = self.client.get(f'/api/receptionist/oauth/webflow/callback/?code=abc123&state={state}')
        connection = WebsiteConnection.objects.get(business=self.business)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f'/receptionist.html?business={self.business.pk}&setup=website')
        self.assertEqual(connection.state, 'CONNECTED')
        self.assertEqual(connection.status, 'INSTALLED')
        self.assertEqual(connection.external_site_id, FAKE_SITE_ID)
        self.assertNotEqual(connection.access_token_encrypted, FAKE_TOKEN)
        self.assertEqual(security.decrypt_secret(connection.access_token_encrypted), FAKE_TOKEN)
        # No leak into anything the frontend/API surfaces.
        status = self.client_api.get(self.base + '/website-connection/').data
        self.assertNotIn(FAKE_TOKEN, str(status))
        self.assertNotIn('access_token', str(status))

    @patch('receptionist.installations.connectors.webflow.requests.get')
    @patch('receptionist.installations.connectors.webflow.requests.post')
    def test_callback_rejects_a_grant_for_the_wrong_domain(self, mock_post, mock_get):
        start = self.client_api.post(self.base + '/webflow-connect-start/', {'site_url': 'https://example.com'}, format='json')
        state = parse_qs(urlsplit(start.data['authorize_url']).query)['state'][0]
        mock_post.return_value = MockWebflowResponse(200, {'access_token': FAKE_TOKEN})
        mock_get.return_value = sites_list_response(hostname='someone-elses-site.com')

        response = self.client.get(f'/api/receptionist/oauth/webflow/callback/?code=abc123&state={state}')
        self.assertEqual(response.status_code, 302)
        connection = WebsiteConnection.objects.get(business=self.business)
        self.assertEqual(connection.status, 'AUTH_FAILED')
        self.assertEqual(connection.access_token_encrypted, '')

    def test_callback_with_invalid_state_does_not_error(self):
        response = self.client.get('/api/receptionist/oauth/webflow/callback/?code=abc123&state=garbage')
        self.assertEqual(response.status_code, 302)

    def test_callback_handles_denied_authorization(self):
        start = self.client_api.post(self.base + '/webflow-connect-start/', {'site_url': 'https://example.com'}, format='json')
        state = parse_qs(urlsplit(start.data['authorize_url']).query)['state'][0]
        response = self.client.get(f'/api/receptionist/oauth/webflow/callback/?error=access_denied&state={state}')
        self.assertEqual(response.status_code, 302)
        connection = WebsiteConnection.objects.get(business=self.business)
        self.assertEqual(connection.status, 'AUTH_FAILED')

    # ---- install_widget ----

    @patch('receptionist.installations.connectors.webflow.requests.post')
    @patch('receptionist.installations.connectors.webflow.requests.get')
    @patch('receptionist.installations.connectors.webflow.requests.put')
    def test_install_widget_registers_applies_and_publishes_in_order(self, mock_put, mock_get, mock_post):
        connection = self.connected_connection()
        mock_post.side_effect = lambda url, **kw: {
            f'https://api.webflow.com/v2/sites/{FAKE_SITE_ID}/registered_scripts/hosted': MockWebflowResponse(201, {'id': 'script-1'}),
            f'https://api.webflow.com/v2/sites/{FAKE_SITE_ID}/publish': MockWebflowResponse(202, {}),
        }[url]
        mock_get.return_value = MockWebflowResponse(200, {'customDomains': [{'id': 'domain-1', 'url': 'example.com'}]})
        mock_put.return_value = MockWebflowResponse(200, {})

        self.connector.install_widget(connection, 'https://app.leadgenius.example.com')

        register_call = mock_post.call_args_list[0]
        self.assertIn('registered_scripts/hosted', register_call.args[0])
        self.assertEqual(register_call.kwargs['json']['hostedLocation'], 'https://app.leadgenius.example.com/static/js/leadgenius-widget.js')
        self.assertTrue(register_call.kwargs['json']['integrityHash'].startswith('sha384-'))

        apply_call = mock_put.call_args_list[0]
        applied_script = apply_call.kwargs['json']['scripts'][0]
        self.assertEqual(applied_script['id'], 'script-1')
        self.assertEqual(applied_script['location'], 'footer')
        self.assertEqual(applied_script['attributes']['data-business-id'], str(self.business.pk))
        self.assertEqual(applied_script['attributes']['data-connection-id'], str(connection.public_id))

        publish_call = mock_post.call_args_list[1]
        self.assertIn('/publish', publish_call.args[0])
        self.assertEqual(publish_call.kwargs['json']['customDomains'], ['domain-1'])

        connection.refresh_from_db()
        self.assertEqual(connection.status, 'INSTALLED')
        self.assertEqual(connection.widget_install_id, 'script-1')

    @patch('receptionist.installations.connectors.webflow.requests.post')
    def test_install_widget_handles_plan_restriction_gracefully(self, mock_post):
        connection = self.connected_connection()
        mock_post.return_value = MockWebflowResponse(403, {'message': 'Custom code requires a paid plan'})

        self.connector.install_widget(connection, 'https://app.leadgenius.example.com')

        connection.refresh_from_db()
        self.assertEqual(connection.status, 'INSTALL_FAILED')

    @patch('receptionist.installations.connectors.webflow.requests.post')
    def test_install_widget_handles_network_failure_gracefully(self, mock_post):
        connection = self.connected_connection()
        mock_post.side_effect = requests.ConnectionError('offline')

        self.connector.install_widget(connection, 'https://app.leadgenius.example.com')

        connection.refresh_from_db()
        self.assertEqual(connection.status, 'INSTALL_FAILED')

    # ---- disconnect ----

    @patch('receptionist.installations.connectors.webflow.requests.post')
    def test_disconnect_revokes_and_clears_stored_secrets(self, mock_post):
        connection = self.connected_connection()
        mock_post.return_value = MockWebflowResponse(200, {'did_revoke': True})

        self.connector.disconnect(connection)

        revoke_call = mock_post.call_args
        self.assertEqual(revoke_call.args[0], 'https://webflow.com/oauth/revoke_authorization')
        self.assertEqual(revoke_call.kwargs['data']['access_token'], FAKE_TOKEN)

        connection.refresh_from_db()
        self.assertEqual(connection.state, 'DISCONNECTED')
        self.assertEqual(connection.status, 'DISCONNECTED')
        self.assertEqual(connection.access_token_encrypted, '')
        self.assertEqual(connection.external_site_id, '')
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'PAUSED')

    @patch('receptionist.installations.connectors.webflow.requests.post', side_effect=requests.ConnectionError('offline'))
    def test_disconnect_still_clears_local_state_if_webflow_is_unreachable(self, mock_post):
        connection = self.connected_connection()
        self.connector.disconnect(connection)
        connection.refresh_from_db()
        self.assertEqual(connection.status, 'DISCONNECTED')
        self.assertEqual(connection.access_token_encrypted, '')

    # ---- shared verification stays connector-agnostic ----

    @patch('receptionist.installations.verifier.fetch_html')
    def test_check_installation_scrape_path_works_for_webflow_connections_too(self, mock_fetch):
        connection = self.connected_connection()
        html = f'<script src="http://testserver/static/js/leadgenius-widget.js" data-connection-id="{connection.public_id}" data-business-id="{self.business.pk}"></script>'
        mock_fetch.return_value = html
        self.assertTrue(self.connector.check_installation(connection, 'http://testserver'))
        connection.refresh_from_db()
        self.assertEqual(connection.status, 'VERIFIED')
        self.assertIsNotNone(connection.verified_at)

    def test_widget_phone_home_verifies_webflow_connections_too(self):
        connection = self.connected_connection()
        url = f'/api/receptionist/installations/{connection.public_id}/widget/'
        public_client = APIClient()
        response = public_client.post(url, HTTP_ORIGIN='https://example.com')
        self.assertEqual(response.status_code, 200, response.data)
        connection.refresh_from_db()
        self.assertEqual(connection.status, 'VERIFIED')
        self.assertIsNotNone(connection.verified_at)

    # ---- encryption round-trips and doesn't just echo plaintext ----

    def test_encrypt_secret_round_trips_and_is_not_plaintext(self):
        ciphertext = security.encrypt_secret(FAKE_TOKEN)
        self.assertNotEqual(ciphertext, FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, ciphertext)
        self.assertEqual(security.decrypt_secret(ciphertext), FAKE_TOKEN)
