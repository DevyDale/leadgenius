from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .dale_views import dale_guide_view, dale_thread_view, dale_threads_view
from .guide_views import (guide_analytics_view, guide_catalog_view, guide_context_view, guide_diagnose_view,
                          guide_events_view, guide_explain_view, guide_state_view, guide_verify_view)
from .views import BusinessViewSet, vapid_public_key
from .installation_views import download_wordpress_plugin, exchange_connection, plugin_connection, webflow_oauth_callback, widget_connection

router = DefaultRouter()
router.register(r'businesses', BusinessViewSet, basename='business')

urlpatterns = [
    path('installations/wordpress-plugin/', download_wordpress_plugin),
    path('installations/<uuid:public_id>/exchange/', exchange_connection),
    path('installations/<uuid:public_id>/plugin/', plugin_connection),
    path('installations/<uuid:public_id>/widget/', widget_connection),
    path('oauth/webflow/callback/', webflow_oauth_callback),
    path('vapid-public-key/', vapid_public_key, name='vapid-public-key'),
    path('guide/', dale_guide_view, name='dale-guide'),
    path('guide/threads/', dale_threads_view, name='dale-threads'),
    path('guide/threads/<int:thread_id>/', dale_thread_view, name='dale-thread'),
    path('guide/context/', guide_context_view, name='guide-context'),
    path('guide/catalog/', guide_catalog_view, name='guide-catalog'),
    path('guide/explain/<slug:feature_id>/', guide_explain_view, name='guide-explain'),
    path('guide/diagnose/', guide_diagnose_view, name='guide-diagnose'),
    path('guide/verify/', guide_verify_view, name='guide-verify'),
    path('guide/state/', guide_state_view, name='guide-state'),
    path('guide/events/', guide_events_view, name='guide-events'),
    path('guide/analytics/', guide_analytics_view, name='guide-analytics'),
    path('', include(router.urls)),
]
