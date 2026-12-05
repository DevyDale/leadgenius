"""Provider adapters by id. Only providers with a working adapter are listed."""
_ADAPTERS = {}
_LOADED = False


def register(adapter_cls):
    adapter = adapter_cls()
    _ADAPTERS[adapter.provider] = adapter
    return adapter_cls


def get(provider):
    _load()
    return _ADAPTERS.get(provider)


def all_adapters():
    _load()
    return list(_ADAPTERS.values())


def for_type(channel_type):
    return [a for a in all_adapters() if a.channel_type == channel_type]


def _load():
    # A flag, not "is anything registered": importing one adapter module
    # directly registers only that one.
    global _LOADED
    if _LOADED:
        return
    from . import email_mailgun, meta, sms_twilio  # noqa: F401  (registration)
    _LOADED = True
