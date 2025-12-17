from django.contrib import admin
from django.urls import path, include, re_path
from django.http import HttpResponse
from django.conf import settings
from django.conf.urls.static import static  # ADD THIS IMPORT
from django.views.static import serve
import os
from accounts import views 

# Health check endpoint
def healthz(request):
    return HttpResponse("OK")

urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # API Routes
    path('api/leads/', include('lead.urls')),
    path('api/campaigns/', include('campaign.urls')),
    path('api/interactions/', include('interaction.urls')),
    path('api/auth/', include('accounts.urls')),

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