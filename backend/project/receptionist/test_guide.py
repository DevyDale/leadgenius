"""
The product guide (docs/AI_GUIDE.md): context, progress, diagnosis,
walkthroughs, "show me", explanations, actions, continuity, analytics,
permissions and tenant isolation. Scenarios follow the brief: a brand-new
owner, a member without permissions, a finished setup, an AI outage and two
businesses that must not see each other.
"""
import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
import requests

from accounts.models import Tenant
from . import dale_guide
from .dale_models import DaleMessage, GuideEvent, GuideState
from .guide import catalog, progress
from .models import Business, ChatConversation, KnowledgeChunk, KnowledgeEntry, KnowledgeSource, WebsiteConnection
from .test_platform import PlatformTestCase
from .test_tools import give_plan

User = get_user_model()
GUIDE = '/api/receptionist/guide/'


def chunk(business, text='We fix leaking taps.'):
    return KnowledgeChunk.objects.create(business=business, text=text, source_url='https://example.com',
                                         embedding=[0.1])


def hours(business):
    source = KnowledgeSource.objects.create(business=business, kind='ENTRY', title='Opening hours')
    return KnowledgeEntry.objects.create(business=business, kind='HOURS', title='Opening hours', source=source,
                                         data={'days': {'mon': [{'open': '09:00', 'close': '17:00'}]}})


class GuideTestCase(PlatformTestCase):
    def setUp(self):
        super().setUp()
        give_plan(self.tenant, 'growth')
        # A brand-new business: the shared fixture's conversations are not ours to count.
        ChatConversation.objects.filter(business__in=(self.business, self.other_business)).delete()
        self.owner_api = self.api(self.owner)
        self.member_api = self.api(self.member)

    def ask(self, client, message, page='', **extra):
        return client.post(GUIDE, {'message': message, 'page': page, 'business_id': self.business.pk, **extra},
                           format='json')

    def context(self, client, page='home', business=None):
        return client.get(f'{GUIDE}context/', {'business_id': (business or self.business).pk, 'page': page})


# ── Product knowledge must match the real app ─────────────────────────────

class CatalogTests(SimpleTestCase):
    def setUp(self):
        html = Path(settings.BASE_DIR, 'frontend', 'static', 'html', 'receptionist.html')
        self.page = html.read_text(encoding='utf-8')

    def test_every_anchor_is_a_real_element_on_the_web(self):
        anchors = {f.anchor for f in catalog.FEATURES.values() if f.anchor}
        anchors |= {s.anchor for w in catalog.WALKTHROUGHS.values() for s in w.steps if s.anchor}
        on_page = set(re.findall(r'data-guide="(?:[^"]*?\x27)?([a-z_]+\.[a-z_]+)', self.page))
        self.assertFalse(anchors - on_page, f'Missing data-guide anchors: {sorted(anchors - on_page)}')

    def test_every_page_is_one_the_apps_can_open(self):
        for f in catalog.FEATURES.values():
            self.assertIn(f.page, dale_guide.PAGES, f.id)
            self.assertIn(f"page === '{f.page}'", self.page, f.id)

    def test_walkthrough_checks_are_real_setup_steps(self):
        for w in catalog.WALKTHROUGHS.values():
            for s in w.steps:
                self.assertIn(s.feature, catalog.FEATURES)
                if s.check:
                    self.assertIn(s.check, progress.STEP_IDS)
        for step in progress.STEPS:
            self.assertIn(step[2], catalog.FEATURES)

    def test_questions_find_the_right_feature(self):
        cases = {
            'where do I change my opening hours': 'opening_hours',
            'what is the knowledge centre': 'knowledge',
            'what is an AI instruction': 'ai_instructions',
            'how do I invite a teammate': 'team',
            'explain the conversion rate': 'performance',
            'how do I take over a chat': 'take_over',
            'show me my reservations': None,          # restaurants only
        }
        for text, expected in cases.items():
            found = catalog.match_feature(text)
            self.assertEqual(found.id if found else None, expected, text)
        self.assertEqual(catalog.match_feature('show me my reservations', industry='restaurant').id, 'restaurant')


# ── A brand-new owner ──────────────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class NewOwnerTests(GuideTestCase):

    def test_progress_is_derived_from_real_records(self, session):
        c = progress.checklist(self.business, self.owner)
        self.assertEqual((c['done'], c['complete'], c['next']), (0, False, 'business_profile'))
        chunk(self.business)
        hours(self.business)
        persona = self.business.get_default_persona()
        persona.name, persona.tone = 'Tess', 'PROFESSIONAL'
        persona.save()
        self.business.status = 'LIVE'
        self.business.save()
        ChatConversation.objects.create(business=self.business, channel_type='WEBSITE')
        done = {s['id'] for s in progress.checklist(self.business, self.owner)['steps'] if s['done']}
        self.assertEqual(done, {'business_info', 'opening_hours', 'personality', 'go_live', 'website',
                                'first_conversation'})

    def test_a_default_bot_nobody_chose_is_not_counted_as_done(self, session):
        self.business.get_default_persona()
        self.assertFalse(progress.is_done(self.business, 'personality'))

    def test_what_next_is_answered_from_facts_without_ai(self, session):
        res = self.ask(self.owner_api, 'What should I do next?')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['source'], 'facts')
        self.assertEqual(res.data['intent'], 'progress')
        card = res.data['cards'][0]
        self.assertEqual((card['type'], card['done'], card['total']), ('progress', 0, 7))
        self.assertIn('0 of 7', res.data['reply'])
        session.return_value.post.assert_not_called()
        # Cards are kept with the chat, so they show again when it is reopened.
        self.assertEqual(DaleMessage.objects.filter(role='dale').get().cards[0]['type'], 'progress')

    def test_no_business_yet_points_to_adding_one(self, session):
        newcomer = User.objects.create_user(username='newbie', password='x')
        Tenant.objects.create(name='Newbie Co', owner=newcomer, is_active=True)
        client = self.api(newcomer)
        res = client.post(GUIDE, {'message': 'what do I do first?'}, format='json')
        self.assertIn('Add a business', res.data['reply'])
        ctx = client.get(f'{GUIDE}context/')
        self.assertIsNone(ctx.data['business'])

    def test_walkthrough_offer_knows_what_is_already_done(self, session):
        chunk(self.business)
        res = self.ask(self.owner_api, 'How do I configure my AI assistant?')
        self.assertEqual(res.data['intent'], 'guide')
        card = res.data['cards'][0]
        self.assertEqual((card['type'], card['id'], card['startable']), ('walkthrough', 'setup_assistant', True))
        self.assertEqual([s['done'] for s in card['steps']], [True, False, False, False, False])
        self.assertEqual(card['steps'][1]['anchor'], 'knowledge.add')
        session.return_value.post.assert_not_called()

    def test_show_me_navigates_to_the_real_element(self, session):
        res = self.ask(self.owner_api, 'Show me where I can configure my opening hours')
        self.assertEqual(res.data['intent'], 'show')
        nav = res.data['cards'][0]
        self.assertEqual((nav['type'], nav['page'], nav['section'], nav['anchor']),
                         ('navigate', 'knowledge', 'entries', 'knowledge.add'))

    def test_this_page_is_explained_from_where_the_user_is(self, session):
        res = self.ask(self.owner_api, 'What does this page do?', page='performance')
        self.assertEqual((res.data['intent'], res.data['subject']), ('explain', 'performance'))
        card = res.data['cards'][0]
        self.assertTrue(card['why'])
        self.assertTrue(any('Conversion rate' in n for n in card['notes']))

    def test_explain_and_compare(self, session):
        res = self.ask(self.owner_api, 'What is an AI instruction?')
        self.assertEqual(res.data['cards'][0]['id'], 'ai_instructions')
        res = self.ask(self.owner_api, "What's the difference between business information and AI instructions?")
        self.assertEqual(res.data['intent'], 'compare')
        self.assertEqual([c['id'] for c in res.data['cards'][0]['items']], ['knowledge', 'ai_instructions'])

    def test_open_questions_still_go_to_the_ai(self, session):
        from .test_ai_intelligence import ok
        session.return_value.post.return_value = ok('Your receptionist answers from your information.')
        res = self.ask(self.owner_api, 'Can the receptionist speak French to customers?')
        self.assertEqual(res.data['source'], 'ai')
        sent = session.return_value.post.call_args.kwargs['json']['messages'][0]['content']
        self.assertIn('Setup checklist: 0 of 7 done', sent)


# ── Diagnosis and actions ─────────────────────────────────────────────────

class DiagnoseAndActionTests(GuideTestCase):

    def checks(self, client):
        res = client.get(f'{GUIDE}diagnose/', {'business_id': self.business.pk})
        self.assertEqual(res.status_code, 200)
        return res.data, {c['id']: c for c in res.data['checks']}

    def test_a_paused_assistant_is_found_and_the_owner_is_offered_the_fix(self):
        chunk(self.business)
        self.business.status = 'PAUSED'
        self.business.save()
        report, checks = self.checks(self.owner_api)
        self.assertEqual(report['verdict'], 'fail')
        self.assertIn('paused', report['summary'])
        self.assertEqual(checks['status']['action']['id'], 'resume_assistant')
        self.assertEqual(checks['knowledge']['status'], 'ok')
        # A member is told the facts but is not offered an action they may not run.
        _, member_checks = self.checks(self.member_api)
        self.assertIsNone(member_checks['status']['action'])

    def test_no_information_and_a_failed_crawl_are_reported_with_the_reason(self):
        self.business.website_url = 'https://example.com'
        self.business.crawl_error = 'The site did not answer in time.'
        self.business.save()
        _, checks = self.checks(self.owner_api)
        self.assertEqual(checks['knowledge']['status'], 'fail')
        self.assertIn('did not answer in time', checks['knowledge']['detail'])
        self.assertEqual(checks['knowledge']['action']['id'], 'learn_website')

    def test_the_plan_allowance_is_checked(self):
        self.business.status = 'LIVE'
        self.business.save()
        chunk(self.business)
        with patch('receptionist.platform.entitlements.conversation_limit_error',
                   return_value='Your plan\'s conversations for this month are used up.'):
            report, checks = self.checks(self.owner_api)
        self.assertEqual(checks['limit']['status'], 'fail')
        self.assertEqual(checks['limit']['fix']['page'], 'billing')

    def test_ai_outage_is_reported_only_from_this_business_records(self):
        from django.utils import timezone
        import uuid
        from .models import AIUsageRecord
        for _ in range(3):
            AIUsageRecord.objects.create(request_id=uuid.uuid4(), business=self.business, tenant=self.tenant,
                                         task='receptionist_reply', provider='groq', model='m', success=False,
                                         status='timeout', cost_status='usage_unavailable',
                                         created_at=timezone.now())
        _, checks = self.checks(self.owner_api)
        self.assertEqual(checks['ai_service']['status'], 'fail')

    def test_an_action_is_run_by_the_existing_endpoint_and_then_verified(self):
        chunk(self.business)
        res = self.ask(self.owner_api, "Why isn't my assistant responding?")
        self.assertEqual(res.data['intent'], 'diagnose')
        action = {c['id']: c for c in res.data['cards'][0]['checks']}['status']['action']
        self.assertEqual(action['id'], 'go_live')
        self.assertTrue(action['confirm'])
        # Not done yet: verify says so instead of claiming success.
        res = self.owner_api.post(f'{GUIDE}verify/', {'business_id': self.business.pk, 'action': 'go_live'},
                                  format='json')
        self.assertFalse(res.data['verified'])
        self.assertEqual(self.owner_api.post(action['path']).status_code, 200)
        res = self.owner_api.post(f'{GUIDE}verify/', {'business_id': self.business.pk, 'action': 'go_live'},
                                  format='json')
        self.assertTrue(res.data['verified'])
        self.assertEqual(GuideEvent.objects.filter(event='action_verified', subject='go_live').count(), 1)

    def test_the_endpoint_still_refuses_a_member_whatever_the_guide_shows(self):
        chunk(self.business)
        self.assertEqual(self.member_api.post(f'/api/receptionist/businesses/{self.business.pk}/go-live/')
                         .status_code, 403)
        ctx = self.context(self.member_api)
        self.assertEqual(ctx.data['actions'], [])
        self.assertTrue([a for a in self.context(self.owner_api).data['actions'] if a['id'] == 'go_live'])


# ── Members, finished setups, continuity ──────────────────────────────────

class PermissionAndContinuityTests(GuideTestCase):

    def test_a_member_is_told_an_owner_sets_this_up(self):
        res = self.ask(self.member_api, 'Walk me through setting up the assistant')
        card = res.data['cards'][0]
        self.assertFalse(card['startable'])
        self.assertIn('owner or admin', res.data['reply'])
        res = self.ask(self.member_api, 'What is an AI instruction?')
        self.assertIn('Only an owner or admin of this business can change this.', res.data['cards'][0]['notes'])
        steps = {s['id']: s for s in progress.checklist(self.business, self.member)['steps']}
        self.assertFalse(steps['go_live']['can_do'])
        self.assertTrue(steps['opening_hours']['can_do'])

    def test_a_finished_setup_says_so_and_recommends_from_real_work(self):
        chunk(self.business)
        hours(self.business)
        self.business.onboarding = {'completed': True}
        self.business.status = 'LIVE'
        self.business.save()
        p = self.business.get_default_persona()
        p.name = 'Tess'
        p.save()
        ChatConversation.objects.create(business=self.business, channel_type='WEBSITE')
        res = self.ask(self.owner_api, "What's next?")
        self.assertTrue(res.data['cards'][0]['complete'])
        self.assertIn('setup is complete', res.data['reply'])

    def test_dismissed_recommendations_stay_hidden_and_proactive_can_be_turned_off(self):
        ctx = self.context(self.owner_api)
        rec = ctx.data['recommendations'][0]
        self.assertEqual(rec['id'], 'setup:business_profile')
        res = self.owner_api.post(f'{GUIDE}state/', {'business_id': self.business.pk, 'dismiss': rec['id']},
                                  format='json')
        self.assertIn(rec['id'], res.data['dismissed'])
        ids = [r['id'] for r in self.context(self.owner_api).data['recommendations']]
        self.assertNotIn(rec['id'], ids)
        self.owner_api.post(f'{GUIDE}state/', {'business_id': self.business.pk, 'proactive': False}, format='json')
        self.assertEqual(self.context(self.owner_api).data['recommendations'], [])

    def test_walkthrough_progress_is_remembered_separately_from_chats(self):
        url = f'{GUIDE}state/'
        self.owner_api.post(url, {'business_id': self.business.pk,
                                  'active_walkthrough': {'id': 'knowledge_tour', 'step': 1}}, format='json')
        self.owner_api.delete(f'{GUIDE}threads/')
        self.assertEqual(self.context(self.owner_api).data['state']['active_walkthrough']['step'], 1)
        self.owner_api.post(url, {'business_id': self.business.pk, 'complete_walkthrough': 'knowledge_tour'},
                            format='json')
        ctx = self.context(self.owner_api)
        self.assertIsNone(ctx.data['state']['active_walkthrough'])
        self.assertTrue(next(w for w in ctx.data['walkthroughs'] if w['id'] == 'knowledge_tour')['completed'])
        bad = self.owner_api.post(url, {'business_id': self.business.pk, 'complete_walkthrough': 'nope'},
                                  format='json')
        self.assertEqual(bad.status_code, 400)

    def test_explain_this_returns_the_card_and_remembers_it(self):
        res = self.owner_api.get(f'{GUIDE}explain/opening_hours/', {'business_id': self.business.pk})
        self.assertEqual((res.status_code, res.data['title']), (200, 'Opening hours'))
        self.assertIn('opening_hours', GuideState.objects.get(user=self.owner, business=self.business).explained)
        self.assertEqual(self.owner_api.get(f'{GUIDE}explain/made_up/').status_code, 404)

    def test_the_page_card_follows_the_page(self):
        self.assertEqual(self.context(self.owner_api, page='inbox').data['page']['id'], 'inbox')
        self.assertEqual(self.context(self.owner_api, page='knowledge').data['page']['id'], 'knowledge')
        self.assertIsNone(self.context(self.owner_api, page='restaurant').data['page'])  # not a restaurant


# ── AI unavailable ─────────────────────────────────────────────────────────

@patch('receptionist.ai_client._session')
class OutageTests(GuideTestCase):

    def test_facts_still_work_and_a_feature_question_gets_its_card(self, session):
        session.return_value.post.side_effect = requests.ConnectionError('down')
        res = self.ask(self.owner_api, 'Why is my bot not answering?')
        self.assertEqual(res.data['source'], 'facts')
        res = self.ask(self.owner_api, 'Could you tell me more about the inbox and how my team uses it day to day?')
        self.assertEqual((res.data['source'], res.data['cards'][0]['id']), ('facts', 'inbox'))
        res = self.ask(self.owner_api, 'Tell me a joke about plumbers')
        self.assertEqual((res.data['source'], res.data['reply']), ('unavailable', None))


# ── Two businesses ─────────────────────────────────────────────────────────

class TenantIsolationTests(GuideTestCase):

    def test_another_business_is_never_read_or_changed(self):
        other = self.other_business
        for path in ('context/', 'diagnose/', 'catalog/'):
            self.assertEqual(self.owner_api.get(f'{GUIDE}{path}', {'business_id': other.pk}).status_code, 404, path)
        self.assertEqual(self.owner_api.get(f'{GUIDE}explain/inbox/', {'business_id': other.pk}).status_code, 404)
        for body in ({'action': 'go_live'}, {'dismiss': 'inbox_waiting'}, {'event': 'opened'}):
            path = {'action': 'verify/', 'dismiss': 'state/', 'event': 'events/'}[next(iter(body))]
            res = self.owner_api.post(f'{GUIDE}{path}', {'business_id': other.pk, **body}, format='json')
            self.assertEqual(res.status_code, 404, path)
        self.assertFalse(GuideState.objects.filter(business=other).exists())

    def test_each_owner_sees_their_own_progress(self):
        chunk(self.business)
        mine = self.context(self.owner_api).data['progress']
        theirs = self.context(self.api(self.stranger), business=self.other_business).data['progress']
        self.assertEqual((mine['business_id'], theirs['business_id']), (self.business.pk, self.other_business.pk))
        self.assertTrue(next(s for s in mine['steps'] if s['id'] == 'business_info')['done'])
        self.assertFalse(next(s for s in theirs['steps'] if s['id'] == 'business_info')['done'])

    def test_a_question_about_another_business_uses_the_users_own(self):
        res = self.owner_api.post(GUIDE, {'message': 'What should I do next?', 'business_id': self.other_business.pk},
                                  format='json')
        self.assertEqual(res.data['cards'][0]['business_id'], self.business.pk)


# ── Measurement ────────────────────────────────────────────────────────────

class AnalyticsTests(GuideTestCase):

    def test_events_are_validated_and_hold_no_text(self):
        url = f'{GUIDE}events/'
        self.assertEqual(self.owner_api.post(url, {'event': 'hack'}, format='json').status_code, 400)
        res = self.owner_api.post(url, {'business_id': self.business.pk, 'event': 'walkthrough_completed',
                                        'subject': 'setup_assistant', 'platform': 'web', 'duration_ms': 90000},
                                  format='json')
        self.assertEqual(res.status_code, 204)
        e = GuideEvent.objects.get(event='walkthrough_completed')
        self.assertEqual((e.subject, e.platform, e.duration_ms, e.user_id), ('setup_assistant', 'web', 90000,
                                                                              self.owner.pk))

    def test_analytics_are_for_staff_and_summarise_usefulness(self):
        self.ask(self.owner_api, 'What should I do next?')
        for event in ('walkthrough_started', 'walkthrough_completed'):
            self.owner_api.post(f'{GUIDE}events/', {'business_id': self.business.pk, 'event': event,
                                                    'subject': 'setup_assistant', 'duration_ms': 60000},
                                format='json')
        self.owner_api.post(f'{GUIDE}events/', {'event': 'feedback', 'outcome': 'up'}, format='json')
        self.assertEqual(self.owner_api.get(f'{GUIDE}analytics/').status_code, 403)
        staff = User.objects.create_user(username='staffer', password='x', is_staff=True)
        data = self.api(staff).get(f'{GUIDE}analytics/').data
        self.assertEqual(data['questions'], 1)
        self.assertEqual(data['answers_by_source'], {'facts': 1})
        setup = next(w for w in data['walkthroughs'] if w['id'] == 'setup_assistant')
        self.assertEqual((setup['started'], setup['completed'], setup['completion_rate'], setup['avg_seconds']),
                         (1, 1, 1.0, 60))
        self.assertEqual(data['feedback']['helpful'], 1)


class SnapshotTests(GuideTestCase):
    def test_website_seen_counts_as_installed(self):
        WebsiteConnection.objects.create(business=self.business, site_url='https://example.com', state='CONNECTED')
        self.assertTrue(progress.is_done(self.business, 'website'))
        self.assertTrue(Business.objects.filter(pk=self.business.pk).exists())
