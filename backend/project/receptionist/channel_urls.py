from django.urls import path

from .verification_views import verify_contact_page
from .webhook_views import channel_webhook

urlpatterns = [
    path('webhooks/<slug:provider>/<str:key>/', channel_webhook),
    path('webhooks/<slug:provider>/<str:key>/<slug:sub>/', channel_webhook),
    path('verify-contact/<str:token>/', verify_contact_page),
]
