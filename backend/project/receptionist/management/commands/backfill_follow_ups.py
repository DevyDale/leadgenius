"""Create FollowUp records from the follow-up dates leads already have
(CapturedLead.follow_up_at), so the new queue shows existing work.

Idempotent: a lead that already has a follow-up is skipped. Closed leads
(WON/LOST) are skipped. --undo removes only follow-ups this command created
that nobody has touched since (source LEGACY, still open, never edited).
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import F

from receptionist.crm.followups import sync_lead_mirror
from receptionist.models import CapturedLead, FollowUp


class Command(BaseCommand):
    help = 'Create follow-ups from existing lead follow-up dates (docs/CRM.md).'

    def add_arguments(self, parser):
        parser.add_argument('--business', type=int)
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--undo', action='store_true')

    def handle(self, business=None, dry_run=False, undo=False, **options):
        if undo:
            qs = FollowUp.objects.filter(source='LEGACY', status='OPEN', updated_at=F('created_at'))
            if business:
                qs = qs.filter(business_id=business)
            n = qs.count()
            if not dry_run:
                qs.delete()
            self.stdout.write(f'{"Would remove" if dry_run else "Removed"} {n} follow-up(s).')
            return
        leads = CapturedLead.objects.filter(follow_up_at__isnull=False).exclude(status__in=('WON', 'LOST')) \
            .exclude(follow_ups__isnull=False)
        if business:
            leads = leads.filter(business_id=business)
        created = 0
        for lead in leads.iterator():
            created += 1
            if dry_run:
                continue
            with transaction.atomic():
                fu = FollowUp.objects.create(
                    business_id=lead.business_id, lead=lead, customer_id=lead.customer_id,
                    title=(lead.recommended_action or 'Follow up with the customer')[:200], due_at=lead.follow_up_at,
                    assigned_to_id=lead.assigned_to_id, business_location_id=lead.business_location_id,
                    department_id=lead.department_id, source='LEGACY')
                FollowUp.objects.filter(pk=fu.pk).update(updated_at=fu.created_at)
                sync_lead_mirror(lead.pk)
        self.stdout.write(f'{"Would create" if dry_run else "Created"} {created} follow-up(s).')
