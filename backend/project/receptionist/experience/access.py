"""
Customer access (docs/CUSTOMER_EXPERIENCE.md §7-8).

Customers never get a LeadGenius account or password. They get a bearer
token (header X-Customer-Token) for ONE business, stored only as a keyed hash
in CustomerAccess, time-limited and revocable:

* REQUEST access - returned once when a request is submitted. It opens that
  request and its conversation only (30 days). Holding a conversation id or a
  reference is never enough on its own.
* PORTAL access - after the customer proves they control an email address or
  phone number already on a customer profile of this business, with a one-time
  code or link (the Phase 4 ContactVerification, purpose LOGIN). It opens that
  profile's requests, conversations and preferences with this business only
  (7 days). The contact becomes verified, recorded as the customer's own proof.

Sign-in never reveals whether a contact is known: the answer, its timing (the
code is generated and sent by a background task) and the ticket returned are
the same either way. Identity rules are Phase 1/4's: a verified contact wins;
otherwise the most recently active profile holding that unverified contact is
used and others stay as possible duplicates for staff to review - nothing is
merged automatically.
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from ..messaging.base import hmac_hex, safe_equal

REQUEST_TTL = timedelta(days=30)
PORTAL_TTL = timedelta(days=7)
TICKET_MAX_AGE = 30 * 60
HEADER = 'HTTP_X_CUSTOMER_TOKEN'
TICKET_SALT = 'leadgenius.customer-login'


class AccessError(Exception):
    def __init__(self, message, code='invalid', status=400):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def _hash(token):
    return hmac_hex(settings.SECRET_KEY, f'customer-access:{token}')


def issue(business, scope, via, customer=None, request=None):
    from ..models import CustomerAccess
    token = secrets.token_urlsafe(32)
    ttl = PORTAL_TTL if scope == 'PORTAL' else REQUEST_TTL
    row = CustomerAccess.objects.create(business=business, customer=customer, request=request, scope=scope,
                                        created_via=via, token_hash=_hash(token), expires_at=timezone.now() + ttl)
    return token, row


def from_request(http_request, business):
    """The caller's live access to this business, or None."""
    from ..models import CustomerAccess
    token = http_request.META.get(HEADER, '')
    if not token or len(token) > 100:
        return None
    row = (CustomerAccess.objects.select_related('customer', 'request').filter(token_hash=_hash(token),
                                                                                 business=business).first())
    if row is None or row.revoked_at is not None or row.expires_at <= timezone.now():
        return None
    if row.customer_id is not None and row.customer.status not in ('ACTIVE', 'ARCHIVED'):
        # Erased or merged since: this access ends (a merge needs a new sign-in).
        revoke(row, 'customer_' + row.customer.status.lower())
        return None
    now = timezone.now()
    if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=5):
        type(row).objects.filter(pk=row.pk).update(last_used_at=now)
    return row


def revoke(row, reason):
    type(row).objects.filter(pk=row.pk, revoked_at__isnull=True).update(revoked_at=timezone.now(),
                                                                        revoked_reason=reason[:30])


def revoke_customer(customer, reason):
    from ..models import CustomerAccess
    return CustomerAccess.objects.filter(customer=customer, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoked_reason=reason[:30])


# ── sign-in ──────────────────────────────────────────────────────────────

def _kind_and_value(raw):
    from ..customers.identity import normalize
    raw = (raw or '').strip() if isinstance(raw, str) else ''
    if not raw or len(raw) > 254:
        return None, ''
    if '@' in raw:
        return 'EMAIL', normalize('EMAIL', raw)
    return 'PHONE', normalize('PHONE', raw)


def _contact_for(business, kind, normalized):
    from ..models import CustomerContact
    contacts = (CustomerContact.objects.select_related('customer')
                .filter(business=business, kind=kind, normalized=normalized, customer__status='ACTIVE'))
    verified = next((c for c in contacts if c.verified), None)
    if verified is not None:
        return verified
    return max(contacts, key=lambda c: c.customer.last_seen_at, default=None)


def _ticket(verification_id):
    # Same shape for known and unknown contacts: a random nonce is always included.
    return signing.dumps({'v': verification_id, 'n': secrets.token_urlsafe(9)}, salt=TICKET_SALT, compress=False)


def start_sign_in(business, raw_contact, portal_url):
    """Always returns a ticket. A code is sent (in the background) only when
    the contact belongs to an active customer of this business, a channel can
    carry it, and the per-contact / per-business limits allow it."""
    from ..messaging import verification
    from ..models import ContactVerification
    from .. import tasks
    kind, normalized = _kind_and_value(raw_contact)
    if not kind or not normalized:
        raise AccessError('Enter the email address or phone number you gave the business.', 'invalid_contact')
    contact = _contact_for(business, kind, normalized)
    if contact is None:
        return _ticket(0)
    channel = verification.channel_for(business, contact)
    now = timezone.now()
    hour = now - timedelta(hours=1)
    if (channel is None
            or ContactVerification.objects.filter(contact=contact, created_at__gte=hour).count()
            >= verification.PER_CONTACT_PER_HOUR
            or ContactVerification.objects.filter(business=business, created_at__gte=hour).count()
            >= verification.PER_BUSINESS_PER_HOUR):
        return _ticket(0)
    with transaction.atomic():
        ContactVerification.objects.filter(contact=contact, status='PENDING', purpose='LOGIN').update(status='CANCELLED')
        # Hashes are placeholders until the background task generates the
        # real code and link and sends them; nothing can match them before.
        row = ContactVerification.objects.create(
            business=business, customer=contact.customer, contact=contact, channel=channel,
            channel_type=channel.channel_type, purpose='LOGIN', code_hash=secrets.token_hex(32),
            token_hash=secrets.token_hex(32), expires_at=now + verification.CODE_TTL)
        row_id = row.pk
        transaction.on_commit(lambda: tasks.enqueue(tasks.send_customer_sign_in_code, row_id, portal_url))
    return _ticket(row_id)


def _verification_from_ticket(business, ticket):
    from ..models import ContactVerification
    try:
        data = signing.loads(ticket or '', salt=TICKET_SALT, max_age=TICKET_MAX_AGE)
    except signing.BadSignature:
        raise AccessError('This sign-in has expired. Ask for a new code.', 'expired', 409)
    vid = data.get('v') if isinstance(data, dict) else None
    if not vid:
        return None
    return ContactVerification.objects.filter(pk=vid, business=business, purpose='LOGIN').first()


def confirm_code(business, ticket, code):
    """Returns (token, access). Wrong codes count against the attempt limit
    (Phase 4 rules); an unknown contact always gets "not right"."""
    from ..messaging import verification
    found = _verification_from_ticket(business, ticket)
    if found is None:
        raise AccessError('That code is not right.', 'wrong_code')
    try:
        verified = verification.confirm_code(found.pk, found.contact, code, None)
    except verification.VerificationError as exc:
        raise AccessError(exc.message, exc.code, exc.status)
    return _open_portal(business, verified, 'CODE')


def confirm_link(business, link_token):
    from ..messaging import verification
    found = verification.find_by_token(link_token)
    if found is None or found.business_id != business.pk or found.purpose != 'LOGIN':
        raise AccessError('This sign-in link is not valid.', 'not_found', 404)
    try:
        verified = verification.confirm_token(link_token)
    except verification.VerificationError as exc:
        raise AccessError(exc.message, exc.code, exc.status)
    return _open_portal(business, verified, 'LINK')


def _open_portal(business, verified, via):
    from ..customers import identity
    from . import stats
    customer = identity.resolve(verified.customer)
    if customer is None or customer.status != 'ACTIVE':
        raise AccessError('This profile is not available. Contact the business.', 'inactive', 409)
    token, row = issue(business, 'PORTAL', via, customer=customer)
    identity.record_event(customer, 'PORTAL_SIGN_IN', None, via=via.lower(), contact_id=verified.contact_id)
    stats.record(business, 'PORTAL_SIGN_IN')
    return token, row


def sign_in_text(business, code, link, minutes):
    """Message for a sign-in code (email or SMS). No customer data in it."""
    return (f'Hello,\n\nYour code to sign in to your {business.name} customer page is {code}.\n\n'
            f'Or open this link and press "Sign in":\n{link}\n\n'
            f'The code expires in {minutes} minutes. If you did not ask for it, you can ignore this message.',
            f'{business.name}: your sign-in code is {code}. Or: {link} (expires in {minutes} min). Not you? Ignore this.')


def safe_token_equal(a, b):
    return safe_equal(a, b)
