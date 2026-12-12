# accounts/urls.py
from django.urls import path
from .mobile_auth import apple_mobile_callback
from .views import (
    CreateCheckoutSession, StripeWebhook, TenantRegistrationView, CustomAuthToken, get_api_key, regenerate_api_key, change_password,
    setup_2fa, verify_2fa, disable_2fa, list_sessions, revoke_session, IntegrationConfigViewSet, request_account_deletion, confirm_account_deletion,
    list_team_members, create_team_invite, accept_team_invite, GoogleAuthView, AppleAuthView, SocialAuthConfigView,
    BillingStatusView, BillingQuoteView, CancelSubscriptionView, ResumeSubscriptionView, SubscriptionChangeView,
    BillingPortalView, get_2fa_status, logout_device,
    request_password_reset, confirm_password_reset, verify_email, email_verification_status, resend_verification_email,
)
from rest_framework.routers import DefaultRouter

router = DefaultRouter()
router.register(r'integrations', IntegrationConfigViewSet, basename='integration')

urlpatterns = [
    path('apple/mobile/callback/', apple_mobile_callback, name='apple-mobile-callback'),
    path('logout/', logout_device, name='account-logout'),
    # API endpoints
    path('register/', TenantRegistrationView.as_view(), name='account-register'),
    path('login/', CustomAuthToken.as_view(), name='account-login'), # Uses the custom login view
    path('google/', GoogleAuthView.as_view(), name='account-google-auth'),
    path('apple/', AppleAuthView.as_view(), name='account-apple-auth'),
    path('social-config/', SocialAuthConfigView.as_view(), name='account-social-config'),
    path('create-checkout/', CreateCheckoutSession.as_view(), name='create-checkout'),
    path('billing/status/', BillingStatusView.as_view(), name='billing-status'),
    path('billing/quote/', BillingQuoteView.as_view(), name='billing-quote'),
    path('subscription/cancel/', CancelSubscriptionView.as_view(), name='subscription-cancel'),
    path('subscription/resume/', ResumeSubscriptionView.as_view(), name='subscription-resume'),
    path('subscription/change/', SubscriptionChangeView.as_view(), name='subscription-change'),
    path('billing/portal/', BillingPortalView.as_view(), name='billing-portal'),
    path('stripe-webhook/', StripeWebhook.as_view(), name='stripe-webhook'),
    path('api-key/', get_api_key, name='get-api-key'),
    path('api-key/regenerate/', regenerate_api_key, name='regenerate-api-key'),
    path('change-password/', change_password, name='change-password'),

    # Password reset (forgot password)
    path('password/reset/request/', request_password_reset, name='password-reset-request'),
    path('password/reset/confirm/', confirm_password_reset, name='password-reset-confirm'),

    # Email verification
    path('email/verify/', verify_email, name='email-verify'),
    path('email/status/', email_verification_status, name='email-verification-status'),
    path('email/resend-verification/', resend_verification_email, name='email-resend-verification'),

    # 2FA
    path('2fa/status/', get_2fa_status, name='2fa-status'),
    path('2fa/setup/', setup_2fa, name='setup-2fa'),
    path('2fa/verify/', verify_2fa, name='verify-2fa'),
    path('2fa/disable/', disable_2fa, name='disable-2fa'),

    # Sessions
    path('sessions/', list_sessions, name='list-sessions'),
    path('sessions/revoke/', revoke_session, name='revoke-session'),

    # Account deletion
    path('account/delete/request/', request_account_deletion, name='request-account-deletion'),
    path('account/delete/confirm/', confirm_account_deletion, name='confirm-account-deletion'),

    # Team / tenant membership (Phase 1)
    path('tenants/<int:tenant_id>/team/', list_team_members, name='list-team-members'),
    path('tenants/<int:tenant_id>/team/invite/', create_team_invite, name='create-team-invite'),
    path('team/invite/<str:token>/accept/', accept_team_invite, name='accept-team-invite'),
]

urlpatterns += router.urls