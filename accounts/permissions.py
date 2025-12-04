# accounts/permissions.py

from rest_framework import permissions
from .models import Tenant

class IsTenantUser(permissions.BasePermission):
    """
    Custom permission to ensure:
    1. The user is authenticated.
    2. The user is linked to at least one active Tenant account.
    """
    message = 'Access denied. User is not associated with an active Tenant account.'

    def has_permission(self, request, view):
        # 1. Check if the user is authenticated
        if not request.user.is_authenticated:
            return False
            
        # 2. Check if the user is linked to at least one Tenant
        # This prevents unauthorized access even if a token is present but the Tenant record is missing/inactive.
        return request.user.tenants.filter(is_active=True).exists()

class IsTenantOwner(IsTenantUser):
    """
    Custom permission for object-level checks (e.g., viewing a specific Lead/Campaign).
    Ensures the object (Lead, Campaign, Interaction) belongs to the user's Tenant.
    """
    message = 'You do not have permission to view this specific object.'

    def has_object_permission(self, request, view, obj):
        # The user must have passed IsTenantUser first.
        # Check if the object's tenant field matches the user's first tenant.
        # We assume for MVP that a user only manages one tenant.
        user_tenant = request.user.tenants.filter(is_active=True).first()
        
        # Check if the object being accessed (obj) has a 'tenant' attribute
        if hasattr(obj, 'tenant') and user_tenant:
            return obj.tenant == user_tenant
            
        # Fallback security denial
        return False