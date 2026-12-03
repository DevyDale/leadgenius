"""
AI provider settings and usage endpoints (Milestone 3), mixed into
BusinessViewSet so they share its tenant-scoped get_object():

    GET    businesses/{id}/ai/settings/                providers, models, task choices, recent changes
    POST   businesses/{id}/ai/providers/{provider}/    {"approved": true|false|null}   owner/admin
    PUT    businesses/{id}/ai/tasks/{task}/            {"provider": ..., "model": ...}  owner/admin
    DELETE businesses/{id}/ai/tasks/{task}/            back to the default             owner/admin
    GET    businesses/{id}/ai/usage/?days=30&scope=business|workspace

Credentials never appear in any response: a provider is only reported as
connected or not. Every change is written to AISettingsChange. Model
selection and fallback run only in Django (ai_policy / ai_providers);
the web and Flutter apps display and edit these settings, nothing more.
See docs/AI_PROVIDERS.md.
"""
from django.conf import settings
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import ai_client, ai_policy, ai_registry, ai_usage, roles
from .models import AIProviderApproval, AISettingsChange, AITaskPreference, AIUsageRecord

NOT_ALLOWED = "Only the business owner or an admin can change AI settings."
PROVIDER_STATUS_LABELS = {
    'available': 'Ready',
    'not_configured': 'Not connected',
    'not_approved': 'Not approved',
    'temporarily_unavailable': 'Temporarily unavailable',
}


def _forbidden(message=NOT_ALLOWED):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _model_payload(info):
    pricing = None
    if info.pricing is not None:
        pricing = {'input_per_million': str(info.pricing.input_per_million),
                   'output_per_million': str(info.pricing.output_per_million),
                   'currency': info.pricing.currency, 'version': info.pricing.version}
    return {'id': info.key, 'provider': info.provider, 'model': info.model, 'name': info.name, 'tier': info.tier,
            'available': info.available, 'note': info.note, 'context_window': info.context_window,
            'max_output_tokens': info.max_output_tokens, 'capabilities': info.capabilities(), 'pricing': pricing}


def _user_name(user):
    if user is None:
        return ''
    return (user.get_full_name() or user.username or '').strip()


class AISettingsActions:

    def _ai_manager(self, business):
        return roles.can_manage_ai(self.request.user, business)

    def _audit(self, business, action_name, detail):
        AISettingsChange.objects.create(business=business, user=self.request.user, action=action_name, detail=detail)

    def _settings_payload(self, business):
        allowed = ai_policy.approved_providers(business=business)
        providers = []
        for provider_id, info in ai_registry.PROVIDERS.items():
            approved, source = ai_policy.approval_for(business.pk, provider_id)
            configured = ai_policy.provider_configured(provider_id)
            models = ai_registry.provider_models(provider_id)
            if not configured:
                state = 'not_configured'
            elif not approved:
                state = 'not_approved'
            elif models and all(ai_policy.circuit_open(provider_id, m.model) for m in models):
                state = 'temporarily_unavailable'
            else:
                state = 'available'
            needs = [name for name in (ai_client.PROVIDERS[provider_id]['key_setting'], info.model_setting)
                     if name and not getattr(settings, name, None)]
            providers.append({
                'id': provider_id, 'name': info.name, 'description': info.description,
                'requires_explicit_approval': info.requires_explicit_approval,
                'approved': approved, 'approval_source': source, 'configured': configured,
                # Which server settings an operator must set - names only, never values.
                'setup_settings': [] if configured else needs,
                'status': state, 'status_label': PROVIDER_STATUS_LABELS[state],
                'models': [_model_payload(m) for m in models],
            })
        preferences = {p.task: p for p in AITaskPreference.objects.filter(business=business)}
        tasks = []
        for task_id, profile in ai_registry.TASK_PROFILES.items():
            candidates, excluded = ai_policy.plan(task_id, business=business, include_runtime=False)
            preference = preferences.get(task_id)
            pref_payload = None
            if preference:
                pref_reason = next((r for p, m, r in excluded if (p, m) == (preference.provider, preference.model)), '')
                pref_payload = {'provider': preference.provider, 'model': preference.model,
                                'name': ai_registry.model_info(preference.provider, preference.model).name,
                                'in_use': not pref_reason, 'reason': pref_reason}
            tasks.append({
                'id': task_id, 'label': profile.label, 'description': profile.description,
                'realtime': profile.realtime, 'preference': pref_payload,
                'active': ({'provider': candidates[0].provider, 'model': candidates[0].model,
                            'name': candidates[0].info.name} if candidates else None),
                'fallbacks': [{'provider': c.provider, 'model': c.model, 'name': c.info.name} for c in candidates[1:]],
            })
        changes = [{'action': c.action, 'label': c.get_action_display(), 'detail': c.detail,
                    'user_name': _user_name(c.user), 'created_at': c.created_at}
                   for c in business.ai_settings_changes.select_related('user')[:10]]
        return {'can_manage': self._ai_manager(business), 'providers': providers, 'tasks': tasks,
                'approved_providers': sorted(allowed), 'recent_changes': changes,
                'pricing_sources': ai_registry.PRICING_SOURCES}

    @action(detail=True, methods=['get'], url_path='ai/settings')
    def ai_settings(self, request, pk=None):
        return Response(self._settings_payload(self.get_object()))

    @action(detail=True, methods=['post'], url_path=r'ai/providers/(?P<provider>[a-z0-9_-]+)')
    def ai_provider_approval(self, request, pk=None, provider=None):
        business = self.get_object()
        if not self._ai_manager(business):
            return _forbidden()
        if provider not in ai_registry.PROVIDERS:
            return Response({'error': 'Unknown AI provider.'}, status=status.HTTP_404_NOT_FOUND)
        if 'approved' not in request.data:
            return Response({'error': 'Say whether this provider is approved.'}, status=status.HTTP_400_BAD_REQUEST)
        value = request.data.get('approved')
        if value is not None and not isinstance(value, bool):
            return Response({'error': '"approved" must be true, false or null.'}, status=status.HTTP_400_BAD_REQUEST)
        before = ai_policy.approval_for(business.pk, provider)
        with transaction.atomic():
            if value is None:
                AIProviderApproval.objects.filter(business=business, provider=provider).delete()
                action_name = 'PROVIDER_RESET'
            else:
                AIProviderApproval.objects.update_or_create(
                    business=business, provider=provider, defaults={'approved': value, 'updated_by': request.user})
                action_name = 'PROVIDER_APPROVED' if value else 'PROVIDER_BLOCKED'
            self._audit(business, action_name, {'provider': provider, 'before': {'approved': before[0], 'source': before[1]}})
            transaction.on_commit(lambda: ai_policy.invalidate(business.pk))
        ai_policy.invalidate(business.pk)
        return Response(self._settings_payload(business))

    @action(detail=True, methods=['put', 'delete'], url_path=r'ai/tasks/(?P<task>[a-z_]+)')
    def ai_task_preference(self, request, pk=None, task=None):
        business = self.get_object()
        if not self._ai_manager(business):
            return _forbidden()
        if task not in ai_registry.TASK_PROFILES:
            return Response({'error': 'Unknown kind of AI work.'}, status=status.HTTP_404_NOT_FOUND)
        existing = AITaskPreference.objects.filter(business=business, task=task).first()
        if request.method == 'DELETE':
            if existing:
                with transaction.atomic():
                    existing.delete()
                    self._audit(business, 'TASK_MODEL_CLEARED', {'task': task, 'before': f'{existing.provider}:{existing.model}'})
            ai_policy.invalidate(business.pk)
            return Response(self._settings_payload(business))
        provider, model = request.data.get('provider'), request.data.get('model')
        info = ai_registry.models().get(f'{provider}:{model}')
        if info is None:
            return Response({'error': 'Choose one of the listed models.', 'fields': {'model': 'Unknown model.'}},
                            status=status.HTTP_400_BAD_REQUEST)
        if not info.available:
            return Response({'error': f'{info.name} is not available.'}, status=status.HTTP_400_BAD_REQUEST)
        provider_name = ai_registry.PROVIDERS[provider].name
        if not ai_policy.approval_for(business.pk, provider)[0]:
            return Response({'error': f'Approve {provider_name} for this business first.'}, status=status.HTTP_400_BAD_REQUEST)
        if not ai_policy.provider_configured(provider):
            return Response({'error': f'{provider_name} is not connected to LeadGenius yet.'},
                            status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            AITaskPreference.objects.update_or_create(
                business=business, task=task, defaults={'provider': provider, 'model': model, 'updated_by': request.user})
            self._audit(business, 'TASK_MODEL_SET', {
                'task': task, 'model': info.key, 'before': f'{existing.provider}:{existing.model}' if existing else None})
        ai_policy.invalidate(business.pk)
        return Response(self._settings_payload(business))

    @action(detail=True, methods=['get'], url_path='ai/usage')
    def ai_usage(self, request, pk=None):
        business = self.get_object()
        try:
            days = max(1, min(365, int(request.query_params.get('days', 30))))
        except ValueError:
            return Response({'error': '"days" must be a number.'}, status=status.HTTP_400_BAD_REQUEST)
        scope = request.query_params.get('scope', 'business')
        if scope == 'workspace':
            if not self._ai_manager(business):
                return _forbidden("Only the business owner or an admin can see workspace-wide AI usage.")
            records = AIUsageRecord.objects.filter(tenant_id=business.tenant_id)
            payload = ai_usage.report(records, days)
            names = dict(business.tenant.businesses.values_list('pk', 'name'))
            payload['by_business'] = [
                {**row, 'label': names.get(row['key'], 'Workspace (not tied to one business)')}
                for row in ai_usage._breakdown(records.filter(created_at__gte=payload['since']), 'business')]
        elif scope == 'business':
            payload = ai_usage.report(AIUsageRecord.objects.filter(business=business), days)
        else:
            return Response({'error': '"scope" must be business or workspace.'}, status=status.HTTP_400_BAD_REQUEST)
        payload['scope'] = scope
        return Response(payload)
