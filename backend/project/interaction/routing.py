# interaction/routing.py

from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    # Example URL: ws://127.0.0.1:8000/ws/dashboard/
    re_path(r'ws/dashboard/$', consumers.DashboardConsumer.as_asgi()),
]