# campaign/tasks_enhanced.py - Enhanced Campaign and AI Tasks

import logging
import requests
from celery import shared_task
from django.conf import settings
from django.utils import timezone
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

from lead.models import Lead
from interaction.models import Interaction
from .models import Campaign, CampaignLead, CampaignStep
from interaction.services import AIMessageGenerator, AutomatedReplyService
from lead.services import DNCSurviceService

logger = logging.getLogger(__name__)


@shared_task
def enrich_lead_task(lead_id):
    """
    Celery task for asynchronous lead enrichment.
    """
    from lead.services import LeadEnrichmentService, LeadScoringService
    
    try:
        lead = Lead.objects.get(id=lead_id)
        lead.status = 'ENRICHING'
        lead.save(update_fields=['status'])
        
        # Enrich the lead
        success = LeadEnrichmentService.enrich_lead(lead)
        
        if success:
            logger.info(f"Lead {lead_id} enriched successfully")
        else:
            logger.warning(f"Lead {lead_id} enrichment partial or failed")
        
        return {'success': success, 'lead_id': lead_id}
    
    except Lead.DoesNotExist:
        logger.error(f"Lead {lead_id} not found")
        return {'success': False, 'error': 'Lead not found'}
    except Exception as e:
        logger.error(f"Lead enrichment failed for {lead_id}: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task
def assign_lead_to_campaign_task(lead_id, campaign_id, sequence_variant='A'):
    """
    Add a lead to a campaign and schedule first message.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        campaign = Campaign.objects.get(id=campaign_id)
        
        # Check DNC
        if DNCSurviceService.check_dnc(email=lead.email, tenant=lead.tenant):
            logger.warning(f"Lead {lead_id} is on DNC list, skipping campaign assignment")
            return {'success': False, 'error': 'Lead is on DNC list'}
        
        # Get the appropriate sequence
        sequence = campaign.sequences.filter(variant=sequence_variant).first()
        if not sequence:
            logger.error(f"No sequence found for campaign {campaign_id} variant {sequence_variant}")
            return {'success': False, 'error': 'Sequence not found'}
        
        # Get first step
        first_step = sequence.steps.filter(step_type='MESSAGE').order_by('order').first()
        if not first_step:
            logger.error(f"No message steps found in sequence")
            return {'success': False, 'error': 'No message steps'}
        
        # Create or update CampaignLead
        campaign_lead, created = CampaignLead.objects.get_or_create(
            campaign=campaign,
            lead=lead,
            defaults={
                'sequence': sequence,
                'current_step': first_step,
                'current_step_order': first_step.order,
                'status': 'ACTIVE',
                'next_scheduled_at': timezone.now()
            }
        )
        
        # Schedule first message
        send_campaign_step_message.delay(campaign_lead.id)
        
        return {'success': True, 'campaign_lead_id': campaign_lead.id}
    
    except Exception as e:
        logger.error(f"Failed to assign lead {lead_id} to campaign {campaign_id}: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task(bind=True)
def send_campaign_step_message(self, campaign_lead_id):
    """
    Send a message for a specific campaign step to a lead.
    """
    try:
        campaign_lead = CampaignLead.objects.select_related(
            'lead', 'campaign', 'current_step'
        ).get(id=campaign_lead_id)
        
        lead = campaign_lead.lead
        step = campaign_lead.current_step
        campaign = campaign_lead.campaign
        
        # Check if lead should still receive messages
        if campaign_lead.status not in ['ACTIVE', 'QUEUED']:
            logger.info(f"CampaignLead {campaign_lead_id} is {campaign_lead.status}, skipping")
            return {'success': False, 'reason': f'Status is {campaign_lead.status}'}
        
        # Check DNC
        if DNCSurviceService.check_dnc(email=lead.email, phone=lead.phone, tenant=lead.tenant):
            campaign_lead.status = 'UNSUBSCRIBED'
            campaign_lead.save()
            return {'success': False, 'reason': 'DNC'}
        
        # Check daily limits
        today = timezone.now().date()
        sent_today = Interaction.objects.filter(
            lead__tenant=lead.tenant,
            direction='OUTBOUND',
            timestamp__date=today
        ).count()
        
        if sent_today >= campaign.daily_limit:
            # Reschedule for tomorrow
            campaign_lead.next_scheduled_at = timezone.now().replace(
                hour=9, minute=0
            ) + timezone.timedelta(days=1)
            campaign_lead.save()
            return {'success': False, 'reason': 'Daily limit reached'}
        
        # Generate personalized message
        subject, message_body = AIMessageGenerator.generate_personalized_message(
            lead=lead,
            template=step.message_template,
            channel=step.channel,
            subject=step.subject
        )
        
        # Send via appropriate channel
        if step.channel == 'EMAIL':
            success = _send_email_via_brevo(
                to_email=lead.email,
                subject=subject,
                html_content=message_body,
                tenant_id=lead.tenant.id,
                first_name=lead.first_name
            )
        elif step.channel == 'SMS':
            success = _send_sms_via_twilio(
                to_phone=lead.phone,
                message=message_body,
                tenant_id=lead.tenant.id
            )
        elif step.channel == 'WHATSAPP':
            success = _send_whatsapp_via_evolution(
                to_phone=lead.phone,
                message=message_body,
                tenant_id=lead.tenant.id
            )
        else:
            success = False
            logger.warning(f"Unsupported channel: {step.channel}")
        
        # Log interaction
        interaction = Interaction.objects.create(
            lead=lead,
            campaign=campaign,
            campaign_step=step,
            direction='OUTBOUND',
            channel=step.channel,
            subject=subject,
            message_text=message_body,
            is_success=success,
            is_delivered=success
        )
        
        if success:
            # Update counters
            lead.update_engagement('sent')
            campaign_lead.total_sent += 1
            step.total_sent += 1
            campaign.total_sent += 1
            
            # Move to next step
            next_step = campaign_lead.sequence.steps.filter(
                order__gt=step.order
            ).order_by('order').first()
            
            if next_step:
                # Calculate next send time based on delays
                if next_step.step_type == 'DELAY':
                    delay = timezone.timedelta(
                        days=next_step.delay_days,
                        hours=next_step.delay_hours
                    )
                    campaign_lead.next_scheduled_at = timezone.now() + delay
                    campaign_lead.current_step = next_step
                    campaign_lead.current_step_order = next_step.order
                else:
                    campaign_lead.next_scheduled_at = timezone.now() + timezone.timedelta(days=2)
                    campaign_lead.current_step = next_step
                    campaign_lead.current_step_order = next_step.order
                
                campaign_lead.save()
                
                # Schedule next message
                send_campaign_step_message.apply_async(
                    args=[campaign_lead.id],
                    eta=campaign_lead.next_scheduled_at
                )
            else:
                # Campaign completed for this lead
                campaign_lead.status = 'COMPLETED'
                campaign_lead.completed_at = timezone.now()
                campaign_lead.save()
            
            step.save()
            campaign.save()
            
            # Send real-time update to dashboard
            _send_dashboard_update(lead.tenant.id, {
                'type': 'message_sent',
                'lead_id': lead.id,
                'lead_name': lead.get_full_name(),
                'campaign_name': campaign.name,
                'channel': step.channel
            })
        
        return {'success': success, 'interaction_id': interaction.id}
    
    except Exception as e:
        logger.error(f"Failed to send campaign message for CampaignLead {campaign_lead_id}: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task
def process_inbound_message_task(interaction_id):
    """
    Process an inbound message with AI and take autonomous actions.
    """
    try:
        interaction = Interaction.objects.get(id=interaction_id)
        
        # Use AI to handle the message
        action_taken = AutomatedReplyService.handle_inbound_message(interaction)
        
        if action_taken:
            logger.info(f"Automated action taken for interaction {interaction_id}")
            
            # Send real-time update
            _send_dashboard_update(interaction.lead.tenant.id, {
                'type': 'reply_received',
                'lead_id': interaction.lead.id,
                'lead_name': interaction.lead.get_full_name(),
                'ai_sentiment': interaction.ai_sentiment,
                'ai_intent': interaction.ai_intent,
                'meeting_booked': interaction.meeting_booked
            })
        
        return {'success': True, 'action_taken': action_taken}
    
    except Exception as e:
        logger.error(f"Failed to process inbound message {interaction_id}: {str(e)}")
        return {'success': False, 'error': str(e)}


# ═══════════════════════════════════════════════════════════════
# HELPER FUNCTIONS FOR SENDING MESSAGES
# ═══════════════════════════════════════════════════════════════

def _send_email_via_brevo(to_email, subject, html_content, tenant_id, first_name=""):
    """Send email via Brevo API."""
    api_key = settings.BREVO_MASTER_API_KEY
    
    payload = {
        "sender": {"name": "LeadGenius", "email": settings.DEFAULT_FROM_EMAIL},
        "to": [{"email": to_email, "name": first_name}],
        "subject": subject,
        "htmlContent": html_content,
        "params": {"tenant_id": tenant_id}
    }
    headers = {"api-key": api_key, "Content-Type": "application/json"}
    
    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            json=payload,
            headers=headers,
            timeout=10
        )
        return response.status_code == 201
    except Exception as e:
        logger.error(f"Brevo email send failed: {str(e)}")
        return False


def _send_sms_via_twilio(to_phone, message, tenant_id):
    """Send SMS via Twilio."""
    # Placeholder - implement with Twilio SDK
    logger.info(f"SMS to {to_phone}: {message[:50]}...")
    return True


def _send_whatsapp_via_evolution(to_phone, message, tenant_id):
    """Send WhatsApp via Evolution API."""
    # Placeholder - implement with Evolution API
    logger.info(f"WhatsApp to {to_phone}: {message[:50]}...")
    return True


def _send_dashboard_update(tenant_id, data):
    """Send real-time update to dashboard via WebSocket."""
    try:
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f'dashboard_{tenant_id}',
            {
                'type': 'send_realtime_update',
                'update_type': data.get('type'),
                'message': data
            }
        )
    except Exception as e:
        logger.error(f"Failed to send dashboard update: {str(e)}")
