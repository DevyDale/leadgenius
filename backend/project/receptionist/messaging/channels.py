"""
Connecting and managing channels (docs/OMNICHANNEL.md §13).

* Owners/admins only (enforced by the views).
* Secrets are write-only: accepted on create/update, encrypted, never sent
  back - the API says which secrets are stored, never their values.
* The connection test is a real, read-only provider call. A channel is
  CONNECTED only after it passed; with secrets missing it stays
  AWAITING_CREDENTIALS; a failed test is ERROR with the provider's reason.
* "Working" (messages_verified) is only claimed after a real message has been
  both received and sent on the channel - not because settings were saved.
"""
import secrets as _secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Channel
from . import credentials, registry
from .base import AmbiguousSend, ConfigError, ProviderError
from .urls import webhook_url


class ChannelError(Exception):
    def __init__(self, message, fields=None, status=400):
        super().__init__(message)
        self.message, self.fields, self.status = message, fields or {}, status


def website_channel(business):
    """The website chat: built in, no Channel row."""
    from ..models import WebsiteConnection
    connection = WebsiteConnection.objects.filter(business=business).first()
    connected = bool(connection and connection.verified_at)
    return {'id': None, 'channel_type': 'WEBSITE', 'provider': 'website', 'name': 'Website chat',
            'status': 'CONNECTED' if business.status == 'LIVE' else 'AWAITING_CREDENTIALS',
            'status_detail': ('Live on your website.' if business.status == 'LIVE'
                              else 'Install the chat widget and go live to start receiving chats.'),
            'built_in': True, 'website_connected': connected, 'integration': 'live' if business.status == 'LIVE' else 'not_live'}


def integration_state(channel):
    if channel.status == 'CONNECTED' and channel.last_inbound_at and channel.last_outbound_at:
        return 'messages_verified'
    return {'CONNECTED': 'connected_untested', 'AWAITING_CREDENTIALS': 'awaiting_credentials',
            'ERROR': 'error', 'DISABLED': 'disconnected'}[channel.status]


def serialize(channel, manager, request=None):
    adapter = registry.get(channel.provider)
    data = {
        'id': channel.pk, 'channel_type': channel.channel_type, 'provider': channel.provider,
        'provider_label': adapter.label if adapter else channel.provider, 'name': channel.name,
        'status': channel.status, 'integration': integration_state(channel),
        'health': {'ok': (channel.health or {}).get('ok'), 'checked_at': (channel.health or {}).get('checked_at'),
                   # The provider's own wording (account names, domains) is for owners/admins.
                   **({'detail': (channel.health or {}).get('detail', '')} if manager else {})},
        'ai_enabled': channel.ai_enabled,
        'location': {'id': channel.business_location_id, 'name': channel.business_location.name}
        if channel.business_location_id else None,
        'department': {'id': channel.department_id, 'name': channel.department.name} if channel.department_id else None,
        'last_inbound_at': channel.last_inbound_at.isoformat() if channel.last_inbound_at else None,
        'last_outbound_at': channel.last_outbound_at.isoformat() if channel.last_outbound_at else None,
        'last_success_at': channel.last_success_at.isoformat() if channel.last_success_at else None,
        'created_at': channel.created_at.isoformat(),
    }
    if manager:
        data.update({
            'config': dict(channel.config or {}),
            'secrets_stored': list(channel.credential_keys or []),
            'default_assignee': ({'id': channel.default_assignee_id, 'name': channel.default_assignee.get_full_name()
                                  or channel.default_assignee.username} if channel.default_assignee_id else None),
            'last_error': channel.last_error,
            'last_error_at': channel.last_error_at.isoformat() if channel.last_error_at else None,
            'webhooks': {sub or 'main': webhook_url(channel, sub, request) for sub in (adapter.webhook_paths if adapter else ())},
        })
    return data


def _missing_secrets(adapter, channel):
    stored = set(channel.credential_keys or [])
    return [f.label for f in adapter.secret_fields if f.required and f.name not in stored]


def run_test(channel):
    """Real read-only provider call; updates status and health. Returns the health dict."""
    adapter = registry.get(channel.provider)
    now = timezone.now()
    missing = _missing_secrets(adapter, channel)
    if missing:
        health = {'ok': False, 'detail': f'Add: {", ".join(missing)}.', 'checked_at': now.isoformat()}
        channel.status = 'AWAITING_CREDENTIALS'
    else:
        try:
            result = adapter.test_connection(channel, credentials.read(channel))
        except (ProviderError, AmbiguousSend) as exc:
            result = {'ok': False, 'detail': getattr(exc, 'message', str(exc))}
        except Exception:
            result = {'ok': False, 'detail': 'The connection test failed unexpectedly.'}
        health = {'ok': bool(result.get('ok')), 'detail': str(result.get('detail', ''))[:300], 'checked_at': now.isoformat()}
        channel.status = 'CONNECTED' if health['ok'] else 'ERROR'
        if health['ok']:
            channel.last_success_at = now
        else:
            channel.last_error, channel.last_error_at = health['detail'], now
    channel.health = health
    channel.save(update_fields=['status', 'health', 'last_success_at', 'last_error', 'last_error_at', 'updated_at'])
    return health


def _routing(business, data, channel):
    from ..models import BusinessLocation, Department
    from .. import roles
    from django.contrib.auth import get_user_model
    errors = {}
    if 'location' in data:
        lid = data.get('location')
        channel.business_location = (BusinessLocation.objects.filter(business=business, pk=lid).first() if lid else None)
        if lid and channel.business_location is None:
            errors['location'] = 'Choose one of this business\'s locations.'
    if 'department' in data:
        did = data.get('department')
        channel.department = Department.objects.filter(business=business, pk=did).first() if did else None
        if did and channel.department is None:
            errors['department'] = 'Choose one of this business\'s departments.'
    if 'default_assignee' in data:
        uid = data.get('default_assignee')
        user = get_user_model().objects.filter(pk=uid).first() if uid else None
        if uid and (user is None or roles.business_role(user, business) is None):
            errors['default_assignee'] = 'Choose a member of this business.'
        channel.default_assignee = user
    if 'ai_enabled' in data:
        channel.ai_enabled = bool(data.get('ai_enabled'))
    if 'name' in data:
        name = str(data.get('name') or '').strip()[:100]
        if not name:
            errors['name'] = 'Give the channel a name.'
        channel.name = name
    return errors


def create(business, user, data):
    adapter = registry.get(str(data.get('provider') or ''))
    if adapter is None:
        raise ChannelError('Choose one of the available providers.', {'provider': 'Unknown provider.'})
    try:
        config, secrets, external = adapter.clean(data.get('config') or {}, data.get('secrets') or {})
    except ConfigError as exc:
        raise ChannelError('Please check the highlighted fields.', exc.fields)
    channel = Channel(business=business, channel_type=adapter.channel_type, provider=adapter.provider,
                      name=adapter.label, config=config, external_channel_id=external, created_by=user)
    if adapter.provider.startswith('meta_'):
        channel.config['verify_token'] = _secrets.token_urlsafe(18)
    errors = _routing(business, data, channel)
    if errors:
        raise ChannelError('Please check the highlighted fields.', errors)
    credentials.store(channel, secrets, keep_existing=False)
    try:
        with transaction.atomic():
            channel.save()
    except IntegrityError:
        raise ChannelError('This account is already connected to a business in LeadGenius.', status=409)
    run_test(channel)
    return channel


def update(channel, data):
    adapter = registry.get(channel.provider)
    retest = False
    if 'config' in data or 'secrets' in data:
        merged = {**(channel.config or {}), **(data.get('config') or {})}
        try:
            config, secrets, external = adapter.clean(merged, data.get('secrets') or {})
        except ConfigError as exc:
            raise ChannelError('Please check the highlighted fields.', exc.fields)
        if channel.config.get('verify_token'):
            config['verify_token'] = channel.config['verify_token']
        channel.config, channel.external_channel_id = config, external
        if secrets:
            credentials.store(channel, secrets)
        retest = True
    errors = _routing(channel.business, data, channel)
    if errors:
        raise ChannelError('Please check the highlighted fields.', errors)
    if channel.status == 'DISABLED':
        channel.status, channel.disconnected_at, retest = 'AWAITING_CREDENTIALS', None, True
    try:
        with transaction.atomic():
            channel.save()
    except IntegrityError:
        raise ChannelError('This account is already connected to a business in LeadGenius.', status=409)
    if retest:
        run_test(channel)
    return channel


def disconnect(channel):
    """Stops receiving and sending; deletes the stored secrets. Conversations stay."""
    credentials.clear(channel)
    channel.status, channel.disconnected_at = 'DISABLED', timezone.now()
    channel.health = {'ok': False, 'detail': 'Disconnected.', 'checked_at': timezone.now().isoformat()}
    channel.save()
    return channel
