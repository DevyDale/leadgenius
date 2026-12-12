"""
The dispatcher: picks which connector handles a given platform, and holds
the platform-agnostic pieces of the connect flow (minting a pending
connection, serializing one for the API/frontend). Connector-specific work
(the actual authorize/install/verify/disconnect steps) lives in connectors/.
"""
import io
import secrets
import zipfile
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ..models import Business, WebsiteConnection
from .detector import detect_site
from .security import COLOR_RE, digest, normalize_site


def get_connector(platform):
    """
    Deferred imports: each connector module imports functions from this one
    (create_pending_connection etc.), so importing them back at module load
    time here would be circular.
    """
    if platform == 'wordpress':
        from .connectors.wordpress import WordPressConnector
        return WordPressConnector()
    if platform == 'webflow':
        from .connectors.webflow import WebflowConnector
        return WebflowConnector()
    raise ValueError(f'No connector for platform: {platform}')


@transaction.atomic
def create_pending_connection(business, site_url, brand_color='#06b6d4', platform='wordpress'):
    """
    Mints a fresh one-time bootstrap secret for `business`, binding a
    WebsiteConnection to `site_url` in PENDING state. Only the bootstrap's
    digest is ever persisted. For WordPress the caller (an authenticated,
    owner-only API response) hands the plaintext to the browser exactly
    once, which redirects it straight to the already-installed generic
    plugin to complete the exchange; for an OAuth connector (Webflow) the
    same bootstrap instead becomes part of the `state` param carried through
    the provider's own redirect round-trip. Either way it's the same
    CSRF/correlation role.
    """
    # Serialize repeated connection attempts / activation / disconnect for this business.
    Business.objects.select_for_update().get(pk=business.pk)
    site_url = normalize_site(site_url)
    if not settings.DEBUG and not site_url.startswith('https://'):
        raise ValidationError('Website connections require your website to use HTTPS.')
    if not COLOR_RE.fullmatch(brand_color):
        raise ValidationError({'brand_color': 'Choose a valid colour.'})
    connection, _ = WebsiteConnection.objects.get_or_create(business=business, defaults={'site_url': site_url})
    if connection.state == 'CONNECTED':
        raise ValidationError('This website is already connected. Disconnect it before reconnecting.')
    bootstrap = secrets.token_urlsafe(32)
    connection.site_url = site_url
    connection.platform = platform
    connection.state = 'PENDING'
    connection.status = 'PENDING'
    connection.brand_color = brand_color
    connection.bootstrap_digest = digest(bootstrap)
    connection.bootstrap_expires_at = timezone.now() + timedelta(hours=1)
    connection.credential_digest = ''
    connection.connected_at = connection.verified_at = connection.last_seen_at = None
    connection.save()
    return connection, bootstrap


def _manual_install_action(site_url):
    return {
        'type': 'manual_install',
        'download_url': '/api/receptionist/installations/wordpress-plugin/',
        'admin_url': site_url.rstrip('/') + '/wp-admin/plugin-install.php?tab=upload',
    }


def start_connection(business, site_url, brand_color, redirect_uri):
    """
    The one front door the Install page's "Connect Website" button calls -
    detects the platform and dispatches to whatever that platform needs
    next, so the frontend never has to know or branch on platform names
    at all. Returns (connection_or_None, next_action). `next_action` is
    one of:
      - {'type': 'redirect', 'url': ...} - an OAuth-style connector
        (Webflow, and any future one) already minted a PENDING connection;
        the frontend just navigates the browser there now.
      - {'type': 'manual_install', 'download_url': ..., 'admin_url': ...} -
        WordPress: nothing to authorize yet (no plugin/credential exists
        on the site until the owner installs and pairs it themselves, see
        WordPressConnector's own docstring) - no connection is created
        here, only `business.website_url` is recorded.
      - {'type': 'manual_snippet'} - no connector for this platform yet;
        the frontend already independently loads the raw install snippet
        for any business regardless of platform, so this carries no data
        of its own, just a display switch.
    """
    site_url = normalize_site(site_url)
    detection = detect_site(site_url)
    platform = detection['platform']
    business.website_url = site_url
    business.save(update_fields=['website_url', 'updated_at'])
    if platform == 'webflow':
        connector = get_connector('webflow')
        connection, authorize_url = connector.start_authorization(business, site_url, redirect_uri, brand_color)
        return connection, {'type': 'redirect', 'url': authorize_url}
    if platform == 'wordpress':
        return None, _manual_install_action(site_url)
    # The platform picks the steps shown to the owner and the web person
    # (installations/guides.py); there is still nothing to connect.
    return None, {'type': 'manual_snippet', 'platform': platform}


def build_plugin_archive():
    """
    The one static, generic WordPress plugin - same download for every
    business (no per-business templating, unlike the old bespoke-zip
    design), so it's cheap to build fresh on every request and always
    exactly matches the current source on disk.
    """
    source = Path(__file__).parent.parent / 'integrations' / 'wordpress' / 'leadgenius-receptionist.php'
    php = source.read_text()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
        entry = zipfile.ZipInfo('leadgenius-receptionist/leadgenius-receptionist.php')
        entry.external_attr = 0o644 << 16
        entry.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(entry, php)
    return stream.getvalue()


def connection_data(connection):
    if connection is None:
        return {'state': 'NOT_CONNECTED', 'status': 'NOT_CONNECTED', 'platform': None, 'verified_at': None, 'last_seen_at': None, 'next_action': None}
    business = connection.business
    # WordPress's authorization is relayed through the owner's own wp-admin
    # (see start_connection's docstring) rather than resolving in one round
    # trip, so a PENDING/DISCONNECTED connection can easily still be sitting
    # there on a later page load with no in-memory next_action left over
    # from the original POST - reconstruct the same manual_install action
    # here so a reload never loses the download/admin links.
    next_action = _manual_install_action(connection.site_url) if connection.platform == 'wordpress' and connection.state != 'CONNECTED' else None
    return {
        'state': connection.state, 'status': connection.status, 'platform': connection.platform, 'site_url': connection.site_url,
        'brand_color': connection.brand_color, 'connected_at': connection.connected_at,
        'verified_at': connection.verified_at, 'last_seen_at': connection.last_seen_at,
        'business_status': business.status,
        'ready_to_activate': connection.state == 'CONNECTED' and bool(connection.verified_at) and business.knowledge_chunks.exists(),
        'package_expires_at': connection.bootstrap_expires_at if connection.bootstrap_digest else None,
        'next_action': next_action,
    }
