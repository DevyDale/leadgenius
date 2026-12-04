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
ChatConversation.active_agent plus an AgentHandover row.
"""
import re
from dataclasses import dataclass

from . import config

DEFAULT_AGENT = 'receptionist'
MAX_HANDOVERS = 3

# Deterministic, auditable keyword rules (no AI call). They are deliberately
# conservative: a missed hand-over leaves the receptionist answering, which is
# safe; a false one only changes which agent's instructions shape the reply.
_PROBLEM = re.compile(
    r"(\bproblem\b|\bissue\b|broken|not working|doesn'?t work|\bcomplain|\brefund|\bwrong (order|item|dish|food)\b|"
    r"\b(was|were|came|arrived)\b[^.?!]{0,30}\b(late|cold|stale|burnt|raw|spoil(ed|t))\b|"
    r"\b(an?|\d+) (hour|hours|minutes?) late\b|still waiting|never arrived|\bmissing\b|damaged|undercooked|"
    r"\bcold food\b|\brude\b|disappointed|\b(not|wasn'?t|isn'?t) happy\b|unhappy|terrible|awful|"
    r"bad experience|food poisoning|got sick|faulty|charged twice|overcharged)", re.I)
_PURCHASE = re.compile(
    r"(\b(buy|purchase|quote|quotation|pricing|package|budget|bulk|wholesale|catering|sign up|subscribe|"
    r"interested in buying|price for \d+)\b|"
    r"\bhow much (would|will|does|do) (it|that|this|they) cost\b|\bwhat (would|will) (it|that|this) cost\b|"
    r"\bcost (us|me)\b|\b(order|ordering)\b[^.?!]{0,60}\b(for|of) (\d+|twenty|thirty|forty|fifty|a hundred) "
    r"(people|guests|persons|pax)\b|\b(office|corporate|company|birthday|wedding) (party|event|function|lunch)\b)",
    re.I)

REASON_TEXT = {
    'problem_reported': 'the customer reported a problem',
    'purchase_intent': 'the customer wants to buy',
}


@dataclass
class Selection:
    agent: object                 # config.EffectiveAgent
    handover: tuple = None        # (from_agent, to_agent, reason) when the agent changes this message
    to_human: str = ''            # an escalation rule says a person must take over
    blocked: str = ''             # why a handover was not made (limit / no_reversal), for diagnostics
    customer_instructions: str = ''  # Phase 3: the returning customer's context block, if any

    def handover_instruction(self):
        if not self.handover:
            return ''
        return (f"The conversation has just moved to you because {REASON_TEXT.get(self.handover[2], 'it needed you')}. "
                "Continue it naturally: do not greet the customer again or introduce yourself as someone new.")


def intent(message):
    text = message or ''
    if _PROBLEM.search(text):
        return 'problem'
    if _PURCHASE.search(text):
        return 'purchase'
    return ''


def select(business, conversation, message):
    from ..models import AgentHandover

    current_id = (getattr(conversation, 'active_agent', '') or DEFAULT_AGENT) if conversation is not None else DEFAULT_AGENT
    current = config.effective(business, current_id)
    if current is None or not current.enabled or current.spec.audience != 'CUSTOMER':
        current_id, current = DEFAULT_AGENT, config.effective(business, DEFAULT_AGENT)
    kind = intent(message)
    if kind == 'problem':
        support = config.effective(business, 'support')
        if support.enabled and support.escalation.get('complaints_to_human'):
            return Selection(current, to_human='complaint')
    target_id = {'problem': 'support', 'purchase': 'sales'}.get(kind)
    if not target_id or target_id == current_id:
        return Selection(current)
    target = config.effective(business, target_id)
    if target is None or not target.enabled:
        return Selection(current)
    if conversation is not None:
        handovers = AgentHandover.objects.filter(conversation=conversation).exclude(to_agent='human')
        if handovers.count() >= MAX_HANDOVERS:
            return Selection(current, blocked='limit')
        last = handovers.order_by('-created_at', '-id').values_list('from_agent', 'to_agent').first()
        if last == (target_id, current_id):
            return Selection(current, blocked='no_reversal')
    reason = 'problem_reported' if kind == 'problem' else 'purchase_intent'
    return Selection(target, handover=(current_id, target_id, reason))
