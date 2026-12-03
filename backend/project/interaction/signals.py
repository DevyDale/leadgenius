"""
Interaction App Signal Handlers
Automated triggers for message tracking and AI analysis
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone
from datetime import timedelta

from .models import Interaction, AIReplyAction, ConversationThread
from .outbound_webhook_utils import trigger_outbound_webhooks
from lead.models import Lead


@receiver(post_save, sender=Interaction)
def update_lead_engagement(sender, instance, created, **kwargs):
    """
    Update lead engagement metrics when interactions are created
    """
    if created:
        lead = instance.lead
        if instance.direction == 'OUTBOUND':
            if instance.is_success:
                lead.update_engagement('sent')
            # Update status to engaged
            if lead.status == 'READY':
                lead.status = 'ENGAGED'
                lead.save(update_fields=['status'])
            # Trigger outbound webhook for campaign_sent or interaction_created
            trigger_outbound_webhooks('campaign_sent', lead.tenant, {
                'interaction_id': instance.id,
                'lead_id': lead.id,
                'event': 'campaign_sent',
                'timestamp': str(instance.timestamp),
                'subject': instance.subject,
                'message': instance.message_text,
            })
            trigger_outbound_webhooks('interaction_created', lead.tenant, {
                'interaction_id': instance.id,
                'lead_id': lead.id,
                'event': 'interaction_created',
                'timestamp': str(instance.timestamp),
                'direction': 'OUTBOUND',
                'subject': instance.subject,
                'message': instance.message_text,
            })
        elif instance.direction == 'INBOUND':
            lead.update_engagement('replied')
            # Update status to replied
            if lead.status != 'MEETING_BOOKED':
                lead.status = 'REPLY'
                lead.save(update_fields=['status'])
            # Trigger outbound webhook for lead_reply or interaction_created
            trigger_outbound_webhooks('lead_reply', lead.tenant, {
                'interaction_id': instance.id,
                'lead_id': lead.id,
                'event': 'lead_reply',
                'timestamp': str(instance.timestamp),
                'subject': instance.subject,
                'message': instance.message_text,
            })
            trigger_outbound_webhooks('interaction_created', lead.tenant, {
                'interaction_id': instance.id,
                'lead_id': lead.id,
                'event': 'interaction_created',
                'timestamp': str(instance.timestamp),
                'direction': 'INBOUND',
                'subject': instance.subject,
                'message': instance.message_text,
            })


@receiver(post_save, sender=Interaction)
def track_opens_and_clicks(sender, instance, created, **kwargs):
    """
    Track when messages are opened or clicked
    """
    if not created:  # Only for updates, not creation
        lead = instance.lead
        
        # Track opens
        if instance.is_opened and not instance.opened_at:
            instance.opened_at = timezone.now()
            lead.update_engagement('opened')
            instance.save(update_fields=['opened_at'])
        
        # Track clicks
        if instance.is_clicked and not instance.clicked_at:
            instance.clicked_at = timezone.now()
            lead.update_engagement('clicked')
            instance.save(update_fields=['clicked_at'])


@receiver(post_save, sender=Interaction)
def analyze_inbound_message(sender, instance, created, **kwargs):
    """
    Analyze inbound messages with AI for sentiment, intent, and suggested replies
    """
    if created and instance.direction == 'INBOUND':
        # In production, this would call AI API (LLaMA 2, GPT4All, etc.)
        # For now, we'll do simple keyword analysis
        
        message_lower = instance.message_text.lower()
        
        # Sentiment analysis (simple keyword-based)
        positive_keywords = ['interested', 'yes', 'sounds good', 'tell me more', 'schedule', 'meeting', 'demo']
        negative_keywords = ['not interested', 'no thanks', 'remove', 'unsubscribe', 'stop', 'spam']
        
        if any(keyword in message_lower for keyword in positive_keywords):
            instance.ai_sentiment = 'INTERESTED'
            instance.ai_intent = 'meeting_request'
        elif any(keyword in message_lower for keyword in negative_keywords):
            instance.ai_sentiment = 'NEGATIVE'
            instance.ai_intent = 'unsubscribe'
        else:
            instance.ai_sentiment = 'NEUTRAL'
            instance.ai_intent = 'question'
        
        # Generate AI summary
        instance.ai_summary = f"Lead responded with {instance.ai_sentiment.lower()} sentiment, intent: {instance.ai_intent}"
        
        # Check for meeting requests
        meeting_keywords = ['schedule', 'meeting', 'call', 'demo', 'available', 'calendar']
        if any(keyword in message_lower for keyword in meeting_keywords):
            instance.meeting_requested = True
        
        instance.save(update_fields=['ai_sentiment', 'ai_intent', 'ai_summary', 'meeting_requested'])


@receiver(post_save, sender=Interaction)
def auto_reply_to_inbound(sender, instance, created, **kwargs):
    """
    Automatically generate and potentially send replies to inbound messages
    """
    if created and instance.direction == 'INBOUND' and instance.ai_intent:
        # Check tenant settings for auto-reply
        # In production, check DaleConfiguration.enable_auto_replies
        
        suggested_reply = ""
        action_type = None
        
        if instance.ai_intent == 'meeting_request':
            # No real scheduling link exists yet (Meetings are internal-only
            # in this build - no Google Calendar connection is configured),
            # so this deliberately doesn't promise one. A literal "[link]"
            # placeholder used to sit here, which would have gone out
            # verbatim, unfilled, the moment this suggested-reply path is
            # ever surfaced or auto-sent.
            suggested_reply = f"Hi {instance.lead.first_name},\n\nGreat to hear from you! I'd love to schedule a meeting - what days/times work best for you? I'll follow up to lock it in.\n\nLooking forward to speaking with you!"
            action_type = 'MEETING_BOOK'
        
        elif instance.ai_intent == 'question':
            suggested_reply = f"Hi {instance.lead.first_name},\n\nThanks for your reply! Let me address your question...\n\nWould you like to schedule a quick call to discuss further?"
            action_type = 'REPLY_GENERATE'
        
        elif instance.ai_intent == 'unsubscribe':
            suggested_reply = f"Hi {instance.lead.first_name},\n\nI understand. I've removed you from our outreach list. Take care!"
            action_type = 'UNSUBSCRIBE'
        
        # Save suggested reply
        if suggested_reply:
            instance.ai_suggested_reply = suggested_reply
            instance.save(update_fields=['ai_suggested_reply'])
            
            # Log the AI action
            if action_type:
                AIReplyAction.objects.create(
                    interaction=instance,
                    action_type=action_type,
                    ai_response=suggested_reply,
                    is_auto_sent=False,  # Don't auto-send, just suggest
                    confidence_score=0.75
                )


@receiver(post_save, sender=Interaction)
def update_conversation_thread(sender, instance, created, **kwargs):
    """
    Update or create conversation threads
    """
    if created:
        # If thread_id is set, update the thread
        if instance.thread_id:
            try:
                thread = ConversationThread.objects.get(thread_id=instance.thread_id)
                thread.last_message_at = instance.timestamp
                thread.message_count += 1
                
                if instance.direction == 'INBOUND':
                    thread.status = 'AWAITING_REPLY'
                else:
                    thread.status = 'ACTIVE'
                
                thread.save(update_fields=['last_message_at', 'message_count', 'status'])
            except ConversationThread.DoesNotExist:
                # Create new thread if it doesn't exist
                ConversationThread.objects.create(
                    lead=instance.lead,
                    campaign=instance.campaign,
                    thread_id=instance.thread_id,
                    channel=instance.channel,
                    status='ACTIVE',
                    message_count=1,
                    last_message_at=instance.timestamp
                )
