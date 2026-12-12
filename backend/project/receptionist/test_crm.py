"""LeadGenius 3.0 Phase 2: CRM and sales (docs/CRM.md)."""
import threading
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from accounts.models import Subscription, TenantMembership

from .crm import CrmError, alerts, deals, followups, pipelines, reports
from .customers import identity, privacy
from .models import (
    BusinessLocation, CapturedLead, ChatConversation, CrmAlert, CrmSettings, Customer, CustomerEvent, Deal,
    DealActivity, Department, DepartmentMembership, FollowUp, LeadNote, LostReason, MemberAccess, Pipeline,
    PushSubscription,
)
from .platform import access, navigation, entitlements
from .test_customers import CustomerTestCase
from .tools import engine
from .tools.context import ExecutionContext


class CrmTestCase(CustomerTestCase):

    def setUp(self):
        super().setUp()
        self.subscribe('scale')   # deals and follow-ups (Growth), several pipelines and departments (Scale)
        pipelines.ensure_defaults(self.business)
        self.pipeline = pipelines.default_pipeline(self.business)
        self.stages = {s.name: s for s in self.pipeline.stages.all()}
        self.scope = access.scope_for(self.owner, self.business)

    def deal(self, **data):
        data.setdefault('title', 'Wedding cake order')
        return deals.create_deal(self.business, self.owner, self.scope, data)

    def reason(self, label='Price too high'):
        return LostReason.objects.get(business=self.business, label=label)

    def due(self, hours):
        return (timezone.now() + timedelta(hours=hours)).isoformat()


# ── pipelines ─────────────────────────────────────────────────────────────

class PipelineTests(CrmTestCase):

    def test_defaults_come_from_the_industry_template_and_are_created_once(self):
        self.assertEqual([s.category for s in self.pipeline.stages.all()][-2:], ['WON', 'LOST'])
        self.assertEqual(self.business.lost_reasons.count(), 8)
        pipelines.ensure_defaults(self.business)
        self.assertEqual(self.business.pipelines.count(), 1)
        self.business.industry = 'restaurant'
        self.business.save(update_fields=['industry'])
        other = self.business.__class__.objects.create(tenant=self.tenant, name='Cafe', industry='restaurant')
        names = [s.name for s in pipelines.default_pipeline(other).stages.all()]
        self.assertIn('Reservation requested', names)

    def test_one_default_pipeline_per_business_is_a_database_rule(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pipeline.objects.create(business=self.business, name='Second', is_default=True)

    def test_stage_validation(self):
        with self.assertRaises(CrmError):          # no lost stage
            pipelines.set_stages(self.pipeline, [{'name': 'A'}, {'name': 'Won', 'category': 'WON'}])
        with self.assertRaises(CrmError):          # duplicate names
            pipelines.set_stages(self.pipeline, [{'name': 'A'}, {'name': 'a'}, {'name': 'W', 'category': 'WON'},
                                                 {'name': 'L', 'category': 'LOST'}])
        with self.assertRaises(CrmError):
            pipelines.set_stages(self.pipeline, [{'name': 'A', 'probability': 120}, {'name': 'W', 'category': 'WON'},
                                                 {'name': 'L', 'category': 'LOST'}])

    def test_a_stage_with_open_deals_cannot_be_removed_and_a_used_stage_is_kept_switched_off(self):
        deal = self.deal()
        keep = [{'id': s.id, 'name': s.name, 'category': s.category} for s in self.pipeline.stages.all()]
        with self.assertRaises(CrmError) as cm:
            pipelines.set_stages(self.pipeline, [s for s in keep if s['id'] != deal.stage_id])
        self.assertEqual(cm.exception.code, 'stage_in_use')
        deal = deals.lose(deal, self.owner, self.reason().pk)
        pipelines.set_stages(self.pipeline, [s for s in keep if s['id'] != deal.closed_from_stage_id])
        stage = deal.closed_from_stage
        stage.refresh_from_db()
        self.assertFalse(stage.is_active)            # history still points at it

    def test_only_owners_and_admins_configure(self):
        url = self.url(f'crm/pipelines/{self.pipeline.pk}/stages/')
        body = {'stages': [{'name': 'A'}, {'name': 'W', 'category': 'WON'}, {'name': 'L', 'category': 'LOST'}]}
        self.assertEqual(self.api(self.member).put(url, body, format='json').status_code, 403)
        self.assertEqual(self.api(self.member).put(self.url('crm/lost-reasons/'), {'reasons': [{'label': 'X'}]},
                                                   format='json').status_code, 403)
        self.assertEqual(self.api(self.member).post(self.url('crm/pipelines/'), {'name': 'B2B'},
                                                    format='json').status_code, 403)
        self.assertEqual(self.api(self.member).patch(self.url('crm/settings/'), {'daily_summary': True},
                                                     format='json').status_code, 403)
        self.assertEqual(self.api(self.admin).put(url, body, format='json').status_code, 200)

    def test_second_pipeline_and_default_switch(self):
        r = self.api(self.owner).post(self.url('crm/pipelines/'), {'name': 'Catering', 'template': 'retail'},
                                      format='json')
        self.assertEqual(r.status_code, 201, r.content)
        new = Pipeline.objects.get(pk=r.json()['id'])
        self.assertEqual(self.api(self.owner).patch(self.url(f'crm/pipelines/{self.pipeline.pk}/'),
                                                    {'status': 'ARCHIVED'}, format='json').status_code, 400)
        self.api(self.owner).patch(self.url(f'crm/pipelines/{new.pk}/'), {'is_default': True}, format='json')
        self.assertEqual(list(self.business.pipelines.filter(is_default=True)), [new])

    def test_lost_reasons_in_use_are_switched_off_not_deleted(self):
        deal = self.deal()
        deals.lose(deal, self.owner, self.reason().pk)
        pipelines.set_lost_reasons(self.business, [{'label': 'Too slow'}])
        self.assertFalse(self.reason().is_active)
        self.assertTrue(LostReason.objects.filter(business=self.business, label='Too slow', is_active=True).exists())

    def test_navigation_and_capabilities(self):
        ws = self.api(self.member).get(self.url('workspace/')).json()
        self.assertIn('sales', ws['navigation']['items'])
        self.assertIn('follow_ups', ws['navigation']['items'])
        self.assertNotIn('sales_forecasting', entitlements.plan_capabilities()['scale'])


# ── deals ─────────────────────────────────────────────────────────────────

class DealTests(CrmTestCase):

    def test_create_uses_decimal_money_and_starts_in_an_open_stage(self):
        deal = self.deal(estimated_value='1200.10', currency='ugx')
        deal.refresh_from_db()
        self.assertEqual(deal.estimated_value, Decimal('1200.10'))
        self.assertEqual(deal.currency, 'UGX')
        self.assertEqual(deal.stage.category, 'OPEN')
        self.assertEqual(deal.assigned_to, self.owner)
        self.assertEqual(deal.activities.get().kind, 'CREATED')
        with self.assertRaises(CrmError):
            self.deal(stage=self.stages['Won'].pk)
        with self.assertRaises(CrmError):
            self.deal(estimated_value='-5')
        with self.assertRaises(CrmError):
            self.deal(estimated_value='1e400')
        with self.assertRaises(CrmError):
            deals.create_deal(self.business, self.owner, self.scope, {})          # no title, no customer

    def test_stage_moves_are_recorded_and_closing_needs_the_close_actions(self):
        deal = self.deal()
        r = self.api(self.member).post(self.url(f'deals/{deal.pk}/move/'),
                                       {'stage': self.stages['Qualified'].pk, 'from_stage': deal.stage_id},
                                       format='json')
        self.assertEqual(r.status_code, 200, r.content)
        move = deal.activities.get(kind='STAGE_CHANGED')
        self.assertEqual((move.from_stage.name, move.to_stage.name, move.actor), ('New enquiry', 'Qualified', self.member))
        # Someone else already moved it: refused, not overwritten.
        stale = self.api(self.owner).post(self.url(f'deals/{deal.pk}/move/'),
                                          {'stage': self.stages['Proposal'].pk, 'from_stage': deal.stage_id},
                                          format='json')
        self.assertEqual((stale.status_code, stale.json()['code']), (409, 'stale'))
        won = self.api(self.owner).post(self.url(f'deals/{deal.pk}/move/'), {'stage': self.stages['Won'].pk},
                                        format='json')
        self.assertEqual(won.json()['code'], 'use_close_action')

    def test_version_check_on_edit(self):
        deal = self.deal()
        r = self.api(self.owner).patch(self.url(f'deals/{deal.pk}/'), {'title': 'X', 'version': deal.version + 5},
                                       format='json')
        self.assertEqual((r.status_code, r.json()['code']), (409, 'stale'))
        r = self.api(self.owner).patch(self.url(f'deals/{deal.pk}/'),
                                       {'estimated_value': '300', 'version': deal.version}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['version'], deal.version + 1)
        self.assertTrue(deal.activities.filter(kind='VALUE_CHANGED').exists())

    def test_losing_needs_a_reason_and_records_everything(self):
        deal = self.deal()
        r = self.api(self.member).post(self.url(f'deals/{deal.pk}/lose/'), {}, format='json')
        self.assertEqual((r.status_code, r.json()['code']), (400, 'reason_required'))
        other = self.reason('Other')
        r = self.api(self.member).post(self.url(f'deals/{deal.pk}/lose/'), {'reason': other.pk}, format='json')
        self.assertEqual(r.json()['code'], 'note_required')
        r = self.api(self.member).post(self.url(f'deals/{deal.pk}/lose/'),
                                       {'reason': other.pk, 'note': 'Moved abroad'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        deal.refresh_from_db()
        self.assertEqual((deal.status, deal.lost_reason, deal.lost_note, deal.closed_by, deal.closed_from_stage.name),
                         ('LOST', other, 'Moved abroad', self.member, 'New enquiry'))
        self.assertIsNotNone(deal.closed_at)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Deal.objects.filter(pk=deal.pk).update(lost_reason=None)

    def test_win_defaults_to_the_estimate_and_closed_deals_are_locked(self):
        deal = self.deal(estimated_value='500')
        deals.win(deal, self.member)
        deal.refresh_from_db()
        self.assertEqual((deal.status, deal.won_value, deal.stage.category), ('WON', Decimal('500.00'), 'WON'))
        with self.assertRaises(CrmError):
            deals.move_stage(deal, self.owner, self.stages['Qualified'].pk)
        with self.assertRaises(CrmError):
            deals.update_deal(deal, self.owner, self.scope, {'estimated_value': '1'})

    def test_reopen_is_for_owners_and_admins_and_keeps_history(self):
        deal = self.deal()
        deals.move_stage(deal, self.owner, self.stages['Proposal'].pk)
        deals.lose(deal, self.owner, self.reason().pk)
        self.assertEqual(self.api(self.member).post(self.url(f'deals/{deal.pk}/reopen/'), {}, format='json')
                         .status_code, 403)
        r = self.api(self.admin).post(self.url(f'deals/{deal.pk}/reopen/'), {}, format='json')
        self.assertEqual(r.status_code, 200)
        deal.refresh_from_db()
        self.assertEqual((deal.status, deal.stage.name, deal.lost_reason), ('OPEN', 'Proposal', None))
        reopened = deal.activities.get(kind='REOPENED')
        self.assertEqual(reopened.detail['reason'], 'Price too high')
        self.assertTrue(deal.activities.filter(kind='LOST').exists())

    def test_delete_is_curator_only_and_leaves_an_audit_record(self):
        lead, _ = self.capture()
        deal = deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {})
        self.assertEqual(self.api(self.member).delete(self.url(f'deals/{deal.pk}/')).status_code, 403)
        self.assertEqual(self.api(self.owner).delete(self.url(f'deals/{deal.pk}/')).status_code, 204)
        self.assertTrue(CustomerEvent.objects.filter(customer=lead.customer, action='DEAL_DELETED').exists())

    def test_assignee_must_be_a_member_who_can_see_the_deal(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          location_scope='SELECTED')
        acc.locations.set([north])
        with self.assertRaises(CrmError):
            self.deal(location=south.pk, assigned_to=self.member.pk)
        with self.assertRaises(CrmError):
            self.deal(assigned_to=self.stranger.pk)
        self.assertEqual(self.deal(location=north.pk, assigned_to=self.member.pk).assigned_to, self.member)

    def test_board_and_list(self):
        self.deal(title='Alpha')
        self.deal(title='Beta')
        board = self.api(self.member).get(self.url(f'deals/?view=board&pipeline={self.pipeline.pk}')).json()
        self.assertEqual({d['title'] for d in board['results']}, {'Alpha', 'Beta'})
        page = self.api(self.member).get(self.url('deals/?q=alp')).json()
        self.assertEqual([d['title'] for d in page['results']], ['Alpha'])


@skipUnlessDBFeature('has_select_for_update')
class ConcurrentStageMoveTests(TransactionTestCase):
    """Two people move the same deal at once from the same starting stage:
    exactly one wins, the other gets 'stale' (needs a real database lock).
    Skipped as a class on SQLite so its per-test flush is not run there."""

    def test_only_one_of_two_simultaneous_moves_succeeds(self):
        from django.contrib.auth import get_user_model
        from accounts.models import Tenant
        from .models import Business
        owner = get_user_model().objects.create_user(username='race-owner', password='x')
        tenant = Tenant.objects.create(name='Race', owner=owner, is_active=True)
        business = Business.objects.create(tenant=tenant, name='Race')
        scope = access.scope_for(owner, business)
        deal = deals.create_deal(business, owner, scope, {'title': 'Race'})
        start = deal.stage_id
        stages = list(deal.pipeline.stages.filter(category='OPEN').exclude(pk=start)[:2])
        results, barrier = [], threading.Barrier(2)

        def move(stage):
            try:
                barrier.wait()
                deals.move_stage(Deal.objects.get(pk=deal.pk), owner, stage.pk, from_stage=start)
                results.append('ok')
            except CrmError as e:
                results.append(e.code)
            finally:
                connection.close()

        threads = [threading.Thread(target=move, args=(s,)) for s in stages]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ['ok', 'stale'])
        self.assertEqual(DealActivity.objects.filter(deal=deal, kind='STAGE_CHANGED').count(), 1)


# ── lead conversion ───────────────────────────────────────────────────────

class ConversionTests(CrmTestCase):

    def test_conversion_reuses_the_customer_and_preserves_the_lead(self):
        lead, conversation = self.capture(estimated_value=Decimal('750.00'))
        followups.set_lead_follow_up(lead, timezone.now() + timedelta(days=1), self.owner)
        customers_before = Customer.objects.count()
        r = self.api(self.member).post(self.url(f'leads/{lead.pk}/convert/'), {}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        deal = Deal.objects.get(pk=r.json()['id'])
        lead.refresh_from_db()
        self.assertEqual(Customer.objects.count(), customers_before)
        self.assertEqual((deal.customer_id, deal.lead_id, deal.estimated_value, deal.source),
                         (lead.customer_id, lead.pk, Decimal('750.00'), 'WEBSITE_CHAT'))
        self.assertEqual(lead.status, 'NEW')                            # the lead's own history is untouched
        self.assertEqual(conversation.messages.count(), ChatConversation.objects.get(pk=conversation.pk).messages.count())
        self.assertEqual(deal.activities.get().kind, 'CONVERTED')
        self.assertTrue(FollowUp.objects.filter(lead=lead, deal=deal).exists())
        self.assertTrue(LeadNote.objects.filter(lead=lead, text__startswith='Converted to deal').exists())
        again = self.api(self.owner).post(self.url(f'leads/{lead.pk}/convert/'), {}, format='json')
        self.assertEqual((again.status_code, again.json()['code'], again.json()['deal_id']),
                         (409, 'already_converted', deal.pk))
        self.assertEqual(Deal.objects.count(), 1)

    def test_the_database_refuses_a_second_deal_for_a_lead(self):
        lead, _ = self.capture()
        deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Deal.objects.create(business=self.business, title='dup', lead=lead, pipeline=self.pipeline,
                                stage=self.stages['Contacted'])

    def test_a_failed_conversion_leaves_nothing_behind(self):
        lead, _ = self.capture()
        r = self.api(self.owner).post(self.url(f'leads/{lead.pk}/convert/'), {'estimated_value': 'lots'},
                                      format='json')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Deal.objects.exists())
        self.assertFalse(LeadNote.objects.filter(lead=lead).exists())

    def test_a_lead_without_a_profile_gets_one_by_the_same_evidence_rules(self):
        conversation = ChatConversation.objects.create(business=self.business, visitor_id='x')
        lead = CapturedLead.objects.create(business=self.business, conversation=conversation, name='Zed',
                                           email='zed@example.com')   # signal not run: no profile yet
        CapturedLead.objects.filter(pk=lead.pk).update(customer=None)
        deal = deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {})
        self.assertEqual(deal.customer.display_name, 'Zed')
        self.assertFalse(deal.customer.contacts.filter(verified=True).exists())

    def test_restricted_member_cannot_convert_a_lead_outside_their_location(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          location_scope='SELECTED')
        acc.locations.set([north])
        lead, _ = self.capture(location=south)
        self.assertEqual(self.api(self.member).post(self.url(f'leads/{lead.pk}/convert/'), {}, format='json')
                         .status_code, 404)


# ── follow-ups ────────────────────────────────────────────────────────────

class FollowUpTests(CrmTestCase):

    def test_follow_up_on_a_lead_mirrors_the_old_field_and_completion_clears_it(self):
        lead, _ = self.capture()
        r = self.api(self.member).post(self.url('follow-ups/'), {'title': 'Call back', 'kind': 'CALL',
                                                                  'due_at': self.due(2), 'lead': lead.pk}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        lead.refresh_from_db()
        self.assertIsNotNone(lead.follow_up_at)
        self.assertEqual(r.json()['customer'], lead.customer_id)
        fid = r.json()['id']
        r = self.api(self.member).post(self.url(f'follow-ups/{fid}/complete/'),
                                       {'notes': 'Spoke to her', 'next': {'title': 'Send quote', 'due_at': self.due(48)}},
                                       format='json')
        self.assertEqual(r.status_code, 200, r.content)
        done = FollowUp.objects.get(pk=fid)
        self.assertEqual((done.status, done.completed_by, done.completion_notes), ('DONE', self.member, 'Spoke to her'))
        self.assertEqual(r.json()['next']['lead'], lead.pk)
        FollowUp.objects.filter(pk=r.json()['next']['id']).update(status='CANCELLED')
        followups.sync_lead_mirror(lead.pk)
        lead.refresh_from_db()
        self.assertIsNone(lead.follow_up_at)

    def test_completing_a_follow_up_never_wins_a_deal(self):
        deal = self.deal()
        fu = followups.create(self.business, self.owner, self.scope, {'title': 'Chase', 'due_at': self.due(1),
                                                                       'deal': deal.pk})
        followups.complete(fu, self.owner, self.scope, 'They said yes!')
        deal.refresh_from_db()
        self.assertEqual(deal.status, 'OPEN')
        self.assertTrue(deal.activities.filter(kind='FOLLOW_UP_COMPLETED').exists())

    def test_the_lead_follow_up_date_patch_writes_follow_ups(self):
        lead, _ = self.capture()
        r = self.api(self.owner).patch(self.url(f'leads/{lead.pk}/'), {'follow_up_at': self.due(5)}, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(FollowUp.objects.filter(lead=lead, status='OPEN').count(), 1)
        self.assertIsNotNone(r.json()['follow_up_at'])
        self.api(self.owner).patch(self.url(f'leads/{lead.pk}/'), {'follow_up_at': self.due(9)}, format='json')
        self.assertEqual(FollowUp.objects.filter(lead=lead, status='OPEN').count(), 1)
        r = self.api(self.owner).patch(self.url(f'leads/{lead.pk}/'), {'follow_up_at': None}, format='json')
        self.assertIsNone(r.json()['follow_up_at'])
        self.assertFalse(FollowUp.objects.filter(lead=lead, status='OPEN').exists())

    def test_ai_follow_up_task_creates_a_follow_up_record(self):
        lead, conversation = self.capture()
        context = ExecutionContext.for_user(self.owner, self.business)
        outcome = engine.request(context, 'create_follow_up_task', {'task': 'Call about the cake', 'lead_id': lead.pk})
        self.assertEqual(outcome.execution.status, 'COMPLETED', outcome.execution.result)
        fu = FollowUp.objects.get(lead=lead)
        self.assertEqual((fu.title, fu.source), ('Call about the cake', 'AI'))
        lead.refresh_from_db()
        self.assertEqual(lead.follow_up_at, fu.due_at)

    def test_queue_views(self):
        mine = followups.create(self.business, self.owner, self.scope, {'title': 'Late', 'due_at': self.due(-3)})
        followups.create(self.business, self.owner, self.scope, {'title': 'Later', 'due_at': self.due(24 * 5),
                                                                  'assigned_to': self.member.pk})
        client = self.api(self.owner)
        self.assertEqual([f['title'] for f in client.get(self.url('follow-ups/?view=overdue')).json()['results']], ['Late'])
        self.assertEqual([f['title'] for f in client.get(self.url('follow-ups/?view=upcoming')).json()['results']],
                         ['Later'])
        self.assertEqual([f['id'] for f in client.get(self.url('follow-ups/?assigned=me')).json()['results']], [mine.pk])
        self.assertEqual(client.get(self.url('follow-ups/')).json()['counts']['overdue'], 1)
        self.assertEqual(client.get(self.url('follow-ups/?view=nope')).status_code, 400)

    def test_backfill_command_is_idempotent_and_undoable(self):
        lead, _ = self.capture()
        CapturedLead.objects.filter(pk=lead.pk).update(follow_up_at=timezone.now() + timedelta(days=1),
                                                       recommended_action='Ring her')
        call_command('backfill_follow_ups', stdout=StringIO())
        call_command('backfill_follow_ups', stdout=StringIO())
        self.assertEqual(FollowUp.objects.filter(lead=lead, source='LEGACY', title='Ring her').count(), 1)
        call_command('backfill_follow_ups', '--undo', stdout=StringIO())
        self.assertFalse(FollowUp.objects.filter(lead=lead).exists())


# ── alerts ────────────────────────────────────────────────────────────────

@mock.patch('receptionist.push.dispatch_push', return_value=True)
class AlertTests(CrmTestCase):

    def setUp(self):
        super().setUp()
        PushSubscription.objects.create(business=self.business, user=self.member, endpoint='https://push/m',
                                        p256dh_key='k', auth_key='a')

    def overdue(self, **extra):
        data = {'title': 'Ring Sarah', 'due_at': self.due(1), **extra}
        fu = followups.create(self.business, self.owner, self.scope, data)
        FollowUp.objects.filter(pk=fu.pk).update(due_at=timezone.now() - timedelta(hours=2))
        return FollowUp.objects.get(pk=fu.pk)

    def test_overdue_alert_is_sent_once_to_the_assignee(self, push):
        fu = self.overdue(assigned_to=self.member.pk)
        self.assertEqual(alerts.scan()['OVERDUE'], 1)
        self.assertEqual(alerts.scan()['OVERDUE'], 0)
        alert = CrmAlert.objects.get(follow_up=fu)
        self.assertEqual((alert.user, alert.kind, alert.devices_delivered), (self.member, 'OVERDUE', 1))
        self.assertEqual(push.call_count, 1)

    def test_rescheduling_allows_a_new_alert(self, push):
        fu = self.overdue(assigned_to=self.member.pk)
        alerts.scan()
        FollowUp.objects.filter(pk=fu.pk).update(due_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(alerts.scan()['OVERDUE'], 1)

    def test_unassigned_goes_to_owners_and_admins_and_turning_alerts_off_works(self, push):
        fu = self.overdue()
        FollowUp.objects.filter(pk=fu.pk).update(assigned_to=None)
        alerts.scan()
        self.assertEqual(set(CrmAlert.objects.values_list('user', flat=True)), {self.owner.pk, self.admin.pk})
        CrmAlert.objects.all().delete()
        CrmSettings.objects.create(business=self.business, overdue_alerts=False)
        self.assertEqual(alerts.scan()['OVERDUE'], 0)

    def test_people_who_cannot_see_the_follow_up_get_nothing(self, push):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        fu = self.overdue(assigned_to=self.member.pk, location=south.pk)
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          location_scope='SELECTED')
        acc.locations.set([north])                                   # access narrowed after assignment
        alerts.scan()
        self.assertFalse(CrmAlert.objects.filter(follow_up=fu, user=self.member).exists())
        push.assert_not_called()

    def test_escalation_when_configured(self, push):
        CrmSettings.objects.create(business=self.business, escalate_after_hours=1)
        self.overdue(assigned_to=self.member.pk)
        counts = alerts.scan()
        self.assertEqual(counts['ESCALATION'], 2)                    # owner + admin
        self.assertEqual(alerts.scan()['ESCALATION'], 0)

    def test_reminder(self, push):
        fu = followups.create(self.business, self.owner, self.scope, {
            'title': 'Prep', 'due_at': self.due(3), 'remind_at': self.due(-0.1), 'assigned_to': self.member.pk})
        self.assertEqual(alerts.scan()['REMINDER'], 1)
        self.assertEqual(alerts.scan()['REMINDER'], 0)
        self.assertTrue(CrmAlert.objects.filter(follow_up=fu, kind='REMINDER').exists())

    def test_daily_summary_once_per_day_at_the_chosen_hour(self, push):
        self.overdue(assigned_to=self.member.pk)
        now = timezone.now()
        CrmSettings.objects.create(business=self.business, daily_summary=True, daily_summary_hour=now.hour)
        self.assertEqual(alerts.daily_summaries(now), 1)
        self.assertEqual(alerts.daily_summaries(now), 0)
        CrmSettings.objects.filter(business=self.business).update(daily_summary_hour=(now.hour + 1) % 24)
        CrmAlert.objects.filter(kind='DIGEST').delete()
        self.assertEqual(alerts.daily_summaries(now), 0)

    def test_alert_inbox_is_personal(self, push):
        self.overdue(assigned_to=self.member.pk)
        alerts.scan()
        self.assertEqual(self.api(self.owner).get(self.url('crm/alerts/')).json()['results'], [])
        inbox = self.api(self.member).get(self.url('crm/alerts/')).json()
        self.assertEqual(inbox['unread'], 1)
        r = self.api(self.member).post(self.url('crm/alerts/'), {'all': True}, format='json')
        self.assertEqual(r.json()['unread'], 0)


# ── reports ───────────────────────────────────────────────────────────────

class ReportTests(CrmTestCase):

    def test_estimated_weighted_won_and_verified_are_kept_apart(self):
        self.deal(estimated_value='0.10', currency='USD')                      # New enquiry: 10%
        self.deal(estimated_value='0.20', currency='USD', probability=50)
        self.deal(estimated_value='1000', currency='UGX')
        self.deal()                                                                 # no value
        won = self.deal(estimated_value='300', currency='USD')
        deals.win(won, self.owner, won_value='280.00')
        lost = self.deal(estimated_value='99')
        deals.lose(lost, self.owner, self.reason('Chose a competitor').pk)
        r = reports.sales_report(self.business, self.scope, {})
        values = r['values']
        estimated = {v['currency']: v['amount'] for v in values['estimated_pipeline']}
        self.assertEqual(estimated, {'UGX': '1000.00', 'USD': '0.30'})               # exact, never 0.30000000004
        weighted = {v['currency']: v['amount'] for v in values['weighted_pipeline']}
        self.assertEqual(weighted['USD'], str((Decimal('0.10') * 10 / 100 + Decimal('0.20') * 50 / 100)
                                              .quantize(Decimal('0.01'))))
        self.assertEqual(values['won_value'], [{'currency': 'USD', 'amount': '280.00'}])
        self.assertEqual(values['open_deals_without_value'], 1)
        self.assertFalse(values['verified_revenue']['available'])
        self.assertEqual(r['deals']['won'], 1)
        self.assertEqual(r['deals']['lost'], 1)
        self.assertEqual(r['deals']['win_rate'], 50.0)
        self.assertEqual(r['lost_reasons'], [{'reason': 'Chose a competitor', 'count': 1}])

    def test_lead_metrics_and_follow_up_completion(self):
        lead, _ = self.capture()
        self.capture(name='Ben', email='ben@example.com', phone='0400 999 111', visitor='b')
        CapturedLead.objects.filter(pk=lead.pk).update(status='QUALIFIED')
        deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {})
        fu = followups.create(self.business, self.owner, self.scope, {'title': 'x', 'due_at': self.due(1)})
        FollowUp.objects.filter(pk=fu.pk).update(due_at=timezone.now() - timedelta(hours=1))
        followups.complete(FollowUp.objects.get(pk=fu.pk), self.owner, self.scope)
        followups.create(self.business, self.owner, self.scope, {'title': 'y', 'due_at': self.due(1)})
        r = self.api(self.owner).get(self.url('reports/sales/')).json()
        self.assertEqual(r['leads'], {'new': 2, 'qualified': 1, 'converted_to_deals': 1, 'lead_to_deal_rate': 50.0})
        self.assertEqual(r['follow_ups']['completion_rate'], 100.0)
        self.assertEqual(self.api(self.owner).get(self.url('reports/sales/?start=2026-13-01')).status_code, 400)

    def test_reports_respect_scope(self):
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        self.deal(location=north.pk, estimated_value='10')
        self.deal(location=south.pk, estimated_value='20')
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          location_scope='SELECTED')
        acc.locations.set([north])
        r = self.api(self.member).get(self.url('reports/sales/')).json()
        self.assertEqual(r['deals']['active'], 1)
        self.assertEqual(r['values']['estimated_pipeline'], [{'currency': '', 'amount': '10.00'}])


# ── security ──────────────────────────────────────────────────────────────

class CrmSecurityTests(CrmTestCase):

    def test_other_businesses_cannot_reach_deals_or_follow_ups(self):
        deal = self.deal()
        fu = followups.create(self.business, self.owner, self.scope, {'title': 'x', 'due_at': self.due(1)})
        stranger = self.api(self.stranger)
        for path in (f'deals/{deal.pk}/', f'follow-ups/{fu.pk}/', 'deals/', 'reports/sales/', 'crm/overview/'):
            self.assertIn(stranger.get(self.url(path)).status_code, (403, 404), path)
        # Their own business URL with our ids: not found.
        Subscription.objects.create(tenant=self.other_tenant, plan='scale', status='active')
        pipelines.ensure_defaults(self.other_business)
        self.assertEqual(stranger.get(self.url(f'deals/{deal.pk}/', self.other_business)).status_code, 404)
        self.assertEqual(stranger.post(self.url(f'deals/{deal.pk}/move/', self.other_business), {'stage': 1},
                                       format='json').status_code, 404)

    def test_cross_pipeline_stage_and_foreign_customer_are_refused(self):
        deal = self.deal()
        pipelines.ensure_defaults(self.other_business)
        foreign_stage = pipelines.default_pipeline(self.other_business).stages.first()
        with self.assertRaises(CrmError):
            deals.move_stage(deal, self.owner, foreign_stage.pk)
        foreign = Customer.objects.create(business=self.other_business, display_name='Theirs')
        with self.assertRaises(CrmError):
            self.deal(customer=foreign.pk)
        foreign_reason = LostReason.objects.filter(business=self.other_business).first()
        with self.assertRaises(CrmError):
            deals.lose(deal, self.owner, foreign_reason.pk)

    def test_department_restriction(self):
        kitchen = Department.objects.create(business=self.business, name='Kitchen')
        bar = Department.objects.create(business=self.business, name='Bar')
        DepartmentMembership.objects.create(department=kitchen, user=self.member)
        MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                    department_scope='SELECTED')
        theirs = self.deal(department=bar.pk)
        ours = self.deal(department=kitchen.pk, title='Ours')
        client = self.api(self.member)
        self.assertEqual(client.get(self.url(f'deals/{theirs.pk}/')).status_code, 404)
        self.assertEqual(client.post(self.url(f'deals/{theirs.pk}/lose/'), {'reason': self.reason().pk},
                                     format='json').status_code, 404)
        self.assertEqual([d['title'] for d in client.get(self.url('deals/')).json()['results']], ['Ours'])
        self.assertEqual(client.get(self.url(f'deals/{ours.pk}/')).status_code, 200)

    def test_staff_ai_tools_respect_the_members_scope(self):
        """Phase 2 fix: staff-facing AI tools used to read every lead in the business."""
        north = BusinessLocation.objects.create(business=self.business, name='North', is_primary=True)
        south = BusinessLocation.objects.create(business=self.business, name='South')
        acc = MemberAccess.objects.create(membership=TenantMembership.objects.get(tenant=self.tenant, user=self.member),
                                          location_scope='SELECTED')
        acc.locations.set([north])
        hidden, hidden_conv = self.capture(location=south, urgency='HIGH')
        context = ExecutionContext.for_user(self.member, self.business)
        out = engine.request(context, 'get_lead', {'lead_id': hidden.pk}).execution
        self.assertEqual((out.status, out.error_code), ('FAILED', 'not_found'))
        out = engine.request(context, 'get_interaction_history', {'conversation_id': hidden_conv.pk}).execution
        self.assertEqual(out.error_code, 'not_found')
        out = engine.request(context, 'list_leads_needing_attention', {}).execution
        self.assertNotIn(hidden.pk, [r['lead_id'] for r in out.result['data']['leads']])
        out = engine.request(context, 'get_business_summary', {}).execution
        self.assertEqual(out.result['data']['leads_captured'], 0)
        owner = engine.request(ExecutionContext.for_user(self.owner, self.business), 'get_business_summary', {}).execution
        self.assertEqual(owner.result['data']['leads_captured'], 1)

    def test_crm_ai_tools(self):
        lead, conversation = self.capture()
        deal = deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {'estimated_value': '100'})
        ctx = ExecutionContext.for_user(self.member, self.business)
        out = engine.request(ctx, 'get_sales_summary', {'days': 30}).execution
        self.assertEqual(out.status, 'COMPLETED', out.result)
        self.assertFalse(out.result['data']['values']['verified_revenue']['available'])
        out = engine.request(ctx, 'list_deals', {}).execution
        self.assertEqual([d['deal_id'] for d in out.result['data']['deals']], [deal.pk])
        out = engine.request(ctx, 'get_deal', {'deal_id': deal.pk}).execution
        self.assertNotIn('memories', out.result['data'])
        # When an AI agent asks, deal actions wait for a person by default.
        from .agents import registry as agent_registry
        agent = ExecutionContext.for_staff_agent(self.member, self.business, 'follow_up',
                                                 agent_registry.get('follow_up').tools)
        out = engine.request(agent, 'move_deal_stage', {'deal_id': deal.pk, 'stage': 'Qualified'}).execution
        self.assertEqual(out.status, 'AWAITING_APPROVAL')
        self.assertEqual(Deal.objects.get(pk=deal.pk).stage.name, 'New enquiry')
        # The customer-facing AI cannot use staff sales tools.
        receptionist = ExecutionContext.for_receptionist(conversation)
        self.assertEqual(engine.request(receptionist, 'list_deals', {}).execution.error_code, 'not_permitted')
        gaps = engine.request(receptionist, 'get_qualification_gaps', {}).execution
        self.assertIn('budget', gaps.result['data']['missing'])

    def test_customer_profile_shows_deals_and_timeline_but_merge_and_erase_cover_them(self):
        lead, _ = self.capture()
        deal = deals.convert_lead(self.business, self.owner, self.scope, lead.pk, {})
        followups.create(self.business, self.owner, self.scope, {'title': 'Call', 'due_at': self.due(1), 'deal': deal.pk})
        customer = lead.customer
        profile = self.api(self.owner).get(self.url(f'customers/{customer.pk}/')).json()
        self.assertEqual([d['id'] for d in profile['deals']], [deal.pk])
        types = {i['type'] for i in self.api(self.owner).get(self.url(f'customers/{customer.pk}/timeline/')).json()['items']}
        self.assertTrue({'deal', 'follow_up', 'lead'} <= types)
        other = Customer.objects.create(business=self.business, display_name='Dup')
        record = identity.merge(other, customer, self.owner, 'same person')
        self.assertEqual(Deal.objects.get(pk=deal.pk).customer_id, other.pk)
        identity.revert_merge(record, self.owner)
        self.assertEqual(Deal.objects.get(pk=deal.pk).customer_id, customer.pk)
        privacy.erase(Customer.objects.get(pk=customer.pk), self.owner)
        deal.refresh_from_db()
        self.assertEqual(deal.title, f'Deal {deal.pk}')
        self.assertFalse(FollowUp.objects.filter(customer=customer).exclude(title='Follow-up').exists())

    def test_a_business_with_deals_can_still_be_deleted_but_a_used_stage_cannot(self):
        deal = self.deal()
        deals.lose(deal, self.owner, self.reason().pk)
        self.deal(title='Open one')
        with self.assertRaises(Exception), transaction.atomic():
            self.stages['New enquiry'].delete()
        business_id = self.business.pk
        self.business.delete()
        self.assertFalse(Deal.objects.filter(business_id=business_id).exists())

    def test_planned_forecasting_is_not_offered(self):
        nav = navigation._ITEMS
        self.assertNotIn('sales_forecasting', [i[3] for i in nav])
