"""
Confirms the widget is actually live on the real, public website - never
trust a connector's own "it worked" response. Two independent signals feed
this, for any connector: this module's own homepage-scrape (instant, no
need to wait for a real visitor) and the widget's own phone-home ping
(installation_views.widget_connection - stronger, but only fires once a
real browser loads the page). Whichever confirms it first wins.
"""
import requests
from bs4 import BeautifulSoup
from django.utils import timezone

from ..safe_fetch import fetch_html
from ..models import WebsiteConnection


def verify_installation(connection, api_base):
    html = fetch_html(connection.site_url, 'LeadGeniusInstaller/1.0')
    soup = BeautifulSoup(html, 'html.parser')
    return any(
        tag.get('data-connection-id') == str(connection.public_id)
        and tag.get('data-business-id') == str(connection.business_id)
        and tag.get('src') == api_base + '/static/js/leadgenius-widget.js'
        for tag in soup.find_all('script')
    )


def check_installation(connection, api_base):
    """
    Shared by every connector's check_installation: runs the homepage
    scrape and updates verified_at/status accordingly, without ever
    regressing a connection that's already been confirmed - a widget
    phone-home ping may have verified it independently, including
    concurrently with this very call, and that stronger signal always wins.
    """
    already_verified = bool(connection.verified_at)
    if not already_verified:
        connection.status = 'VERIFYING'
        connection.save(update_fields=['status'])
    try:
        verified = verify_installation(connection, api_base)
    except requests.RequestException:
        verified = False
    if verified:
        WebsiteConnection.objects.filter(pk=connection.pk, state='CONNECTED').update(verified_at=timezone.now(), status='VERIFIED')
        connection.refresh_from_db()
    elif not already_verified:
        WebsiteConnection.objects.filter(pk=connection.pk, verified_at__isnull=True).update(status='VERIFY_FAILED')
        connection.refresh_from_db()
    else:
        connection.refresh_from_db()
    return connection.status == 'VERIFIED'
