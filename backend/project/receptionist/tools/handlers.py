"""
The initial tool catalogue. Every handler works through the existing
models and helpers (CapturedLead, ChatConversation, chatbot's
recommend_next_action, the push notification tasks) and runs inside the
engine's transaction with a trusted ExecutionContext.

A handler returns a dict:
    {'summary': one sentence for people and the model, 'data': {...}, 'lead': CapturedLead | None}
or raises ToolFailure(code, message) - never a pretend success.

Scope rules enforced here as well as in the engine:
* the customer-facing receptionist only ever touches the lead and
  conversation of the chat it is answering (a lead_id argument naming
  anything else is refused);
* team members are resolved server-side to active members of this
  business's tenant;
* nothing here deletes data, moves money or messages a customer.
"""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ..messaging import capabilities as caps
from ..models import URGENCY_RANK, CapturedLead, ChatConversation, LeadNote
from .registry import ToolSpec, register


class ToolFailure(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


LEAD_ID = {'type': 'integer', 'description': 'Lead id. Only for team members; the receptionist always uses the lead of the current chat.', 'min': 1, 'max': 2**31}
CONTACT_FIELDS = {
    'name': {'type': 'string', 'max_length': 150, 'description': 'Customer name, exactly as they gave it.'},
    'email': {'type': 'string', 'max_length': 254, 'format': 'email', 'description': 'Customer email address they gave.'},
    'phone': {'type': 'string', 'max_length': 30, 'format': 'phone', 'description': 'Customer phone number they gave.'},
    'interest': {'type': 'string', 'max_length': 200, 'description': 'Short label for what they want.'},
    'location': {'type': 'string', 'max_length': 150, 'description': 'Place they mentioned, if any.'},
    'preferred_contact_method': {'type': 'string', 'enum': ['EMAIL', 'PHONE', 'EITHER'],
                                 'description': 'How they want to be contacted (a preference only: it does not mean '
                                                'the team can call them).'},
    'preferred_time': {'type': 'string', 'max_length': 150, 'description': 'When they want to be contacted.'},
}


def _team_member(context, text):
    """An active member of this business's tenant matching a username,
    email or full name - exactly one, or a failure."""
    User = get_user_model()
    tenant = context.tenant
    ids = set(tenant.memberships.filter(is_active=True).values_list('user_id', flat=True)) | {tenant.owner_id}
    needle = text.strip().lower()
    matches = [u for u in User.objects.filter(pk__in=ids, is_active=True)
               if needle in {u.username.lower(), (u.email or '').lower(), u.get_full_name().strip().lower()}]
    if not matches:
        raise ToolFailure('unknown_team_member', 'No active team member matches that name.')
    if len(matches) > 1:
        raise ToolFailure('ambiguous_team_member', 'More than one team member matches; use their username or email.')
    return matches[0]


def _person(user):
    return (user.get_full_name() or user.username).strip() if user else ''


def _lead(context, args, create=False):
    """The lead this call may act on, locked for update."""
    lead_id = args.get('lead_id')
    if context.conversation is not None:
        if create:
            lead, _ = CapturedLead.objects.get_or_create(
                conversation=context.conversation, defaults={'business': context.business})
        else:
            lead = CapturedLead.objects.filter(conversation=context.conversation).first()
            if lead is None:
                raise ToolFailure('no_lead', 'No lead has been captured for this conversation yet.')
        if lead_id is not None and lead_id != lead.pk:
            raise ToolFailure('out_of_scope', 'Only the lead of the current conversation can be used here.')
        lead = CapturedLead.objects.select_for_update().get(pk=lead.pk)
    else:
        if context.role == 'RECEPTIONIST' or lead_id is None:
            raise ToolFailure('no_lead', 'A lead is required.')
        lead = CapturedLead.objects.select_for_update().filter(context.scope.records_q(), pk=lead_id,
                                                               business=context.business).first()
        if lead is None:
            raise ToolFailure('not_found', 'That lead does not exist in this business.')
    context._lead_cache['lead'] = lead
    return lead


def _only_what_the_customer_gave(context, args):
    """For the customer-facing AI: an email or phone number is saved only if
    the customer actually typed it in this conversation. Seen live: the model
    filled the lead's email with the business's own address from its
    reference passages. Returns (args, dropped field names)."""
    if context.role != 'RECEPTIONIST' or context.conversation is None:
        return args, []
    wanted = [f for f in ('email', 'phone') if args.get(f)]
    if not wanted:
        return args, []
    said = list(context.conversation.messages.filter(role='VISITOR').values_list('text', flat=True))
    said.append(getattr(context, 'customer_text', '') or '')
    said_lower = ' '.join(said).lower()
    said_digits = [re.sub(r'\D', '', t) for t in said]
    lead = CapturedLead.objects.filter(conversation=context.conversation).only('email', 'phone').first()
    dropped = []
    for f in wanted:
        value = str(args[f]).strip()
        saved = (getattr(lead, f, '') or '').strip()
        if saved and (saved.lower() == value.lower() or
                      (f == 'phone' and re.sub(r'\D', '', saved)[-9:] == re.sub(r'\D', '', value)[-9:])):
            continue   # already on the lead: nothing new is being saved
        if f == 'email':
            ok = value.lower() in said_lower
        else:
            digits = re.sub(r'\D', '', value)
            tail = digits[-9:]
            ok = len(digits) >= 7 and any(tail in d for d in said_digits)
        if not ok:
            dropped.append(f)
    if dropped:
        args = {k: v for k, v in args.items() if k not in dropped}
    return args, dropped


def _dropped_note(dropped):
    if not dropped:
        return ''
    return (f" Not saved: {' and '.join(dropped)} - the customer has not typed that in this chat. Only save details "
            f"the customer gives you; never the business's own contact details.")


def _refresh_next_step(lead, changed):
    from ..chatbot import recommend_next_action
    recommended = recommend_next_action(lead.urgency, bool(lead.phone), bool(lead.email))
    if recommended != lead.recommended_action and lead.action_intent != 'REQUEST_APPOINTMENT':
        lead.recommended_action = recommended
        changed.append('recommended_action')


def _lead_data(lead, context):
    data = {'lead_id': lead.pk, 'name': lead.name, 'email': lead.email, 'phone': lead.phone,
            'interest': lead.interest, 'preferred_time': lead.preferred_time, 'status': lead.status}
    if context.role == 'STAFF':
        data.update(assigned_to=_person(lead.assigned_to), follow_up_at=lead.follow_up_at.isoformat() if lead.follow_up_at else None,
                    recommended_action=lead.recommended_action, urgency=lead.urgency)
    return data


# ── Leads ─────────────────────────────────────────────────────────────────

def create_lead(context, args):
    args, dropped = _only_what_the_customer_gave(context, args)
    lead = _lead(context, args, create=True)
    changed = [f for f in CONTACT_FIELDS if f in args and not getattr(lead, f)]
    for f in changed:
        setattr(lead, f, args[f])
    skipped = [f for f in CONTACT_FIELDS if f in args and f not in changed and getattr(lead, f) != args[f]]
    _refresh_next_step(lead, changed)
    if changed:
        lead.save(update_fields=changed + ['updated_at'])
    summary = 'Saved the customer’s details.' if changed else 'The customer’s details were already saved.'
    if skipped:
        summary += ' Some details differ from what was saved earlier; use update_lead to change them.'
    summary += _dropped_note(dropped)
    return {'summary': summary, 'data': {**_lead_data(lead, context), 'saved_fields': changed}, 'lead': lead}


def get_lead(context, args):
    lead = _lead(context, args)
    return {'summary': 'Lead found.', 'data': _lead_data(lead, context), 'lead': lead}


def update_lead(context, args):
    args, dropped = _only_what_the_customer_gave(context, args)
    lead = _lead(context, args)
    fields = [f for f in CONTACT_FIELDS if f in args]
    if not fields:
        raise ToolFailure('nothing_to_update', 'Give at least one detail to change.' + _dropped_note(dropped))
    changed = [f for f in fields if getattr(lead, f) != args[f]]
    for f in changed:
        setattr(lead, f, args[f])
    _refresh_next_step(lead, changed)
    if changed:
        lead.save(update_fields=changed + ['updated_at'])
    return {'summary': ('Updated the customer’s details.' if changed else 'No change was needed.') + _dropped_note(dropped),
            'data': {**_lead_data(lead, context), 'changed_fields': changed}, 'lead': lead}


def update_lead_status(context, args):
    lead = _lead(context, args)
    if lead.status == args['status']:
        return {'summary': f'The lead is already {lead.get_status_display()}.', 'data': _lead_data(lead, context), 'lead': lead}
    previous = lead.status
    lead.status = args['status']
    lead.save(update_fields=['status', 'updated_at'])
    if args.get('reason'):
        LeadNote.objects.create(business=context.business, lead=lead, author=context.user,
                                text=f"Status {previous} → {lead.status}: {args['reason']}")
    return {'summary': f'Moved the lead to {lead.get_status_display()}.',
            'data': {**_lead_data(lead, context), 'previous_status': previous}, 'lead': lead}


def assign_lead(context, args):
    lead = _lead(context, args)
    member = _team_member(context, args['team_member'])
    if lead.assigned_to_id == member.pk:
        return {'summary': f'The lead is already assigned to {_person(member)}.', 'data': _lead_data(lead, context), 'lead': lead}
    lead.assigned_to = member
    lead.save(update_fields=['assigned_to', 'updated_at'])
    return {'summary': f'Assigned the lead to {_person(member)}.',
            'data': {'lead_id': lead.pk, 'assigned_to': _person(member)}, 'lead': lead}


def add_lead_note(context, args):
    lead = _lead(context, args, create=context.conversation is not None)
    note = LeadNote.objects.create(business=context.business, lead=lead, text=args['text'], author=context.user,
                                   execution_id=context._lead_cache.get('execution_id'))
    return {'summary': 'Added an internal note to the lead.', 'data': {'lead_id': lead.pk, 'note_id': note.pk}, 'lead': lead}


# ── Conversations ────────────────────────────────────────────────────────

def _conversation(context, args):
    if context.conversation is not None:
        if args.get('conversation_id') not in (None, context.conversation.pk):
            raise ToolFailure('out_of_scope', 'Only the current conversation can be used here.')
        return ChatConversation.objects.select_for_update().get(pk=context.conversation.pk)
    if context.role == 'RECEPTIONIST' or args.get('conversation_id') is None:
        raise ToolFailure('no_conversation', 'A conversation is required.')
    conversation = ChatConversation.objects.select_for_update().filter(
        context.scope.records_q(), pk=args['conversation_id'], business=context.business).first()
    if conversation is None:
        raise ToolFailure('not_found', 'That conversation does not exist in this business.')
    return conversation


def get_interaction_history(context, args):
    conversation = _conversation(context, args)
    limit = args.get('limit', 20)
    messages = list(conversation.messages.order_by('-id')[:limit])
    return {'summary': f'{len(messages)} messages.', 'data': {
        'conversation_id': conversation.pk, 'status': conversation.status,
        'messages': [{'role': m.role, 'text': m.text[:1000], 'at': m.created_at.isoformat()} for m in reversed(messages)],
    }, 'lead': None}


def _escalate(context, args, urgency):
    from .. import tasks
    conversation = _conversation(context, args)
    lead, _ = CapturedLead.objects.get_or_create(conversation=conversation, defaults={'business': context.business,
                                                                                       'urgency': urgency})
    lead = CapturedLead.objects.select_for_update().get(pk=lead.pk)
    if URGENCY_RANK[urgency] > URGENCY_RANK[lead.urgency]:
        lead.urgency = urgency
        lead.save(update_fields=['urgency', 'updated_at'])
    already = conversation.status == 'ESCALATED'
    if conversation.status != 'ESCALATED':
        conversation.status = 'ESCALATED'
        conversation.save(update_fields=['status', 'updated_at'])
    reason = args.get('reason', '')
    if reason:
        LeadNote.objects.create(business=context.business, lead=lead, author=context.user,
                                text=f'Handed to the team: {reason}')
    transaction.on_commit(lambda: tasks.enqueue(
        tasks.send_priority_push_notification, context.business.pk, conversation.pk, urgency,
        reason or 'The AI receptionist handed this conversation to your team.'))
    return conversation, lead, already


def request_human_handoff(context, args):
    conversation, lead, already = _escalate(context, args, 'HIGH')
    return {'summary': 'A team member will take over this conversation.' if not already
            else 'This conversation is already with the team.',
            'data': {'conversation_id': conversation.pk, 'status': 'ESCALATED'}, 'lead': lead}


def escalate_conversation(context, args):
    conversation, lead, _ = _escalate(context, args, args.get('urgency', 'CRITICAL'))
    return {'summary': 'The team has been alerted urgently.',
            'data': {'conversation_id': conversation.pk, 'status': 'ESCALATED', 'urgency': lead.urgency}, 'lead': lead}


# ── Follow-up tasks ──────────────────────────────────────────────────────

def create_follow_up_task(context, args):
    lead = _lead(context, args, create=context.conversation is not None)
    now = timezone.now()
    if 'due_at' in args:
        due = parse_datetime(args['due_at'])
        if timezone.is_naive(due):
            due = timezone.make_aware(due)
    else:
        due = now + timedelta(hours=args.get('due_in_hours', 24))
    if due < now - timedelta(minutes=5):
        raise ToolFailure('in_the_past', 'The follow-up time is in the past.')
    from ..models import Deal, FollowUp
    deal = None
    if args.get('deal_id'):
        if context.role != 'STAFF':
            raise ToolFailure('not_permitted', 'Only a team member can link a follow-up to a deal.')
        deal = Deal.objects.filter(context.scope.records_q(), business=context.business, pk=args['deal_id']).first()
        if deal is None or not (deal.lead_id == lead.pk or (lead.customer_id and deal.customer_id == lead.customer_id)):
            raise ToolFailure('not_found', 'That deal does not exist for this lead, or you cannot see it.')
    channel, channel_note = _follow_up_channel(context, lead, args.get('channel'))
    # Phase 3 (gap G2): asking twice must not create the same task twice.
    title = ' '.join(args['task'].split())[:200]
    existing = (FollowUp.objects.filter(lead=lead, status='OPEN', title__iexact=title).order_by('due_at').first())
    if existing is not None:
        return {'summary': f'That follow-up already exists (due {existing.due_at:%Y-%m-%d %H:%M}); nothing added.',
                'data': {'lead_id': lead.pk, 'follow_up_id': existing.pk, 'follow_up_at': existing.due_at.isoformat(),
                         'task': existing.title, 'already_existed': True}, 'lead': lead}
    lead.recommended_action = title
    fields = ['recommended_action']
    if args.get('assign_to'):
        lead.assigned_to = _team_member(context, args['assign_to'])
        fields.append('assigned_to')
    lead.save(update_fields=fields + ['updated_at'])
    # Phase 2: a real FollowUp record (the one task system); it keeps
    # lead.follow_up_at in step for older screens.
    from ..crm import followups
    follow_up = FollowUp.objects.create(
        business=context.business, lead=lead, customer_id=lead.customer_id, deal=deal or lead.deals.first(),
        title=lead.recommended_action, kind=caps.FOLLOW_UP_KIND.get(channel, 'TASK'), due_at=due,
        assigned_to_id=lead.assigned_to_id,
        business_location_id=lead.business_location_id, department_id=lead.department_id,
        created_by=context.user, source='AI')
    followups.sync_lead_mirror(lead.pk)
    lead.refresh_from_db(fields=['follow_up_at'])
    # A follow-up is a task for a person: nothing has been sent to the customer.
    return {'summary': f'Follow-up added for the team: {lead.recommended_action}. Nothing has been sent to the '
                       f'customer.{channel_note}', 'data': {
        'lead_id': lead.pk, 'follow_up_id': follow_up.pk, 'follow_up_at': due.isoformat(),
        'task': lead.recommended_action, 'assigned_to': _person(lead.assigned_to), 'channel': channel or '',
        'customer_contacted': False}, 'lead': lead}


def _follow_up_channel(context, lead, channel):
    """(channel, note) for a follow-up task (docs/COMMUNICATION_CAPABILITIES.md).

    Customer-facing AI: the channel must be one the team can really use for
    this customer, so the reply cannot promise a call, or an email to someone
    who gave only a phone number. Staff: any channel is a reminder for a
    person, with a note when LeadGenius itself cannot send it."""
    if not channel:
        return '', ''
    if context.role == 'STAFF':
        if channel == caps.PHONE_CALL:
            return channel, ' LeadGenius cannot place calls: someone has to call from their own phone.'
        if not caps.resolve(context.business, lead=lead, conversation=context.conversation).can_use(channel):
            return channel, f' {caps.LABELS[channel].capitalize()} is not available for this customer in LeadGenius.'
        return channel, ''
    options = caps.resolve(context.business, lead=lead, conversation=context.conversation)
    if options.can_use(channel):
        return channel, ''
    usable = [caps.LABELS[c] for c in options.follow_up_channels]
    why = caps.PHONE_CALL_NOTE if channel == caps.PHONE_CALL else (
        f'{caps.LABELS[channel].capitalize()} is not available: '
        f'{caps.REASONS.get(options.options[channel].reason, "not available")}.')
    raise ToolFailure('channel_unavailable', why + (f' The team can follow up by: {", ".join(usable)}.' if usable else
                                                     ' No way to contact this customer is available; do not promise '
                                                     'a follow-up.'))


# ── Notifications ────────────────────────────────────────────────────────

def notify_team_member(context, args):
    from .. import tasks
    from ..models import PushSubscription
    member = _team_member(context, args['team_member'])
    from ..platform import access
    if context.conversation is not None and not access.can_receive(member, context.business, context.conversation):
        # Milestone 6.1: the same location/department boundary as the dashboard.
        raise ToolFailure('not_permitted', f'{_person(member)} does not have access to this conversation.')
    devices = list(PushSubscription.objects.filter(business=context.business, user=member).values_list('pk', flat=True))
    if not devices:
        raise ToolFailure('no_devices', f'{_person(member)} has not turned on notifications for this business.')
    conversation_id = context.conversation.pk if context.conversation else None
    transaction.on_commit(lambda: tasks.enqueue(
        tasks.send_team_notification, context.business.pk, member.pk, args['message'], conversation_id))
    return {'summary': f'Notification queued for {_person(member)} ({len(devices)} device{"s" if len(devices) != 1 else ""}).',
            'data': {'team_member': _person(member), 'devices': len(devices), 'delivery': 'queued'}, 'lead': None}


# ── Appointment requests ─────────────────────────────────────────────────

def create_appointment_request(context, args):
    """Records a request on the lead for the team to confirm. LeadGenius has
    no calendar or availability yet, so this is never a booking."""
    lead = _lead(context, args, create=True)
    lead.action_intent = 'REQUEST_APPOINTMENT'
    lead.preferred_time = args['requested_time'][:150]
    fields = ['action_intent', 'preferred_time']
    if args.get('service') and not lead.interest:
        lead.interest = args['service'][:200]
        fields.append('interest')
    lead.recommended_action = f"Confirm or decline the appointment request ({args['requested_time']})"[:200]
    fields.append('recommended_action')
    lead.save(update_fields=fields + ['updated_at'])
    # Phase 2: the team's to-do is a FollowUp (it also sets lead.follow_up_at).
    from ..crm import followups
    followups.ensure_for_lead(lead, lead.recommended_action, user=context.user, source='AI', kind='APPOINTMENT')
    details = ' — '.join(filter(None, [args.get('service', ''), args['requested_time'], args.get('notes', '')]))
    LeadNote.objects.create(business=context.business, lead=lead, author=context.user,
                            text=f'Appointment requested (not confirmed): {details}'[:2000])
    # Phase 5: the same request in the customer request queue (status REQUESTED;
    # only a person can accept it).
    from ..experience import requests as customer_requests
    customer_requests.record_from_ai(lead, 'APPOINTMENT', note=f'Requested time: {details}')
    return {'summary': 'Appointment request passed to the team. It is not confirmed until they reply.',
            'data': {'lead_id': lead.pk, 'requested_time': lead.preferred_time, 'confirmed': False}, 'lead': lead}


# ── Registration ─────────────────────────────────────────────────────────

_CONTACT = dict(CONTACT_FIELDS)
register(ToolSpec(
    'create_lead', 'Save customer details', 'Save contact details the customer has given in this chat so the team can follow up. '
    'Only use values the customer actually stated.', 'Leads', {**_CONTACT}, (), 'LOW', create_lead,
    'The saved lead and which fields were filled.', needs_conversation=True))
register(ToolSpec(
    'get_lead', 'Look up the lead', 'Read the lead captured for this conversation.', 'Leads', {'lead_id': LEAD_ID}, (),
    'LOW', get_lead, 'Lead contact details and pipeline status.', idempotency='none'))
register(ToolSpec(
    'update_lead', 'Correct customer details', 'Change contact details when the customer corrects them.', 'Leads',
    {**_CONTACT, 'lead_id': LEAD_ID}, (), 'LOW', update_lead, 'Which fields changed.'))
register(ToolSpec(
    'update_lead_status', 'Move lead in the pipeline', 'Move the lead to another pipeline stage.', 'Leads',
    {'status': {'type': 'string', 'enum': [c for c, _ in CapturedLead.STATUS_CHOICES], 'description': 'New pipeline stage.'},
     'reason': {'type': 'string', 'max_length': 300, 'description': 'Why, for the team.'}, 'lead_id': LEAD_ID},
    ('status',), 'MEDIUM', update_lead_status, 'Previous and new status.', default_approval=True,
    customer_message_hint='Do not tell the customer about pipeline stages.'))
register(ToolSpec(
    'assign_lead', 'Assign lead to a team member', 'Give the lead to a named team member.', 'Leads',
    {'team_member': {'type': 'string', 'max_length': 150, 'description': 'Username, email or full name of the team member.'},
     'lead_id': LEAD_ID}, ('team_member',), 'MEDIUM', assign_lead, 'Who the lead is assigned to.', default_approval=True))
register(ToolSpec(
    'add_lead_note', 'Add an internal note', 'Add a note for the team about this customer. Never shown to the customer.',
    'Leads', {'text': {'type': 'string', 'max_length': 1000, 'description': 'The note.'}, 'lead_id': LEAD_ID},
    ('text',), 'LOW', add_lead_note, 'The note id.'))
register(ToolSpec(
    'get_interaction_history', 'Read conversation history', 'Read the recent messages of a conversation.',
    'Conversations', {'conversation_id': {'type': 'integer', 'min': 1, 'max': 2**31, 'description': 'Conversation id.'},
                      'limit': {'type': 'integer', 'min': 1, 'max': 50, 'description': 'How many recent messages.'}},
    (), 'LOW', get_interaction_history, 'Messages, oldest first.', roles=('STAFF',), idempotency='none'))
register(ToolSpec(
    'request_human_handoff', 'Hand over to the team', 'Pass this conversation to a person when the customer asks for one '
    'or you cannot help. The team is notified.', 'Conversations',
    {'reason': {'type': 'string', 'max_length': 300, 'description': 'Short reason, for the team.'}}, (), 'LOW',
    request_human_handoff, 'Conversation status.', needs_conversation=True, idempotency='conversation_once'))
register(ToolSpec(
    'escalate_conversation', 'Escalate urgently', 'Alert the team urgently, e.g. an emergency or a serious complaint.',
    'Conversations', {'reason': {'type': 'string', 'max_length': 300, 'description': 'What is urgent.'},
                      'urgency': {'type': 'string', 'enum': ['HIGH', 'CRITICAL'], 'description': 'How urgent.'}},
    ('reason',), 'LOW', escalate_conversation, 'Conversation status and urgency.', needs_conversation=True,
    idempotency='conversation_once'))
register(ToolSpec(
    'create_follow_up_task', 'Add a follow-up task', 'Add a follow-up for the team on this lead, e.g. "Call back about '
    'the quote". Shows in the dashboard’s follow-ups.', 'Tasks',
    {'task': {'type': 'string', 'max_length': 200, 'description': 'What the team should do.'},
     'due_at': {'type': 'string', 'format': 'datetime', 'max_length': 40, 'description': 'When, ISO 8601.'},
     'due_in_hours': {'type': 'integer', 'min': 1, 'max': 720, 'description': 'Or: how many hours from now.'},
     'assign_to': {'type': 'string', 'max_length': 150, 'description': 'Optional team member.'}, 'lead_id': LEAD_ID,
     'deal_id': {'type': 'integer', 'min': 1, 'max': 2**31, 'description': 'Staff only: the deal it is about.'},
     'channel': {'type': 'string', 'enum': list(caps.CHANNELS),
                 'description': 'Optional: how the team should follow up. Must be one the tool results list as '
                                'available; PHONE_CALL is never available to customers (no voice calling).'}},
    ('task',), 'LOW', create_follow_up_task, 'The follow-up time and task (an identical open one is not repeated). '
    'Nothing is sent to the customer.'))
register(ToolSpec(
    'notify_team_member', 'Notify a team member', 'Send a push notification to one team member.', 'Notifications',
    {'team_member': {'type': 'string', 'max_length': 150, 'description': 'Username, email or full name.'},
     'message': {'type': 'string', 'max_length': 300, 'description': 'The notification text.'}},
    ('team_member', 'message'), 'MEDIUM', notify_team_member, 'Delivery status (queued) and device count.',
    default_approval=True))
register(ToolSpec(
    'create_appointment_request', 'Request an appointment', 'Record that the customer wants an appointment so the team can '
    'confirm it. This is a request, not a booking: never tell the customer it is booked or confirmed.', 'Appointments',
    {'requested_time': {'type': 'string', 'max_length': 150, 'description': 'The day/time the customer asked for, in their words.'},
     'service': {'type': 'string', 'max_length': 200, 'description': 'What the appointment is for.'},
     'notes': {'type': 'string', 'max_length': 500, 'description': 'Anything else the team should know.'}},
    ('requested_time',), 'MEDIUM', create_appointment_request, 'confirmed is always false.', default_approval=True,
    needs_conversation=True,
    customer_message_hint='Say the request was passed to the team, who will confirm. Never say it is booked.'))
