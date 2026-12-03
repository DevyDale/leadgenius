"""
Dale AI URL Configuration
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    DaleInsightViewSet, DaleActionViewSet, DaleLearningViewSet,
    DaleConversationViewSet, DaleConfigurationViewSet, DaleMetricViewSet
)

router = DefaultRouter()
router.register(r'insights', DaleInsightViewSet, basename='dale-insights')
router.register(r'actions', DaleActionViewSet, basename='dale-actions')
router.register(r'learning', DaleLearningViewSet, basename='dale-learning')
router.register(r'conversations', DaleConversationViewSet, basename='dale-conversations')
router.register(r'config', DaleConfigurationViewSet, basename='dale-config')
router.register(r'metrics', DaleMetricViewSet, basename='dale-metrics')

urlpatterns = [
    path('', include(router.urls)),
]
