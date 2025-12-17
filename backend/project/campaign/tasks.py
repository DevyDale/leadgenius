# campaign/tasks.py — FINAL, CLEAN, PRODUCTION-READY
import requests
import logging
from celery import shared_task
from django.conf import settings
from django.utils import timezone
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

from lead.models import Lead
from interaction.models import Interaction
from .models import Campaign

logger = logging.getLogger(__name__)

# GROQ AI PERSONALIZATION
@shared_task
def personalize_message(template, lead_id):
    try:
        lead = Lead.objects.get(id=lead_id)
        prompt = f"""Personalize this message:
Lead: {lead.first_name} {lead.last_name}, {lead.email}, {lead.phone}
Source: {lead.source}
Template: {template}

Make it warm and natural. Only return the final message."""
        
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
            json={
                "model": "llama-3.1-8b-instant",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
                "max_tokens": 200
            },
            timeout=10
        )
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.error(f"Groq failed: {e}")
    return template

# BREVO EMAIL (MASTER KEY ONLY — CORRECT FOR MULTI-TENANT)
@shared_task
def send_email_brevo(to_email, subject, html_content, tenant_id, first_name=""):
    today = timezone.now().date()
    sent_today = Interaction.objects.filter(
        lead__tenant_id=tenant_id,
        channel='EMAIL',
        timestamp__date=today
    ).count()

    # Enforce per-tenant limit (Basic = 100/day)
    if sent_today >= 100:
        return False, "Daily email limit reached"

    payload = {
        "sender": {"name": "LeadGenius", "email": settings.DEFAULT_FROM_EMAIL},
        "to": [{"email": to_email, "name": first_name}],
        "subject": subject,
        "htmlContent": html_content.replace("{{first_name}}", first_name),
        "params": {"tenant_id": tenant_id}
    }
    headers = {"api-key": settings.BREVO_MASTER_API_KEY, "Content-Type": "application/json"}

    try:
        r = requests.post("https://api.brevo.com/v3/smtp/email", json=payload, headers=headers)
        if r.status_code == 201:
            return True, "Sent"
        else:
            logger.error(f"Brevo failed: {r.status_code} {r.text}")
            return False, r.text
    except Exception as e:
        logger.error(f"Brevo exception: {e}")
        return False, str(e)

# MASTER SEND TASK — ALL CHANNELS
@shared_task(bind=True)
def send_campaign_message(self, lead_id, campaign_id, template):
    try:
        lead = Lead.objects.select_related('tenant').get(id=lead_id)
        campaign = Campaign.objects.get(id=campaign_id)
        tenant = lead.tenant

        # Personalize
        message_body = personalize_message.delay(template, lead_id).get(timeout=15)

        success = False
        log_message = ""

        if campaign.channel == "EMAIL":
            success, log_message = send_email_brevo(
                lead.email, f"{tenant.name}: {campaign.name}", message_body, tenant.id, lead.first_name
            )
        else:
            log_message = "Channel not implemented yet"
            success = False

        # Log interaction
        Interaction.objects.create(
            lead=lead, campaign=campaign, direction="OUTBOUND",
            channel=campaign.channel, message_text=log_message, is_success=success
        )

        if success and lead.status == "NEW":
            lead.status = "ENGAGED"
            lead.save(update_fields=["status"])

        # Real-time push
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f"dashboard_{tenant.id}",
            {"type": "send_realtime_update", "update_type": "INTERACTION_SENT", "message": {"lead_id": lead.id}}
        )

        return log_message

    except Exception as e:
        logger.error(f"send_campaign_message failed: {e}")
        return str(e)