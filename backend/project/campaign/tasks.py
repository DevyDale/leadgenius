# campaign/tasks.py
#
# The real send/sequence engine. Functions are @shared_task-decorated so a
# Celery worker could pick them up asynchronously in production, but every
# call site in this codebase calls them as plain functions - no worker
# process runs in this environment, and a bare function call still executes
# immediately in-process either way. Scheduling a *future* step used to go
# through Celery's own eta scheduling (.apply_async(eta=...)), which needs
# a live worker+beat process to ever fire - since neither runs here,
# "due" CampaignLeads are instead picked up by process_due_campaign_leads,
# which the Campaigns page calls on load and via a manual button.
#
# Email is the only channel with a real, configured send provider
# (Klaviyo) in this environment - see UNSUPPORTED_CHANNELS below.
import logging
from datetime import timedelta

from celery import shared_task
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
from django.db.models import F
from django.utils import timezone

from accounts.models import Tenant
from lead.models import Lead
from interaction.models import Interaction
from .models import Campaign, CampaignLead, CampaignStep

logger = logging.getLogger(__name__)

UNSUPPORTED_CHANNELS = {'SMS', 'WHATSAPP', 'LINKEDIN', 'VOICE'}


def _push_dashboard_update(tenant_id, update_type, message):
    """Best-effort real-time push - never blocks or fails the caller."""
    try:
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(f'dashboard_{tenant_id}', {
            'type': 'send_realtime_update', 'update_type': update_type, 'message': message,
        })
    except Exception as e:
        logger.warning(f"Realtime push skipped: {e}")


def _outbound_refusal(tenant):
    from receptionist.platform.entitlements import outbound_error
    return outbound_error(tenant)


@shared_task
def assign_lead_to_campaign(lead_id, campaign_id, sequence_variant='A'):
    """Adds a lead to a campaign's sequence and sends its first MESSAGE step right away."""
    from lead.services import DNCSurviceService

    lead = Lead.objects.get(id=lead_id)
    campaign = Campaign.objects.get(id=campaign_id)

    outbound_refusal = _outbound_refusal(campaign.tenant)
    if outbound_refusal:
        return {'success': False, 'error': outbound_refusal}

    if DNCSurviceService.check_dnc(email=lead.email, phone=lead.phone, tenant=lead.tenant):
        return {'success': False, 'error': 'This lead is on the Do Not Contact list.'}

    sequence = campaign.sequences.filter(variant=sequence_variant).first()
    if not sequence:
        return {'success': False, 'error': f'No sequence variant {sequence_variant} exists for this campaign yet.'}

    first_step = sequence.steps.filter(step_type='MESSAGE').order_by('order').first()
    if not first_step:
        return {'success': False, 'error': 'This sequence has no message steps yet.'}

    campaign_lead, created = CampaignLead.objects.get_or_create(
        campaign=campaign, lead=lead,
        defaults={
            'sequence': sequence, 'current_step': first_step, 'current_step_order': first_step.order,
            'status': 'ACTIVE', 'next_scheduled_at': timezone.now(),
        },
    )
    if not created:
        return {'success': False, 'error': 'This lead is already in this campaign.'}

    send_result = send_step_message(campaign_lead.id)
    return {
        'success': bool(send_result.get('success')),
        'campaign_lead_id': campaign_lead.id, 'send_result': send_result,
    }


@shared_task(bind=True)
def send_step_message(self, campaign_lead_id):
    """
    Sends a CampaignLead's current MESSAGE step, then advances it to the
    next step (scheduling it via next_scheduled_at) or marks it COMPLETED
    once the sequence ends. Every exit path logs an Interaction and never
    raises - the return value is for logging/tests, not error handling.
    """
    from lead.services import EmailVerificationService, LeadEnrichmentService, DNCSurviceService
    from interaction.services import AIMessageGenerator, KlaviyoEmailService

    try:
        campaign_lead = CampaignLead.objects.select_related('lead', 'campaign', 'current_step', 'sequence').get(id=campaign_lead_id)
    except CampaignLead.DoesNotExist:
        return {'success': False, 'error': 'CampaignLead not found.'}

    lead = campaign_lead.lead
    step = campaign_lead.current_step
    campaign = campaign_lead.campaign

    if campaign_lead.status not in ('ACTIVE', 'QUEUED'):
        return {'success': False, 'reason': f'CampaignLead is {campaign_lead.status}, not due.'}
    # Milestone 6.1: checked here, at the send itself, so neither the API nor
    # a scheduled/queued task can send while the account's outbound switch is
    # off. Nothing is attempted or logged and the lead stays where it is, so
    # the sequence resumes when outbound is switched back on.
    outbound_refusal = _outbound_refusal(campaign.tenant)
    if outbound_refusal:
        return {'success': False, 'skipped': True, 'reason': outbound_refusal}
    if not step:
        return {'success': False, 'reason': 'No current step set.'}

    if DNCSurviceService.check_dnc(email=lead.email, phone=lead.phone, tenant=lead.tenant):
        campaign_lead.status = 'UNSUBSCRIBED'
        campaign_lead.save(update_fields=['status'])
        return {'success': False, 'reason': 'Lead is on the Do Not Contact list.'}

    channel = step.channel or campaign.primary_channel
    if channel in UNSUPPORTED_CHANNELS:
        Interaction.objects.create(
            lead=lead, campaign=campaign, campaign_step=step, direction='OUTBOUND', channel=channel,
            message_text=f"{channel.title()} isn't connected yet - only Email sends are live.", is_success=False,
        )
        campaign_lead.status = 'FAILED'
        campaign_lead.save(update_fields=['status'])
        return {'success': False, 'reason': f'{channel} is not a connected channel.'}

    today = timezone.now().date()
    sent_today = Interaction.objects.filter(lead__tenant=lead.tenant, direction='OUTBOUND', timestamp__date=today).count()
    if sent_today >= campaign.daily_limit:
        tomorrow_9am = (timezone.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        campaign_lead.next_scheduled_at = tomorrow_9am
        campaign_lead.save(update_fields=['next_scheduled_at'])
        return {'success': False, 'reason': 'Daily send limit reached - rescheduled for tomorrow.'}

    if not lead.email:
        LeadEnrichmentService._enrich_with_hunter(lead)
        lead.refresh_from_db()
    if not lead.email:
        Interaction.objects.create(
            lead=lead, campaign=campaign, campaign_step=step, direction='OUTBOUND', channel=channel,
            message_text='No email on file for this lead.', is_success=False,
        )
        campaign_lead.status = 'FAILED'
        campaign_lead.save(update_fields=['status'])
        return {'success': False, 'reason': 'No email on file.'}

    verify_result = EmailVerificationService.verify_email(lead.email, lead)
    if not verify_result.get('valid', False):
        Interaction.objects.create(
            lead=lead, campaign=campaign, campaign_step=step, direction='OUTBOUND', channel=channel,
            message_text=f"Email verification failed: {verify_result.get('result', 'unknown')}", is_success=False,
        )
        campaign_lead.status = 'FAILED'
        campaign_lead.save(update_fields=['status'])
        return {'success': False, 'reason': 'Email failed verification.'}

    subject, message_body = AIMessageGenerator.generate_personalized_message(
        lead=lead, template=step.message_template, channel=channel, subject=step.subject,
    )
    html_content = message_body if '<html' in message_body else f"<p>{message_body}</p>"
    success = KlaviyoEmailService.send_email(
        to_email=lead.email, subject=subject or f"{campaign.tenant.name}: {campaign.name}", html_content=html_content,
    )

    Interaction.objects.create(
        lead=lead, campaign=campaign, campaign_step=step, direction='OUTBOUND', channel=channel,
        subject=subject, message_text=message_body, is_success=success, is_delivered=success,
    )

    if not success:
        campaign_lead.status = 'FAILED'
        campaign_lead.save(update_fields=['status'])
        return {'success': False, 'reason': 'Klaviyo send failed.'}

    # lead.total_sent/last_contacted (and the READY -> ENGAGED status flip)
    # are handled by interaction.signals.update_lead_engagement, which
    # already fired via the Interaction.objects.create(...) above (post_save,
    # direction=OUTBOUND, is_success=True) - that signal is the single
    # source of truth for this. Calling lead.update_engagement('sent') here
    # too used to double-count every successful send.
    CampaignLead.objects.filter(pk=campaign_lead.pk).update(total_sent=F('total_sent') + 1)
    CampaignStep.objects.filter(pk=step.pk).update(total_sent=F('total_sent') + 1)
    Campaign.objects.filter(pk=campaign.pk).update(total_sent=F('total_sent') + 1)

    next_step = campaign_lead.sequence.steps.filter(order__gt=step.order).order_by('order').first() if campaign_lead.sequence else None
    if next_step:
        if next_step.step_type == 'DELAY':
            delay = timedelta(days=next_step.delay_days or 0, hours=next_step.delay_hours or 0)
            next_send_at = timezone.now() + delay
            after_delay = campaign_lead.sequence.steps.filter(order__gt=next_step.order).order_by('order').first()
            landing_step = after_delay or next_step
        else:
            next_send_at = timezone.now() + timedelta(days=2)
            landing_step = next_step
        campaign_lead.current_step = landing_step
        campaign_lead.current_step_order = landing_step.order
        campaign_lead.next_scheduled_at = next_send_at
        campaign_lead.status = 'ACTIVE'
        campaign_lead.save(update_fields=['current_step', 'current_step_order', 'next_scheduled_at', 'status'])
    else:
        campaign_lead.status = 'COMPLETED'
        campaign_lead.completed_at = timezone.now()
        campaign_lead.next_scheduled_at = None
        campaign_lead.save(update_fields=['status', 'completed_at', 'next_scheduled_at'])

    _push_dashboard_update(lead.tenant.id, 'message_sent', {
        'lead_id': lead.id, 'lead_name': lead.get_full_name(), 'campaign_name': campaign.name, 'channel': channel,
    })

    return {'success': True}


def process_due_campaign_leads(tenants=None, limit=50):
    """
    Walks CampaignLead rows due right now (next_scheduled_at in the past,
    status ACTIVE) and sends each one's current step - the substitute for
    Celery Beat, since no worker/beat process runs here. Called from the
    Campaigns page (on load, and via a manual "Check for sends" button);
    safe to call as often as needed, since a CampaignLead only comes up
    again once its own next_scheduled_at passes.

    tenants: an iterable/queryset of Tenants to restrict to (a user can be
    a member of more than one - see accounts.tenancy.accessible_tenants),
    or None to process every tenant (used by a future scheduled task, not
    by the per-request "check for sends" action).
    """
    qs = CampaignLead.objects.filter(status='ACTIVE', next_scheduled_at__lte=timezone.now())
    if tenants is not None:
        qs = qs.filter(campaign__tenant__in=tenants)
    # Accounts whose outbound switch is off are left out entirely (their due
    # leads would only be skipped by send_step_message, and would otherwise
    # use up this batch's limit ahead of accounts that may send).
    blocked = [tid for tid in set(qs.values_list('campaign__tenant_id', flat=True))
               if _outbound_refusal(Tenant.objects.filter(pk=tid).first())]
    if blocked:
        qs = qs.exclude(campaign__tenant_id__in=blocked)
    results = []
    for campaign_lead_id in list(qs.order_by('next_scheduled_at').values_list('id', flat=True)[:limit]):
        results.append(send_step_message(campaign_lead_id))
    return results
