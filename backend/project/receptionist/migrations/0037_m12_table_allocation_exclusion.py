"""Phase 6: on PostgreSQL, make a double-booked table impossible in the
database itself - two ACTIVE allocations of the same table may not overlap
in time. The allocation service already serialises bookings with row
locks (restaurant/availability.py); this is the safety net if code is ever
wrong. Other databases rely on the locks (SQLite serialises writers)."""
from django.db import migrations

CONSTRAINT = 'restaurant_table_no_overlap'


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute('CREATE EXTENSION IF NOT EXISTS btree_gist')
    schema_editor.execute(
        f'ALTER TABLE receptionist_reservationtable ADD CONSTRAINT {CONSTRAINT} '
        'EXCLUDE USING gist (table_id WITH =, tstzrange(start_at, end_at, \'[)\') WITH &&) WHERE (active)')


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    schema_editor.execute(f'ALTER TABLE receptionist_reservationtable DROP CONSTRAINT IF EXISTS {CONSTRAINT}')


class Migration(migrations.Migration):
    dependencies = [('receptionist', '0036_m12_restaurant')]
    operations = [migrations.RunPython(forwards, backwards)]
