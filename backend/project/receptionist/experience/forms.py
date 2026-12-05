"""
Enquiry and request form templates (docs/CUSTOMER_EXPERIENCE.md §6).

A template is data, not code: a kind (what record it creates), a few
structured fields and the industries it is offered to by default. The common
fields (name, email, phone, message, preferred contact, consent) are on every
form; templates only add what that kind of business needs. Answers are
validated strictly here and stored in CustomerRequest.fields; nothing a
template asks for changes what the request is allowed to do.
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta

FIELD_TYPES = ('text', 'longtext', 'choice', 'int', 'date', 'time', 'money')


class FormError(ValueError):
    def __init__(self, errors):
        super().__init__('; '.join(f'{k}: {v}' for k, v in errors.items()))
        self.errors = errors


@dataclass(frozen=True)
class Field:
    id: str
    label: str
    type: str
    required: bool = False
    choices: tuple = ()
    max_length: int = 200
    min: int = 0
    max: int = 0
    help: str = ''


@dataclass(frozen=True)
class Template:
    id: str
    name: str
    kind: str                 # CustomerRequest.kind
    description: str
    fields: tuple
    industries: tuple = ()    # offered by default to these industries ('' = every industry)
    uses_item: bool = False   # the customer may pick a product/service
    uses_date: bool = False   # preferred date/time are asked (they map to model columns)
    uses_party: bool = False  # party size is asked (model column)


TEMPLATES = {t.id: t for t in [
    Template('general', 'General enquiry', 'ENQUIRY', 'A question or request for information.', (), uses_item=True),
    Template('quote', 'Ask for a quote', 'ENQUIRY', 'Ask for a price for something specific.', (
        Field('budget', 'Budget (optional)', 'money'),
        Field('timeline', 'When do you need it?', 'text', max_length=100),
    ), uses_item=True),
    Template('service_request', 'Service request', 'SERVICE', 'Ask the business to do something for you.', (
        Field('service_details', 'What do you need done?', 'longtext', required=True, max_length=2000),
        Field('address', 'Where (address or area)', 'text', max_length=300),
    ), uses_item=True, uses_date=True),
    Template('appointment', 'Appointment request', 'APPOINTMENT', 'Ask for an appointment. The business will '
             'confirm or suggest another time.', (), uses_item=True, uses_date=True),
    # Restaurants
    Template('table', 'Table request', 'BOOKING', 'Ask for a table. The restaurant will confirm.', (
        Field('occasion', 'Occasion (optional)', 'text', max_length=100),
        Field('seating', 'Seating preference', 'choice', choices=(('', 'No preference'), ('inside', 'Inside'),
                                                                   ('outside', 'Outside'))),
    ), industries=('restaurant',), uses_date=True, uses_party=True),
    Template('event', 'Event or private dining enquiry', 'ENQUIRY', 'Parties, celebrations and catering.', (
        Field('event_type', 'Type of event', 'choice', required=True, choices=(
            ('birthday', 'Birthday'), ('corporate', 'Corporate'), ('wedding', 'Wedding'), ('catering', 'Catering'),
            ('other', 'Other'))),
        Field('budget', 'Budget per person (optional)', 'money'),
    ), industries=('restaurant',), uses_date=True, uses_party=True),
    # Designed for the planned industries (offered when those templates exist,
    # or when a business switches them on).
    Template('property', 'Property enquiry', 'ENQUIRY', 'Interest in buying or renting a property.', (
        Field('interest', 'Looking to', 'choice', required=True, choices=(('buy', 'Buy'), ('rent', 'Rent'),
                                                                          ('sell', 'Sell'), ('let', 'Let out'))),
        Field('budget', 'Budget', 'money'),
        Field('area', 'Preferred location', 'text', max_length=150),
        Field('bedrooms', 'Bedrooms', 'int', min=0, max=20),
    ), industries=('real_estate',), uses_item=True),
    Template('vehicle', 'Vehicle enquiry', 'ENQUIRY', 'A vehicle, a test drive or a service.', (
        Field('enquiry_type', 'Enquiry type', 'choice', required=True, choices=(
            ('purchase', 'Buying a vehicle'), ('test_drive', 'Test drive'), ('service', 'Service or repair'),
            ('parts', 'Parts'))),
        Field('vehicle', 'Vehicle (make, model, year)', 'text', max_length=150),
    ), industries=('automotive',), uses_item=True, uses_date=True),
    Template('consultation', 'Consultation request', 'APPOINTMENT', 'Professional services: describe what you '
             'need help with.', (
        Field('service_area', 'Area', 'text', required=True, max_length=150),
        Field('description', 'Describe your situation', 'longtext', max_length=2000),
    ), industries=('professional_services',), uses_item=True, uses_date=True),
]}

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def default_ids(industry):
    """Templates switched on for a business that never chose: general ones
    plus those designed for its industry."""
    base = ['general']
    if industry == 'restaurant':
        return base + ['table', 'event']
    return base + ['appointment', 'service_request'] + [t.id for t in TEMPLATES.values() if industry in t.industries]


def enabled(business, settings_row):
    chosen = [i for i in (settings_row.form_templates if settings_row else []) or [] if i in TEMPLATES]
    return [TEMPLATES[i] for i in (chosen or default_ids(business.industry or 'general'))]


def describe(template):
    return {
        'id': template.id, 'name': template.name, 'kind': template.kind, 'description': template.description,
        'uses_item': template.uses_item, 'uses_date': template.uses_date, 'uses_party': template.uses_party,
        'fields': [{'id': f.id, 'label': f.label, 'type': f.type, 'required': f.required,
                    'choices': [{'value': v, 'label': l} for v, l in f.choices], 'max_length': f.max_length,
                    'min': f.min, 'max': f.max, 'help': f.help} for f in template.fields],
    }


def clean_fields(template, data):
    """Validated answers for the template's own fields, or FormError. Unknown
    keys are refused, so nothing unexpected is stored."""
    data = data if isinstance(data, dict) else {}
    errors, clean = {}, {}
    known = {f.id: f for f in template.fields}
    for key in data:
        if key not in known:
            errors[key] = 'Unknown field.'
    for f in template.fields:
        value = data.get(f.id)
        if value in (None, ''):
            if f.required:
                errors[f.id] = 'This field is required.'
            continue
        if f.type in ('text', 'longtext'):
            if not isinstance(value, (str, int, float)):
                errors[f.id] = 'Must be text.'
                continue
            value = str(value).strip()
            if len(value) > f.max_length:
                errors[f.id] = f'At most {f.max_length} characters.'
                continue
        elif f.type == 'choice':
            if value not in [v for v, _ in f.choices]:
                errors[f.id] = 'Choose one of the options.'
                continue
        elif f.type == 'int':
            try:
                value = int(value)
            except (TypeError, ValueError):
                errors[f.id] = 'Must be a whole number.'
                continue
            if value < f.min or (f.max and value > f.max):
                errors[f.id] = f'Must be between {f.min} and {f.max}.'
                continue
        elif f.type == 'money':
            text = str(value).replace(',', '').strip()
            if not re.fullmatch(r"\d{1,13}(\.\d{1,2})?", text):
                errors[f.id] = 'Enter an amount, e.g. 250000.'
                continue
            value = text
        if value not in ('', None):
            clean[f.id] = value
    if errors:
        raise FormError(errors)
    return clean


def clean_schedule(template, data, today):
    """preferred_date / preferred_time / party_size for templates that ask for
    them. A date is a preference, never a booking."""
    errors, out = {}, {'preferred_date': None, 'preferred_time': '', 'party_size': None}
    if template.uses_date:
        raw = (data.get('preferred_date') or '').strip() if isinstance(data.get('preferred_date'), str) else ''
        if raw:
            try:
                day = date.fromisoformat(raw)
            except ValueError:
                errors['preferred_date'] = 'Use a date like 2027-01-31.'
            else:
                if day < today:
                    errors['preferred_date'] = 'That date has already passed.'
                elif day > today + timedelta(days=365):
                    errors['preferred_date'] = 'Choose a date within the next year.'
                else:
                    out['preferred_date'] = day
        elif template.kind in ('BOOKING', 'APPOINTMENT'):
            errors['preferred_date'] = 'Choose a preferred date.'
        raw_time = data.get('preferred_time')
        if raw_time not in (None, ''):
            if not isinstance(raw_time, str) or not TIME_RE.match(raw_time.strip()):
                errors['preferred_time'] = 'Use a time like 19:30.'
            else:
                out['preferred_time'] = raw_time.strip().zfill(5)
    if template.uses_party:
        raw = data.get('party_size')
        if raw in (None, ''):
            if template.kind == 'BOOKING':
                errors['party_size'] = 'How many people?'
        else:
            try:
                size = int(raw)
            except (TypeError, ValueError):
                errors['party_size'] = 'Must be a whole number.'
            else:
                if not 1 <= size <= 500:
                    errors['party_size'] = 'Between 1 and 500.'
                else:
                    out['party_size'] = size
    if errors:
        raise FormError(errors)
    return out
