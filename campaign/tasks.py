# campaign/tasks.py

from celery import shared_task
from django.core.mail import send_mail
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from lead.models import Lead
from interaction.models import Interaction
from .models import Campaign

@shared_task(bind=True)
def send_campaign_message(self, lead_id, campaign_id, message_body):
    """
    Autonomous task to send an email for a campaign and log the interaction.
    Reports the success/failure back to the real-time dashboard.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        campaign = Campaign.objects.get(id=campaign_id)
        tenant_id = str(campaign.tenant.id)

        # 1. Send the Email
        send_mail(
            subject=f"Campaign: {campaign.name}",
            message=message_body,
            from_email='noreply@project.com',
            recipient_list=[lead.email],
            fail_silently=False,
        )
        success = True
        log_message = f"Email sent to {lead.email}"

    except Lead.DoesNotExist:
        success = False
        log_message = f"Lead {lead_id} not found."
    except Exception as e:
        success = False
        log_message = f"Email send failed for {lead.email}: {e}"
        
    # 2. Log the Interaction
    Interaction.objects.create(
        lead=lead,
        campaign=campaign,
        direction='OUTBOUND',
        channel='EMAIL',
        message_text=log_message,
        is_success=success
    )

    # 3. Update Lead Status (if successful)
    if success and lead.status == 'NEW':
        lead.status = 'ENGAGED'
        lead.save(update_fields=['status'])

    # 4. Push Real-time Update to Dashboard (via Django Channels)
    channel_layer = get_channel_layer()
    async_to_sync(channel_layer.group_send)(
        f'dashboard_{tenant_id}',
        {
            'type': 'send_realtime_update',
            'update_type': 'INTERACTION_SENT',
            'message': {
                'lead_id': lead.id,
                'status': lead.status,
                'interaction': log_message,
                'success': success,
            }
        }
    )
    
    return log_message

@shared_task
def assign_new_lead_to_campaign(lead_id):
    """
    Placeholder task triggered by the signal in lead/signals.py.
    Phase 1: Simply assigns the lead to the first active campaign.
    Phase 2: Will use AI to determine the best initial campaign.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        # Find an active campaign belonging to the same tenant
        campaign = Campaign.objects.filter(tenant=lead.tenant, status='ACTIVE').first()
        
        if campaign:
            campaign.leads.add(lead)
            
            # Immediately queue the first message
            send_campaign_message.delay(lead.id, campaign.id, campaign.message_template)
            return f"Lead {lead_id} assigned to Campaign {campaign.id} and message queued."
            
        return f"Lead {lead_id} created but no active campaign found."
        
    except Lead.DoesNotExist:
        return "Lead not found."