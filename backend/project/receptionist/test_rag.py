"""
Advanced RAG (milestone 1) tests: extraction, chunking, ingestion,
hybrid retrieval, reranking, confidence, conflicts, knowledge gaps,
tenant/business isolation, Celery tasks and the knowledge API.

Embeddings use a deterministic concept-count model (FakeEmbedder) instead of
the real ONNX model: words are mapped to a few meaning "concepts", so
paraphrases with no shared keyword ("work weekends" / "Saturday") are still
similar - enough to exercise semantic retrieval without a network download.
"""
import re
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import chatbot, services, tasks
from .knowledge import chunking, confidence, context, extraction, rerank, retrieval
from .models import Business, ChatbotPersona, KnowledgeChunk, KnowledgeGap, KnowledgeIngestionJob, KnowledgeSource

User = get_user_model()

CONCEPTS = {
    'time': {'hour', 'hours', 'open', 'opening', 'close', 'closed', 'monday', 'tuesday', 'friday', 'saturday',
             'sunday', 'weekend', 'weekends', 'am', 'pm', 'daily', 'when'},
    'price': {'price', 'prices', 'pricing', 'cost', 'costs', '$', 'cheap', 'cheapest', 'expensive', 'fee', 'from',
              'per', 'much'},
    'refund': {'refund', 'refunds', 'return', 'returned', 'refundable', 'non-refundable', 'money'},
    'delivery': {'deliver', 'delivery', 'delivered', 'shipping', 'ship', 'km'},
    'bread': {'sourdough', 'loaf', 'bread', 'seeded', 'classic', 'croissant', 'pastries', 'baked', 'crust', 'seeds'},
    'event': {'catering', 'wedding', 'cake', 'cakes', 'event', 'events', 'classes', 'class', 'celebration', 'party'},
    'location': {'kampala', 'located', 'address', 'street', 'where'},
}


class FakeEmbedder:
    """Counts concept words; also counts calls/texts so tests can assert re-use."""

    def __init__(self):
        self.calls = 0
        self.texts = 0

    def __call__(self, texts):
        self.calls += 1
        self.texts += len(texts)
        out = []
        for text in texts:
            tokens = re.findall(r"[a-z$-]+", text.lower())
            out.append([float(sum(1 for t in tokens if t in words)) for words in CONCEPTS.values()])
        return out


SITE = 'https://riverside-bakery.example.com'
PAGES = {
    SITE: """
<html lang="en"><head><title>Riverside Bakery</title>
<meta name="description" content="Fresh bread in Kampala"></head><body>
<nav><a href="/hours">Hours</a> <a href="/menu">Menu</a> <a href="/services">Services</a>
<a href="/policies">Policies</a> <a href="/index.html">Home</a> <a href="/logo.png">Logo</a>
<a href="https://other.example.com/x">Elsewhere</a></nav>
<h1>Riverside Bakery</h1>
<p>Fresh sourdough and pastries baked daily on Main Street, Kampala.</p>
<p>Order online or call us today.</p>
<script>var tracking = "do not index me";</script>
<footer>Copyright Riverside Bakery</footer>
</body></html>""",
    SITE + '/hours': """
<html><head><title>Opening hours</title></head><body>
<h1>Opening hours</h1>
<ul><li>Monday to Friday: 7am to 6pm</li><li>Saturday: 8am to 2pm</li><li>Sunday: closed</li></ul>
<p>Order online or call us today.</p>
</body></html>""",
    SITE + '/menu': """
<html><head><title>Menu</title></head><body>
<h1>Menu</h1>
<h2>Prices</h2>
<table><tr><th>Product</th><th>Price</th></tr>
<tr><td>Croissant</td><td>$2.50</td></tr>
<tr><td>Classic sourdough loaf</td><td>$6.00</td></tr>
<tr><td>Seeded sourdough loaf</td><td>$7.50</td></tr></table>
<h2>Our breads</h2>
<h3>Classic sourdough</h3><p>A 48-hour fermented white sourdough with a crackly crust.</p>
<h3>Seeded sourdough</h3><p>The classic dough with sunflower, pumpkin and flax seeds for a nuttier loaf.</p>
<p>Order online or call us today.</p>
</body></html>""",
    SITE + '/services': """
<html><head><title>Services</title></head><body>
<h1>Services and pricing</h1>
<p>Event catering for parties and offices, from $300 per event.</p>
<p>Custom wedding cakes, from $250 per cake.</p>
<p>Weekend baking classes, $40 per person.</p>
<p>Order online or call us today.</p>
</body></html>""",
    SITE + '/policies': """
<html><head><title>Policies</title></head><body>
<h2>Refund policy</h2>
<p>Unopened items can be returned within 7 days for a full refund. Custom cakes are non-refundable once baking has started.</p>
<h2>Delivery</h2>
<p>We deliver within 10 km of the shop for a $5 fee. Orders over $50 are delivered free.</p>
</body></html>""",
}
PAGES[SITE + '/index.html'] = PAGES[SITE]


def fake_fetch(pages):
    def fetch(url):
        key = url.rstrip('/')
        if key not in pages:
            raise requests.RequestException('Website returned HTTP 404.')
        value = pages[key]
        if isinstance(value, Exception):
            raise value
        return value
    return fetch


def make_pdf(pages_text):
    """Minimal valid PDF with one Helvetica text line per entry, one page each."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages_text:
        stream = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(f"({line}) '" for line in lines) + " ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_ref = len(objects)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_ref} 0 R >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    body, offsets = "%PDF-1.4\n", []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body.encode('latin-1')))
        body += f"{number} 0 obj\n{obj}\nendobj\n"
    xref = len(body.encode('latin-1'))
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return body.encode('latin-1')


class RagTestCase(TestCase):
    def setUp(self):
        # Chat throttle counters live in the cache; never leak them into
        # other test modules (the shared 127.0.0.1 global-IP limit is 60/min).
        cache.clear()
        self.addCleanup(cache.clear)
        retrieval.clear_caches()
        rerank.reset()
        self.embedder = FakeEmbedder()
        self.embed_patch = patch('receptionist.services.embed_texts', side_effect=self.embedder)
        self.embed_patch.start()
        self.addCleanup(self.embed_patch.stop)
        self.addCleanup(retrieval.clear_caches)
        self.addCleanup(rerank.reset)
        self.owner = User.objects.create_user(username='baker', password='pw', email='baker@example.com')
        self.tenant = Tenant.objects.create(name='Bakery Co', owner=self.owner, is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.owner, role='OWNER')
        self.business = Business.objects.create(tenant=self.tenant, name='Riverside Bakery', website_url=SITE)

    def crawl(self, business=None, pages=PAGES):
        business = business or self.business
        with patch('receptionist.services._fetch', side_effect=fake_fetch(pages)):
            tasks.run_crawl(business.id)
        business.refresh_from_db()
        return KnowledgeIngestionJob.objects.filter(business=business, kind='CRAWL').first()

    def search(self, query, business=None, **kwargs):
        return services.query_business_knowledge(business or self.business, query, top_k=kwargs.pop('top_k', 4),
                                                 **kwargs)


# ── 1. Extraction ─────────────────────────────────────────────────────────

class ExtractionTests(TestCase):
    def test_html_keeps_structure_and_drops_chrome(self):
        page = extraction.extract_html(PAGES[SITE + '/menu'], SITE + '/menu')
        self.assertEqual(page.title, 'Menu')
        self.assertIn('# Menu', page.text)
        self.assertIn('## Prices', page.text)
        self.assertIn('### Classic sourdough', page.text)
        self.assertIn('Croissant | $2.50', page.text)
        home = extraction.extract_html(PAGES[SITE], SITE)
        self.assertNotIn('do not index me', home.text)
        self.assertNotIn('Copyright', home.text)
        self.assertEqual(home.metadata['language'], 'en')
        self.assertEqual(home.metadata['description'], 'Fresh bread in Kampala')

    def test_internal_links_are_same_site_html_and_deduplicated(self):
        page = extraction.extract_html(PAGES[SITE], SITE)
        links = [extraction.normalize_url(u) for u in extraction.internal_links(SITE, page.links)]
        self.assertIn(SITE + '/hours', links)
        self.assertNotIn(SITE + '/logo.png', links)
        self.assertFalse(any('other.example.com' in link for link in links))
        self.assertEqual(len(links), len(set(links)))

    def test_normalize_url_strips_tracking_fragment_and_trailing_slash(self):
        self.assertEqual(extraction.normalize_url('HTTPS://Example.com/a/?utm_source=x&id=2#top'),
                         'https://example.com/a?id=2')

    def test_boilerplate_repeated_on_most_pages_is_removed(self):
        pages = [extraction.extract_html(PAGES[url], url) for url in (SITE, SITE + '/hours', SITE + '/menu',
                                                                      SITE + '/services')]
        extraction.strip_boilerplate(pages)
        self.assertFalse(any('Order online or call us today.' in p.text for p in pages))
        self.assertIn('Saturday: 8am to 2pm', pages[1].text)

    def test_content_hash_ignores_case_and_spacing(self):
        self.assertEqual(extraction.content_hash('Open  Daily!'), extraction.content_hash('open daily'))
        self.assertNotEqual(extraction.content_hash('open daily'), extraction.content_hash('closed daily'))


# ── 2. Document processing + chunking ────────────────────────────────────

class DocumentProcessingTests(TestCase):
    def test_pdf_text_pages_and_headings(self):
        data = make_pdf([['DELIVERY POLICY', 'We deliver within 10 km for a $5 fee.'],
                         ['Refund Policy', 'Unopened items can be returned within 7 days.']])
        text, pages, mime, _meta = extraction.extract_upload('policies.pdf', data)
        self.assertEqual((pages, mime), (2, 'application/pdf'))
        self.assertIn(extraction.PAGE_BREAK, text)
        chunks = chunking.chunk_structured_text(text, title='Policies')
        self.assertTrue(any(c.page_number == 2 and 'returned within 7 days' in c.text for c in chunks))
        self.assertTrue(any('DELIVERY POLICY' in c.heading for c in chunks))

    def test_rejects_unsupported_corrupt_and_oversized_files(self):
        for name, data in (('virus.exe', b'MZ'), ('broken.pdf', b'%PDF-1.4 not really'),
                           ('big.txt', b'x' * (extraction.MAX_DOCUMENT_BYTES + 1))):
            with self.assertRaises(extraction.ExtractionError):
                extraction.extract_upload(name, data)

    def test_text_and_csv_uploads(self):
        text, _, _, _ = extraction.extract_upload('faq.md', b'# FAQ\n\n## Parking\nFree parking behind the shop.')
        chunk = chunking.chunk_structured_text(text)[0]
        self.assertEqual(chunk.heading, 'FAQ › Parking')
        csv_text, _, mime, _ = extraction.extract_upload('prices.csv', b'Item,Price\nBagel,$1.50\n')
        self.assertEqual(mime, 'text/csv')
        self.assertIn('Bagel | $1.50', csv_text)

    def test_chunker_respects_sections_size_and_overlap(self):
        long_section = '## Story\n' + ' '.join(f'Sentence number {i} about our bakery history.' for i in range(60))
        text = '# Riverside\n## Hours\nOpen daily 7am to 6pm.\n## Parking\nFree parking.\n' + long_section
        chunks = chunking.chunk_structured_text(text, title='About')
        self.assertTrue(all(len(c.text) <= chunking.CHUNK_MAX_CHARS for c in chunks))
        story = [c for c in chunks if c.heading == 'Riverside › Story']
        self.assertGreater(len(story), 1)
        # one-sentence overlap between consecutive pieces of a split section
        last_sentence = story[0].text.split('\n')[-1].split('. ')[-1]
        self.assertIn(last_sentence.rstrip('.'), story[1].text)
        # tiny adjacent sections merge, keeping their sub-heading as a label
        merged = chunks[0]
        self.assertIn('Open daily', merged.text)
        self.assertIn('Parking:', merged.text)
        self.assertTrue(merged.embed_text.startswith('About\n'))
        self.assertEqual([c.position for c in chunks], list(range(len(chunks))))


# ── 3-8. Ingestion, retrieval, reranking, duplicates ─────────────────────

class IngestionTests(RagTestCase):
    def test_crawl_creates_sources_jobs_and_status(self):
        job = self.crawl()
        self.assertEqual(job.status, 'SUCCEEDED')
        self.assertEqual(self.business.knowledge_status, 'INDEXED')
        self.assertIsNotNone(self.business.knowledge_indexed_at)
        self.assertEqual(self.business.status, 'LIVE')  # learning takes the assistant live on its own
        urls = set(self.business.knowledge_sources.values_list('url', flat=True))
        self.assertEqual(urls, {SITE, SITE + '/hours', SITE + '/menu', SITE + '/services', SITE + '/policies'})
        self.assertEqual(job.stats['duplicate_pages_skipped'], 1)  # /index.html == /
        chunk = KnowledgeChunk.objects.filter(business=self.business, text__contains='Saturday').first()
        self.assertEqual(chunk.heading, 'Opening hours')
        self.assertEqual(chunk.source.url, SITE + '/hours')
        self.assertFalse(KnowledgeChunk.objects.filter(text__contains='Order online or call us').exists())

    def test_recrawl_unchanged_site_reuses_everything(self):
        self.crawl()
        before = set(KnowledgeChunk.objects.values_list('id', flat=True))
        embedded_texts = self.embedder.texts
        job = self.crawl()
        self.assertEqual(job.stats['pages_unchanged'], 5)
        self.assertEqual(job.stats['chunks_embedded'], 0)
        self.assertEqual(self.embedder.texts, embedded_texts)  # no chunk re-embedded
        self.assertEqual(before, set(KnowledgeChunk.objects.values_list('id', flat=True)))

    def test_changed_page_only_reembeds_changed_chunks_and_bumps_version(self):
        self.crawl()
        source = KnowledgeSource.objects.get(url=SITE + '/policies')
        changed = dict(PAGES)
        changed[SITE + '/policies'] = PAGES[SITE + '/policies'].replace('for a $5 fee', 'for a $8 fee')
        job = self.crawl(pages=changed)
        self.assertEqual(job.stats['pages_indexed'], 1)
        self.assertEqual(job.stats['chunks_embedded'], 1)
        self.assertGreaterEqual(job.stats['embeddings_reused'], 0)
        source.refresh_from_db()
        self.assertEqual(source.version, 2)
        self.assertTrue(KnowledgeChunk.objects.filter(text__contains='$8 fee').exists())
        self.assertFalse(KnowledgeChunk.objects.filter(text__contains='$5 fee').exists())

    def test_partial_failure_keeps_previous_page_knowledge(self):
        self.crawl()
        broken = dict(PAGES)
        broken[SITE + '/menu'] = requests.RequestException('Website returned HTTP 500.')
        job = self.crawl(pages=broken)
        self.assertEqual(job.status, 'PARTIAL')
        self.assertEqual(job.failures[0]['url'], SITE + '/menu')
        self.assertEqual(self.business.knowledge_status, 'PARTIAL')
        self.assertEqual(self.business.crawl_error, '')
        self.assertTrue(KnowledgeChunk.objects.filter(text__contains='Croissant').exists())

    def test_removed_page_loses_its_knowledge(self):
        self.crawl()
        smaller = {k: v for k, v in PAGES.items() if not k.endswith('/services')}
        job = self.crawl(pages=smaller)
        self.assertEqual(job.stats['pages_removed'], 1)
        self.assertFalse(KnowledgeChunk.objects.filter(text__contains='wedding cakes').exists())

    def test_homepage_failure_keeps_previous_knowledge_and_status(self):
        self.crawl()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        count = KnowledgeChunk.objects.count()
        job = self.crawl(pages={})
        self.assertEqual(job.status, 'FAILED')
        self.assertIn('Could not fetch', self.business.crawl_error)
        self.assertEqual(self.business.status, 'LIVE')
        self.assertEqual(KnowledgeChunk.objects.count(), count)

    def test_embedding_failure_leaves_knowledge_unchanged(self):
        self.crawl()
        count = KnowledgeChunk.objects.count()
        changed = dict(PAGES)
        changed[SITE + '/hours'] = PAGES[SITE + '/hours'].replace('7am', '6am')
        with patch('receptionist.services.embed_texts', side_effect=RuntimeError('model down')):
            job = self.crawl(pages=changed)
        self.assertEqual(job.status, 'FAILED')
        self.assertIn('previous knowledge is unchanged', self.business.crawl_error)
        self.assertEqual(KnowledgeChunk.objects.count(), count)
        self.assertTrue(KnowledgeChunk.objects.filter(text__contains='7am').exists())

    def test_identical_chunks_across_sources_are_stored_once(self):
        pages = {SITE: PAGES[SITE].replace('<a href="/hours">', '<a href="/hours"><a href="/hours-copy">'),
                 SITE + '/hours': PAGES[SITE + '/hours'],
                 SITE + '/hours-copy': PAGES[SITE + '/hours'].replace('<title>Opening hours', '<title>Hours copy')}
        job = self.crawl(pages=pages)
        self.assertEqual(KnowledgeChunk.objects.filter(text__contains='Saturday').count(), 1)
        self.assertEqual(job.stats['duplicate_pages_skipped'] + job.stats['duplicate_chunks_skipped'], 1)

    def test_owner_correction_survives_recrawl_of_unchanged_page(self):
        self.crawl()
        chunk = KnowledgeChunk.objects.get(text__contains='Saturday')
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.patch(f'/api/receptionist/businesses/{self.business.id}/knowledge/{chunk.id}/',
                                {'text': chunk.text + '\nBank holidays: 9am to 1pm.'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.crawl()
        self.assertTrue(KnowledgeChunk.objects.filter(text__contains='Bank holidays').exists())


class RetrievalTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()

    def test_weekend_question_matches_listed_days_by_keyword(self):
        results = self.search('Do you work weekends?')
        self.assertIn('Saturday', results[0]['text'])
        self.assertEqual(results[0]['signals']['lexical_coverage'], 1.0)

    def test_query_phrases_map_to_intent(self):
        self.assertIn('refund', retrieval.query_terms('Can I get my money back if I change my mind?'))
        self.assertIn('price', retrieval.query_terms('How much is a loaf?'))
        self.assertEqual([sorted(g) for g in retrieval.query_groups('weekends')], [['saturday', 'sunday', 'weekend']])

    def test_keyword_retrieval_works_without_embeddings(self):
        with patch('receptionist.services.embed_texts', side_effect=RuntimeError('embedding down')):
            retrieval.clear_caches()
            results = self.search('What is your refund policy?')
        self.assertIn('full refund', results[0]['text'])
        self.assertIsNone(results[0]['signals']['cosine'])

    def test_semantic_retrieval_finds_paraphrase_without_shared_keywords(self):
        results = self.search('When can I come by?')
        self.assertTrue(results)
        self.assertIn('Saturday', results[0]['text'])
        self.assertEqual(results[0]['signals']['bm25'], 0.0)  # found by meaning, not keywords
        self.assertEqual(results.assessment.level, 'MODERATE')  # meaning-only match -> cautious

    def test_hybrid_fusion_prefers_passage_supported_by_both_signals(self):
        results = self.search('How much is delivery?')
        self.assertIn('deliver within 10 km', results[0]['text'])
        signals = results[0]['signals']
        self.assertGreater(signals['bm25'], 0)
        self.assertGreater(signals['cosine'], 0.5)

    def test_metadata_filters(self):
        KnowledgeSource.objects.create(business=self.business, kind='TEXT', title='FAQ', raw_text='Refunds take 3 days.')
        source = KnowledgeSource.objects.get(kind='TEXT')
        from .knowledge import indexing
        indexing.index_source(source)
        only_docs = self.search('refund', filters={'source_kinds': ['TEXT']})
        self.assertTrue(only_docs)
        self.assertTrue(all(p['source_kind'] == 'TEXT' for p in only_docs))
        only_policies = self.search('refund', filters={'url_prefix': SITE + '/policies'})
        self.assertTrue(all(p['source_url'].startswith(SITE + '/policies') for p in only_policies))
        none = self.search('refund', filters={'source_ids': [-1]})
        self.assertEqual(list(none), [])

    def test_index_cache_sees_edits_immediately(self):
        self.search('What is your refund policy?')
        chunk = KnowledgeChunk.objects.get(text__contains='full refund')
        chunk.text = chunk.text.replace('7 days', '14 days')
        chunk.save()
        self.assertIn('14 days', self.search('What is your refund policy?')[0]['text'])
        chunk.delete()
        self.assertNotIn('full refund', ' '.join(p['text'] for p in self.search('refund policy')))

    def test_query_embedding_is_cached(self):
        self.search('What are your opening hours?')
        calls = self.embedder.calls
        self.search('what are your  OPENING hours?')
        self.assertEqual(self.embedder.calls, calls)


class FakeReranker:
    name = 'fake'

    def __init__(self, model_name):
        pass

    def score(self, query, passages):
        return [0.99 if 'baking classes' in p else 0.01 for p in passages]


class BrokenReranker(FakeReranker):
    def score(self, query, passages):
        raise RuntimeError('onnx exploded')


class RerankTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()
        self.addCleanup(rerank.PROVIDERS.pop, 'fake', None)
        self.addCleanup(rerank.PROVIDERS.pop, 'broken', None)

    def test_reranker_reorders_and_contributes_to_confidence(self):
        question = 'Do you work weekends?'
        self.assertIn('Saturday', self.search(question)[0]['text'])  # default order
        rerank.PROVIDERS['fake'] = FakeReranker
        with override_settings(RAG_RERANKER_PROVIDER='fake'):
            results = self.search(question)
        self.assertIn('baking classes', results[0]['text'])  # reranker's judgement wins
        self.assertEqual(results[0]['signals']['rerank'], 0.99)
        self.assertLess(results[1]['score'], results[0]['score'])

    def test_reranker_failure_falls_back_to_fused_order_and_backs_off(self):
        rerank.PROVIDERS['broken'] = BrokenReranker
        with override_settings(RAG_RERANKER_PROVIDER='broken'):
            results = self.search('What is your refund policy?')
            self.assertIn('full refund', results[0]['text'])
            self.assertIsNone(results[0]['signals']['rerank'])
            self.assertTrue(rerank.status()['backing_off'])
            self.assertIsNone(rerank.score('q', ['p']))

    def test_unknown_or_disabled_provider_is_a_no_op(self):
        with override_settings(RAG_RERANKER_PROVIDER='does-not-exist'):
            self.assertIsNone(rerank.score('q', ['p']))
        with override_settings(RAG_RERANKER_PROVIDER='none'):
            self.assertIsNone(rerank.score('q', ['p']))


# ── 9-11. Confidence, conflicts, knowledge gaps, realistic questions ─────

SCENARIOS = [
    # (question, text that must appear in the top passages, minimum level)
    ('What are your opening hours?', 'Saturday: 8am to 2pm', 'HIGH'),
    ('What is your cheapest product?', 'Croissant | $2.50', 'HIGH'),
    ('Compare your two most expensive services', 'from $300 per event', 'HIGH'),
    ('What is your refund policy?', 'non-refundable once baking has started', 'HIGH'),
    ('Do you offer delivery?', 'deliver within 10 km', 'HIGH'),
    ('What is the difference between the classic sourdough and the seeded sourdough?', 'sunflower, pumpkin', 'HIGH'),
]
LEVEL_ORDER = {'LOW': 0, 'MODERATE': 1, 'HIGH': 2}


def legacy_query(business, query, top_k=3):
    """The pre-milestone retrieval (lexical gate + cosine re-sort), kept here
    only to measure the improvement against."""
    import math
    from collections import Counter
    stop = frozenset('a an and are as at be can could do does for from have how i in is it me my of on or please '
                     'tell that the their there this to us we what when where which who why will with would you '
                     'your about'.split())
    synonyms = {'cost': 'price', 'pricing': 'price', 'prices': 'price', 'charges': 'price', 'fees': 'price',
                'opening': 'hour', 'hours': 'hour', 'open': 'hour', 'times': 'hour', 'services': 'service',
                'offering': 'service', 'offer': 'service', 'offers': 'service'}

    def terms(text):
        return [synonyms.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in stop and len(w) > 1]

    chunks = list(business.knowledge_chunks.order_by('id').values('text', 'source_url', 'embedding')[:300])
    q = set(terms(query))
    if not q:
        return []
    candidates = []
    for chunk in chunks:
        doc = Counter(terms(chunk['text']))
        matched = sum(1 for w in q if doc[w])
        if matched:
            candidates.append((0.55 + 0.4 * matched / len(q), chunk))
    qv = services.embed_texts([query])[0]

    def cos(a, b):
        na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
        return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0
    candidates.sort(key=lambda row: cos(qv, row[1]['embedding']), reverse=True)
    return [{'text': c['text'], 'score': s} for s, c in candidates[:top_k]]


class RealisticQuestionTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()

    def test_scenarios_retrieve_the_right_information_with_enough_confidence(self):
        for question, expected, minimum in SCENARIOS:
            with self.subTest(question=question):
                results = self.search(question)
                context_text, _ = context.build_context(results)
                self.assertIn(expected, context_text)
                self.assertGreaterEqual(LEVEL_ORDER[results.assessment.level], LEVEL_ORDER[minimum],
                                        results.assessment.to_dict())

    def test_unknown_question_is_low_confidence(self):
        results = self.search('Can you tell me about your helicopter tours?')
        self.assertEqual(results.assessment.level, 'LOW')

    def test_retrieval_quality_improves_on_previous_implementation(self):
        """Hit rate: expected text inside the top passages handed to the model
        (legacy: top 4 by its own order; new: the selected context)."""
        questions = SCENARIOS + [('Do you work weekends?', 'Saturday: 8am to 2pm', 'MODERATE'),
                                 ('How much does a wedding cake cost?', 'wedding cakes, from $250', 'HIGH')]
        new_hits = legacy_hits = 0
        for question, expected, _ in questions:
            context_text, _ = context.build_context(self.search(question))
            new_hits += expected in context_text
            # legacy also answered only when its own score passed 0.55
            legacy = [p for p in legacy_query(self.business, question, top_k=4) if p['score'] >= 0.55]
            legacy_hits += any(expected in p['text'] for p in legacy)
        self.assertEqual(new_hits, len(questions))
        self.assertGreater(new_hits, legacy_hits)


class ConflictTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()
        source = KnowledgeSource.objects.create(
            business=self.business, kind='TEXT', title='2024 price list',
            raw_text='# Price list\nClassic sourdough loaf: $5.00\nCroissant: $2.50')
        from .knowledge import indexing
        indexing.index_source(source)

    def test_conflicting_prices_are_detected_and_capped_at_moderate(self):
        results = self.search('How much is the classic sourdough loaf?')
        self.assertTrue(results.assessment.conflict, results.assessment.to_dict())
        self.assertEqual(results.assessment.level, 'MODERATE')
        self.assertIn('$5', results.assessment.conflict_detail)
        self.assertIn('$6', results.assessment.conflict_detail)

    def test_agreeing_prices_are_not_a_conflict(self):
        results = self.search('How much is a croissant?')
        self.assertFalse(results.assessment.conflict)

    def test_different_items_with_different_prices_are_not_a_conflict(self):
        self.assertFalse(self.search('What are your prices?').assessment.conflict)

    @patch('receptionist.chatbot._call_groq', return_value='Our records show two prices; the team can confirm.')
    def test_chat_tells_model_about_conflict_and_records_gap(self, ai):
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        response = APIClient().post(f'/api/receptionist/businesses/{self.business.id}/chat/',
                                    {'message': 'How much is the classic sourdough loaf?'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data['escalated'])
        self.assertEqual(response.data['tier_used'], 'TIER2_ESCALATED')
        system_prompt = ai.call_args.args[1][0]['content']
        self.assertIn('disagree', system_prompt)
        self.assertNotIn('confidence', response.data)  # internals never reach visitors
        self.assertTrue(KnowledgeGap.objects.filter(business=self.business).exists())


class ChatbotIntegrationTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()
        self.business.status = 'LIVE'
        self.business.save(update_fields=['status'])
        self.client = APIClient()

    def chat(self, message):
        return self.client.post(f'/api/receptionist/businesses/{self.business.id}/chat/', {'message': message},
                                format='json')

    @patch('receptionist.chatbot._call_groq', return_value="We're open 7am to 6pm on weekdays and 8am to 2pm Saturday.")
    def test_confident_answer_uses_labelled_budgeted_context(self, ai):
        response = self.chat('What are your opening hours?')
        self.assertEqual(response.data['tier_used'], 'TIER1_FAST')
        self.assertEqual(response.data['sources'][0], SITE + '/hours')
        prompt = ai.call_args.args[1][0]['content']
        self.assertIn('[Source 1: Opening hours', prompt)
        self.assertIn('Saturday: 8am to 2pm', prompt)
        self.assertLess(len(prompt), 6000 + 2500)

    @patch('receptionist.chatbot._call_groq')
    def test_unknown_question_is_passed_on_without_calling_model_and_records_gap(self, ai):
        response = self.chat('Can you tell me about your helicopter tours?')
        self.assertFalse(response.data['escalated'])
        self.assertIn('passed your question to our team', response.data['reply'])
        ai.assert_not_called()
        gap = KnowledgeGap.objects.get(business=self.business)
        self.assertIn('helicopter', gap.representative_question)
        self.assertEqual(response.data['sources'], [])

    @patch('receptionist.chatbot._call_groq', return_value='HANDOFF')
    def test_model_refusal_records_gap(self, ai):
        response = self.chat('What is your refund policy for gift cards?')
        self.assertFalse(response.data['escalated'])
        self.assertEqual(KnowledgeGap.objects.filter(business=self.business).count(), 1)

    @patch('receptionist.chatbot._call_groq', return_value='We are open Saturdays 8am to 2pm.')
    def test_moderate_confidence_asks_model_to_be_cautious(self, ai):
        persona = self.business.get_default_persona()
        result = chatbot.answer_question(self.business, persona, 'When can I come by?')
        self.assertEqual(result['confidence']['level'], 'MODERATE')
        self.assertEqual(result['tier_used'], 'TIER2_ESCALATED')
        self.assertIn('only partly cover', ai.call_args.args[1][0]['content'])

    @patch('receptionist.chatbot._call_groq', return_value='Fine.')
    def test_legacy_plain_list_results_still_work(self, ai):
        persona = self.business.get_default_persona()
        with patch('receptionist.services.query_business_knowledge',
                   return_value=[{'text': 'We open at 7am.', 'source_url': SITE, 'score': 0.9}]):
            result = chatbot.answer_question(self.business, persona, 'When do you open?')
        self.assertEqual((result['reason'], result['tier_used'], result['sources']), ('answered', 'TIER1_FAST', [SITE]))

    def test_long_history_is_trimmed(self):
        history = [{'role': 'user', 'content': 'x' * 5000}] * 20
        trimmed = context.trim_history(history)
        self.assertEqual(len(trimmed), context.HISTORY_TURNS)
        self.assertTrue(all(len(t['content']) <= context.HISTORY_CHARS_PER_TURN + 2 for t in trimmed))


class ContextConstructionTests(TestCase):
    def test_drops_duplicates_and_weak_passages_and_respects_budget(self):
        passages = [
            {'text': 'Open 7am to 6pm on weekdays.', 'source_url': 'a', 'score': 0.9},
            {'text': 'Open 7am to 6pm on weekdays!', 'source_url': 'b', 'score': 0.85},
            {'text': 'We sell coffee.', 'source_url': 'c', 'score': 0.2},
            {'text': 'Saturday 8am to 2pm. ' * 400, 'source_url': 'd', 'score': 0.8},
        ]
        text, used = context.build_context(passages, budget=1000)
        self.assertEqual([p['source_url'] for p in used], ['a', 'd'])
        self.assertLessEqual(len(text), 1000 + 200)
        self.assertTrue(used[1]['text'].endswith('…'))

    def test_assessment_thresholds(self):
        self.assertEqual(confidence.level_for(0.7), 'HIGH')
        self.assertEqual(confidence.level_for(0.6), 'MODERATE')
        self.assertEqual(confidence.level_for(0.3), 'LOW')
        self.assertEqual(confidence.passage_confidence({'lexical_coverage': 1.0}), 0.95)  # legacy formula
        self.assertEqual(confidence.passage_confidence({'lexical_coverage': 0.0}), 0.0)


class KnowledgeGapTests(RagTestCase):
    def test_similar_questions_group_into_one_gap(self):
        services.record_knowledge_gap(self.business, 'Do you deliver on weekends?')
        services.record_knowledge_gap(self.business, 'Do you deliver at weekends?')
        services.record_knowledge_gap(self.business, 'Can I bring my dog?')
        gaps = KnowledgeGap.objects.filter(business=self.business)
        self.assertEqual(gaps.count(), 2)
        self.assertEqual(gaps.order_by('-occurrence_count').first().occurrence_count, 2)


# ── 12-13. Tenant and business isolation ─────────────────────────────────

class IsolationTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.crawl()
        self.rival_owner = User.objects.create_user(username='rival', password='pw', email='rival@example.com')
        self.rival_tenant = Tenant.objects.create(name='Rival Co', owner=self.rival_owner, is_active=True)
        TenantMembership.objects.create(tenant=self.rival_tenant, user=self.rival_owner, role='OWNER')
        self.rival = Business.objects.create(tenant=self.rival_tenant, name='Rival Bakery', website_url='https://rival.example.com',
                                             status='LIVE')
        rival_source = KnowledgeSource.objects.create(
            business=self.rival, kind='TEXT', title='Rival secrets',
            raw_text='# Refund policy\nRIVAL-SECRET: no refunds ever. Sourdough loaf $99.')
        from .knowledge import indexing
        indexing.index_source(rival_source)
        self.rival_source = rival_source
        self.sibling = Business.objects.create(tenant=self.tenant, name='Sibling Cafe', website_url='https://sibling.example.com')
        sibling_source = KnowledgeSource.objects.create(business=self.sibling, kind='TEXT', title='Sibling',
                                                        raw_text='# Refund policy\nSIBLING-ONLY: refunds within 30 days.')
        indexing.index_source(sibling_source)

    def test_retrieval_never_crosses_tenants_or_businesses(self):
        for question in ('What is your refund policy?', 'refund', 'How much is a sourdough loaf?', 'RIVAL-SECRET'):
            ours = ' '.join(p['text'] for p in self.search(question))
            self.assertNotIn('RIVAL-SECRET', ours)
            self.assertNotIn('SIBLING-ONLY', ours)
            theirs = ' '.join(p['text'] for p in self.search(question, business=self.rival))
            self.assertNotIn('full refund', theirs)
            self.assertNotIn('SIBLING-ONLY', theirs)

    def test_cached_index_is_per_business(self):
        self.search('refund')
        self.search('refund', business=self.rival)
        self.assertNotEqual(retrieval.get_index(self.business).rows[0].source_url,
                            retrieval.get_index(self.rival).rows[0].source_url)
        self.assertTrue(all(r.chunk_id in set(self.rival.knowledge_chunks.values_list('id', flat=True))
                            for r in retrieval.get_index(self.rival).rows))

    def test_source_ids_from_another_business_match_nothing(self):
        results = self.search('refund', filters={'source_ids': [self.rival_source.id]})
        self.assertEqual(list(results), [])
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.post(f'/api/receptionist/businesses/{self.business.id}/query/',
                               {'query': 'refund', 'source_ids': [self.rival_source.id]}, format='json')
        self.assertEqual(response.data['results'], [])

    def test_api_denies_cross_tenant_knowledge_access(self):
        client = APIClient()
        client.force_authenticate(self.owner)
        base = f'/api/receptionist/businesses/{self.rival.id}'
        self.assertEqual(client.get(f'{base}/knowledge/').status_code, 404)
        self.assertEqual(client.get(f'{base}/knowledge/status/').status_code, 404)
        self.assertEqual(client.get(f'{base}/knowledge/sources/').status_code, 404)
        self.assertEqual(client.get(f'{base}/knowledge/jobs/').status_code, 404)
        self.assertEqual(client.post(f'{base}/query/', {'query': 'refund'}, format='json').status_code, 404)
        self.assertEqual(client.post(f'{base}/knowledge/sources/', {'title': 'x', 'text': 'y'}, format='json').status_code, 404)
        self.assertEqual(client.post(f'{base}/knowledge/reindex/').status_code, 404)
        self.assertEqual(client.delete(f'{base}/knowledge/sources/{self.rival_source.id}/').status_code, 404)
        # Own business URL + the rival's source id is still a 404, never a delete.
        own = f'/api/receptionist/businesses/{self.business.id}'
        self.assertEqual(client.delete(f'{own}/knowledge/sources/{self.rival_source.id}/').status_code, 404)
        self.assertEqual(client.post(f'{own}/knowledge/sources/{self.rival_source.id}/reindex/').status_code, 404)
        self.assertEqual(client.get(f'{own}/knowledge/?source={self.rival_source.id}').data, [])
        self.assertTrue(KnowledgeSource.objects.filter(pk=self.rival_source.pk).exists())

    @patch('receptionist.chatbot._call_groq', return_value='No refunds ever.')
    def test_public_chat_only_grounds_in_that_business(self, ai):
        response = APIClient().post(f'/api/receptionist/businesses/{self.rival.id}/chat/',
                                    {'message': 'What is your refund policy?'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        prompt = ai.call_args.args[1][0]['content']
        self.assertIn('RIVAL-SECRET', prompt)
        self.assertNotIn('full refund', prompt)
        self.assertNotIn('SIBLING-ONLY', prompt)


# ── 14-15. Celery tasks and the knowledge API ────────────────────────────

class KnowledgeApiTests(RagTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.base = f'/api/receptionist/businesses/{self.business.id}'

    def test_endpoints_require_authentication(self):
        anonymous = APIClient()
        for method, path in (('get', '/knowledge/status/'), ('get', '/knowledge/sources/'), ('post', '/knowledge/sources/'),
                             ('post', '/knowledge/reindex/'), ('get', '/knowledge/jobs/')):
            self.assertIn(getattr(anonymous, method)(self.base + path).status_code, (401, 403), path)

    @patch('receptionist.tasks.enqueue', return_value=True)
    def test_text_source_upload_is_queued_then_indexed(self, enqueue):
        response = self.client.post(f'{self.base}/knowledge/sources/',
                                    {'title': 'FAQ', 'text': '## Parking\nFree parking behind the shop.'}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data['source']['status'], 'PENDING')
        self.assertEqual(response.data['job']['status'], 'PENDING')
        source_id, job_id = response.data['source']['id'], response.data['job']['id']
        enqueue.assert_called_once_with(tasks.index_knowledge_source, source_id, job_id)
        self.business.refresh_from_db()
        self.assertEqual(self.business.knowledge_status, 'PENDING')
        tasks.index_knowledge_source(source_id, job_id)
        source = KnowledgeSource.objects.get(pk=source_id)
        self.assertEqual((source.status, source.chunk_count), ('INDEXED', 1))
        self.assertEqual(KnowledgeIngestionJob.objects.get(pk=job_id).status, 'SUCCEEDED')
        status_data = self.client.get(f'{self.base}/knowledge/status/').data
        self.assertEqual(status_data['status'], 'INDEXED')
        self.assertEqual(status_data['sources_by_kind'], {'TEXT': 1})
        self.assertIn('Free parking', self.client.get(f'{self.base}/knowledge/?source={source_id}').data[0]['text'])
        # same content again is rejected as a duplicate
        again = self.client.post(f'{self.base}/knowledge/sources/',
                                 {'title': 'FAQ copy', 'text': '## Parking\nFree parking behind the shop.'}, format='json')
        self.assertEqual(again.status_code, 409)

    @patch('receptionist.tasks.enqueue', return_value=True)
    def test_pdf_upload_and_reindex(self, enqueue):
        pdf = SimpleUploadedFile('menu.pdf', make_pdf([['Menu', 'Bagel with cream cheese costs $3.']]),
                                 content_type='application/pdf')
        response = self.client.post(f'{self.base}/knowledge/sources/', {'file': pdf}, format='multipart')
        self.assertEqual(response.status_code, 202, response.data)
        source = response.data['source']
        self.assertEqual((source['kind'], source['page_count'], source['file_name']), ('DOCUMENT', 1, 'menu.pdf'))
        self.assertTrue(source['source_key'].startswith('document://'))
        tasks.index_knowledge_source(source['id'], response.data['job']['id'])
        results = services.query_business_knowledge(self.business, 'How much is a bagel?')
        self.assertIn('$3', results[0]['text'])
        self.assertEqual(results[0]['page_number'], 1)
        reindex = self.client.post(f'{self.base}/knowledge/sources/{source["id"]}/reindex/')
        self.assertEqual(reindex.status_code, 202)
        tasks.index_knowledge_source(source['id'], reindex.data['id'])
        self.assertEqual(KnowledgeIngestionJob.objects.get(pk=reindex.data['id']).stats['chunks_embedded'], 0)

    def test_bad_uploads_are_rejected_with_reason(self):
        bad = SimpleUploadedFile('photo.png', b'\x89PNG', content_type='image/png')
        response = self.client.post(f'{self.base}/knowledge/sources/', {'file': bad}, format='multipart')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Upload a PDF', response.data['error'])
        self.assertEqual(self.client.post(f'{self.base}/knowledge/sources/', {'title': 'x'}, format='json').status_code, 400)

    @patch('receptionist.tasks.enqueue', return_value=False)
    def test_broker_down_returns_503_and_marks_job_failed(self, enqueue):
        response = self.client.post(f'{self.base}/knowledge/sources/', {'title': 'FAQ', 'text': 'Free parking.'}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(KnowledgeIngestionJob.objects.get().status, 'FAILED')
        self.assertEqual(KnowledgeSource.objects.get().status, 'FAILED')

    def test_failed_document_task_records_reason(self):
        source = KnowledgeSource.objects.create(business=self.business, kind='TEXT', title='Empty', raw_text='   ')
        job = KnowledgeIngestionJob.objects.create(business=self.business, kind='DOCUMENT', source=source)
        tasks.index_knowledge_source(source.id, job.id)
        job.refresh_from_db()
        source.refresh_from_db()
        self.assertEqual((job.status, source.status), ('FAILED', 'FAILED'))
        self.assertTrue(source.error)

    @patch('receptionist.tasks.enqueue', return_value=True)
    def test_crawl_endpoint_creates_job_and_reindex_all(self, enqueue):
        response = self.client.post(f'{self.base}/crawl/')
        self.assertEqual(response.status_code, 202)
        enqueue.assert_called_once_with(tasks.run_crawl, self.business.id)
        job = KnowledgeIngestionJob.objects.get(kind='CRAWL')
        self.assertEqual(job.status, 'PENDING')
        with patch('receptionist.services._fetch', side_effect=fake_fetch(PAGES)):
            tasks.run_crawl(self.business.id)
        job.refresh_from_db()
        self.assertEqual(job.status, 'SUCCEEDED')  # the view's job was claimed, not a new one
        self.assertEqual(KnowledgeIngestionJob.objects.filter(kind='CRAWL').count(), 1)
        self.assertEqual(self.client.get(f'{self.base}/knowledge/sources/').data[0]['status'], 'INDEXED')

        response = self.client.post(f'{self.base}/knowledge/reindex/')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(self.client.post(f'{self.base}/knowledge/reindex/').status_code, 409)  # one at a time
        tasks.reindex_knowledge(self.business.id, response.data['id'])
        reindex_job = KnowledgeIngestionJob.objects.get(pk=response.data['id'])
        self.assertEqual(reindex_job.status, 'SUCCEEDED')
        self.assertEqual(reindex_job.stats['sources_indexed'], 5)
        jobs = self.client.get(f'{self.base}/knowledge/jobs/').data
        self.assertEqual([j['kind'] for j in jobs], ['REINDEX', 'CRAWL'])

    def test_delete_source_removes_only_its_chunks(self):
        self.crawl()
        menu = KnowledgeSource.objects.get(url=SITE + '/menu')
        total = KnowledgeChunk.objects.count()
        response = self.client.delete(f'{self.base}/knowledge/sources/{menu.id}/')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(KnowledgeChunk.objects.count(), total - menu.chunk_count)
        self.assertFalse(KnowledgeChunk.objects.filter(text__contains='Croissant').exists())

    def test_query_endpoint_returns_confidence_and_business_serializer_fields(self):
        self.crawl()
        response = self.client.post(f'{self.base}/query/', {'query': 'What is your refund policy?'}, format='json')
        self.assertEqual(response.data['confidence']['level'], 'HIGH')
        self.assertIn('heading', response.data['results'][0])
        data = self.client.get(f'{self.base}/').data
        self.assertEqual(data['knowledge_status'], 'INDEXED')
        self.assertIsNotNone(data['knowledge_indexed_at'])

    def test_sandbox_exposes_confidence_to_owner(self):
        self.crawl()
        bot = ChatbotPersona.objects.create(business=self.business, is_default=True)
        with patch('receptionist.chatbot._call_groq', return_value='We deliver within 10 km.'):
            response = self.client.post(f'{self.base}/sandbox/', {'bot_id': bot.id, 'message': 'Do you offer delivery?'},
                                        format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['confidence']['level'], 'HIGH')
