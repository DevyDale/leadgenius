from rest_framework import serializers
from .outbound_webhook_models import OutboundWebhook

class OutboundWebhookSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source='tenant.name', read_only=True)
    class Meta:
        model = OutboundWebhook
        fields = [
            'id', 'tenant', 'tenant_name', 'url', 'event', 'is_active', 'secret', 'created_at', 'updated_at'
        ]
        # 'tenant' is read-only: it is always derived server-side from the
        # authenticated user (see OutboundWebhookViewSet.perform_create),
        # never accepted from the client. It used to be writable here with
        # no server-side override forcing it - any authenticated user could
        # POST an arbitrary tenant id and register a webhook that silently
        # received another tenant's real lead/interaction/campaign data.
        read_only_fields = ['id', 'tenant', 'tenant_name', 'created_at', 'updated_at']
