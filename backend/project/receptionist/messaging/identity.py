"""
Who sent a channel message (docs/OMNICHANNEL.md §9). Built on the Phase 1
rules in customers/identity.py:

* One ChannelIdentity per (business, channel, address). The same address on the
  same channel is the same sender - like the widget's browser id.
* A new address is linked to an existing customer ONLY when it equals a
  contact that customer has verified (proof the customer controls it). The
  link is marked verified and recorded on the customer's history.
* Otherwise a new profile is created, with the email/phone as an UNVERIFIED
  contact. Phase 1's duplicate suggestions then show it to staff, who can
  merge (manual, audited, reversible) - nothing is merged automatically,
  because a From address or a typed number is not proof.
* Receiving a message from an address never verifies it (an email From can
  be forged); only a confirmed code (verification.py) or a staff action does.
"""
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..customers import identity as customer_identity

CONTACT_KIND = {'EMAIL': 'EMAIL', 'SMS': 'PHONE', 'WHATSAPP': 'PHONE'}


def normalise(channel_type, raw):
    raw = (raw or '').strip()
    kind = CONTACT_KIND.get(channel_type)
    if kind == 'EMAIL':
        return customer_identity.normalize('EMAIL', raw)
    if kind == 'PHONE':
        value = customer_identity.normalize('PHONE', raw if raw.startswith('+') else '+' + raw.lstrip('+'))
        return value
    return raw[:255] if raw.isdigit() or raw.replace('-', '').isalnum() else ''


def _verified_holder(business, channel_type, address):
    from ..models import CustomerContact
    kind = CONTACT_KIND.get(channel_type)
    if not kind:
        return None
    contact = (CustomerContact.objects.filter(business=business, kind=kind, normalized=address, verified=True)
               .select_related('customer').first())
    return customer_identity.resolve(contact.customer) if contact else None


def identify(channel, address, display_name=''):
    """The ChannelIdentity for this sender, with a usable customer."""
    from ..models import ChannelIdentity, Customer
    business = channel.business
    try:
        with transaction.atomic():
            identity, created = ChannelIdentity.objects.select_for_update().get_or_create(
                business=business, channel_type=channel.channel_type, address=address,
                defaults={'display_name': (display_name or '')[:150]})
    except IntegrityError:
        identity, created = ChannelIdentity.objects.get(business=business, channel_type=channel.channel_type,
                                                        address=address), False
    customer = customer_identity.resolve(identity.customer) if identity.customer_id else None
    if customer is not None and customer.status == 'ERASED':
        customer = None          # an erased profile is never re-used
    if customer is None:
        holder = _verified_holder(business, channel.channel_type, address)
        if holder is not None and holder.status in ('ACTIVE', 'ARCHIVED'):
            customer, identity.verified, identity.link_method = holder, True, 'VERIFIED_CONTACT'
            customer_identity.record_event(customer, 'LINKED', channel=channel.channel_type,
                                           evidence='message from a verified contact')
        else:
            customer = Customer.objects.create(business=business, display_name=(display_name or '')[:150],
                                               source=channel.channel_type, primary_location=channel.business_location)
            customer_identity.record_event(customer, 'CREATED', source=channel.channel_type, channel_id=channel.pk)
            kind = CONTACT_KIND.get(channel.channel_type)
            if kind:
                try:
                    customer_identity.add_contact(customer, kind, address, source='CONVERSATION')
                except customer_identity.IdentityError:
                    pass
            identity.verified, identity.link_method = False, 'NEW_PROFILE'
        identity.customer = customer
    if display_name and not identity.display_name:
        identity.display_name = display_name[:150]
    if display_name and not customer.display_name:
        customer.display_name = display_name[:150]
        customer.save(update_fields=['display_name', 'updated_at'])
    now = timezone.now()
    identity.last_seen_at = now
    identity.save()
    if customer.last_seen_at < now:
        type(customer).objects.filter(pk=customer.pk).update(last_seen_at=now)
    return identity


def link(identity, customer, user, method='STAFF'):
    """Staff links a channel sender to a customer (audited on the customer)."""
    previous = identity.customer_id
    identity.customer, identity.verified, identity.link_method, identity.linked_by = customer, True, method, user
    identity.save(update_fields=['customer', 'verified', 'link_method', 'linked_by'])
    customer_identity.record_event(customer, 'LINKED', user, channel=identity.channel_type,
                                   evidence='linked by staff' if method == 'STAFF' else 'confirmed with a code',
                                   previous_customer_id=previous)
    return identity
