"""
Business navigation (Milestone 6), generated on the server from the
capability registry, the industry template, the user's role and what the
business has switched on. The website and the Flutter app both render this;
neither keeps its own rules about what a business may see.

Item ids are stable names the clients map to their own screens; a client that
has no screen for an id simply skips it. Items are only listed when the
capability is implemented (never 'planned') and the business is entitled to
it. Planned modules of the industry are returned separately as
'coming_later', and restricted ones as 'locked' (for the plan page), so the
clients can be honest without offering anything that does not work.

Progressive disclosure: organisation items (locations, departments, access)
appear under Settings only when the plan includes them or the business
already uses them, so a one-branch café is not shown enterprise setup.
"""
from . import capabilities
from ..agents import industries


def _label(template, key, default):
    word = template.terminology.get(key)
    return word[:1].upper() + word[1:] if word else default


# (id, section, default label, capability, who: 'all' | 'managers' | 'owner')
_ITEMS = (
    ('overview', 'main', 'Overview', None, 'all'),
    ('inbox', 'main', 'Inbox', 'inbox', 'all'),
    ('leads', 'main', 'Leads', 'lead_management', 'all'),
    ('customers', 'main', 'Customers', 'customer_management', 'all'),
    ('sales', 'main', 'Sales', 'deal_management', 'all'),
    ('follow_ups', 'main', 'Follow-ups', 'follow_ups', 'all'),
    ('customer_requests', 'main', 'Customer requests', 'customer_experience', 'all'),
    ('requests', 'operations', 'Requests', None, 'all'),            # label/capability depend on the industry
    ('restaurant', 'operations', 'Restaurant', 'restaurant_operations', 'all'),
    ('orders', 'operations', 'Orders & kitchen', 'restaurant_orders', 'all'),
    ('menu', 'operations', 'Menu', 'restaurant_menu', 'all'),
    ('knowledge', 'ai', 'Knowledge Centre', 'knowledge_centre', 'all'),
    ('ai_agents', 'ai', 'AI agents', 'ai_receptionist', 'all'),
    ('chatbots', 'ai', 'Chat bots', 'ai_receptionist', 'all'),
    ('install', 'ai', 'Website chat', 'ai_receptionist', 'all'),
    ('channels', 'settings', 'Channels', 'communication_integrations', 'managers'),
    ('customer_page', 'settings', 'Customer page', 'customer_experience', 'all'),
    ('reports', 'main', 'Reports', 'reports', 'all'),
    ('outbound_leads', 'outbound', 'Prospects', 'outbound_prospecting', 'all'),
    ('campaigns', 'outbound', 'Campaigns', 'outbound_prospecting', 'all'),
    ('meetings', 'outbound', 'Meetings', 'outbound_prospecting', 'all'),
    ('business_setup', 'settings', 'Business setup', None, 'all'),
    ('locations', 'settings', 'Locations', 'multiple_locations', 'managers'),
    ('departments', 'settings', 'Departments', 'department_management', 'all'),
    ('team', 'settings', 'Team', 'team_management', 'all'),
    ('team_access', 'settings', 'Team access', 'member_access_control', 'owner'),
    ('plan', 'settings', 'Plan & billing', None, 'owner'),
)
SECTIONS = (('main', ''), ('operations', 'Operations'), ('ai', 'AI'), ('outbound', 'Outbound'), ('settings', 'Settings'))


def _requests_capability(business):
    return 'restaurant_reservations' if (business.industry or 'general') == 'restaurant' else 'appointment_requests'


def build(business, user, evaluator, scope, uses_locations=False, uses_departments=False, uses_access=False):
    template = industries.template_for(business)
    role = scope.role
    items = []
    for item_id, section, label, capability, who in _ITEMS:
        if who == 'managers' and role not in ('OWNER', 'ADMIN'):
            continue
        if who == 'owner' and role not in ('OWNER', 'ADMIN'):
            continue
        if item_id == 'requests':
            capability = _requests_capability(business)
            label = 'Table requests' if capability == 'restaurant_reservations' else 'Appointment requests'
        if item_id == 'leads':
            label = _label(template, 'leads', label)
        if capability:
            if not evaluator.allowed(capability) or not evaluator.active(capability):
                # Progressive disclosure keeps an org feature visible once it is in use,
                # so the business can still manage what it has.
                if not ((item_id == 'locations' and uses_locations) or (item_id == 'departments' and uses_departments)
                        or (item_id == 'team_access' and uses_access)):
                    continue
        if item_id == 'departments' and not (uses_departments or role in ('OWNER', 'ADMIN')):
            continue
        cap = capabilities.get(capability) if capability else None
        items.append({'id': item_id, 'section': section, 'label': label, 'capability': capability,
                      'status': cap.status if cap else 'available', 'note': cap.note if cap else ''})
    sections = [{'id': sid, 'label': slabel, 'items': [i for i in items if i['section'] == sid]}
                for sid, slabel in SECTIONS]
    coming_later = [{'id': m.id, 'name': m.name, 'note': m.note} for m in industries.modules_for(template)
                    if m.status == 'planned']
    return {'sections': [s for s in sections if s['items']], 'items': [i['id'] for i in items],
            'coming_later': coming_later}
