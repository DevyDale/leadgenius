"""
Contact verification (docs/OMNICHANNEL.md §10): proof that a customer
controls an email address or phone number.

* A team member asks for it from the customer's profile. LeadGenius sends a
  6-digit code and a one-time link to that address over a connected channel
  (email for an address, SMS for a number).
* The contact becomes verified only when the code is entered (the customer
  reads it to the team) or the link is confirmed by the customer - never
  because a message arrived from that address or a number was typed.
* Only keyed hashes of the code and link token are stored. Codes expire after
  30 minutes, allow 5 wrong tries, and requests are rate-limited per contact
  and per business. Codes and tokens never appear in logs, messages stored
  in conversations, or API responses.
* Verification goes through customers/identity.verify_contact, so a value
  already verified on another customer is refused (review a merge instead).
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..customers import identity as customer_identity
from . import credentials, policy, registry
from .base import AmbiguousSend, Outbound, ProviderError, hmac_hex, safe_equal

CODE_TTL = timedelta(minutes=30)
MAX_ATTEMPTS = 5
PER_CONTACT_PER_HOUR = 3
PER_BUSINESS_PER_HOUR = 30
CHANNEL_FOR_KIND = {'EMAIL': ('EMAIL',), 'PHONE': ('SMS',)}


class VerificationError(Exception):
    def __init__(self, message, code='invalid', status=400):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def _hash(value):
    return hmac_hex(settings.SECRET_KEY, f'contact-verification:{value}')


def channel_for(business, contact):
    from ..models import Channel
    for channel_type in CHANNEL_FOR_KIND.get(contact.kind, ()):
        channel = (Channel.objects.filter(business=business, channel_type=channel_type, status='CONNECTED')
                   .order_by('pk').first())
        if channel is not None:
            return channel
    return None


def confirm_url(token, request=None):
    path = f'/api/channels/verify-contact/{token}/'
    if settings.PUBLIC_WEBHOOK_BASE_URL:
        return settings.PUBLIC_WEBHOOK_BASE_URL + path
    return request.build_absolute_uri(path) if request is not None else path


def start(contact, user, request=None):
    from ..models import ContactVerification
    customer = contact.customer
    business = customer.business
    if contact.verified:
        raise VerificationError('This contact is already verified.', 'already_verified')
    if customer.status not in ('ACTIVE', 'ARCHIVED'):
        raise VerificationError('This profile is not active.', 'inactive')
    now = timezone.now()
    hour = now - timedelta(hours=1)
    if ContactVerification.objects.filter(contact=contact, created_at__gte=hour).count() >= PER_CONTACT_PER_HOUR:
        raise VerificationError('Too many codes were sent to this contact in the last hour. Try again later.',
                                'rate_limited', 429)
    if ContactVerification.objects.filter(business=business, created_at__gte=hour).count() >= PER_BUSINESS_PER_HOUR:
        raise VerificationError('Too many verification codes were sent from this business in the last hour.',
                                'rate_limited', 429)
    channel = channel_for(business, contact)
    if channel is None:
        what = 'an email channel' if contact.kind == 'EMAIL' else 'an SMS channel'
        raise VerificationError(f'Connect {what} first: the code has to be sent to the customer.', 'no_channel', 409)
    if not policy.consent_ok(customer, channel.channel_type):
        raise VerificationError('The customer asked not to be contacted on this channel.', 'opted_out', 409)

    code, token = f'{secrets.randbelow(10 ** 6):06d}', secrets.token_urlsafe(32)
    with transaction.atomic():
        ContactVerification.objects.filter(contact=contact, status='PENDING').update(status='CANCELLED')
        verification = ContactVerification.objects.create(
            business=business, customer=customer, contact=contact, channel=channel, channel_type=channel.channel_type,
            code_hash=_hash(code), token_hash=_hash(token), expires_at=now + CODE_TTL, requested_by=user)
    minutes = int(CODE_TTL.total_seconds() // 60)
    link = confirm_url(token, request)
    if channel.channel_type == 'EMAIL':
        text = (f'Hello,\n\n{business.name} asked to confirm that this email address is yours.\n\n'
                f'Your code is {code}. You can read it to the team, or confirm here:\n{link}\n\n'
                f'The code expires in {minutes} minutes. If you did not expect this, you can ignore this email.')
    else:
        text = f'{business.name}: your code is {code}. Or confirm: {link} (expires in {minutes} min). Not you? Ignore this.'
    adapter = registry.get(channel.provider)
    outbound = Outbound(to=contact.normalized, text=text,
                        subject=f'Confirm your email address for {business.name}' if channel.channel_type == 'EMAIL' else '')
    try:
        result = adapter.send(channel, credentials.read(channel), outbound)
    except (ProviderError, AmbiguousSend) as exc:
        verification.status, verification.send_error = 'NOT_SENT', str(getattr(exc, 'message', exc))[:300]
        verification.save(update_fields=['status', 'send_error'])
        raise VerificationError(f'The code could not be sent: {verification.send_error}', 'not_sent', 502)
    verification.provider_message_id = result.external_id[:255]
    verification.save(update_fields=['provider_message_id'])
    customer_identity.record_event(customer, 'UPDATED', user, verification='code_sent', contact_id=contact.pk,
                                   channel=channel.channel_type)
    return verification


def _open_error(verification):
    """The reason this verification cannot be used, updating EXPIRED; None when open."""
    if verification.status != 'PENDING':
        return VerificationError('This verification is no longer open. Send a new code.', 'closed', 409)
    if timezone.now() > verification.expires_at:
        verification.status = 'EXPIRED'
        verification.save(update_fields=['status'])
        return VerificationError('The code has expired. Send a new one.', 'expired', 409)
    return None


def _complete(verification, user, via):
    method = (f'Customer entered the code sent by {verification.get_channel_type_display().lower()}' if via == 'code'
              else f'Customer confirmed the link sent by {verification.get_channel_type_display().lower()}')
    try:
        with transaction.atomic():
            # Phase 5 sign-in codes go to contacts that may already be verified;
            # their original verification record is kept as it is.
            if not verification.contact.verified:
                customer_identity.verify_contact(verification.contact, user, method)
    except customer_identity.IdentityError as exc:
        # Kept open: the team can resolve the duplicate and the customer can try again.
        raise VerificationError(exc.message, exc.code, exc.status)
    verification.status, verification.verified_at, verification.verified_via = 'VERIFIED', timezone.now(), via
    verification.save(update_fields=['status', 'verified_at', 'verified_via'])
    _mark_identities(verification)
    return verification


def _mark_identities(verification):
    """The proven address on its channels now verifiably belongs to this customer."""
    from ..models import ChannelIdentity
    types = ('EMAIL',) if verification.contact.kind == 'EMAIL' else ('SMS', 'WHATSAPP')
    ChannelIdentity.objects.filter(business_id=verification.business_id, channel_type__in=types,
                                   address=verification.contact.normalized,
                                   customer_id=verification.customer_id).update(verified=True, link_method='CODE')


def confirm_code(verification_id, contact, code, user):
    """Errors are raised after the transaction commits, so a wrong guess is
    always counted (the attempt limit cannot be rolled back)."""
    from ..models import ContactVerification
    error = None
    with transaction.atomic():
        verification = ContactVerification.objects.select_for_update().filter(pk=verification_id, contact=contact).first()
        if verification is None:
            raise VerificationError('No such verification.', 'not_found', 404)
        error = _open_error(verification)
        if error is None:
            verification.attempts += 1
            if safe_equal(_hash(str(code or '').strip()), verification.code_hash):
                verification.save(update_fields=['attempts'])
            else:
                if verification.attempts >= MAX_ATTEMPTS:
                    verification.status = 'FAILED'
                verification.save(update_fields=['attempts', 'status'])
                left = MAX_ATTEMPTS - verification.attempts
                error = VerificationError('That code is not right.' + (f' {left} tries left.' if left > 0 else
                                                                       ' No tries left: send a new code.'), 'wrong_code')
    if error is not None:
        raise error
    with transaction.atomic():
        return _complete(verification, user, 'code')


def find_by_token(token):
    from ..models import ContactVerification
    if not token or len(token) > 100:
        return None
    return ContactVerification.objects.select_related('business', 'contact').filter(token_hash=_hash(token)).first()


def confirm_token(token):
    from ..models import ContactVerification
    found = find_by_token(token)
    if found is None:
        raise VerificationError('This link is not valid.', 'not_found', 404)
    with transaction.atomic():
        verification = ContactVerification.objects.select_for_update().get(pk=found.pk)
        error = _open_error(verification)
        if error is None:
            return _complete(verification, None, 'link')
    raise error
