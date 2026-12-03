"""
Campaign App Signal Handlers
Automated triggers for campaign management and analytics
"""
from django.db.models.signals import post_save, pre_save, m2m_changed
from django.dispatch import receiver
from django.utils import timezone

from .models import Campaign, CampaignSequence, CampaignStep, CampaignLead


@receiver(post_save, sender=Campaign)
def initialize_campaign(sender, instance, created, **kwargs):
    """
    Set up default sequences and tracking when campaign is created
    """
    if created:
        # Create default sequence
        if not instance.sequences.exists():
            sequence = CampaignSequence.objects.create(
                campaign=instance,
                name='Main Sequence',
                is_default=True,
                variant='A'
            )
            
            # Create a simple default step
            CampaignStep.objects.create(
                sequence=sequence,
                step_type='MESSAGE',
                order=1,
                channel=instance.primary_channel,
                subject='{{first_name}}, let\'s connect',
                message_template='Hi {{first_name}},\n\nI noticed you\'re at {{company}}...',
                total_sent=0,
                total_delivered=0,
                total_opened=0,
                total_clicked=0,
                total_replied=0
            )


@receiver(pre_save, sender=Campaign)
def update_campaign_status(sender, instance, **kwargs):
    """
    Handle campaign status transitions
    """
    if instance.pk:  # Only for existing campaigns
        try:
            old_instance = Campaign.objects.get(pk=instance.pk)
            
            # Started timestamp
            if old_instance.status != 'ACTIVE' and instance.status == 'ACTIVE':
                if not instance.started_at:
                    instance.started_at = timezone.now()
            
            # Completed timestamp
            if instance.status == 'COMPLETED' and not instance.completed_at:
                instance.completed_at = timezone.now()
        except Campaign.DoesNotExist:
            pass


@receiver(post_save, sender=CampaignLead)
def update_campaign_metrics(sender, instance, created, **kwargs):
    """
    Update campaign aggregate metrics when campaign leads change
    """
    campaign = instance.campaign
    
    # Update total leads count
    campaign.total_leads = campaign.leads.count()
    
    # Aggregate metrics from all campaign leads
    campaign_leads = CampaignLead.objects.filter(campaign=campaign)
    
    campaign.total_sent = sum(cl.total_sent for cl in campaign_leads)
    campaign.total_opened = sum(cl.total_opened for cl in campaign_leads)
    campaign.total_clicked = sum(cl.total_clicked for cl in campaign_leads)
    
    # Count replied leads
    campaign.total_replied = campaign_leads.filter(has_replied=True).count()
    
    # Count bounced and unsubscribed
    campaign.total_bounced = campaign_leads.filter(status='BOUNCED').count()
    campaign.total_unsubscribed = campaign_leads.filter(status='UNSUBSCRIBED').count()
    
    campaign.save(update_fields=[
        'total_leads', 'total_sent', 'total_opened', 'total_clicked',
        'total_replied', 'total_bounced', 'total_unsubscribed'
    ])


@receiver(post_save, sender=CampaignStep)
def update_sequence_metrics(sender, instance, created, **kwargs):
    """
    Update sequence-level metrics when steps change
    """
    # This could aggregate step metrics at the sequence level if needed
    pass


# There used to be a schedule_next_step pre_save signal here that advanced
# a CampaignLead to its next step whenever it was saved. It's gone -
# campaign.tasks.send_step_message now owns that transition explicitly
# (it's the only thing that actually sends a message, so it's the only
# thing that should decide what happens next), and the two didn't even
# agree on what current_step_order means at save time: this signal
# treated it as "the step just completed" and looked for order+1, while
# send_step_message sets it to the step that's now current/next-to-send -
# every save of an in-progress CampaignLead was getting silently
# fast-forwarded or marked COMPLETED under it. It also never actually
# chained through a DELAY step to find the next real MESSAGE step the way
# send_step_message does.
