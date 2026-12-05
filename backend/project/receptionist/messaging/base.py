"""
The channel adapter contract (docs/OMNICHANNEL.md §2).

An adapter is the only place that knows a provider: its webhook format and
signature, its send API and its error codes. The engine (inbound.py,
outbound.py, policy.py) works only with the normalised types below.

Sending errors are classified so a message is never sent twice:
* ProviderError(retryable=True)  - the provider did not accept the request
  (could not connect, 429, 5xx). Safe to try again.
* ProviderError(retryable=False) - the provider refused it (bad number,
  outside the reply window, bad credentials). Not retried.
* AmbiguousSend                  - the request may have reached the provider
  but no answer came back (read timeout, connection dropped). Never retried
  automatically; the message is marked UNKNOWN for a person to check.
"""
import hashlib
import hmac
import logging
from dataclasses import dataclass, field
from datetime import datetime

import requests

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20


class SignatureError(Exception):
    """The webhook request is not provably from the provider."""


class ProviderError(Exception):
    def __init__(self, message, retryable=False, code='', status=None):
        super().__init__(message)
        self.message, self.retryable, self.code, self.status = message, retryable, code, status


class AmbiguousSend(Exception):
    """The provider may or may not have accepted the message."""


class ConfigError(Exception):
    def __init__(self, fields):
        super().__init__('Invalid channel settings')
        self.fields = fields


@dataclass
class InboundAttachment:
    filename: str
    content_type: str
    content: bytes = None          # present when the provider sent the file in the webhook
    external_ref: str = ''         # provider media id to fetch later
    size: int = 0


@dataclass
class InboundMessage:
    external_id: str
    sender: str                    # the customer's address on this channel, normalised
    text: str = ''
    sender_name: str = ''
    subject: str = ''
    thread_refs: list = field(default_factory=list)   # e.g. email In-Reply-To + References
    attachments: list = field(default_factory=list)
    sent_at: datetime = None
    metadata: dict = field(default_factory=dict)


@dataclass
class StatusUpdate:
    external_id: str
    status: str                    # SENT | DELIVERED | READ | FAILED
    error: str = ''
    at: datetime = None


@dataclass
class Outbound:
    """What the engine asks an adapter to send."""
    to: str
    text: str
    subject: str = ''
    in_reply_to: str = ''
    references: list = field(default_factory=list)
    attachments: list = field(default_factory=list)   # MessageAttachment rows
    template: dict = None          # {'name', 'language', 'parameters'} - WhatsApp
    message_id: str = ''           # our own id for the message (email Message-ID)


@dataclass
class SendResult:
    external_id: str
    metadata: dict = field(default_factory=dict)


@dataclass
class Field:
    name: str
    label: str
    required: bool = True
    help: str = ''
    secret: bool = False


def hmac_hex(key, message, digest=hashlib.sha256):
    if isinstance(key, str):
        key = key.encode('utf-8')
    if isinstance(message, str):
        message = message.encode('utf-8')
    return hmac.new(key, message, digest).hexdigest()


def safe_equal(a, b):
    return hmac.compare_digest((a or '').encode('utf-8'), (b or '').encode('utf-8'))


def http(method, url, **kwargs):
    """One provider HTTP call with error classification (see module doc).
    Returns the response for 2xx; raises otherwise. Never logs credentials."""
    kwargs.setdefault('timeout', (CONNECT_TIMEOUT, READ_TIMEOUT))
    try:
        response = requests.request(method, url, **kwargs)
    except (requests.exceptions.ConnectTimeout, requests.exceptions.InvalidURL) as exc:
        raise ProviderError('Could not reach the provider.', retryable=True, code='unreachable') from exc
    except requests.exceptions.ConnectionError as exc:
        # Name resolution / refused before anything was sent is safe to retry;
        # a connection dropped after sending is not.
        text = str(exc)
        if any(s in text for s in ('NewConnectionError', 'Name or service not known', 'nodename nor servname',
                                    'Connection refused', 'Failed to resolve')):
            raise ProviderError('Could not reach the provider.', retryable=True, code='unreachable') from exc
        raise AmbiguousSend('The connection to the provider dropped before it answered.') from exc
    except requests.exceptions.ReadTimeout as exc:
        raise AmbiguousSend('The provider did not answer in time.') from exc
    if response.status_code == 429:
        raise ProviderError('The provider is rate limiting this account. It will be retried.', retryable=True,
                            code='rate_limited', status=429)
    if response.status_code >= 500:
        raise ProviderError(f'The provider had an error ({response.status_code}). It will be retried.', retryable=True,
                            code='provider_error', status=response.status_code)
    if response.status_code >= 400:
        raise ProviderError(_provider_message(response), retryable=False, code='rejected', status=response.status_code)
    return response


def host_allowed(url, suffixes):
    """Media is only fetched from the provider's own hosts (no server-side
    request to an address a payload chose)."""
    from urllib.parse import urlsplit
    parts = urlsplit(url or '')
    host = (parts.hostname or '').lower()
    return parts.scheme == 'https' and not parts.username and any(host == s.lstrip('.') or host.endswith(s)
                                                                   for s in suffixes)


def _provider_message(response):
    """A short, credential-free description of a provider refusal."""
    try:
        body = response.json()
    except ValueError:
        body = {}
    message = ''
    if isinstance(body, dict):
        err = body.get('error')
        if isinstance(err, dict):
            message = err.get('error_user_msg') or err.get('message') or ''
        elif isinstance(err, str):
            message = err
        message = message or body.get('message') or ''
    if response.status_code in (401, 403):
        return 'The provider refused the credentials. Check them in channel settings.'
    return (str(message)[:200] or f'The provider refused the request ({response.status_code}).')


class ChannelAdapter:
    provider = ''
    channel_type = ''
    label = ''
    docs_url = ''
    requirements = ()               # what the owner needs before connecting
    config_fields = ()
    secret_fields = ()
    capabilities = {}
    reply_window_hours = None       # provider's customer-service window, if any
    max_text_length = 4096
    statuses = ('SENT',)            # delivery statuses this provider reports
    webhook_paths = ('',)           # sub-paths of the channel webhook URL

    # ── connection ──
    def clean(self, config, secrets):
        """(config, secrets, external_channel_id) or raise ConfigError({field: message})."""
        errors, clean_config, clean_secrets = {}, {}, {}
        for f in self.config_fields:
            value = str((config or {}).get(f.name) or '').strip()
            if f.required and not value:
                errors[f.name] = f'{f.label} is required.'
            clean_config[f.name] = value[:255]
        for f in self.secret_fields:
            value = str((secrets or {}).get(f.name) or '').strip()
            if value:
                clean_secrets[f.name] = value[:2000]
        if errors:
            raise ConfigError(errors)
        return clean_config, clean_secrets, self.external_channel_id(clean_config)

    def external_channel_id(self, config):
        return ''

    def test_connection(self, channel, secrets):
        """{'ok': bool, 'detail': str} from a real, read-only provider call."""
        raise NotImplementedError

    # ── webhooks ──
    def handle_get(self, channel, secrets, request):
        return None

    def verify(self, channel, secrets, request, path):
        raise NotImplementedError

    def parse(self, channel, request, path):
        """A list of InboundMessage / StatusUpdate."""
        raise NotImplementedError

    def event_key(self, event):
        return f'{type(event).__name__}:{event.external_id}:{getattr(event, "status", "")}'

    def ok_response(self, path):
        from django.http import HttpResponse
        return HttpResponse('ok', content_type='text/plain')

    # ── sending ──
    def send(self, channel, secrets, outbound):
        raise NotImplementedError

    def fetch_attachment(self, channel, secrets, ref):
        """(bytes, content_type, filename) for a provider media reference."""
        raise ProviderError('This channel does not provide files to download.')

    def describe(self):
        return {
            'provider': self.provider, 'channel_type': self.channel_type, 'label': self.label,
            'docs_url': self.docs_url, 'requirements': list(self.requirements),
            'config_fields': [{'name': f.name, 'label': f.label, 'required': f.required, 'help': f.help}
                              for f in self.config_fields],
            'secret_fields': [{'name': f.name, 'label': f.label, 'required': f.required, 'help': f.help}
                              for f in self.secret_fields],
            'capabilities': dict(self.capabilities), 'reply_window_hours': self.reply_window_hours,
            'statuses': list(self.statuses), 'max_text_length': self.max_text_length,
        }
