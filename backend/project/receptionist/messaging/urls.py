"""Public webhook URLs for a channel (shown to the owner during set-up)."""
from django.conf import settings


def webhook_path(channel, sub=''):
    path = f'/api/channels/webhooks/{channel.provider}/{channel.webhook_key}/'
    return path + (f'{sub}/' if sub else '')


def webhook_url(channel, sub='', request=None):
    path = webhook_path(channel, sub)
    if settings.PUBLIC_WEBHOOK_BASE_URL:
        return settings.PUBLIC_WEBHOOK_BASE_URL + path
    if request is not None:
        return request.build_absolute_uri(path)
    return path
