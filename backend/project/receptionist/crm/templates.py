"""Sales-pipeline templates. These are starting points a business copies and
then edits; nothing in the code depends on a stage's name - only on its
category (OPEN / WON / LOST)."""

# (name, category, probability or None, colour)
_G = '#64748B'
TEMPLATES = {
    'general': ('Sales', 'Enquiries through to a sale.', (
        ('New enquiry', 'OPEN', 10, '#06B6D4'), ('Contacted', 'OPEN', 20, '#3B82F6'),
        ('Qualified', 'OPEN', 40, '#8B5CF6'), ('Proposal', 'OPEN', 60, '#F59E0B'),
        ('Won', 'WON', 100, '#10B981'), ('Lost', 'LOST', 0, _G))),
    'restaurant': ('Events and group bookings', 'Large bookings, events and catering enquiries.', (
        ('New enquiry', 'OPEN', 10, '#06B6D4'), ('Contacted', 'OPEN', 25, '#3B82F6'),
        ('Qualified', 'OPEN', 50, '#8B5CF6'), ('Reservation requested', 'OPEN', 70, '#F59E0B'),
        ('Converted', 'WON', 100, '#10B981'), ('Lost', 'LOST', 0, _G))),
    'real_estate': ('Property sales', 'Buyers and tenants from enquiry to agreement.', (
        ('New enquiry', 'OPEN', 5, '#06B6D4'), ('Contacted', 'OPEN', 15, '#3B82F6'),
        ('Qualified', 'OPEN', 30, '#8B5CF6'), ('Inspection arranged', 'OPEN', 50, '#EC4899'),
        ('Negotiation', 'OPEN', 75, '#F59E0B'), ('Won', 'WON', 100, '#10B981'), ('Lost', 'LOST', 0, _G))),
    'professional_services': ('Client engagements', 'From first enquiry to a signed engagement.', (
        ('New enquiry', 'OPEN', 10, '#06B6D4'), ('Discovery', 'OPEN', 25, '#3B82F6'),
        ('Proposal', 'OPEN', 50, '#8B5CF6'), ('Negotiation', 'OPEN', 70, '#F59E0B'),
        ('Contract', 'OPEN', 90, '#EC4899'), ('Won', 'WON', 100, '#10B981'), ('Lost', 'LOST', 0, _G))),
    'retail': ('Retail sales', 'Product interest through to purchase.', (
        ('New enquiry', 'OPEN', 10, '#06B6D4'), ('Product interest', 'OPEN', 25, '#3B82F6'),
        ('Qualified', 'OPEN', 45, '#8B5CF6'), ('Purchase opportunity', 'OPEN', 70, '#F59E0B'),
        ('Won', 'WON', 100, '#10B981'), ('Lost', 'LOST', 0, _G))),
}
TEMPLATE_LABELS = {'general': 'General', 'restaurant': 'Restaurant', 'real_estate': 'Real estate',
                   'professional_services': 'Professional services', 'retail': 'Retail'}

# (label, requires_note)
DEFAULT_LOST_REASONS = (
    ('Price too high', False), ('Chose a competitor', False), ('No longer interested', False),
    ('Could not contact customer', False), ('Budget unavailable', False), ('Timing unsuitable', False),
    ('Product or service unavailable', False), ('Other', True),
)


def template_for_industry(industry):
    """The pipeline template a new business starts with."""
    return industry if industry in TEMPLATES else 'general'


def catalogue():
    return [{'id': tid, 'label': TEMPLATE_LABELS[tid], 'name': t[0], 'description': t[1],
             'stages': [{'name': s[0], 'category': s[1], 'probability': s[2]} for s in t[2]]}
            for tid, t in TEMPLATES.items()]
