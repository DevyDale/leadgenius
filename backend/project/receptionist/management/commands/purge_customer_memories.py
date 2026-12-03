"""Delete expired customer memories (they are already hidden everywhere).
Schedule daily (django-celery-beat or cron); see docs/CUSTOMER_INTELLIGENCE.md."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from receptionist.models import CustomerMemory


class Command(BaseCommand):
    help = 'Delete customer memories past their retention date.'

    def handle(self, **options):
        deleted, _ = CustomerMemory.objects.filter(expires_at__lte=timezone.now()).delete()
        self.stdout.write(f'Deleted {deleted} expired memor{"y" if deleted == 1 else "ies"}.')
