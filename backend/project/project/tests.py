from unittest.mock import patch

from django.conf import settings
from django.test import TestCase


class StaticFilesStorageTestCase(TestCase):
    def test_staticfiles_storage_is_whitenoise_manifest_storage(self):
        """
        Regression for a real, silent failure found live: Django stops
        honoring the legacy single-string STATICFILES_STORAGE setting once
        STORAGES (the dict form) is in scope anywhere, falling back to its
        own default STORAGES['staticfiles'] (plain StaticFilesStorage - no
        hashing, no manifest, no compression) with no error or warning.
        collectstatic kept exiting 0 the whole time; it just silently
        produced unhashed files and no staticfiles.json manifest, which
        would only have surfaced as missing cache-busting/compression in
        production, never as a deploy-time failure.
        """
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )


class HealthEndpointTestCase(TestCase):
    def test_health_is_cheap_and_always_ok(self):
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_ready_reports_ok_when_dependencies_are_up(self):
        response = self.client.get('/ready/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["checks"]["database"], "ok")
        self.assertEqual(data["checks"]["broker"], "ok")

    @patch('redis.from_url')
    def test_ready_reports_503_when_broker_is_down(self, mock_from_url):
        mock_from_url.return_value.ping.side_effect = Exception("connection refused")
        response = self.client.get('/ready/')
        self.assertEqual(response.status_code, 503)
        data = response.json()
        self.assertEqual(data["status"], "unavailable")
        self.assertEqual(data["checks"]["broker"], "error")
        # The database check is independent and should still report ok.
        self.assertEqual(data["checks"]["database"], "ok")

    def test_ready_reports_503_when_database_is_down(self):
        with patch('django.db.backends.utils.CursorWrapper.execute', side_effect=Exception("connection refused")):
            response = self.client.get('/ready/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["checks"]["database"], "error")

    def test_neither_endpoint_leaks_internal_detail(self):
        """No stack traces, connection strings, or settings values - just
        the fixed ok/error vocabulary."""
        response = self.client.get('/ready/')
        body = response.content.decode()
        for leaky in ('Traceback', 'DATABASE_URL', 'postgres://', 'postgresql://', 'SECRET_KEY'):
            self.assertNotIn(leaky, body)
