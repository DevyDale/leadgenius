# lead/services.py - Lead Enrichment and AI Services

import os
import re
import logging
import requests
from typing import Dict, List, Optional
from django.conf import settings
from django.utils import timezone
from django.db import models

from .models import Lead, LeadEnrichmentLog, DoNotContact

logger = logging.getLogger(__name__)


class LeadEnrichmentService:
    """
    Service for enriching lead data using multiple providers.
    """
    
    @staticmethod
    def enrich_lead(lead: Lead) -> bool:
        """
        Main enrichment orchestrator - tries multiple sources.
        Returns True if any enrichment was successful.
        """
        enrichment_successful = False
        
        # 1. Try Hunter.io for email finding
        if not lead.email and lead.first_name and lead.last_name and lead.company_website:
            if LeadEnrichmentService._enrich_with_hunter(lead):
                enrichment_successful = True
        
        # 2. Try Clearbit for company data enrichment
        if lead.email or lead.company_website:
            if LeadEnrichmentService._enrich_with_clearbit(lead):
                enrichment_successful = True
        
        # 3. Score the lead using AI
        if lead.email:
            LeadScoringService.score_lead(lead)
            enrichment_successful = True
        
        # Update enrichment status
        if enrichment_successful:
            lead.is_enriched = True
            lead.status = 'READY' if lead.email else 'NEW'
            lead.save(update_fields=['is_enriched', 'status'])
        
        return enrichment_successful
    
    @staticmethod
    def _enrich_with_hunter(lead: Lead) -> bool:
        """
        Find email address using Hunter.io API.
        """
        api_key = os.getenv('HUNTER_API_KEY')
        if not api_key:
            return False
        
        try:
            # Extract domain from website
            domain = lead.company_website.replace('https://', '').replace('http://', '').split('/')[0]
            
            url = 'https://api.hunter.io/v2/email-finder'
            params = {
                'domain': domain,
                'first_name': lead.first_name,
                'last_name': lead.last_name,
                'api_key': api_key
            }
            
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('data', {}).get('email'):
                    lead.email = data['data']['email']
                    lead.email_verified = data['data'].get('verification', {}).get('status') == 'valid'
                    lead.save(update_fields=['email', 'email_verified'])
                    
                    # Log enrichment
                    LeadEnrichmentLog.objects.create(
                        lead=lead,
                        source='HUNTER',
                        fields_enriched=['email', 'email_verified'],
                        raw_response=data,
                        is_success=True
                    )
                    return True
        
        except Exception as e:
            logger.error(f"Hunter.io enrichment failed for lead {lead.id}: {str(e)}")
            LeadEnrichmentLog.objects.create(
                lead=lead,
                source='HUNTER',
                fields_enriched=[],
                is_success=False,
                error_message=str(e)
            )
        
        return False
    
    @staticmethod
    def _enrich_with_clearbit(lead: Lead) -> bool:
        """
        Enrich company and person data using Clearbit API.
        """
        api_key = os.getenv('CLEARBIT_API_KEY')
        if not api_key:
            return False
        
        try:
            # Clearbit Enrichment API
            if lead.email:
                url = f'https://person.clearbit.com/v2/combined/find?email={lead.email}'
            elif lead.company_website:
                url = f'https://company.clearbit.com/v2/companies/find?domain={lead.company_website}'
            else:
                return False
            
            headers = {'Authorization': f'Bearer {api_key}'}
            response = requests.get(url, headers=headers, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                fields_enriched = []
                
                # Person data
                person = data.get('person', {})
                if person:
                    if person.get('name', {}).get('givenName') and not lead.first_name:
                        lead.first_name = person['name']['givenName']
                        fields_enriched.append('first_name')
                    if person.get('name', {}).get('familyName') and not lead.last_name:
                        lead.last_name = person['name']['familyName']
                        fields_enriched.append('last_name')
                    if person.get('employment', {}).get('title'):
                        lead.job_title = person['employment']['title']
                        fields_enriched.append('job_title')
                    if person.get('linkedin', {}).get('handle'):
                        lead.linkedin_url = f"https://linkedin.com/in/{person['linkedin']['handle']}"
                        fields_enriched.append('linkedin_url')
                    if person.get('location'):
                        lead.location = person['location']
                        fields_enriched.append('location')
                
                # Company data
                company = data.get('company', {})
                if company:
                    if company.get('name'):
                        lead.company = company['name']
                        fields_enriched.append('company')
                    if company.get('domain'):
                        lead.company_website = f"https://{company['domain']}"
                        fields_enriched.append('company_website')
                    if company.get('category', {}).get('industry'):
                        lead.industry = company['category']['industry']
                        fields_enriched.append('industry')
                    if company.get('metrics', {}).get('employees'):
                        lead.company_size = str(company['metrics']['employees'])
                        fields_enriched.append('company_size')
                    if company.get('linkedin', {}).get('handle'):
                        lead.company_linkedin = f"https://linkedin.com/company/{company['linkedin']['handle']}"
                        fields_enriched.append('company_linkedin')
                    if company.get('timeZone'):
                        lead.timezone = company['timeZone']
                        fields_enriched.append('timezone')
                
                if fields_enriched:
                    lead.save()
                    LeadEnrichmentLog.objects.create(
                        lead=lead,
                        source='CLEARBIT',
                        fields_enriched=fields_enriched,
                        raw_response=data,
                        is_success=True
                    )
                    return True
        
        except Exception as e:
            logger.error(f"Clearbit enrichment failed for lead {lead.id}: {str(e)}")
            LeadEnrichmentLog.objects.create(
                lead=lead,
                source='CLEARBIT',
                fields_enriched=[],
                is_success=False,
                error_message=str(e)
            )
        
        return False


class EmailVerificationService:
    """
    Service for verifying email deliverability using NeverBounce or similar.
    """
    
    @staticmethod
    def verify_email(email: str, lead: Optional[Lead] = None) -> Dict:
        """
        Verify email deliverability. Returns status dict.
        """
        api_key = os.getenv('NEVERBOUNCE_API_KEY')
        if not api_key:
            return {'valid': False, 'reason': 'No API key configured'}
        
        try:
            url = 'https://api.neverbounce.com/v4/single/check'
            params = {
                'key': api_key,
                'email': email
            }
            
            response = requests.get(url, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                result = data.get('result', 'unknown')
                
                # NeverBounce results: valid, invalid, disposable, catchall, unknown
                is_valid = result == 'valid'
                
                if lead:
                    lead.email_verified = is_valid
                    if not is_valid and result == 'invalid':
                        lead.status = 'BOUNCED'
                    lead.save(update_fields=['email_verified', 'status'])
                    
                    LeadEnrichmentLog.objects.create(
                        lead=lead,
                        source='NEVERBOUNCE',
                        fields_enriched=['email_verified'],
                        raw_response=data,
                        is_success=True
                    )
                
                return {
                    'valid': is_valid,
                    'result': result,
                    'details': data
                }
        
        except Exception as e:
            logger.error(f"Email verification failed for {email}: {str(e)}")
            if lead:
                LeadEnrichmentLog.objects.create(
                    lead=lead,
                    source='NEVERBOUNCE',
                    fields_enriched=[],
                    is_success=False,
                    error_message=str(e)
                )
        
        return {'valid': False, 'reason': 'Verification failed'}


class LeadScoringService:
    """
    AI-powered lead scoring service using GROQ/Llama.
    """
    
    @staticmethod
    def score_lead(lead: Lead) -> int:
        """
        Score a lead from 0-100 based on various factors.
        Uses simple heuristics + AI analysis.
        """
        score = 0
        
        # Basic completeness score (0-30 points)
        if lead.email:
            score += 10
        if lead.phone:
            score += 5
        if lead.company:
            score += 5
        if lead.job_title:
            score += 5
        if lead.linkedin_url:
            score += 5
        
        # Verification score (0-20 points)
        if lead.email_verified:
            score += 15
        if lead.phone_verified:
            score += 5
        
        # Company quality score (0-20 points)
        if lead.company_website:
            score += 10
        if lead.company_size:
            # Prefer mid-size companies
            try:
                size = int(re.sub(r'[^\d]', '', lead.company_size.split('-')[0]))
                if 50 <= size <= 1000:
                    score += 10
                elif 10 <= size < 50 or 1000 < size <= 5000:
                    score += 5
            except:
                pass
        
        # AI-based intent scoring (0-30 points)
        try:
            intent_score = LeadScoringService._ai_score_intent(lead)
            score += min(30, intent_score)
        except Exception as e:
            logger.error(f"AI scoring failed for lead {lead.id}: {str(e)}")
        
        # Ensure score is 0-100
        score = max(0, min(100, score))
        
        # Update lead
        lead.score = score
        lead.save(update_fields=['score'])
        
        return score
    
    @staticmethod
    def _ai_score_intent(lead: Lead) -> int:
        """
        Use GROQ AI to analyze lead's buying intent based on available data.
        Returns score 0-30.
        """
        api_key = os.getenv('GROQ_API_KEY')
        if not api_key:
            return 0
        
        # Build context for AI
        context = f"""
        Lead Information:
        - Name: {lead.get_full_name()}
        - Company: {lead.company or 'Unknown'}
        - Job Title: {lead.job_title or 'Unknown'}
        - Industry: {lead.industry or 'Unknown'}
        - Company Size: {lead.company_size or 'Unknown'}
        - Location: {lead.location or 'Unknown'}
        
        Analyze this lead's potential buying intent and quality for B2B sales.
        Score from 0-30 where:
        - 0-10: Low intent/quality (junior roles, irrelevant industries)
        - 11-20: Medium intent/quality (mid-level roles, relevant industries)
        - 21-30: High intent/quality (decision makers, ideal customer profile)
        
        Return ONLY a number 0-30.
        """
        
        try:
            response = requests.post(
                'https://api.groq.com/openai/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {api_key}',
                    'Content-Type': 'application/json'
                },
                json={
                    'model': 'llama-3.1-70b-versatile',
                    'messages': [
                        {'role': 'system', 'content': 'You are a B2B sales lead scoring expert. Return only numbers.'},
                        {'role': 'user', 'content': context}
                    ],
                    'temperature': 0.3,
                    'max_tokens': 10
                },
                timeout=15
            )
            
            if response.status_code == 200:
                result = response.json()
                score_text = result['choices'][0]['message']['content'].strip()
                # Extract number from response
                score = int(re.sub(r'[^\d]', '', score_text))
                return min(30, max(0, score))
        
        except Exception as e:
            logger.error(f"GROQ AI scoring failed: {str(e)}")
        
        return 0


class DNCSurviceService:
    """
    Service for managing Do Not Contact list.
    """
    
    @staticmethod
    def check_dnc(email: str = None, phone: str = None, tenant=None) -> bool:
        """
        Check if contact is on DNC list.
        Returns True if contact should NOT be contacted.
        """
        if not email and not phone:
            return False
        
        query = DoNotContact.objects.all()
        
        # Check global and tenant-specific DNC
        if tenant:
            query = query.filter(models.Q(tenant=tenant) | models.Q(tenant__isnull=True))
        else:
            query = query.filter(tenant__isnull=True)
        
        if email:
            if query.filter(email=email).exists():
                return True
        
        if phone:
            if query.filter(phone=phone).exists():
                return True
        
        return False
    
    @staticmethod
    def add_to_dnc(email: str = None, phone: str = None, reason: str = 'UNSUBSCRIBE', 
                   tenant=None, notes: str = '') -> bool:
        """
        Add contact to DNC list.
        """
        if not email and not phone:
            return False
        
        try:
            DoNotContact.objects.get_or_create(
                email=email or '',
                phone=phone or '',
                defaults={
                    'reason': reason,
                    'tenant': tenant,
                    'notes': notes
                }
            )
            
            # Also update the lead status if exists
            if email and tenant:
                Lead.objects.filter(tenant=tenant, email=email).update(
                    status='UNSUBSCRIBED' if reason == 'UNSUBSCRIBE' else 'DNC'
                )
            
            return True
        
        except Exception as e:
            logger.error(f"Failed to add to DNC: {str(e)}")
            return False
