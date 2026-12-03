"""
Dale AI Signal Handlers
Automated triggers for AI insights, recommendations, and learning
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone
from datetime import timedelta

from lead.models import Lead, LeadEnrichmentLog
from campaign.models import Campaign, CampaignLead
from interaction.models import Interaction
from .models import DaleInsight, DaleAction, DaleLearning, DaleConfiguration


@receiver(post_save, sender=Lead)
def analyze_new_lead(sender, instance, created, **kwargs):
    """
    When a new lead is created, Dale AI analyzes it and creates insights
    """
    if created:
        # Check if lead data is complete
        missing_fields = []
        if not instance.email:
            missing_fields.append('email')
        if not instance.phone:
            missing_fields.append('phone')
        if not instance.company:
            missing_fields.append('company')
        
        if missing_fields:
                DaleInsight.objects.create(
                    tenant=instance.tenant,
                    insight_type='DATA_QUALITY',
                    priority='MEDIUM',
                    title=f'Incomplete Lead Data: {instance.get_full_name()}',
                    message=f'Missing fields: {", ".join(missing_fields)}. Consider enriching this lead.',
                    action_text='Enrich Now',
                    action_url=f'/leads/{instance.id}/enrich',
                    is_read=False,
                    is_actioned=False,
                    is_dismissed=False,
                    related_lead=instance
                )
        
        # Check if lead has high score and recommend priority
        if instance.score >= 80:
            DaleInsight.objects.create(
                tenant=instance.tenant,
                insight_type='LEAD_PRIORITY',
                priority='HIGH',
                title=f'High-Priority Lead: {instance.get_full_name()}',
                message=f'This lead has a score of {instance.score}/100. Consider adding to a campaign immediately.',
                action_text='Add to Campaign',
                action_url=f'/campaigns/add-lead/{instance.id}',
                related_lead=instance
            )


@receiver(post_save, sender=Interaction)
def analyze_interaction(sender, instance, created, **kwargs):
    """
    Analyze interactions for AI insights and recommendations
    """
    if created and instance.direction == 'INBOUND':
        # High-value reply detected
        if instance.ai_sentiment in ['POSITIVE', 'INTERESTED']:
            DaleInsight.objects.create(
                tenant=instance.lead.tenant,
                insight_type='REPLY_OPPORTUNITY',
                priority='HIGH',
                title=f'Interested Reply from {instance.lead.get_full_name()}',
                message=f'This lead showed interest. Sentiment: {instance.ai_sentiment}. Consider following up immediately.',
                action_text='View Conversation',
                action_url=f'/interactions/{instance.id}',
                related_lead=instance.lead,
                related_campaign=instance.campaign
            )
        
        # Meeting requested
        if instance.meeting_requested and not instance.meeting_booked:
            DaleInsight.objects.create(
                tenant=instance.lead.tenant,
                insight_type='MEETING_PREP',
                priority='CRITICAL',
                title=f'Meeting Request from {instance.lead.get_full_name()}',
                message='A meeting was requested but not yet booked. Book it now to avoid losing this opportunity.',
                action_text='Book Meeting',
                action_url=f'/interactions/{instance.id}/book-meeting',
                related_lead=instance.lead
            )


@receiver(post_save, sender=Campaign)
def monitor_campaign_performance(sender, instance, created, **kwargs):
    """
    Monitor campaign performance and create optimization insights
    """
    if not created and instance.status == 'ACTIVE':
        # Check if campaign has low engagement
        if instance.total_sent > 100:
            open_rate = (instance.total_opened / instance.total_sent) * 100 if instance.total_sent > 0 else 0
            reply_rate = (instance.total_replied / instance.total_sent) * 100 if instance.total_sent > 0 else 0
            
            if open_rate < 15:  # Industry standard is ~20-25%
                DaleInsight.objects.create(
                    tenant=instance.tenant,
                    insight_type='CAMPAIGN_OPT',
                    priority='HIGH',
                    title=f'Low Open Rate Alert: {instance.name}',
                    message=f'Open rate is {open_rate:.1f}% (industry avg: 20-25%). Consider improving subject lines or send times.',
                    action_text='Optimize Campaign',
                    action_url=f'/campaigns/{instance.id}/optimize',
                    related_campaign=instance,
                    metadata={'open_rate': open_rate, 'reply_rate': reply_rate}
                )
            
            if reply_rate < 5:  # Good reply rate is 10-15%
                DaleInsight.objects.create(
                    tenant=instance.tenant,
                    insight_type='MESSAGE_IMPROVE',
                    priority='MEDIUM',
                    title=f'Low Reply Rate: {instance.name}',
                    message=f'Reply rate is {reply_rate:.1f}%. Try personalizing messages more or changing your call-to-action.',
                    action_text='Improve Messages',
                    action_url=f'/campaigns/{instance.id}/messages',
                    related_campaign=instance,
                    metadata={'reply_rate': reply_rate}
                )


@receiver(post_save, sender=CampaignLead)
def track_lead_campaign_progress(sender, instance, created, **kwargs):
    """
    Track when leads complete campaigns or get stuck
    """
    if instance.status == 'COMPLETED' and not instance.has_replied:
        # Lead went through entire sequence without replying
        DaleInsight.objects.create(
            tenant=instance.campaign.tenant,
            insight_type='SEQUENCE_ADJUST',
            priority='LOW',
            title=f'Non-responder: {instance.lead.get_full_name()}',
            message='This lead completed the sequence without responding. Consider adding them to a re-engagement campaign.',
            action_text='Create Re-engagement',
            action_url=f'/campaigns/create-reengagement/{instance.lead.id}',
            related_lead=instance.lead,
            related_campaign=instance.campaign
        )


def create_dale_config_for_tenant(tenant):
    """
    Helper function to create default Dale AI configuration for new tenants
    """
    DaleConfiguration.objects.get_or_create(
        tenant=tenant,
        defaults={
            'enable_proactive_suggestions': True,
            'enable_auto_optimization': True,
            'enable_voice_assistant': False,
            'enable_auto_replies': True,
            'notification_frequency': 'REALTIME',
            'min_priority_notify': 'MEDIUM',
            'language': 'en',
            'tone': 'PROFESSIONAL',
            'preferred_model': 'llama-2-7b',
            'enable_learning': True,
        }
    )


# Create Dale config when new tenant is created
from accounts.models import Tenant

@receiver(post_save, sender=Tenant)
def setup_dale_for_tenant(sender, instance, created, **kwargs):
    """
    Set up Dale AI configuration when a new tenant is created
    """
    if created:
        create_dale_config_for_tenant(instance)
        
        # Create welcome insight
        DaleInsight.objects.create(
            tenant=instance,
            insight_type='CAMPAIGN_OPT',
            priority='LOW',
            title='Welcome to LeadGenius!',
            message="I'm Dale, your AI assistant. I'll help you optimize campaigns, prioritize leads, and book more meetings. Let's get started!",
            action_text='Start Onboarding',
            action_url='/onboarding',
            is_read=False,
            is_actioned=False,
            is_dismissed=False
        )
