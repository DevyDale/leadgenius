"""
Business-level roles for receptionist features, derived from the existing
accounts.TenantMembership roles (no new role model). Every check runs in
Django; nothing an AI produces can change the answer.

    OWNER   tenant owner, or an OWNER membership
    ADMIN   ADMIN membership
    MEMBER  any other active membership
"""
from accounts.models import TenantMembership

CURATOR_ROLES = ('OWNER', 'ADMIN')


def business_role(user, business):
    if not user or not user.is_authenticated:
        return None
    tenant = business.tenant
    if tenant.owner_id == user.pk:
        return 'OWNER'
    membership = (TenantMembership.objects.filter(tenant=tenant, user=user, is_active=True)
                  .values_list('role', flat=True).first())
    return membership


def can_curate_knowledge(user, business):
    """Verify information, mark it outdated, resolve conflicts, delete entries."""
    return business_role(user, business) in CURATOR_ROLES


def can_manage_ai(user, business):
    """Approve or block AI providers, choose task models, see workspace-wide AI spend."""
    return business_role(user, business) in CURATOR_ROLES
