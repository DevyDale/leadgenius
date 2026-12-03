from rest_framework import viewsets, permissions
from rest_framework.exceptions import PermissionDenied

from accounts.tenancy import accessible_tenants
from .outbound_webhook_models import OutboundWebhook
from .outbound_webhook_serializers import OutboundWebhookSerializer


class OutboundWebhookViewSet(viewsets.ModelViewSet):
    """
    Tenant-configured outbound webhooks - fired by
    interaction.outbound_webhook_utils.trigger_outbound_webhooks on real
    lead/interaction/campaign activity (see interaction/signals.py), so a
    webhook pointed at the wrong tenant is a live data leak, not just a
    display bug. tenant is always derived from the authenticated user
    (get_queryset/perform_create below) and is read-only on the serializer -
    never accepted from request data.
    """
    serializer_class = OutboundWebhookSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return OutboundWebhook.objects.filter(tenant__in=accessible_tenants(self.request.user))

    def perform_create(self, serializer):
        tenant = accessible_tenants(self.request.user).first()
        if not tenant:
            raise PermissionDenied("No active Tenant is linked to this user.")
        serializer.save(tenant=tenant)
