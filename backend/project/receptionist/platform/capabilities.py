"""
The capability registry (Milestone 6): every feature boundary a business can
be entitled to, in one place. The website and the Flutter app never keep
their own copy - they read it through GET businesses/{id}/workspace/.

A capability is registered only when there is real code behind it (or, for
status 'planned', a clear future boundary that the product already names -
the industry templates show those as "Coming later"). A registry entry never
makes anything work: entitlements.evaluate() refuses 'planned' outright.

Statuses (same words as the M5 module catalogue):
    available     works today
    partial       works, with gaps named in `note`
    request_only  records requests for the team to confirm (no booking engine)
    planned       not built; never entitled, never navigable
"""
from dataclasses import dataclass

STATUSES = ('available', 'partial', 'request_only', 'planned')
CATEGORIES = ('core', 'ai', 'operations', 'organisation', 'outbound')


@dataclass(frozen=True)
class Capability:
    id: str
    name: str
    description: str
    category: str
    status: str
    depends_on: tuple = ()          # capability ids that must also be entitled
    industries: tuple = ()          # industry template ids; empty = every industry
    configuration: str = ''         # what a business must set up before it is useful
    implemented_by: str = ''        # where the code lives (for engineers and the audit)
    note: str = ''                  # honest limitation shown to owners
    # Owner/admin may switch it off for their business here. Capabilities that
    # already have their own switch keep it (agents: AgentSetting; AI actions:
    # Business.ai_actions_enabled) - see entitlements.Evaluator.active().
    business_can_disable: bool = False


_REGISTRY = {}


def register(cap):
    if cap.id in _REGISTRY:
        raise ValueError(f'Capability {cap.id} registered twice')
    if cap.status not in STATUSES or cap.category not in CATEGORIES:
        raise ValueError(f'Capability {cap.id}: bad status or category')
    for dep in cap.depends_on:
        if dep not in _REGISTRY:
            raise ValueError(f'Capability {cap.id} depends on unknown {dep}')
    _REGISTRY[cap.id] = cap
    return cap


def get(capability_id):
    return _REGISTRY.get(capability_id)


def all_capabilities():
    return list(_REGISTRY.values())


# ── Core ────────────────────────────────────────────────────────────────
register(Capability(
    'knowledge_centre', 'Knowledge Centre', 'Business information the AI answers from: website, documents and '
    'verified entries.', 'core', 'available', implemented_by='receptionist/knowledge/'))
register(Capability(
    'inbox', 'Inbox', 'Customer conversations from the website chat and connected channels, with human takeover and replies.', 'core',
    'available', implemented_by='ChatConversation, priority-queue, conversation reply'))
register(Capability(
    'lead_management', 'Leads', 'Captured enquiries, pipeline stages, follow-ups, assignment and export.', 'core',
    'available', implemented_by='CapturedLead, leads/ endpoints'))
register(Capability(
    'ai_receptionist', 'AI receptionist', 'Answers customers on your website from your verified information.',
    'ai', 'available', depends_on=('knowledge_centre',), configuration='Put the chat on your website.',
    implemented_by='receptionist/chatbot.py'))
register(Capability(
    'reports', 'Reports', 'Business performance and AI agent performance from real records.', 'core', 'available',
    implemented_by='summary/, overview, agents/performance/'))
register(Capability(
    'team_management', 'Team', 'Invite teammates with owner, admin or member roles.', 'organisation', 'available',
    implemented_by='accounts team/ invites'))

# ── AI ──────────────────────────────────────────────────────────────────
register(Capability(
    'ai_actions', 'AI actions', 'Let AI save details, pass on requests and hand over, with your approval rules.',
    'ai', 'available', depends_on=('ai_receptionist',), configuration='Turn on AI actions.',
    implemented_by='receptionist/tools/'))
register(Capability(
    'ai_sales_agent', 'AI Sales Agent', 'Takes over when a customer wants to buy and qualifies them.', 'ai',
    'available', depends_on=('ai_receptionist',), implemented_by='receptionist/agents/ (sales)',
))
register(Capability(
    'ai_support_agent', 'AI Customer Support Agent', 'Takes over when a customer reports a problem.', 'ai',
    'available', depends_on=('ai_receptionist',), implemented_by='receptionist/agents/ (support)',
))
register(Capability(
    'ai_follow_up_agent', 'AI Follow-up Agent', 'Helps your team find and follow up overdue leads.', 'ai',
    'available', depends_on=('lead_management',), implemented_by='receptionist/agents/ (follow_up)'))
register(Capability(
    'ai_business_assistant', 'AI Business Assistant', 'Answers your team\'s questions from your real records.',
    'ai', 'available', implemented_by='receptionist/agents/ (assistant)'))

# ── Operations ──────────────────────────────────────────────────────────
register(Capability(
    'appointment_requests', 'Appointment requests', 'The receptionist collects appointment requests for you to '
    'confirm.', 'operations', 'request_only', depends_on=('ai_actions',),
    industries=('general',), configuration='Turn on AI actions.', implemented_by='create_appointment_request',
    note='Requests only: there is no calendar yet.'))
register(Capability(
    'restaurant_operations', 'Restaurant operations', 'Service periods, dining areas, tables and the floor plan, '
    'walk-ins, the waitlist and restaurant reports.', 'operations', 'available', industries=('restaurant',),
    configuration='Add service periods, dining areas and tables in Restaurant settings.',
    implemented_by='receptionist/restaurant/ (config, tables, sessions, waitlist, stats)'))
register(Capability(
    'restaurant_menu', 'Menu', 'Menus, dishes, prices, modifiers, dietary labels, allergens and availability, used '
    'by the customer page, ordering and the AI.', 'operations', 'available', industries=('restaurant',),
    implemented_by='Menu / MenuItem, receptionist/restaurant/menu.py'))
register(Capability(
    'restaurant_reservations', 'Reservations', 'Table reservations checked against real table availability, with '
    'confirmation, changes, cancellation, check-in and seating.', 'operations', 'available',
    depends_on=('restaurant_operations',), industries=('restaurant',),
    configuration='Turn on reservations in Restaurant settings. The AI books tables only with AI actions on.',
    implemented_by='receptionist/restaurant/ (availability, reservations)'))
register(Capability(
    'restaurant_orders', 'Orders', 'Dine-in, takeaway and collection orders with backend pricing and a kitchen '
    'display.', 'operations', 'partial', depends_on=('restaurant_menu',), industries=('restaurant',),
    configuration='Turn on orders in Restaurant settings.',
    implemented_by='receptionist/restaurant/ (orders, pricing)',
    note='No online payment: staff record payments taken at the restaurant. No delivery.'))

# ── Organisation ────────────────────────────────────────────────────────
register(Capability(
    'multiple_locations', 'Multiple locations', 'Several branches, offices or stores under one business, sharing '
    'its information and AI team.', 'organisation', 'available', implemented_by='BusinessLocation, locations/'))
register(Capability(
    'department_management', 'Departments', 'Teams such as Kitchen or Admissions, with managers; conversations '
    'and leads can be assigned to them.', 'organisation', 'available', depends_on=('team_management',),
    implemented_by='Department, departments/'))
register(Capability(
    'member_access_control', 'Access by location and department', 'Limit what a team member sees to their '
    'locations or departments.', 'organisation', 'available', depends_on=('team_management',),
    implemented_by='MemberAccess, platform/access.py'))

# ── Outbound (the older prospecting product) ────────────────────────────
register(Capability(
    'outbound_prospecting', 'Outbound prospecting', 'Lead lists, email campaigns and meetings for reaching new '
    'customers.', 'outbound', 'available', implemented_by='lead/, campaign/, interaction/ apps',
    business_can_disable=True))

# ── Planned (named by the industry templates; never entitled) ───────────
register(Capability(
    'customer_management', 'Customers', 'One profile per customer across conversations, with contact '
    'verification, memory, consent and privacy requests.', 'core', 'available',
    implemented_by='Customer*, customers/, customer_views.py'))
# ── LeadGenius 3.0 Phase 2: CRM and sales (docs/CRM.md) ──────────────────
register(Capability(
    'deal_management', 'Sales pipeline', 'Deals linked to customers, configurable pipelines and stages, lead '
    'conversion and lost-deal reasons.', 'core', 'available', depends_on=('customer_management',),
    implemented_by='Deal, Pipeline*, crm/, crm_views.py'))
register(Capability(
    'multiple_pipelines', 'Several pipelines', 'More than one sales pipeline, e.g. one per service line.', 'core',
    'available', depends_on=('deal_management',), implemented_by='crm/pipelines.py'))
register(Capability(
    'follow_ups', 'Follow-ups', 'A follow-up queue with reminders, overdue alerts, escalation and daily summaries.',
    'core', 'available', implemented_by='FollowUp, CrmAlert, crm/followups.py, crm/alerts.py'))
register(Capability(
    'sales_reports', 'Sales reports', 'Pipeline, conversion, lost-deal and follow-up reporting from your records.',
    'core', 'available', depends_on=('deal_management',), implemented_by='crm/reports.py'))
register(Capability(
    'sales_forecasting', 'Sales forecasting', 'Forecasts of future sales.', 'core', 'planned',
    note='Planned. Today reports show the weighted pipeline from your own probabilities, not a forecast.'))
register(Capability(
    'customer_experience', 'Customer page', 'A public page for your business with your products and services, '
    'enquiry and request forms, and a customer portal where customers follow up on what they asked.', 'core',
    'partial', depends_on=('inbox', 'knowledge_centre'),
    configuration='Choose what to publish, then publish the page from Customer page settings.',
    implemented_by='receptionist/experience/, experience_views.py, customer.html',
    note='Customer sign-in by code needs a connected email or SMS channel. Requests are requests: nothing is '
         'booked until your team accepts it.'))
register(Capability(
    'communication_integrations', 'Channels', 'Email, WhatsApp, Instagram, Facebook Messenger and SMS conversations '
    'in the same inbox as the website chat.', 'core', 'partial', depends_on=('inbox',),
    configuration='Connect each channel with your own provider account (Mailgun, Meta, Twilio).',
    implemented_by='receptionist/messaging/, Channel, communication_views.py',
    note='Each channel needs your own provider account. A channel shows as working only after a real message has '
         'been received and sent on it.'))
