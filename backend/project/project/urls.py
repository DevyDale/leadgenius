from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static  # ADD THIS IMPORT
from django.views.static import serve
import os
from accounts import views
from . import health
from receptionist import experience_views

urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # Liveness/readiness - see project/health.py. /health/ must stay cheap
    # (Fly polls it frequently); /ready/ checks DB + broker only, never
    # external AI/payment providers.
    path('health/', health.health, name='health'),
    path('ready/', health.ready, name='ready'),

    # API Routes
    path('api/leads/', include('lead.urls')),
    path('api/campaigns/', include('campaign.urls')),
    path('api/interactions/', include('interaction.urls')),
    path('api/auth/', include('accounts.urls')),
    path('api/dale/', include('daleai.urls')),  # Dale AI endpoints
    path('api/receptionist/', include('receptionist.urls')),
    path('api/channels/', include('receptionist.channel_urls')),
    # Phase 5: public customer pages (docs/CUSTOMER_EXPERIENCE.md)
    path('api/public/', include('receptionist.experience_urls')),
    path('b/<slug:slug>/', experience_views.page_shell),
    re_path(r'^b/(?P<slug>[a-z0-9-]+)/(?P<rest>[a-z0-9/-]*)$', experience_views.page_shell),  # Phase 4: provider webhooks  # AI receptionist: Businesses, knowledge base, etc.

    # Root index page (optional if you want / to render index.html via view)
    path('', views.index, name='index'),
]

# Serve HTML files directly from static/html folder
urlpatterns += [
    re_path(r'^(?P<path>.*\.html)$', serve, {
        'document_root': os.path.join(settings.FRONTEND_DIR, 'static/html'),
    }),
]

# Serve static files in development (if needed)
urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)