"""Production readiness audit (docs/PRODUCTION_READINESS_AUDIT.md, Audit B):
a route-by-route tenant isolation sweep.

The per-module test files each check isolation for the routes they add. This
file checks every route at once, so a route added later without a tenant
check fails here even if its own tests forgot to look. Routes are read from
the URL resolver, never listed by hand.

For every staff route under /api/receptionist/businesses/<pk>/ and every
account-level route of the older apps, a signed-in owner of a different
account calls it with every HTTP method:

1. against the victim's business, with the victim's real object ids;
2. against the attacker's own business, with the victim's object ids
   (object-level checks: an id from another business must not resolve);
3. anonymously.

A 2xx answer is a leak. A 5xx answer is reported too: an unhandled error on
a foreign id is a defect even when it leaks nothing.
"""
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.urls import get_resolver
from django.urls.resolvers import URLPattern, URLResolver
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import IntegrationConfig, Tenant, TenantMembership
from campaign.models import Campaign
from daleai.models import DaleAction, DaleConfiguration, DaleInsight, DaleLearning, DaleMetric
from interaction.models import Interaction, MeetingBooking
from interaction.outbound_webhook_models import OutboundWebhook
from lead.models import Lead

from .models import (Business, CapturedLead, Channel, ChatbotPersona, ChatConversation, ChatMessage, Customer,
                     CustomerContact, CustomerMemory, CustomerMerge, CustomerRequest, Deal, Department,
                     DepartmentMembership, FollowUp, KnowledgeChunk, KnowledgeConflict, KnowledgeEntry,
                     KnowledgeGap, KnowledgeSource, MessageAttachment, Order, OrderLine, Pipeline, PipelineStage,
                     PublicImage, Reservation, ToolExecution, WaitlistEntry, DiningSession, KitchenStation,
                     RestaurantClosure, BusinessLocation, ContactVerification)
from .test_platform import PlatformTestCase
from .test_restaurant import Fixture, future_day

METHODS = ('get', 'post', 'put', 'patch', 'delete')
# Public by design: the website widget reads each bot's name, tone,
# languages and greeting for any visitor (ChatbotPersonaSerializer exposes
# nothing else). Any other public route must be added here deliberately.
PUBLIC_READS = (re.compile(r'/businesses/\d+/(bots/|bots/\d+/|persona/)$'),)
# The widget saying "I loaded on this site" (install_watch.py): anyone may
# send it, it always answers 204 with no body, and only the business's own
# website Origin is recorded.
PUBLIC_WRITES = (re.compile(r'/businesses/\d+/widget-seen/$'),)
_GROUP = re.compile(r'\(\?P<(?P<name>[a-z_]+)>')


def _walk(patterns, prefix=''):
    for p in patterns:
        regex = p.pattern.regex.pattern.lstrip('^')
        if regex.endswith('\\Z'):
            regex = regex[:-2]
        if isinstance(p, URLResolver):
            yield from _walk(p.url_patterns, prefix + regex)
        elif isinstance(p, URLPattern):
            yield prefix + regex.rstrip('$')


def _fill(regex, values):
    """Turn a route regex into a concrete path. Named groups take the value
    for their name (or the first literal of an alternation); returns None
    when a group has no value."""
    out, i = [], 0
    while True:
        m = _GROUP.search(regex, i)
        if not m:
            out.append(regex[i:])
            break
        out.append(regex[i:m.start()])
        depth, j = 1, m.end()
        while depth:
            depth += {'(': 1, ')': -1}.get(regex[j], 0) if regex[j - 1] != '\\' else 0
            j += 1
        body = regex[m.end():j - 1]
        name = m.group('name')
        if name in values:
            out.append(str(values[name]))
        elif re.fullmatch(r'[a-z]+(\|[a-z]+)+', body):
            out.append(body.split('|')[0])
        else:
            return None
        i = j
    path = ''.join(out).replace('\\.', '.').replace('\\-', '-')
    if any(c in path for c in '()[]*+?^$\\'):
        return None
    return '/' + path


class TenantIsolationSweep(PlatformTestCase):

    def setUp(self):
        super().setUp()
        # Nothing may leave the process: every outbound HTTP call fails.
        for target in ('requests.Session.request', 'requests.request'):
            p = patch(target, side_effect=AssertionError('outbound HTTP in an isolation test'))
            p.start()
            self.addCleanup(p.stop)
        self.subscribe('enterprise')
        f = Fixture().build(self.business, self.owner)
        self.business = Business.objects.get(pk=self.business.pk)
        b, t = self.business, self.tenant
        day = future_day()
        now = timezone.now()

        customer = Customer.objects.create(business=b, display_name='Grace')
        other_customer = Customer.objects.create(business=b, display_name='Grace 2')
        contact = CustomerContact.objects.create(business=b, customer=customer, kind='EMAIL',
                                                 value='grace@example.com', normalized='grace@example.com')
        memory = CustomerMemory.objects.create(business=b, customer=customer, key='diet', fact='vegetarian')
        merge = CustomerMerge.objects.create(business=b, survivor=customer, merged=other_customer)
        verification = ContactVerification.objects.create(
            business=b, customer=customer, contact=contact, channel_type='EMAIL', code_hash='x', token_hash='y',
            expires_at=now + timedelta(hours=1))
        pipeline = Pipeline.objects.create(business=b, name='Sales')
        stage = PipelineStage.objects.create(pipeline=pipeline, name='New')
        deal = Deal.objects.create(business=b, title='Catering', pipeline=pipeline, stage=stage, customer=customer)
        follow_up = FollowUp.objects.create(business=b, title='Call back', due_at=now + timedelta(days=1))
        message = ChatMessage.objects.create(conversation=self.conversation, role='user', text='hello')
        lead = CapturedLead.objects.create(business=b, conversation=self.conversation)
        attachment = MessageAttachment.objects.create(business=b, message=message, filename='a.pdf',
                                                      content_type='application/pdf')
        source = KnowledgeSource.objects.create(business=b)
        source_b = KnowledgeSource.objects.create(business=b)
        entry = KnowledgeEntry.objects.create(business=b, source=source, kind='FAQ', title='Hours')
        chunk = KnowledgeChunk.objects.create(business=b, source=source, text='We open at 9', embedding=[0.0])
        gap = KnowledgeGap.objects.create(business=b, representative_question='Parking?', embedding=[0.0])
        conflict = KnowledgeConflict.objects.create(business=b, kind='HOURS', subject='hours', source_a=source,
                                                    source_b=source_b, fingerprint='fp')
        request = CustomerRequest.objects.create(business=b, reference='REQ1', kind='ENQUIRY')
        channel = Channel.objects.create(business=b, channel_type='EMAIL', provider='mailgun', name='Mail')
        image = PublicImage.objects.create(business=b, role='ITEM', file='x.png', content_type='image/png')
        location = BusinessLocation.objects.filter(business=b).first()
        department = Department.objects.create(business=b, name='Kitchen')
        DepartmentMembership.objects.create(department=department, user=self.member)
        membership = TenantMembership.objects.get(tenant=t, user=self.member)
        execution = ToolExecution.objects.create(tenant=t, business=b, tool='create_follow_up', risk='LOW',
                                                 actor='STAFF', idempotency_key='k')
        reservation = Reservation.objects.create(
            business=b, reference='RES1', date=day, start_at=now + timedelta(days=3),
            end_at=now + timedelta(days=3, hours=2), party_size=2, name='Grace')
        waitlist = WaitlistEntry.objects.create(business=b, name='Sam', party_size=2, date=day)
        session = DiningSession.objects.create(business=b, party_size=2, seated_at=now,
                                               expected_end_at=now + timedelta(hours=1))
        station = KitchenStation.objects.create(business=b, name='Grill')
        closure = RestaurantClosure.objects.create(business=b, date=day + timedelta(days=30))
        order = Order.objects.create(business=b, number=1, reference='ORD1', order_type='TAKEAWAY', currency='UGX')
        line = OrderLine.objects.create(business=b, order=order, name='Burger', unit_price='25000', quantity=1,
                                        line_total='25000')

        from .models import InstallInvite
        invite = InstallInvite.objects.create(business=b, created_by=self.owner, email='web@example.com')
        self.values = {
            'invite_id': invite.pk, 'pk': b.pk, 'agent_id': 'receptionist', 'tool_id': 'create_follow_up', 'provider': 'groq',
            'task': 'chat', 'capability_id': 'restaurant_operations', 'op': 'cancel',
            'customer_id': customer.pk, 'contact_id': contact.pk, 'memory_id': memory.pk, 'merge_id': merge.pk,
            'verification_id': verification.pk, 'pipeline_id': pipeline.pk, 'deal_id': deal.pk,
            'fid': follow_up.pk, 'conversation_id': self.conversation.pk, 'message_id': message.pk,
            'lead_id': lead.pk, 'attachment_id': attachment.pk, 'source_id': source.pk, 'entry_id': entry.pk,
            'chunk_id': chunk.pk, 'gap_id': gap.pk, 'conflict_id': conflict.pk, 'request_id': request.pk,
            'channel_id': channel.pk, 'image_id': image.pk, 'location_id': location.pk,
            'department_id': department.pk, 'user_id': self.member.pk, 'membership_id': membership.pk,
            'execution_id': execution.pk, 'bot_id': self.persona.pk, 'res_id': reservation.pk,
            'session_id': session.pk, 'station_id': station.pk, 'closure_id': closure.pk, 'order_id': order.pk,
            'line_id': line.pk, 'table_id': f.t1.pk, 'area_id': f.area.pk, 'combo_id': f.combo.pk,
            'period_id': f.lunch.pk, 'menu_id': f.menu.pk, 'category_id': f.mains.pk, 'item_id': f.burger.pk,
            'group_id': f.size.pk,
        }
        # The older account-level apps.
        old_lead = Lead.objects.create(tenant=t, email='old@example.com')
        self.account_values = {
            'tenant_id': t.pk,
            'lead': old_lead.pk,
            'campaign': Campaign.objects.create(tenant=t, name='Spring', primary_channel='email').pk,
            'interaction': Interaction.objects.create(lead=old_lead, direction='inbound', channel='email',
                                                      message_text='hi').pk,
            'meeting': MeetingBooking.objects.create(
                lead=old_lead, tenant=t, title='Demo', meeting_datetime=now, attendee_email='a@example.com',
                attendee_name='A', host_email='h@example.com', calendar_provider='google', calendar_event_id='e',
                calendar_link='https://example.com').pk,
            'webhook': OutboundWebhook.objects.create(tenant=t, url='https://example.com/h', event='lead.created').pk,
            'insight': DaleInsight.objects.create(tenant=t, insight_type='lead', priority='high', title='T',
                                                  message='M').pk,
            'action': DaleAction.objects.create(tenant=t, action_type='email').pk,
            'learning': DaleLearning.objects.create(tenant=t, learning_type='x', recommendation_data={},
                                                    actual_outcome={}).pk,
            'config': DaleConfiguration.objects.get_or_create(tenant=t)[0].pk,
            'metric': DaleMetric.objects.create(tenant=t, metric_type='x', value=1, unit='n', period_start=now,
                                                period_end=now).pk,
            'integration': IntegrationConfig.objects.create(tenant=t, name='hubspot').pk,
        }
        # The attacker: owner of another account with its own business.
        self.attacker = self.stranger
        Business.objects.filter(pk=self.other_business.pk).update(industry='restaurant', status='LIVE')

    # ── helpers ───────────────────────────────────────────────────────────

    def business_routes(self):
        routes = []
        for regex in _walk(get_resolver().url_patterns):
            if 'businesses/(?P<pk>' in regex and '(?P<format>' not in regex:
                routes.append(regex)
        return sorted(set(routes))

    def call(self, client, path):
        results = {}
        for method in METHODS:
            response = getattr(client, method)(path, {}, format='json')
            results[method] = response.status_code
        return results

    def sweep(self, client, paths):
        leaks, errors = [], []
        for path in paths:
            for method, status in self.call(client, path).items():
                public = (method == 'get' and any(p.search(path) for p in PUBLIC_READS)) or (
                    method == 'post' and any(p.search(path) for p in PUBLIC_WRITES))
                if 200 <= status < 300 and not public:
                    leaks.append(f'{method.upper()} {path} -> {status}')
                elif status >= 500:
                    errors.append(f'{method.upper()} {path} -> {status}')
        return leaks, errors

    # ── tests ─────────────────────────────────────────────────────────────

    def test_the_sweep_covers_the_business_api(self):
        routes = self.business_routes()
        unfilled = [r for r in routes if _fill(r, self.values) is None]
        self.assertEqual(unfilled, [], 'routes the sweep cannot build a path for; add their parameter')
        self.assertGreater(len(routes), 150)

    def test_another_account_cannot_reach_a_business_or_its_records(self):
        client = APIClient()
        client.force_authenticate(self.attacker)
        paths = [_fill(r, self.values) for r in self.business_routes()]
        leaks, errors = self.sweep(client, paths)
        self.assertEqual(leaks, [], 'cross-tenant access')
        self.assertEqual(errors, [], 'server errors on a foreign business')

    def test_an_id_from_another_business_does_not_resolve_inside_your_own(self):
        client = APIClient()
        client.force_authenticate(self.attacker)
        own = dict(self.values, pk=self.other_business.pk)
        paths = []
        for regex in self.business_routes():
            names = set(_GROUP.findall(regex)) - {'pk'}
            # Routes whose only parameters are names, not record ids, have
            # nothing to resolve across businesses.
            if names - {'agent_id', 'tool_id', 'provider', 'task', 'capability_id', 'op', 'outcome', 'decision',
                        'role'}:
                paths.append(_fill(regex, own))
        leaks, errors = self.sweep(client, paths)
        self.assertEqual(leaks, [], 'a foreign record id resolved inside the attacker\'s own business')
        self.assertEqual(errors, [], 'server errors on a foreign record id')

    def test_anonymous_callers_get_nothing(self):
        paths = [_fill(r, self.values) for r in self.business_routes()]
        leaks, errors = self.sweep(APIClient(), paths)
        self.assertEqual(leaks, [])
        self.assertEqual(errors, [])

    def test_account_level_records_of_another_account_are_out_of_reach(self):
        v = self.account_values
        paths = [
            f'/api/auth/tenants/{v["tenant_id"]}/team/', f'/api/auth/tenants/{v["tenant_id"]}/team/invite/',
            f'/api/auth/integrations/{v["integration"]}/',
            f'/api/leads/{v["lead"]}/', f'/api/leads/{v["lead"]}/verify_email/',
            f'/api/campaigns/{v["campaign"]}/', f'/api/campaigns/{v["campaign"]}/leads/',
            f'/api/campaigns/{v["campaign"]}/add-leads/', f'/api/campaigns/{v["campaign"]}/start/',
            f'/api/campaigns/{v["campaign"]}/pause/', f'/api/campaigns/{v["campaign"]}/sequence/',
            f'/api/interactions/{v["interaction"]}/', f'/api/interactions/meetings/{v["meeting"]}/',
            f'/api/interactions/outbound_webhooks/{v["webhook"]}/',
            f'/api/dale/insights/{v["insight"]}/', f'/api/dale/insights/{v["insight"]}/dismiss/',
            f'/api/dale/insights/{v["insight"]}/mark_read/', f'/api/dale/insights/{v["insight"]}/mark_actioned/',
            f'/api/dale/actions/{v["action"]}/', f'/api/dale/learning/{v["learning"]}/',
            f'/api/dale/config/{v["config"]}/', f'/api/dale/config/{v["config"]}/toggle_feature/',
            f'/api/dale/metrics/{v["metric"]}/',
        ]
        client = APIClient()
        client.force_authenticate(self.attacker)
        leaks, errors = self.sweep(client, paths)
        self.assertEqual(leaks, [], 'cross-account access in the older apps')
        self.assertEqual(errors, [])
        # And the lists the attacker can open hold none of the victim's rows.
        for path, key in (('/api/leads/', 'lead'), ('/api/campaigns/', 'campaign'),
                          ('/api/interactions/', 'interaction'), ('/api/dale/insights/', 'insight'),
                          ('/api/dale/actions/', 'action'), ('/api/auth/integrations/', 'integration')):
            response = client.get(path)
            if response.status_code == 200:
                body = response.json()
                rows = body.get('results', body) if isinstance(body, dict) else body
                ids = {row.get('id') for row in rows if isinstance(row, dict)}
                self.assertNotIn(v[key], ids, path)

    def test_positive_control_the_owner_reaches_the_same_paths(self):
        """Proves the sweep's paths are real: the victim's own owner gets 200
        on most of the same GETs, so the 403/404s above come from tenant
        checks, not from malformed URLs."""
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(self.owner)
        ok, server_errors, total, misses = 0, [], 0, []
        for regex in self.business_routes():
            path = _fill(regex, self.values)
            response = client.get(path)
            total += 1
            if response.status_code in (200, 405):     # 405: resolved, but not a GET route
                ok += 1
            elif response.status_code != 400:              # 400: resolved, query parameters needed
                misses.append(f'GET {path} -> {response.status_code}')
            if response.status_code >= 500:
                server_errors.append(f'GET {path} -> {response.status_code}')
        self.assertEqual(server_errors, [])
        self.assertGreater(ok, total * 0.9, f'only {ok} of {total} owner GETs resolved')
