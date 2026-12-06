"""
Which customer-facing agent answers this message - decided in code, with
no extra AI call, before the reply is generated.

* The receptionist starts every conversation.
* A reported problem moves it to the support agent; an intent to buy moves
  it to the sales agent - only if that agent is enabled for the business.
* Limits: at most one handover per message (this function returns one
  decision), at most MAX_HANDOVERS per conversation, and never straight
  back to the agent that just handed over (no ping-pong).
* The customer keeps the same persona name, tone and history throughout;
  the receiving agent is told why it took over and to continue naturally.

The decision is persisted by chatbot.route_and_respond (phase 3) as
ChatConversation.active_agent plus an AgentHandover row, and the intent and
reason per turn as an AgentActivity row (Phase 3).
"""
from dataclasses import dataclass, field

from . import config, intents as intent_rules

DEFAULT_AGENT = 'receptionist'
MAX_HANDOVERS = 3
HISTORY_TURNS = 6

# Phase 3: the intent comes from agents/intents.py (rules with negation,
# typo tolerance, short-reply context and industry patterns; an optional
# fast-model fallback). Only intents at or above ROUTE_THRESHOLD move a
# conversation; a model's guess is capped below ACTION_THRESHOLD and never
# sends a conversation to a person on its own.

REASON_TEXT = {
    'problem_reported': 'the customer reported a problem',
    'purchase_intent': 'the customer wants to buy',
    'booking_intent': 'the customer wants to book or change a table',
}


@dataclass
class Selection:
    agent: object                 # config.EffectiveAgent
    handover: tuple = None        # (from_agent, to_agent, reason) when the agent changes this message
    to_human: str = ''            # an escalation rule says a person must take over
    blocked: str = ''             # why a handover was not made (limit / no_reversal), for diagnostics
    customer_instructions: str = ''  # Phase 3: the returning customer's context block, if any
    agent_context: str = ''       # Phase 3: per-business agent detail (e.g. the sales qualification profile)
    channel_instructions: str = ''  # Phase 4: how to write on this channel (messaging/style.py)
    intent: object = None         # Phase 3: agents.intents.IntentResult
    reason: str = ''              # Phase 3: why this agent answers (recorded per turn, no chain-of-thought)

    def handover_instruction(self):
        if not self.handover:
            return ''
        return (f"The conversation has just moved to you because {REASON_TEXT.get(self.handover[2], 'it needed you')}. "
                "Continue it naturally: do not greet the customer again or introduce yourself as someone new.")

    def intent_summary(self):
        if self.intent is None:
            return {'label': '', 'confidence': 0.0, 'source': '', 'intents': []}
        return {'label': self.intent.label, 'confidence': round(self.intent.confidence, 2),
                'source': self.intent.source, 'intents': self.intent.as_list()}


# Phase 6: table bookings (restaurants) go to the Booking Agent when it is on.
BOOKING_LABELS = ('reservation_request', 'reservation_change')

def _kind(result, threshold=intent_rules.ROUTE_THRESHOLD):
    if result.any_of(intent_rules.PROBLEM_LABELS, threshold):
        return 'problem'
    if result.any_of(BOOKING_LABELS, threshold):
        return 'booking'
    if result.any_of(intent_rules.SALES_LABELS, threshold):
        return 'purchase'
    return ''


def _reservations_live(business):
    """The restaurant takes real reservations (settings on, a table exists)."""
    from ..models import RestaurantTable
    from ..restaurant import config as restaurant_config
    return restaurant_config.get(business).reservations_enabled and \
        RestaurantTable.objects.filter(business=business, active=True).exists()


def intent(message):
    """Legacy summary of the rules: 'problem', 'purchase' or ''."""
    kind = _kind(intent_rules.classify(message))
    return '' if kind == 'booking' else kind


def _history(conversation, message):
    if conversation is None or not getattr(conversation, 'pk', None):
        return []
    from ..models import ChatMessage
    rows = list(ChatMessage.objects.filter(conversation=conversation, role__in=('VISITOR', 'ASSISTANT'))
                .order_by('-created_at', '-id').values_list('role', 'text')[:HISTORY_TURNS])
    history = [{'role': 'user' if role == 'VISITOR' else 'assistant', 'content': text} for role, text in reversed(rows)]
    # The message being answered may already be stored as the last row.
    if history and history[-1]['role'] == 'user' and history[-1]['content'].strip() == (message or '').strip():
        history.pop()
    return history


def select(business, conversation, message, history=None):
    from ..models import AgentHandover
    from .industries import template_for

    current_id = (getattr(conversation, 'active_agent', '') or DEFAULT_AGENT) if conversation is not None else DEFAULT_AGENT
    current = config.effective(business, current_id)
    if current is None or not current.enabled or current.spec.audience != 'CUSTOMER':
        current_id, current = DEFAULT_AGENT, config.effective(business, DEFAULT_AGENT)
    if history is None:
        history = _history(conversation, message)
    result = intent_rules.detect(message, history, business, template_for(business).intent_patterns)

    def keep(reason, **extra):
        return Selection(current, intent=result, reason=reason, **extra)

    # Phase 3: the support escalation policy (safety, money disputes,
    # repeated or unresolved problems) - in code, before any model runs.
    from . import support_policy
    escalation = support_policy.assess(business, conversation, message, result, current_id)
    if escalation:
        return keep(f'to_human:{escalation}', to_human=escalation)
    kind = _kind(result)
    if kind == 'problem':
        support = config.effective(business, 'support')
        # A person takes over on the rules' evidence only, never on a model guess.
        if support.enabled and support.escalation.get('complaints_to_human') and result.source != 'model':
            return keep('to_human:complaint', to_human='complaint')
    if kind == 'booking':
        # Phase 6: restaurants with the Booking Agent on hand table bookings to it;
        # otherwise the current agent keeps the conversation (the receptionist
        # has the same reservation tools).
        booking = config.effective(business, 'booking')
        if (business.industry or 'general') != 'restaurant' or booking is None or not booking.enabled \
                or not _reservations_live(business):
            kind = ''
    target_id = {'problem': 'support', 'purchase': 'sales', 'booking': 'booking'}.get(kind)
    if not target_id:
        low = result.intents and result.confidence < intent_rules.ROUTE_THRESHOLD and result.label != 'information'
        return keep('low_confidence' if low else 'kept')
    if target_id == current_id:
        return keep('kept')
    target = config.effective(business, target_id)
    if target is None or not target.enabled:
        return keep('agent_disabled')
    if conversation is not None and getattr(conversation, 'pk', None):
        handovers = AgentHandover.objects.filter(conversation=conversation).exclude(to_agent='human')
        if handovers.count() >= MAX_HANDOVERS:
            return keep('blocked:limit', blocked='limit')
        last = handovers.order_by('-created_at', '-id').values_list('from_agent', 'to_agent').first()
        if last == (target_id, current_id):
            return keep('blocked:no_reversal', blocked='no_reversal')
    reason = {'problem': 'problem_reported', 'booking': 'booking_intent'}.get(kind, 'purchase_intent')
    return Selection(target, handover=(current_id, target_id, reason), intent=result, reason=f'handover:{reason}')
