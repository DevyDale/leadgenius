import io
import secrets
import zipfile
from datetime import timedelta
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Tenant
from . import installations
from .models import Business, KnowledgeChunk, WebsiteConnection


class WordPressPluginDownloadTests(TestCase):
    """The plugin is now one static, generic file - no business/auth context at all."""

    def test_download_is_a_valid_zip_with_no_business_specific_content(self):
        response = self.client.get('/api/receptionist/installations/wordpress-plugin/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            php = archive.read('leadgenius-receptionist/leadgenius-receptionist.php').decode()
        self.assertIn('check_admin_referer', php)
        self.assertIn('register_deactivation_hook', php)
        self.assertIn('LEADGENIUS_API_BASE', php)
        # No per-business templating left in the file at all anymore.
        self.assertNotIn('__LEADGENIUS_CONFIG__', php)


@override_settings(DEBUG=True)
class WebsiteConnectionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = get_user_model().objects.create_user(username='connection-owner')
        self.outsider = get_user_model().objects.create_user(username='connection-outsider')
        self.tenant = Tenant.objects.create(owner=self.owner, name='Install', is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name="Business */ <?php echo 'unsafe';", website_url='https://example.com')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.public = APIClient()
        self.base = f'/api/receptionist/businesses/{self.business.pk}'
        # Connecting also queues a first crawl: never hand it to a real broker.
        enqueue = patch('receptionist.tasks.enqueue', return_value=True)
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)

    def start(self, **payload):
        """Step 1 of the new pairing flow: mint a bootstrap for this business."""
        result = self.client.post(self.base + '/wordpress-connect-start/', {'brand_color': '#123456', **payload}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.pairing = result.data
        self.connection = WebsiteConnection.objects.get(business=self.business)
        self.url = f'/api/receptionist/installations/{self.connection.public_id}'
        self.credential = secrets.token_urlsafe(40)
        return result

    def connect(self):
        """Step 2: what the plugin does with the bootstrap it's handed back after the owner approves on LeadGenius."""
        self.start()
        data = {'bootstrap': self.pairing['bootstrap'], 'credential': self.credential, 'site_url': 'https://example.com/'}
        response = self.public.post(self.url + '/exchange/', data, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.connection.refresh_from_db()
        return data

    def test_pairing_start_is_scoped_safe_and_contains_only_an_expiring_bootstrap(self):
        response = self.start()
        self.assertEqual(response.data['connection_id'], str(self.connection.public_id))
        self.assertEqual(self.connection.site_url, self.business.website_url)
        self.assertEqual(self.connection.bootstrap_digest, installations.digest(response.data['bootstrap']))
        self.assertNotIn('credential', response.data)
        status = self.client.get(self.base + '/website-connection/').data
        self.assertNotIn('bootstrap_digest', status)
        self.assertNotIn(response.data['bootstrap'], str(status))

    def test_status_walks_from_pending_through_installed_to_verified(self):
        self.start()
        self.assertEqual(self.connection.status, 'PENDING')
        data = {'bootstrap': self.pairing['bootstrap'], 'credential': self.credential, 'site_url': 'https://example.com/'}
        self.public.post(self.url + '/exchange/', data, format='json')
        self.connection.refresh_from_db()
        # handle_callback takes it through CONNECTED and install_widget's
        # INSTALLING/INSTALLED in one go (both instant, no network) - but
        # deliberately stops there; verification is a separate fetch of the
        # customer's own site, kept out of this anonymous, throttled,
        # plugin-facing request's own timeout budget.
        self.assertEqual(self.connection.status, 'INSTALLED')
        html = f'<script src="http://testserver/static/js/leadgenius-widget.js" data-connection-id="{self.connection.public_id}" data-business-id="{self.business.pk}"></script>'
        with patch('receptionist.installations.verifier.fetch_html', return_value=html):
            response = self.client.post(self.base + '/verify-website/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'VERIFIED')

    def test_failed_verification_sets_verify_failed_status_without_touching_state(self):
        self.connect()
        with patch('receptionist.installations.verifier.fetch_html', return_value='<h1>no widget here</h1>'):
            response = self.client.post(self.base + '/verify-website/')
        self.assertEqual(response.status_code, 400)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, 'VERIFY_FAILED')
        self.assertIsNone(self.connection.verified_at)
        # The credential is still perfectly valid - only whether it's
        # confirmed *live* is in question, so state must not regress.
        self.assertEqual(self.connection.state, 'CONNECTED')

    @patch('receptionist.installations.detector.fetch_html', return_value='<meta name="generator" content="WordPress 6">')
    def test_connect_website_wordpress_returns_manual_install_next_action(self, fetch):
        result = self.client.post(self.base + '/connect-website/', {'website_url': 'https://example.com/'}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        # No connection exists yet - WordPress has nothing to authorize
        # until the owner installs the plugin and pairs it themselves.
        self.assertIsNone(result.data['connection_id'])
        self.assertEqual(result.data['status'], 'NOT_CONNECTED')
        self.assertEqual(result.data['next_action'], {
            'type': 'manual_install',
            'download_url': '/api/receptionist/installations/wordpress-plugin/',
            'admin_url': 'https://example.com/wp-admin/plugin-install.php?tab=upload',
        })
        # The response text LeadGenius itself would render never says "WordPress" -
        # only the admin_url/download_url (real destination URLs) may.
        self.assertNotIn('WordPress', str(result.data['next_action']))

    @patch('receptionist.installations.detector.fetch_html', return_value='<meta name="generator" content="Webflow">')
    def test_connect_website_webflow_returns_redirect_next_action_and_a_pending_connection(self, fetch):
        result = self.client.post(self.base + '/connect-website/', {'website_url': 'https://example.com/'}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        connection = WebsiteConnection.objects.get(business=self.business)
        self.assertEqual(connection.platform, 'webflow')
        self.assertEqual(result.data['connection_id'], str(connection.public_id))
        self.assertEqual(result.data['status'], 'PENDING')
        self.assertEqual(result.data['next_action']['type'], 'redirect')
        self.assertTrue(result.data['next_action']['url'].startswith('https://webflow.com/oauth/authorize'))

    def test_connect_website_unsupported_platform_returns_manual_snippet_next_action(self):
        for html, platform in (('<script src="https://cdn.shopify.com/app.js"></script>', 'shopify'),
                               ('<script src="https://static.wixstatic.com/app.js"></script>', 'wix'),
                               ('<h1>Custom site</h1>', 'unknown')):
            with patch('receptionist.installations.detector.fetch_html', return_value=html):
                result = self.client.post(self.base + '/connect-website/', {'website_url': 'https://example.com/'}, format='json')
                self.assertEqual(result.status_code, 200, result.data)
                self.assertIsNone(result.data['connection_id'])
                self.assertEqual(result.data['next_action'], {'type': 'manual_snippet', 'platform': platform})

    @patch('receptionist.installations.detector.fetch_html', side_effect=requests.RequestException())
    def test_connect_website_detection_error_is_actionable(self, fetch):
        self.assertEqual(self.client.post(self.base + '/connect-website/', {'website_url': 'https://example.com/'}, format='json').status_code, 400)

    def test_connect_website_requires_a_url(self):
        self.assertEqual(self.client.post(self.base + '/connect-website/').status_code, 400)

    def test_exchange_is_single_use_idempotent_and_site_bound(self):
        data = self.connect()
        self.assertEqual(self.connection.state, 'CONNECTED')
        self.assertEqual(self.connection.bootstrap_digest, '')
        self.assertEqual(self.connection.credential_digest, installations.digest(self.credential))
        replay = self.public.post(self.url + '/exchange/', data, format='json')
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data['business_id'], self.business.pk)
        data['credential'] = secrets.token_urlsafe(40)
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)
        self.assertEqual(self.public.get(self.url + '/plugin/', HTTP_X_LEADGENIUS_KEY=self.credential).status_code, 200)
        self.assertEqual(self.public.get(self.url + '/plugin/', HTTP_X_LEADGENIUS_KEY='wrong').status_code, 403)

    def test_wrong_site_expired_token_and_malformed_credential_are_denied(self):
        self.start()
        data = {'bootstrap': self.pairing['bootstrap'], 'credential': self.credential, 'site_url': 'https://evil.example'}
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)
        # Regression: this status write happens inside handle_callback right
        # before it raises - if it were still inside that method's atomic
        # block (it used to be), Django would roll it back along with the
        # rejected attempt, silently discarding the failure record.
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, 'AUTH_FAILED')
        data['site_url'] = 'https://example.com'
        data['credential'] = 'short'
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 400)
        data['credential'] = self.credential
        WebsiteConnection.objects.filter(pk=self.connection.pk).update(bootstrap_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)

    def test_reconnecting_invalidates_the_previous_bootstrap(self):
        self.start()
        old = self.pairing['bootstrap']
        self.start()
        data = {'bootstrap': old, 'credential': self.credential, 'site_url': 'https://example.com'}
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)

    def test_all_management_actions_are_tenant_scoped(self):
        self.connect()
        self.client.force_authenticate(self.outsider)
        for route in ('connect-website', 'wordpress-connect-start', 'verify-website', 'activate-website', 'disconnect-website'):
            self.assertEqual(self.client.post(self.base + '/' + route + '/').status_code, 404, route)
        self.assertEqual(self.client.get(self.base + '/website-connection/').status_code, 404)
        self.assertEqual(self.client.patch(self.base + '/website-appearance/', {'brand_color': '#abcdef'}).status_code, 404)

    def test_verification_requires_exact_widget_then_approved_knowledge_to_activate(self):
        self.connect()
        self.assertEqual(self.client.post(self.base + '/activate-website/').status_code, 400)
        with patch('receptionist.installations.verifier.fetch_html', return_value='<script src="https://evil.example/widget.js"></script>'):
            self.assertEqual(self.client.post(self.base + '/verify-website/').status_code, 400)
        html = f'<script src="http://testserver/static/js/leadgenius-widget.js" data-connection-id="{self.connection.public_id}" data-business-id="{self.business.pk}"></script>'
        with patch('receptionist.installations.verifier.fetch_html', return_value=html):
            response = self.client.post(self.base + '/verify-website/')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.data['verified_at'])
        self.assertEqual(self.client.post(self.base + '/activate-website/').status_code, 400)
        KnowledgeChunk.objects.create(business=self.business, source_url='https://example.com', text='Hours', embedding=[1,0], is_approved=True)
        self.assertEqual(self.client.post(self.base + '/activate-website/').status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'LIVE')

    def test_widget_requires_matching_origin_and_live_business_and_tracks_render(self):
        self.connect()
        self.assertFalse(self.public.get(self.url + '/widget/', HTTP_ORIGIN='https://example.com').data['enabled'])
        self.business.status = 'LIVE'
        self.business.save()
        self.assertEqual(self.public.get(self.url + '/widget/').status_code, 403)
        self.assertEqual(self.public.get(self.url + '/widget/', HTTP_ORIGIN='https://other.example').status_code, 403)
        response = self.public.get(self.url + '/widget/', HTTP_ORIGIN='https://example.com')
        self.assertTrue(response.data['enabled'])
        self.assertEqual(response.data['brand_color'], '#123456')
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.last_seen_at)
        self.public.post(self.url + '/widget/', HTTP_ORIGIN='https://example.com')
        self.connection.refresh_from_db()
        self.assertIsNotNone(self.connection.last_seen_at)

    def test_widget_phone_home_verifies_even_before_the_business_goes_live(self):
        # This is the real proof-of-installation signal: a browser actually
        # executed the widget script on the origin-matched domain. It has to
        # work pre-activation, since activation itself requires verified_at
        # to already be set.
        self.connect()
        self.assertIsNone(self.connection.verified_at)
        response = self.public.post(self.url + '/widget/', HTTP_ORIGIN='https://example.com')
        self.assertFalse(response.data['enabled'])  # business still isn't LIVE
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, 'VERIFIED')
        self.assertIsNotNone(self.connection.verified_at)
        # Now activation (which requires verified_at) actually works.
        KnowledgeChunk.objects.create(business=self.business, source_url='https://example.com', text='Hours', embedding=[1, 0], is_approved=True)
        self.assertEqual(self.client.post(self.base + '/activate-website/').status_code, 200)

    def test_widget_phone_home_does_not_overwrite_an_earlier_verification_time(self):
        self.connect()
        first = self.public.post(self.url + '/widget/', HTTP_ORIGIN='https://example.com')
        self.connection.refresh_from_db()
        first_verified_at = self.connection.verified_at
        self.public.post(self.url + '/widget/', HTTP_ORIGIN='https://example.com')
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.verified_at, first_verified_at)

    def test_scrape_failure_does_not_regress_a_phone_home_verified_connection(self):
        self.connect()
        self.public.post(self.url + '/widget/', HTTP_ORIGIN='https://example.com')  # verified via phone-home
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, 'VERIFIED')
        with patch('receptionist.installations.verifier.fetch_html', return_value='<h1>no widget tag here</h1>'):
            response = self.client.post(self.base + '/verify-website/')
        # The scrape didn't find it, but the connection was already
        # confirmed live by a real visitor's browser - that's the stronger
        # signal, so it must not be undone by a weaker one failing.
        self.assertEqual(response.status_code, 200, response.data)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.status, 'VERIFIED')
        self.assertIsNotNone(self.connection.verified_at)

    def test_disconnect_revokes_plugin_widget_and_unused_installation_tokens(self):
        data = self.connect()
        self.business.status = 'LIVE'
        self.business.save()
        self.assertEqual(self.client.post(self.base + '/disconnect-website/').status_code, 200)
        self.assertEqual(self.public.get(self.url + '/plugin/', HTTP_X_LEADGENIUS_KEY=self.credential).status_code, 403)
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)
        self.assertFalse(self.public.get(self.url + '/widget/', HTTP_ORIGIN='https://example.com').data['enabled'])
        self.assertTrue(Business.objects.filter(pk=self.business.pk).exists())
        self.start()
        self.client.post(self.base + '/disconnect-website/')
        data['bootstrap'] = self.pairing['bootstrap']
        self.assertEqual(self.public.post(self.url + '/exchange/', data, format='json').status_code, 403)

    def test_wordpress_can_revoke_its_own_connection_only(self):
        self.connect()
        self.assertEqual(self.public.delete(self.url + '/plugin/', HTTP_X_LEADGENIUS_KEY=self.credential).status_code, 200)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.state, 'DISCONNECTED')

    def test_connection_and_colour_validation(self):
        self.connect()
        self.assertEqual(self.client.post(self.base + '/wordpress-connect-start/').status_code, 400)
        self.assertEqual(self.client.post(self.base + '/connect-website/', {'website_url':'https://another.example'}).status_code, 400)
        self.assertEqual(self.client.patch(self.base + '/website-appearance/', {'brand_color': 'red;url(evil)'}).status_code, 400)
        self.assertEqual(self.client.patch(self.base + '/website-appearance/', {'brand_color':'#abcdef'}).status_code, 200)

    @override_settings(DEBUG=False)
    def test_production_requires_https_site(self):
        self.assertEqual(self.client.post(self.base + '/wordpress-connect-start/', {'site_url': 'http://example.com'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(self.base + '/wordpress-connect-start/', {'site_url': 'https://example.com'}, format='json').status_code, 200)

    def test_site_normalization(self):
        self.assertEqual(installations.normalize_site('https://Example.com:443/shop/'), 'https://example.com/shop')
        for url in ('javascript:alert(1)', 'https://user:pass@example.com', 'https://example.com:8080', 'https://example.com/#token'):
            with self.assertRaises(Exception):
                installations.normalize_site(url)

    def test_chat_rejects_a_copied_business_id_embedded_on_an_unrelated_site_once_connected(self):
        # This is the vulnerability the connect flow exists to close: once a
        # business has proven ownership of example.com, someone who copied
        # its business id out of view-source shouldn't be able to embed its
        # live chatbot on their own unrelated site and have real visitor
        # browsers talk to it for free.
        self.connect()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        response = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json', HTTP_ORIGIN='https://attacker.example.com')
        self.assertEqual(response.status_code, 403)

    def test_chat_allows_the_connected_sites_own_origin(self):
        self.connect()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        response = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json', HTTP_ORIGIN='https://example.com')
        self.assertEqual(response.status_code, 200, response.data)

    def test_chat_rejects_a_missing_origin_header_once_connected(self):
        self.connect()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        response = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_chat_stays_unrestricted_for_a_business_that_never_connected(self):
        # The universal copy-paste snippet (no verified domain on file) must
        # keep working from anywhere, same as it always has - there's
        # nothing to check it against, and that's the documented fallback
        # tier, not a bug.
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        response = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json', HTTP_ORIGIN='https://anywhere.example.com')
        self.assertEqual(response.status_code, 200, response.data)

    def test_chat_owner_preview_bypasses_the_origin_check(self):
        self.connect()
        response = self.client.post(self.base + '/chat/', {'message': 'hi'}, format='json', HTTP_ORIGIN='https://attacker.example.com')
        self.assertEqual(response.status_code, 200, response.data)


class TrailingDotWebsiteAddressTests(TestCase):
    """A full stop copied from a sentence ('https://example.com.') is the same
    site; left in, the HTTPS certificate check fails and the site can't be read."""

    def test_connect_step_drops_trailing_dot(self):
        from .installations.security import normalize_site
        self.assertEqual(normalize_site('https://example.com.'), 'https://example.com')
        self.assertEqual(normalize_site('https://Example.com./about/'), 'https://example.com/about')

    def test_business_website_drops_trailing_dot(self):
        from .serializers import _strip_host_trailing_dot
        self.assertEqual(_strip_host_trailing_dot('https://example.com.'), 'https://example.com')
        self.assertEqual(_strip_host_trailing_dot('https://example.com.:8443/a'), 'https://example.com:8443/a')
        self.assertEqual(_strip_host_trailing_dot('https://example.com/menu.'), 'https://example.com/menu.')


class InstantGoLiveTests(TestCase):
    """Connecting a website starts learning it, and learning anything takes
    the assistant live - no separate steps for the owner."""

    def setUp(self):
        cache.clear()
        self.owner = get_user_model().objects.create_user(username='instant-owner')
        self.tenant = Tenant.objects.create(owner=self.owner, name='Instant', is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name='Instant Dental', website_url='https://example.com')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f'/api/receptionist/businesses/{self.business.pk}'

    def connect(self):
        with patch('receptionist.installations.detector.fetch_html', return_value='<h1>Custom site</h1>'), \
                patch('receptionist.tasks.enqueue', return_value=True) as enqueue, \
                self.captureOnCommitCallbacks(execute=True):
            result = self.client.post(self.base + '/connect-website/', {'website_url': 'https://example.com/'}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        return result, enqueue

    def add_chunk(self):
        from .models import KnowledgeChunk, KnowledgeSource
        source = KnowledgeSource.objects.create(business=self.business, kind='TEXT', title='About', status='INDEXED')
        KnowledgeChunk.objects.create(business=self.business, source=source, source_url='https://example.com', text='We are open 9 to 5.', embedding=[0.0])

    def test_connecting_a_new_website_starts_learning_it(self):
        result, enqueue = self.connect()
        self.assertTrue(result.data['learning'])
        enqueue.assert_called_once()
        self.business.refresh_from_db()
        self.assertEqual(self.business.knowledge_status, 'PENDING')
        self.assertTrue(self.business.crawl_in_progress)

    def test_connecting_does_not_relearn_existing_knowledge(self):
        self.add_chunk()
        result, enqueue = self.connect()
        self.assertFalse(result.data['learning'])
        enqueue.assert_not_called()

    def test_learning_takes_a_draft_or_ready_business_live(self):
        from .knowledge.indexing import refresh_business_status
        for start in ('DRAFT', 'READY'):
            Business.objects.filter(pk=self.business.pk).update(status=start)
            self.add_chunk()
            refresh_business_status(self.business.pk, job_status='SUCCEEDED')
            self.business.refresh_from_db()
            self.assertEqual(self.business.status, 'LIVE', start)

    def test_learning_never_unpauses_a_paused_business(self):
        from .knowledge.indexing import refresh_business_status
        Business.objects.filter(pk=self.business.pk).update(status='PAUSED')
        self.add_chunk()
        refresh_business_status(self.business.pk, job_status='SUCCEEDED')
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'PAUSED')

    def test_no_knowledge_stays_off(self):
        from .knowledge.indexing import refresh_business_status
        refresh_business_status(self.business.pk, job_status='FAILED')
        self.business.refresh_from_db()
        self.assertEqual(self.business.status, 'DRAFT')

    @patch('receptionist.views.BusinessViewSet._enforce_location_allowance')  # plan limits are tested elsewhere
    def test_adding_a_business_with_a_website_starts_learning_it(self, _allowance):
        with patch('receptionist.tasks.enqueue', return_value=True) as enqueue, \
                self.captureOnCommitCallbacks(execute=True):
            result = self.client.post('/api/receptionist/businesses/', {'name': 'New Clinic', 'website_url': 'https://clinic.example.com'},
                                      format='json')
        self.assertEqual(result.status_code, 201, result.data)
        self.assertTrue(result.data['crawl_in_progress'])
        enqueue.assert_called_once()

    @patch('receptionist.views.BusinessViewSet._enforce_location_allowance')  # plan limits are tested elsewhere
    def test_adding_a_business_without_a_website_queues_nothing(self, _allowance):
        with patch('receptionist.tasks.enqueue', return_value=True) as enqueue, \
                self.captureOnCommitCallbacks(execute=True):
            result = self.client.post('/api/receptionist/businesses/', {'name': 'No Site'}, format='json')
        self.assertEqual(result.status_code, 201, result.data)
        enqueue.assert_not_called()

    def test_check_website_chat_finds_this_business_code(self):
        site = (f'<html><body><script src="https://lg.example/static/js/leadgenius-widget.js" '
                f'data-business-id="{self.business.pk}" async></script></body></html>')
        with patch('receptionist.safe_fetch.fetch_html', return_value=site):
            found = self.client.post(self.base + '/check-website-chat/')
        self.assertEqual(found.status_code, 200)
        self.assertTrue(found.data['found'])
        with patch('receptionist.safe_fetch.fetch_html', return_value=site.replace(str(self.business.pk), '999999')):
            other = self.client.post(self.base + '/check-website-chat/')
        self.assertFalse(other.data['found'])
        self.assertEqual(other.data['reason'], 'not_seen')
        with patch('receptionist.safe_fetch.fetch_html', side_effect=requests.RequestException()):
            down = self.client.post(self.base + '/check-website-chat/')
        self.assertEqual(down.data['reason'], 'unreachable')
