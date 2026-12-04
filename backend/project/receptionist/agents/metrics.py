"""
Business and agent performance from real records only (Milestone 5).

Definitions (shown to owners in the UI, so the numbers mean one thing):
* answered by AI  - the AI gave at least one answer (TIER1/TIER2 reply) in the conversation.
* resolved by AI  - answered by AI, never handed to a person, not escalated, the AI's last
                    reply was not a handoff, and no activity for 24 hours. An answered
                    conversation that later went to a person is answered, not resolved.
* escalation      - a handover to a person (AgentHandover to 'human').
* lead captured   - a lead with a name, email or phone from a conversation the agent took part in.

AI usage and cost come from the Milestone 3 AIUsageRecord rows (agent column);
there is no second accounting system. Conversations from before agents
existed have no agent recorded and count as the receptionist's.
"""
from datetime import timedelta

from django.db.models import Count, Exists, Max, OuterRef, Q, Subquery
from django.utils import timezone

from .. import ai_usage
from ..models import (
    AgentHandover, AIUsageRecord, CapturedLead, ChatConversation, ChatMessage, ToolExecution,
)
from . import registry

RESOLVED_QUIET_HOURS = 24
ANSWER_TIERS = ('TIER1_FAST', 'TIER2_ESCALATED')


def _since(days):
    return timezone.now() - timedelta(days=days)


def _with_contact():
    return ~Q(name='') | ~Q(email='') | ~Q(phone='')


def _annotated_conversations(business, since, scope_q=None):
    assistant = ChatMessage.objects.filter(conversation=OuterRef('pk'), role='ASSISTANT')
    return (ChatConversation.objects.filter(scope_q or Q(), business=business, created_at__gte=since)
            .annotate(answered=Exists(assistant.filter(tier_used__in=ANSWER_TIERS)),
                      handed_off=Exists(assistant.filter(tier_used='TIER3_HUMAN')),
                      to_human=Exists(AgentHandover.objects.filter(conversation=OuterRef('pk'), to_agent='human')),
                      last_activity=Max('messages__created_at'),
                      last_agent=Subquery(assistant.order_by('-id').values('agent')[:1])))


def _resolved(qs):
    quiet = timezone.now() - timedelta(hours=RESOLVED_QUIET_HOURS)
    return qs.filter(answered=True, handed_off=False, to_human=False, last_activity__lt=quiet).exclude(status='ESCALATED')


def business_summary(business, days=7, scope=None):
    """Counts for the period. With a scope (a staff member's), only records
    they may see are counted (Phase 2 fix; see docs/CRM.md)."""
    from ..models import FollowUp
    since = _since(days)
    records = scope.records_q() if scope is not None else Q()
    conversations = _annotated_conversations(business, since, records)
    leads = CapturedLead.objects.filter(records, business=business, created_at__gte=since)
    return {
        'period_days': days,
        'from': since.date().isoformat(),
        'conversations_started': conversations.count(),
        'customer_messages': ChatMessage.objects.filter(
            scope.records_q('conversation__') if scope is not None else Q(), conversation__business=business,
            role='VISITOR', created_at__gte=since).count(),
        'answered_by_ai': conversations.filter(answered=True).count(),
        'resolved_by_ai': _resolved(conversations).count(),
        'handed_to_team': conversations.filter(Q(handed_off=True) | Q(to_human=True) | Q(status='ESCALATED')).count(),
        'leads_captured': leads.filter(_with_contact()).count(),
        'leads_by_stage': dict(leads.values_list('status').annotate(n=Count('id'))),
        'reservation_requests': leads.filter(action_intent='REQUEST_RESERVATION').count(),
        'appointment_requests': leads.filter(action_intent='REQUEST_APPOINTMENT').count(),
        'pending_approvals': ToolExecution.objects.filter(business=business, status='AWAITING_APPROVAL').count(),
        'overdue_follow_ups': FollowUp.objects.filter(records, business=business, status='OPEN',
                                                      due_at__lt=timezone.now()).count(),
        'definitions': {
            'resolved_by_ai': f'Answered by AI, never handed to a person, quiet for {RESOLVED_QUIET_HOURS} hours.',
            'leads_captured': 'New leads with a name, email or phone number.',
        },
    }


def _usage(business, agent_id, days):
    report = ai_usage.report(AIUsageRecord.objects.filter(business=business, agent=agent_id), days=days)
    return {k: report.get(k) for k in ('requests', 'failed_requests', 'total_tokens', 'estimated_cost',
                                        'avg_latency_ms', 'unpriced_attempts')}


def agent_performance(business, days=30, scope=None, user=None, include_usage=True):
    """Per-agent performance. Phase 3 (gap G3): with a member's scope, only
    conversations, enquiries and actions in the locations and departments
    they may see are counted; AI usage and cost are for managers only
    (include_usage)."""
    since = _since(days)
    restricted = scope is not None and not scope.unrestricted
    records = scope.records_q() if restricted else Q()
    in_conversation = scope.records_q('conversation__') if restricted else Q()
    conversations = _annotated_conversations(business, since, records)
    resolved_by_agent = dict(_resolved(conversations).values_list('last_agent').annotate(n=Count('id', distinct=True)))
    # Legacy replies (before agents existed) carry no agent: they were the receptionist's.
    resolved_by_agent['receptionist'] = resolved_by_agent.get('receptionist', 0) + resolved_by_agent.pop('', 0) \
        + resolved_by_agent.pop(None, 0)
    rows = []
    for spec in registry.all_agents():
        agent_ids = ('receptionist', '') if spec.id == 'receptionist' else (spec.id,)
        executions = ToolExecution.objects.filter(business=business, agent=spec.id, created_at__gte=since)
        if restricted:
            # Customer-conversation actions in their scope, and their own staff-agent requests.
            executions = executions.filter((in_conversation & Q(conversation__isnull=False)) | Q(requested_by=user))
        executions = dict(executions.values_list('status').annotate(n=Count('id')))
        row = {
            'agent': spec.id, 'name': spec.name, 'audience': spec.audience,
            'tool_executions': {'completed': executions.get('COMPLETED', 0), 'failed': executions.get('FAILED', 0),
                                'awaiting_approval': executions.get('AWAITING_APPROVAL', 0),
                                'rejected': executions.get('REJECTED', 0)},
            'ai_usage': _usage(business, spec.id, days) if include_usage else None,
        }
        if spec.audience == 'CUSTOMER':
            messages = ChatMessage.objects.filter(in_conversation, conversation__business=business, role='ASSISTANT',
                                                  created_at__gte=since, agent__in=agent_ids)
            handled = messages.values('conversation').distinct()
            row.update(
                conversations=handled.count(),
                answered=messages.filter(tier_used__in=ANSWER_TIERS).values('conversation').distinct().count(),
                resolved=resolved_by_agent.get(spec.id, 0),
                escalations=AgentHandover.objects.filter(in_conversation, business=business, from_agent=spec.id,
                                                         to_agent='human', created_at__gte=since).count(),
                handovers_in=AgentHandover.objects.filter(in_conversation, business=business, to_agent=spec.id,
                                                          created_at__gte=since).count(),
                leads_captured=CapturedLead.objects.filter(records, business=business, created_at__gte=since,
                                                           conversation__in=handled).filter(_with_contact()).count(),
            )
        rows.append(row)
    unattributed = AIUsageRecord.objects.filter(business=business, agent='', created_at__gte=since)
    return {'days': days, 'agents': rows, 'scoped': restricted, 'ai_usage_visible': include_usage,
            'unattributed_ai_requests': unattributed.values('request_id').distinct().count() if include_usage else None,
            'definitions': {
                'answered': 'Conversations where the agent gave at least one answer.',
                'resolved': f'Answered, never handed to a person, quiet for {RESOLVED_QUIET_HOURS} hours.',
                'escalations': 'Conversations the agent handed to your team.',
                'leads_captured': 'Leads with a name, email or phone from conversations the agent took part in.',
            }}
