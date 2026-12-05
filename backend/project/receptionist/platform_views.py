"""
Business platform endpoints (Milestone 6), mixed into BusinessViewSet so
they share its tenant-scoped get_object(). See docs/PLATFORM.md.

    GET    businesses/{id}/workspace/                      plan, capabilities, navigation, scope, setup   members
    GET    businesses/{id}/dashboard/                      dashboard widgets from real records             members
    PATCH  businesses/{id}/capabilities/{capability}/      switch a feature the business may turn off      owner/admin
    GET    businesses/{id}/locations/                      locations (a restricted member: theirs)         members
    POST   businesses/{id}/locations/                      add a location (2nd+: plan + billing check)     owner/admin
    PATCH  businesses/{id}/locations/{loc}/                edit / make main / deactivate / reactivate      owner/admin
    DELETE businesses/{id}/locations/{loc}/                only when nothing is linked to it               owner/admin
    GET    businesses/{id}/departments/                    departments and their members                   members
    POST   businesses/{id}/departments/                    add a department                                owner/admin
    PATCH  businesses/{id}/departments/{dep}/              edit                                            owner/admin, its managers
    DELETE businesses/{id}/departments/{dep}/              only when nothing is assigned to it             owner/admin
    POST   businesses/{id}/departments/{dep}/members/      add a member (managers: members only)           owner/admin, its managers
    PATCH|DELETE .../departments/{dep}/members/{user}/     change role / remove                            owner/admin, its managers
    GET    businesses/{id}/team/access/                    who may see which locations/departments         owner/admin
    PATCH  businesses/{id}/team/access/{membership}/       restrict / unrestrict a member                  owner/admin
    GET|PUT businesses/{id}/onboarding/                    progressive setup answers                       members / owner/admin
    GET    businesses/{id}/requests/                       reservation / appointment requests              members
    PATCH  businesses/{id}/requests/{lead}/                mark confirmed / declined by the team           members who can see it
    PATCH  businesses/{id}/leads/{lead}/placement/         put a lead at a location / in a department      members who can see it
    PATCH  businesses/{id}/conversations/{c}/placement/    the same for a conversation                     members who can see it

Everything is decided here from the signed-in user: roles (receptionist/roles.py),
scope (platform/access.py) and entitlements (platform/entitlements.py).
"""
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import roles, tasks
from .agents import config as agent_config
from .agents import industries
from .knowledge import entries as knowledge_entries
from .knowledge import indexing as knowledge_indexing
from .models import (
    AgentSetting, AISettingsChange, BusinessCapabilitySetting, BusinessLocation, CapturedLead, ChatConversation,
    Department, DepartmentMembership, KnowledgeEntry, LeadNote, MemberAccess, PushSubscription,
)
from .platform import access, capabilities, dashboard, enforcement, entitlements, navigation, onboarding

NOT_ALLOWED = 'Only the business owner or an admin can change this.'
_ENTRIES_KEY = '_entries'
_DAY_ORDER = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')


def _bad(message, fields=None):
    body = {'error': message}
    if fields:
        body['fields'] = fields
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


def _forbidden(message=NOT_ALLOWED):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _conflict(message):
    return Response({'error': message}, status=status.HTTP_409_CONFLICT)


def _person(user):
    if user is None:
        return None
    full = f'{user.first_name} {user.last_name}'.strip()
    return {'id': user.pk, 'name': full or user.username, 'username': user.username}


def _location_billing(tenant):
    """What a location status change did to billing: nothing, by design. A paying
    account keeps its billed location count when a location is made inactive
    (no automatic credit), and reusing that paid slot later costs nothing."""
    sub = getattr(tenant, 'subscription', None)
    if not sub or sub.status != 'active':
        return None
    active = entitlements.billable_locations(tenant)
    note = ''
    if active < sub.location_count:
        note = (f'Your plan still covers {sub.location_count} locations and {active} are in use. Billing does not '
                f'change automatically; contact support to lower the number of billed locations.')
    return {'billed_locations': sub.location_count, 'active_locations': active, 'note': note}


def _location_dict(loc, brief=False):
    data = {'id': loc.pk, 'name': loc.name, 'kind': loc.kind, 'city': loc.city, 'status': loc.status,
            'is_primary': loc.is_primary}
    if brief:
        return data
    data.update({
        'description': loc.description, 'address': loc.address, 'country': loc.country,
        'latitude': str(loc.latitude) if loc.latitude is not None else None,
        'longitude': str(loc.longitude) if loc.longitude is not None else None,
        'phone': loc.phone, 'email': loc.email, 'timezone': loc.timezone, 'hours': loc.hours or {},
        'knowledge_entry_id': (loc.config or {}).get('knowledge_entry_id'),
        'created_at': loc.created_at, 'updated_at': loc.updated_at,
    })
    return data


def _hours_note(hours):
    parts = []
    for day in _DAY_ORDER:
        if day in (hours or {}):
            periods = hours[day]
            text = ', '.join(f"{p['open']}-{p['close']}" for p in periods) if periods else 'closed'
            parts.append(f'{day.title()} {text}')
    return '; '.join(parts)[:200]


class PlatformActions:

    # ── shared ────────────────────────────────────────────────────────────

    def get_object(self):
        business = super().get_object()
        enforcement.check(self, business)
        return business

    def _scope(self, business):
        return access.scope_for(self.request.user, business)

    def _curator(self, business):
        return self._scope(business).is_manager_role

    def _audit(self, business, action_name, detail):
        AISettingsChange.objects.create(business=business, user=self.request.user, action=action_name, detail=detail)

    # ── workspace ─────────────────────────────────────────────────────────

    def _capabilities_payload(self, business, evaluator):
        out = []
        for cap in capabilities.all_capabilities():
            decision = evaluator.evaluate(cap.id)
            out.append({
                'id': cap.id, 'name': cap.name, 'description': cap.description, 'category': cap.category,
                'status': cap.status, 'note': cap.note, 'industries': list(cap.industries),
                'depends_on': list(cap.depends_on), **decision.as_dict(),
                'active': evaluator.active(cap.id) if decision.allowed else False,
                'can_switch_off': cap.business_can_disable,
            })
        return out

    def _plan_payload(self, business):
        tenant = business.tenant
        plan = entitlements.plan_state(tenant)
        sub = getattr(tenant, 'subscription', None)
        return {'id': plan, 'label': entitlements.PLAN_LABELS.get(plan, plan), 'is_trial': plan == 'trial',
                'trial_ends_at': tenant.trial_ends_at if plan in ('trial', 'expired') else None,
                'subscription_active': bool(sub and sub.status == 'active'),
                'billed_locations': sub.location_count if sub and sub.status == 'active' else None}

    def _onboarding_summary(self, business):
        has_primary = business.locations.filter(is_primary=True).exists()
        steps = onboarding.steps(business, has_primary)
        answers = business.onboarding or {}
        return {'steps': steps, 'done': sum(1 for s in steps if s['done']), 'total': len(steps),
                'completed': bool(answers.get('completed'))}

    @action(detail=True, methods=['get'], url_path='workspace')
    def workspace(self, request, pk=None):
        business = self.get_object()
        agent_config.invalidate(business)
        evaluator = entitlements.evaluator_for(business)
        scope = self._scope(business)
        locations = list(business.locations.all())
        departments = list(business.departments.all())
        visible_locations = [l for l in locations if scope.can_see_location(l.pk)]
        visible_departments = [d for d in departments
                               if scope.department_ids is None or d.pk in scope.department_ids]
        payload = {
            'business': {'id': business.pk, 'name': business.name, 'industry': business.industry or 'general',
                         'status': business.status},
            'role': scope.role,
            'user': {'id': request.user.pk},
            'can_manage': scope.is_manager_role,
            'plan': self._plan_payload(business),
            'scope': {'restricted': not scope.unrestricted,
                      'location_ids': sorted(scope.location_ids) if scope.location_ids is not None else None,
                      'department_ids': sorted(scope.department_ids) if scope.department_ids is not None else None},
            'terminology': industries.template_for(business).terminology,
            'capabilities': self._capabilities_payload(business, evaluator),
            'navigation': navigation.build(business, request.user, evaluator, scope,
                                           uses_locations=len([l for l in locations if l.status == 'ACTIVE']) > 1,
                                           uses_departments=bool(departments),
                                           uses_access=MemberAccess.objects.filter(
                                               membership__tenant_id=business.tenant_id).exclude(
                                               location_scope='ALL', department_scope='ALL').exists()),
            'dashboard_widgets': [w for w in dashboard.widget_ids(business)
                                  if evaluator.allowed(dashboard.WIDGETS[w][0])],
            'onboarding': self._onboarding_summary(business),
            'locations': [_location_dict(l, brief=True) for l in visible_locations],
            'departments': [{'id': d.pk, 'name': d.name, 'status': d.status, 'location_id': d.location_id}
                            for d in visible_departments],
        }
        if scope.is_manager_role:
            payload['limits'] = entitlements.limits_summary(business)
        return Response(payload)

    @action(detail=True, methods=['get'], url_path='dashboard')
    def dashboard(self, request, pk=None):
        business = self.get_object()
        widgets = dashboard.build(business, entitlements.evaluator_for(business), self._scope(business))
        return Response({'widgets': widgets, 'generated_at': timezone.now()})

    @action(detail=True, methods=['patch'], url_path=r'capabilities/(?P<capability_id>[a-z][a-z0-9_]+)')
    def capability_setting(self, request, pk=None, capability_id=None):
        business = self.get_object()
        if not self._curator(business):
            return _forbidden()
        cap = capabilities.get(capability_id)
        if cap is None:
            return Response({'error': 'Unknown feature.'}, status=status.HTTP_404_NOT_FOUND)
        if not cap.business_can_disable:
            return _bad(f'{cap.name} is switched on and off in its own settings, not here.')
        enabled = request.data.get('enabled')
        if not isinstance(enabled, bool):
            return _bad('"enabled" must be true or false.')
        if enabled:
            entitlements.require(business, cap.id)
        with transaction.atomic():
            setting, _ = BusinessCapabilitySetting.objects.get_or_create(business=business, capability=cap.id)
            if setting.enabled != enabled:
                setting.enabled = enabled
                setting.save(update_fields=['enabled', 'updated_at'])
                self._audit(business, 'CAPABILITY_UPDATED', {'capability': cap.id, 'enabled': enabled})
        agent_config.invalidate(business)
        return Response({'capability': cap.id, 'enabled': enabled,
                         'active': entitlements.evaluator_for(business).active(cap.id)})

    # ── locations ─────────────────────────────────────────────────────────

    def _clean_location(self, business, data, existing=None):
        """Validated field values from the request (only the keys given), or raises _LocationErrors."""
        errors, clean = {}, {}

        def text(key, limit, required=False):
            if key not in data:
                if required and existing is None:
                    errors[key] = 'This is required.'
                return
            value = data.get(key)
            if value is None:
                value = ''
            if not isinstance(value, str):
                errors[key] = 'Must be text.'
                return
            value = value.strip()
            if required and not value:
                errors[key] = 'This is required.'
            elif len(value) > limit:
                errors[key] = f'At most {limit} characters.'
            else:
                clean[key] = value

        text('name', 150, required=True)
        text('description', 1000)
        text('address', 500)
        text('city', 200)
        text('country', 100)
        text('phone', 50)
        text('email', 254)
        text('timezone', 60)
        if clean.get('email'):
            try:
                validate_email(clean['email'])
            except DjangoValidationError:
                errors['email'] = 'Enter a valid email address.'
        if clean.get('timezone') and not industries._valid_timezone(clean['timezone']):
            errors['timezone'] = 'Choose a time zone from the list.'
        if 'kind' in data:
            if data['kind'] not in dict(BusinessLocation.KIND_CHOICES):
                errors['kind'] = 'Choose one of the location types.'
            else:
                clean['kind'] = data['kind']
        for key, low, high in (('latitude', -90, 90), ('longitude', -180, 180)):
            if key in data:
                value = data[key]
                if value in (None, ''):
                    clean[key] = None
                    continue
                try:
                    number = Decimal(str(value)).quantize(Decimal('0.000001'))
                except (InvalidOperation, ValueError):
                    errors[key] = 'Must be a number.'
                    continue
                if not low <= number <= high:
                    errors[key] = f'Must be between {low} and {high}.'
                else:
                    clean[key] = number
        if 'hours' in data:
            hours = data['hours']
            if hours in (None, {}):
                clean['hours'] = {}
            else:
                try:
                    _, _, cleaned = knowledge_entries.validate('HOURS', 'Opening hours', '', {'days': hours})
                    clean['hours'] = cleaned['days']
                except knowledge_entries.EntryValidationError as exc:
                    errors.update({f'hours.{k}': v for k, v in exc.errors.items()})
        if 'name' in clean and business.locations.filter(name__iexact=clean['name']).exclude(
                pk=getattr(existing, 'pk', None)).exists():
            errors['name'] = 'Another location already has this name.'
        return clean, errors

    def _sync_location_knowledge(self, business, loc):
        """Keep the Knowledge Centre in step with a location so the receptionist
        can tell customers where each branch is. The main location writes the
        business's own LOCATION / HOURS entries (the same ones the Business
        setup screen edits); other branches get one LOCATION entry each.
        Returns the indexing state ('unchanged' | 'queued' | 'not_queued')."""
        if not (loc.address or loc.city):
            return 'unchanged'
        stored = dict((business.profile or {}).get(_ENTRIES_KEY, {}))
        config = dict(loc.config or {})
        jobs = []
        location_data = {'address': loc.address, 'city': loc.city, 'phone': loc.phone, 'email': loc.email}
        if loc.is_primary:
            title = business.name
            existing = self._entry(business, 'LOCATION', stored.get('location'))
        else:
            location_data['hours_note'] = _hours_note(loc.hours)
            title = f'{business.name} – {loc.name}'[:200]
            existing = KnowledgeEntry.objects.filter(business=business, kind='LOCATION',
                                                     pk=config.get('knowledge_entry_id')).first()
        entry, job = self._save_profile_entry(business, 'LOCATION', title, loc.description[:2000] if not loc.is_primary
                                              else '', location_data, existing)
        jobs.append(job)
        if entry is not None:
            config['knowledge_entry_id'] = entry.pk
        if loc.is_primary:
            stored['location'] = entry.pk if entry else stored.get('location')
            if loc.hours:
                hours_entry, job = self._save_profile_entry(
                    business, 'HOURS', 'Opening hours', '', {'days': loc.hours},
                    self._entry(business, 'HOURS', stored.get('hours')))
                jobs.append(job)
                stored['hours'] = hours_entry.pk if hours_entry else stored.get('hours')
            business.profile = {**(business.profile or {}), _ENTRIES_KEY: stored}
            business.save(update_fields=['profile', 'updated_at'])
        if config != (loc.config or {}):
            loc.config = config
            loc.save(update_fields=['config', 'updated_at'])
        return 'not_queued' if 'not_queued' in jobs else 'queued' if 'queued' in jobs else 'unchanged'

    def _remove_branch_knowledge(self, business, loc):
        """A branch that closes stops being described to customers. Only the
        entry this feature wrote is removed; the main location's entries are
        the business's own and are never removed here."""
        if loc.is_primary:
            return
        entry = KnowledgeEntry.objects.filter(business=business, kind='LOCATION',
                                              pk=(loc.config or {}).get('knowledge_entry_id')).select_related('source').first()
        if entry is not None:
            entry.source.delete()
            knowledge_indexing.refresh_business_status(business.pk)
        loc.config = {k: v for k, v in (loc.config or {}).items() if k != 'knowledge_entry_id'}
        loc.save(update_fields=['config', 'updated_at'])

    def _check_new_active_location(self, business, request):
        """Adding (or reactivating) a location. The first one is free of any
        check: it is the premises the business already pays for. Every other
        one needs the multiple-locations capability and raises the billed
        location count, with the same price confirmation as adding a business."""
        if not business.locations.filter(status='ACTIVE').exists():
            return
        entitlements.require(business, 'multiple_locations')
        confirmed = str(request.data.get('confirm_price_change', '')).lower() in ('true', '1')
        entitlements.enforce_location_allowance(business.tenant, entitlements.billable_locations(business.tenant) + 1,
                                                confirmed)

    @action(detail=True, methods=['get', 'post'], url_path='locations')
    def locations(self, request, pk=None):
        business = self.get_object()
        scope = self._scope(business)
        if request.method == 'GET':
            rows = [l for l in business.locations.all() if scope.can_see_location(l.pk)]
            return Response({'locations': [_location_dict(l) for l in rows], 'can_manage': scope.is_manager_role,
                             'multiple_locations': entitlements.evaluate(business, 'multiple_locations').as_dict(),
                             'kinds': [{'value': v, 'label': l} for v, l in BusinessLocation.KIND_CHOICES]})
        if not scope.is_manager_role:
            return _forbidden()
        clean, errors = self._clean_location(business, request.data)
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        self._check_new_active_location(business, request)
        with transaction.atomic():
            first = not business.locations.filter(is_primary=True).exists()
            loc = BusinessLocation.objects.create(business=business, is_primary=first, status='ACTIVE', **clean)
            indexing = self._sync_location_knowledge(business, loc)
            self._audit(business, 'LOCATION_UPDATED', {'location': loc.pk, 'change': 'added'})
        return Response({**_location_dict(loc), 'indexing': indexing}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'locations/(?P<location_id>[0-9]+)')
    def location_detail(self, request, pk=None, location_id=None):
        business = self.get_object()
        if not self._curator(business):
            return _forbidden()
        loc = get_object_or_404(BusinessLocation, pk=location_id, business=business)
        if request.method == 'DELETE':
            linked = (loc.conversations.exists() or loc.leads.exists() or loc.departments.exists()
                      or loc.member_access.exists())
            if linked:
                return _conflict('Conversations, leads, departments or team access are linked to this location. '
                                 'Mark it inactive instead, so that history is kept.')
            if loc.is_primary and business.locations.exclude(pk=loc.pk).exists():
                return _conflict('Make another location the main one first.')
            with transaction.atomic():
                self._remove_branch_knowledge(business, loc)
                loc.delete()
                self._audit(business, 'LOCATION_UPDATED', {'location': int(location_id), 'change': 'removed'})
            return Response(status=status.HTTP_204_NO_CONTENT)

        data = request.data
        unknown = set(data) - {'name', 'description', 'kind', 'address', 'city', 'country', 'latitude', 'longitude',
                               'phone', 'email', 'timezone', 'hours', 'status', 'is_primary', 'confirm_price_change'}
        if unknown:
            return _bad(f'Unknown fields: {", ".join(sorted(unknown))}.')
        clean, errors = self._clean_location(business, data, existing=loc)
        new_status = data.get('status', loc.status)
        if new_status not in dict(BusinessLocation.STATUS_CHOICES):
            errors['status'] = 'Must be ACTIVE or INACTIVE.'
        make_primary = data.get('is_primary')
        if make_primary is not None and not isinstance(make_primary, bool):
            errors['is_primary'] = 'Must be true or false.'
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        if make_primary is False and loc.is_primary:
            return _bad('Choose another location as the main one instead.')
        if new_status == 'INACTIVE' and (loc.is_primary or make_primary):
            return _bad('The main location can’t be made inactive. Make another location the main one first.')
        if new_status == 'ACTIVE' and loc.status == 'INACTIVE':
            self._check_new_active_location(business, request)
        if make_primary and new_status != 'ACTIVE':
            return _bad('Only an active location can be the main one.')
        with transaction.atomic():
            changes = sorted(clean)
            for key, value in clean.items():
                setattr(loc, key, value)
            if new_status != loc.status:
                loc.status = new_status
                changes.append('status')
            if make_primary and not loc.is_primary:
                BusinessLocation.objects.filter(business=business, is_primary=True).update(is_primary=False)
                loc.is_primary = True
                changes.append('is_primary')
            loc.save()
            if loc.status == 'INACTIVE':
                self._remove_branch_knowledge(business, loc)
                indexing = 'unchanged'
            else:
                indexing = self._sync_location_knowledge(business, loc)
            self._audit(business, 'LOCATION_UPDATED', {'location': loc.pk, 'change': 'edited', 'fields': changes})
        body = {**_location_dict(loc), 'indexing': indexing}
        if 'status' in changes:
            body['billing'] = _location_billing(business.tenant)
        return Response(body)

    # ── departments ───────────────────────────────────────────────────────

    def _department_dict(self, dep):
        members = [{'user': _person(m.user), 'role': m.role} for m in dep.memberships.select_related('user')]
        return {'id': dep.pk, 'name': dep.name, 'description': dep.description, 'status': dep.status,
                'location_id': dep.location_id, 'members': members,
                'open_leads': dep.leads.exclude(status__in=('WON', 'LOST')).count(),
                'waiting_conversations': dep.conversations.filter(status='ESCALATED').count(),
                'can_manage': access.can_manage_department(self.request.user, dep)}

    def _clean_department(self, business, data, existing=None):
        errors, clean = {}, {}
        if 'name' in data or existing is None:
            name = data.get('name')
            if not isinstance(name, str) or not name.strip():
                errors['name'] = 'Give the department a name.'
            elif len(name.strip()) > 120:
                errors['name'] = 'At most 120 characters.'
            elif business.departments.filter(name__iexact=name.strip()).exclude(pk=getattr(existing, 'pk', None)).exists():
                errors['name'] = 'There is already a department with this name.'
            else:
                clean['name'] = name.strip()
        if 'description' in data:
            value = data.get('description') or ''
            if not isinstance(value, str) or len(value) > 1000:
                errors['description'] = 'Text of at most 1000 characters.'
            else:
                clean['description'] = value.strip()
        if 'location' in data:
            value = data.get('location')
            if value in (None, ''):
                clean['location'] = None
            else:
                loc = business.locations.filter(pk=value).first() if str(value).isdigit() else None
                if loc is None:
                    errors['location'] = 'Choose one of this business’s locations.'
                else:
                    clean['location'] = loc
        if 'status' in data:
            if data['status'] not in dict(Department.STATUS_CHOICES):
                errors['status'] = 'Must be ACTIVE or INACTIVE.'
            else:
                clean['status'] = data['status']
        return clean, errors

    @action(detail=True, methods=['get', 'post'], url_path='departments')
    def departments(self, request, pk=None):
        business = self.get_object()
        scope = self._scope(business)
        if request.method == 'GET':
            rows = business.departments.all()
            if scope.department_ids is not None:
                rows = rows.filter(pk__in=scope.department_ids)
            return Response({'departments': [self._department_dict(d) for d in rows],
                             'can_manage': scope.is_manager_role,
                             'capability': entitlements.evaluate(business, 'department_management').as_dict()})
        if not scope.is_manager_role:
            return _forbidden()
        clean, errors = self._clean_department(business, request.data)
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        with transaction.atomic():
            dep = Department.objects.create(business=business, **clean)
            self._audit(business, 'DEPARTMENT_UPDATED', {'department': dep.pk, 'change': 'added'})
        return Response(self._department_dict(dep), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'departments/(?P<department_id>[0-9]+)')
    def department_detail(self, request, pk=None, department_id=None):
        business = self.get_object()
        dep = get_object_or_404(Department, pk=department_id, business=business)
        curator = self._curator(business)
        if request.method == 'DELETE':
            if not curator:
                return _forbidden()
            if dep.leads.exists() or dep.conversations.exists():
                return _conflict('Leads or conversations are assigned to this department. '
                                 'Mark it inactive instead, so that history is kept.')
            with transaction.atomic():
                dep.delete()
                self._audit(business, 'DEPARTMENT_UPDATED', {'department': int(department_id), 'change': 'removed'})
            return Response(status=status.HTTP_204_NO_CONTENT)
        if not access.can_manage_department(request.user, dep):
            return _forbidden('Only the owner, an admin or this department’s manager can change it.')
        if not curator and set(request.data) - {'name', 'description'}:
            return _forbidden('A department manager can change its name and description only.')
        clean, errors = self._clean_department(business, request.data, existing=dep)
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        with transaction.atomic():
            for key, value in clean.items():
                setattr(dep, key, value)
            dep.save()
            self._audit(business, 'DEPARTMENT_UPDATED', {'department': dep.pk, 'change': 'edited', 'fields': sorted(clean)})
        return Response(self._department_dict(dep))

    def _tenant_user(self, business, user_id):
        """A user who belongs to this business's account, or None."""
        from accounts.models import TenantMembership
        if not str(user_id).isdigit():
            return None
        user_id = int(user_id)
        tenant = business.tenant
        if tenant.owner_id == user_id or TenantMembership.objects.filter(tenant=tenant, user_id=user_id,
                                                                         is_active=True).exists():
            return get_user_model().objects.filter(pk=user_id).first()
        return None

    @action(detail=True, methods=['post'], url_path=r'departments/(?P<department_id>[0-9]+)/members')
    def department_members(self, request, pk=None, department_id=None):
        business = self.get_object()
        dep = get_object_or_404(Department, pk=department_id, business=business)
        if not access.can_manage_department(request.user, dep):
            return _forbidden('Only the owner, an admin or this department’s manager can add people.')
        user = self._tenant_user(business, request.data.get('user_id'))
        if user is None:
            return _bad('Choose someone from your team.')
        role = request.data.get('role', 'MEMBER')
        if role not in dict(DepartmentMembership.ROLE_CHOICES):
            return _bad('Role must be MEMBER or MANAGER.')
        if role == 'MANAGER' and not self._curator(business):
            return _forbidden('Only the owner or an admin can make someone a manager.')
        with transaction.atomic():
            membership, created = DepartmentMembership.objects.get_or_create(department=dep, user=user,
                                                                             defaults={'role': role})
            if not created and membership.role != role:
                if membership.role == 'MANAGER' and not self._curator(business):
                    return _forbidden('Only the owner or an admin can change a manager.')
                membership.role = role
                membership.save(update_fields=['role'])
            self._audit(business, 'DEPARTMENT_UPDATED', {'department': dep.pk, 'change': 'member', 'user': user.pk,
                                                         'role': role})
        return Response(self._department_dict(dep), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'departments/(?P<department_id>[0-9]+)/members/(?P<user_id>[0-9]+)')
    def department_member_detail(self, request, pk=None, department_id=None, user_id=None):
        business = self.get_object()
        dep = get_object_or_404(Department, pk=department_id, business=business)
        membership = get_object_or_404(DepartmentMembership, department=dep, user_id=user_id)
        curator = self._curator(business)
        if not access.can_manage_department(request.user, dep):
            return _forbidden('Only the owner, an admin or this department’s manager can change its members.')
        if membership.role == 'MANAGER' and not curator:
            return _forbidden('Only the owner or an admin can change a manager.')
        with transaction.atomic():
            if request.method == 'DELETE':
                membership.delete()
                self._audit(business, 'DEPARTMENT_UPDATED', {'department': dep.pk, 'change': 'member_removed',
                                                             'user': int(user_id)})
                return Response(self._department_dict(dep))
            role = request.data.get('role')
            if role not in dict(DepartmentMembership.ROLE_CHOICES):
                return _bad('Role must be MEMBER or MANAGER.')
            if role == 'MANAGER' and not curator:
                return _forbidden('Only the owner or an admin can make someone a manager.')
            membership.role = role
            membership.save(update_fields=['role'])
            self._audit(business, 'DEPARTMENT_UPDATED', {'department': dep.pk, 'change': 'member', 'user': int(user_id),
                                                         'role': role})
        return Response(self._department_dict(dep))

    # ── team member access ────────────────────────────────────────────────

    def _access_dict(self, business, membership):
        try:
            acc = membership.access
        except MemberAccess.DoesNotExist:
            acc = None
        restrictable = membership.role == 'MEMBER' and membership.user_id != business.tenant.owner_id
        return {
            'membership_id': membership.pk, 'user': _person(membership.user), 'role': membership.role,
            'restrictable': restrictable,
            'location_scope': acc.location_scope if acc else 'ALL',
            'location_ids': sorted(acc.locations.filter(business=business).values_list('id', flat=True)) if acc else [],
            'department_scope': acc.department_scope if acc else 'ALL',
            'department_ids': sorted(DepartmentMembership.objects.filter(
                user_id=membership.user_id, department__business=business).values_list('department_id', flat=True)),
        }

    @action(detail=True, methods=['get'], url_path='team/access')
    def member_access(self, request, pk=None):
        from accounts.models import TenantMembership
        business = self.get_object()
        if not self._curator(business):
            return _forbidden()
        rows = TenantMembership.objects.filter(tenant=business.tenant, is_active=True).select_related('user').order_by('role', 'user__username')
        return Response({'members': [self._access_dict(business, m) for m in rows],
                         'capability': entitlements.evaluate(business, 'member_access_control').as_dict()})

    @action(detail=True, methods=['patch'], url_path=r'team/access/(?P<membership_id>[0-9]+)')
    def member_access_detail(self, request, pk=None, membership_id=None):
        from accounts.models import TenantMembership
        business = self.get_object()
        if not self._curator(business):
            return _forbidden()
        membership = get_object_or_404(TenantMembership.objects.select_related('user'), pk=membership_id,
                                       tenant=business.tenant, is_active=True)
        if membership.role != 'MEMBER' or membership.user_id == business.tenant.owner_id:
            return _bad('Owners and admins always see the whole business.')
        data = request.data
        location_scope = data.get('location_scope')
        department_scope = data.get('department_scope')
        errors = {}
        for key, value in (('location_scope', location_scope), ('department_scope', department_scope)):
            if value is not None and value not in ('ALL', 'SELECTED'):
                errors[key] = 'Must be ALL or SELECTED.'
        location_ids = data.get('location_ids')
        if location_ids is not None:
            if not isinstance(location_ids, list) or not all(isinstance(i, int) for i in location_ids):
                errors['location_ids'] = 'Must be a list of location ids.'
            elif business.locations.filter(pk__in=location_ids).count() != len(set(location_ids)):
                errors['location_ids'] = 'Choose locations of this business.'
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        try:
            current = membership.access
        except MemberAccess.DoesNotExist:
            current = None
        restricting = 'SELECTED' in (location_scope, department_scope) or (
            location_ids is not None and (location_scope or getattr(current, 'location_scope', 'ALL')) == 'SELECTED')
        if restricting:
            # Removing restrictions is always allowed; adding them needs the plan.
            entitlements.require(business, 'member_access_control')
        with transaction.atomic():
            acc, _ = MemberAccess.objects.get_or_create(membership=membership)
            if location_scope is not None:
                acc.location_scope = location_scope
            if department_scope is not None:
                acc.department_scope = department_scope
            acc.updated_by = request.user
            acc.save()
            if location_ids is not None:
                # Access is per account; only this business's locations are replaced.
                others = list(acc.locations.exclude(business=business).values_list('id', flat=True))
                acc.locations.set(others + list(location_ids))
            self._audit(business, 'ACCESS_UPDATED', {
                'membership': membership.pk, 'user': membership.user_id, 'location_scope': acc.location_scope,
                'department_scope': acc.department_scope, 'location_ids': location_ids})
        business._scope_cache = {}
        return Response(self._access_dict(business, membership))

    # ── onboarding ────────────────────────────────────────────────────────

    def _onboarding_payload(self, business):
        evaluator = entitlements.evaluator_for(business)
        primary = business.locations.filter(is_primary=True).first()
        summary = self._onboarding_summary(business)
        return {
            **summary,
            'can_manage': self._curator(business),
            'answers': business.onboarding or {},
            'business': {'id': business.pk, 'name': business.name, 'industry': business.industry or 'general'},
            'industries': [{'id': t.id, 'name': t.name, 'description': t.description}
                           for t in industries.TEMPLATES.values()],
            'planned_industries': [{'id': i, 'name': n} for i, n in industries.PLANNED_INDUSTRIES],
            'team_sizes': [{'id': i, 'label': l} for i, l in onboarding.TEAM_SIZES],
            'operations': onboarding.operations_for(business, evaluator),
            'primary_location': _location_dict(primary) if primary else None,
            'multiple_locations': evaluator.evaluate('multiple_locations').as_dict(),
            'setup': self._industry_payload(business)['setup'],
        }

    def _apply_activation(self, business, plan):
        changed = {}
        for capability, on in plan.items():
            if capability == 'ai_actions':
                if business.ai_actions_enabled != on:
                    business.ai_actions_enabled = on
                    business.save(update_fields=['ai_actions_enabled'])
                    self._audit(business, 'ACTIONS_ENABLED' if on else 'ACTIONS_DISABLED', {'source': 'onboarding'})
                    changed[capability] = on
                continue
            agent_id = entitlements.AGENT_FOR_CAPABILITY.get(capability)
            if agent_id:
                effective = agent_config.effective(business, agent_id)
                if effective and effective.spec.can_disable and effective.base_enabled != on:
                    AgentSetting.objects.update_or_create(business=business, agent=agent_id, defaults={'enabled': on})
                    self._audit(business, 'AGENT_UPDATED', {'agent': agent_id, 'enabled': on, 'source': 'onboarding'})
                    changed[capability] = on
                    agent_config.invalidate(business)
                continue
            cap = capabilities.get(capability)
            if cap and cap.business_can_disable:
                setting, _ = BusinessCapabilitySetting.objects.get_or_create(business=business, capability=capability)
                if setting.enabled != on:
                    setting.enabled = on
                    setting.save(update_fields=['enabled', 'updated_at'])
                    self._audit(business, 'CAPABILITY_UPDATED', {'capability': capability, 'enabled': on,
                                                                 'source': 'onboarding'})
                    changed[capability] = on
        agent_config.invalidate(business)
        return changed

    @action(detail=True, methods=['get', 'put'], url_path='onboarding')
    def onboarding(self, request, pk=None):
        business = self.get_object()
        if request.method == 'GET':
            return Response(self._onboarding_payload(business))
        if not self._curator(business):
            return _forbidden()
        data = request.data
        allowed_keys = {'name', 'industry', 'no_premises', 'location', 'team_size', 'operations', 'completed',
                        'confirm_price_change'}
        unknown = set(data) - allowed_keys
        if unknown:
            return _bad(f'Unknown fields: {", ".join(sorted(unknown))}.')
        answers = dict(business.onboarding or {})
        errors = {}
        name = data.get('name')
        if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 255):
            errors['name'] = 'Give your business a name.'
        industry_id = data.get('industry')
        if industry_id is not None and industry_id not in industries.TEMPLATES:
            errors['industry'] = 'Choose one of the available business types.'
        team_size = data.get('team_size')
        if team_size is not None and team_size not in dict(onboarding.TEAM_SIZES):
            errors['team_size'] = 'Choose one of the options.'
        for key in ('no_premises', 'completed'):
            if data.get(key) is not None and not isinstance(data[key], bool):
                errors[key] = 'Must be true or false.'
        location = data.get('location')
        location_clean = None
        primary = business.locations.filter(is_primary=True).first()
        if location is not None:
            if not isinstance(location, dict):
                errors['location'] = 'Must be an object.'
            else:
                payload = {**location, 'name': location.get('name') or (primary.name if primary else
                                                                       (name or business.name))}
                location_clean, loc_errors = self._clean_location(business, payload, existing=primary)
                if not (location_clean.get('address') or location_clean.get('city')
                        or (primary and (primary.address or primary.city))):
                    loc_errors['address'] = 'Give the address or at least the town or city.'
                errors.update({f'location.{k}': v for k, v in loc_errors.items()})
        operations = data.get('operations')
        activation = None
        if operations is not None:
            if not isinstance(operations, list) or not all(isinstance(o, str) for o in operations):
                errors['operations'] = 'Must be a list.'
        if errors:
            return _bad('Please check the highlighted fields.', errors)

        with transaction.atomic():
            fields = []
            if name is not None and name.strip() != business.name:
                business.name = name.strip()
                fields.append('name')
            if industry_id is not None:
                if industry_id != business.industry:
                    template = industries.TEMPLATES[industry_id]
                    keep = {f.id for f in template.profile_fields} | {_ENTRIES_KEY}
                    business.industry = industry_id
                    business.profile = {k: v for k, v in (business.profile or {}).items() if k in keep}
                    fields += ['industry', 'profile']
                answers['industry_confirmed'] = True
            if fields:
                business.save(update_fields=fields + ['updated_at'])
                agent_config.invalidate(business)
            if operations is not None:
                evaluator = entitlements.evaluator_for(business)
                try:
                    activation = onboarding.activation_plan(business, evaluator, operations)
                except ValueError as exc:
                    transaction.set_rollback(True)
                    return _bad(str(exc))
                except PermissionError as exc:
                    entitlements.require(business, str(exc))   # raises the standard 403 and rolls back
                answers['operations'] = list(dict.fromkeys(operations))
            if team_size is not None:
                answers['team_size'] = team_size
            if data.get('no_premises') is not None:
                answers['no_premises'] = data['no_premises']
            if location_clean is not None:
                if primary is None:
                    primary = BusinessLocation.objects.create(business=business, is_primary=True, status='ACTIVE',
                                                              **location_clean)
                else:
                    for key, value in location_clean.items():
                        setattr(primary, key, value)
                    primary.save()
                self._sync_location_knowledge(business, primary)
                answers['no_premises'] = False
                self._audit(business, 'LOCATION_UPDATED', {'location': primary.pk, 'change': 'onboarding'})
            if data.get('completed') is not None:
                answers['completed'] = data['completed']
            answers['updated_at'] = timezone.now().isoformat()
            business.onboarding = answers
            business.save(update_fields=['onboarding', 'updated_at'])
            changed = self._apply_activation(business, activation) if activation is not None else {}
            self._audit(business, 'ONBOARDING_UPDATED', {
                'answered': sorted(k for k in data if k != 'confirm_price_change'), 'switched': changed})
        agent_config.invalidate(business)
        return Response(self._onboarding_payload(business))

    # ── reservation / appointment requests ───────────────────────────────

    _REQUEST_KIND = {'REQUEST_RESERVATION': 'reservation', 'REQUEST_APPOINTMENT': 'appointment'}

    def _requests_capability(self, business):
        return 'restaurant_reservations' if (business.industry or 'general') == 'restaurant' else 'appointment_requests'

    def _request_dict(self, lead):
        kind = self._REQUEST_KIND.get(lead.action_intent, 'appointment')
        detail = (lead.details or {}).get(kind, {}) or {}
        return {
            'id': lead.pk, 'kind': kind, 'name': lead.name, 'phone': lead.phone, 'email': lead.email,
            'date': detail.get('date'), 'time': detail.get('time'), 'party_size': detail.get('party_size'),
            'requested_for': lead.preferred_time,
            'special_requests': detail.get('special_requests', ''), 'occasion': detail.get('occasion', ''),
            'status': detail.get('status', 'REQUESTED'), 'confirmed': detail.get('status') == 'CONFIRMED',
            'decided_by': detail.get('decided_by'), 'decided_at': detail.get('decided_at'),
            'business_location': lead.business_location_id, 'department': lead.department_id,
            'conversation_id': lead.conversation_id, 'created_at': lead.created_at,
        }

    @action(detail=True, methods=['get'], url_path='requests')
    def booking_requests(self, request, pk=None):
        business = self.get_object()
        capability = self._requests_capability(business)
        entitlements.require(business, capability)
        intent = 'REQUEST_RESERVATION' if capability == 'restaurant_reservations' else 'REQUEST_APPOINTMENT'
        qs = business.captured_leads.filter(self._scope(business).records_q(), action_intent=intent)
        location = request.query_params.get('location')
        if location and location.isdigit():
            qs = qs.filter(business_location_id=int(location))
        rows = [self._request_dict(l) for l in qs.order_by('-created_at')[:300]]
        wanted = request.query_params.get('status')
        if wanted in ('REQUESTED', 'CONFIRMED', 'DECLINED'):
            rows = [r for r in rows if r['status'] == wanted]
        return Response({
            'kind': 'reservation' if intent == 'REQUEST_RESERVATION' else 'appointment',
            'requests': rows,
            'note': 'These are requests from customers. Nothing is confirmed until your team confirms it with the '
                    'customer - LeadGenius does not tell the customer automatically.',
        })

    @action(detail=True, methods=['patch'], url_path=r'requests/(?P<lead_id>[0-9]+)')
    def booking_request_detail(self, request, pk=None, lead_id=None):
        business = self.get_object()
        capability = self._requests_capability(business)
        entitlements.require(business, capability)
        intent = 'REQUEST_RESERVATION' if capability == 'restaurant_reservations' else 'REQUEST_APPOINTMENT'
        new_status = request.data.get('status')
        if new_status not in ('REQUESTED', 'CONFIRMED', 'DECLINED'):
            return _bad('Status must be CONFIRMED, DECLINED or REQUESTED.')
        note = request.data.get('note') or ''
        if not isinstance(note, str) or len(note) > 1000:
            return _bad('The note must be text of at most 1000 characters.')
        with transaction.atomic():
            lead = get_object_or_404(CapturedLead.objects.select_for_update().filter(self._scope(business).records_q()),
                                     pk=lead_id, business=business, action_intent=intent)
            kind = self._REQUEST_KIND[intent]
            details = dict(lead.details or {})
            detail = dict(details.get(kind) or {})
            detail.update({'status': new_status, 'confirmed': new_status == 'CONFIRMED',
                           'decided_by': _person(request.user)['name'] if new_status != 'REQUESTED' else None,
                           'decided_at': timezone.now().isoformat() if new_status != 'REQUESTED' else None})
            details[kind] = detail
            lead.details = details
            fields = ['details', 'updated_at']
            if new_status in ('CONFIRMED', 'DECLINED'):
                lead.recommended_action = ''
                fields.append('recommended_action')
            lead.save(update_fields=fields)
            # Phase 5: the linked customer request follows (the customer sees it).
            from .experience import requests as customer_requests
            from .models import CustomerRequest
            target = {'CONFIRMED': 'ACCEPTED', 'DECLINED': 'DECLINED', 'REQUESTED': 'UNDER_REVIEW'}[new_status]
            for linked in CustomerRequest.objects.select_for_update().filter(lead=lead).exclude(kind='ENQUIRY'):
                if linked.status != target and target in customer_requests.STAFF_TRANSITIONS.get(linked.status, ()):
                    customer_requests.transition(linked, target, user=request.user, actor='STAFF',
                                                 note=note.strip())
            word = {'CONFIRMED': 'confirmed', 'DECLINED': 'declined', 'REQUESTED': 'reopened'}[new_status]
            LeadNote.objects.create(business=business, lead=lead, author=request.user,
                                    text=(f'{kind.title()} request {word} by {_person(request.user)["name"]}.'
                                          + (f' {note.strip()}' if note.strip() else ''))[:2000])
        return Response(self._request_dict(lead))

    # ── placing leads and conversations ──────────────────────────────────

    def _placement_targets(self, business, data, scope):
        errors, clean = {}, {}
        if 'business_location' in data:
            value = data['business_location']
            if value in (None, ''):
                clean['business_location'] = None
            else:
                loc = business.locations.filter(pk=value).first() if str(value).isdigit() else None
                if loc is None:
                    errors['business_location'] = 'Choose one of this business’s locations.'
                elif not scope.can_see_location(loc.pk):
                    errors['business_location'] = 'You can only choose your own locations.'
                else:
                    clean['business_location'] = loc
        if 'department' in data:
            value = data['department']
            if value in (None, ''):
                clean['department'] = None
            else:
                dep = business.departments.filter(pk=value, status='ACTIVE').first() if str(value).isdigit() else None
                if dep is None:
                    errors['department'] = 'Choose one of this business’s active departments.'
                elif scope.department_ids is not None and dep.pk not in scope.department_ids:
                    errors['department'] = 'You can only choose your own departments.'
                else:
                    entitlements.require(business, 'department_management')
                    clean['department'] = dep
        if not clean and not errors:
            errors['business_location'] = 'Give a location or a department.'
        return clean, errors

    def _notify_department(self, business, department, text, conversation_id, record=None):
        """Push to the department's members who turned on notifications for this
        business (the same delivery the team notifications use)."""
        user_ids = set(PushSubscription.objects.filter(
            business=business, user_id__in=department.memberships.values_list('user_id', flat=True))
            .exclude(user=self.request.user).values_list('user_id', flat=True))
        # Milestone 6.1: a department member restricted to another location
        # is not told about this record.
        user_ids = access.allowed_recipients(business, user_ids, record)
        for user_id in user_ids:
            transaction.on_commit(lambda uid=user_id: tasks.enqueue(
                tasks.send_team_notification, business.pk, uid, text, conversation_id))
        return len(user_ids)

    def _place(self, business, lead, conversation, clean):
        """Apply to the lead and its conversation together, so the two never
        disagree about who may see them."""
        for record in (lead, conversation):
            if record is None:
                continue
            fields = []
            for key, value in clean.items():
                if getattr(record, key) != value:
                    setattr(record, key, value)
                    fields.append(key)
            if fields:
                record.save(update_fields=fields + ['updated_at'])
        notified = 0
        dep = clean.get('department')
        if dep is not None:
            who = (lead.name if lead and lead.name else 'A customer')
            notified = self._notify_department(business, dep, f'{who} was assigned to {dep.name}.',
                                               conversation.pk if conversation else None, record=lead or conversation)
        return notified

    def _placement_response(self, lead, conversation, notified):
        record = lead or conversation
        return Response({'business_location': record.business_location_id, 'department': record.department_id,
                         'department_notified': notified})

    @action(detail=True, methods=['patch'], url_path=r'leads/(?P<lead_id>[0-9]+)/placement')
    def lead_placement(self, request, pk=None, lead_id=None):
        business = self.get_object()
        scope = self._scope(business)
        clean, errors = self._placement_targets(business, request.data, scope)
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        with transaction.atomic():
            lead = get_object_or_404(CapturedLead.objects.select_for_update().filter(scope.records_q()),
                                     pk=lead_id, business=business)
            conversation = ChatConversation.objects.filter(pk=lead.conversation_id).first()
            notified = self._place(business, lead, conversation, clean)
        return self._placement_response(lead, conversation, notified)

    @action(detail=True, methods=['patch'], url_path=r'conversations/(?P<conversation_id>[0-9]+)/placement')
    def conversation_placement(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        scope = self._scope(business)
        clean, errors = self._placement_targets(business, request.data, scope)
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        with transaction.atomic():
            conversation = get_object_or_404(ChatConversation.objects.select_for_update().filter(scope.records_q()),
                                             pk=conversation_id, business=business)
            lead = CapturedLead.objects.filter(conversation=conversation).first()
            notified = self._place(business, lead, conversation, clean)
        return self._placement_response(lead, conversation, notified)
