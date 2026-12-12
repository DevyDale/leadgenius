"""
Phase 4 API (docs/OMNICHANNEL.md §17), mixed into BusinessViewSet.

Channels and communication settings: read for every member (names and status
only), changed by owners/admins. The inbox: every member, inside their
location/department scope; AI activity in a conversation is shown to
owners/admins only (as in Phase 3).
"""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import roles
from .messaging import analytics, attachments as attachment_store, capabilities, channels as channel_service, hours, \
    inbox, outbound, registry, verification
from .messaging.inbox import FilterError
from .models import (AISettingsChange, Channel, ChannelIdentity, ChatConversation, ChatMessage, CommunicationSettings,
                     ContactVerification, ConversationEvent, ConversationNote, ConversationRead, Customer,
                     CustomerContact, Department, MessageAttachment)

MANAGERS_ONLY = 'Only the business owner or an admin can change channels and communication settings.'


def _bad(message, fields=None, code=None, http_status=status.HTTP_400_BAD_REQUEST):
    body = {'error': message}
    if fields:
        body['fields'] = fields
    if code:
        body['code'] = code
    return Response(body, status=http_status)


def _forbidden(message=MANAGERS_ONLY):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _settings_payload(row):
    return {
        'business_hours': row.business_hours if row else {}, 'after_hours_message': row.after_hours_message if row else '',
        'ai_outside_hours': row.ai_outside_hours if row else True,
        'continue_across_channels': row.continue_across_channels if row else True,
        'default_department': row.default_department_id if row else None,
        'default_assignee': row.default_assignee_id if row else None,
        'notify_new_conversations': row.notify_new_conversations if row else True,
        'updated_at': row.updated_at.isoformat() if row else None,
    }


class CommunicationActions:

    def _comm_scope(self, business):
        from .platform import access
        return access.scope_for(self.request.user, business)

    def _comm_audit(self, business, action_name, detail):
        AISettingsChange.objects.create(business=business, user=self.request.user, action=action_name, detail=detail)

    # ── channels ──────────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'post'], url_path='channels')
    def channels(self, request, pk=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        manager = scope.is_manager_role
        if request.method == 'POST':
            if not manager:
                return _forbidden()
            try:
                channel = channel_service.create(business, request.user, request.data)
            except channel_service.ChannelError as exc:
                return _bad(exc.message, exc.fields, http_status=exc.status)
            self._comm_audit(business, 'CHANNEL_CONNECTED', {'channel_id': channel.pk, 'provider': channel.provider,
                                                             'status': channel.status,
                                                             'secrets_stored': channel.credential_keys})
            return Response(channel_service.serialize(channel, True, request), status=status.HTTP_201_CREATED)
        rows = (Channel.objects.filter(business=business).select_related('business_location', 'department', 'default_assignee')
                .order_by('status', 'channel_type', 'name'))
        return Response({
            'website': channel_service.website_channel(business),
            'channels': [channel_service.serialize(c, manager, request) for c in rows],
            'providers': [a.describe() for a in registry.all_adapters()] if manager else [],
            'can_manage': manager,
            'communication': capabilities.business_summary(business),
        })

    # Communication capabilities (docs/COMMUNICATION_CAPABILITIES.md): the one
    # resolver the AI uses, shown to staff so the web and Flutter apps never
    # work out channel availability themselves.
    @action(detail=True, methods=['get'], url_path='communication-capabilities')
    def communication_capabilities(self, request, pk=None):
        return Response(capabilities.business_summary(self.get_object()))

    @action(detail=True, methods=['get'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/contact-options')
    def inbox_contact_options(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        conversation = self._conversation(business, self._comm_scope(business), conversation_id)
        return Response(capabilities.resolve(business, conversation=conversation).as_dict())

    @action(detail=True, methods=['get', 'patch', 'delete'], url_path=r'channels/(?P<channel_id>[0-9]+)')
    def channel_detail(self, request, pk=None, channel_id=None):
        business = self.get_object()
        manager = self._comm_scope(business).is_manager_role
        channel = get_object_or_404(Channel, pk=channel_id, business=business)
        if request.method == 'GET':
            return Response(channel_service.serialize(channel, manager, request))
        if not manager:
            return _forbidden()
        if request.method == 'DELETE':
            channel_service.disconnect(channel)
            self._comm_audit(business, 'CHANNEL_DISCONNECTED', {'channel_id': channel.pk, 'provider': channel.provider})
            return Response(channel_service.serialize(channel, True, request))
        before = {'name': channel.name, 'ai_enabled': channel.ai_enabled, 'location': channel.business_location_id,
                  'department': channel.department_id, 'default_assignee': channel.default_assignee_id,
                  'config': dict(channel.config or {})}
        try:
            channel = channel_service.update(channel, request.data)
        except channel_service.ChannelError as exc:
            return _bad(exc.message, exc.fields, http_status=exc.status)
        self._comm_audit(business, 'CHANNEL_UPDATED', {
            'channel_id': channel.pk, 'before': before,
            'after': {'name': channel.name, 'ai_enabled': channel.ai_enabled, 'location': channel.business_location_id,
                      'department': channel.department_id, 'default_assignee': channel.default_assignee_id,
                      'config': dict(channel.config or {})},
            'secrets_updated': sorted((request.data.get('secrets') or {}).keys()) if isinstance(request.data.get('secrets'), dict) else []})
        return Response(channel_service.serialize(channel, True, request))

    @action(detail=True, methods=['post'], url_path=r'channels/(?P<channel_id>[0-9]+)/test')
    def channel_test(self, request, pk=None, channel_id=None):
        business = self.get_object()
        if not self._comm_scope(business).is_manager_role:
            return _forbidden()
        channel = get_object_or_404(Channel.objects.exclude(status='DISABLED'), pk=channel_id, business=business)
        channel_service.run_test(channel)
        return Response(channel_service.serialize(channel, True, request))

    @action(detail=True, methods=['get', 'put'], url_path='communication-settings')
    def communication_settings(self, request, pk=None):
        business = self.get_object()
        row = CommunicationSettings.objects.filter(business=business).first()
        if request.method == 'GET':
            return Response(_settings_payload(row))
        if not self._comm_scope(business).is_manager_role:
            return _forbidden()
        data, errors = request.data, {}
        before = _settings_payload(row)
        row = row or CommunicationSettings(business=business)
        if 'business_hours' in data:
            try:
                row.business_hours = hours.validate(data.get('business_hours'))
            except ValueError as exc:
                errors['business_hours'] = str(exc)
        if 'after_hours_message' in data:
            text = str(data.get('after_hours_message') or '').strip()
            if len(text) > 500:
                errors['after_hours_message'] = 'At most 500 characters.'
            row.after_hours_message = text[:500]
        for key in ('ai_outside_hours', 'continue_across_channels', 'notify_new_conversations'):
            if key in data:
                setattr(row, key, bool(data.get(key)))
        if 'default_department' in data:
            did = data.get('default_department')
            row.default_department = Department.objects.filter(business=business, pk=did).first() if did else None
            if did and row.default_department is None:
                errors['default_department'] = 'Choose one of this business\'s departments.'
        if 'default_assignee' in data:
            uid = data.get('default_assignee')
            user = get_user_model().objects.filter(pk=uid).first() if uid else None
            if uid and (user is None or roles.business_role(user, business) is None):
                errors['default_assignee'] = 'Choose a member of this business.'
            row.default_assignee = user
        if errors:
            return _bad('Please check the highlighted fields.', errors)
        row.updated_by = request.user
        row.save()
        after = _settings_payload(row)
        self._comm_audit(business, 'COMMUNICATION_UPDATED', {'before': before, 'after': after})
        return Response(after)

    # ── inbox ─────────────────────────────────────────────────────────────

    def _conversation(self, business, scope, conversation_id, lock=False):
        qs = ChatConversation.objects.filter(scope.records_q(), business=business)
        if lock:
            qs = qs.select_for_update()
        return get_object_or_404(qs.select_related('channel', 'customer', 'assigned_to', 'handled_by',
                                                   'business_location', 'department') if not lock else qs,
                                 pk=conversation_id)

    @action(detail=True, methods=['get'], url_path='inbox')
    def inbox(self, request, pk=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        try:
            qs = inbox.queryset(business, scope, request.user, request.query_params)
        except FilterError as exc:
            return _bad(str(exc))
        items, next_offset = inbox.page(qs, request.query_params)
        counts = ChatConversation.objects.filter(scope.records_q(), business=business).exclude(status='CLOSED')
        return Response({
            'results': items, 'next_offset': next_offset,
            'channels': sorted(set(counts.values_list('channel_type', flat=True))),
            'waiting': counts.filter(status='ESCALATED', handled_by__isnull=True).count(),
            'mine': counts.filter(assigned_to=request.user).count(),
        })

    @action(detail=True, methods=['get', 'patch'], url_path=r'inbox/(?P<conversation_id>[0-9]+)')
    def inbox_conversation(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        if request.method == 'GET':
            conversation = self._conversation(business, scope, conversation_id)
            if request.query_params.get('mark_read') in ('1', 'true'):
                self._mark_read(conversation)
            return Response(inbox.detail(conversation, scope, request.user))
        errors = {}
        with transaction.atomic():
            conversation = self._conversation(business, scope, conversation_id, lock=True)
            data = request.data
            if 'priority' in data:
                value = str(data.get('priority') or '').upper()
                if value not in inbox.PRIORITIES:
                    errors['priority'] = 'Choose low, normal, high or urgent.'
                elif value != conversation.priority:
                    ConversationEvent.objects.create(business=business, conversation=conversation, kind='PRIORITY',
                                                     actor=request.user, detail={'from': conversation.priority, 'to': value})
                    conversation.priority = value
            if 'status' in data:
                value = str(data.get('status') or '').upper()
                if value not in inbox.STATUSES:
                    errors['status'] = 'Choose active, escalated or closed.'
                elif value != conversation.status:
                    if value == 'ACTIVE' and conversation.handled_by_id:
                        errors['status'] = 'Hand the conversation back to the AI to make it active.'
                    else:
                        ConversationEvent.objects.create(business=business, conversation=conversation, kind='STATUS',
                                                         actor=request.user, detail={'from': conversation.status, 'to': value})
                        conversation.status = value
            if 'assigned_to' in data:
                uid = data.get('assigned_to')
                user = get_user_model().objects.filter(pk=uid).first() if uid else None
                if uid and (user is None or not self._can_handle(business, user, conversation)):
                    errors['assigned_to'] = 'Choose a team member who can see this conversation.'
                elif (user.pk if user else None) != conversation.assigned_to_id:
                    ConversationEvent.objects.create(business=business, conversation=conversation,
                                                     kind='ASSIGNED' if user else 'UNASSIGNED', actor=request.user,
                                                     assigned_to=user, detail={'from': conversation.assigned_to_id})
                    conversation.assigned_to = user
            if errors:
                transaction.set_rollback(True)
                return _bad('Please check the highlighted fields.', errors)
            conversation.save()
        conversation = self._conversation(business, scope, conversation_id)
        return Response(inbox.detail(conversation, scope, request.user))

    def _can_handle(self, business, user, conversation):
        from .platform import access
        if roles.business_role(user, business) is None:
            return False
        return access.scope_for(user, business).can_see(conversation)

    def _mark_read(self, conversation):
        ConversationRead.objects.update_or_create(user=self.request.user, conversation=conversation,
                                                  defaults={'read_at': timezone.now()})

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/read')
    def inbox_read(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        conversation = self._conversation(business, self._comm_scope(business), conversation_id)
        self._mark_read(conversation)
        return Response({'read': True})

    @action(detail=True, methods=['get'], url_path='inbox/assignees')
    def inbox_assignees(self, request, pk=None):
        from accounts.models import TenantMembership
        business = self.get_object()
        users = [business.tenant.owner] if business.tenant.owner_id else []
        users += [m.user for m in TenantMembership.objects.filter(tenant=business.tenant, is_active=True).select_related('user')
                  if m.user_id != business.tenant.owner_id]
        return Response([{'id': u.pk, 'name': u.get_full_name() or u.username, 'role': roles.business_role(u, business)}
                         for u in users if u is not None])

    def _take_over(self, business, conversation, user):
        """Mark a person as handling the conversation; queued AI replies are not sent."""
        if conversation.handled_by_id == user.pk and conversation.status == 'ESCALATED':
            return False
        conversation.handled_by, conversation.status, conversation.taken_over_at = user, 'ESCALATED', timezone.now()
        if conversation.assigned_to_id is None:
            conversation.assigned_to = user
        conversation.save(update_fields=['handled_by', 'status', 'taken_over_at', 'assigned_to', 'updated_at'])
        ConversationEvent.objects.create(business=business, conversation=conversation, kind='TAKEN_OVER', actor=user,
                                         assigned_to=user)
        ChatMessage.objects.filter(conversation=conversation, role='ASSISTANT', delivery_status='QUEUED').update(
            delivery_status='CANCELLED', delivery_error='A team member took over before it was sent.',
            status_updated_at=timezone.now())
        return True

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/takeover')
    def inbox_takeover(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        with transaction.atomic():
            conversation = self._conversation(business, scope, conversation_id, lock=True)
            if conversation.handled_by_id and conversation.handled_by_id != request.user.pk and not scope.is_manager_role:
                return _bad('Someone else is handling this conversation.', code='taken', http_status=status.HTTP_409_CONFLICT)
            self._take_over(business, conversation, request.user)
        return Response(inbox.detail(self._conversation(business, scope, conversation_id), scope, request.user))

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/release')
    def inbox_release(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        with transaction.atomic():
            conversation = self._conversation(business, scope, conversation_id, lock=True)
            if conversation.handled_by_id not in (None, request.user.pk) and not scope.is_manager_role:
                return _forbidden('Only the person handling it, or an owner or admin, can hand it back.')
            if conversation.status == 'CLOSED':
                return _bad('This conversation is closed.')
            previous = conversation.handled_by_id
            conversation.handled_by, conversation.status, conversation.taken_over_at = None, 'ACTIVE', None
            conversation.save(update_fields=['handled_by', 'status', 'taken_over_at', 'updated_at'])
            ConversationEvent.objects.create(business=business, conversation=conversation, kind='RELEASED',
                                             actor=request.user, detail={'from': previous})
        return Response(inbox.detail(self._conversation(business, scope, conversation_id), scope, request.user))

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/notes')
    def inbox_notes(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        conversation = self._conversation(business, self._comm_scope(business), conversation_id)
        text = request.data.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            return _bad('Write a note of up to 2000 characters.')
        note = ConversationNote.objects.create(business=business, conversation=conversation, author=request.user,
                                               text=text.strip())
        return Response({'id': note.pk, 'text': note.text, 'created_at': note.created_at.isoformat(),
                         'author': {'id': request.user.pk, 'name': request.user.get_full_name() or request.user.username}},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/reply')
    def inbox_reply(self, request, pk=None, conversation_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        result = self.staff_reply(business, scope, conversation_id, request)
        if isinstance(result, Response):
            return result
        return Response(inbox.message_dict(result, {}), status=status.HTTP_201_CREATED)

    def staff_reply(self, business, scope, conversation_id, request):
        """A team member's reply, on whatever channel the conversation is on.
        Returns the ChatMessage, or an error Response. Replying takes the
        conversation over (unchanged from before Phase 4)."""
        text = request.data.get('message')
        template = request.data.get('template')
        files = request.FILES.getlist('attachments') if hasattr(request, 'FILES') else []
        if template is not None:
            if not isinstance(template, dict) or not isinstance(template.get('name'), str):
                return _bad('A template needs a name.')
            params = template.get('parameters') or []
            if not isinstance(params, list) or len(params) > 10:
                return _bad('A template takes up to 10 parameters.')
            text = f'[Template: {template["name"]}] ' + ' | '.join(str(p)[:200] for p in params)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            return _bad('message is required.')
        checked = []
        for f in files[:5]:
            content = f.read(attachment_store.settings.CHANNEL_MAX_ATTACHMENT_BYTES + 1)
            content_type, reason = attachment_store.check(content, f.content_type)
            if reason:
                return _bad(f'{f.name}: {reason}', code='attachment_rejected')
            checked.append((f.name, content_type, content))
        with transaction.atomic():
            conversation = self._conversation(business, scope, conversation_id, lock=True)
            if conversation.channel_type == 'WEBSITE':
                if checked or template:
                    return _bad('The website chat cannot carry files or templates.')
                message = conversation.messages.create(role='STAFF', text=text, sent_by=request.user)
                self._take_over(business, conversation, request.user)
                if conversation.origin == 'CUSTOMER_PAGE':
                    # Phase 5: the reply is in their customer portal; tell them.
                    from .experience import notifications as customer_notifications
                    customer_notifications.staff_reply(conversation)
            else:
                if checked:
                    channel, _ = outbound.policy.reply_target(conversation)
                    adapter = registry.get(channel.provider) if channel else None
                    if not (adapter and adapter.capabilities.get('attachments_out')):
                        return _bad('Files cannot be sent on this channel.', code='attachments_not_supported')
                self._take_over(business, conversation, request.user)
                try:
                    message = outbound.queue(conversation, text.strip(), role='STAFF', user=request.user,
                                             template=template if template else None)
                except outbound.SendRefused as refused:
                    transaction.set_rollback(True)
                    return _bad(refused.decision.message, code=refused.decision.code,
                                http_status=status.HTTP_409_CONFLICT)
                for name, content_type, content in checked:
                    attachment_store.store(message, name, content_type, content)
            if request.data.get('resolve') not in (None, False, '', 0, '0', 'false', 'False'):
                conversation.status = 'CLOSED'
                ConversationEvent.objects.create(business=business, conversation=conversation, kind='STATUS',
                                                 actor=request.user, detail={'to': 'CLOSED'})
            conversation.last_message_at = timezone.now()
            conversation.save(update_fields=['status', 'last_message_at', 'updated_at'])
            self._mark_read(conversation)
        return message

    @action(detail=True, methods=['get'], url_path=r'inbox/attachments/(?P<attachment_id>[0-9]+)')
    def inbox_attachment(self, request, pk=None, attachment_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        row = get_object_or_404(MessageAttachment.objects.select_related('message__conversation'), pk=attachment_id,
                                business=business, status='STORED')
        if not scope.can_see(row.message.conversation):
            return Response({'error': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        handle = attachment_store.open_stored(row.file)
        if handle is None:
            return Response({'error': 'This file is no longer available.'}, status=status.HTTP_404_NOT_FOUND)
        response = FileResponse(handle, as_attachment=True, filename=row.filename,
                                content_type=row.content_type or 'application/octet-stream')
        response['X-Content-Type-Options'] = 'nosniff'
        response['Content-Security-Policy'] = "default-src 'none'; sandbox"
        response['Cache-Control'] = 'private, no-store'
        return response

    @action(detail=True, methods=['post'], url_path=r'inbox/messages/(?P<message_id>[0-9]+)/retry')
    def inbox_retry(self, request, pk=None, message_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        message = get_object_or_404(ChatMessage.objects.select_related('conversation').filter(
            conversation__business=business).exclude(role='VISITOR'), pk=message_id)
        if not scope.can_see(message.conversation):
            return Response({'error': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        if message.role == 'ASSISTANT' and not scope.is_manager_role:
            return _forbidden('Only an owner or admin can resend an AI reply.')
        if not outbound.retry_unknown(message, request.user):
            return _bad('Only a failed message, or one whose delivery is unknown, can be sent again.')
        return Response({'queued': True})

    @action(detail=True, methods=['post'], url_path=r'inbox/(?P<conversation_id>[0-9]+)/link-customer')
    def inbox_link_customer(self, request, pk=None, conversation_id=None):
        """Owner/admin: this channel sender is that existing customer (a staff
        decision, recorded on the customer's history). Never automatic."""
        from .messaging import identity as channel_identity
        business = self.get_object()
        scope = self._comm_scope(business)
        if not scope.is_manager_role:
            return _forbidden('Only an owner or admin can link a conversation to another customer.')
        with transaction.atomic():
            conversation = self._conversation(business, scope, conversation_id, lock=True)
            customer = Customer.objects.filter(business=business, pk=request.data.get('customer_id'),
                                               status__in=('ACTIVE', 'ARCHIVED')).first()
            if customer is None:
                return _bad('Choose an active customer of this business.')
            if conversation.channel_type == 'WEBSITE' or not conversation.contact_address:
                return _bad('Website chats are linked through the customer\'s profile (Phase 1).')
            ident = ChannelIdentity.objects.filter(business=business, channel_type=conversation.channel_type,
                                                   address=conversation.contact_address).first()
            if ident is not None:
                channel_identity.link(ident, customer, request.user)
            previous = conversation.customer_id
            conversation.customer = customer
            conversation.save(update_fields=['customer', 'updated_at'])
            ConversationEvent.objects.create(business=business, conversation=conversation, kind='IDENTITY',
                                             actor=request.user, detail={'from_customer': previous, 'to_customer': customer.pk})
        return Response(inbox.detail(self._conversation(business, scope, conversation_id), scope, request.user))

    # ── analytics ─────────────────────────────────────────────────────────

    @action(detail=True, methods=['get'], url_path='communication/analytics')
    def communication_analytics(self, request, pk=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        try:
            f = analytics.parse(business, request.query_params)
        except FilterError as exc:
            return _bad(str(exc))
        return Response(analytics.summary(business, scope, f))

    # ── contact verification ─────────────────────────────────────────────

    def _contact(self, business, scope, customer_id, contact_id):
        from .customers import access as customer_access
        customer = get_object_or_404(customer_access.visible_customers(business, scope), pk=customer_id)
        return get_object_or_404(CustomerContact, pk=contact_id, customer=customer)

    @action(detail=True, methods=['get', 'post'],
            url_path=r'customers/(?P<customer_id>[0-9]+)/contacts/(?P<contact_id>[0-9]+)/verification')
    def contact_verification(self, request, pk=None, customer_id=None, contact_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        contact = self._contact(business, scope, customer_id, contact_id)
        if request.method == 'GET':
            rows = ContactVerification.objects.filter(contact=contact)[:10]
            return Response([{'id': v.pk, 'status': v.status, 'channel_type': v.channel_type, 'attempts': v.attempts,
                              'expires_at': v.expires_at.isoformat(), 'created_at': v.created_at.isoformat(),
                              'verified_at': v.verified_at.isoformat() if v.verified_at else None,
                              'verified_via': v.verified_via, 'send_error': v.send_error} for v in rows])
        try:
            v = verification.start(contact, request.user, request)
        except verification.VerificationError as exc:
            return _bad(exc.message, code=exc.code, http_status=exc.status)
        return Response({'id': v.pk, 'status': v.status, 'channel_type': v.channel_type,
                         'expires_at': v.expires_at.isoformat()}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'],
            url_path=r'customers/(?P<customer_id>[0-9]+)/contacts/(?P<contact_id>[0-9]+)/verification/(?P<verification_id>[0-9]+)/confirm')
    def contact_verification_confirm(self, request, pk=None, customer_id=None, contact_id=None, verification_id=None):
        business = self.get_object()
        scope = self._comm_scope(business)
        contact = self._contact(business, scope, customer_id, contact_id)
        try:
            v = verification.confirm_code(verification_id, contact, request.data.get('code'), request.user)
        except verification.VerificationError as exc:
            return _bad(exc.message, code=exc.code, http_status=exc.status)
        return Response({'id': v.pk, 'status': v.status, 'verified_at': v.verified_at.isoformat()})
