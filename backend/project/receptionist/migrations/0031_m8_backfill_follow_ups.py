"""Phase 2 data step: existing lead follow-up dates become FollowUp records,
so overdue counts are unchanged on deploy (docs/CRM.md). Reversible: the
reverse removes only follow-ups this step created that nobody touched.
Same rules as `manage.py backfill_follow_ups`, which stays for re-runs."""
from django.db import migrations
from django.db.models import F


def forwards(apps, schema_editor):
    CapturedLead = apps.get_model('receptionist', 'CapturedLead')
    FollowUp = apps.get_model('receptionist', 'FollowUp')
    leads = (CapturedLead.objects.filter(follow_up_at__isnull=False).exclude(status__in=('WON', 'LOST'))
             .exclude(follow_ups__isnull=False))
    for lead in leads.iterator():
        fu = FollowUp.objects.create(
            business_id=lead.business_id, lead_id=lead.pk, customer_id=lead.customer_id,
            title=(lead.recommended_action or 'Follow up with the customer')[:200], due_at=lead.follow_up_at,
            assigned_to_id=lead.assigned_to_id, business_location_id=lead.business_location_id,
            department_id=lead.department_id, source='LEGACY', kind='TASK', priority='MEDIUM', status='OPEN')
        FollowUp.objects.filter(pk=fu.pk).update(updated_at=fu.created_at)


def backwards(apps, schema_editor):
    FollowUp = apps.get_model('receptionist', 'FollowUp')
    FollowUp.objects.filter(source='LEGACY', status='OPEN', updated_at=F('created_at')).delete()


class Migration(migrations.Migration):
    dependencies = [('receptionist', '0030_m8_crm')]
    operations = [migrations.RunPython(forwards, backwards)]
