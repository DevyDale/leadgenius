"""
Shared security primitives used across every connector: one-way hashing of
secrets at rest, reversible encryption for secrets a connector needs the
plaintext of again later, and canonicalizing site URLs so string comparisons
(domain binding, Origin checks) can't be fooled by case/port/trailing-slash
tricks.
"""
import hashlib
import re
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from rest_framework.exceptions import ValidationError

COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def digest(secret):
    return hashlib.sha256(secret.encode('utf-8')).hexdigest()


@lru_cache(maxsize=1)
def _fernet():
    key = settings.CREDENTIAL_ENCRYPTION_KEY
    if not key:
        raise RuntimeError(
            'CREDENTIAL_ENCRYPTION_KEY is not set - required to store an OAuth '
            'connector credential. Generate one with Fernet.generate_key().'
        )
    return Fernet(key.encode('utf-8') if isinstance(key, str) else key)


def encrypt_secret(plaintext):
    """For secrets a connector needs the plaintext of again (an OAuth access
    token), unlike WordPress's credential which is only ever compared via
    digest() and never needed back in cleartext."""
    return _fernet().encrypt(plaintext.encode('utf-8')).decode('ascii')


def decrypt_secret(ciphertext):
    try:
        return _fernet().decrypt(ciphertext.encode('utf-8')).decode('utf-8')
    except InvalidToken:
        raise ValueError('Could not decrypt this credential - it may have been encrypted with a different key.')


def normalize_site(value):
    if not isinstance(value, str) or len(value) > 200:
        raise ValidationError({'website_url': 'Enter your website address.'})
    try:
        parts = urlsplit(value.strip())
        # A full stop copied from a sentence ('https://example.com.') is the same site.
        parts = parts._replace(netloc=re.sub(r'\.+(?=(:\d+)?$)', '', parts.netloc))
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError()
        if parts.port not in (None, 80, 443):
            raise ValueError()
        hostname = parts.hostname.encode('idna').decode('ascii').lower()
        if ':' in hostname:
            hostname = '[' + hostname + ']'
        default_port = 443 if parts.scheme == 'https' else 80
        netloc = hostname + (f':{parts.port}' if parts.port and parts.port != default_port else '')
        return urlunsplit((parts.scheme.lower(), netloc, parts.path.rstrip('/'), '', ''))
    except (ValueError, UnicodeError):
        raise ValidationError({'website_url': 'Enter your public website address, like https://yourbusiness.com - without a port number (such as :5501), a login, or anything after ? or #.'})


def origin(url):
    p = urlsplit(normalize_site(url))
    return urlunsplit((p.scheme, p.netloc, '', '', ''))
