"""Every way a lead is captured (chat capture, the extraction task, AI tools,
staff) saves a CapturedLead; linking it to a customer profile happens here,
once the save has committed, so it can never break or slow lead capture."""
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from ..models import CapturedLead

LINKED_FIELDS = {'name', 'email', 'phone', 'interest', 'preferred_time', 'preferred_contact_method',
                 'business_location'}


@receiver(post_save, sender=CapturedLead, dispatch_uid='customers_link_lead')
def link_lead_to_customer(sender, instance, created, update_fields=None, raw=False, **kwargs):
    if raw:
        return
    if not created and update_fields is not None and not (set(update_fields) & LINKED_FIELDS):
        return
    from .identity import safe_sync_from_lead
    lead_id = instance.pk
    transaction.on_commit(lambda: safe_sync_from_lead(lead_id))
