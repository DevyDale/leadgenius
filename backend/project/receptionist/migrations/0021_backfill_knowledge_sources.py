"""
Backfill: give every pre-existing KnowledgeChunk a WEBSITE KnowledgeSource
(one per crawled page) and set each business's knowledge_status, so existing
businesses show their sources and status immediately and keep answering
exactly as before. Legacy chunks keep content_hash='' so their embeddings
(computed without the new title/heading context) are not reused; the next
crawl re-processes those pages with the new chunker.
"""
import hashlib
import re
from urllib.parse import urlparse, urlunparse

from django.db import migrations
from django.db.models import Max


def _normalize(url):
    parsed = urlparse((url or '').strip())
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip('/'), '', parsed.query, ''))


def _hash(text):
    return hashlib.sha256(re.sub(r"[^\w]+", " ", text.lower()).strip().encode('utf-8')).hexdigest()


def forwards(apps, schema_editor):
    Business = apps.get_model('receptionist', 'Business')
    KnowledgeChunk = apps.get_model('receptionist', 'KnowledgeChunk')
    KnowledgeSource = apps.get_model('receptionist', 'KnowledgeSource')

    business_ids = KnowledgeChunk.objects.filter(source__isnull=True).values_list('business_id', flat=True).distinct()
    for business_id in list(business_ids):
        groups = {}
        for chunk in KnowledgeChunk.objects.filter(business_id=business_id, source__isnull=True).order_by('id'):
            groups.setdefault(_normalize(chunk.source_url), []).append(chunk)
        for url, chunks in groups.items():
            source, _ = KnowledgeSource.objects.get_or_create(
                business_id=business_id, kind='WEBSITE', url=url,
                defaults={'title': urlparse(url).path or url},
            )
            raw_text = "\n".join(chunk.text for chunk in chunks)
            source.raw_text = raw_text
            source.content_hash = _hash(raw_text)
            source.version = max(source.version, 1)
            source.status = 'INDEXED'
            source.chunk_count = len(chunks)
            source.last_indexed_at = max(chunk.created_at for chunk in chunks)
            source.last_fetched_at = source.last_indexed_at
            source.save()
            for position, chunk in enumerate(chunks):
                chunk.source_id = source.pk
                chunk.position = position
            KnowledgeChunk.objects.bulk_update(chunks, ['source', 'position'])

    for business in Business.objects.all():
        latest = KnowledgeChunk.objects.filter(business_id=business.pk).aggregate(latest=Max('created_at'))['latest']
        if latest:
            Business.objects.filter(pk=business.pk).update(knowledge_status='INDEXED', knowledge_indexed_at=latest)


def backwards(apps, schema_editor):
    KnowledgeChunk = apps.get_model('receptionist', 'KnowledgeChunk')
    KnowledgeChunk.objects.update(source=None)


class Migration(migrations.Migration):

    dependencies = [
        ('receptionist', '0020_knowledge_sources_and_jobs'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
