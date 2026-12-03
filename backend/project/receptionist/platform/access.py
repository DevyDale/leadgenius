"""
Who in the team may see which records (Milestone 6): location and department
scoping on top of the existing tenant roles (receptionist/roles.py).

Rules (owner decision C, docs/M6_ARCHITECTURE_AUDIT.md):
* OWNER and ADMIN see everything in the business.
* A MEMBER sees everything too, until an owner/admin restricts them:
    - location_scope SELECTED   -> only records at their locations
    - department_scope SELECTED -> only records of departments they belong to
* Records with no location (or no department) are not hidden by that rule:
  most conversations are never placed, and hiding them would hide the
  business's day-to-day work from everyone who was restricted.
* Restrictions keep applying if the plan later stops including access
  control - access never widens silently.

Everything here is evaluated in Django from the signed-in user; nothing a
client or an AI sends can change it.
"""
from dataclasses import dataclass

from django.db.models import Q

from .. import roles


@dataclass(frozen=True)
class Scope:
    role: str                       # OWNER | ADMIN | MEMBER | None (no access)
    location_ids: frozenset = None  # None = all locations
    department_ids: frozenset = None

    @property
    def unrestricted(self):
        return self.location_ids is None and self.department_ids is None

    @property
    def is_manager_role(self):
        return self.role in roles.CURATOR_ROLES

    def records_q(self, prefix=''):
        """A Q() for CapturedLead / ChatConversation (prefix e.g. 'conversation__')."""
        q = Q()
        if self.location_ids is not None:
            q &= Q(**{f'{prefix}business_location__isnull': True}) | Q(**{f'{prefix}business_location_id__in': self.location_ids})
        if self.department_ids is not None:
            q &= Q(**{f'{prefix}department__isnull': True}) | Q(**{f'{prefix}department_id__in': self.department_ids})
        return q

    def can_see(self, record):
        loc, dept = getattr(record, 'business_location_id', None), getattr(record, 'department_id', None)
        if self.location_ids is not None and loc is not None and loc not in self.location_ids:
            return False
        if self.department_ids is not None and dept is not None and dept not in self.department_ids:
            return False
        return True

    def can_see_location(self, location_id):
        return self.location_ids is None or location_id in self.location_ids


NO_ACCESS = Scope(role=None, location_ids=frozenset(), department_ids=frozenset())


def scope_for(user, business):
    """The user's scope in this business (cached on the business instance per request)."""
    cache = getattr(business, '_scope_cache', None)
    if cache is None:
        cache = business._scope_cache = {}
    key = getattr(user, 'pk', None)
    if key in cache:
        return cache[key]
    role = roles.business_role(user, business)
    if role is None:
        scope = NO_ACCESS
    elif role in roles.CURATOR_ROLES:
        scope = Scope(role)
    else:
        scope = _member_scope(user, business, role)
    cache[key] = scope
    return scope


def _member_scope(user, business, role):
    from accounts.models import TenantMembership
    from ..models import DepartmentMembership, MemberAccess

    membership = TenantMembership.objects.filter(tenant_id=business.tenant_id, user=user, is_active=True).first()
    access = MemberAccess.objects.filter(membership=membership).first() if membership else None
    if access is None:
        return Scope(role)
    location_ids = department_ids = None
    if access.location_scope == 'SELECTED':
        location_ids = frozenset(access.locations.filter(business=business).values_list('id', flat=True))
    if access.department_scope == 'SELECTED':
        department_ids = frozenset(DepartmentMembership.objects.filter(
            user=user, department__business=business).values_list('department_id', flat=True))
    return Scope(role, location_ids, department_ids)


def is_department_manager(user, department):
    from ..models import DepartmentMembership
    return DepartmentMembership.objects.filter(department=department, user=user, role='MANAGER').exists()


def can_manage_department(user, department):
    """Owners/admins manage every department; a department's managers manage theirs."""
    return roles.business_role(user, department.business) in roles.CURATOR_ROLES or is_department_manager(user, department)


# ── Notification recipients (Milestone 6.1) ──────────────────────────────

def can_receive(user, business, record=None):
    """May this user be sent a notification about `record` (a conversation or
    lead of `business`, or None for a business-wide notice)? The same rules as
    the REST endpoints: an active role in the business, and the record within
    their location/department scope. Removed team members get nothing."""
    scope = scope_for(user, business)
    if scope.role is None:
        return False
    return record is None or scope.can_see(record)


def allowed_recipients(business, user_ids, record=None):
    """The subset of user_ids that may receive a notification about record."""
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.filter(pk__in=set(user_ids), is_active=True)
    return {u.pk for u in users if can_receive(u, business, record)}


def filter_subscriptions(subscriptions, business, record=None):
    """Push subscriptions whose owner may receive a notification about record."""
    subscriptions = list(subscriptions)
    allowed = allowed_recipients(business, {s.user_id for s in subscriptions if s.user_id}, record)
    return [s for s in subscriptions if s.user_id in allowed]
