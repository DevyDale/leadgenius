# lead/signals.py

from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Lead
from campaign.tasks import assign_new_lead_to_campaign 

@receiver(post_save, sender=Lead)
def queue_lead_for_assignment(sender, instance, created, **kwargs):
    """When a new lead is created (e.g., via webhook), queue it for campaign assignment."""
    if created:
        # Instead of doing heavy logic here, we immediately push a task to Celery
        # This keeps the API response fast and uses the autonomous engine.
        assign_new_lead_to_campaign.delay(instance.id)