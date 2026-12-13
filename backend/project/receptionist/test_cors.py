"""Widget paths are open to any website, but some are also staff endpoints:
a request from the app's own origin must keep the staff CORS answer
(which allows the Authorization header)."""
from django.test import TestCase, override_settings


@override_settings(CORS_ALLOWED_ORIGINS=['https://app.example.com'])
class WidgetCorsTests(TestCase):
    def preflight(self, origin, path='/api/receptionist/businesses/1/bots/'):
        return self.client.options(path, HTTP_ORIGIN=origin, HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
                                   HTTP_ACCESS_CONTROL_REQUEST_HEADERS='authorization')

    def test_any_website_can_load_the_widget(self):
        res = self.preflight('https://customer-site.example')
        self.assertEqual(res['Access-Control-Allow-Origin'], '*')
        self.assertNotIn('authorization', res['Access-Control-Allow-Headers'].lower())

    def test_the_app_keeps_its_staff_answer_on_shared_paths(self):
        for path in ('/api/receptionist/businesses/1/bots/', '/api/receptionist/businesses/1/conversations/5/'):
            res = self.preflight('https://app.example.com', path)
            self.assertEqual(res['Access-Control-Allow-Origin'], 'https://app.example.com', path)
            self.assertIn('authorization', res['Access-Control-Allow-Headers'].lower(), path)
