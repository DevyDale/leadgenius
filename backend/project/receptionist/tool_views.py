"""
AI action (tool) management endpoints (Milestone 4), mixed into
BusinessViewSet so they share its tenant-scoped get_object():

    GET   businesses/{id}/tools/                          catalogue + this business's settings   members
    PUT   businesses/{id}/tools/                          {"actions_enabled": bool}              owner/admin
    PATCH businesses/{id}/tools/{tool}/                   {"enabled": bool, "approval": ...}     owner/admin
    GET   businesses/{id}/tool-approvals/                 actions waiting for a decision         owner/admin
    GET   businesses/{id}/tool-executions/?status=&tool=  history                                owner/admin
    GET   businesses/{id}/tool-executions/{uuid}/         one execution                          owner/admin
    POST  businesses/{id}/tool-executions/{uuid}/approve/ {"note": ""}                           owner/admin
    POST  businesses/{id}/tool-executions/{uuid}/reject/  {"note": ""}                           owner/admin

There is deliberately no endpoint that runs a tool on request: tools run
only from trusted server code (the receptionist's agent loop) or when a
person approves a pending execution. See docs/AI_TOOLS.md.
"""
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import roles
from .models import AISettingsChange, ToolExecution, ToolSetting
from .tools import engine, registry

NOT_ALLOWED = "Only the business owner or an admin can manage AI actions."
_UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'


def _forbidden(message=NOT_ALLOWED):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _name(user):
    return (user.get_full_name() or user.username).strip() if user else ''


def execution_payload(e):
    spec = registry.get(e.tool)
    lead = e.lead
    return {
        'id': str(e.pk), 'tool': e.tool, 'tool_name': spec.name if spec else e.tool,
        'category': spec.category if spec else '', 'risk': e.risk, 'status': e.status,
        'status_label': e.get_status_display(), 'actor': e.actor, 'actor_label': e.get_actor_display(),
        'requested_by_name': _name(e.requested_by), 'arguments': e.arguments, 'result': e.result,
        'error_code': e.error_code, 'error_message': e.error_message, 'provider': e.provider, 'model': e.model,
        'approval_required': e.approval_required, 'decided_by_name': _name(e.decided_by), 'decided_at': e.decided_at,
        'decision_note': e.decision_note, 'conversation_id': e.conversation_id,
        'lead': {'id': lead.pk, 'name': lead.name, 'email': lead.email, 'phone': lead.phone} if lead else None,
        'created_at': e.created_at, 'finished_at': e.finished_at,
    }


class ToolActions:

    def _tool_manager(self, business):
        return roles.can_manage_ai(self.request.user, business)

    def _tools_payload(self, business):
        settings_by_tool = {s.tool: s for s in ToolSetting.objects.filter(business=business)}
        tools = []
        for spec in registry.all_tools():
            setting = settings_by_tool.get(spec.id)
            tools.append({
                'id': spec.id, 'name': spec.name, 'description': spec.description, 'category': spec.category,
                'risk': spec.risk, 'for_receptionist': 'RECEPTIONIST' in spec.roles,
                'enabled': setting.enabled if setting else True,
                'approval': setting.approval if setting else 'DEFAULT',
                'requires_approval': engine.approval_required(spec, setting),
                'default_requires_approval': spec.default_approval or spec.risk == 'HIGH',
                'available': spec.available, 'unavailable_reason': spec.unavailable_reason,
                'parameters': [{'name': n, 'type': r['type'], 'description': r.get('description', ''),
                                'required': n in spec.required} for n, r in spec.parameters.items()],
                'output': spec.output, 'timeout_seconds': spec.timeout_seconds,
            })
        return {
            'actions_enabled': business.ai_actions_enabled,
            'can_manage': self._tool_manager(business),
            'pending_approvals': ToolExecution.objects.filter(business=business, status='AWAITING_APPROVAL').count(),
            'tools': tools,
        }

    @action(detail=True, methods=['get', 'put'], url_path='tools')
    def tools(self, request, pk=None):
        business = self.get_object()
        if request.method == 'PUT':
            if not self._tool_manager(business):
                return _forbidden()
            value = request.data.get('actions_enabled')
            if not isinstance(value, bool):
                return Response({'error': '"actions_enabled" must be true or false.'}, status=status.HTTP_400_BAD_REQUEST)
            if value and not business.ai_actions_enabled:
                from .platform import entitlements
                entitlements.require(business, 'ai_actions')   # Milestone 6: the plan must include it
            if value != business.ai_actions_enabled:
                with transaction.atomic():
                    business.ai_actions_enabled = value
                    business.save(update_fields=['ai_actions_enabled'])
                    AISettingsChange.objects.create(business=business, user=request.user,
                                                    action='ACTIONS_ENABLED' if value else 'ACTIONS_DISABLED', detail={})
        return Response(self._tools_payload(business))

    @action(detail=True, methods=['patch'], url_path=r'tools/(?P<tool_id>[a-z][a-z0-9_]+)')
    def tool_setting(self, request, pk=None, tool_id=None):
        business = self.get_object()
        if not self._tool_manager(business):
            return _forbidden()
        spec = registry.get(tool_id)
        if spec is None:
            return Response({'error': 'Unknown action.'}, status=status.HTTP_404_NOT_FOUND)
        enabled, approval = request.data.get('enabled'), request.data.get('approval')
        if enabled is not None and not isinstance(enabled, bool):
            return Response({'error': '"enabled" must be true or false.'}, status=status.HTTP_400_BAD_REQUEST)
        if approval is not None and approval not in dict(ToolSetting.APPROVAL_CHOICES):
            return Response({'error': '"approval" must be DEFAULT, ALWAYS or AUTO.'}, status=status.HTTP_400_BAD_REQUEST)
        if approval == 'AUTO' and spec.risk == 'HIGH':
            return Response({'error': 'High-risk actions always need a person’s approval.'},
                            status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            setting, _ = ToolSetting.objects.select_for_update().get_or_create(business=business, tool=spec.id)
            before = {'enabled': setting.enabled, 'approval': setting.approval}
            if enabled is not None:
                setting.enabled = enabled
            if approval is not None:
                setting.approval = approval
            setting.updated_by = request.user
            setting.save()
            AISettingsChange.objects.create(business=business, user=request.user, action='TOOL_UPDATED', detail={
                'tool': spec.id, 'before': before, 'after': {'enabled': setting.enabled, 'approval': setting.approval}})
        return Response(self._tools_payload(business))

    def _executions(self, business):
        return ToolExecution.objects.filter(business=business).select_related('lead', 'decided_by', 'requested_by')

    @action(detail=True, methods=['get'], url_path='tool-approvals')
    def tool_approvals(self, request, pk=None):
        business = self.get_object()
        if not self._tool_manager(business):
            return _forbidden()
        pending = self._executions(business).filter(status='AWAITING_APPROVAL').order_by('created_at')[:100]
        return Response([execution_payload(e) for e in pending])

    @action(detail=True, methods=['get'], url_path='tool-executions')
    def tool_executions(self, request, pk=None):
        business = self.get_object()
        if not self._tool_manager(business):
            return _forbidden()
        qs = self._executions(business)
        if request.query_params.get('status'):
            qs = qs.filter(status=request.query_params['status'].upper())
        if request.query_params.get('tool'):
            qs = qs.filter(tool=request.query_params['tool'])
        return Response([execution_payload(e) for e in qs[:100]])

    def _execution(self, business, execution_id):
        return self._executions(business).filter(pk=execution_id).first()

    @action(detail=True, methods=['get'], url_path=rf'tool-executions/(?P<execution_id>{_UUID})')
    def tool_execution(self, request, pk=None, execution_id=None):
        business = self.get_object()
        if not self._tool_manager(business):
            return _forbidden()
        execution = self._execution(business, execution_id)
        if execution is None:
            return Response({'error': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(execution_payload(execution))

    @action(detail=True, methods=['post'], url_path=rf'tool-executions/(?P<execution_id>{_UUID})/(?P<decision>approve|reject)')
    def tool_decision(self, request, pk=None, execution_id=None, decision=None):
        business = self.get_object()
        if not self._tool_manager(business):
            return _forbidden("Only the business owner or an admin can approve AI actions.")
        execution = self._execution(business, execution_id)
        if execution is None:
            return Response({'error': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        note = request.data.get('note', '')
        if not isinstance(note, str) or len(note) > 500:
            return Response({'error': '"note" must be text of at most 500 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            if decision == 'approve':
                execution = engine.approve(execution, request.user, note).execution
            else:
                execution = engine.reject(execution, request.user, note)
        except engine.DecisionError as exc:
            code = status.HTTP_403_FORBIDDEN if exc.code == 'forbidden' else status.HTTP_409_CONFLICT
            return Response({'error': exc.message, 'code': exc.code}, status=code)
        return Response(execution_payload(self._execution(business, execution.pk)))
