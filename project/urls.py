# project/urls.py
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    

    # Internal API Routes (Tenant-filtered data)
    path('api/leads/', include('lead.urls')),
    path('api/campaigns/', include('campaign.urls')),
    path('api/interactions/', include('interaction.urls')),
    path('api/auth/', include('accounts.urls')), # <--- RENAMED
]