"""
Webflow: OAuth ("Data Client" app) + Custom Code API. Unlike WordPress,
there's no customer-side install step at all - the OAuth "Approve" screen
IS the entire authorization step, and everything after it (registering the
script, applying it site-wide, publishing) happens through API calls this
connector makes directly.

Endpoint/field shapes below are grounded in Webflow's current Data API v2
docs (developers.webflow.com/data/v2.0.0), fetched directly rather than
assumed from memory - see the Stage 5 plan for exact sources. Not yet
live-verified against a real Webflow site: that needs a real
WEBFLOW_CLIENT_ID/SECRET (a Data Client app registered on Webflow's
developer dashboard - an external, manual step, not achievable in code)
and a site on a paid Webflow Site plan, since Custom Code is a paid-plan
feature there.
"""
import base64
import hashlib
import logging
import secrets
from urllib.parse import urlencode, urlsplit

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from ...models import Business, WebsiteConnection
from .. import security, service, verifier
from .base import WebsiteConnector

logger = logging.getLogger(__name__)

AUTHORIZE_URL = 'https://webflow.com/oauth/authorize'
TOKEN_URL = 'https://api.webflow.com/oauth/access_token'
REVOKE_URL = 'https://webflow.com/oauth/revoke_authorization'
API_BASE = 'https://api.webflow.com/v2'
SCOPES = 'sites:read custom_code:read custom_code:write'
SCRIPT_DISPLAY_NAME = 'LeadGenius Receptionist'
# Bump this (and re-register) whenever leadgenius-widget.js's content
# changes - Webflow pins an SRI hash per version, so a stale version here
# would mean the browser refuses to run the (now-mismatched) script on
# every connected Webflow site. A reconciliation job to automate that bump
# is real future work - out of scope for getting one site working.
SCRIPT_VERSION = '1.0.0'


class WebflowConnector(WebsiteConnector):
    def start_authorization(self, business, site_url, redirect_uri, brand_color='#06b6d4'):
        """
        Returns (connection, authorize_url). The frontend redirects the
        browser straight to authorize_url - no intermediate pairing panel
        needed the way WordPress's plugin-relayed redirect requires, since
        Webflow's own consent screen already IS the "Approve" step.
        """
        connection, bootstrap = service.create_pending_connection(business, site_url, brand_color, platform='webflow')
        state = f'{connection.public_id}.{bootstrap}'
        params = {
            'client_id': settings.WEBFLOW_CLIENT_ID, 'response_type': 'code',
            'redirect_uri': redirect_uri, 'scope': SCOPES, 'state': state,
        }
        return connection, f'{AUTHORIZE_URL}?{urlencode(params)}'

    @staticmethod
    def resolve_pending_connection(state):
        """
        Reverses start_authorization's `state` param back to the PENDING
        connection it belongs to - the exact same bootstrap-digest
        CSRF/correlation pattern WordPress's exchange already uses, just
        carried through Webflow's own redirect round-trip instead of a
        plugin-relayed one.
        """
        try:
            public_id, bootstrap = (state or '').split('.', 1)
        except ValueError:
            raise PermissionDenied('This authorization link is invalid.')
        connection = WebsiteConnection.objects.filter(public_id=public_id, platform='webflow').first()
        if (
            not connection or not connection.bootstrap_digest or not connection.bootstrap_expires_at
            or connection.bootstrap_expires_at <= timezone.now()
            or not secrets.compare_digest(security.digest(bootstrap), connection.bootstrap_digest)
        ):
            raise PermissionDenied('This authorization link has expired or was already used.')
        return connection

    def handle_callback(self, connection, data):
        """
        `data` is {code, redirect_uri, api_base} - `api_base` is this
        server's own public URL (from the callback view's own request,
        request.build_absolute_uri('/')), needed so the registered script's
        hostedLocation and the widget's data-api-base attribute point
        somewhere real. Exchanges the code, then discovers which authorized
        site (a grant can cover several) is actually published to the
        domain the owner registered - that match is the real domain-
        ownership proof here, the same role WordPress's site_url match
        plays in its own exchange.

        The lock+save runs inside its own atomic block, but (same reasoning
        as WordPressConnector.handle_callback) the AUTH_FAILED write on a
        rejected attempt happens outside it - inside the atomic block, that
        write would be rolled back along with everything else the moment
        the exception propagates, silently discarding the very failure
        record this exists to keep.
        """
        try:
            with transaction.atomic():
                Business.objects.select_for_update().get(pk=connection.business_id)
                connection.refresh_from_db()

                token_response = requests.post(TOKEN_URL, timeout=15, data={
                    'client_id': settings.WEBFLOW_CLIENT_ID, 'client_secret': settings.WEBFLOW_CLIENT_SECRET,
                    'code': data['code'], 'grant_type': 'authorization_code', 'redirect_uri': data['redirect_uri'],
                })
                access_token = token_response.json().get('access_token') if token_response.ok else None
                if not access_token:
                    raise PermissionDenied('Webflow did not grant access. Please try connecting again.')

                headers = {'Authorization': f'Bearer {access_token}'}
                target_host = urlsplit(connection.site_url).hostname
                try:
                    sites_response = requests.get(f'{API_BASE}/sites', headers=headers, timeout=15)
                    sites_response.raise_for_status()
                    matched_site = next((
                        site for site in sites_response.json().get('sites', [])
                        if target_host in {urlsplit('https://' + d['url']).hostname or d['url'] for d in site.get('customDomains', [])}
                    ), None)
                except requests.RequestException:
                    matched_site = None
                if not matched_site:
                    raise PermissionDenied(f'None of the Webflow sites you authorized are published to {target_host}.')

                connection.external_site_id = matched_site['id']
                connection.access_token_encrypted = security.encrypt_secret(access_token)
                connection.bootstrap_digest = ''
                connection.bootstrap_expires_at = None
                connection.state = 'CONNECTED'
                connection.status = 'CONNECTED'
                connection.connected_at = timezone.now()
                connection.save()
        except PermissionDenied:
            WebsiteConnection.objects.filter(pk=connection.pk).update(status='AUTH_FAILED')
            raise

        self.install_widget(connection, data['api_base'])
        return connection

    def _headers(self, connection):
        return {'Authorization': f'Bearer {security.decrypt_secret(connection.access_token_encrypted)}'}

    def install_widget(self, connection, api_base):
        connection.status = 'INSTALLING'
        connection.save(update_fields=['status'])
        headers = self._headers(connection)
        api_base = api_base.rstrip('/')
        script_url = f'{api_base}/static/js/leadgenius-widget.js'
        widget_path = settings.BASE_DIR / 'frontend' / 'static' / 'js' / 'leadgenius-widget.js'

        try:
            integrity = 'sha384-' + base64.b64encode(hashlib.sha384(widget_path.read_bytes()).digest()).decode('ascii')
            register = requests.post(
                f'{API_BASE}/sites/{connection.external_site_id}/registered_scripts/hosted',
                headers=headers, timeout=15,
                json={'hostedLocation': script_url, 'integrityHash': integrity, 'version': SCRIPT_VERSION, 'displayName': SCRIPT_DISPLAY_NAME},
            )
            register.raise_for_status()
            script_id = register.json()['id']
            connection.widget_install_id = script_id
            connection.save(update_fields=['widget_install_id'])

            apply_response = requests.put(
                f'{API_BASE}/sites/{connection.external_site_id}/custom_code',
                headers=headers, timeout=15,
                json={'scripts': [{
                    'id': script_id, 'location': 'footer', 'version': SCRIPT_VERSION,
                    'attributes': {
                        'data-business-id': str(connection.business_id), 'data-api-base': api_base,
                        'data-connection-id': str(connection.public_id), 'async': 'true',
                    },
                }]},
            )
            apply_response.raise_for_status()

            site_response = requests.get(f'{API_BASE}/sites/{connection.external_site_id}', headers=headers, timeout=15)
            site_response.raise_for_status()
            domain_ids = [d['id'] for d in site_response.json().get('customDomains', [])]
            publish_response = requests.post(
                f'{API_BASE}/sites/{connection.external_site_id}/publish',
                headers=headers, timeout=20,
                json={'customDomains': domain_ids, 'publishToWebflowSubdomain': not domain_ids},
            )
            publish_response.raise_for_status()
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code in (402, 403):
                logger.warning('Webflow install blocked by plan restriction for connection %s: %s', connection.pk, exc.response.text[:300])
            else:
                logger.exception('Webflow install_widget failed for connection %s', connection.pk)
            WebsiteConnection.objects.filter(pk=connection.pk).update(status='INSTALL_FAILED')
            connection.refresh_from_db()
            return
        except requests.RequestException:
            logger.exception('Webflow install_widget could not reach Webflow for connection %s', connection.pk)
            WebsiteConnection.objects.filter(pk=connection.pk).update(status='INSTALL_FAILED')
            connection.refresh_from_db()
            return

        connection.status = 'INSTALLED'
        connection.save(update_fields=['status'])

    def check_installation(self, connection, api_base):
        # Fully generic - see verifier.check_installation's own docstring.
        # Also backstopped by the widget's own phone-home ping
        # (installation_views.widget_connection), which never looks at
        # `platform` either.
        return verifier.check_installation(connection, api_base)

    def disconnect(self, connection):
        if connection.access_token_encrypted:
            try:
                requests.post(REVOKE_URL, timeout=10, data={
                    'client_id': settings.WEBFLOW_CLIENT_ID, 'client_secret': settings.WEBFLOW_CLIENT_SECRET,
                    'access_token': security.decrypt_secret(connection.access_token_encrypted),
                })
            except requests.RequestException:
                logger.warning('Could not reach Webflow to revoke the token for connection %s - clearing our side anyway.', connection.pk)
        Business.objects.filter(pk=connection.business_id).update(status='PAUSED', updated_at=timezone.now())
        connection.state = 'DISCONNECTED'
        connection.status = 'DISCONNECTED'
        connection.bootstrap_digest = connection.credential_digest = ''
        connection.bootstrap_expires_at = None
        connection.access_token_encrypted = connection.external_site_id = connection.widget_install_id = ''
        connection.verified_at = connection.last_seen_at = None
        connection.save()
