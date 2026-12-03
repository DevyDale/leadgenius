from urllib.parse import parse_qs, urlparse
from django.test import SimpleTestCase, RequestFactory
from .mobile_auth import apple_mobile_callback


class AppleMobileCallbackTests(SimpleTestCase):
    def test_callback_only_redirects_to_fixed_app_scheme(self):
        request = RequestFactory().post('/api/auth/apple/mobile/callback/', {
            'state': 'random-state', 'id_token': 'signed-token',
            'redirect_uri': 'https://attacker.example', 'user': '{"name":{}}',
        })
        response = apple_mobile_callback(request)
        destination = urlparse(response['Location'])
        self.assertEqual(response.status_code, 302)
        self.assertEqual((destination.scheme, destination.netloc), ('leadgenius-auth', 'callback'))
        self.assertEqual(parse_qs(destination.query)['state'], ['random-state'])
        self.assertNotIn('redirect_uri', parse_qs(destination.query))
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_callback_rejects_missing_state_or_identity(self):
        for data in ({}, {'state': 'test'}, {'id_token': 'test'}):
            response = apple_mobile_callback(RequestFactory().post('/', data))
            self.assertEqual(response.status_code, 400)

    def test_cancel_is_delivered_to_pending_session(self):
        response = apple_mobile_callback(RequestFactory().post('/', {
            'state': 'test', 'error': 'user_cancelled_authorize',
        }))
        self.assertEqual(response.status_code, 302)
        self.assertIn('user_cancelled_authorize', response['Location'])

    def test_callback_requires_post(self):
        self.assertEqual(apple_mobile_callback(RequestFactory().get('/')).status_code, 405)
