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


class BackgroundHeartbeatTestCase(TestCase):
    """Production readiness audit: /ready/ reports whether a Celery worker
    and Beat are running (docs/PRODUCTION_READINESS_AUDIT.md, REL-02)."""

    def _ready_with(self, stored):
        with patch('redis.from_url') as from_url:
            from_url.return_value.ping.return_value = True
            from_url.return_value.get.return_value = stored
            return self.client.get('/ready/')

    def test_a_recent_heartbeat_reports_background_ok(self):
        import time
        response = self._ready_with(str(int(time.time()) - 30).encode())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['checks']['background'], 'ok')

    def test_an_old_heartbeat_is_stale_but_does_not_fail_readiness(self):
        import time
        response = self._ready_with(str(int(time.time()) - 3600).encode())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['checks']['background'], 'stale')

    def test_no_heartbeat_is_unknown(self):
        response = self._ready_with(None)
        self.assertEqual(response.json()['checks']['background'], 'unknown')

    @patch('redis.from_url')
    def test_broker_down_makes_background_unknown(self, from_url):
        from_url.return_value.ping.side_effect = Exception('refused')
        response = self.client.get('/ready/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['checks']['background'], 'unknown')

    def test_the_heartbeat_task_records_the_time(self):
        from receptionist import tasks
        with patch('redis.from_url') as from_url:
            tasks.heartbeat()
        key, value = from_url.return_value.set.call_args.args
        self.assertEqual(key, tasks.HEARTBEAT_KEY)
        self.assertTrue(value.isdigit())

    def test_beat_schedules_the_heartbeat(self):
        from django.conf import settings
        tasks = {entry['task'] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertIn('receptionist.tasks.heartbeat', tasks)


class CorsOriginsTestCase(TestCase):
    """Production readiness audit (CFG-03): staff APIs answer only listed
    origins; production and Flutter web origins come from
    EXTRA_CORS_ALLOWED_ORIGINS."""

    def preflight(self, origin):
        return self.client.options('/api/auth/login/', HTTP_ORIGIN=origin,
                                   HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST')

    def test_an_unlisted_origin_gets_no_cors_grant(self):
        response = self.preflight('https://evil.example')
        self.assertNotIn('access-control-allow-origin', response.headers)

    def test_a_listed_origin_is_granted(self):
        from django.test import override_settings
        with override_settings(CORS_ALLOWED_ORIGINS=list(settings.CORS_ALLOWED_ORIGINS) + ['https://app.example.com']):
            response = self.preflight('https://app.example.com')
        self.assertEqual(response.headers.get('access-control-allow-origin'), 'https://app.example.com')
