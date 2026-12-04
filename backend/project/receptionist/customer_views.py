"""
Customer management API (LeadGenius 3.0 Phase 1 / Milestone 7), mixed into
BusinessViewSet like PlatformActions. All routes live under
/api/receptionist/businesses/{id}/customers/ (docs/CUSTOMER_INTELLIGENCE.md).

Who may do what:
* Anyone on the team who can see the customer (location/department scope):
  view, create, edit the profile, add notes, contacts, memories and consent,
  verify contacts and memories.
* OWNER/ADMIN only: delete contacts or memories, merge, undo a merge, export,
  erase.
Everything requires the `customer_management` capability.
"""
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from .customers import identity, memory as customer_memory, privacy, timeline
from .customers.access import visible_customers
from .customers.identity import IdentityError
from .models import (
    BusinessLocation, CapturedLead, ChatConversation, Customer, CustomerContact, CustomerMemory, CustomerMerge,
    CustomerNote,
)
from .platform import access, entitlements

CURATOR_ONLY = 'Only the business owner or an admin can do this.'
MAX_TAGS, MAX_TAG_LENGTH = 20, 40
PAGE_SIZE_MAX = 100


def _memories_in_scope(customer, scope):
    """Location-specific memories are seen only by staff who cover that
    location; memories with no location are seen by everyone who sees the
    customer; memories from another department's enquiry are hidden from
    department-restricted staff (customers/access.memories_in_scope)."""
    from .customers.access import memories_in_scope
    return memories_in_scope(customer, scope)


def _err(message, code='invalid', http=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'error': message, 'code': code, **extra}, status=http)


def _identity_error(e):
    return _err(e.message, e.code, e.status, **e.extra)


def _who(user):
    return (user.get_full_name() or user.username) if user else ''


def _contact_dict(c):
    return {'id': c.id, 'kind': c.kind, 'value': c.value, 'verified': c.verified, 'is_primary': c.is_primary,
            'source': c.source, 'verification_method': c.verification_method,
            'verified_at': c.verified_at.isoformat() if c.verified_at else None, 'verified_by': _who(c.verified_by)}


def _summary(c, contacts=None):
    contacts = contacts if contacts is not None else list(c.contacts.all())
    email = next((x for x in contacts if x.kind == 'EMAIL' and x.is_primary), None) or \
        next((x for x in contacts if x.kind == 'EMAIL'), None)
    phone = next((x for x in contacts if x.kind == 'PHONE' and x.is_primary), None) or \
        next((x for x in contacts if x.kind == 'PHONE'), None)
    return {
        'id': c.id, 'name': c.display_name or 'Unnamed customer', 'has_name': bool(c.display_name),
        'status': c.status, 'email': email.value if email else '', 'email_verified': bool(email and email.verified),
        'phone': phone.value if phone else '', 'phone_verified': bool(phone and phone.verified),
        'tags': c.tags or [], 'source': c.source, 'preferred_channel': c.preferred_channel,
        'primary_location': c.primary_location_id,
        'primary_location_name': c.primary_location.name if c.primary_location_id else '',
        'first_seen_at': c.first_seen_at.isoformat(), 'last_seen_at': c.last_seen_at.isoformat(),
        'leads': getattr(c, 'n_leads', None), 'conversations': getattr(c, 'n_conversations', None),
    }


def _clean_tags(value):
    if not isinstance(value, list) or len(value) > MAX_TAGS:
        raise IdentityError(f'Tags must be a list of up to {MAX_TAGS}.', extra={'fields': {'tags': 'Invalid tags.'}})
    tags = []
    for t in value:
        t = str(t).strip().lower()[:MAX_TAG_LENGTH]
        if t and t not in tags:
            tags.append(t)
    return tags


class CustomerActions:

    # ── helpers ───────────────────────────────────────────────────────────

    def _customer_context(self, pk):
        """(business, scope) after the business, role and entitlement checks."""
        business = self.get_object()
        entitlements.require(business, 'customer_management')
        scope = access.scope_for(self.request.user, business)
        return business, scope

    def _visible_customer(self, business, scope, customer_id, include_closed=False):
        return get_object_or_404(visible_customers(business, scope, include_closed=include_closed)
                                 .select_related('primary_location'), pk=customer_id)

    def _customer_location(self, business, scope, value):
        if value in (None, ''):
            return None
        loc = BusinessLocation.objects.filter(business=business, pk=value).first() if str(value).isdigit() else None
        if loc is None:
            raise IdentityError('Choose one of this business’s locations.',
                                extra={'fields': {'primary_location': 'Unknown location.'}})
        if not scope.can_see_location(loc.pk):
            raise IdentityError('You can only choose your own locations.',
                                extra={'fields': {'primary_location': 'Not one of your locations.'}})
        return loc

    def _detail(self, business, scope, customer):
        contacts = list(customer.contacts.select_related('verified_by'))
        convs = ChatConversation.objects.filter(scope.records_q(), customer=customer)
        leads = CapturedLead.objects.filter(scope.records_q(), customer=customer)
        by_location = {}
        for row in convs.values('business_location_id', 'business_location__name').annotate(n=Count('id')):
            key = row['business_location_id']
            by_location[key] = {'location': key, 'name': row['business_location__name'] or 'Not placed',
                                'conversations': row['n'], 'leads': 0}
        for row in leads.values('business_location_id', 'business_location__name').annotate(n=Count('id')):
            key = row['business_location_id']
            by_location.setdefault(key, {'location': key, 'name': row['business_location__name'] or 'Not placed',
                                         'conversations': 0, 'leads': 0})['leads'] = row['n']
        duplicates = [d for d in identity.duplicate_candidates(business, customer_ids=[customer.pk])
                      if customer.pk in (d['a'], d['b'])]
        visible_ids = set(visible_customers(business, scope).filter(
            pk__in=[d['a'] for d in duplicates] + [d['b'] for d in duplicates]).values_list('pk', flat=True))
        return {
            **_summary(customer, contacts),
            'contacts': [_contact_dict(c) for c in contacts],
            'memories': [customer_memory.as_dict(m) for m in
                         customer_memory.active(_memories_in_scope(customer, scope)).order_by('key', '-created_at')],
            'consent': privacy.consent_summary(customer),
            'may_contact': {p: privacy.may_contact(customer, 'ANY', p) for p in ('MARKETING', 'SERVICE')},
            'notes': [{'id': n.id, 'text': n.text, 'by': _who(n.author), 'at': n.created_at.isoformat()}
                      for n in customer.notes.select_related('author')[:50]],
            'counts': {'conversations': convs.count(), 'leads': leads.count(),
                       'won': leads.filter(status='WON').count()},
            'locations': sorted(by_location.values(), key=lambda r: -(r['conversations'] + r['leads'])),
            'duplicates': [{'customer_id': d['b'] if d['a'] == customer.pk else d['a'], 'matches': d['matches']}
                           for d in duplicates
                           if (d['b'] if d['a'] == customer.pk else d['a']) in visible_ids],
            'merged_from': list(customer.merged_from.values_list('pk', flat=True)),
            'open_merges': [{'id': m.id, 'merged_customer': m.merged_id, 'at': m.performed_at.isoformat()}
                            for m in customer.merges_received.filter(reverted_at__isnull=True)],
            'can_manage': scope.is_manager_role,
            # Phase 2: the customer's deals the viewer may see (docs/CRM.md).
            'deals': [{'id': d.id, 'title': d.title, 'status': d.status, 'stage': d.stage.name,
                       'estimated_value': str(d.estimated_value) if d.estimated_value is not None else None,
                       'currency': d.currency}
                      for d in customer.deals.filter(scope.records_q()).select_related('stage')[:50]],
            'open_follow_ups': customer.follow_ups.filter(scope.records_q(), status='OPEN').count(),
        }

    # ── directory ─────────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'post'], url_path='customers')
    def customers(self, request, pk=None):
        business, scope = self._customer_context(pk)
        if request.method == 'POST':
            return self._create_customer(business, scope, request.data)
        p = request.query_params
        qs = visible_customers(business, scope, include_closed=p.get('status') in ('MERGED', 'ERASED'))
        status_filter = p.get('status') or 'ACTIVE'
        if status_filter != 'ALL':
            qs = qs.filter(status=status_filter)
        q = (p.get('q') or '').strip()
        if q:
            digits = ''.join(ch for ch in q if ch.isdigit())
            match = Q(display_name__icontains=q) | Q(contacts__normalized__icontains=q.lower())
            if len(digits) >= 4:
                match |= Q(contacts__normalized__contains=digits)
            qs = qs.filter(match)
        if p.get('tag'):
            # Portable across PostgreSQL and SQLite (JSON `contains` is not).
            tag = p['tag'].strip().lower()
            qs = qs.filter(pk__in=[pk for pk, tags in qs.values_list('pk', 'tags') if tag in (tags or [])])
        if p.get('location', '').isdigit():
            qs = qs.filter(Q(primary_location_id=p['location']) | Q(conversations__business_location_id=p['location']))
        if p.get('source'):
            qs = qs.filter(source=p['source'])
        if p.get('verified') == 'true':
            qs = qs.filter(contacts__verified=True)
        for key, lookup in (('seen_after', 'last_seen_at__gte'), ('seen_before', 'last_seen_at__lte')):
            when = parse_datetime(p.get(key) or '')
            if when:
                qs = qs.filter(**{lookup: when})
        qs = qs.distinct().order_by('-last_seen_at', '-pk')
        try:
            page = max(1, int(p.get('page', 1)))
            size = min(PAGE_SIZE_MAX, max(1, int(p.get('page_size', 25))))
        except ValueError:
            return _err('page and page_size must be numbers.')
        total = qs.count()
        rows = list(qs.select_related('primary_location').prefetch_related('contacts')
                    .annotate(n_leads=Count('leads', distinct=True),
                              n_conversations=Count('conversations', distinct=True))
                    [(page - 1) * size: page * size])
        tags = sorted({t for tags in visible_customers(business, scope).values_list('tags', flat=True)
                       for t in (tags or [])})
        return Response({'count': total, 'page': page, 'page_size': size,
                         'results': [_summary(c, list(c.contacts.all())) for c in rows],
                         'tags': tags, 'can_manage': scope.is_manager_role})

    def _create_customer(self, business, scope, data):
        name = str(data.get('name') or '').strip()[:150]
        email, phone = str(data.get('email') or '').strip(), str(data.get('phone') or '').strip()
        fields = {}
        if not (name or email or phone):
            fields['name'] = 'Enter a name, an email address or a phone number.'
        if email and not identity.normalize('EMAIL', email):
            fields['email'] = 'Enter a valid email address.'
        if phone and not identity.normalize('PHONE', phone):
            fields['phone'] = 'Enter a valid phone number.'
        if fields:
            return _err('Please check the highlighted fields.', fields=fields)
        try:
            location = self._customer_location(business, scope, data.get('primary_location'))
            tags = _clean_tags(data.get('tags', []))
        except IdentityError as e:
            return _identity_error(e)
        if scope.location_ids is not None and location is None and scope.location_ids:
            # A restricted member files new customers under one of their locations,
            # so the profile stays visible to them and to the right team.
            location = BusinessLocation.objects.filter(pk__in=scope.location_ids).order_by('pk').first()
        customer = Customer.objects.create(business=business, display_name=name, source='STAFF', tags=tags,
                                           primary_location=location, created_by=self.request.user)
        identity.record_event(customer, 'CREATED', self.request.user, source='STAFF')
        for kind, value in (('EMAIL', email), ('PHONE', phone)):
            if value:
                identity.add_contact(customer, kind, value, source='STAFF', actor=self.request.user)
        duplicates = identity.duplicate_candidates(business, customer_ids=[customer.pk])
        body = self._detail(business, scope, Customer.objects.get(pk=customer.pk))
        body['possible_duplicates'] = len(duplicates)
        return Response(body, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='customers/duplicates')
    def customer_duplicates(self, request, pk=None):
        business, scope = self._customer_context(pk)
        visible = set(visible_customers(business, scope).values_list('pk', flat=True))
        pairs = [d for d in identity.duplicate_candidates(business, limit=200)
                 if d['a'] in visible and d['b'] in visible][:50]
        ids = {d['a'] for d in pairs} | {d['b'] for d in pairs}
        customers = {c.pk: c for c in Customer.objects.filter(pk__in=ids).select_related('primary_location')
                     .prefetch_related('contacts')}
        return Response({'pairs': [{'a': _summary(customers[d['a']]), 'b': _summary(customers[d['b']]),
                                    'matches': d['matches']} for d in pairs],
                         'can_merge': scope.is_manager_role})

    # ── one customer ──────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'patch'], url_path=r'customers/(?P<customer_id>[0-9]+)')
    def customer_detail(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id,
                                          include_closed=request.method == 'GET')
        if request.method == 'GET':
            if customer.status == 'MERGED' and customer.merged_into_id:
                return Response({**_summary(customer), 'merged_into': customer.merged_into_id})
            return Response(self._detail(business, scope, customer))
        data = request.data
        unknown = set(data) - {'name', 'preferred_channel', 'primary_location', 'tags', 'status'}
        if unknown:
            return _err(f'Unknown fields: {", ".join(sorted(unknown))}.')
        if customer.status not in ('ACTIVE', 'ARCHIVED'):
            return _err('This profile can no longer be changed.', 'closed', status.HTTP_409_CONFLICT)
        changes = []
        try:
            if 'name' in data:
                customer.display_name = str(data['name'] or '').strip()[:150]
                changes.append('display_name')
            if 'preferred_channel' in data:
                if data['preferred_channel'] not in dict(Customer.CHANNEL_CHOICES):
                    raise IdentityError('Unknown channel.', extra={'fields': {'preferred_channel': 'Unknown.'}})
                customer.preferred_channel = data['preferred_channel']
                changes.append('preferred_channel')
            if 'primary_location' in data:
                customer.primary_location = self._customer_location(business, scope, data['primary_location'])
                changes.append('primary_location')
            if 'tags' in data:
                customer.tags = _clean_tags(data['tags'])
                changes.append('tags')
            if 'status' in data:
                if data['status'] not in ('ACTIVE', 'ARCHIVED'):
                    raise IdentityError('status must be ACTIVE or ARCHIVED.')
                customer.status = data['status']
                changes.append('status')
        except IdentityError as e:
            return _identity_error(e)
        if changes:
            customer.save(update_fields=changes + ['updated_at'])
            identity.record_event(customer, 'UPDATED', request.user, fields=changes)
        return Response(self._detail(business, scope, customer))

    @action(detail=True, methods=['get'], url_path=r'customers/(?P<customer_id>[0-9]+)/timeline')
    def customer_timeline(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id, include_closed=True)
        return Response({'items': timeline.build(customer, scope)})

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/notes')
    def customer_notes(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        text = str(request.data.get('text') or '').strip()
        if not text or len(text) > 2000:
            return _err('Write a note of up to 2,000 characters.', fields={'text': 'Required, up to 2,000.'})
        note = CustomerNote.objects.create(business=business, customer=customer, text=text, author=request.user)
        identity.record_event(customer, 'NOTE_ADDED', request.user, note_id=note.pk)
        return Response({'id': note.id, 'text': note.text, 'by': _who(request.user), 'at': note.created_at.isoformat()},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/contacts')
    def customer_contacts(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        kind = request.data.get('kind')
        if kind not in ('EMAIL', 'PHONE'):
            return _err('kind must be EMAIL or PHONE.', fields={'kind': 'Choose email or phone.'})
        try:
            contact, created = identity.add_contact(customer, kind, str(request.data.get('value') or ''),
                                                    source='STAFF', actor=request.user)
        except IdentityError as e:
            return _identity_error(e)
        return Response(_contact_dict(contact), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['patch', 'delete'],
            url_path=r'customers/(?P<customer_id>[0-9]+)/contacts/(?P<contact_id>[0-9]+)')
    def customer_contact_detail(self, request, pk=None, customer_id=None, contact_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        contact = get_object_or_404(CustomerContact, pk=contact_id, customer=customer)
        if request.method == 'DELETE':
            if not scope.is_manager_role:
                return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
            identity.record_event(customer, 'CONTACT_REMOVED', request.user, kind=contact.kind)
            contact.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        try:
            if request.data.get('verified') is True and not contact.verified:
                identity.verify_contact(contact, request.user, request.data.get('method'))
            elif request.data.get('verified') is False and contact.verified:
                if not scope.is_manager_role:
                    return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
                contact.verified, contact.verified_at, contact.verified_by, contact.verification_method = \
                    False, None, None, ''
                contact.save(update_fields=['verified', 'verified_at', 'verified_by', 'verification_method'])
            if request.data.get('is_primary') is True:
                customer.contacts.filter(kind=contact.kind).exclude(pk=contact.pk).update(is_primary=False)
                contact.is_primary = True
                contact.save(update_fields=['is_primary'])
        except IdentityError as e:
            return _identity_error(e)
        contact.refresh_from_db()
        return Response(_contact_dict(contact))

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/memories')
    def customer_memories(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        try:
            location = self._customer_location(business, scope, request.data.get('location'))
            m = customer_memory.add(customer, request.data.get('key'), request.data.get('fact'), request.user,
                                    kind=request.data.get('kind', 'STATED'), location=location)
        except IdentityError as e:
            return _identity_error(e)
        return Response(customer_memory.as_dict(m), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'delete'],
            url_path=r'customers/(?P<customer_id>[0-9]+)/memories/(?P<memory_id>[0-9]+)')
    def customer_memory_detail(self, request, pk=None, customer_id=None, memory_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        m = get_object_or_404(_memories_in_scope(customer, scope), pk=memory_id)
        if request.method == 'DELETE':
            if not scope.is_manager_role:
                return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
            identity.record_event(customer, 'MEMORY_REMOVED', request.user, key=m.key)
            m.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        try:
            if 'status' in request.data:
                customer_memory.set_status(m, request.data['status'], request.user)
        except IdentityError as e:
            return _identity_error(e)
        return Response(customer_memory.as_dict(m))

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/consents')
    def customer_consents(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        customer = self._visible_customer(business, scope, customer_id)
        d = request.data
        try:
            privacy.record_consent(customer, d.get('channel', 'ANY'), d.get('purpose'), d.get('status'),
                                   request.user, source='STAFF', evidence=d.get('evidence', ''))
        except IdentityError as e:
            return _identity_error(e)
        return Response({'consent': privacy.consent_summary(customer),
                         'may_contact': {p: privacy.may_contact(customer, 'ANY', p) for p in ('MARKETING', 'SERVICE')}},
                        status=status.HTTP_201_CREATED)

    # ── curator actions ───────────────────────────────────────────────────

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/merge')
    def customer_merge(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        if not scope.is_manager_role:
            return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
        survivor = self._visible_customer(business, scope, customer_id)
        other_id = request.data.get('other')
        if not str(other_id or '').isdigit():
            return _err('Choose the customer to merge into this one.', fields={'other': 'Required.'})
        merged = self._visible_customer(business, scope, other_id)
        try:
            record = identity.merge(survivor, merged, request.user, reason=request.data.get('reason', ''))
        except IdentityError as e:
            return _identity_error(e)
        return Response({'merge_id': record.pk, 'customer': self._detail(business, scope,
                                                                         Customer.objects.get(pk=survivor.pk))})

    @action(detail=True, methods=['post'], url_path=r'customers/merges/(?P<merge_id>[0-9]+)/revert')
    def customer_merge_revert(self, request, pk=None, merge_id=None):
        business, scope = self._customer_context(pk)
        if not scope.is_manager_role:
            return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
        record = get_object_or_404(CustomerMerge, pk=merge_id, business=business)
        try:
            restored = identity.revert_merge(record, request.user)
        except IdentityError as e:
            return _identity_error(e)
        return Response({'restored_customer': restored.pk})

    @action(detail=True, methods=['get'], url_path=r'customers/(?P<customer_id>[0-9]+)/export')
    def customer_export(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        if not scope.is_manager_role:
            return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
        customer = self._visible_customer(business, scope, customer_id, include_closed=True)
        if customer.status == 'ERASED':
            return _err('This profile has been erased.', 'erased', status.HTTP_409_CONFLICT)
        response = Response(privacy.export(customer, request.user))
        response['Content-Disposition'] = f'attachment; filename="customer-{customer.pk}.json"'
        return response

    @action(detail=True, methods=['post'], url_path=r'customers/(?P<customer_id>[0-9]+)/erase')
    def customer_erase(self, request, pk=None, customer_id=None):
        business, scope = self._customer_context(pk)
        if not scope.is_manager_role:
            return _err(CURATOR_ONLY, 'forbidden', status.HTTP_403_FORBIDDEN)
        customer = self._visible_customer(business, scope, customer_id, include_closed=True)
        expected = customer.display_name or f'customer {customer.pk}'
        if str(request.data.get('confirm') or '').strip().lower() != expected.strip().lower():
            return _err(f'Type “{expected}” to confirm. Erasing cannot be undone.', 'confirmation_required',
                        expected=expected)
        try:
            counts = privacy.erase(customer, request.user)
        except IdentityError as e:
            return _identity_error(e)
        return Response({'erased': True, **counts})
