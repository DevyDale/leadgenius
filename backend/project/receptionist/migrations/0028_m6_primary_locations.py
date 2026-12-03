"""
Milestone 6: give each existing business that already told us where it is (a
LOCATION knowledge entry) a primary BusinessLocation built from that entry.

* Businesses with no LOCATION entry get nothing - no invented premises.
* Nothing is deleted or changed in the knowledge entries; the location links
  back to the entry through config['knowledge_entry_id'].
* Rows are tagged config['created_by'] = 'migration' so the reverse removes
  exactly these rows and nothing an owner created.
* Billing is unchanged: one location per business is what billing already
  counted (minimum one per business).
"""
from django.db import migrations


def _first(qs, entry_id):
    return (qs.filter(pk=entry_id).first() if entry_id else None) or qs.order_by('created_at').first()


def forwards(apps, schema_editor):
    Business = apps.get_model('receptionist', 'Business')
    BusinessLocation = apps.get_model('receptionist', 'BusinessLocation')
    KnowledgeEntry = apps.get_model('receptionist', 'KnowledgeEntry')
    for business in Business.objects.all().iterator():
        if BusinessLocation.objects.filter(business=business).exists():
            continue
        stored = (business.profile or {}).get('_entries', {}) if isinstance(business.profile, dict) else {}
        entry = _first(KnowledgeEntry.objects.filter(business=business, kind='LOCATION'), stored.get('location'))
        if entry is None:
            continue
        data = entry.data or {}
        hours = _first(KnowledgeEntry.objects.filter(business=business, kind='HOURS'), stored.get('hours'))
        BusinessLocation.objects.create(
            business=business, name=(business.name or 'Main location')[:150], kind='BRANCH',
            address=(data.get('address') or '')[:500], city=(data.get('city') or '')[:200],
            phone=(data.get('phone') or '')[:50], email=(data.get('email') or '')[:254],
            hours=((hours.data or {}).get('days') or {}) if hours else {},
            status='ACTIVE', is_primary=True,
            config={'created_by': 'migration', 'knowledge_entry_id': entry.pk,
                    'hours_entry_id': hours.pk if hours else None})


def backwards(apps, schema_editor):
    BusinessLocation = apps.get_model('receptionist', 'BusinessLocation')
    BusinessLocation.objects.filter(config__created_by='migration').delete()


class Migration(migrations.Migration):
    dependencies = [('receptionist', '0027_m6_platform_foundation')]
    operations = [migrations.RunPython(forwards, backwards)]
