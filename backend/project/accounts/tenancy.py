"""
The one canonical definition of "which Tenants can this user touch" -
every app that scopes data by tenant (receptionist, lead, campaign,
interaction, daleai, the outbound webhook API) should call
accessible_tenants() rather than keeping its own copy.

A user can access a Tenant two ways: they own it (Tenant.owner), or they
hold an active TenantMembership on it (invited teammate, membership not
deactivated). Several call sites around the codebase used to check only
`user.tenants` (the reverse FK from Tenant.owner) - which silently excludes
every invited team member from Leads/Campaigns/Meetings/Interactions/Dale
AI, and, worse, is also the kind of narrow check that's easy to get wrong
in the other direction (trusting a client-supplied tenant id instead of
deriving it from the user at all - see OutboundWebhookViewSet before this
fix). Centralizing it here means fixing a gap once fixes it everywhere.
"""
from django.db.models import Q

from .models import Tenant


def accessible_tenants(user):
    """Tenants the user owns or belongs to via an active TenantMembership."""
    if not user or not user.is_authenticated:
        return Tenant.objects.none()
    return Tenant.objects.filter(
        Q(owner=user) | Q(memberships__user=user, memberships__is_active=True)
    ).distinct()
