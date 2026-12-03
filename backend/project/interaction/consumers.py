# interaction/consumers.py
#
# Live outbound-campaign updates (campaign/tasks.py sends 'message_sent' to
# the group "dashboard_<tenant id>").
#
# Milestone 6.1 note: this consumer is NOT mounted - project/asgi.py serves
# HTTP only and no client opens ws/dashboard/. It is kept, but hardened to
# fail closed so mounting it later cannot leak data:
#   * anonymous connections are refused;
#   * the account comes from the signed-in user's active owner/membership
#     (accessible_tenants), never from the client;
#   * only OWNER and ADMIN may join, because the events are account-wide
#     outbound activity that is not scoped to locations or departments, and
#     a restricted member must not receive records they cannot open.
import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer


@database_sync_to_async
def _admin_tenant_id(user):
    from accounts.models import TenantMembership
    from accounts.tenancy import accessible_tenants

    if not user or not user.is_authenticated:
        return None
    for tenant in accessible_tenants(user).order_by('pk'):
        if tenant.owner_id == user.pk or TenantMembership.objects.filter(
                tenant=tenant, user=user, is_active=True, role__in=('OWNER', 'ADMIN')).exists():
            return tenant.pk
    return None


class DashboardConsumer(AsyncWebsocketConsumer):
    dashboard_group_name = None

    async def connect(self):
        tenant_id = await _admin_tenant_id(self.scope.get("user"))
        if tenant_id is None:
            await self.close(code=4403)
            return
        self.tenant_id = str(tenant_id)
        self.dashboard_group_name = f'dashboard_{self.tenant_id}'
        await self.channel_layer.group_add(self.dashboard_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if self.dashboard_group_name:
            await self.channel_layer.group_discard(self.dashboard_group_name, self.channel_name)

    # Receive message from dashboard group (e.g., sent from a Celery task)
    async def send_realtime_update(self, event):
        """Called when a Celery task finishes or a lead replies."""
        await self.send(text_data=json.dumps({'update_type': event['update_type'], 'data': event['message']}))
