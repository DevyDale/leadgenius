
# interaction/services.py - AI Reply Parsing, Meeting Booking, and Klaviyo Email Integration
class KlaviyoEmailService:
    """
    Service for sending emails via Klaviyo API.
    """
    @staticmethod
    def send_email(to_email: str, subject: str, html_content: str, from_email: str = None) -> bool:
        """
        Send an email using Klaviyo's transactional API.
        """
        import os
        import requests
        api_key = os.getenv('KLAVIYO_API_KEY')
        if not api_key:
            logger.error("KLAVIYO_API_KEY not configured")
            return False

        # Klaviyo Transactional API endpoint
        url = "https://a.klaviyo.com/api/v1/email-template/send"
        headers = {
            "Authorization": f"Klaviyo-API-Key {api_key}",
            "Content-Type": "application/json"
        }
        # NOTE: You may need to adjust payload for your Klaviyo template setup
        payload = {
            "to": to_email,
            "subject": subject,
            "from_email": from_email or "noreply@leadgenius.ai",
            "html": html_content
        }
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=15)
            if response.status_code in (200, 202):
                logger.info(f"Klaviyo email sent to {to_email}")
                return True
            else:
                logger.error(f"Klaviyo email failed: {response.status_code} {response.text}")
        except Exception as e:
            logger.error(f"Klaviyo email exception: {str(e)}")
        return False

import os
import re
import logging
import requests
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple
from django.conf import settings
from django.utils import timezone

from .models import Interaction, AIReplyAction, MeetingBooking
from lead.models import Lead

logger = logging.getLogger(__name__)


class AIReplyParser:
    """
    AI-powered service for parsing and understanding inbound messages.
    """
    
    @staticmethod
    def parse_reply(interaction: Interaction) -> Dict:
        """
        Parse an inbound message and extract:
        - Sentiment (positive, neutral, negative, interested)
        - Intent (meeting_request, objection, question, not_interested, etc.)
        - Summary
        - Suggested reply
        - Meeting request details if present
        """
        from receptionist import ai_providers

        prompt = f"""
        You are an expert sales AI assistant analyzing an inbound message from a lead.
        
        Lead Context:
        - Name: {interaction.lead.get_full_name()}
        - Company: {interaction.lead.company or 'Unknown'}
        - Previous interactions: {interaction.lead.total_sent} sent, {interaction.lead.total_replied} replies
        
        Inbound Message:
        Subject: {interaction.subject or 'N/A'}
        Body: {interaction.message_text}
        
        Analyze this message and provide:
        1. SENTIMENT: One of [POSITIVE, NEUTRAL, NEGATIVE, INTERESTED]
        2. INTENT: One of [meeting_request, question, objection, not_interested, out_of_office, pricing_inquiry, demo_request, general_interest]
        3. SUMMARY: One sentence summary of the message
        4. MEETING_REQUESTED: true/false - Does the lead want to schedule a meeting?
        5. SUGGESTED_REPLY: A professional, personalized reply (2-3 sentences)
        
        Return ONLY valid JSON in this exact format:
        {{
            "sentiment": "INTERESTED",
            "intent": "meeting_request",
            "summary": "Lead wants to schedule a demo next week",
            "meeting_requested": true,
            "suggested_reply": "I'd be happy to schedule a demo! Does Tuesday at 2pm EST work for you?"
        }}
        """
        
        try:
            # Structured JSON extraction, off any request path (nothing
            # currently calls parse_reply in production - see
            # AutomatedReplyService - but routed consistently with the
            # rest of this file's background AI work regardless).
            content = ai_providers.generate_chat_response('summary', [
                {'role': 'system', 'content': 'You are a B2B sales AI. Return only valid JSON.'},
                {'role': 'user', 'content': prompt},
            ], max_tokens=500, tenant=interaction.lead.tenant, json_output=True)

            if content:
                # Extract JSON from response (handle markdown code blocks)
                json_match = re.search(r'\{.*\}', content, re.DOTALL)
                if json_match:
                    import json
                    parsed_data = json.loads(json_match.group())

                    # Update interaction with AI analysis
                    interaction.ai_sentiment = parsed_data.get('sentiment', 'NEUTRAL')
                    interaction.ai_intent = parsed_data.get('intent', 'unknown')
                    interaction.ai_summary = parsed_data.get('summary', '')
                    interaction.ai_suggested_reply = parsed_data.get('suggested_reply', '')
                    interaction.meeting_requested = parsed_data.get('meeting_requested', False)
                    interaction.save(update_fields=['ai_sentiment', 'ai_intent', 'ai_summary',
                                                   'ai_suggested_reply', 'meeting_requested'])

                    return parsed_data

        except Exception as e:
            logger.error(f"AI reply parsing failed for interaction {interaction.id}: {str(e)}")

        return {}
    
    @staticmethod
    def should_auto_reply(interaction: Interaction, parsed_data: Dict) -> bool:
        """
        Decide if AI should automatically reply to this message.
        """
        intent = parsed_data.get('intent', '')
        sentiment = parsed_data.get('sentiment', '')
        
        # Auto-reply to interested leads
        if sentiment == 'INTERESTED':
            return True
        
        # Auto-reply to questions and meeting requests
        if intent in ['question', 'meeting_request', 'pricing_inquiry', 'demo_request']:
            return True
        
        # Don't auto-reply to negative or uninterested leads
        if sentiment == 'NEGATIVE' or intent == 'not_interested':
            return False
        
        # Don't auto-reply to out of office
        if intent == 'out_of_office':
            return False
        
        return False


class AIMessageGenerator:
    """
    AI-powered message generation for campaigns.
    """
    
    @staticmethod
    def generate_personalized_message(lead: Lead, template: str, channel: str = 'EMAIL', 
                                      subject: str = '') -> Tuple[str, str]:
        """
        Generate a hyper-personalized message using AI.
        Returns: (subject, message_body)

        Called from campaign/tasks.py (Celery, sending a sequence step) -
        off any request path, and creative copywriting rather than the
        live receptionist's grounded Q&A - routed through the
        background_generation chain (see settings.AI_WORKLOADS), not
        Groq directly.
        """
        from receptionist import ai_providers

        prompt = f"""
        You are an expert B2B sales copywriter. Personalize this outreach message for the lead.
        
        Lead Information:
        - Name: {lead.first_name} {lead.last_name}
        - Company: {lead.company or 'their company'}
        - Job Title: {lead.job_title or 'professional'}
        - Industry: {lead.industry or 'their industry'}
        - Location: {lead.location or 'Unknown'}
        
        Template:
        {template}
        
        Channel: {channel}
        {f"Original Subject: {subject}" if subject else ""}
        
        Instructions:
        1. Replace {{{{first_name}}}}, {{{{company}}}}, {{{{job_title}}}} with actual values
        2. Add personalization based on industry, company, or role
        3. Keep the core message and CTA intact
        4. Make it natural and conversational
        5. For EMAIL: Return format "SUBJECT: [subject]\\n\\n[message]"
        6. For SMS/WhatsApp: Return only message (max 300 chars)
        
        Return the personalized message:
        """
        
        try:
            content = ai_providers.generate_chat_response('generation', [
                {'role': 'system', 'content': 'You are a B2B sales copywriter. Be concise and professional.'},
                {'role': 'user', 'content': prompt},
            ], max_tokens=800, tenant=lead.tenant)

            if content:
                # Parse EMAIL format
                if channel == 'EMAIL' and 'SUBJECT:' in content:
                    parts = content.split('\n\n', 1)
                    generated_subject = parts[0].replace('SUBJECT:', '').strip()
                    generated_message = parts[1] if len(parts) > 1 else content
                    return (generated_subject, generated_message)
                else:
                    return (subject, content)

        except Exception as e:
            logger.error(f"AI message generation failed: {str(e)}")

        # Fallback to simple template
        return AIMessageGenerator._simple_template_fill(lead, template, subject)
    
    @staticmethod
    def _simple_template_fill(lead: Lead, template: str, subject: str = '') -> Tuple[str, str]:
        """
        Simple template variable replacement without AI.
        """
        replacements = {
            '{{first_name}}': lead.first_name or 'there',
            '{{last_name}}': lead.last_name or '',
            '{{company}}': lead.company or 'your company',
            '{{job_title}}': lead.job_title or 'your role',
            '{{industry}}': lead.industry or 'your industry',
        }
        
        message = template
        filled_subject = subject
        
        for var, value in replacements.items():
            message = message.replace(var, value)
            filled_subject = filled_subject.replace(var, value)
        
        return (filled_subject, message)


class CalendarIntegrationService:
    """
    Service for booking meetings via Google Calendar / Calendly.
    """
    
    @staticmethod
    def book_meeting(lead: Lead, interaction: Interaction, campaign=None,
                    meeting_time: datetime = None, duration_minutes: int = 30) -> Optional[MeetingBooking]:
        """
        Book a meeting and create calendar event.
        """
        # For MVP, we'll use a simple approach - in production integrate with Google Calendar API
        
        if not meeting_time:
            # Suggest next available time (e.g., tomorrow at 2pm)
            meeting_time = timezone.now() + timedelta(days=1)
            meeting_time = meeting_time.replace(hour=14, minute=0, second=0, microsecond=0)
        
        try:
            # Get tenant owner's email as host
            host_email = lead.tenant.owner.email
            
            meeting = MeetingBooking.objects.create(
                lead=lead,
                campaign=campaign,
                interaction=interaction,
                tenant=lead.tenant,
                title=f"Meeting with {lead.get_full_name()} from {lead.company}",
                description=f"Scheduled via LeadGenius AI\nLead: {lead.email}\nCompany: {lead.company}",
                meeting_datetime=meeting_time,
                duration_minutes=duration_minutes,
                timezone=lead.timezone or 'UTC',
                attendee_email=lead.email,
                attendee_name=lead.get_full_name(),
                host_email=host_email,
                calendar_provider='GOOGLE',  # Default to Google
                calendar_event_id=f'leadgenius_{lead.id}_{int(meeting_time.timestamp())}',
                calendar_link='https://calendar.google.com',  # Placeholder
                status='SCHEDULED'
            )
            
            # Update interaction
            interaction.meeting_booked = True
            interaction.meeting_datetime = meeting_time
            interaction.calendar_event_id = meeting.calendar_event_id
            interaction.save(update_fields=['meeting_booked', 'meeting_datetime', 'calendar_event_id'])
            
            # Update lead status
            lead.status = 'MEETING_BOOKED'
            lead.save(update_fields=['status'])
            
            # Log AI action
            AIReplyAction.objects.create(
                interaction=interaction,
                action_type='MEETING_BOOKED',
                details=f"Meeting scheduled for {meeting_time}",
                metadata={'meeting_id': meeting.id},
                is_success=True
            )
            
            # TODO: Actually create Google Calendar event
            CalendarIntegrationService._create_google_calendar_event(meeting)
            
            return meeting
        
        except Exception as e:
            logger.error(f"Failed to book meeting for lead {lead.id}: {str(e)}")
            AIReplyAction.objects.create(
                interaction=interaction,
                action_type='MEETING_BOOKED',
                details=f"Failed to book meeting",
                is_success=False,
                error_message=str(e)
            )
        
        return None
    
    @staticmethod
    def _create_google_calendar_event(meeting: MeetingBooking) -> bool:
        """
        Create actual Google Calendar event.
        Requires Google Calendar API setup with OAuth2.
        """
        # This is a placeholder - in production you would:
        # 1. Use Google Calendar API with service account or OAuth2
        # 2. Create the event
        # 3. Send invites to attendee_email
        # 4. Update meeting.calendar_event_id and meeting.calendar_link
        
        logger.info(f"TODO: Create Google Calendar event for meeting {meeting.id}")
        
        # For now, just return True
        return True


class AutomatedReplyService:
    """
    Service for automatically replying to inbound messages.
    """
    
    @staticmethod
    def handle_inbound_message(interaction: Interaction) -> bool:
        """
        Main orchestrator for handling inbound messages autonomously.
        Returns True if action was taken.
        """
        # 1. Parse the message with AI
        parsed_data = AIReplyParser.parse_reply(interaction)
        
        if not parsed_data:
            return False
        
        # 2. Check if meeting was requested
        if parsed_data.get('meeting_requested'):
            return AutomatedReplyService._handle_meeting_request(interaction, parsed_data)
        
        # 3. Check if should auto-reply
        if AIReplyParser.should_auto_reply(interaction, parsed_data):
            return AutomatedReplyService._send_auto_reply(interaction, parsed_data)
        
        # 4. Check if lead is not interested
        if parsed_data.get('intent') == 'not_interested':
            return AutomatedReplyService._handle_uninterested(interaction)
        
        return False
    
    @staticmethod
    def _handle_meeting_request(interaction: Interaction, parsed_data: Dict) -> bool:
        """
        Handle meeting booking request.
        """
        # Book the meeting
        meeting = CalendarIntegrationService.book_meeting(
            lead=interaction.lead,
            interaction=interaction,
            campaign=interaction.campaign
        )
        
        if meeting:
            # Send confirmation reply
            reply_text = f"""
            Perfect! I've scheduled our meeting for {meeting.meeting_datetime.strftime('%A, %B %d at %I:%M %p %Z')}.
            
            You'll receive a calendar invite shortly at {interaction.lead.email}.
            
            Looking forward to speaking with you!
            """
            
            # TODO: Actually send the reply via appropriate channel
            # For now, just log it
            logger.info(f"Meeting booked reply: {reply_text}")
            
            return True
        
        return False
    
    @staticmethod
    def _send_auto_reply(interaction: Interaction, parsed_data: Dict) -> bool:
        """
        Send an automated reply to the lead.
        """
        reply_text = parsed_data.get('suggested_reply', '')
        if not reply_text:
            return False

        sent_success = False
        # Send via Klaviyo if channel is EMAIL
        if interaction.channel == 'EMAIL':
            from .services import KlaviyoEmailService
            subject = interaction.subject or "Re: Your Inquiry"
            html_content = reply_text if '<html' in reply_text else f"<p>{reply_text}</p>"
            sent_success = KlaviyoEmailService.send_email(
                to_email=interaction.lead.email,
                subject=subject,
                html_content=html_content
            )
            logger.info(f"Klaviyo auto-reply to {interaction.lead.email}: {reply_text}")
        else:
            # For other channels, just log for now
            logger.info(f"Auto-reply to {interaction.lead.email} via {interaction.channel}: {reply_text}")
            sent_success = True

        # Log the action
        AIReplyAction.objects.create(
            interaction=interaction,
            action_type='REPLY_SENT',
            details=reply_text,
            is_success=sent_success
        )
        return sent_success
    
    @staticmethod
    def _handle_uninterested(interaction: Interaction) -> bool:
        """
        Handle leads who are not interested.
        """
        # Add to DNC and mark lead
        from lead.services import DNCSurviceService
        
        DNCSurviceService.add_to_dnc(
            email=interaction.lead.email,
            reason='MANUAL',
            tenant=interaction.lead.tenant,
            notes='Lead indicated not interested'
        )
        
        AIReplyAction.objects.create(
            interaction=interaction,
            action_type='UNSUBSCRIBED',
            details='Lead marked as not interested',
            is_success=True
        )
        
        return True
