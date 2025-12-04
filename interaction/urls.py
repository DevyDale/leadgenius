from rest_framework.routers import DefaultRouter
from .views import InteractionViewSet

router = DefaultRouter()
router.register(r'', InteractionViewSet, basename='interaction') # /api/interactions/

urlpatterns = router.urls