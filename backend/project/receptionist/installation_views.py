import secrets

import requests
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from . import installations
from .models import Business, WebsiteConnection


class ConnectionThrottle(SimpleRateThrottle):
    scope = 'website_connections'
    rate = '120/min'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class InstallationActions:
    @action(detail=True, methods=['get'], url_path='website-connection')
    def website_connection(self, request, pk=None):
        business = self.get_object()
        return Response(installations.connection_data(WebsiteConnection.objects.filter(business=business).first()))

    @action(detail=True, methods=['post'], url_path='connect-website')
    def connect_website(self, request, pk=None):
        """
        The Install page's single "Connect Website" entry point: detects
        the platform and dispatches to whatever it needs next, so the
        frontend never sees a platform name - see
        installations.start_connection's own docstring for the
        `next_action` shapes this can return.
        """
        business = self.get_object()
        site_url = request.data.get('website_url')
        if not site_url:
            raise ValidationError({'website_url': 'A website address is required.'})
        color = request.data.get('brand_color', '#06b6d4')
        if not isinstance(color, str):
            raise ValidationError({'brand_color': 'Choose a valid colour.'})
        connection = WebsiteConnection.objects.filter(business=business).first()
        if connection and connection.state == 'CONNECTED' and installations.normalize_site(site_url) != connection.site_url:
            raise ValidationError('Disconnect the current website before connecting a different one.')
        try:
            connection, next_action = installations.start_connection(
                business, site_url, color, request.build_absolute_uri('/api/receptionist/oauth/webflow/callback/'))
        except requests.RequestException:
            return Response({'error': 'We could not inspect this website. Check that it is public and the address is correct.'}, status=400)
        return Response({
            'connection_id': str(connection.public_id) if connection else None,
            'status': connection.status if connection else 'NOT_CONNECTED',
            'next_action': next_action,
        })

    @action(detail=True, methods=['post'], url_path='wordpress-connect-start')
    @transaction.atomic
    def wordpress_connect_start(self, request, pk=None):
        """
        Step 1 of pairing a business to an already-installed, still-anonymous
        copy of the generic WordPress plugin: mint a one-time bootstrap
        secret for this business+site, hand it to the (authenticated, owner-
        only) browser, which redirects straight back to the plugin's own
        "Connect to LeadGenius" callback to complete the exchange. Replaces
        the old per-business plugin-zip download - see
        installations.create_pending_connection.
        """
        business = self.get_object()
        site_url = request.data.get('site_url') or business.website_url
        if not site_url:
            raise ValidationError({'site_url': 'A website address is required.'})
        color = request.data.get('brand_color', '#06b6d4')
        if not isinstance(color, str):
            raise ValidationError({'brand_color': 'Choose a valid colour.'})
        connector = installations.get_connector('wordpress')
        connection, bootstrap = connector.start_authorization(business, site_url, color)
        business.website_url = connection.site_url
        business.save(update_fields=['website_url', 'updated_at'])
        return Response({'connection_id': str(connection.public_id), 'bootstrap': bootstrap})

    @action(detail=True, methods=['post'], url_path='webflow-connect-start')
    @transaction.atomic
    def webflow_connect_start(self, request, pk=None):
        """
        Unlike WordPress, there's no plugin to relay through - this just
        returns Webflow's own OAuth authorize URL, and the frontend
        redirects the browser there directly. Everything else (token
        exchange, installing, verifying) happens at the callback below.
        """
        business = self.get_object()
        site_url = request.data.get('site_url') or business.website_url
        if not site_url:
            raise ValidationError({'site_url': 'A website address is required.'})
        color = request.data.get('brand_color', '#06b6d4')
        if not isinstance(color, str):
            raise ValidationError({'brand_color': 'Choose a valid colour.'})
        connector = installations.get_connector('webflow')
        redirect_uri = request.build_absolute_uri('/api/receptionist/oauth/webflow/callback/')
        connection, authorize_url = connector.start_authorization(business, site_url, redirect_uri, color)
        business.website_url = connection.site_url
        business.save(update_fields=['website_url', 'updated_at'])
        return Response({'authorize_url': authorize_url})

    @action(detail=True, methods=['post'], url_path='verify-website')
    def verify_website(self, request, pk=None):
        business = self.get_object()
        connection = get_object_or_404(WebsiteConnection, business=business, state='CONNECTED')
        connector = installations.get_connector(connection.platform)
        try:
            verified = connector.check_installation(connection, request.build_absolute_uri('/').rstrip('/'))
        except requests.RequestException:
            return Response({'error': 'We could not reach the website. Check that it is public, then try again.'}, status=400)
        if not verified:
            return Response({'error': 'The widget was not found on your homepage. Activate the plugin and clear any website cache, then check again.'}, status=400)
        return Response(installations.connection_data(connection))

    @action(detail=True, methods=['post'], url_path='activate-website')
    @transaction.atomic
    def activate_website(self, request, pk=None):
        business = self.get_object()
        Business.objects.select_for_update().get(pk=business.pk)
        connection = get_object_or_404(WebsiteConnection, business=business)
        if connection.state != 'CONNECTED' or not connection.verified_at:
            raise ValidationError('Connect and verify the website first.')
        if not business.knowledge_chunks.exists():
            raise ValidationError('Crawl your website to add business information before activating the chatbot.')
        business.status = 'LIVE'
        business.save(update_fields=['status', 'updated_at'])
        return Response(installations.connection_data(connection))

    @action(detail=True, methods=['patch'], url_path='website-appearance')
    def website_appearance(self, request, pk=None):
        business = self.get_object()
        connection = get_object_or_404(WebsiteConnection, business=business)
        color = request.data.get('brand_color', '')
        if not isinstance(color, str) or not installations.COLOR_RE.fullmatch(color):
            raise ValidationError({'brand_color': 'Choose a valid colour.'})
        connection.brand_color = color
        connection.save(update_fields=['brand_color', 'updated_at'])
        return Response(installations.connection_data(connection))

    @action(detail=True, methods=['post'], url_path='disconnect-website')
    @transaction.atomic
    def disconnect_website(self, request, pk=None):
        business = self.get_object()
        Business.objects.select_for_update().get(pk=business.pk)
        connection = get_object_or_404(WebsiteConnection, business=business)
        installations.get_connector(connection.platform).disconnect(connection)
        return Response(installations.connection_data(connection))


@api_view(['GET'])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def download_wordpress_plugin(request):
    """
    The one static, generic plugin file - same download regardless of which
    business is installing it, since pairing now happens after activation
    via wordpress_connect_start/exchange_connection rather than being baked
    into the file itself.
    """
    response = HttpResponse(installations.build_plugin_archive(), content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="leadgenius-receptionist.zip"'
    response['Cache-Control'] = 'no-store'
    return response


@api_view(['GET'])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def webflow_oauth_callback(request):
    """
    The registered redirect_uri for the Webflow Data Client app - this is
    where the owner's browser lands after clicking Approve (or Deny) on
    Webflow's consent screen. Always redirects back into the dashboard,
    success or failure, reusing the existing ?business=<id>&setup=website
    deep link the Install page already handles (see mounted()'s Stripe-
    redirect handling in receptionist.html, same mechanism).
    """
    connector = installations.get_connector('webflow')
    try:
        connection = connector.resolve_pending_connection(request.GET.get('state', ''))
    except PermissionDenied:
        return redirect('/receptionist.html')

    code = request.GET.get('code', '')
    if request.GET.get('error') or not code:
        WebsiteConnection.objects.filter(pk=connection.pk).update(status='AUTH_FAILED')
    else:
        try:
            connector.handle_callback(connection, {
                'code': code,
                'redirect_uri': request.build_absolute_uri('/api/receptionist/oauth/webflow/callback/'),
                'api_base': request.build_absolute_uri('/').rstrip('/'),
            })
        except PermissionDenied:
            pass  # handle_callback already recorded AUTH_FAILED before raising
    return redirect(f'/receptionist.html?business={connection.business_id}&setup=website')


def authenticate_plugin(request, connection):
    key = request.headers.get('X-LeadGenius-Key', '')
    if len(key) < 32 or len(key) > 128 or not connection.credential_digest or not secrets.compare_digest(installations.digest(key), connection.credential_digest):
        raise PermissionDenied('This website connection is no longer authorized. Reconnect from LeadGenius to restore it.')


class ExchangeSerializer(serializers.Serializer):
    bootstrap = serializers.CharField(max_length=128)
    credential = serializers.RegexField(r'^[A-Za-z0-9_-]{32,128}$')
    site_url = serializers.URLField(max_length=200)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([ConnectionThrottle])
def exchange_connection(request, public_id):
    """
    What the plugin's leadgenius_connect_site() calls. Delegates to the
    connector for `connection.platform` - today that's always
    WordPressConnector, which also walks the connection all the way through
    install+verify in the same call (see handle_callback's docstring).
    """
    serializer = ExchangeSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    connection = get_object_or_404(WebsiteConnection, public_id=public_id)
    connector = installations.get_connector(connection.platform)
    connection = connector.handle_callback(connection, serializer.validated_data)
    return Response({'connected': True, 'connection_id': str(connection.public_id), 'business_id': connection.business_id})


@api_view(['GET', 'DELETE'])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([ConnectionThrottle])
@transaction.atomic
def plugin_connection(request, public_id):
    connection = get_object_or_404(WebsiteConnection, public_id=public_id)
    Business.objects.select_for_update().get(pk=connection.business_id)
    connection.refresh_from_db()
    authenticate_plugin(request, connection)
    if request.method == 'DELETE':
        installations.get_connector(connection.platform).disconnect(connection)
        return Response({'connected': False})
    response = Response({'connected': connection.state == 'CONNECTED'})
    response['Cache-Control'] = 'no-store'
    return response


@api_view(['GET', 'POST'])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def widget_connection(request, public_id):
    connection = get_object_or_404(WebsiteConnection.objects.select_related('business'), public_id=public_id)
    supplied_origin = request.headers.get('Origin', '')
    try:
        matched = supplied_origin and installations.origin(supplied_origin) == installations.origin(connection.site_url)
    except ValidationError:
        matched = False
    if not matched:
        raise PermissionDenied('This widget belongs to another website.')
    enabled = connection.state == 'CONNECTED' and connection.business.status == 'LIVE'
    if request.method == 'POST' and connection.state == 'CONNECTED':
        # The strongest verification signal there is: a real browser just
        # executed the widget script on the origin-matched domain. This has
        # to fire even before the business goes live - activation itself
        # requires verified_at already set, so gating this on `enabled`
        # would make it impossible to ever reach verification this way.
        # Independent of, and stronger than, the homepage-scrape check
        # (WordPressConnector.check_installation), which stays around for
        # instant feedback right after connecting rather than waiting on a
        # real visitor.
        updates = {'last_seen_at': timezone.now()}
        if not connection.verified_at:
            updates['verified_at'] = timezone.now()
            updates['status'] = 'VERIFIED'
        WebsiteConnection.objects.filter(pk=connection.pk, state='CONNECTED').update(**updates)
    response = Response({'enabled': enabled, 'brand_color': connection.brand_color, 'business_id': connection.business_id})
    response['Cache-Control'] = 'no-store'
    return response
