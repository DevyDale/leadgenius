"""
Customer enquiries and requests (docs/CUSTOMER_EXPERIENCE.md §6, §10).

A submission from the customer page becomes records the workspace already
uses - nothing here is a second CRM:

    Customer          new profile with UNVERIFIED contacts, unless the
                      submitter holds access proving who they are
    ChatConversation  WEBSITE channel, origin CUSTOMER_PAGE, in the inbox
    ChatMessage       the customer's words (and any checked attachments)
    CapturedLead      the lead, with the request's details for the
                      existing Reservations/Appointments page
    FollowUp          the team's to-do for bookings and service requests
    CustomerRequest   the request itself, with a status the customer sees

Typed contact details never link a submission to an existing customer (anyone
can type anyone's email). Statuses only move forward through `transition`,
and ACCEPTED/DECLINED exist only for bookings, appointments and service
requests and need a person (or, from Phase 6, an operational system calling
`transition` with its own actor) - the AI never accepts anything.
"""
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import forms

REFERENCE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
MAX_FILES = 3
OPEN = ('REQUESTED', 'UNDER_REVIEW')

# status -> statuses a person in the business may move it to
STAFF_TRANSITIONS = {
    'REQUESTED': ('UNDER_REVIEW', 'ACCEPTED', 'DECLINED', 'CLOSED', 'CANCELLED'),
    'UNDER_REVIEW': ('REQUESTED', 'ACCEPTED', 'DECLINED', 'CLOSED', 'CANCELLED'),
    'ACCEPTED': ('CANCELLED', 'CLOSED'),
    'DECLINED': ('UNDER_REVIEW',),
    'CANCELLED': ('UNDER_REVIEW',),
    'CLOSED': ('UNDER_REVIEW',),
}
CUSTOMER_CANCELLABLE = ('REQUESTED', 'UNDER_REVIEW', 'ACCEPTED')
DECISIONS = ('ACCEPTED', 'DECLINED')
LEAD_INTENT = {'BOOKING': 'REQUEST_RESERVATION', 'APPOINTMENT': 'REQUEST_APPOINTMENT', 'SERVICE': 'REQUEST_APPOINTMENT',
               'ENQUIRY': 'GENERAL_ENQUIRY'}
# The existing Reservations/Appointments page reads lead.details[kind].status.
LEAD_DETAIL_KIND = {'BOOKING': 'reservation', 'APPOINTMENT': 'appointment', 'SERVICE': 'appointment'}
LEAD_STATUS = {'REQUESTED': 'REQUESTED', 'UNDER_REVIEW': 'REQUESTED', 'ACCEPTED': 'CONFIRMED', 'DECLINED': 'DECLINED',
               'CANCELLED': 'DECLINED', 'CLOSED': 'DECLINED'}
CUSTOMER_STATUS_TEXT = {
    'REQUESTED': 'Received - not yet reviewed', 'UNDER_REVIEW': 'Being reviewed by the team',
    'ACCEPTED': 'Accepted by the business', 'DECLINED': 'Declined by the business', 'CANCELLED': 'Cancelled',
    'CLOSED': 'Closed',
}


class RequestError(Exception):
    def __init__(self, message, code='invalid', status=400, fields=None):
        super().__init__(message)
        self.message, self.code, self.status, self.fields = message, code, status, fields or {}


def new_reference():
    from ..models import CustomerRequest
    for _ in range(10):
        ref = ''.join(secrets.choice(REFERENCE_ALPHABET) for _ in range(8))
        if not CustomerRequest.objects.filter(reference=ref).exists():
            return ref
    raise RuntimeError('Could not allocate a request reference')


def _today(business):
    from .public import _zone
    return timezone.now().astimezone(_zone(business)).date()


def _text(data, key, limit, errors, required=False, label=''):
    value = data.get(key)
    if value in (None, ''):
        if required:
            errors[key] = f'{label or "This field"} is required.'
        return ''
    if not isinstance(value, str):
        errors[key] = 'Must be text.'
        return ''
    value = value.strip()
    if len(value) > limit:
        errors[key] = f'At most {limit} characters.'
        return ''
    if required and not value:
        errors[key] = f'{label or "This field"} is required.'
    return value


def validate(business, row, data):
    """Clean a submission or raise RequestError with per-field messages."""
    from ..customers.identity import normalize
    if not isinstance(data, dict):
        raise RequestError('Send the form as an object.')
    errors = {}
    template = forms.TEMPLATES.get(data.get('template') or 'general')
    if template is None or template.id not in {t.id for t in forms.enabled(business, row)}:
        raise RequestError('This form is not offered by the business.', 'form_unavailable', fields={'template': 'Unknown form.'})
    if template.kind == 'ENQUIRY' and not row.enquiries_enabled:
        raise RequestError('This business is not taking enquiries here at the moment.', 'enquiries_off', 409)
    if template.kind != 'ENQUIRY' and not row.requests_enabled:
        raise RequestError('This business is not taking requests here at the moment.', 'requests_off', 409)
    clean = {'template': template}
    clean['name'] = _text(data, 'name', 150, errors, required=True, label='Your name')
    email = _text(data, 'email', 254, errors)
    phone = _text(data, 'phone', 40, errors)
    if email and not normalize('EMAIL', email):
        errors['email'] = 'Enter a valid email address.'
    if phone and not normalize('PHONE', phone):
        errors['phone'] = 'Enter a valid phone number, with the country code if you can.'
    if not email and not phone:
        errors['email'] = 'Give an email address or a phone number so the business can reply.'
    clean['email'], clean['phone'] = email, phone
    contact = data.get('preferred_contact') or ''
    if contact not in ('', 'EMAIL', 'PHONE', 'SMS', 'WHATSAPP'):
        errors['preferred_contact'] = 'Choose email, phone, SMS or WhatsApp.'
    elif contact == 'EMAIL' and not email:
        errors['preferred_contact'] = 'Add your email address to be contacted by email.'
    elif contact in ('PHONE', 'SMS', 'WHATSAPP') and not phone:
        errors['preferred_contact'] = 'Add your phone number to be contacted that way.'
    clean['preferred_contact'] = contact
    clean['message'] = _text(data, 'message', 5000, errors, required=template.id == 'general', label='Your message')
    category = _text(data, 'category', 100, errors)
    if category and category not in (row.enquiry_categories or []):
        errors['category'] = 'Choose one of the listed categories.'
    clean['category'] = category
    clean['item'] = None
    item_id = data.get('item')
    if item_id not in (None, ''):
        if not template.uses_item:
            errors['item'] = 'This form is not about a product or service.'
        else:
            item = (business.knowledge_entries.filter(pk=item_id, is_public=True, kind__in=('PRODUCT', 'SERVICE')).first()
                    if str(item_id).isdigit() else None)
            if item is None:
                errors['item'] = 'Choose one of the listed products or services.'
            clean['item'] = item
    location_id = data.get('location')
    clean['location'] = None
    if location_id not in (None, ''):
        location = (business.locations.filter(pk=location_id, status='ACTIVE').first()
                    if str(location_id).isdigit() and row.show_locations else None)
        if location is None:
            errors['location'] = 'Choose one of the listed locations.'
        clean['location'] = location
    if data.get('agree') is not True:
        errors['agree'] = 'Please confirm the business may use these details to reply to you.'
    marketing = data.get('marketing_consent', False)
    if not isinstance(marketing, bool):
        errors['marketing_consent'] = 'Must be true or false.'
    clean['marketing_consent'] = marketing is True
    try:
        clean['fields'] = forms.clean_fields(template, data.get('fields') or {})
    except forms.FormError as exc:
        errors.update({f'fields.{k}': v for k, v in exc.errors.items()})
        clean['fields'] = {}
    try:
        clean.update(forms.clean_schedule(template, data, _today(business)))
    except forms.FormError as exc:
        errors.update(exc.errors)
    key = data.get('idempotency_key') or ''
    if not isinstance(key, str) or len(key) > 64 or (key and not all(c.isalnum() or c in '-_' for c in key)):
        errors['idempotency_key'] = 'Invalid key.'
    clean['idempotency_key'] = key if isinstance(key, str) else ''
    if errors:
        raise RequestError('Please check the highlighted fields.', fields=errors)
    return clean


def _summary(clean):
    """The customer's request as one readable message for the inbox."""
    template = clean['template']
    lines = [f"{template.name} (from the customer page)"]
    if clean['item'] is not None:
        lines.append(f"About: {clean['item'].title}")
    if clean['category']:
        lines.append(f"Category: {clean['category']}")
    when = ' at '.join(filter(None, [clean['preferred_date'].strftime('%a %d %b %Y') if clean['preferred_date'] else '',
                                     clean['preferred_time']]))
    if when:
        lines.append(f"Preferred: {when}")
    if clean['party_size']:
        lines.append(f"People: {clean['party_size']}")
    labels = {f.id: f.label for f in template.fields}
    choice_labels = {f.id: dict(f.choices) for f in template.fields if f.choices}
    for key, value in clean['fields'].items():
        shown = choice_labels.get(key, {}).get(value, value)
        lines.append(f"{labels.get(key, key)}: {shown}")
    if clean['message']:
        lines += ['', clean['message']]
    return '\n'.join(lines)


def _customer_for(business, clean, access):
    """The submitter's profile: the one their access proves, else a new one.
    Typed details are stored unverified and never matched to someone else."""
    from ..customers import identity
    from ..models import Customer
    if access is not None and access.customer_id:
        customer = identity.resolve(access.customer)
        if customer is not None and customer.status == 'ACTIVE':
            return customer, False
    customer = Customer.objects.create(business=business, display_name=clean['name'][:150], source='CUSTOMER_PAGE',
                                       primary_location=clean['location'])
    identity.record_event(customer, 'CREATED', source='CUSTOMER_PAGE')
    return customer, True


def submit(business, row, data, files=(), access=None):
    """Record a submission. Returns (request, created). Repeating the same
    idempotency key returns the first request instead of a duplicate."""
    from ..customers import identity, privacy
    from ..models import (CapturedLead, ChatConversation, ChatMessage, CustomerRequest, CustomerRequestEvent)
    from ..messaging import attachments as attachment_store
    from ..platform import entitlements
    from .. import chatbot, tasks
    from . import notifications, stats

    clean = validate(business, row, data)
    template = clean['template']
    if clean['idempotency_key']:
        existing = CustomerRequest.objects.filter(business=business, idempotency_key=clean['idempotency_key']).first()
        if existing is not None:
            return existing, False
    checked = []
    for f in list(files)[:MAX_FILES + 1]:
        if len(checked) >= MAX_FILES:
            raise RequestError(f'Attach at most {MAX_FILES} files.', 'too_many_files')
        content = f.read(attachment_store.settings.CHANNEL_MAX_ATTACHMENT_BYTES + 1)
        if len(content) > attachment_store.settings.CHANNEL_MAX_ATTACHMENT_BYTES:
            raise RequestError(f'{attachment_store.clean_filename(f.name)}: the file is too large.', 'file_too_large')
        content_type, reason = attachment_store.check(content, f.content_type)
        if reason:
            raise RequestError(f'{attachment_store.clean_filename(f.name)}: {reason}', 'attachment_rejected')
        checked.append((f.name, content_type, content))

    now = timezone.now()
    try:
        with transaction.atomic():
            customer, new_customer = _customer_for(business, clean, access)
            for kind, value in (('EMAIL', clean['email']), ('PHONE', clean['phone'])):
                if value:
                    identity.add_contact(customer, kind, value, source='CUSTOMER_PAGE')
            limit_error = entitlements.conversation_limit_error(business)
            text = _summary(clean)
            conversation = ChatConversation.objects.create(
                business=business, persona=business.get_default_persona(), customer=customer, channel_type='WEBSITE',
                origin='CUSTOMER_PAGE', contact_name=clean['name'][:150],
                contact_address=(clean['email'] or clean['phone'])[:255],
                subject=(f"{template.name}: {clean['item'].title}" if clean['item'] else template.name)[:300],
                business_location=clean['location'], last_message_at=now, last_customer_message_at=now)
            message = ChatMessage.objects.create(conversation=conversation, role='VISITOR', text=text[:8000],
                                                 urgency=chatbot.classify_urgency(clean['message'] or text),
                                                 metadata={'source': 'customer_page', 'template': template.id})
            for name, content_type, content in checked:
                attachment_store.store(message, name, content_type, content)
            detail_kind = LEAD_DETAIL_KIND.get(template.kind)
            details = {}
            if detail_kind:
                details[detail_kind] = {
                    'date': clean['preferred_date'].isoformat() if clean['preferred_date'] else None,
                    'time': clean['preferred_time'] or None, 'party_size': clean['party_size'],
                    'special_requests': clean['message'][:500], 'occasion': str(clean['fields'].get('occasion', ''))[:100],
                    'status': 'REQUESTED', 'confirmed': False, 'requested_at': now.isoformat(),
                    'source': 'customer_page'}
            when = ' '.join(filter(None, [clean['preferred_date'].isoformat() if clean['preferred_date'] else '',
                                          clean['preferred_time']]))
            lead = CapturedLead.objects.create(
                business=business, conversation=conversation, customer=customer, name=clean['name'][:150],
                email=clean['email'] if '@' in clean['email'] else '', phone=clean['phone'][:30],
                interest=(clean['item'].title if clean['item'] else (clean['category'] or template.name))[:200],
                notes=(clean['message'] or template.name)[:1000],
                preferred_contact_method={'EMAIL': 'EMAIL', 'PHONE': 'PHONE', 'SMS': 'PHONE', 'WHATSAPP': 'PHONE'}
                .get(clean['preferred_contact'], ''),
                preferred_time=(f"{when}, {clean['party_size']} people" if clean['party_size'] and when else when)[:150],
                action_intent=LEAD_INTENT[template.kind], business_location=clean['location'], details=details,
                recommended_action=(f'Review the {template.name.lower()} and reply to the customer')[:200],
                urgency=message.urgency or 'LOW')
            request = CustomerRequest.objects.create(
                business=business, reference=new_reference(), kind=template.kind, template=template.id,
                customer=customer, conversation=conversation, lead=lead, item=clean['item'],
                category=clean['category'], name=clean['name'], email=clean['email'], phone=clean['phone'],
                message=clean['message'], fields=clean['fields'], preferred_contact=clean['preferred_contact'],
                preferred_date=clean['preferred_date'], preferred_time=clean['preferred_time'],
                party_size=clean['party_size'], business_location=clean['location'],
                source='PORTAL' if access is not None and access.scope == 'PORTAL' else 'CUSTOMER_PAGE',
                idempotency_key=clean['idempotency_key'])
            CustomerRequestEvent.objects.create(request=request, kind='CREATED', status='REQUESTED', actor='CUSTOMER',
                                                visible_to_customer=True)
            if template.kind != 'ENQUIRY':
                from ..crm import followups
                followups.ensure_for_lead(lead, f'Reply to {template.name.lower()} {request.reference}'[:200],
                                          source='PAGE', kind='APPOINTMENT')
            if clean['marketing_consent']:
                privacy.record_consent(customer, 'ANY', 'MARKETING', 'GRANTED', None, source='CUSTOMER',
                                       evidence='Ticked the marketing box on the customer page')
            stats.record(business, 'ENQUIRY' if template.kind == 'ENQUIRY' else 'REQUEST')
            ai = (template.kind == 'ENQUIRY' and not limit_error and row.chat_enabled and business.status == 'LIVE')
            # The AI may answer a plain enquiry from the business's own
            # information (the same runtime as the chat). Bookings and service
            # requests are already recorded and need a person: the AI does not
            # reply to them, so it cannot look like a confirmation.
            message_id, business_id, conversation_id = message.pk, business.pk, conversation.pk
            preview = f"{template.name}: {clean['name']}"[:200]
            transaction.on_commit(lambda: tasks.enqueue(tasks.channel_turn, message_id, ai) if ai else
                                  tasks.enqueue(tasks.send_priority_push_notification, business_id, conversation_id,
                                                'MEDIUM', preview))
            notifications.request_event(request, 'REQUEST_RECEIVED')
    except IntegrityError:
        if clean['idempotency_key']:
            existing = CustomerRequest.objects.filter(business=business, idempotency_key=clean['idempotency_key']).first()
            if existing is not None:
                return existing, False
        raise
    return request, True


def _sync_lead(request, status):
    """Keep the lead the existing Reservations/Appointments page shows in step."""
    from ..models import CapturedLead
    kind = LEAD_DETAIL_KIND.get(request.kind)
    if not kind or request.lead_id is None:
        return
    lead = CapturedLead.objects.select_for_update().filter(pk=request.lead_id).first()
    if lead is None:
        return
    details = dict(lead.details or {})
    detail = dict(details.get(kind) or {})
    lead_status = LEAD_STATUS[status]
    detail.update({'status': lead_status, 'confirmed': lead_status == 'CONFIRMED'})
    details[kind] = detail
    lead.details = details
    fields = ['details', 'updated_at']
    if status in ('ACCEPTED', 'DECLINED', 'CANCELLED', 'CLOSED'):
        lead.recommended_action = ''
        fields.append('recommended_action')
    lead.save(update_fields=fields)


def transition(request, to_status, *, user=None, actor='STAFF', note='', response_note=None):
    """Move a request to `to_status`. `request` must be locked by the caller
    (select_for_update inside a transaction). Raises RequestError."""
    from ..models import CustomerRequestEvent, LeadNote
    from . import notifications
    if to_status not in dict(request.STATUS_CHOICES):
        raise RequestError('Unknown status.', 'bad_status')
    if to_status == request.status:
        raise RequestError(f'It is already {request.get_status_display().lower()}.', 'unchanged', 409)
    if actor == 'CUSTOMER':
        if to_status != 'CANCELLED' or request.status not in CUSTOMER_CANCELLABLE:
            raise RequestError('This request can no longer be cancelled here. Contact the business.', 'not_allowed', 409)
    else:
        if to_status not in STAFF_TRANSITIONS.get(request.status, ()):
            raise RequestError(f'A {request.get_status_display().lower()} request cannot become '
                               f'{dict(request.STATUS_CHOICES)[to_status].lower()}.', 'bad_transition', 409)
        if to_status in DECISIONS and request.kind == 'ENQUIRY':
            raise RequestError('Enquiries are answered and closed, not accepted or declined.', 'bad_transition', 409)
        if to_status in DECISIONS and (actor != 'STAFF' or user is None):
            raise RequestError('Only a person in the business can accept or decline a request.', 'not_allowed', 403)
    note = (note or '').strip()[:1000]
    previous = request.status
    request.status = to_status
    fields = ['status', 'updated_at']
    if to_status in DECISIONS or (to_status == 'CANCELLED' and actor == 'STAFF'):
        request.decided_by, request.decided_at = user, timezone.now()
        fields += ['decided_by', 'decided_at']
    if response_note is not None:
        request.response_note = response_note.strip()[:1000]
        fields.append('response_note')
    request.save(update_fields=fields)
    CustomerRequestEvent.objects.create(request=request, kind='STATUS', status=to_status, actor=actor, user=user,
                                        note=(request.response_note if response_note is not None else ''),
                                        visible_to_customer=True)
    if note and actor == 'STAFF':
        CustomerRequestEvent.objects.create(request=request, kind='NOTE', actor='STAFF', user=user, note=note,
                                            visible_to_customer=False)
    _sync_lead(request, to_status)
    if request.lead_id:
        who = 'the customer' if actor == 'CUSTOMER' else (_name(user) if user else 'the system')
        LeadNote.objects.create(business_id=request.business_id, lead_id=request.lead_id, author=user,
                                text=(f'{request.get_kind_display()} {request.reference}: '
                                      f'{dict(request.STATUS_CHOICES)[previous].lower()} → '
                                      f'{request.get_status_display().lower()} by {who}.'
                                      + (f' {note}' if note else ''))[:2000])
    event = {'ACCEPTED': 'REQUEST_ACCEPTED', 'DECLINED': 'REQUEST_DECLINED', 'CANCELLED': 'REQUEST_CANCELLED'}.get(
        to_status, 'REQUEST_UPDATED')
    if actor != 'CUSTOMER':
        notifications.request_event(request, event)
    return request


def _name(user):
    return (user.get_full_name() or user.username) if user else ''


def cancel_by_customer(request, reason=''):
    from .. import tasks
    transition(request, 'CANCELLED', actor='CUSTOMER')
    if reason:
        from ..models import CustomerRequestEvent
        CustomerRequestEvent.objects.create(request=request, kind='MESSAGE', actor='CUSTOMER',
                                            note=reason.strip()[:1000], visible_to_customer=True)
    business_id, conversation_id = request.business_id, request.conversation_id
    text = f'{request.get_kind_display()} {request.reference} was cancelled by the customer.'
    if conversation_id:
        transaction.on_commit(lambda: tasks.enqueue(tasks.send_priority_push_notification, business_id,
                                                    conversation_id, 'MEDIUM', text))
    return request


def record_from_ai(lead, kind, preferred_date=None, preferred_time='', party_size=None, note=''):
    """The AI receptionist recorded a table/appointment request in a chat:
    give it a CustomerRequest too (source AI, status REQUESTED), so it shows
    in the request queue and, for a known customer, in their portal. One open
    request per lead - a second AI call updates it instead of duplicating."""
    from ..models import CustomerRequest, CustomerRequestEvent
    existing = CustomerRequest.objects.filter(lead=lead, kind=kind, status__in=OPEN).first()
    values = {'preferred_date': preferred_date, 'preferred_time': preferred_time or '', 'party_size': party_size,
              'name': (lead.name or '')[:150], 'phone': (lead.phone or '')[:40], 'email': (lead.email or '')[:254],
              'message': (note or '')[:5000]}
    if existing is not None:
        for key, value in values.items():
            setattr(existing, key, value)
        existing.save(update_fields=list(values) + ['updated_at'])
        return existing
    request = CustomerRequest.objects.create(
        business_id=lead.business_id, reference=new_reference(), kind=kind, source='AI', customer_id=lead.customer_id,
        conversation_id=lead.conversation_id, lead=lead, business_location_id=lead.business_location_id,
        department_id=lead.department_id, template='table' if kind == 'BOOKING' else 'appointment', **values)
    CustomerRequestEvent.objects.create(request=request, kind='CREATED', status='REQUESTED', actor='SYSTEM',
                                        note='Recorded by the AI receptionist in a chat.', visible_to_customer=True)
    return request


def customer_dict(request, events=True):
    """What the customer may see: no staff names, internal notes, lead data,
    scores or AI activity."""
    out = {
        'reference': request.reference, 'kind': request.kind, 'kind_label': request.get_kind_display(),
        'status': request.status, 'status_label': CUSTOMER_STATUS_TEXT[request.status],
        'item': request.item.title if request.item_id and request.item else '', 'category': request.category,
        'name': request.name, 'email': request.email, 'phone': request.phone, 'message': request.message,
        'fields': request.fields or {}, 'template': request.template,
        'preferred_date': request.preferred_date.isoformat() if request.preferred_date else None,
        'preferred_time': request.preferred_time, 'party_size': request.party_size,
        'response_note': request.response_note, 'created_at': request.created_at.isoformat(),
        'updated_at': request.updated_at.isoformat(), 'conversation': request.conversation_id,
        'can_cancel': request.status in CUSTOMER_CANCELLABLE,
    }
    if events:
        out['history'] = [{'status': e.status, 'status_label': CUSTOMER_STATUS_TEXT.get(e.status, '') if e.status else '',
                           'kind': e.kind, 'note': e.note, 'by': {'CUSTOMER': 'You', 'STAFF': 'The business',
                                                                  'SYSTEM': 'Automatic'}[e.actor],
                           'at': e.created_at.isoformat()}
                          for e in request.events.filter(visible_to_customer=True)]
    return out


def staff_dict(request, events=False):
    out = customer_dict(request, events=False)
    out.update({
        'id': request.pk, 'source': request.source, 'source_label': request.get_source_display(),
        'customer': request.customer_id, 'lead': request.lead_id,
        'business_location': request.business_location_id, 'department': request.department_id,
        'decided_by': _name(request.decided_by) if request.decided_by_id else '',
        'decided_at': request.decided_at.isoformat() if request.decided_at else None,
        'allowed': [s for s in STAFF_TRANSITIONS.get(request.status, ())
                    if not (s in DECISIONS and request.kind == 'ENQUIRY')],
    })
    if events:
        out['history'] = [{'status': e.status, 'kind': e.kind, 'note': e.note, 'actor': e.actor,
                           'by': _name(e.user) if e.user_id else {'CUSTOMER': 'Customer', 'SYSTEM': 'System'}.get(e.actor, ''),
                           'visible_to_customer': e.visible_to_customer, 'at': e.created_at.isoformat()}
                          for e in request.events.select_related('user')]
        out['notifications'] = [{'event': n.event, 'channel_type': n.channel_type, 'status': n.status,
                                 'status_label': n.get_status_display(), 'detail': n.detail,
                                 'at': n.created_at.isoformat()} for n in request.notifications.all()]
    return out
