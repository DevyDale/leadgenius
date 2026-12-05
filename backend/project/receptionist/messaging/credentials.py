"""Channel secrets: Fernet-encrypted JSON (installations/security.py), decrypted
only inside adapters at the moment of use. Never logged or returned."""
import json

from ..installations import security


def store(channel, secrets, keep_existing=True):
    """Merge `secrets` (only non-empty values) into the channel's encrypted
    credentials. Does not save."""
    current = read(channel) if keep_existing else {}
    current.update({k: v for k, v in (secrets or {}).items() if v})
    channel.credentials_encrypted = security.encrypt_secret(json.dumps(current)) if current else ''
    channel.credential_keys = sorted(current)


def read(channel):
    if not channel.credentials_encrypted:
        return {}
    return json.loads(security.decrypt_secret(channel.credentials_encrypted))


def clear(channel):
    channel.credentials_encrypted = ''
    channel.credential_keys = []
