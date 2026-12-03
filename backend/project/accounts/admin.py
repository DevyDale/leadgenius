# accounts/admin.py
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from .models import Tenant, Subscription, TenantMembership, TenantInvite, TermsAcceptance

# Make User admin prettier
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'date_joined', 'is_staff')
    list_filter = ('is_staff', 'is_superuser', 'date_joined')
    search_fields = ('username', 'email')

admin.site.unregister(User)
admin.site.register(User, CustomUserAdmin)

@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'is_active', 'created_at', 'brevo_subaccount_id')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'owner__username', 'owner__email')
    readonly_fields = ('api_key', 'brevo_subaccount_id', 'brevo_api_key', 'created_at')
    
    fieldsets = (
        ("Business Info", {"fields": ("name", "owner", "is_active")}),
        ("API & Integration", {"fields": ("api_key", "brevo_subaccount_id", "brevo_api_key")}),
        ("Timestamps", {"fields": ("created_at",)}),
    )

@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('tenant', 'plan', 'status', 'location_count', 'current_period_end')
    list_filter = ('plan', 'status')
    search_fields = ('tenant__name', 'tenant__owner__email')
    readonly_fields = ('stripe_customer_id', 'stripe_subscription_id', 'current_period_end')

@admin.register(TenantMembership)
class TenantMembershipAdmin(admin.ModelAdmin):
    list_display = ('tenant', 'user', 'role', 'is_active', 'created_at')
    list_filter = ('role', 'is_active')
    search_fields = ('tenant__name', 'user__username', 'user__email')

@admin.register(TenantInvite)
class TenantInviteAdmin(admin.ModelAdmin):
    list_display = ('tenant', 'email', 'role', 'status', 'created_at')
    list_filter = ('role', 'status')
    search_fields = ('tenant__name', 'email')
    readonly_fields = ('token', 'created_at', 'accepted_at')

@admin.register(TermsAcceptance)
class TermsAcceptanceAdmin(admin.ModelAdmin):
    list_display = ('user', 'version', 'accepted_at', 'ip_address')
    list_filter = ('version',)
    search_fields = ('user__username', 'user__email')
    readonly_fields = ('user', 'version', 'accepted_at', 'ip_address')