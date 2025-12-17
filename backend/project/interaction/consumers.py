# interaction/consumers.py

import json
from channels.generic.websocket import AsyncWebsocketConsumer

class DashboardConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        # A user (tenant) connects to their own dashboard group
        self.tenant_id = str(self.scope["user"].tenants.first().id)
        self.dashboard_group_name = f'dashboard_{self.tenant_id}'

        # Join the group (e.g., all live dashboards for this tenant)
        await self.channel_layer.group_add(
            self.dashboard_group_name,
            self.channel_name
        )
        await self.accept()

    async def disconnect(self, close_code):
        # Leave the group
        await self.channel_layer.group_discard(
            self.dashboard_group_name,
            self.channel_name
        )

    # Receive message from dashboard group (e.g., sent from a Celery task)
    async def send_realtime_update(self, event):
        """Called when a Celery task finishes or a lead replies."""
        message = event['message']

        # Send message to WebSocket
        await self.send(text_data=json.dumps({
            'update_type': event['update_type'],
            'data': message
        }))