from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import LeadViewSet, external_lead_capture

router = DefaultRouter()
router.register(r'', LeadViewSet, basename='lead') # /api/leads/

urlpatterns = [
    # External endpoint: /api/leads/capture/
    path('capture/', external_lead_capture, name='external-lead-capture'),
] + router.urls