"""
CRM and sales API (LeadGenius 3.0 Phase 2 / Milestone 8), mixed into
BusinessViewSet. Routes under /api/receptionist/businesses/{id}/ - see
docs/CRM.md for the full table.

Who may do what:
* Anyone on the team, within their location/department scope: see, create
  and work deals (edit, move stage, win, lose, notes), convert leads, and
  create, edit, complete and cancel follow-ups.
* OWNER/ADMIN only: pipelines, stages, lost reasons and alert settings;
  reopening closed deals; deleting deals.
Capabilities: deal_management (deals, pipelines, conversion),
follow_ups (follow-ups and alerts), sales_reports, multiple_pipelines.
"""
from functools import wraps

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from .crm import CrmError, alerts, deals as crm_deals, followups, pipelines, reports, templates
from .models import CrmAlert, CrmSettings, Deal, Pipeline
from .platform import access, entitlements

CURATOR_ONLY = 'Only the business owner or an admin can do this.'
BOARD_LIMIT = 500
PAGE_SIZE_MAX = 200


def _err(message, code='invalid', http=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'error': message, 'code': code, **extra}, status=http)


def crm_errors(view):
    @wraps(view)
    def wrapper(self, request, *args, **kwargs):
        try:
            return view(self, request, *args, **kwargs)
        except CrmError as e:
            body = {'error': e.message, 'code': e.code, **e.extra}
            if e.fields:
                body['fields'] = e.fields
            return Response(body, status=e.status)
    return wrapper


def _team(business):
    from accounts.models import TenantMembership
    ids = set(TenantMembership.objects.filter(tenant_id=business.tenant_id, is_active=True)
              .values_list('user_id', flat=True)) | {business.tenant.owner_id}
    return [{'id': u.pk, 'name': (u.get_full_name() or u.username).strip()}
            for u in get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('first_name', 'username')]


def _settings_dict(s):
    return {'overdue_alerts': s.overdue_alerts, 'escalate_after_hours': s.escalate_after_hours,
            'daily_summary': s.daily_summary, 'daily_summary_hour': s.daily_summary_hour, 'currency': s.currency}


def _page(request, default=50):
    try:
        page = max(1, int(request.query_params.get('page', 1)))
        size = min(PAGE_SIZE_MAX, max(1, int(request.query_params.get('page_size', default))))
    except ValueError:
        raise CrmError('page and page_size must be numbers.')
    return page, size


class CrmActions:

    # ── context ───────────────────────────────────────────────────────────

    def _crm(self, capability='deal_management'):
        business = self.get_object()
        entitlements.require(business, capability)
        return business, access.scope_for(self.request.user, business)

    def _curator_only(self, scope):
        if not scope.is_manager_role:
            raise CrmError(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)

    def _deal(self, business, scope, deal_id):
        return get_object_or_404(Deal.objects.filter(scope.records_q(), business=business)
                                 .select_related('stage', 'pipeline', 'customer', 'assigned_to', 'lost_reason'),
                                 pk=deal_id)

    def _follow_up(self, business, scope, fid):
        return get_object_or_404(followups.visible(business, scope)
                                 .select_related('assigned_to', 'customer', 'deal', 'completed_by'), pk=fid)

    # ── configuration ─────────────────────────────────────────────────────

    @action(detail=True, methods=['get'], url_path='crm/overview')
    @crm_errors
    def crm_overview(self, request, pk=None):
        """Everything the Sales pages need to start: pipelines with stages
        and open-deal counts, lost reasons, templates, settings, team."""
        business, scope = self._crm()
        pipelines.ensure_defaults(business)
        qs = business.pipelines.prefetch_related('stages')
        if not scope.is_manager_role:
            qs = qs.filter(status='ACTIVE')
        counts = dict(Deal.objects.filter(scope.records_q(), business=business, status='OPEN')
                      .values_list('stage').annotate(n=Count('id')))
        settings = CrmSettings.objects.filter(business=business).first() or CrmSettings(business=business)
        ev = entitlements.Evaluator(business)
        return Response({
            'pipelines': [pipelines.pipeline_dict(p, counts=counts) for p in qs],
            'lost_reasons': [{'id': r.id, 'label': r.label, 'is_active': r.is_active, 'requires_note': r.requires_note}
                             for r in business.lost_reasons.all()],
            'templates': templates.catalogue(),
            'settings': _settings_dict(settings),
            'team': _team(business),
            'can_manage': scope.is_manager_role,
            'capabilities': {c: ev.allowed(c) and ev.active(c)
                             for c in ('multiple_pipelines', 'follow_ups', 'sales_reports')},
            'follow_up_counts': followups.counts(business, scope, request.user),
        })

    @action(detail=True, methods=['post'], url_path='crm/pipelines')
    @crm_errors
    def crm_create_pipeline(self, request, pk=None):
        business, scope = self._crm()
        self._curator_only(scope)
        pipelines.ensure_defaults(business)
        if business.pipelines.filter(status='ACTIVE').exists():
            entitlements.require(business, 'multiple_pipelines')
        d = request.data
        p = pipelines.create_pipeline(business, request.user, d.get('name'), d.get('description', ''),
                                      d.get('template') or 'general', d.get('stages'))
        return Response(pipelines.pipeline_dict(p), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch'], url_path=r'crm/pipelines/(?P<pipeline_id>[0-9]+)')
    @crm_errors
    def crm_update_pipeline(self, request, pk=None, pipeline_id=None):
        business, scope = self._crm()
        self._curator_only(scope)
        p = get_object_or_404(Pipeline, pk=pipeline_id, business=business)
        if request.data.get('status') == 'ACTIVE' and p.status != 'ACTIVE':
            entitlements.require(business, 'multiple_pipelines')
        return Response(pipelines.pipeline_dict(pipelines.update_pipeline(p, dict(request.data))))

    @action(detail=True, methods=['put'], url_path=r'crm/pipelines/(?P<pipeline_id>[0-9]+)/stages')
    @crm_errors
    def crm_set_stages(self, request, pk=None, pipeline_id=None):
        business, scope = self._crm()
        self._curator_only(scope)
        p = get_object_or_404(Pipeline, pk=pipeline_id, business=business)
        pipelines.set_stages(p, request.data.get('stages'))
        return Response(pipelines.pipeline_dict(Pipeline.objects.get(pk=p.pk)))

    @action(detail=True, methods=['put'], url_path='crm/lost-reasons')
    @crm_errors
    def crm_set_lost_reasons(self, request, pk=None):
        business, scope = self._crm()
        self._curator_only(scope)
        pipelines.ensure_defaults(business)
        pipelines.set_lost_reasons(business, request.data.get('reasons'))
        return Response({'lost_reasons': [{'id': r.id, 'label': r.label, 'is_active': r.is_active,
                                           'requires_note': r.requires_note} for r in business.lost_reasons.all()]})

    @action(detail=True, methods=['patch'], url_path='crm/settings')
    @crm_errors
    def crm_settings(self, request, pk=None):
        business, scope = self._crm('follow_ups')
        self._curator_only(scope)
        s, _ = CrmSettings.objects.get_or_create(business=business)
        d = request.data
        unknown = set(d) - {'overdue_alerts', 'escalate_after_hours', 'daily_summary', 'daily_summary_hour', 'currency'}
        if unknown:
            raise CrmError(f'Unknown fields: {", ".join(sorted(unknown))}.')
        for f in ('overdue_alerts', 'daily_summary'):
            if f in d:
                if not isinstance(d[f], bool):
                    raise CrmError('Use true or false.', fields={f: 'Invalid.'})
                setattr(s, f, d[f])
        if 'escalate_after_hours' in d:
            v = d['escalate_after_hours']
            if v not in (None, '') and (not str(v).isdigit() or not 1 <= int(v) <= 720):
                raise CrmError('Escalate after 1 to 720 hours, or leave it empty for no escalation.',
                               fields={'escalate_after_hours': 'Invalid.'})
            s.escalate_after_hours = int(v) if v not in (None, '') else None
        if 'daily_summary_hour' in d:
            v = d['daily_summary_hour']
            if not str(v).isdigit() or not 0 <= int(v) <= 23:
                raise CrmError('Choose an hour from 0 to 23.', fields={'daily_summary_hour': 'Invalid.'})
            s.daily_summary_hour = int(v)
        if 'currency' in d:
            s.currency = crm_deals._currency(d['currency'])
        s.save()
        return Response(_settings_dict(s))

    # ── deals ─────────────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'post'], url_path='deals')
    @crm_errors
    def crm_deals(self, request, pk=None):
        business, scope = self._crm()
        if request.method == 'POST':
            deal = crm_deals.create_deal(business, request.user, scope, dict(request.data))
            return Response(crm_deals.deal_dict(deal, detail=True), status=status.HTTP_201_CREATED)
        p = request.query_params
        qs = Deal.objects.filter(scope.records_q(), business=business).select_related(
            'stage', 'pipeline', 'customer', 'assigned_to', 'lost_reason')
        if p.get('pipeline', '').isdigit():
            qs = qs.filter(pipeline_id=int(p['pipeline']))
        if p.get('status') in ('OPEN', 'WON', 'LOST'):
            qs = qs.filter(status=p['status'])
        for param, field in (('stage', 'stage_id'), ('customer', 'customer_id'), ('location', 'business_location_id'),
                             ('department', 'department_id'), ('lead', 'lead_id')):
            if p.get(param, '').isdigit():
                qs = qs.filter(**{field: int(p[param])})
        if p.get('assigned') == 'me':
            qs = qs.filter(assigned_to=request.user)
        elif p.get('assigned') == 'unassigned':
            qs = qs.filter(assigned_to__isnull=True)
        elif p.get('assigned', '').isdigit():
            qs = qs.filter(assigned_to_id=int(p['assigned']))
        q = (p.get('q') or '').strip()
        if q:
            qs = qs.filter(Q(title__icontains=q) | Q(customer__display_name__icontains=q))
        if p.get('view') == 'board':
            rows = list(qs.order_by('stage__position', '-updated_at')[:BOARD_LIMIT + 1])
            return Response({'results': [crm_deals.deal_dict(d) for d in rows[:BOARD_LIMIT]],
                             'truncated': len(rows) > BOARD_LIMIT})
        page, size = _page(request)
        total = qs.count()
        rows = qs.order_by('-updated_at')[(page - 1) * size: page * size]
        return Response({'count': total, 'page': page, 'page_size': size,
                         'results': [crm_deals.deal_dict(d) for d in rows]})

    @action(detail=True, methods=['get', 'patch', 'delete'], url_path=r'deals/(?P<deal_id>[0-9]+)')
    @crm_errors
    def crm_deal(self, request, pk=None, deal_id=None):
        business, scope = self._crm()
        deal = self._deal(business, scope, deal_id)
        if request.method == 'DELETE':
            self._curator_only(scope)
            crm_deals.delete_deal(deal, request.user)
            return Response(status=status.HTTP_204_NO_CONTENT)
        if request.method == 'PATCH':
            deal = crm_deals.update_deal(deal, request.user, scope, dict(request.data))
            deal = self._deal(business, scope, deal.pk)
        data = crm_deals.deal_dict(deal, detail=True)
        data['follow_ups'] = [followups.follow_up_dict(f) for f in
                              followups.visible(business, scope).filter(deal=deal)
                              .select_related('assigned_to', 'customer', 'deal', 'completed_by').order_by('status', 'due_at')[:50]]
        data['can_manage'] = scope.is_manager_role
        return Response(data)

    @action(detail=True, methods=['post'], url_path=r'deals/(?P<deal_id>[0-9]+)/move')
    @crm_errors
    def crm_move_deal(self, request, pk=None, deal_id=None):
        business, scope = self._crm()
        deal = self._deal(business, scope, deal_id)
        d = request.data
        deal = crm_deals.move_stage(deal, request.user, d.get('stage'), d.get('from_stage'), d.get('version'))
        return Response(crm_deals.deal_dict(self._deal(business, scope, deal.pk)))

    @action(detail=True, methods=['post'], url_path=r'deals/(?P<deal_id>[0-9]+)/(?P<outcome>win|lose|reopen)')
    @crm_errors
    def crm_close_deal(self, request, pk=None, deal_id=None, outcome=None):
        business, scope = self._crm()
        deal = self._deal(business, scope, deal_id)
        d = request.data
        if outcome == 'win':
            crm_deals.win(deal, request.user, d.get('won_value'), d.get('stage'), d.get('note', ''))
        elif outcome == 'lose':
            crm_deals.lose(deal, request.user, d.get('reason'), d.get('note', ''), d.get('stage'))
        else:
            self._curator_only(scope)
            crm_deals.reopen(deal, request.user, d.get('stage'))
        return Response(crm_deals.deal_dict(self._deal(business, scope, deal.pk), detail=True))

    @action(detail=True, methods=['post'], url_path=r'deals/(?P<deal_id>[0-9]+)/notes')
    @crm_errors
    def crm_deal_note(self, request, pk=None, deal_id=None):
        business, scope = self._crm()
        deal = self._deal(business, scope, deal_id)
        a = crm_deals.add_note(deal, request.user, request.data.get('text'), request.data.get('kind', 'NOTE'))
        return Response(crm_deals.activity_dict(a), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path=r'deals/(?P<deal_id>[0-9]+)/contacts')
    @crm_errors
    def crm_deal_contact(self, request, pk=None, deal_id=None):
        business, scope = self._crm()
        deal = self._deal(business, scope, deal_id)
        crm_deals.add_contact(deal, request.user, scope, request.data.get('customer'), request.data.get('role', ''))
        return Response(crm_deals.deal_dict(deal, detail=True), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path=r'leads/(?P<lead_id>[0-9]+)/convert')
    @crm_errors
    def crm_convert_lead(self, request, pk=None, lead_id=None):
        business, scope = self._crm()
        data = {k: v for k, v in request.data.items() if k in crm_deals.EDITABLE - {'version'}}
        deal = crm_deals.convert_lead(business, request.user, scope, lead_id, data)
        return Response(crm_deals.deal_dict(self._deal(business, scope, deal.pk), detail=True),
                        status=status.HTTP_201_CREATED)

    # ── follow-ups ────────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'post'], url_path='follow-ups')
    @crm_errors
    def crm_follow_ups(self, request, pk=None):
        business, scope = self._crm('follow_ups')
        if request.method == 'POST':
            fu = followups.create(business, request.user, scope, dict(request.data))
            return Response(followups.follow_up_dict(self._follow_up(business, scope, fu.pk)),
                            status=status.HTTP_201_CREATED)
        qs = followups.queue(business, scope, request.user, request.query_params)
        page, size = _page(request)
        total = qs.count()
        return Response({'count': total, 'page': page, 'page_size': size,
                         'results': [followups.follow_up_dict(f) for f in qs[(page - 1) * size: page * size]],
                         'counts': followups.counts(business, scope, request.user)})

    @action(detail=True, methods=['get', 'patch'], url_path=r'follow-ups/(?P<fid>[0-9]+)')
    @crm_errors
    def crm_follow_up(self, request, pk=None, fid=None):
        business, scope = self._crm('follow_ups')
        fu = self._follow_up(business, scope, fid)
        if request.method == 'PATCH':
            followups.update(fu, request.user, scope, dict(request.data))
            fu = self._follow_up(business, scope, fid)
        return Response(followups.follow_up_dict(fu))

    @action(detail=True, methods=['post'], url_path=r'follow-ups/(?P<fid>[0-9]+)/(?P<op>complete|cancel)')
    @crm_errors
    def crm_follow_up_close(self, request, pk=None, fid=None, op=None):
        business, scope = self._crm('follow_ups')
        fu = self._follow_up(business, scope, fid)
        nxt = None
        if op == 'complete':
            fu, nxt = followups.complete(fu, request.user, scope, request.data.get('notes', ''),
                                         request.data.get('next'))
        else:
            followups.cancel(fu, request.user)
        body = followups.follow_up_dict(self._follow_up(business, scope, fid))
        if nxt is not None:
            body['next'] = followups.follow_up_dict(self._follow_up(business, scope, nxt.pk))
        return Response(body)

    @action(detail=True, methods=['get', 'post'], url_path='crm/alerts')
    @crm_errors
    def crm_alerts(self, request, pk=None):
        """The signed-in person's own alerts (the in-app copy). POST {ids} or
        {all: true} marks them read."""
        business, scope = self._crm('follow_ups')
        mine = CrmAlert.objects.filter(business=business, user=request.user)
        if request.method == 'POST':
            target = mine.filter(read_at__isnull=True)
            if request.data.get('all') is not True:
                ids = request.data.get('ids')
                if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
                    raise CrmError('Give ids (a list of numbers) or all: true.', fields={'ids': 'Invalid.'})
                target = target.filter(pk__in=ids)
            target.update(read_at=timezone.now())
        visible = [a for a in mine.select_related('follow_up')[:100]
                   if a.follow_up is None or scope.can_see(a.follow_up)]
        return Response({'unread': sum(1 for a in visible if a.read_at is None),
                         'results': [alerts.alert_dict(a) for a in visible]})

    # ── reports ───────────────────────────────────────────────────────────

    @action(detail=True, methods=['get'], url_path='reports/sales')
    @crm_errors
    def crm_sales_report(self, request, pk=None):
        business, scope = self._crm('sales_reports')
        return Response(reports.sales_report(business, scope, request.query_params))


