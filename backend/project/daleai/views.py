"""
Dale AI Views
API endpoints for AI insights, recommendations, and interactions
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
from django.db.models import Q, Count

from accounts.tenancy import accessible_tenants
from .models import (
    DaleInsight, DaleAction, DaleLearning,
    DaleConversation, DaleConfiguration, DaleMetric
)
from .serializers import (
    DaleInsightSerializer, DaleActionSerializer, DaleLearningSerializer,
    DaleConversationSerializer, DaleConfigurationSerializer, DaleMetricSerializer,
    DaleInsightActionSerializer, DaleAskSerializer, DaleRecommendationRequestSerializer
)


class DaleInsightViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Dale AI insights and recommendations. Insights are only
    ever created server-side (see the post_save signals in
    daleai/signals.py that react to Lead/Interaction/Campaign/CampaignLead
    activity) - there's no client-supplied tenant on this serializer for
    a manual POST to assign correctly, so direct creation used to hit an
    unhandled IntegrityError (a 500) instead of a clean response. Rather
    than inventing a tenant-assignment behavior for a creation path that
    was never meant to be called directly, POST is refused outright.
    """
    serializer_class = DaleInsightSerializer
    permission_classes = [IsAuthenticated]

    def create(self, request, *args, **kwargs):
        return Response(
            {"detail": "Insights are generated automatically and can't be created directly."},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )

    def get_queryset(self):
        """Filter insights by tenant (owner or active member) or direct user assignment"""
        user = self.request.user
        queryset = DaleInsight.objects.filter(
            Q(tenant__in=accessible_tenants(user)) | Q(user=user)
        )
        
        # Filter parameters
        is_read = self.request.query_params.get('is_read')
        priority = self.request.query_params.get('priority')
        insight_type = self.request.query_params.get('type')
        
        if is_read is not None:
            queryset = queryset.filter(is_read=is_read.lower() == 'true')
        if priority:
            queryset = queryset.filter(priority=priority.upper())
        if insight_type:
            queryset = queryset.filter(insight_type=insight_type.upper())
        
        return queryset.order_by('-created_at')
    
    @action(detail=False, methods=['get'])
    def unread_count(self, request):
        """Get count of unread insights"""
        count = self.get_queryset().filter(is_read=False).count()
        return Response({'unread_count': count})
    
    @action(detail=False, methods=['get'])
    def by_priority(self, request):
        """Get insights grouped by priority"""
        queryset = self.get_queryset()
        results = {
            'critical': queryset.filter(priority='CRITICAL', is_read=False).count(),
            'high': queryset.filter(priority='HIGH', is_read=False).count(),
            'medium': queryset.filter(priority='MEDIUM', is_read=False).count(),
            'low': queryset.filter(priority='LOW', is_read=False).count(),
        }
        return Response(results)
    
    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        """Mark insight as read"""
        insight = self.get_object()
        insight.is_read = True
        insight.read_at = timezone.now()
        insight.save()
        return Response({'status': 'marked as read'})
    
    @action(detail=True, methods=['post'])
    def mark_actioned(self, request, pk=None):
        """Mark insight as actioned"""
        insight = self.get_object()
        insight.is_actioned = True
        insight.actioned_at = timezone.now()
        insight.save()
        return Response({'status': 'marked as actioned'})
    
    @action(detail=True, methods=['post'])
    def dismiss(self, request, pk=None):
        """Dismiss insight"""
        insight = self.get_object()
        insight.is_dismissed = True
        insight.save()
        return Response({'status': 'dismissed'})
    
    @action(detail=False, methods=['post'])
    def bulk_action(self, request):
        """Perform bulk actions on insights"""
        serializer = DaleInsightActionSerializer(data=request.data)
        if serializer.is_valid():
            action_type = serializer.validated_data['action']
            insight_ids = serializer.validated_data['insight_ids']
            
            insights = self.get_queryset().filter(id__in=insight_ids)
            
            if action_type == 'read':
                insights.update(is_read=True, read_at=timezone.now())
            elif action_type == 'dismiss':
                insights.update(is_dismissed=True)
            elif action_type == 'action':
                insights.update(is_actioned=True, actioned_at=timezone.now())
            
            return Response({'status': f'{insights.count()} insights {action_type}ed'})
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class DaleActionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Dale AI action history (read-only)
    """
    serializer_class = DaleActionSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter actions by tenant (owner or active member)"""
        return DaleAction.objects.filter(tenant__in=accessible_tenants(self.request.user)).order_by('-created_at')
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Get action statistics"""
        queryset = self.get_queryset()
        total_actions = queryset.count()
        successful_actions = queryset.filter(is_success=True).count()
        success_rate = (successful_actions / total_actions * 100) if total_actions > 0 else 0
        
        # Actions by type
        by_type = queryset.values('action_type').annotate(count=Count('id'))
        
        return Response({
            'total_actions': total_actions,
            'successful_actions': successful_actions,
            'success_rate': round(success_rate, 2),
            'by_type': list(by_type)
        })


class DaleLearningViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Dale AI learning data (read-only)
    """
    serializer_class = DaleLearningSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter learning data by tenant (owner or active member)"""
        return DaleLearning.objects.filter(tenant__in=accessible_tenants(self.request.user)).order_by('-created_at')


class DaleConversationViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Dale AI conversations
    """
    serializer_class = DaleConversationSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter conversations by user"""
        return DaleConversation.objects.filter(user=self.request.user)
    
    # Deprecated in Milestone 6 (docs/PLATFORM.md, "DaleAI ask"). It used to
    # answer with invented figures ("12 high-priority contacts", "8.5% reply
    # rate") that came from no data. The answers were removed straight away;
    # the endpoint stays, with the same response keys, so any external client
    # keeps working and is told where to go instead. Planned removal: after
    # the sunset date below, once no calls are seen in the server logs.
    ASK_SUNSET = 'Wed, 30 Jun 2027 00:00:00 GMT'
    ASK_REPLACEMENT = '/api/receptionist/businesses/{business_id}/agents/assistant/ask/'
    ASK_MESSAGE = ('This assistant has been retired and no longer answers questions. Ask the Business Assistant '
                   'in your LeadGenius dashboard (AI Agents) instead - it answers from your real business records.')

    @action(detail=False, methods=['post'])
    def ask(self, request):
        """DEPRECATED - see the comment above. Returns a structured deprecation
        answer (never a generated or invented one). The question is still
        recorded, as before, so the conversation history stays complete."""
        import logging
        logging.getLogger(__name__).warning('Deprecated endpoint dale/conversations/ask called by user %s',
                                            request.user.pk)
        serializer = DaleAskSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        question = serializer.validated_data['question']
        context = serializer.validated_data.get('context', {})
        session_id = serializer.validated_data.get('session_id', f'session_{timezone.now().timestamp()}')
        tenant = accessible_tenants(request.user).first()
        DaleConversation.objects.create(tenant=tenant, user=request.user, session_id=session_id, role='USER',
                                        message=question, context_data=context)
        DaleConversation.objects.create(tenant=tenant, user=request.user, session_id=session_id, role='DALE',
                                        message=self.ASK_MESSAGE, confidence=None)
        response = Response({
            'session_id': session_id,
            'question': question,
            'answer': self.ASK_MESSAGE,
            'confidence': None,
            'deprecated': True,
            'deprecation': {
                'code': 'endpoint_deprecated',
                'replacement': self.ASK_REPLACEMENT,
                'sunset': self.ASK_SUNSET,
                'documentation': 'docs/PLATFORM.md#daleai-ask-deprecation',
            },
        })
        response['Deprecation'] = 'true'
        response['Sunset'] = self.ASK_SUNSET
        response['Link'] = '</api/receptionist/businesses/>; rel="successor-version"'
        return response


class DaleConfigurationViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Dale AI configuration
    """
    serializer_class = DaleConfigurationSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Get configuration for a tenant the user can access (owner or active member)"""
        return DaleConfiguration.objects.filter(tenant__in=accessible_tenants(self.request.user))

    def _require_admin(self, config):
        """Milestone 6.1: account-wide AI settings are an OWNER/ADMIN decision;
        members can still read them."""
        from accounts.models import TenantMembership
        user = self.request.user
        if config.tenant.owner_id == user.pk:
            return
        if not TenantMembership.objects.filter(tenant=config.tenant, user=user, is_active=True,
                                               role__in=('OWNER', 'ADMIN')).exists():
            raise PermissionDenied('Only the account owner or an admin can change these settings.')

    def create(self, request, *args, **kwargs):
        # There is no client-supplied tenant on this serializer; a configuration
        # row belongs to an account and is managed through update/toggle.
        return Response({'detail': 'Settings are created with the account and can only be changed.'},
                        status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def perform_update(self, serializer):
        self._require_admin(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._require_admin(instance)
        instance.delete()

    @action(detail=True, methods=['post'])
    def toggle_feature(self, request, pk=None):
        """Toggle a Dale AI feature on/off"""
        config = self.get_object()
        self._require_admin(config)
        feature = request.data.get('feature')
        
        feature_map = {
            'proactive_suggestions': 'enable_proactive_suggestions',
            'auto_optimization': 'enable_auto_optimization',
            'voice_assistant': 'enable_voice_assistant',
            'auto_replies': 'enable_auto_replies',
            'learning': 'enable_learning',
        }
        
        if feature in feature_map:
            field = feature_map[feature]
            current_value = getattr(config, field)
            setattr(config, field, not current_value)
            config.save()
            return Response({
                'feature': feature,
                'enabled': getattr(config, field)
            })
        
        return Response({'error': 'Invalid feature'}, status=status.HTTP_400_BAD_REQUEST)


class DaleMetricViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Dale AI performance metrics (read-only)
    """
    serializer_class = DaleMetricSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """Filter metrics by tenant (owner or active member)"""
        return DaleMetric.objects.filter(tenant__in=accessible_tenants(self.request.user)).order_by('-created_at')
    
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Get summary of Dale AI performance"""
        queryset = self.get_queryset()
        
        # Get latest metrics by type
        metrics = {}
        for metric_type in ['RESPONSE_TIME', 'ACCURACY', 'USER_SATISFACTION', 'ACTION_SUCCESS_RATE', 'RECOMMENDATION_ACCEPTANCE']:
            latest = queryset.filter(metric_type=metric_type).first()
            if latest:
                metrics[metric_type.lower()] = {
                    'value': latest.value,
                    'unit': latest.unit,
                    'period_start': latest.period_start,
                    'period_end': latest.period_end
                }
        
        return Response(metrics)
