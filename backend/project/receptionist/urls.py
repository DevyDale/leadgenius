from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .dale_views import dale_guide_view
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
    path('', include(router.urls)),
]
