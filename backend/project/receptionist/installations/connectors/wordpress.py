"""
WordPress is the one connector today where "install" has no real API call of
its own: the already-installed generic plugin's own wp_footer hook injects
the widget the moment it holds a valid credential. So install_widget here is
a same-request no-op, and handle_callback walks the whole connection through
to VERIFIED in one go rather than waiting on a slower async step the way an
OAuth+API connector (Webflow, Shopify) would need to.
"""
import secrets

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from ...models import Business, WebsiteConnection
from .. import security, service, verifier
from .base import WebsiteConnector


class WordPressConnector(WebsiteConnector):
    def start_authorization(self, business, site_url, brand_color='#06b6d4'):
        """
        WordPress has no external OAuth screen of its own to redirect to -
        the plugin (already installed) initiates the outbound leg itself
        once the owner clicks "Connect to LeadGenius" inside wp-admin. So
        "starting authorization" here means minting the one-time bootstrap
        secret the plugin will exchange, not returning a redirect URL.
        Unlike the base contract's `start_authorization(connection)`, no
        connection exists yet at this point for WordPress - creating one is
        part of this step. Returns (connection, bootstrap).
        """
        return service.create_pending_connection(business, site_url, brand_color)

    def handle_callback(self, connection, data):
        """
        `data` is {bootstrap, credential, site_url} - exactly what the
        plugin's leadgenius_connect_site() POSTs to .../exchange/. Only
        takes the connection through install_widget (instant, no network) -
        check_installation deliberately isn't chained on here too, so this
        anonymous, throttled, plugin-facing endpoint's own request/timeout
        budget never depends on a *second* independent fetch of the
        customer's site. The frontend triggers that automatically instead,
        the moment it observes status=INSTALLED - automatic from the
        owner's point of view either way.

        The validation logic runs inside its own atomic block, but the
        AUTH_FAILED write on a rejected attempt deliberately happens
        *outside* it: a status update made right before raising, if it were
        still inside the same atomic block, would be rolled back along with
        everything else when the exception propagates - silently discarding
        the very failure record this exists to keep.
        """
        try:
            with transaction.atomic():
                Business.objects.select_for_update().get(pk=connection.business_id)
                connection.refresh_from_db()
                if security.normalize_site(data['site_url']) != connection.site_url:
                    raise PermissionDenied('This plugin was prepared for a different website.')
                credential_digest = security.digest(data['credential'])
                # Safe retry if the first response was lost after successful activation.
                if connection.state == 'CONNECTED' and secrets.compare_digest(credential_digest, connection.credential_digest):
                    return connection
                if not connection.bootstrap_digest or not connection.bootstrap_expires_at or connection.bootstrap_expires_at <= timezone.now() or not secrets.compare_digest(security.digest(data['bootstrap']), connection.bootstrap_digest):
                    raise PermissionDenied('The installation link has expired or was already used. Reconnect from LeadGenius to get a fresh one.')
                connection.credential_digest = credential_digest
                connection.bootstrap_digest = ''
                connection.bootstrap_expires_at = None
                connection.state = 'CONNECTED'
                connection.status = 'CONNECTED'
                connection.connected_at = timezone.now()
                connection.save()
        except PermissionDenied:
            WebsiteConnection.objects.filter(pk=connection.pk).update(status='AUTH_FAILED')
            raise

        self.install_widget(connection)
        return connection

    def install_widget(self, connection):
        connection.status = 'INSTALLING'
        connection.save(update_fields=['status'])
        # Nothing to call - the plugin's own wp_footer hook injects the
        # widget the moment leadgenius_is_connected() is true, which is
        # already the case as of handle_callback setting the credential.
        connection.status = 'INSTALLED'
        connection.save(update_fields=['status'])

    def check_installation(self, connection, api_base):
        return verifier.check_installation(connection, api_base)

    def disconnect(self, connection):
        Business.objects.filter(pk=connection.business_id).update(status='PAUSED', updated_at=timezone.now())
        connection.state = 'DISCONNECTED'
        connection.status = 'DISCONNECTED'
        connection.bootstrap_digest = connection.credential_digest = ''
        connection.bootstrap_expires_at = None
        connection.verified_at = connection.last_seen_at = None
        connection.save()
