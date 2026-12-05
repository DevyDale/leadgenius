"""
Server-side capability enforcement for business endpoints (Milestone 6).

BusinessViewSet.get_object() calls check(view, business): when the action is
listed here, the business must be entitled to the capability or the request
fails with the standard EntitlementError body (403, code
'capability_unavailable', with the upgrade path). Hiding a button in a client
is never the protection - this is.

Actions not listed are either available on every plan (and so need no
check) or check a capability themselves because it depends on the request
(e.g. requests/ depends on the industry, a second location on the count).
"""
from rest_framework.exceptions import PermissionDenied

from . import entitlements

# Milestone 6.1: administrative business actions - OWNER and ADMIN only
# (roles.CURATOR_ROLES). Members keep everything else they could do before:
# the inbox, leads, knowledge contributions, testing the bot, notifications.
ADMIN_ONLY_ACTIONS = {
    # the business record itself (name, website, industry, alert threshold, deletion)
    'update', 'partial_update', 'destroy',
    # availability and going live
    'archive', 'reactivate', 'go_live',
    # editing indexed knowledge text directly (it is marked approved)
    'update_knowledge',
    # website installation and connection
    'wp_inject_test', 'wp_inject_apply', 'connect_website', 'wordpress_connect_start', 'webflow_connect_start',
    'verify_website', 'activate_website', 'website_appearance', 'disconnect_website',
}
ADMIN_ONLY_MESSAGE = 'Only the business owner or an admin can change this.'

ACTION_CAPABILITY = {
    # leads
    'leads': 'lead_management', 'export_leads': 'lead_management', 'update_lead': 'lead_management',
    'lead_placement': 'lead_management',
    # inbox
    'priority_queue': 'inbox', 'conversation_reply': 'inbox', 'export_conversations': 'inbox',
    'conversation_placement': 'inbox',
    # Phase 4: unified inbox (core) and channels
    'inbox': 'inbox', 'inbox_conversation': 'inbox', 'inbox_read': 'inbox', 'inbox_assignees': 'inbox',
    'inbox_takeover': 'inbox', 'inbox_release': 'inbox', 'inbox_notes': 'inbox', 'inbox_reply': 'inbox',
    'inbox_attachment': 'inbox', 'inbox_retry': 'inbox', 'inbox_link_customer': 'inbox',
    'communication_analytics': 'inbox',
    'channels': 'communication_integrations', 'channel_detail': 'communication_integrations',
    'channel_test': 'communication_integrations', 'communication_settings': 'communication_integrations',
    'contact_verification': 'communication_integrations', 'contact_verification_confirm': 'communication_integrations',
    # organisation
    'departments': 'department_management', 'department_detail': 'department_management',
    'department_members': 'department_management', 'department_member_detail': 'department_management',
    'member_access': 'member_access_control',
    # member_access_detail checks itself: removing a restriction is always allowed.
}


def check_role(view, business):
    if getattr(view, 'action', None) in ADMIN_ONLY_ACTIONS:
        from .. import roles
        if roles.business_role(view.request.user, business) not in roles.CURATOR_ROLES:
            raise PermissionDenied(ADMIN_ONLY_MESSAGE)


def check(view, business):
    check_role(view, business)
    capability = ACTION_CAPABILITY.get(getattr(view, 'action', None))
    if capability is None:
        return
    # GET on an organisation feature stays readable once in use, so a business
    # whose plan changed can still see what it set up; changes are refused.
    if view.request.method in ('GET', 'HEAD') and capability in ('department_management', 'member_access_control'):
        return
    entitlements.require(business, capability)
