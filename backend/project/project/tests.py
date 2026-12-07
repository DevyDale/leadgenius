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


class PageSecurityHeadersTestCase(TestCase):
    """Production readiness audit SEC-12: pages carry a Content-Security-Policy
    and load their libraries from this server, not public CDNs."""

    ALLOWED_EXTERNAL = ('https://accounts.google.com/', 'https://appleid.cdn-apple.com/',
                        'https://fonts.googleapis.com/')

    def test_html_pages_send_a_content_security_policy(self):
        for url in ('/receptionist.html', '/auth1.html', '/splash.html', '/b/no-such-page/'):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            csp = response['Content-Security-Policy']
            self.assertIn("default-src 'self'", csp, url)
            self.assertIn("frame-ancestors 'none'", csp, url)
            self.assertIn("connect-src 'self' https://accounts.google.com", csp, url)
            self.assertNotIn('unpkg.com', csp, url)
            self.assertEqual(response['X-Frame-Options'], 'DENY', url)

    def test_pages_load_scripts_and_styles_only_from_allowed_origins(self):
        import glob
        import os
        import re
        from django.conf import settings
        pattern = re.compile(r'<(?:script|link)\b[^>]*\b(?:src|href)="(https?://[^"]+)"')
        for path in glob.glob(os.path.join(settings.FRONTEND_DIR, 'static/html/*.html')):
            with open(path, encoding='utf-8') as handle:
                for url in pattern.findall(handle.read()):
                    self.assertTrue(url.startswith(self.ALLOWED_EXTERNAL), f'{os.path.basename(path)} loads {url}')

    def test_vendored_libraries_are_present(self):
        import os
        from django.conf import settings
        vendor = os.path.join(settings.FRONTEND_DIR, 'static/vendor')
        for name in ('vue/vue.global.prod.js', 'axios/axios.min.js', 'tailwindcss/tailwindcss-play-3.4.17.js',
                     'dotlottie-wc/dotlottie-wc.js', 'dotlottie-wc/dotlottie-player.wasm',
                     'fontawesome/css/all.min.css', 'fontawesome/webfonts/fa-solid-900.woff2'):
            self.assertTrue(os.path.getsize(os.path.join(vendor, name)) > 0, name)


class DatabaseOptionsTestCase(TestCase):
    """SEC-13: the settings must keep the TLS mode dj_database_url sets."""

    def test_ssl_mode_from_the_url_is_kept(self):
        import subprocess
        import sys
        code = ("import os,django;os.environ['DJANGO_SETTINGS_MODULE']='project.settings';django.setup();"
                "from django.conf import settings as s;o=s.DATABASES['default']['OPTIONS'];"
                "print(o.get('sslmode'), o['options'])")
        env = {**__import__('os').environ, 'DEBUG': 'False', 'SECRET_KEY': 'test-only', 'ALLOWED_HOSTS': 'a.example',
               'DATABASE_URL': 'postgres://u:p@db.example:5432/app?sslmode=verify-full',
               'DB_STATEMENT_TIMEOUT_MS': '30000'}
        out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip().splitlines()[-1], 'verify-full -c statement_timeout=30000', out.stderr[-500:])

    def test_production_requires_tls_when_the_url_does_not_say(self):
        import subprocess
        import sys
        code = ("import os,django;os.environ['DJANGO_SETTINGS_MODULE']='project.settings';django.setup();"
                "from django.conf import settings as s;print(s.DATABASES['default']['OPTIONS'].get('sslmode'))")
        env = {**__import__('os').environ, 'DEBUG': 'False', 'SECRET_KEY': 'test-only', 'ALLOWED_HOSTS': 'a.example',
               'DATABASE_URL': 'postgres://u:p@db.example:5432/app'}
        env.pop('DATABASE_SSL_REQUIRE', None)
        out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip().splitlines()[-1], 'require', out.stderr[-500:])
