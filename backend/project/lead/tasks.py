# lead/tasks.py - Celery Tasks for Lead Management

from celery import shared_task
from django.utils import timezone
from datetime import timedelta
import logging

from .models import Lead, LeadEnrichmentLog
from .services import LeadEnrichmentService, EmailVerificationService, LeadScoringService

logger = logging.getLogger(__name__)


@shared_task
def enrich_lead_task(lead_id):
    """
    Asynchronous task to enrich a lead's data.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        
        # Set status to enriching
        lead.status = 'ENRICHING'
        lead.save(update_fields=['status'])
        
        # Perform enrichment
        success = LeadEnrichmentService.enrich_lead(lead)
        
        # Update status based on result
        if success and lead.email:
            lead.status = 'READY'
        elif not lead.email:
            lead.status = 'NEW'
        
        lead.save(update_fields=['status'])
        
        logger.info(f"Lead {lead_id} enrichment completed: {success}")
        return {'success': success, 'lead_id': lead_id}
    
    except Lead.DoesNotExist:
        logger.error(f"Lead {lead_id} not found for enrichment")
        return {'success': False, 'error': 'Lead not found'}
    except Exception as e:
        logger.error(f"Lead enrichment task failed: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task
def verify_lead_email_task(lead_id):
    """
    Asynchronous task to verify a lead's email address.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        
        if not lead.email:
            return {'success': False, 'error': 'No email to verify'}
        
        result = EmailVerificationService.verify_email(lead.email, lead)
        
        logger.info(f"Email verification for lead {lead_id}: {result}")
        return {'success': True, 'result': result}
    
    except Lead.DoesNotExist:
        logger.error(f"Lead {lead_id} not found for email verification")
        return {'success': False, 'error': 'Lead not found'}
    except Exception as e:
        logger.error(f"Email verification task failed: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task
def score_lead_task(lead_id):
    """
    Asynchronous task to score a lead using AI.
    """
    try:
        lead = Lead.objects.get(id=lead_id)
        score = LeadScoringService.score_lead(lead)
        
        logger.info(f"Lead {lead_id} scored: {score}")
        return {'success': True, 'score': score}
    
    except Lead.DoesNotExist:
        logger.error(f"Lead {lead_id} not found for scoring")
        return {'success': False, 'error': 'Lead not found'}
    except Exception as e:
        logger.error(f"Lead scoring task failed: {str(e)}")
        return {'success': False, 'error': str(e)}


@shared_task
def bulk_enrich_leads_task(lead_ids):
    """
    Bulk enrichment for multiple leads.
    """
    results = {'success': 0, 'failed': 0, 'errors': []}
    
    for lead_id in lead_ids:
        try:
            lead = Lead.objects.get(id=lead_id)
            success = LeadEnrichmentService.enrich_lead(lead)
            
            if success:
                results['success'] += 1
            else:
                results['failed'] += 1
        
        except Exception as e:
            results['failed'] += 1
            results['errors'].append(f"Lead {lead_id}: {str(e)}")
    
    logger.info(f"Bulk enrichment completed: {results}")
    return results


@shared_task
def cleanup_enrichment_logs():
    """
    Cleanup old enrichment logs (older than 90 days).
    """
    cutoff_date = timezone.now() - timedelta(days=90)
    deleted_count = LeadEnrichmentLog.objects.filter(created_at__lt=cutoff_date).delete()[0]
    
    logger.info(f"Cleaned up {deleted_count} old enrichment logs")
    return {'deleted': deleted_count}


@shared_task
def auto_assign_leads_to_campaigns():
    """
    Automatically assign new leads to active campaigns based on rules.
    This runs periodically to catch newly captured leads.
    """
    from campaign.models import Campaign, CampaignLead
    
    # Get all ready leads that aren't in any campaign yet
    ready_leads = Lead.objects.filter(
        status='READY',
        is_verified=True
    ).exclude(
        id__in=CampaignLead.objects.values_list('lead_id', flat=True)
    )[:100]  # Process 100 at a time
    
    assigned = 0
    
    for lead in ready_leads:
        # Find active campaigns for this tenant
        active_campaigns = Campaign.objects.filter(
            tenant=lead.tenant,
            status='ACTIVE'
        )
        
        for campaign in active_campaigns:
            # Check if lead matches campaign criteria (can add filters here)
            # For now, add to all active campaigns
            from campaign.tasks_enhanced import assign_lead_to_campaign_task
            assign_lead_to_campaign_task.delay(lead.id, campaign.id)
            assigned += 1
    
    logger.info(f"Auto-assigned {assigned} leads to campaigns")
    return {'assigned': assigned}
