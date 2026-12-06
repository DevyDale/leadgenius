"""
Customer notifications (docs/CUSTOMER_EXPERIENCE.md §11).

Service updates only - never marketing or broadcasts. Every event becomes a
CustomerNotification the customer sees in their portal. It is also sent by
email or SMS only when all of these hold, and otherwise the row records why
not (nothing pretends to have been delivered):

* the business turned customer updates on, for this event;
* the customer gave a contact for it and has not opted out of service
  messages on that channel (Phase 1 consent rules via messaging.policy);
* a channel of that type is CONNECTED (Phase 4 adapters, same credentials).

Sending goes through the channel adapter in a background task. SENT means the
provider accepted it; an ambiguous provider answer is recorded as UNKNOWN and
never retried automatically. One row per (request, event, status change), so
a retry or double click cannot send twice.
"""
from django.db import IntegrityError, transaction
from django.utils import timezone

TITLES = {
    'REQUEST_RECEIVED': ('We received your {kind}', 'Reference {ref}. {business} will review it - this is not a '
                                                    'confirmation.'),
    'REQUEST_UPDATED': ('Your {kind} is now: {status}', 'Reference {ref}.'),
    'REQUEST_ACCEPTED': ('Your {kind} was accepted', 'Reference {ref}. {business} accepted your request.'),
    'REQUEST_DECLINED': ('Your {kind} was declined', 'Reference {ref}. {business} could not accept your request.'),
    'REQUEST_CANCELLED': ('Your {kind} was cancelled', 'Reference {ref}.'),
    'STAFF_REPLY': ('New reply from {business}', 'Open your customer page to read it.'),
}
REPLY_QUIET_MINUTES = 30


def _settings(business):
    from .branding import for_business
    return for_business(business)


def _route(business, customer, preferred):
    """(channel, address, reason) - reason is a CustomerNotification status
    when it cannot be sent."""
    from ..messaging import policy
    from ..models import Channel
    if customer is None:
        return None, '', 'NO_CONTACT'
    contacts = list(customer.contacts.all())
    emails = [c for c in contacts if c.kind == 'EMAIL']
    phones = [c for c in contacts if c.kind == 'PHONE']
    order = ['SMS', 'EMAIL'] if preferred in ('PHONE', 'SMS', 'WHATSAPP') else ['EMAIL', 'SMS']
    if not emails and not phones:
        return None, '', 'NO_CONTACT'
    seen_channel = False
    opted_out = False
    for channel_type in order:
        pool = emails if channel_type == 'EMAIL' else phones
        if not pool:
            continue
        channel = Channel.objects.filter(business=business, channel_type=channel_type, status='CONNECTED').order_by('pk').first()
        if channel is None:
            continue
        seen_channel = True
        if not policy.consent_ok(customer, channel_type):
            opted_out = True
            continue
        contact = next((c for c in pool if c.verified), None) or next((c for c in pool if c.is_primary), None) or pool[0]
        return channel, contact.normalized, ''
    if opted_out:
        return None, '', 'OPTED_OUT'
    return None, '', 'NO_CHANNEL' if not seen_channel else 'NO_CONTACT'


def _create(business, customer, request, event, key, title, body, preferred='', reservation=None, order=None):
    from ..models import CustomerNotification
    from .. import tasks
    row_settings = _settings(business)
    allowed_events = row_settings.notify_events or []
    status, detail, channel, address = 'PENDING', '', None, ''
    if not row_settings.notify_customers or (allowed_events and event not in allowed_events):
        status, detail = 'DISABLED', 'The business does not send this update by email or SMS.'
    else:
        channel, address, reason = _route(business, customer, preferred)
        if reason:
            status = reason
            detail = {'NO_CHANNEL': 'No email or SMS channel is connected, so it is shown here only.',
                      'NO_CONTACT': 'No email address or phone number to send it to.',
                      'OPTED_OUT': 'The customer opted out of service messages on these channels.'}[reason]
    try:
        with transaction.atomic():
            row = CustomerNotification.objects.create(
                business=business, customer=customer, request=request, reservation=reservation, order=order,
                event=event, title=title[:200],
                body=body[:1000], channel_type=channel.channel_type if channel else '', status=status,
                detail=detail[:300], idempotency_key=key[:100])
    except IntegrityError:
        return CustomerNotification.objects.filter(idempotency_key=key[:100]).first()
    if status == 'PENDING':
        row_id = row.pk
        transaction.on_commit(lambda: tasks.enqueue(tasks.send_customer_notification, row_id))
    return row


def request_event(request, event):
    from ..models import CustomerRequestEvent
    business = request.business
    last = CustomerRequestEvent.objects.filter(request=request).order_by('-pk').values_list('pk', flat=True).first()
    title, body = TITLES[event]
    values = {'kind': request.get_kind_display().lower(), 'ref': request.reference, 'business': business.name,
              'status': request.get_status_display().lower()}
    body = body.format(**values)
    if request.response_note and event in ('REQUEST_ACCEPTED', 'REQUEST_DECLINED', 'REQUEST_UPDATED',
                                           'REQUEST_CANCELLED'):
        body += f' Message from {business.name}: {request.response_note}'
    return _create(business, request.customer, request, event, f'req:{request.pk}:{event}:{last or 0}',
                   title.format(**values), body, request.preferred_contact)


def staff_reply(conversation):
    """A person in the business replied to a customer-page conversation: the
    reply is in the portal; tell the customer at most once per half hour."""
    from ..models import CustomerRequest
    if conversation.origin != 'CUSTOMER_PAGE' or conversation.customer_id is None:
        return None
    bucket = int(timezone.now().timestamp() // (REPLY_QUIET_MINUTES * 60))
    request = CustomerRequest.objects.filter(conversation=conversation).order_by('-pk').first()
    title, body = TITLES['STAFF_REPLY']
    values = {'business': conversation.business.name}
    return _create(conversation.business, conversation.customer, request, 'STAFF_REPLY',
                   f'reply:{conversation.pk}:{bucket}', title.format(**values), body.format(**values),
                   request.preferred_contact if request else '')


def portal_link(business):
    from django.conf import settings as django_settings
    from .branding import for_business
    base = getattr(django_settings, 'PUBLIC_SITE_URL', '') or django_settings.PUBLIC_WEBHOOK_BASE_URL or ''
    return f'{base}/b/{for_business(business).slug}/portal' if base else ''


def deliver(notification_id):
    """Send one PENDING notification (background task)."""
    from ..messaging import credentials, registry
    from ..messaging.base import AmbiguousSend, Outbound, ProviderError
    from ..models import Channel, CustomerNotification
    with transaction.atomic():
        row = (CustomerNotification.objects.select_for_update(of=('self',)).select_related('business', 'customer')
               .filter(pk=notification_id, status='PENDING').first())
        if row is None:
            return 'skipped'
        channel, address, reason = _route(row.business, row.customer,
                                          row.request.preferred_contact if row.request_id else '')
        if reason:
            row.status, row.detail = reason, 'Could not be sent when it was due.'
            row.save(update_fields=['status', 'detail'])
            return reason
        row.status, row.channel_type = 'UNKNOWN', channel.channel_type   # until the provider answers
        row.save(update_fields=['status', 'channel_type'])
    link = portal_link(row.business)
    text = f'{row.title}\n\n{row.body}' + (f'\n\n{link}' if link else '')
    if channel.channel_type == 'SMS':
        text = f'{row.business.name}: {row.title}. {row.body}' + (f' {link}' if link else '')
    outbound = Outbound(to=address, text=text[:1600], subject=row.title if channel.channel_type == 'EMAIL' else '')
    try:
        result = registry.get(channel.provider).send(channel, credentials.read(channel), outbound)
    except AmbiguousSend:
        CustomerNotification.objects.filter(pk=row.pk).update(
            status='UNKNOWN', detail='The provider did not say whether it was sent. It is not retried.')
        return 'unknown'
    except ProviderError as exc:
        CustomerNotification.objects.filter(pk=row.pk).update(status='FAILED',
                                                              detail=str(getattr(exc, 'message', exc))[:300])
        return 'failed'
    CustomerNotification.objects.filter(pk=row.pk).update(
        status='SENT', sent_at=timezone.now(), provider_message_id=(result.external_id or '')[:255], detail='')
    Channel.objects.filter(pk=channel.pk).update(last_outbound_at=timezone.now())
    return 'sent'


def customer_dict(row):
    return {'id': row.pk, 'event': row.event, 'title': row.title, 'body': row.body, 'request': row.request.reference
            if row.request_id else None, 'sent_by': row.channel_type if row.status == 'SENT' else '',
            'at': row.created_at.isoformat()}
