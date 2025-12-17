# accounts/urls.py
from django.urls import path
from .views import CreateCheckoutSession, StripeWebhook, TenantRegistrationView, CustomAuthToken

urlpatterns = [
    # API endpoints
    path('register/', TenantRegistrationView.as_view(), name='account-register'),
    path('login/', CustomAuthToken.as_view(), name='account-login'), # Uses the custom login view
    path('create-checkout/', CreateCheckoutSession.as_view(), name='create-checkout'),
    path('stripe-webhook/', StripeWebhook.as_view(), name='stripe-webhook'),
]