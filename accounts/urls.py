# accounts/urls.py
from django.urls import path
from .views import TenantRegistrationView, CustomAuthToken

urlpatterns = [
    # API endpoints
    path('register/', TenantRegistrationView.as_view(), name='account-register'),
    path('login/', CustomAuthToken.as_view(), name='account-login'), # Uses the custom login view
]