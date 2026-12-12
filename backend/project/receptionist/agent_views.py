"""
Agent and industry endpoints (Milestone 5), mixed into BusinessViewSet so
they share its tenant-scoped get_object():

    GET   businesses/{id}/agents/                       agents + this business's configuration   members
    PATCH businesses/{id}/agents/{agent}/                enabled / instructions / tools / escalation  owner/admin
    GET   businesses/{id}/agents/performance/?days=30   per-agent metrics from real records       members
    GET   businesses/{id}/agents/activity/?agent=       recent handovers and actions              owner/admin
    POST  businesses/{id}/agents/{agent}/ask/           a team member asks a staff agent          members
    GET   businesses/{id}/industry/                     template, profile, setup checklist        members
    PUT   businesses/{id}/industry/                     industry + profile (+ hours, location)    owner/admin

Clients never orchestrate: which agent answers a customer is decided by
receptionist/agents/orchestrator.py on the server. See docs/AGENTS.md.
"""
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import roles, tasks
from .agents import config as agent_config
from .agents import industries, metrics, registry as agent_registry, staff
from .knowledge import entries as knowledge_entries
from .knowledge import governance
from .models import AgentHandover, AgentSetting, AISettingsChange, KnowledgeEntry, ToolExecution
from .tools import registry as tool_registry

NOT_ALLOWED = "Only the business owner or an admin can change agents and the business profile."
ASK_LIMIT_PER_MINUTE = 20
_ENTRIES_KEY = '_entries'   # server-managed ids of the knowledge entries the profile writes


def _bad(message, fields=None):
    body = {'error': message}
    if fields:
        body['fields'] = fields
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


def _forbidden(message=NOT_ALLOWED):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _days(request, default=30):
    try:
        return max(1, min(int(request.query_params.get('days', default)), 365))
    except (TypeError, ValueError):
        return default


class AgentActions:

    def _manager(self, business):
        return roles.can_manage_ai(self.request.user, business)

    # ── agents ────────────────────────────────────────────────────────────

    def _agent_payload(self, business, effective):
        spec = effective.spec
        template = industries.template_for(business)
        allowed = agent_config.allowed_tools(spec, template)
        return {
            'id': spec.id, 'name': spec.name, 'description': spec.description, 'category': spec.category,
            'audience': spec.audience, 'objectives': list(spec.objectives), 'responsibilities': spec.instructions,
            'industry_guidance': effective.industry_instructions,
            'enabled': effective.enabled, 'can_disable': spec.can_disable, 'entitled': effective.entitled,
            'recommended': spec.id in template.recommended_agents,
            'instructions': effective.business_instructions,
            'max_instructions': agent_config.MAX_BUSINESS_INSTRUCTIONS,
            'task': spec.task,
            'tools': [{'id': t, 'name': tool_registry.get(t).name, 'risk': tool_registry.get(t).risk,
                       'needs_approval': tool_registry.get(t).default_approval or tool_registry.get(t).risk == 'HIGH',
                       'granted': t in effective.tools} for t in allowed],
            'escalation': [{'id': r.id, 'label': r.label, 'description': r.description,
                            'enabled': effective.escalation[r.id], 'locked': r.locked} for r in spec.escalation],
            **self._agent_options(business, spec.id),
        }

    @staticmethod
    def _agent_options(business, agent_id):
        """Phase 3: agent-specific settings (AgentSetting.options)."""
        if agent_id != 'sales':
            return {}
        from .agents import qualification
        return {'qualification': {**qualification.profile_for(business), 'catalogue': qualification.catalogue(),
                                  'max_fields': qualification.MAX_FIELDS, 'note': qualification.NOTE}}

    def _agents_payload(self, business):
        agent_config.invalidate(business)
        return {
            'industry': business.industry, 'can_manage': self._manager(business),
            'actions_enabled': business.ai_actions_enabled,
            'customer_context': business.ai_customer_context,
            'agents': [self._agent_payload(business, agent_config.effective(business, spec.id))
                       for spec in agent_registry.all_agents()],
        }

    @action(detail=True, methods=['get'], url_path='agents')
    def agents(self, request, pk=None):
        return Response(self._agents_payload(self.get_object()))

    @action(detail=True, methods=['patch'], url_path=r'agents/(?P<agent_id>(?!(?:performance|activity|observability)/)[a-z][a-z0-9_]+)')
    def agent_setting(self, request, pk=None, agent_id=None):
        business = self.get_object()
        if not self._manager(business):
            return _forbidden()
        spec = agent_registry.get(agent_id)
        if spec is None:
            return Response({'error': 'Unknown agent.'}, status=status.HTTP_404_NOT_FOUND)
        data = request.data
        enabled, instructions, tools, escalation = (data.get('enabled'), data.get('instructions'), data.get('tools'),
                                                     data.get('escalation'))
        qualification_options = data.get('qualification')
        unknown = set(data) - {'enabled', 'instructions', 'tools', 'escalation', 'qualification'}
        if unknown:
            return _bad(f'Unknown fields: {", ".join(sorted(unknown))}.')
        if enabled is not None and not isinstance(enabled, bool):
            return _bad('"enabled" must be true or false.')
        if enabled is False and not spec.can_disable:
            return _bad(f'The {spec.name} can’t be turned off. Pause the chatbot instead.')
        if enabled is True:
            from .platform import entitlements
            capability = entitlements.CAPABILITY_FOR_AGENT.get(spec.id)
            if capability:
                entitlements.require(business, capability)   # Milestone 6: the plan must include the agent
        if instructions is not None:
            if not isinstance(instructions, str) or len(instructions.strip()) > agent_config.MAX_BUSINESS_INSTRUCTIONS:
                return _bad(f'Instructions must be text of at most {agent_config.MAX_BUSINESS_INSTRUCTIONS} characters.')
            instructions = instructions.strip()
        allowed = agent_config.allowed_tools(spec, industries.template_for(business))
        if tools is not None:
            if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
                return _bad('"tools" must be a list of action ids.')
            outside = [t for t in tools if t not in allowed]
            if outside:
                return _bad(f'This agent can’t be given: {", ".join(outside)}.')
        if escalation is not None:
            rules = {r.id: r for r in spec.escalation}
            if not isinstance(escalation, dict) or not all(isinstance(v, bool) for v in escalation.values()):
                return _bad('"escalation" must map rule ids to true or false.')
            for rule_id in escalation:
                if rule_id not in rules:
                    return _bad(f'Unknown escalation rule {rule_id}.')
                if rules[rule_id].locked:
                    return _bad(f'“{rules[rule_id].label}” is always on.')
        if qualification_options is not None:
            if spec.id != 'sales':
                return _bad('Only the sales agent has qualification settings.')
            from .agents import qualification
            if qualification_options == {} or qualification_options == {'reset': True}:
                qualification_options = {}
            else:
                try:
                    qualification_options = qualification.validate_options(qualification_options)
                except ValueError as e:
                    return _bad(str(e))
        with transaction.atomic():
            # A first explicit setting starts from the current effective state, so
            # editing e.g. instructions never switches an agent on or off by accident.
            current = agent_config.effective(business, spec.id)
            setting, _ = AgentSetting.objects.select_for_update().get_or_create(
                business=business, agent=spec.id, defaults={'enabled': current.enabled})
            before = {'enabled': setting.enabled, 'tools': setting.tools, 'escalation': setting.escalation,
                      'instructions_changed': False, 'options': setting.options}
            if enabled is not None:
                setting.enabled = enabled
            if instructions is not None:
                before['instructions_changed'] = instructions != setting.instructions
                setting.instructions = instructions
            if tools is not None:
                setting.tools = [t for t in allowed if t in tools]
            if escalation is not None:
                setting.escalation = {**setting.escalation, **escalation}
            if qualification_options is not None:
                options = dict(setting.options or {})
                if qualification_options:
                    options['qualification'] = qualification_options
                else:
                    options.pop('qualification', None)   # back to the industry profile
                setting.options = options
            setting.updated_by = request.user
            setting.save()
            AISettingsChange.objects.create(business=business, user=request.user, action='AGENT_UPDATED', detail={
                'agent': spec.id, 'before': before,
                'after': {'enabled': setting.enabled, 'tools': setting.tools, 'escalation': setting.escalation,
                          'options': setting.options}})
        return Response(self._agents_payload(business))

    @action(detail=True, methods=['put'], url_path='agents/customer-context')
    def agent_customer_context(self, request, pk=None):
        """Phase 3: may the customer-facing agents use what a returning
        customer told the business before (customers/ai_context.py)?
        OFF | PREFERENCES. Owners and admins only; audited."""
        business = self.get_object()
        if not self._manager(business):
            return _forbidden()
        value = request.data.get('customer_context')
        allowed = [c[0] for c in type(business)._meta.get_field('ai_customer_context').choices]
        if value not in allowed:
            return _bad(f'"customer_context" must be one of: {", ".join(allowed)}.')
        if value != business.ai_customer_context:
            with transaction.atomic():
                before = business.ai_customer_context
                business.ai_customer_context = value
                business.save(update_fields=['ai_customer_context'])
                AISettingsChange.objects.create(business=business, user=request.user, action='AGENT_UPDATED',
                                                detail={'setting': 'ai_customer_context', 'before': before,
                                                        'after': value})
        return Response(self._agents_payload(business))

    @action(detail=True, methods=['get'], url_path='agents/performance')
    def agent_performance(self, request, pk=None):
        business = self.get_object()
        from .platform import access
        scope = access.scope_for(request.user, business)
        return Response(metrics.agent_performance(business, _days(request), scope=scope, user=request.user,
                                                  include_usage=self._manager(business)))

    def _observability_filters(self, request, business):
        from .agents import observability
        from .platform import access
        if not self._manager(business):
            return None, None, _forbidden("Only the business owner or an admin can see agent activity.")
        try:
            filters = observability.parse_filters(business, request.query_params)
        except observability.FilterError as e:
            return None, None, _bad(str(e))
        return filters, access.scope_for(request.user, business), None

    @action(detail=True, methods=['get'], url_path='agents/activity')
    def agent_activity(self, request, pk=None):
        """Turn-by-turn agent activity (Phase 3), plus the handovers and agent
        actions this endpoint always returned. Filters: agent, kind, location,
        department, outcome, days or date_from/date_to."""
        from django.db.models import Q

        from .agents import observability
        business = self.get_object()
        filters, scope, error = self._observability_filters(request, business)
        if error:
            return error
        agent_id = filters['agent']
        window = {'created_at__gte': filters['start'], 'created_at__lt': filters['end']}
        in_scope = scope.records_q('conversation__')
        handovers = AgentHandover.objects.filter(in_scope, business=business, **window).order_by('-created_at', '-id')
        executions = ToolExecution.objects.filter(business=business, **window).exclude(agent__in=('', 'dale')) \
            .order_by('-created_at')  # Dale, the product guide, is not part of the AI team
        if not scope.unrestricted:
            executions = executions.filter(in_scope & Q(conversation__isnull=False))
        if agent_id:
            handovers = handovers.filter(Q(from_agent=agent_id) | Q(to_agent=agent_id))
            executions = executions.filter(agent=agent_id)
        return Response({
            'period': {'from': filters['start'].isoformat(), 'to': filters['end'].isoformat(),
                       'label': filters['label']},
            'turns': observability.turn_rows(observability.activities(business, scope, filters)),
            'handovers': [{'conversation_id': h.conversation_id, 'from_agent': h.from_agent, 'to_agent': h.to_agent,
                           'reason': h.reason, 'created_at': h.created_at} for h in handovers[:50]],
            'actions': [{'id': str(e.pk), 'agent': e.agent, 'tool': e.tool,
                         'tool_name': getattr(tool_registry.get(e.tool), 'name', e.tool), 'status': e.status,
                         'by': 'rules' if e.model == 'rules' else 'agent', 'error': e.error_code or '',
                         'conversation_id': e.conversation_id, 'created_at': e.created_at} for e in executions[:50]],
        })

    @action(detail=True, methods=['get'], url_path='agents/observability')
    def agent_observability(self, request, pk=None):
        """Phase 3 summary: turns and outcomes per agent, intents, why agents
        were chosen, quality flags, tool outcomes, handovers and AI usage
        (estimated cost only, labelled as such)."""
        from .agents import observability
        business = self.get_object()
        filters, scope, error = self._observability_filters(request, business)
        if error:
            return error
        return Response(observability.summary(business, scope, filters))

    @action(detail=True, methods=['post'], url_path=r'agents/(?P<agent_id>[a-z][a-z0-9_]+)/ask')
    def agent_ask(self, request, pk=None, agent_id=None):
        business = self.get_object()  # members only (queryset is the user's businesses)
        message = request.data.get('message')
        history = request.data.get('history') or []
        if not isinstance(message, str) or not message.strip() or len(message) > staff.MAX_MESSAGE:
            return _bad(f'Ask a question of at most {staff.MAX_MESSAGE} characters.')
        if not isinstance(history, list):
            return _bad('"history" must be a list.')
        key = f'agent-ask:{request.user.pk}'
        count = cache.get_or_set(key, 0, 60)
        if count >= ASK_LIMIT_PER_MINUTE:
            return Response({'error': 'Too many questions at once. Please wait a minute.'},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        cache.incr(key)
        try:
            answer = staff.ask(request.user, business, agent_id, message.strip(), history)
        except staff.AgentNotAllowed as exc:
            return Response({'error': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except staff.AgentUnavailable as exc:
            return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(answer)

    # ── industry & business profile ──────────────────────────────────────

    def _entry(self, business, kind, entry_id):
        qs = KnowledgeEntry.objects.filter(business=business, kind=kind).select_related('source')
        return (qs.filter(pk=entry_id).first() if entry_id else None) or qs.order_by('created_at').first()

    def _industry_payload(self, business):
        template = industries.template_for(business)
        profile = {k: v for k, v in (business.profile or {}).items() if k != _ENTRIES_KEY}
        stored = (business.profile or {}).get(_ENTRIES_KEY, {})
        hours = self._entry(business, 'HOURS', stored.get('hours'))
        location = self._entry(business, 'LOCATION', stored.get('location'))
        # The profile's own "About" entry is GENERAL too; it must not tick off a GENERAL category
        # (e.g. special offers) the owner hasn't actually written.
        counts = dict(business.knowledge_entries.exclude(pk=stored.get('about') or 0)
                      .values_list('kind').annotate(n=Count('id')))
        categories = []
        for c in template.knowledge_categories:
            done = counts.get(c.kind, 0) > 0
            categories.append({'id': c.id, 'label': c.label, 'kind': c.kind, 'suggested_title': c.suggested_title,
                               'help': c.help, 'essential': c.essential, 'entries_of_kind': counts.get(c.kind, 0),
                               'done': done})
        steps = [
            {'id': 'profile', 'label': 'Tell customers about your business',
             'done': bool(profile.get('description') or profile.get('cuisine'))},
            *[{'id': f'knowledge_{c["id"]}', 'label': f'Add {c["label"].lower()}', 'done': c['done']}
              for c in categories if c['essential']],
            {'id': 'actions', 'label': 'Let the receptionist take requests (AI actions)',
             'done': business.ai_actions_enabled},
            {'id': 'live', 'label': 'Put the receptionist on your website', 'done': business.status == 'LIVE'},
        ]
        return {
            'industry': template.id, 'can_manage': self._manager(business),
            'templates': [{'id': t.id, 'name': t.name, 'description': t.description}
                          for t in industries.TEMPLATES.values()],
            'planned_industries': [{'id': i, 'name': n} for i, n in industries.PLANNED_INDUSTRIES],
            'template': {
                'id': template.id, 'name': template.name,
                'profile_fields': [{'id': f.id, 'label': f.label, 'type': f.type, 'help': f.help,
                                    'choices': [{'value': v, 'label': l} for v, l in f.choices],
                                    'min': f.min, 'max': f.max, 'max_length': f.max_length}
                                   for f in template.profile_fields],
                'knowledge_categories': categories,
                'modules': [{'id': m.id, 'name': m.name, 'description': m.description, 'status': m.status,
                             'note': m.note} for m in industries.modules_for(template)],
                'terminology': template.terminology,
                'dashboard_widgets': list(template.dashboard_widgets),
                'customer_experience': template.customer_experience,
                'workflows': [{'id': w[0], 'label': w[1], 'description': w[2], 'status': w[3]}
                              for w in template.workflows],
                'recommended_agents': list(template.recommended_agents),
            },
            'profile': profile,
            'hours': (hours.data or {}).get('days') if hours else None,
            'location': (location.data or {}) if location else None,
            'setup': {'steps': steps, 'done': sum(1 for s in steps if s['done']), 'total': len(steps)},
        }

    def _save_profile_entry(self, business, kind, title, body, data, existing):
        """Write one knowledge entry the owner gave on the setup screen through
        the existing Knowledge Centre pipeline (validated, verified, indexed).
        Returns (entry, state) with state 'unchanged' | 'queued' | 'not_queued'."""
        try:
            entry, changed = governance.save_entry(business, self.request.user, kind, title, body, data,
                                                   entry=existing, verify=True, curator=True)
        except governance.DuplicateKnowledge as exc:
            return getattr(exc.existing, 'entry', None), 'unchanged'
        if not changed:
            return entry, 'unchanged'
        job = self._queue(business, 'ENTRY', tasks.index_knowledge_source, entry.source_id, source=entry.source)
        return entry, 'queued' if job else 'not_queued'

    def _sync_primary_location(self, business, data):
        """Milestone 6: the main BusinessLocation mirrors the address and hours
        given on this screen (created only when the owner gave an address -
        never an invented one)."""
        from .models import BusinessLocation
        location, hours = data.get('location'), data.get('hours')
        primary = business.locations.filter(is_primary=True).first()
        if primary is None and not (isinstance(location, dict) and (location.get('address') or location.get('city'))):
            return
        if primary is None:
            primary = BusinessLocation(business=business, name=business.name[:150], is_primary=True, status='ACTIVE')
        if isinstance(location, dict):
            for key, limit in (('address', 500), ('city', 200), ('phone', 50), ('email', 254)):
                if key in location:
                    setattr(primary, key, (location.get(key) or '')[:limit])
        if hours is not None:
            primary.hours = hours
        primary.save()

    @action(detail=True, methods=['get', 'put'], url_path='industry')
    def industry(self, request, pk=None):
        business = self.get_object()
        if request.method == 'GET':
            return Response(self._industry_payload(business))
        if not self._manager(business):
            return _forbidden()
        data = request.data
        industry_id = data.get('industry', business.industry)
        template = industries.TEMPLATES.get(industry_id)
        if template is None:
            return _bad('Choose one of the available business types.')
        try:
            profile = industries.validate_profile(template, data.get('profile', {
                k: v for k, v in (business.profile or {}).items()
                if k != _ENTRIES_KEY and k in {f.id for f in template.profile_fields}}))
        except industries.ProfileError as exc:
            return _bad('Please check the highlighted fields.', exc.errors)
        stored = dict((business.profile or {}).get(_ENTRIES_KEY, {}))
        errors = {}
        # Validate the optional hours/location first, so nothing is saved if either is wrong.
        if data.get('hours') is not None:
            try:
                knowledge_entries.validate('HOURS', 'Opening hours', '', {'days': data['hours']})
            except knowledge_entries.EntryValidationError as exc:
                errors.update({f'hours.{k}': v for k, v in exc.errors.items()})
        if data.get('location') is not None:
            if not isinstance(data['location'], dict):
                errors['location'] = 'Must be an object.'
            else:
                try:
                    knowledge_entries.validate('LOCATION', business.name, '', data['location'])
                except knowledge_entries.EntryValidationError as exc:
                    errors.update({f'location.{k}': v for k, v in exc.errors.items()})
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        try:
            with transaction.atomic():
                jobs = []
                if data.get('hours') is not None:
                    entry, job = self._save_profile_entry(business, 'HOURS', 'Opening hours', '',
                                                          {'days': data['hours']},
                                                          self._entry(business, 'HOURS', stored.get('hours')))
                    stored['hours'] = entry.pk if entry else stored.get('hours')
                    jobs.append(job)
                if data.get('location') is not None:
                    entry, job = self._save_profile_entry(business, 'LOCATION', business.name, '', data['location'],
                                                          self._entry(business, 'LOCATION', stored.get('location')))
                    stored['location'] = entry.pk if entry else stored.get('location')
                    jobs.append(job)
                title, body = industries.describe_profile(template, business.name, profile)
                if body:
                    about = KnowledgeEntry.objects.filter(business=business, pk=stored.get('about')).first()
                    entry, job = self._save_profile_entry(business, 'GENERAL', title, body, {}, about)
                    stored['about'] = entry.pk if entry else stored.get('about')
                    jobs.append(job)
                business.industry = template.id
                business.profile = {**profile, _ENTRIES_KEY: stored}
                business.save(update_fields=['industry', 'profile', 'updated_at'])
                self._sync_primary_location(business, data)
                agent_config.invalidate(business)
                AISettingsChange.objects.create(business=business, user=request.user, action='PROFILE_UPDATED',
                                                detail={'industry': template.id, 'fields': sorted(profile)})
        except knowledge_entries.EntryValidationError as exc:
            return _bad('Please check the highlighted fields.', exc.errors)
        payload = self._industry_payload(business)
        # 'not_queued': saved, but the background worker could not be reached - the
        # Knowledge Centre shows it as failed with a Re-index button.
        payload['indexing'] = ('not_queued' if 'not_queued' in jobs else 'queued' if 'queued' in jobs else 'unchanged')
        return Response(payload)
