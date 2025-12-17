from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import CampaignViewSet

router = DefaultRouter()
router.register(r'', CampaignViewSet, basename='campaign') # /api/campaigns/

urlpatterns = router.urls