"""
Django's side of Web Push: it owns PushSubscription rows and decides who
to notify, but the actual delivery (signing with the VAPID private key,
talking to the browser's push service) happens in the separate LeadPulse
service - see receptionist/tasks.py for the "when" and leadpulse/app.py
for the "how".
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class TransientPushError(Exception):
    pass


def dispatch_push(subscription, payload, urgency=None):
    """
    POSTs one Web Push message to LeadPulse for delivery. Returns True/False.

    Sets the Web Push "Urgency" header (RFC 8030) for CRITICAL/HIGH so the
    push service (FCM etc.) prioritizes immediate delivery over its default
    battery-saving batched delivery - without this, "within seconds" isn't
    reliable even though everything on our side is instant.
    """
    body = {
        "subscription": {
            "endpoint": subscription.endpoint,
            "keys": {"p256dh": subscription.p256dh_key, "auth": subscription.auth_key},
        },
        "payload": payload,
    }
    if urgency in ("CRITICAL", "HIGH"):
        body["headers"] = {"Urgency": "high"}

    try:
        response = requests.post(f"{settings.LEADPULSE_URL}/notify", json=body, timeout=10)
        if response.status_code in (404, 410):
            subscription.delete()
            return False
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientPushError(f'Push service returned {response.status_code}')
        if response.status_code != 200:
            logger.warning('Push rejected for subscription %s: HTTP %s', subscription.id, response.status_code)
        return response.status_code == 200
    except requests.RequestException as exc:
        raise TransientPushError("Push service unavailable") from exc
