"""Phase 5: customer experience (docs/CUSTOMER_EXPERIENCE.md).

Public page, branding, catalogue, enquiries and requests, customer access and
portal, notifications, analytics, malware scanning and the security boundary.
Provider HTTP is never called: adapters' requests are patched at
messaging.base.requests.request (see test_omnichannel)."""
import io
import json
import re
import socketserver
import struct
import threading
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import requests
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import TenantMembership
from . import tasks
from .experience import access as customer_access, branding, notifications, requests as request_service, stats
from .knowledge import governance
from .messaging import attachments, scanner
from .models import (AISettingsChange, BusinessLocation, CapturedLead, ChatConversation, ChatMessage,
                     ContactVerification, ConversationNote, Customer, CustomerAccess, CustomerConsent, CustomerContact,
                     CustomerEvent, CustomerExperienceStat, CustomerNotification, CustomerRequest, CustomerRequestEvent,
                     FollowUp, KnowledgeEntry, MemberAccess, MessageAttachment, PublicImage)
from .test_omnichannel import PDF, ChannelTestCase, response

PNG_1PX = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
           b'\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82')


def jpeg_with_exif():
    from PIL import Image
    image = Image.new('RGB', (40, 30), (200, 10, 10))
    exif = Image.Exif()
    exif[0x8825] = {2: (1.0, 2.0, 3.0)}            # GPS info
    exif[0x010F] = 'SecretCameraMaker'
    out = io.BytesIO()
    image.save(out, 'JPEG', exif=exif.tobytes())
    return out.getvalue()


class CustomerExperienceTestCase(ChannelTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.business.status = 'LIVE'
        self.business.profile = {'description': 'Fresh bread daily.', 'phone': '+256700111222',
                                 'email': 'hello@bakery.test', 'timezone': 'Africa/Kampala'}
        self.business.save()
        self.row = branding.for_business(self.business)
        self.public = APIClient()

    # helpers

    def publish(self, **fields):
        self.row = branding.for_business(self.business)          # fresh: the API may have changed it
        branding.apply(self.row, {'published': True, **fields}, self.owner)
        self.row.refresh_from_db()

    def entry(self, kind='PRODUCT', title='Sourdough loaf', body='Slow-fermented.', data=None, is_public=True,
              business=None, category='Bread'):
        data = data if data is not None else ({'price': '15000', 'currency': 'UGX'} if kind in ('PRODUCT', 'SERVICE')
                                              else {})
        entry, _ = governance.save_entry(business or self.business, self.owner, kind, title, body, data)
        KnowledgeEntry.objects.filter(pk=entry.pk).update(is_public=is_public, category=category)
        entry.refresh_from_db()
        return entry

    def p(self, path=''):
        return f'/api/public/b/{self.row.slug}/{path}'

    def submit(self, client=None, slug=None, **data):
        body = {'template': 'general', 'name': 'Amina K', 'email': 'amina@example.com', 'message': 'Do you make '
                'gluten-free bread?', 'agree': True, **data}
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.public).post(f'/api/public/b/{slug or self.row.slug}/requests/', body, format='json')

    def booking(self, **data):
        return self.submit(template='table', preferred_date=(timezone.localdate() + timedelta(days=3)).isoformat(),
                           preferred_time='19:30', party_size=4, message='Birthday', **data)

    def token_client(self, token):
        client = APIClient()
        client.credentials(HTTP_X_CUSTOMER_TOKEN=token)
        return client

    def restrict_member(self, *locations):
        membership = TenantMembership.objects.get(tenant=self.tenant, user=self.member)
        acc, _ = MemberAccess.objects.get_or_create(membership=membership)
        acc.location_scope = 'SELECTED'
        acc.save()
        acc.locations.set(list(locations))

    def restaurant(self):
        self.business.industry = 'restaurant'
        self.business.save(update_fields=['industry'])


# ── foundation: settings, publishing, boundary ────────────────────────────

class SettingsAndPublishingTests(CustomerExperienceTestCase):

    def test_settings_start_unpublished_with_defaults_from_the_business(self):
        self.assertFalse(self.row.published)
        self.assertEqual(self.row.slug, 'bakery')
        self.assertEqual((self.row.about, self.row.public_phone, self.row.public_email),
                         ('Fresh bread daily.', '+256700111222', 'hello@bakery.test'))
        self.assertFalse(self.row.show_locations)
        other = branding.for_business(self.other_business)
        self.assertEqual(other.slug, 'rival')

    def test_unpublished_page_is_hidden_from_the_public_but_previewable_by_members(self):
        self.assertEqual(self.public.get(self.p()).status_code, 404)
        self.assertEqual(self.api(self.member).get(self.p()).status_code, 200)
        self.assertEqual(self.api(self.stranger).get(self.p()).status_code, 404)
        self.publish()
        self.assertEqual(self.public.get(self.p()).status_code, 200)
        self.assertEqual(self.public.get('/api/public/b/no-such-page/').status_code, 404)

    def test_only_managers_change_settings_and_every_change_is_audited(self):
        url = self.url('customer-experience/')
        self.assertEqual(self.api(self.member).patch(url, {'tagline': 'x'}, format='json').status_code, 403)
        r = self.api(self.admin).patch(url, {'tagline': 'Best bread in town', 'primary_color': '#112233',
                                             'social_links': {'instagram': 'https://instagram.com/bakery'}},
                                       format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['tagline'], 'Best bread in town')
        self.assertTrue(AISettingsChange.objects.filter(business=self.business, action='EXPERIENCE_UPDATED').exists())
        r = self.api(self.owner).patch(url, {'published': True}, format='json')
        self.assertTrue(r.json()['published'])
        self.assertTrue(AISettingsChange.objects.filter(business=self.business, action='EXPERIENCE_PUBLISHED').exists())
        self.assertEqual(self.api(self.member).get(url).status_code, 200)       # members read
        self.assertEqual(self.api(self.stranger).get(url).status_code, 404)     # other tenants: not found

    def test_settings_are_validated(self):
        branding.for_business(self.other_business)
        bad = {'primary_color': 'red', 'social_links': {'instagram': 'https://evil.example.com/x'},
               'slug': 'admin', 'form_templates': ['nope'], 'website_url': 'javascript:alert(1)',
               'public_email': 'not-an-email'}
        r = self.api(self.owner).patch(self.url('customer-experience/'), bad, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.json()['fields']), {'primary_color', 'social_links.instagram', 'slug', 'form_templates',
                                                   'website_url', 'public_email'})
        r = self.api(self.owner).patch(self.url('customer-experience/'), {'slug': 'rival'}, format='json')
        self.assertEqual(r.json()['fields']['slug'], 'That address is already taken.')

    def test_capability_gates_the_workspace_and_the_public_page(self):
        self.publish()
        with patch('receptionist.platform.entitlements.allowed', return_value=False):
            self.assertEqual(self.public.get(self.p()).status_code, 404)
        from .platform.entitlements import Decision, EntitlementError
        with patch('receptionist.platform.entitlements.require', side_effect=EntitlementError(
                Decision('customer_experience', False, 'not_in_plan', 'Not included in your plan.'))):
            self.assertEqual(self.api(self.owner).get(self.url('customer-experience/')).status_code, 403)

    def test_navigation_lists_the_customer_page_and_its_requests(self):
        for user in (self.owner, self.member):
            items = self.api(user).get(self.url('workspace/')).json()['navigation']['items']
            self.assertIn('customer_page', items)
            self.assertIn('customer_requests', items)
        with patch('receptionist.platform.entitlements.Evaluator.allowed',
                   lambda ev, cap: cap != 'customer_experience'):
            items = self.api(self.owner).get(self.url('workspace/')).json()['navigation']['items']
        self.assertNotIn('customer_page', items)

    def test_inactive_account_hides_the_page(self):
        self.publish()
        self.tenant.is_active = False
        self.tenant.save(update_fields=['is_active'])
        self.assertEqual(self.public.get(self.p()).status_code, 404)


class PublicBoundaryTests(CustomerExperienceTestCase):

    def test_only_published_entries_and_page_settings_are_public(self):
        self.publish()
        self.entry(title='Sourdough loaf')
        self.entry(title='Secret staff discount', body='Staff get 50% off', is_public=False)
        self.entry(kind='POLICY', title='Refunds', body='Refunds within 7 days.', category='')
        self.entry(kind='POLICY', title='Internal escalation', body='Call the manager on 0700', is_public=False,
                   category='')
        self.capture(name='Private Person', email='private@example.com')
        r = self.public.get(self.p())
        self.assertEqual(r.status_code, 200)
        text = json.dumps(r.json())
        for leak in ('Secret staff discount', 'Internal escalation', 'private@example.com', 'Private Person',
                     'Olive', 'adele@example.com', 'token', 'hash', 'key-mailgun'):
            self.assertNotIn(leak, text)
        self.assertIn('Refunds', text)
        self.assertEqual(r.json()['catalogue']['products'], 1)
        items = self.public.get(self.p('catalogue/')).json()['results']
        self.assertEqual([i['title'] for i in items], ['Sourdough loaf'])

    def test_prices_can_be_hidden_and_locations_are_opt_in(self):
        self.publish(show_prices=False)
        self.entry(data={'price': '15000', 'currency': 'UGX', 'variants': [{'name': 'Large', 'price': '20000'}]})
        BusinessLocation.objects.create(business=self.business, name='Ntinda', address='Plot 1', city='Kampala',
                                        email='branch@bakery.test', phone='+256700')
        item = self.public.get(self.p('catalogue/')).json()['results'][0]
        self.assertEqual((item['price'], item['currency']), ('', ''))
        self.assertNotIn('price', item['variants'][0])
        self.assertEqual(self.public.get(self.p()).json()['locations'], [])
        self.publish(show_locations=True)
        locations = self.public.get(self.p()).json()['locations']
        self.assertEqual(locations[0]['name'], 'Ntinda')
        self.assertNotIn('email', locations[0])

    def test_catalogue_search_filter_pagination_and_isolation(self):
        self.publish()
        for n in range(30):
            self.entry(title=f'Loaf {n:02d}', category='Bread' if n % 2 else 'Cakes')
        self.entry(kind='SERVICE', title='Cake decorating class', category='Classes')
        hidden_elsewhere = self.entry(title='Rival loaf', business=self.other_business)
        page = self.public.get(self.p('catalogue/?kind=PRODUCT&limit=10')).json()
        self.assertEqual((page['count'], len(page['results']), page['next_offset']), (30, 10, 10))
        self.assertEqual(self.public.get(self.p('catalogue/?category=Classes')).json()['count'], 1)
        self.assertEqual(self.public.get(self.p('catalogue/?q=decorating')).json()['count'], 1)
        self.assertEqual(self.public.get(self.p(f'catalogue/{hidden_elsewhere.pk}/')).status_code, 404)
        self.assertEqual(self.public.get(self.p('catalogue/?offset=abc')).status_code, 200)

    def test_views_are_counted_once_per_visitor_per_day_and_only_when_published(self):
        item = self.entry()
        self.api(self.owner).get(self.p())                                # preview: not counted
        self.assertFalse(CustomerExperienceStat.objects.exists())
        self.publish()
        for _ in range(3):
            self.public.get(self.p())
            self.public.get(self.p(f'catalogue/{item.pk}/'))
        self.public.get(self.p(), REMOTE_ADDR='10.0.0.9')
        self.assertEqual(CustomerExperienceStat.objects.get(metric='PAGE_VIEW').count, 2)
        self.assertEqual(CustomerExperienceStat.objects.get(metric='ITEM_VIEW', ref=item.pk).count, 1)
        fields = {f.name for f in CustomerExperienceStat._meta.get_fields()}
        self.assertEqual(fields, {'id', 'business', 'day', 'metric', 'ref', 'count'})     # nothing personal

    def test_page_shell_escapes_the_business_name(self):
        self.business.name = '<script>alert(1)</script> Bakery'
        self.business.save(update_fields=['name'])
        self.publish()
        html = self.client.get(f'/b/{self.row.slug}/').content.decode()
        self.assertNotIn('<script>alert(1)</script> Bakery', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt; Bakery', html)
        self.assertEqual(self.client.get(f'/b/{self.row.slug}/portal').status_code, 200)


# ── catalogue management ─────────────────────────────────────────────────

class CatalogueManagementTests(CustomerExperienceTestCase):

    def test_members_add_items_but_only_managers_publish(self):
        url = self.url('catalogue/')
        body = {'kind': 'SERVICE', 'title': 'Wedding cake consultation', 'body': 'One hour.', 'category': 'Cakes',
                'data': {'price': '50000', 'price_max': '90000', 'currency': 'UGX', 'duration': '1 hour',
                         'specs': [{'name': 'Tasting', 'value': '3 flavours'}]}}
        self.assertEqual(self.api(self.member).post(url, {**body, 'is_public': True}, format='json').status_code, 403)
        r = self.api(self.member).post(url, body, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        item = r.json()
        self.assertEqual((item['is_public'], item['category'], item['price_max']), (False, 'Cakes', '90000'))
        detail = self.url(f"catalogue/{item['id']}/")
        self.assertEqual(self.api(self.member).patch(detail, {'is_public': True}, format='json').status_code, 403)
        r = self.api(self.owner).patch(detail, {'is_public': True}, format='json')
        self.assertTrue(r.json()['is_public'])
        self.assertTrue(AISettingsChange.objects.filter(action='CATALOGUE_UPDATED', detail__is_public=True).exists())
        self.assertEqual(self.api(self.stranger).get(detail).status_code, 404)

    def test_catalogue_details_reach_the_ai_through_the_knowledge_text(self):
        entry = self.entry(data={'price': '15000', 'price_max': '25000', 'currency': 'UGX',
                                 'variants': [{'name': 'Large', 'price': '25000'},
                                              {'name': 'Rye', 'available': False}],
                                 'specs': [{'name': 'Weight', 'value': '800g'}]})
        text = entry.source.raw_text
        self.assertIn('Sourdough loaf price range: UGX 15,000 to UGX 25,000', text)
        self.assertIn('Sourdough loaf - Large: UGX 25,000', text)
        self.assertIn('Sourdough loaf - Rye (not available)', text)
        self.assertIn('Weight: 800g', text)

    def test_catalogue_validation(self):
        r = self.api(self.owner).post(self.url('catalogue/'), {'kind': 'PRODUCT', 'title': 'X', 'data': {
            'price': '100', 'price_max': '50', 'currency': 'UGX', 'specs': [{'name': 'Size'}]}}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('price_max', r.json()['fields'])
        self.assertIn('specs[0].value', r.json()['fields'])
        r = self.api(self.owner).post(self.url('catalogue/'), {'kind': 'FAQ', 'title': 'X'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_images_are_reencoded_and_served_only_when_published(self):
        entry = self.entry(is_public=False)
        upload = SimpleUploadedFile('photo.jpg', jpeg_with_exif(), content_type='image/jpeg')
        r = self.api(self.member).post(self.url(f'catalogue/{entry.pk}/images/'), {'image': upload,
                                                                                   'alt_text': 'A loaf'})
        self.assertEqual(r.status_code, 201, r.content)
        image = PublicImage.objects.get(pk=r.json()['id'])
        stored = image.file.open('rb').read()
        self.assertNotIn(b'SecretCameraMaker', stored)
        self.assertNotIn(b'Exif', stored[:200])
        url = f"/api/public/images/{image.pk}/"
        self.assertEqual(self.public.get(url).status_code, 404)                  # page not published
        self.publish()
        self.assertEqual(self.public.get(url).status_code, 404)                  # item not public
        KnowledgeEntry.objects.filter(pk=entry.pk).update(is_public=True)
        served = self.public.get(url)
        self.assertEqual((served.status_code, served['Content-Type'], served['X-Content-Type-Options']),
                         (200, 'image/jpeg', 'nosniff'))
        self.assertEqual(self.api(self.member).get(self.url(f'public-images/{image.pk}/')).status_code, 200)
        self.assertEqual(self.api(self.stranger).get(self.url(f'public-images/{image.pk}/', self.business))
                         .status_code, 404)

    def test_non_images_and_svg_are_refused(self):
        entry = self.entry()
        for name, content, kind in (('x.svg', b'<svg onload="alert(1)"/>', 'image/svg+xml'),
                                    ('x.png', b'MZ\x90\x00 not an image', 'image/png'),
                                    ('x.gif', b'GIF89a' + b'\x00' * 20, 'image/gif')):
            r = self.api(self.owner).post(self.url(f'catalogue/{entry.pk}/images/'),
                                          {'image': SimpleUploadedFile(name, content, content_type=kind)})
            self.assertEqual(r.status_code, 400, name)
        self.assertFalse(PublicImage.objects.exists())

    def test_logo_upload_and_public_info_toggles_are_manager_only(self):
        upload = SimpleUploadedFile('logo.png', PNG_1PX, content_type='image/png')
        self.assertEqual(self.api(self.member).post(self.url('customer-experience/logo/'), {'image': upload})
                         .status_code, 403)
        upload.seek(0)
        r = self.api(self.owner).post(self.url('customer-experience/logo/'), {'image': upload})
        self.assertEqual(r.status_code, 200, r.content)
        self.publish()
        self.assertEqual(self.public.get(r.json()['logo']['url']).status_code, 200)
        policy = self.entry(kind='POLICY', title='Returns', body='7 days', is_public=False, category='')
        url = self.url(f'public-info/{policy.pk}/')
        self.assertEqual(self.api(self.member).patch(url, {'is_public': True}, format='json').status_code, 403)
        self.assertTrue(self.api(self.owner).patch(url, {'is_public': True}, format='json').json()['is_public'])


# ── enquiries and requests ───────────────────────────────────────────────

class EnquiryTests(CustomerExperienceTestCase):

    def setUp(self):
        super().setUp()
        self.publish()

    def test_enquiry_becomes_customer_conversation_lead_and_request(self):
        customers_before = Customer.objects.count()
        r = self.submit(email='Amina@Example.com', phone='+256 772 000111')
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        request = CustomerRequest.objects.get(reference=body['request']['reference'])
        self.assertEqual((request.kind, request.status, request.source), ('ENQUIRY', 'REQUESTED', 'CUSTOMER_PAGE'))
        self.assertEqual(Customer.objects.count(), customers_before + 1)           # one profile, not two
        customer = request.customer
        self.assertEqual(customer.source, 'CUSTOMER_PAGE')
        self.assertEqual({(c.kind, c.normalized, c.verified) for c in customer.contacts.all()},
                         {('EMAIL', 'amina@example.com', False), ('PHONE', '+256772000111', False)})
        conversation = request.conversation
        self.assertEqual((conversation.origin, conversation.channel_type, conversation.customer_id),
                         ('CUSTOMER_PAGE', 'WEBSITE', customer.pk))
        self.assertIn('gluten-free', conversation.messages.get().text)
        self.assertEqual((request.lead.customer_id, request.lead.action_intent), (customer.pk, 'GENERAL_ENQUIRY'))
        self.assertEqual(body['access']['scope'], 'REQUEST')
        self.assertTrue(CustomerAccess.objects.filter(request=request, scope='REQUEST').exists())
        self.assertNotIn(body['access']['token'], json.dumps(list(CustomerAccess.objects.values()), default=str))   # hash only
        self.assertIn('was received', body['message'])
        # The existing inbox shows it.
        rows = self.api(self.member).get(self.url('inbox/')).json()['results']
        self.assertIn(conversation.pk, [row['id'] for row in rows])

    def test_typed_contact_never_links_to_someone_elses_profile(self):
        lead, _ = self.capture(name='Real Amina', email='amina@example.com')
        contact = lead.customer.contacts.get(kind='EMAIL')
        contact.verified = True
        contact.save()
        request = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference'])
        self.assertNotEqual(request.customer_id, lead.customer_id)
        self.assertEqual(lead.customer.requests.count(), 0)

    def test_the_same_idempotency_key_never_creates_a_duplicate(self):
        key = uuid4().hex
        first = self.submit(idempotency_key=key)
        counts = (Customer.objects.count(), ChatConversation.objects.count(), CustomerRequest.objects.count())
        second = self.submit(idempotency_key=key)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(second.json()['request']['reference'], first.json()['request']['reference'])
        self.assertEqual((Customer.objects.count(), ChatConversation.objects.count(), CustomerRequest.objects.count()),
                         counts)

    def test_submissions_are_validated(self):
        cases = [
            ({'agree': False}, 'agree'), ({'email': '', 'phone': ''}, 'email'), ({'email': 'nope'}, 'email'),
            ({'message': ''}, 'message'), ({'preferred_contact': 'PHONE'}, 'preferred_contact'),
            ({'category': 'Not offered'}, 'category'), ({'name': 'x' * 200}, 'name'),
            ({'idempotency_key': 'bad key!'}, 'idempotency_key'),
        ]
        for data, field in cases:
            cache.clear()                                   # failed submissions count against the rate limit too
            r = self.submit(**data)
            self.assertEqual(r.status_code, 400, data)
            self.assertIn(field, r.json()['fields'], data)
        cache.clear()
        self.assertEqual(self.submit(template='no-such-form').status_code, 400)
        other = self.entry(title='Rival bread', business=self.other_business)
        self.assertIn('item', self.submit(item=other.pk).json()['fields'])
        self.assertFalse(CustomerRequest.objects.exists())

    def test_booking_fields_are_validated(self):
        self.restaurant()
        past = (timezone.localdate() - timedelta(days=1)).isoformat()
        r = self.submit(template='table', preferred_date=past, party_size=0)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.json()['fields']) >= {'preferred_date', 'party_size'}, True)
        r = self.submit(template='table', preferred_date=(timezone.localdate() + timedelta(days=2)).isoformat(),
                        preferred_time='25:00')
        self.assertIn('preferred_time', r.json()['fields'])
        r = self.submit(template='event', preferred_date=(timezone.localdate() + timedelta(days=9)).isoformat(),
                        fields={'event_type': 'birthday', 'unexpected': 'x'})
        self.assertIn('fields.unexpected', r.json()['fields'])

    def test_bot_honeypot_unpublished_page_and_rate_limit(self):
        self.assertEqual(self.submit(website='http://spam.example').status_code, 400)
        self.publish(published=False)
        self.assertEqual(self.submit().status_code, 404)
        self.publish()
        cache.clear()
        statuses = [self.submit(idempotency_key=uuid4().hex).status_code for _ in range(6)]
        self.assertEqual(statuses[:5], [201] * 5)
        self.assertEqual(statuses[5], 429)

    def test_attachments_are_checked_and_limited(self):
        url = self.p('requests/')
        payload = json.dumps({'template': 'general', 'name': 'A', 'email': 'a@example.com', 'message': 'See file',
                              'agree': True})
        ok = self.public.post(url, {'payload': payload,
                                    'attachments': [SimpleUploadedFile('plan.pdf', PDF, content_type='application/pdf')]},
                              format='multipart')
        self.assertEqual(ok.status_code, 201, ok.content)
        row = MessageAttachment.objects.get()
        self.assertEqual((row.status, row.scan_status, row.content_type), ('STORED', 'NOT_SCANNED', 'application/pdf'))
        bad = self.public.post(url, {'payload': payload, 'attachments': [
            SimpleUploadedFile('run.pdf', b'MZ\x90\x00evil', content_type='application/pdf')]}, format='multipart')
        self.assertEqual((bad.status_code, bad.json()['code']), (400, 'attachment_rejected'))
        many = self.public.post(url, {'payload': payload, 'attachments': [
            SimpleUploadedFile(f'{n}.pdf', PDF, content_type='application/pdf') for n in range(4)]}, format='multipart')
        self.assertEqual(many.status_code, 400)
        self.assertEqual(CustomerRequest.objects.count(), 1)

    def test_ai_may_answer_enquiries_but_never_bookings(self):
        self.restaurant()
        self.submit()
        enquiry_message = ChatMessage.objects.filter(conversation__origin='CUSTOMER_PAGE').latest('pk')
        self.assertTrue(any(c.args[:3] == (tasks.channel_turn, enquiry_message.pk, True)
                            for c in self.enqueue.call_args_list))
        self.enqueue.reset_mock()
        r = self.booking()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(self.queued('channel_turn'))
        self.assertTrue(self.queued('send_priority_push_notification'))
        self.assertIn('not confirmed yet', r.json()['message'])
        self.assertNotRegex(r.json()['message'].lower(), r'\b(booked|confirmed\.|reserved)\b')
        request = CustomerRequest.objects.get(reference=r.json()['request']['reference'])
        self.assertEqual((request.kind, request.party_size, request.preferred_time), ('BOOKING', 4, '19:30'))
        self.assertEqual(request.lead.details['reservation']['status'], 'REQUESTED')
        self.assertTrue(FollowUp.objects.filter(lead=request.lead, source='PAGE', status='OPEN').exists())

    def test_ai_is_off_when_the_receptionist_is_not_live(self):
        self.business.status = 'DRAFT'
        self.business.save(update_fields=['status'])
        self.submit()
        self.assertFalse(self.queued('channel_turn'))

    def test_marketing_consent_is_recorded_only_when_ticked(self):
        r1 = self.submit(idempotency_key='a1')
        r2 = self.submit(idempotency_key='a2', marketing_consent=True, email='b@example.com')
        c1 = CustomerRequest.objects.get(reference=r1.json()['request']['reference']).customer
        c2 = CustomerRequest.objects.get(reference=r2.json()['request']['reference']).customer
        self.assertFalse(CustomerConsent.objects.filter(customer=c1).exists())
        self.assertEqual(CustomerConsent.objects.get(customer=c2).purpose, 'MARKETING')

    def test_script_in_a_submission_is_stored_as_text(self):
        r = self.submit(name='<img src=x onerror=alert(1)>', message='<script>alert(1)</script>')
        request = CustomerRequest.objects.get(reference=r.json()['request']['reference'])
        self.assertEqual(request.name, '<img src=x onerror=alert(1)>')       # rendered as text by every client


# ── request lifecycle ────────────────────────────────────────────────────

class RequestLifecycleTests(CustomerExperienceTestCase):

    def setUp(self):
        super().setUp()
        self.restaurant()
        self.publish()

    def staff_patch(self, request, user=None, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.api(user or self.member).patch(self.url(f'customer-requests/{request.pk}/'), data,
                                                       format='json')

    def test_staff_accept_updates_lead_customer_view_and_notifies(self):
        r = self.booking()
        token = r.json()['access']['token']
        request = CustomerRequest.objects.get(reference=r.json()['request']['reference'])
        result = self.staff_patch(request, status='ACCEPTED', response_note='See you at 7:30!', note='Table 4')
        self.assertEqual(result.status_code, 200, result.content)
        request.refresh_from_db()
        self.assertEqual((request.status, request.decided_by_id), ('ACCEPTED', self.member.pk))
        self.assertEqual(request.lead.details['reservation']['status'], 'CONFIRMED')
        mine = self.token_client(token).get(self.p(f'portal/requests/{request.reference}/')).json()
        self.assertEqual((mine['status'], mine['response_note']), ('ACCEPTED', 'See you at 7:30!'))
        self.assertNotIn('Table 4', json.dumps(mine))                              # the internal note stays inside
        self.assertTrue(CustomerNotification.objects.filter(request=request, event='REQUEST_ACCEPTED').exists())

    def test_invalid_transitions_and_enquiry_decisions_are_refused(self):
        enquiry = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference'])
        self.assertEqual(self.staff_patch(enquiry, status='ACCEPTED').status_code, 409)
        self.assertEqual(self.staff_patch(enquiry, status='CLOSED').status_code, 200)
        booking = CustomerRequest.objects.get(reference=self.booking(idempotency_key='b').json()['request']['reference'])
        self.assertEqual(self.staff_patch(booking, status='DECLINED').status_code, 200)
        self.assertEqual(self.staff_patch(booking, status='ACCEPTED').status_code, 409)
        self.assertEqual(self.staff_patch(booking, status='NONSENSE').status_code, 400)

    def test_only_a_person_can_accept(self):
        booking = CustomerRequest.objects.get(reference=self.booking().json()['request']['reference'])
        for actor in ('SYSTEM', 'CUSTOMER'):
            with self.assertRaises(request_service.RequestError):
                request_service.transition(booking, 'ACCEPTED', actor=actor)
        with self.assertRaises(request_service.RequestError):
            request_service.transition(booking, 'ACCEPTED', actor='STAFF', user=None)

    def test_customer_cancels_through_their_access(self):
        r = self.booking()
        client = self.token_client(r.json()['access']['token'])
        ref = r.json()['request']['reference']
        self.enqueue.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            done = client.post(self.p(f'portal/requests/{ref}/cancel/'), {'reason': 'Plans changed'}, format='json')
        self.assertEqual(done.json()['status'], 'CANCELLED')
        self.assertTrue(self.queued('send_priority_push_notification'))
        self.assertEqual(client.post(self.p(f'portal/requests/{ref}/cancel/')).status_code, 409)

    def test_location_scope_limits_the_request_queue(self):
        north = BusinessLocation.objects.create(business=self.business, name='North')
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.publish(show_locations=True)
        r1 = self.submit(location=north.pk, idempotency_key='n')
        r2 = self.submit(location=south.pk, idempotency_key='s')
        self.restrict_member(north)
        refs = [row['reference'] for row in self.api(self.member).get(self.url('customer-requests/')).json()['results']]
        self.assertEqual(refs, [r1.json()['request']['reference']])
        south_request = CustomerRequest.objects.get(reference=r2.json()['request']['reference'])
        self.assertEqual(self.api(self.member).get(self.url(f'customer-requests/{south_request.pk}/')).status_code, 404)
        self.assertEqual(len(self.api(self.owner).get(self.url('customer-requests/')).json()['results']), 2)

    def test_existing_reservations_page_keeps_the_request_in_step(self):
        request = CustomerRequest.objects.get(reference=self.booking().json()['request']['reference'])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api(self.member).patch(self.url(f'requests/{request.lead_id}/'), {'status': 'CONFIRMED'},
                                            format='json')
        self.assertEqual(r.status_code, 200, r.content)
        request.refresh_from_db()
        self.assertEqual(request.status, 'ACCEPTED')

    def test_ai_table_request_is_recorded_as_a_request_never_accepted(self):
        from .tools import engine
        lead, conversation = self.capture(name='Kato', phone='+256700123456')
        args = {'name': 'Kato', 'phone': '+256700123456',
                'date': (timezone.localdate() + timedelta(days=5)).isoformat(), 'time': '19:00', 'party_size': 2}
        context = self.ai(conversation)
        for _ in range(2):
            result = engine.request(context, 'create_reservation_request', args)
        requests_ = CustomerRequest.objects.filter(lead__conversation=conversation)
        self.assertEqual(requests_.count(), 1, result.execution.status)
        self.assertEqual((requests_.get().source, requests_.get().status), ('AI', 'REQUESTED'))


# ── access and portal ────────────────────────────────────────────────────

class AccessAndPortalTests(CustomerExperienceTestCase):

    def setUp(self):
        super().setUp()
        self.publish()

    def test_request_access_sees_only_its_own_request_and_conversation(self):
        a = self.submit(idempotency_key='a').json()
        b = self.submit(idempotency_key='b', email='other@example.com').json()
        client = self.token_client(a['access']['token'])
        home = client.get(self.p('portal/')).json()
        self.assertEqual([r['reference'] for r in home['requests']], [a['request']['reference']])
        self.assertIsNone(home['customer'])
        self.assertEqual(client.get(self.p(f"portal/requests/{b['request']['reference']}/")).status_code, 404)
        self.assertEqual(client.get(self.p(f"portal/conversations/{b['request']['conversation']}/")).status_code, 404)
        self.assertEqual(client.get(self.p(f"portal/conversations/{a['request']['conversation']}/")).status_code, 200)
        self.assertEqual(client.get(self.p('portal/preferences/')).status_code, 403)     # portal only
        self.assertEqual(client.patch(self.p('portal/profile/'), {'name': 'X'}, format='json').status_code, 403)

    def test_no_or_wrong_or_ended_access_is_refused(self):
        a = self.submit().json()
        self.assertEqual(self.public.get(self.p('portal/')).status_code, 401)
        self.assertEqual(self.token_client('made-up').get(self.p('portal/')).status_code, 401)
        # a conversation id alone opens nothing
        self.assertEqual(self.public.get(self.p(f"portal/conversations/{a['request']['conversation']}/")).status_code, 401)
        # another business's page with this business's token
        other = branding.for_business(self.other_business)
        branding.apply(other, {'published': True}, self.stranger)
        client = self.token_client(a['access']['token'])
        self.assertEqual(client.get(f'/api/public/b/{other.slug}/portal/').status_code, 401)
        # expired, then signed out
        row = CustomerAccess.objects.get()
        CustomerAccess.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(client.get(self.p('portal/')).status_code, 401)
        CustomerAccess.objects.filter(pk=row.pk).update(expires_at=timezone.now() + timedelta(days=1))
        self.assertEqual(client.post(self.p('portal/sign-out/')).status_code, 204)
        self.assertEqual(client.get(self.p('portal/')).status_code, 401)

    def test_portal_conversation_hides_everything_internal(self):
        a = self.submit().json()
        conversation = ChatConversation.objects.get(pk=a['request']['conversation'])
        ConversationNote.objects.create(business=self.business, conversation=conversation, author=self.owner,
                                        text='VIP - offer a discount')
        ChatMessage.objects.create(conversation=conversation, role='ASSISTANT', text='We bake gluten-free on Fridays.',
                                   agent='receptionist', tier_used='TIER1_KB',
                                   grounded_sources=[{'source_url': 'https://internal.example/doc'}])
        ChatMessage.objects.create(conversation=conversation, role='STAFF', text='Hi Amina!', sent_by=self.owner)
        ChatMessage.objects.create(conversation=conversation, role='ASSISTANT', text='Refused reply',
                                   delivery_status='CANCELLED')
        request = CustomerRequest.objects.get(reference=a['request']['reference'])
        CustomerRequestEvent.objects.create(request=request, kind='NOTE', actor='STAFF', user=self.owner,
                                            note='Customer seems annoyed', visible_to_customer=False)
        client = self.token_client(a['access']['token'])
        data = client.get(self.p(f'portal/conversations/{conversation.pk}/')).json()
        text = json.dumps(data) + json.dumps(client.get(self.p(f'portal/requests/{request.reference}/')).json())
        for hidden in ('VIP', 'internal.example', 'TIER1', 'receptionist', 'Owner', 'Refused reply', 'annoyed'):
            self.assertNotIn(hidden, text)
        self.assertEqual([m['from'] for m in data['messages']], ['customer', 'assistant', 'staff'])
        self.assertIn('automated assistant', data['messages'][1]['label'])
        self.assertEqual(data['messages'][2]['label'], 'Olive at Bakery')

    def test_customer_message_goes_to_the_same_conversation_and_runtime(self):
        a = self.submit().json()
        conversation = ChatConversation.objects.get(pk=a['request']['conversation'])
        conversation.status = 'CLOSED'
        conversation.save(update_fields=['status'])
        client = self.token_client(a['access']['token'])
        self.enqueue.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            r = client.post(self.p(f'portal/conversations/{conversation.pk}/'), {'message': 'Any news?'}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        conversation.refresh_from_db()
        self.assertEqual(conversation.status, 'ACTIVE')
        message = conversation.messages.latest('pk')
        self.assertEqual((message.role, message.text), ('VISITOR', 'Any news?'))
        self.assertTrue(any(c.args[:2] == (tasks.channel_turn, message.pk) for c in self.enqueue.call_args_list))
        self.assertEqual(client.post(self.p(f'portal/conversations/{conversation.pk}/'), {'message': ''},
                                     format='json').status_code, 400)

    def test_channel_conversations_are_read_only_in_the_portal(self):
        channel = self.make_channel()
        self.received(lambda: self.mailgun(channel))
        email_conversation = ChatConversation.objects.get(channel=channel)
        customer = email_conversation.customer
        token, _ = customer_access.issue(self.business, 'PORTAL', 'CODE', customer=customer)
        client = self.token_client(token)
        self.assertEqual(client.get(self.p(f'portal/conversations/{email_conversation.pk}/')).json()['can_reply'], False)
        r = client.post(self.p(f'portal/conversations/{email_conversation.pk}/'), {'message': 'hi'}, format='json')
        self.assertEqual((r.status_code, r.json()['code']), (409, 'other_channel'))

    def test_portal_access_follows_merges_and_never_crosses_businesses(self):
        a = self.submit(idempotency_key='a').json()
        b = self.submit(idempotency_key='b').json()
        first = CustomerRequest.objects.get(reference=a['request']['reference']).customer
        second = CustomerRequest.objects.get(reference=b['request']['reference']).customer
        from .customers import identity
        identity.merge(first, second, self.owner, reason='Same person')
        token, _ = customer_access.issue(self.business, 'PORTAL', 'CODE', customer=first)
        refs = {r['reference'] for r in self.token_client(token).get(self.p('portal/')).json()['requests']}
        self.assertEqual(refs, {a['request']['reference'], b['request']['reference']})
        # the merged profile's old access ended
        self.assertEqual(self.token_client(b['access']['token']).get(self.p('portal/')).status_code, 401)

    def test_portal_submission_joins_the_signed_in_customer(self):
        first = self.submit(idempotency_key='a').json()
        customer = CustomerRequest.objects.get(reference=first['request']['reference']).customer
        token, _ = customer_access.issue(self.business, 'PORTAL', 'CODE', customer=customer)
        second = self.submit(client=self.token_client(token), idempotency_key='b', email='new@example.com').json()
        request = CustomerRequest.objects.get(reference=second['request']['reference'])
        self.assertEqual((request.customer_id, request.source, second['access']), (customer.pk, 'PORTAL', None))

    def test_preferences_profile_contacts_and_privacy_requests(self):
        customer = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference']).customer
        token, _ = customer_access.issue(self.business, 'PORTAL', 'CODE', customer=customer)
        client = self.token_client(token)
        prefs = client.get(self.p('portal/preferences/')).json()
        self.assertEqual((prefs['service']['EMAIL'], prefs['marketing']['EMAIL']), (True, False))
        r = client.put(self.p('portal/preferences/'), {'service': {'EMAIL': False}, 'marketing': {'SMS': True}},
                       format='json')
        self.assertEqual((r.json()['service']['EMAIL'], r.json()['marketing']['SMS']), (False, True))
        self.assertEqual(set(CustomerConsent.objects.filter(customer=customer).values_list('source', flat=True)),
                         {'CUSTOMER'})
        self.assertEqual(client.put(self.p('portal/preferences/'), {'service': {'FAX': True}}, format='json')
                         .status_code, 400)
        self.assertEqual(client.patch(self.p('portal/profile/'), {'name': 'Amina Kato'}, format='json').json()['name'],
                         'Amina Kato')
        r = client.post(self.p('portal/contacts/'), {'kind': 'PHONE', 'value': '+256 701 222333'}, format='json')
        self.assertEqual((r.status_code, r.json()['verified']), (201, False))
        r = client.post(self.p('portal/privacy/'), {'kind': 'ERASE', 'note': 'Please delete me'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertTrue(CustomerEvent.objects.filter(customer=customer, action='PRIVACY_REQUEST').exists())
        self.assertTrue(FollowUp.objects.filter(customer=customer, title__startswith='Privacy request').exists())
        self.assertEqual(client.post(self.p('portal/privacy/'), {'kind': 'EXPORT'}, format='json').status_code, 409)
        self.assertEqual(Customer.objects.get(pk=customer.pk).status, 'ACTIVE')       # nothing erased on its own

    def test_erasure_ends_access_and_removes_what_the_customer_typed(self):
        a = self.submit().json()
        request = CustomerRequest.objects.get(reference=a['request']['reference'])
        from .customers import privacy
        privacy.erase(request.customer, self.owner)
        request.refresh_from_db()
        self.assertEqual((request.name, request.email, request.message, request.fields), ('', '', '', {}))
        self.assertEqual(self.token_client(a['access']['token']).get(self.p('portal/')).status_code, 401)
        self.assertFalse(CustomerAccess.objects.filter(customer=request.customer).exists())

    def test_managers_can_sign_a_customer_out_everywhere(self):
        customer = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference']).customer
        url = self.url(f'customers/{customer.pk}/revoke-access/')
        self.assertEqual(self.api(self.member).post(url).status_code, 403)
        self.assertEqual(self.api(self.owner).post(url).json()['revoked'], 1)


class SignInTests(CustomerExperienceTestCase):

    def setUp(self):
        super().setUp()
        self.publish()
        self.channel = self.make_channel()
        self.customer = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference']).customer

    def start(self, contact):
        with self.captureOnCommitCallbacks(execute=True):
            return self.public.post(self.p('sign-in/'), {'contact': contact}, format='json')

    def sent_code(self, request_mock):
        text = dict(request_mock.call_args.kwargs['data'])['text']
        code = re.search(r'code to sign in .* is (\d{6})', text).group(1)
        token = re.search(r'signin=([\w-]+)', text).group(1)
        return code, token

    @patch('receptionist.messaging.base.requests.request')
    def test_known_and_unknown_contacts_get_the_same_answer(self, request_mock):
        known, unknown = self.start('amina@example.com'), self.start('nobody@example.com')
        self.assertEqual((known.status_code, unknown.status_code), (200, 200))
        self.assertEqual(known.json()['message'], unknown.json()['message'])
        self.assertEqual(len(known.json()['ticket']) // 10, len(unknown.json()['ticket']) // 10)
        self.assertEqual(len(self.queued('send_customer_sign_in_code')), 1)       # only the real one
        self.assertEqual(self.start('').status_code, 400)
        r = self.public.post(self.p('sign-in/confirm/'), {'ticket': unknown.json()['ticket'], 'code': '123456'},
                             format='json')
        self.assertEqual(r.json()['code'], 'wrong_code')

    @patch('receptionist.messaging.base.requests.request')
    def test_code_sign_in_opens_the_portal_and_verifies_the_contact(self, request_mock):
        request_mock.return_value = response(200, {'id': '<code-1@mail.bakery.test>'})
        ticket = self.start('AMINA@example.com').json()['ticket']
        verification = ContactVerification.objects.get(purpose='LOGIN')
        tasks.send_customer_sign_in_code(verification.pk, 'https://bakery.test/b/bakery/portal')
        code, link = self.sent_code(request_mock)
        verification.refresh_from_db()
        self.assertNotIn(code, json.dumps({'c': verification.code_hash, 't': verification.token_hash}))
        wrong = self.public.post(self.p('sign-in/confirm/'), {'ticket': ticket, 'code': '000000' if code != '000000'
                                                               else '111111'}, format='json')
        self.assertEqual(wrong.json()['code'], 'wrong_code')
        r = self.public.post(self.p('sign-in/confirm/'), {'ticket': ticket, 'code': code}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        home = self.token_client(r.json()['access']['token']).get(self.p('portal/')).json()
        self.assertEqual(home['customer']['name'], 'Amina K')
        contact = CustomerContact.objects.get(customer=self.customer, kind='EMAIL')
        self.assertTrue(contact.verified)
        self.assertIsNone(contact.verified_by)
        self.assertTrue(CustomerEvent.objects.filter(customer=self.customer, action='PORTAL_SIGN_IN').exists())
        self.assertEqual(CustomerExperienceStat.objects.get(metric='PORTAL_SIGN_IN').count, 1)
        # the code cannot be used twice
        again = self.public.post(self.p('sign-in/confirm/'), {'ticket': ticket, 'code': code}, format='json')
        self.assertEqual(again.status_code, 409)

    @patch('receptionist.messaging.base.requests.request')
    def test_link_sign_in_and_attempt_limit(self, request_mock):
        request_mock.return_value = response(200, {'id': '<code-2@mail.bakery.test>'})
        ticket = self.start('amina@example.com').json()['ticket']
        tasks.send_customer_sign_in_code(ContactVerification.objects.get(purpose='LOGIN').pk, 'https://x.test/p')
        code, link = self.sent_code(request_mock)
        other = branding.for_business(self.other_business)
        branding.apply(other, {'published': True}, self.stranger)
        self.assertEqual(self.public.post(f'/api/public/b/{other.slug}/sign-in/confirm/', {'link_token': link},
                                          format='json').status_code, 404)
        self.assertEqual(self.public.post(self.p('sign-in/confirm/'), {'link_token': link}, format='json').status_code,
                         200)
        cache.clear()
        ticket = self.start('amina@example.com').json()['ticket']
        tasks.send_customer_sign_in_code(ContactVerification.objects.filter(purpose='LOGIN', status='PENDING').get().pk,
                                         'https://x.test/p')
        code, _ = self.sent_code(request_mock)
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            self.public.post(self.p('sign-in/confirm/'), {'ticket': ticket, 'code': wrong}, format='json')
        r = self.public.post(self.p('sign-in/confirm/'), {'ticket': ticket, 'code': code}, format='json')
        self.assertEqual(r.status_code, 409)                         # locked after 5 wrong tries

    def test_sign_in_needs_a_channel_to_carry_the_code(self):
        self.channel.status = 'DISCONNECTED'
        self.channel.save(update_fields=['status'])
        r = self.start('amina@example.com')
        self.assertEqual((r.status_code, r.json()['code']), (409, 'no_channel'))
        self.assertFalse(self.public.get(self.p()).json()['offers']['portal_sign_in'])

    @patch('receptionist.messaging.base.requests.request', side_effect=requests.exceptions.ConnectionError('down'))
    def test_a_code_that_cannot_be_sent_is_recorded_not_pretended(self, request_mock):
        self.start('amina@example.com')
        verification = ContactVerification.objects.get(purpose='LOGIN')
        tasks.send_customer_sign_in_code(verification.pk, 'https://x.test/p')
        verification.refresh_from_db()
        self.assertEqual(verification.status, 'NOT_SENT')

    def test_verified_contact_holder_is_chosen_and_keeps_its_verifier(self):
        lead, _ = self.capture(name='Amina Verified', email='amina@example.com')
        contact = lead.customer.contacts.get(kind='EMAIL')
        from .customers import identity
        identity.verify_contact(contact, self.owner, 'Confirmed by phone')
        self.start('amina@example.com')
        verification = ContactVerification.objects.get(purpose='LOGIN')
        self.assertEqual(verification.customer_id, lead.customer_id)


# ── notifications ────────────────────────────────────────────────────────

class NotificationTests(CustomerExperienceTestCase):

    def setUp(self):
        super().setUp()
        self.restaurant()
        self.publish()

    def test_without_a_channel_updates_are_portal_only_and_say_so(self):
        request = CustomerRequest.objects.get(reference=self.booking().json()['request']['reference'])
        row = CustomerNotification.objects.get(request=request, event='REQUEST_RECEIVED')
        self.assertEqual(row.status, 'NO_CHANNEL')
        self.assertFalse(self.queued('send_customer_notification'))
        self.assertIn('not a confirmation', row.body)

    @patch('receptionist.messaging.base.requests.request')
    def test_sent_through_the_connected_channel_once(self, request_mock):
        self.make_channel()
        request_mock.return_value = response(200, {'id': '<n-1@mail.bakery.test>'})
        request = CustomerRequest.objects.get(reference=self.booking().json()['request']['reference'])
        row = CustomerNotification.objects.get(request=request, event='REQUEST_RECEIVED')
        self.assertEqual((row.status, row.channel_type), ('PENDING', 'EMAIL'))
        self.assertEqual(notifications.deliver(row.pk), 'sent')
        self.assertEqual(notifications.deliver(row.pk), 'skipped')
        self.assertEqual(request_mock.call_count, 1)
        self.assertEqual(dict(request_mock.call_args.kwargs['data'])['to'], 'amina@example.com')
        row.refresh_from_db()
        self.assertEqual((row.status, row.provider_message_id), ('SENT', 'n-1@mail.bakery.test'))
        again = notifications.request_event(request, 'REQUEST_RECEIVED')     # same event, same state
        self.assertEqual(again.pk, row.pk)

    @patch('receptionist.messaging.base.requests.request')
    def test_failures_ambiguity_opt_out_and_business_switch(self, request_mock):
        self.make_channel()
        request = CustomerRequest.objects.get(reference=self.booking().json()['request']['reference'])
        row = CustomerNotification.objects.get(request=request)
        request_mock.side_effect = requests.exceptions.ReadTimeout('no answer')
        self.assertEqual(notifications.deliver(row.pk), 'unknown')
        row.refresh_from_db()
        self.assertEqual(row.status, 'UNKNOWN')
        from .customers import privacy
        privacy.record_consent(request.customer, 'EMAIL', 'SERVICE', 'WITHDRAWN', None, source='CUSTOMER')
        with self.captureOnCommitCallbacks(execute=True):
            request_service.transition(CustomerRequest.objects.get(pk=request.pk), 'UNDER_REVIEW', user=self.owner)
        self.assertEqual(CustomerNotification.objects.filter(request=request).latest('pk').status, 'OPTED_OUT')
        self.publish(notify_customers=False)
        with self.captureOnCommitCallbacks(execute=True):
            request_service.transition(CustomerRequest.objects.get(pk=request.pk), 'DECLINED', user=self.owner)
        self.assertEqual(CustomerNotification.objects.filter(request=request).latest('pk').status, 'DISABLED')

    def test_staff_reply_on_a_customer_page_conversation_notifies_once_per_half_hour(self):
        request = CustomerRequest.objects.get(reference=self.submit().json()['request']['reference'])
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.api(self.member).post(self.url(f'inbox/{request.conversation_id}/reply/'),
                                               {'message': 'Yes we do!'}, format='json')
            self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(CustomerNotification.objects.filter(event='STAFF_REPLY').count(), 1)
        client = self.token_client(self._token_for(request))
        updates = client.get(self.p('portal/')).json()['updates']
        self.assertIn('STAFF_REPLY', [u['event'] for u in updates])

    def _token_for(self, request):
        token, _ = customer_access.issue(self.business, 'REQUEST', 'SUBMISSION', customer=request.customer,
                                         request=request)
        return token


# ── analytics ────────────────────────────────────────────────────────────

class AnalyticsTests(CustomerExperienceTestCase):

    def test_summary_uses_recorded_data_and_flags_small_numbers(self):
        self.restaurant()
        self.publish()
        self.public.get(self.p())
        self.submit()
        r = self.booking(idempotency_key='b')
        request = CustomerRequest.objects.get(reference=r.json()['request']['reference'])
        request_service.transition(request, 'ACCEPTED', user=self.owner)
        data = self.api(self.member).get(self.url('customer-experience/analytics/')).json()
        m = data['metrics']
        self.assertEqual((m['page_views']['value'], m['enquiries']['value'], m['requests']['value']), (1, 1, 1))
        self.assertEqual(m['submission_rate']['basis'], 'insufficient_data')
        self.assertEqual(m['acceptance_rate']['basis'], 'insufficient_data')
        self.assertEqual(data['requests_by_status'], {'REQUESTED': 1, 'ACCEPTED': 1})
        self.assertEqual(self.api(self.stranger).get(self.url('customer-experience/analytics/')).status_code, 404)

    def test_restricted_members_see_request_numbers_for_their_scope(self):
        north = BusinessLocation.objects.create(business=self.business, name='North')
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.publish(show_locations=True)
        self.submit(location=north.pk, idempotency_key='n')
        self.submit(location=south.pk, idempotency_key='s')
        self.restrict_member(north)
        data = self.api(self.member).get(self.url('customer-experience/analytics/')).json()
        self.assertEqual((data['scoped'], data['requests_by_kind']), (True, {'ENQUIRY': 1}))


# ── malware scanning ─────────────────────────────────────────────────────

class _FakeClamd(socketserver.BaseRequestHandler):
    def handle(self):
        command = self.request.recv(10)
        assert command == b'zINSTREAM\0'
        data = b''
        while True:
            size = struct.unpack('!L', self._read(4))[0]
            if size == 0:
                break
            data += self._read(size)
        infected = b'EICAR-STANDARD-ANTIVIRUS-TEST-FILE' in data
        self.request.sendall(b'stream: Eicar-Test-Signature FOUND\0' if infected else b'stream: OK\0')

    def _read(self, n):
        out = b''
        while len(out) < n:
            out += self.request.recv(n - len(out))
        return out


class ScannerTests(CustomerExperienceTestCase):
    EICAR = b'%PDF-1.4\nX5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*\n%%EOF'

    def setUp(self):
        super().setUp()
        self.server = socketserver.TCPServer(('127.0.0.1', 0), _FakeClamd)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.message = ChatMessage.objects.create(conversation=self.conversation, role='VISITOR', text='file')

    def scanning(self, port=None):
        return override_settings(ATTACHMENT_SCANNER='clamd', CLAMD_HOST='127.0.0.1', CLAMD_PORT=port or self.port,
                                 CLAMD_TIMEOUT=2)

    def test_clean_file_is_available_after_the_scan(self):
        with self.scanning():
            row = attachments.store(self.message, 'a.pdf', 'application/pdf', PDF)
        self.assertEqual((row.status, row.scan_status), ('STORED', 'CLEAN'))

    def test_infected_file_is_refused_and_not_kept(self):
        with self.scanning():
            self.assertEqual(scanner.scan(self.EICAR)[0], 'INFECTED')
            row = attachments.store(self.message, 'a.pdf', 'application/pdf', self.EICAR)
        self.assertEqual((row.status, row.scan_status, bool(row.file)), ('REJECTED', 'INFECTED', False))

    def test_scanner_down_holds_the_file_until_a_rescan(self):
        with self.scanning(port=1):
            row = attachments.store(self.message, 'a.pdf', 'application/pdf', PDF)
            self.assertEqual((row.status, row.scan_status), ('HELD', 'SCAN_PENDING'))
            self.assertEqual(attachments.rescan_held(), 0)                # still down
        r = self.api(self.owner).get(self.url(f'inbox/attachments/{row.pk}/'))
        self.assertEqual(r.status_code, 404)                              # never downloadable while held
        with self.scanning():
            self.assertEqual(attachments.rescan_held(), 1)
        row.refresh_from_db()
        self.assertEqual((row.status, row.scan_status), ('STORED', 'CLEAN'))

    def test_scanning_is_off_by_default(self):
        self.assertFalse(scanner.enabled())
        row = attachments.store(self.message, 'a.pdf', 'application/pdf', PDF)
        self.assertEqual((row.status, row.scan_status), ('STORED', 'NOT_SCANNED'))


# ── AI truthfulness for customer-page conversations ─────────────────────

class CustomerPageAITests(CustomerExperienceTestCase):

    def test_ai_answers_an_enquiry_with_the_normal_runtime_and_respects_takeover(self):
        from . import chatbot
        self.publish()
        r = self.submit()
        conversation = ChatConversation.objects.get(pk=r.json()['request']['conversation'])
        message = conversation.messages.get()
        with patch('receptionist.chatbot.answer_question', return_value={
                'reply': 'Yes - gluten-free loaves on Fridays.', 'handoff': False, 'tier_used': 'TIER1_KB',
                'sources': [], 'agent': 'receptionist'}) as answer:
            tasks.channel_turn(message.pk, True)
        self.assertEqual(answer.call_count, 1)
        reply = conversation.messages.filter(role='ASSISTANT').get()
        self.assertEqual((reply.text, reply.delivery_status), ('Yes - gluten-free loaves on Fridays.', ''))
        conversation.refresh_from_db()
        conversation.status = 'ESCALATED'                 # a person took over
        conversation.save(update_fields=['status'])
        follow_up = ChatMessage.objects.create(conversation=conversation, role='VISITOR', text='And on Mondays?')
        with patch('receptionist.chatbot.answer_question') as answer:
            tasks.channel_turn(follow_up.pk, True)
        answer.assert_not_called()

    def test_record_from_ai_never_sets_accepted(self):
        lead, _ = self.capture()
        request = request_service.record_from_ai(lead, 'APPOINTMENT', note='Fri 3pm')
        self.assertEqual((request.status, request.source), ('REQUESTED', 'AI'))
        self.assertNotIn('ACCEPTED', [e.status for e in request.events.all()])


class WidgetOnCustomerPageTests(CustomerExperienceTestCase):
    """A business whose chat is locked to its connected website can still be
    chatted with from its own published LeadGenius customer page - and from
    nowhere else."""

    def setUp(self):
        super().setUp()
        from .models import WebsiteConnection
        WebsiteConnection.objects.create(business=self.business, site_url='https://bakery.example.com',
                                         state='CONNECTED')
        self.persona.is_default = True
        self.persona.save()

    def chat(self, origin):
        with patch('receptionist.chatbot._call_groq', return_value='Hello!'), \
             patch('receptionist.services.query_business_knowledge', return_value=[]):
            return self.public.post(f'/api/receptionist/businesses/{self.business.pk}/chat/', {'message': 'hi'},
                                    format='json', HTTP_ORIGIN=origin)

    def test_own_pages_allowed_other_sites_refused(self):
        # LeadGenius's own origin hosts the business's chat link page
        # (/chat/<id>-<name>/) as well as its customer page, so it is always
        # the business's own; any other site still is not.
        self.assertEqual(self.chat('http://testserver').status_code, 200)
        self.publish()
        self.assertEqual(self.chat('http://testserver').status_code, 200)
        self.assertEqual(self.chat('https://evil.example.com').status_code, 403)
        self.assertEqual(self.chat('https://bakery.example.com').status_code, 200)
