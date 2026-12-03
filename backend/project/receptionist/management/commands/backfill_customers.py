"""Create customer profiles for leads captured before Milestone 7.

Idempotent and additive: it only creates profiles/contacts/memories and sets
the nullable `customer` link on conversations and leads. It never merges
profiles (two leads with the same typed email stay two profiles, listed as
possible duplicates). Reverse it with --undo, which unlinks and deletes only
profiles this command created (source WEBSITE_CHAT, no staff edits).
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from receptionist.customers.identity import sync_from_lead
from receptionist.models import CapturedLead, ChatConversation, Customer


class Command(BaseCommand):
    help = 'Link existing captured leads to customer profiles (safe to re-run).'

    def add_arguments(self, parser):
        parser.add_argument('--business', type=int, help='Only this business id.')
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--undo', action='store_true',
                            help='Remove profiles created from website chat that staff never touched.')

    def handle(self, business=None, dry_run=False, undo=False, **options):
        if undo:
            return self._undo(business, dry_run)
        leads = CapturedLead.objects.filter(customer__isnull=True).order_by('created_at')
        if business:
            leads = leads.filter(business_id=business)
        total = leads.count()
        self.stdout.write(f'{total} lead(s) without a customer profile.')
        if dry_run:
            return
        linked = 0
        for lead_id in leads.values_list('pk', flat=True).iterator():
            if sync_from_lead(lead_id) is not None:
                linked += 1
        self.stdout.write(self.style.SUCCESS(f'Linked {linked} of {total} lead(s).'))

    @transaction.atomic
    def _undo(self, business, dry_run):
        qs = Customer.objects.filter(source='WEBSITE_CHAT', created_by__isnull=True, status='ACTIVE',
                                     notes__isnull=True, merges_received__isnull=True,
                                     merges_given__isnull=True).exclude(
            events__actor__isnull=False).distinct()
        if business:
            qs = qs.filter(business_id=business)
        ids = list(qs.values_list('pk', flat=True))
        self.stdout.write(f'{len(ids)} untouched website-chat profile(s).')
        if dry_run:
            return
        ChatConversation.objects.filter(customer_id__in=ids).update(customer=None)
        CapturedLead.objects.filter(customer_id__in=ids).update(customer=None)
        Customer.objects.filter(pk__in=ids).delete()
        self.stdout.write(self.style.SUCCESS(f'Removed {len(ids)} profile(s).'))
