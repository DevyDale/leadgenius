from rest_framework.routers import DefaultRouter
from .views import InteractionViewSet, InboundEmailWebhook, MeetingBookingViewSet
from .outbound_webhook_views import OutboundWebhookViewSet


router = DefaultRouter()
router.register(r'outbound_webhooks', OutboundWebhookViewSet, basename='outbound_webhook')
router.register(r'meetings', MeetingBookingViewSet, basename='meeting')
router.register(r'', InteractionViewSet, basename='interaction') # /api/interactions/

from django.urls import path

# inbound_email_webhook/ must come before router.urls - InteractionViewSet is
# registered at the router's root (r''), whose detail route
# (^(?P<pk>[^/.]+)/$) would otherwise match "inbound_email_webhook" as a pk
# and shadow this path entirely (a real bug: this endpoint was unreachable
# at its intended URL, always 401'ing via IsTenantUser on the wrong view).
urlpatterns = [
	path('inbound_email_webhook/', InboundEmailWebhook.as_view(), name='inbound_email_webhook'),
] + router.urls