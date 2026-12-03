import requests
from .outbound_webhook_models import OutboundWebhook
from django.utils import timezone
import hmac
import hashlib
import json

def trigger_outbound_webhooks(event, tenant, payload):
    """
    Trigger all active outbound webhooks for a tenant and event.
    """
    webhooks = OutboundWebhook.objects.filter(tenant=tenant, event=event, is_active=True)
    for webhook in webhooks:
        headers = {'Content-Type': 'application/json'}
        if webhook.secret:
            # Sign the payload
            signature = hmac.new(
                webhook.secret.encode(),
                json.dumps(payload, sort_keys=True).encode(),
                hashlib.sha256
            ).hexdigest()
            headers['X-Webhook-Signature'] = signature
        try:
            requests.post(webhook.url, json=payload, headers=headers, timeout=5)
        except Exception as e:
            # Optionally log the error
            pass
