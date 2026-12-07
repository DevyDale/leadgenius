"""Phase 6: on PostgreSQL, make a double-booked table impossible in the
database itself - two ACTIVE allocations of the same table may not overlap
in time. The allocation service already serialises bookings with row
locks (restaurant/availability.py); this is the safety net if code is ever
wrong. Other databases rely on the locks (SQLite serialises writers)."""
from django.db import DatabaseError, migrations, transaction

CONSTRAINT = 'restaurant_table_no_overlap'

MISSING_EXTENSION = (
    'Migration receptionist.0037 needs the PostgreSQL extension btree_gist, and this database role may not '
    'create it. Ask the database administrator (or the hosting dashboard) to run '
    '"CREATE EXTENSION IF NOT EXISTS btree_gist;" in this database, then run migrate again. '
    'Nothing from this migration was applied. See docs/PRODUCTION_DEPLOYMENT_GUIDE.md.')


def _ensure_btree_gist(schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
        if cursor.fetchone():
            return
    try:
        # A savepoint, so a refusal leaves the migration transaction usable
        # long enough to raise a clear error (it is then rolled back whole).
        with transaction.atomic(using=schema_editor.connection.alias):
            schema_editor.execute('CREATE EXTENSION IF NOT EXISTS btree_gist')
    except DatabaseError as exc:
        raise RuntimeError(MISSING_EXTENSION) from exc


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    _ensure_btree_gist(schema_editor)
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
