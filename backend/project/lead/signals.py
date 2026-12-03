"""
Lead App Signal Handlers
Automated triggers for lead enrichment, scoring, and workflow automation
"""
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone
from django.db import models
from datetime import timedelta

from .models import Lead, LeadEnrichmentLog, DoNotContact, LeadUpload


@receiver(pre_save, sender=Lead)
def calculate_lead_score(sender, instance, **kwargs):
    """
    Calculate lead score before saving based on available data
    """
    score = 0
    
    # Email verification (20 points)
    if instance.email and instance.email_verified:
        score += 20
    elif instance.email:
        score += 10
    
    # Phone verification (15 points)
    if instance.phone and instance.phone_verified:
        score += 15
    elif instance.phone:
        score += 7
    
    # Company information (25 points)
    if instance.company:
        score += 10
    if instance.company_website:
        score += 10
    if instance.company_size:
        score += 5
    
    # Job title (15 points)
    if instance.job_title:
        # Higher score for decision-maker titles
        decision_maker_keywords = ['ceo', 'cto', 'cfo', 'founder', 'director', 'vp', 'head', 'president']
        if any(keyword in instance.job_title.lower() for keyword in decision_maker_keywords):
            score += 15
        else:
            score += 8
    
    # LinkedIn presence (10 points)
    if instance.linkedin_url:
        score += 10
    
    # Location/timezone (5 points)
    if instance.location and instance.timezone:
        score += 5
    
    # Enrichment status (10 points)
    if instance.is_enriched:
        score += 10
    
    # Cap at 100
    instance.score = min(score, 100)
    
    # Calculate intent score (simplified - would use AI in production)
    # For now, base it on enrichment and engagement
    intent = 50  # Base score
    if instance.is_enriched:
        intent += 20
    if instance.total_replied is not None and instance.total_replied > 0:
        intent += 30
    instance.intent_score = min(intent, 100)


@receiver(post_save, sender=Lead)
def queue_lead_for_assignment(sender, instance, created, **kwargs):
    """When a new lead is created (e.g., via webhook), queue it for campaign assignment."""
    if created:
        # Instead of doing heavy logic here, we immediately push a task to Celery
        # This keeps the API response fast and uses the autonomous engine.
        try:
            from campaign.tasks import assign_new_lead_to_campaign
            assign_new_lead_to_campaign.delay(instance.id)
        except ImportError:
            # If tasks not available yet, just pass
            pass


@receiver(post_save, sender=Lead)
def trigger_lead_enrichment(sender, instance, created, **kwargs):
    """
    Automatically trigger enrichment for new leads
    """
    if created and not instance.is_enriched:
        # In production, this would call enrichment APIs
        # For now, we'll just log that enrichment should happen
        LeadEnrichmentLog.objects.create(
            lead=instance,
            source='INTERNAL_AI',
            fields_enriched=['score', 'intent_score'],
            is_success=True
        )
        
        # Update lead status
        if instance.status == 'NEW':
            instance.status = 'READY'
            instance.save(update_fields=['status'])


@receiver(post_save, sender=Lead)
def check_dnc_list(sender, instance, created, **kwargs):
    """
    Check if lead is on Do Not Contact list
    """
    if created:
        # Check by email
        if instance.email:
            dnc_entry = DoNotContact.objects.filter(
                email__iexact=instance.email
            ).filter(
                models.Q(tenant=instance.tenant) | models.Q(tenant__isnull=True)
            ).first()
            
            if dnc_entry:
                instance.status = 'DNC'
                instance.save(update_fields=['status'])
        
        # Check by phone
        if instance.phone:
            dnc_entry = DoNotContact.objects.filter(
                phone=instance.phone
            ).filter(
                models.Q(tenant=instance.tenant) | models.Q(tenant__isnull=True)
            ).first()
            
            if dnc_entry:
                instance.status = 'DNC'
                instance.save(update_fields=['status'])
