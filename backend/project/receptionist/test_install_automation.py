"""The hands-off website install: the business's chat link, the chat being
noticed on the website by itself, and the invite to the web person."""
from datetime import timedelta
from unittest.mock import patch

import requests
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Tenant, TenantMembership
from . import install_watch, tasks
from .installations import detector, guides
from .models import Business, CrmAlert, InstallInvite, WebsiteConnection

CODE = '<script src="http://testserver/static/js/leadgenius-widget.js" data-business-id="{}" async></script>'


class Base(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.owner = User.objects.create_user(username='install-owner', email='owner@example.com', first_name='Amina')
        self.member = User.objects.create_user(username='install-member')
        self.tenant = Tenant.objects.create(owner=self.owner, name='Install', is_active=True)
        TenantMembership.objects.create(tenant=self.tenant, user=self.member, role='MEMBER', is_active=True)
        self.business = Business.objects.create(tenant=self.tenant, name='Kato Bakery', status='LIVE',
                                                website_url='https://www.katobakery.example/')
        self.base = f'/api/receptionist/businesses/{self.business.pk}'
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.public = APIClient()
        enqueue = patch('receptionist.tasks.enqueue', return_value=True)
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)

    def html(self, business=None):
        return CODE.format((business or self.business).pk)


class ChatLinkTests(Base):
    def test_snippet_answer_includes_the_chat_link_and_platform_steps(self):
        data = self.client.get(self.base + '/install-snippet/?platform=shopify').data
        self.assertTrue(data['chat_url'].endswith(f'/chat/{self.business.pk}-kato-bakery/'))
        self.assertEqual(data['guide']['label'], 'Shopify')
        self.assertIn('theme.liquid', ' '.join(data['guide']['steps']))
        self.assertIsNone(data['chat_seen_at'])

    def test_chat_page_names_only_live_businesses_and_escapes_the_name(self):
        self.business.name = '<b>Kato</b> "Bakery"'
        self.business.save()
        page = self.public.get(f'/chat/{self.business.pk}-anything/')
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn('data-state="live"', html)
        self.assertIn('&lt;b&gt;Kato&lt;/b&gt;', html)
        self.assertNotIn('<b>Kato</b>', html)
        self.assertEqual(page['X-Frame-Options'], 'DENY')
        missing = self.public.get('/chat/999999/')
        self.assertEqual(missing.status_code, 404)
        for status in ('PAUSED', 'READY', 'DRAFT'):
            Business.objects.filter(pk=self.business.pk).update(status=status)
            hidden = self.public.get(f'/chat/{self.business.pk}/')
            self.assertEqual(hidden.status_code, 404)
            self.assertNotIn('Kato', hidden.content.decode())
            self.assertNotIn('katobakery', hidden.content.decode())
            self.assertEqual(hidden.content, missing.content)   # indistinguishable from a missing id

    def test_chat_from_leadgenius_itself_works_for_a_connected_site(self):
        WebsiteConnection.objects.create(business=self.business, site_url='https://www.katobakery.example',
                                         state='CONNECTED')
        with patch('receptionist.chatbot._call_groq', return_value='Hello!'), \
                patch('receptionist.services.query_business_knowledge', return_value=[]):
            own = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json', HTTP_ORIGIN='http://testserver')
            other = self.public.post(self.base + '/chat/', {'message': 'hi'}, format='json',
                                     HTTP_ORIGIN='https://elsewhere.example')
        self.assertEqual(own.status_code, 200, own.data)
        self.assertEqual(other.status_code, 403)


class WidgetSeenTests(Base):
    def seen(self, origin, referer=''):
        extra = {'HTTP_ORIGIN': origin}
        if referer:
            extra['HTTP_REFERER'] = referer
        return self.public.post(self.base + '/widget-seen/', **extra)

    def test_only_the_business_own_site_counts_and_the_answer_never_differs(self):
        self.assertEqual(self.seen('https://elsewhere.example').status_code, 204)
        self.business.refresh_from_db()
        self.assertIsNone(self.business.chat_seen_at)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.seen('https://katobakery.example', 'https://katobakery.example/contact')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response['Access-Control-Allow-Origin'], '*')
        self.business.refresh_from_db()
        self.assertIsNotNone(self.business.chat_seen_at)
        self.assertEqual(self.business.chat_seen_url, 'https://katobakery.example/contact')

    def test_first_sighting_tells_the_owner_once_and_completes_invites(self):
        invite = InstallInvite.objects.create(business=self.business, created_by=self.owner, email='web@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            self.seen('https://www.katobakery.example')
            self.seen('https://www.katobakery.example')
        alerts = CrmAlert.objects.filter(business=self.business, kind='WEBSITE')
        self.assertEqual(alerts.count(), 1)       # the member is not a curator; the owner once
        self.assertEqual(alerts.get().user, self.owner)
        self.assertIn('katobakery.example', alerts.get().title)
        invite.refresh_from_db()
        self.assertIsNotNone(invite.completed_at)

    def test_no_website_means_nothing_is_recorded(self):
        Business.objects.filter(pk=self.business.pk).update(website_url='')
        self.seen('https://anything.example')
        self.business.refresh_from_db()
        self.assertIsNone(self.business.chat_seen_at)


class CheckAndWatchTests(Base):
    def test_check_my_website_records_a_sighting_but_always_looks_again(self):
        with patch('receptionist.safe_fetch.fetch_html', return_value=self.html()), \
                self.captureOnCommitCallbacks(execute=True):
            first = self.client.post(self.base + '/check-website-chat/')
        self.assertTrue(first.data['found'])
        self.business.refresh_from_db()
        self.assertIsNotNone(self.business.chat_seen_at)
        with patch('receptionist.safe_fetch.fetch_html', return_value='<p>removed</p>'):
            again = self.client.post(self.base + '/check-website-chat/')
        self.assertFalse(again.data['found'])
        self.assertIsNotNone(again.data['last_seen_at'])

    def test_another_business_code_is_not_ours(self):
        other = Business.objects.create(tenant=self.tenant, name='Other', website_url='https://o.example')
        with patch('receptionist.safe_fetch.fetch_html', return_value=self.html(other)):
            self.assertFalse(self.client.post(self.base + '/check-website-chat/').data['found'])

    def test_unreachable_site_is_not_seen(self):
        with patch('receptionist.safe_fetch.fetch_html', side_effect=requests.ConnectionError()):
            self.assertEqual(self.client.post(self.base + '/check-website-chat/').data['reason'], 'unreachable')

    def test_hourly_watch_reads_only_businesses_still_waiting(self):
        old = Business.objects.create(tenant=self.tenant, name='Old', website_url='https://old.example')
        Business.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=60))
        paused = Business.objects.create(tenant=self.tenant, name='Paused', status='PAUSED', website_url='https://p.example')
        nosite = Business.objects.create(tenant=self.tenant, name='No site')
        waiting = set(install_watch.waiting().values_list('pk', flat=True))
        self.assertIn(self.business.pk, waiting)
        self.assertNotIn(old.pk, waiting)
        self.assertNotIn(paused.pk, waiting)
        self.assertNotIn(nosite.pk, waiting)
        # An open invite keeps an older business on the list.
        InstallInvite.objects.create(business=old, email='w@example.com')
        self.assertIn(old.pk, set(install_watch.waiting().values_list('pk', flat=True)))

        def fake(url, agent):
            if 'katobakery' in url:
                return self.html()
            raise requests.ConnectionError()
        with patch('receptionist.safe_fetch.fetch_html', side_effect=fake), self.captureOnCommitCallbacks(execute=True):
            result = tasks.watch_new_installs()
        self.assertEqual(result['found'], 1)
        self.assertNotIn(self.business.pk, set(install_watch.waiting().values_list('pk', flat=True)))


class InviteTests(Base):
    def invite(self, **data):
        payload = {'email': 'dev@example.com', 'name': 'Moses', 'note': 'Footer please', 'platform': 'wix', **data}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.base + '/install-invites/', payload, format='json')

    def test_owner_invites_and_the_web_person_gets_a_real_email(self):
        self.enqueue.side_effect = lambda task, *args: task(*args) or True
        response = self.invite()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn('/install/', response.data['url'])
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ['dev@example.com'])
        self.assertEqual(email.reply_to, ['owner@example.com'])
        self.assertIn('Kato Bakery', email.subject)
        self.assertIn(response.data['url'], email.body)
        self.assertIn('Wix', email.body)
        self.assertIn('Footer please', email.body)
        listed = self.client.get(self.base + '/install-invites/').data['invites']
        self.assertEqual(listed[0]['state'], 'sent')

    def test_members_cannot_invite_and_bad_input_is_refused(self):
        member = APIClient()
        member.force_authenticate(self.member)
        self.assertEqual(member.post(self.base + '/install-invites/', {'email': 'a@b.co'}, format='json').status_code, 403)
        self.assertEqual(self.invite(email='not-an-email').status_code, 400)
        self.assertEqual(InstallInvite.objects.create(business=self.business, email='x@y.co', platform='nope').platform, 'nope')
        self.assertEqual(self.invite(platform='nope').data and InstallInvite.objects.first().platform, 'unknown')

    def test_daily_limit(self):
        for i in range(InstallInvite.PER_DAY):
            InstallInvite.objects.create(business=self.business, email=f'{i}@example.com')
        self.assertEqual(self.invite().status_code, 429)

    def test_outsider_cannot_see_invites(self):
        outsider = APIClient()
        outsider.force_authenticate(get_user_model().objects.create_user(username='nosy'))
        self.assertEqual(outsider.get(self.base + '/install-invites/').status_code, 404)

    def test_public_install_page_data_check_and_done(self):
        token = InstallInvite.objects.get(pk=self.invite().data['id']).token
        self.assertEqual(self.public.get(f'/install/{token}/').status_code, 200)
        data = self.public.get(f'/api/public/install/{token}/').data
        self.assertEqual(data['business'], 'Kato Bakery')
        self.assertEqual(data['guide']['platform'], 'wix')
        self.assertIn(f'data-business-id="{self.business.pk}"', data['snippet'])
        self.assertEqual(data['from_name'], 'Amina')
        self.assertNotIn('owner@example.com', str(data))
        self.assertFalse(data['done'])
        invite = InstallInvite.objects.get(token=token)
        self.assertIsNotNone(invite.opened_at)
        with patch('receptionist.safe_fetch.fetch_html', return_value='<p>nothing</p>'):
            self.assertFalse(self.public.post(f'/api/public/install/{token}/check/').data['found'])
        with patch('receptionist.safe_fetch.fetch_html', return_value=self.html()), \
                self.captureOnCommitCallbacks(execute=True):
            self.assertTrue(self.public.post(f'/api/public/install/{token}/check/').data['found'])
        invite.refresh_from_db()
        self.assertIsNotNone(invite.completed_at)
        self.assertTrue(self.public.get(f'/api/public/install/{token}/').data['done'])

    def test_expired_cancelled_and_made_up_links_do_not_open(self):
        invite = InstallInvite.objects.create(business=self.business, email='w@example.com')
        InstallInvite.objects.filter(pk=invite.pk).update(created_at=timezone.now() - timedelta(days=31))
        self.assertEqual(self.public.get(f'/api/public/install/{invite.token}/').status_code, 404)
        self.assertEqual(self.public.get('/api/public/install/' + 'x' * 30 + '/').status_code, 404)
        fresh = InstallInvite.objects.create(business=self.business, email='w@example.com')
        self.assertEqual(self.client.delete(self.base + f'/install-invites/{fresh.pk}/').status_code, 204)
        self.assertEqual(self.public.get(f'/api/public/install/{fresh.token}/').status_code, 404)

    def test_needs_a_website_first(self):
        Business.objects.filter(pk=self.business.pk).update(website_url='')
        self.assertEqual(self.invite().status_code, 400)


class DetectorTests(TestCase):
    def test_more_platforms_are_recognised(self):
        samples = {
            'squarespace': '<script src="https://static1.squarespace.com/x.js"></script>',
            'godaddy': '<meta name="generator" content="Starfield Technologies; Go Daddy Website Builder">',
            'framer': '<script src="https://framerusercontent.com/sites/x.js"></script>',
            'ghost': '<meta name="generator" content="Ghost 5.0">',
            'unknown': '<h1>Hand made</h1>',
        }
        for platform, html in samples.items():
            with patch('receptionist.installations.detector.fetch_html', return_value=html):
                self.assertEqual(detector.detect_site('https://x.example')['platform'], platform)

    def test_every_platform_has_steps_and_a_label(self):
        self.assertEqual(set(guides.STEPS), set(guides.LABELS))
        self.assertEqual(guides.guide('made-up')['platform'], 'unknown')
