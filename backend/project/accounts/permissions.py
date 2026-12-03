# accounts/permissions.py

from rest_framework import permissions
from .tenancy import accessible_tenants

class IsTenantUser(permissions.BasePermission):
    """
    Custom permission to ensure:
    1. The user is authenticated.
    2. The user can access at least one Tenant account - as owner, or as
       an active member (see accounts.tenancy.accessible_tenants). This
       used to check only `user.tenants` (owned tenants only), which
       denied every invited team member access to anything gated by this
       permission.
    """
    message = 'Access denied. User is not associated with an active Tenant account.'

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return accessible_tenants(request.user).exists()

class IsTenantOwner(IsTenantUser):
    """
    Object-level check: does the object's tenant belong to one this user
    can access (owner or active member)? Despite the name (kept for
    backward compatibility with any existing references), this is not
    owner-only - "Owner" here refers to object ownership by a Tenant the
    user can access, not to the Tenant.owner field specifically. Previously
    this compared against a single `user.tenants.first()`, which broke for
    any user who owns/belongs to more than one Tenant and excluded team
    members entirely.
    """
    message = 'You do not have permission to view this specific object.'

    def has_object_permission(self, request, view, obj):
        if not hasattr(obj, 'tenant'):
            return False
        return accessible_tenants(request.user).filter(pk=obj.tenant_id).exists()