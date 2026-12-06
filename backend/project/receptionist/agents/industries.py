"""
Industry templates and the module (capability) catalogue - Milestone 5,
designed to the master specification's industry-configuration section.

A template is data, not a code path: profile fields, knowledge categories
(mapped onto the existing Knowledge Centre entry kinds), recommended agents
and tools, default agent instructions, modules, terminology, dashboard
widgets and customer-experience defaults. Adding an industry means adding a
template here, not a new application.

Every module carries an honest status, so no client presents something
that does not work:
    available     works today
    partial       works, with a narrower scope than the name suggests
    request_only  requests are recorded for a person to confirm; nothing is booked
    planned       not built yet - shown as "coming later", never as usable
"""
import re
from dataclasses import dataclass, field
from zoneinfo import available_timezones

# ── Modules ──────────────────────────────────────────────────────────────

MODULE_STATUSES = ('available', 'partial', 'request_only', 'planned')


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    description: str
    status: str
    note: str = ''
    capability: str = ''   # Milestone 6: the capability that gates it (receptionist/platform/capabilities.py)


MODULES = {m.id: m for m in [
    Module('inbox', 'Inbox', 'Customer conversations, with human takeover.', 'available', capability='inbox'),
    Module('leads', 'Leads', 'Captured enquiries and the sales pipeline.', 'available', capability='lead_management'),
    Module('knowledge', 'Business information', 'What the AI answers from (Knowledge Centre).', 'available', capability='knowledge_centre'),
    Module('agents', 'AI agents', 'Specialised AI agents and what they may do.', 'available', capability='ai_receptionist'),
    Module('approvals', 'Approvals', 'AI actions waiting for your OK.', 'available', capability='ai_actions'),
    Module('reports', 'Reports', 'Activity and AI performance from your real records.', 'available', capability='reports'),
    Module('tasks', 'Follow-ups', 'A follow-up queue with reminders and overdue alerts.', 'available',
           capability='follow_ups'),
    Module('menu', 'Menu', 'Menus, dishes, prices, modifiers, allergens and availability.', 'available',
           capability='restaurant_menu'),
    Module('reservations', 'Reservations', 'Table reservations against real availability, the waitlist and walk-ins.',
           'available', capability='restaurant_reservations'),
    Module('floor', 'Floor & tables', 'Dining areas, tables, combinations and the live floor.', 'available',
           capability='restaurant_operations'),
    Module('appointments', 'Appointments', 'Appointment requests collected by the receptionist.', 'request_only',
           'Requests only: there is no calendar yet.', capability='appointment_requests'),
    Module('orders', 'Orders', 'Dine-in, takeaway and collection orders and the kitchen display.', 'partial',
           'No online payment: payments are recorded by staff. No delivery.', capability='restaurant_orders'),
    Module('customers', 'Customers', 'One profile per customer across conversations.', 'available',
           capability='customer_management'),
    Module('sales', 'Sales', 'Deals, configurable pipelines and sales reports.', 'available',
           capability='deal_management'),
    Module('channels', 'Channels', 'WhatsApp, Instagram, email and SMS.', 'planned',
           'The website chat is the only connected channel today.', capability='communication_integrations'),
]}

# ── Profile fields ───────────────────────────────────────────────────────

FIELD_TYPES = ('text', 'longtext', 'bool', 'choice', 'multichoice', 'int', 'email', 'phone', 'timezone')


@dataclass(frozen=True)
class ProfileField:
    id: str
    label: str
    type: str
    help: str = ''
    choices: tuple = ()          # ((value, label), ...)
    max_length: int = 200
    min: int = 0
    max: int = 0


@dataclass(frozen=True)
class KnowledgeCategory:
    id: str
    label: str
    kind: str                    # KnowledgeEntry.kind it is stored as
    suggested_title: str
    help: str
    essential: bool = False


@dataclass(frozen=True)
class IndustryTemplate:
    id: str
    name: str
    description: str
    profile_fields: tuple
    knowledge_categories: tuple
    recommended_agents: tuple            # enabled by default for this industry
    agent_instructions: dict             # agent id -> extra instructions
    agent_tools: dict                    # agent id -> tool subset (narrows the agent's allowlist)
    modules: tuple                       # module ids, in navigation order
    terminology: dict = field(default_factory=dict)
    dashboard_widgets: tuple = ()
    customer_experience: dict = field(default_factory=dict)
    workflows: tuple = ()                # ((id, label, description, module status), ...) - documentation for owners
    action_words: str = ''               # extra words meaning "the customer wants something done"
    intent_patterns: dict = field(default_factory=dict)  # Phase 3: extra regex per intent label (agents/intents.py)


class ProfileError(ValueError):
    def __init__(self, errors):
        super().__init__('; '.join(f'{k}: {v}' for k, v in errors.items()))
        self.errors = errors


_TIMEZONES = None


def _valid_timezone(value):
    global _TIMEZONES
    if _TIMEZONES is None:
        _TIMEZONES = available_timezones()
    return value in _TIMEZONES


def validate_profile(template, data):
    """Clean profile answers for this template, or ProfileError. Unknown keys are refused."""
    if not isinstance(data, dict):
        raise ProfileError({'profile': 'Must be an object.'})
    fields = {f.id: f for f in template.profile_fields}
    errors, clean = {}, {}
    for key in data:
        if key not in fields:
            errors[key] = 'Unknown field.'
    for f in template.profile_fields:
        value = data.get(f.id)
        if value is None or value == '' or value == []:
            continue
        if f.type in ('text', 'longtext', 'email', 'phone', 'timezone', 'choice'):
            if not isinstance(value, str):
                errors[f.id] = 'Must be text.'
                continue
            value = value.strip()
            limit = 2000 if f.type == 'longtext' else f.max_length
            if len(value) > limit:
                errors[f.id] = f'At most {limit} characters.'
                continue
            if f.type == 'choice' and value not in dict(f.choices):
                errors[f.id] = 'Not an allowed value.'
                continue
            if f.type == 'email' and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
                errors[f.id] = 'Not a valid email address.'
                continue
            if f.type == 'phone' and not re.fullmatch(r'\+?[\d\s().-]{6,30}', value):
                errors[f.id] = 'Not a valid phone number.'
                continue
            if f.type == 'timezone' and not _valid_timezone(value):
                errors[f.id] = 'Choose a time zone from the list, e.g. Africa/Kampala.'
                continue
        elif f.type == 'bool':
            if not isinstance(value, bool):
                errors[f.id] = 'Must be yes or no.'
                continue
        elif f.type == 'int':
            if isinstance(value, bool) or not isinstance(value, int) or not f.min <= value <= f.max:
                errors[f.id] = f'Must be a whole number from {f.min} to {f.max}.'
                continue
        elif f.type == 'multichoice':
            allowed = dict(f.choices)
            if not isinstance(value, list) or any(v not in allowed for v in value):
                errors[f.id] = 'Choose from the list.'
                continue
            value = [v for v in allowed if v in value]  # canonical order, no duplicates
        clean[f.id] = value
    if errors:
        raise ProfileError(errors)
    return clean


def describe_profile(template, business_name, profile):
    """Deterministic text for the profile's knowledge entry, one fact per line,
    so the receptionist can answer e.g. "Do you deliver?" from it."""
    lines = []
    for f in template.profile_fields:
        value = profile.get(f.id)
        if value in (None, '', []) or f.id in ('timezone',):
            continue
        if f.type == 'bool':
            text = 'Yes' if value else 'No'
        elif f.type == 'choice':
            text = dict(f.choices).get(value, value)
        elif f.type == 'multichoice':
            text = ', '.join(dict(f.choices)[v] for v in value)
        else:
            text = str(value)
        lines.append(f'{f.label}: {text}')
    return f'About {business_name}', '\n'.join(lines)


# ── Templates ────────────────────────────────────────────────────────────

_COMMON_FIELDS = (
    ProfileField('description', 'About the business', 'longtext', 'A few sentences customers should know.'),
    ProfileField('phone', 'Phone number', 'phone'),
    ProfileField('email', 'Contact email', 'email', max_length=254),
    ProfileField('timezone', 'Time zone', 'timezone', 'Used to check dates customers ask for, e.g. Africa/Kampala.',
                 max_length=60),
)

GENERAL = IndustryTemplate(
    'general', 'General business', 'Any business. The receptionist answers from your information and passes '
    'enquiries to your team.',
    profile_fields=_COMMON_FIELDS + (
        ProfileField('payment_methods', 'Payment methods', 'multichoice', choices=(
            ('cash', 'Cash'), ('card', 'Card'), ('mobile_money', 'Mobile money'), ('bank_transfer', 'Bank transfer'))),
        ProfileField('customer_policies', 'Customer policies', 'longtext', 'Returns, cancellations, guarantees.'),
    ),
    knowledge_categories=(
        KnowledgeCategory('hours', 'Opening hours', 'HOURS', 'Opening hours', 'When you are open.', essential=True),
        KnowledgeCategory('location', 'Location', 'LOCATION', 'Our location', 'Where customers find you.'),
        KnowledgeCategory('services', 'Products and services', 'SERVICE', '', 'What you offer, with prices.',
                          essential=True),
        KnowledgeCategory('pricing', 'Price list', 'PRICING', 'Prices', 'Several prices at once.'),
        KnowledgeCategory('policies', 'Policies', 'POLICY', '', 'Returns, cancellations, payment terms.'),
        KnowledgeCategory('faq', 'Common questions', 'FAQ', '', 'Questions customers often ask.'),
    ),
    recommended_agents=('receptionist', 'follow_up', 'assistant'),
    agent_instructions={},
    agent_tools={'receptionist': ('create_lead', 'get_lead', 'update_lead', 'add_lead_note', 'create_follow_up_task',
                                  'request_human_handoff', 'escalate_conversation', 'create_appointment_request',
                                  'assign_lead')},
    modules=('inbox', 'leads', 'sales', 'tasks', 'appointments', 'knowledge', 'agents', 'approvals', 'reports', 'customers',
             'channels'),
    dashboard_widgets=('new_leads', 'open_conversations', 'overdue_follow_ups', 'active_pipeline', 'pending_approvals',
                       'ai_performance'),
    customer_experience={'quick_replies': ['Opening hours', 'Prices', 'Talk to someone']},
)

RESTAURANT = IndustryTemplate(
    'restaurant', 'Restaurant & food service',
    'Restaurants, cafés and takeaways. The receptionist answers menu, price, dietary, hours and delivery questions, '
    'and takes table requests for you to confirm.',
    profile_fields=_COMMON_FIELDS + (
        ProfileField('cuisine', 'Cuisine', 'text', 'e.g. Ugandan, Italian, grill, vegan café.', max_length=150),
        ProfileField('service_style', 'How you serve', 'multichoice', choices=(
            ('dine_in', 'Dine-in'), ('takeaway', 'Takeaway'), ('delivery', 'Delivery'), ('catering', 'Catering'),
            ('private_events', 'Private events'))),
        ProfileField('delivery_available', 'Do you deliver?', 'bool'),
        ProfileField('pickup_available', 'Can customers collect orders?', 'bool'),
        ProfileField('takes_reservations', 'Do you take table reservations?', 'bool'),
        ProfileField('max_party_size', 'Largest group the receptionist may request a table for', 'int',
                     'Bigger groups are passed to you directly.', min=1, max=200),
        ProfileField('reservation_policy', 'Reservation policy', 'longtext',
                     'e.g. how far ahead, deposits for large groups, how long tables are held.'),
        ProfileField('payment_methods', 'Payment methods', 'multichoice', choices=(
            ('cash', 'Cash'), ('card', 'Card'), ('mobile_money', 'Mobile money'), ('bank_transfer', 'Bank transfer'))),
        ProfileField('customer_policies', 'Other policies', 'longtext', 'e.g. corkage, children, dress code, pets.'),
    ),
    knowledge_categories=(
        KnowledgeCategory('hours', 'Opening hours', 'HOURS', 'Opening hours',
                          'Also used to check table requests.', essential=True),
        KnowledgeCategory('location', 'Location', 'LOCATION', 'Our restaurant', 'Address and directions.',
                          essential=True),
        KnowledgeCategory('menu', 'Menu & prices', 'PRICING', 'Menu', 'One list per menu section, e.g. Starters, '
                          'Mains, Drinks.', essential=True),
        KnowledgeCategory('dishes', 'Dishes in detail', 'PRODUCT', '', 'A dish with its ingredients and allergens.'),
        KnowledgeCategory('dietary', 'Dietary options & allergens', 'FAQ', 'Do you have vegetarian options?',
                          'Vegetarian, vegan, halal, gluten-free, nut allergies.', essential=True),
        KnowledgeCategory('delivery', 'Delivery', 'DELIVERY', 'Delivery', 'Areas, fee and delivery time.'),
        KnowledgeCategory('pickup', 'Pickup', 'POLICY', 'Pickup', 'How collection works.'),
        KnowledgeCategory('reservations', 'Reservations', 'POLICY', 'Reservations', 'Group sizes, deposits, events.'),
        KnowledgeCategory('offers', 'Special offers', 'GENERAL', 'Special offers', 'Current offers and set menus.'),
        KnowledgeCategory('faq', 'Common questions', 'FAQ', '', 'Parking, kids, birthdays, private dining.'),
    ),
    recommended_agents=('receptionist', 'booking', 'support', 'follow_up', 'assistant'),
    agent_instructions={
        'receptionist': (
            'You answer for a restaurant. Prices, options, dietary labels and allergens come only from get_menu; hours, '
            'location, delivery and policies from the reference passages. You must never guess a price, an ingredient '
            'or whether a dish is safe for an allergy: repeat exactly what get_menu states, and when allergens are not '
            'stated say so and suggest checking with the staff. For a table, collect the name, a phone number or email, the '
            'date, the time and the number of guests, then use check_table_availability and create_reservation. Only '
            'say a table is booked or confirmed when create_reservation returns status CONFIRMED; PENDING means the '
            'restaurant will confirm. When no table is free, offer the times the tool returned or join_waitlist. If '
            'create_reservation is not available, use create_reservation_request and say the restaurant will confirm. '
            'Take a food order only with create_order and only when it is offered; the total and the status are '
            'those the tool returns, and payment is made at the restaurant.'),
        'booking': (
            'Use check_table_availability, then create_reservation. Use reschedule_reservation or cancel_reservation '
            'with the reference the customer gives, get_reservation_status to look one up, and join_waitlist when '
            'nothing suitable is free. Menu and allergen questions: get_menu, repeating only what it states.'),
        'support': (
            'For a problem with an order or a visit (late, missing or wrong items, quality), apologise once, record '
            'it, and let the customer know the team will follow up. Never promise a refund or a free meal.'),
    },
    agent_tools={
        'receptionist': ('create_lead', 'get_lead', 'update_lead', 'add_lead_note', 'create_follow_up_task',
                         'request_human_handoff', 'escalate_conversation', 'create_reservation_request',
                         'get_menu', 'check_table_availability', 'create_reservation', 'get_reservation_status',
                         'cancel_reservation', 'reschedule_reservation', 'join_waitlist', 'create_order'),
        'sales': ('create_lead', 'get_lead', 'update_lead', 'add_lead_note', 'record_qualification',
                  'get_qualification_gaps', 'create_follow_up_task', 'request_human_handoff',
                  'create_reservation_request', 'get_menu', 'check_table_availability', 'create_reservation',
                  'create_order'),
    },
    modules=('inbox', 'reservations', 'floor', 'orders', 'menu', 'leads', 'sales', 'tasks', 'customers', 'knowledge', 'agents',
             'approvals', 'reports', 'channels'),
    terminology={'lead': 'guest enquiry', 'leads': 'guest enquiries', 'appointment': 'reservation'},
    dashboard_widgets=('reservation_requests', 'new_leads', 'open_conversations', 'overdue_follow_ups',
                       'unanswered_questions', 'pending_approvals', 'ai_performance'),
    customer_experience={
        'greeting': 'Hi! Ask me about our menu, opening hours or delivery - or request a table.',
        'quick_replies': ['See the menu', 'Opening hours', 'Request a table', 'Do you deliver?'],
    },
    workflows=(
        ('table_reservations', 'Table reservations', 'Customers, the AI and your team book tables against real '
         'availability (service periods, tables, combinations, durations and buffers). You choose automatic or manual '
         'confirmation.', 'available'),
        ('menu_questions', 'Menu questions', 'Answered from your menu: prices, options, dietary labels and the '
         'allergens you stated.', 'available'),
        ('orders', 'Food orders', 'Dine-in, takeaway and collection orders priced by LeadGenius and sent to the '
         'kitchen display. Payment is taken at the restaurant and recorded by staff.', 'partial'),
    ),
    action_words=r'table for|party of|reserve|reservation|book a table|tonight|birthday dinner|for \d+ (people|guests)',
    intent_patterns={
        'reservation_request': r'\bparty of \d+\b|\b(table|space) for (\d+|two|three|four|five|six)\b|\bbirthday dinner\b',
        'purchase_intent': r'\b(private dining|set menu for|takeaway order for \d+)\b',
        'complaint': r'\b(hair|bone|insect|bug) in (my|the) (food|dish|meal|soup)\b',
    },
)

TEMPLATES = {t.id: t for t in (GENERAL, RESTAURANT)}

# Industries the architecture is designed for; only the ones in TEMPLATES are implemented.
PLANNED_INDUSTRIES = (
    ('real_estate', 'Real estate'), ('hospitality', 'Hotels & hospitality'), ('retail', 'Retail'),
    ('ecommerce', 'E-commerce'), ('automotive', 'Automotive'), ('education', 'Education'),
    ('healthcare', 'Healthcare & wellness'), ('professional_services', 'Professional services'),
    ('financial_services', 'Financial & insurance services'),
)


def template_for(business):
    return TEMPLATES.get(getattr(business, 'industry', '') or 'general', GENERAL)


def modules_for(template):
    return [MODULES[m] for m in template.modules]
