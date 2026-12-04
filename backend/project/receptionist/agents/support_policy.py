"""
Support escalation policy (Phase 3, docs/AGENT_INTELLIGENCE.md §5) -
decided in code before any model runs, so a person takes over for the
cases an AI must not handle, whatever the model would have said.

Reasons, most serious first:

* safety          - someone may be hurt or at risk (illness after eating,
                    an allergic reaction, an injury, fire, gas). Always on,
                    for every customer-facing agent.
* financial       - a disputed charge or a refund demand (not a question
                    about the refund policy, which the knowledge base answers).
* repeated_dissatisfaction - the customer complains again in the same conversation.
* unresolved      - the support agent has had MAX_SUPPORT_TURNS turns on the
                    problem and the conversation is still going.

Already covered elsewhere and reused, not duplicated: a request for a
person and CRITICAL urgency words (chatbot._answer), "send every complaint
to a person" (the complaints_to_human rule), and weak knowledge (the
no_verified_answer rule: the support agent records the problem, then hands
over instead of inventing a solution).
"""
import re

from . import config, intents

MAX_SUPPORT_TURNS = 4

SAFETY = re.compile(
    r'\b(food poisoning|allergic reaction|anaphyla\w*|epi ?pen|(got|get|getting|been|felt|feel|feeling|was|were|am|is|'
    r'are) (sick|ill|poisoned)|made (me|us|him|her|them|my \w+) (sick|ill)|vomit\w*|throwing up|hospital|'
    r'(got|was|were|been|am|is|are) (hurt|injured|burn(ed|t)|scalded|cut)|injur(y|ies|ed)|bleeding|choking|'
    r'electric(al)? shock|gas leak|smell(s|ed)? (of )?gas|on fire|caught fire|(unsafe|dangerous) (for|to)|'
    r'glass in (my|the|our))\b', re.I)
FINANCIAL = re.compile(
    r'\b(charged (me )?twice|double[- ]charged|overcharged|charged (the )?wrong|wrong amount|chargeback|'
    r'unauthori[sz]ed (charge|payment|transaction|debit)|fraud\w*|scam\w*|(want|need|demand|expect) (a |my |our |the )?'
    r'(full )?refund|refund (me|us|my|our)|(want|need) (my|our) money back|give (me|us) (my|our)? ?money back|'
    r'paid but (never|did not|didn\'t|have not|haven\'t)|payment (was )?taken (twice|but)|billing error|'
    r'still (not )?(been )?refunded)\b', re.I)

_NOBODY = re.compile(r'\b(nobody|no one|none of us|neither of us)\b[^.,;!?]*$', re.I)

RULES = {
    'safety': ('Safety concern', 'Someone may be hurt or at risk: always handed to a person.'),
    'financial': ('Money dispute', 'A disputed charge or a refund demand: only your team can decide.'),
    'repeated_dissatisfaction': ('Repeated complaint', 'The customer complains again in the same conversation.'),
    'complaint': ('Complaint', 'Your rule: every reported problem goes to a person.'),
    'unresolved': ('Not resolved', f'The support agent has handled {MAX_SUPPORT_TURNS} messages and the problem is '
                   'still open.'),
}
CATEGORY = {'safety': 'SAFETY', 'financial': 'BILLING'}


def _visitor_messages(conversation, since=None):
    from ..models import ChatMessage
    qs = ChatMessage.objects.filter(conversation=conversation, role='VISITOR')
    if since is not None:
        qs = qs.filter(created_at__gte=since)
    return qs


def assess(business, conversation, message, result, current_agent_id):
    """The escalation reason (a RULES key) or ''. `result` is the message's
    agents.intents.IntentResult; `current_agent_id` the agent answering now."""
    text = intents.normalise(message)
    for m in SAFETY.finditer(text):
        # "no one got sick" / "nobody was hurt" is not a safety report.
        if not intents._negated(text, m.start(), m.group(0)) and not _NOBODY.search(text[max(0, m.start() - 25):m.start()]):
            return 'safety'
    support = config.effective(business, 'support')
    if support is None or not support.enabled:
        return ''
    rules = support.escalation
    problem = result.any_of(intents.PROBLEM_LABELS) is not None
    m = FINANCIAL.search(text)
    if rules.get('money_to_human', True) and m and not intents._negated(text, m.start(), m.group(0)):
        return 'financial'
    if conversation is None or not getattr(conversation, 'pk', None) or not problem:
        return ''
    if rules.get('repeated_problems_to_human', True):
        earlier = [t for t in _visitor_messages(conversation).order_by('-created_at', '-id')
                   .values_list('text', flat=True)[:10] if t.strip() != (message or '').strip()]
        if any(intents.classify(t).has('complaint') for t in earlier) and result.has('complaint'):
            return 'repeated_dissatisfaction'
        if current_agent_id == 'support':
            from ..models import AgentHandover
            joined = (AgentHandover.objects.filter(conversation=conversation, to_agent='support')
                      .order_by('-created_at').values_list('created_at', flat=True).first())
            if joined is not None and _visitor_messages(conversation, since=joined).count() >= MAX_SUPPORT_TURNS:
                return 'unresolved'
    return ''


def record_escalated_issue(conversation, message, reason):
    """Record the problem for the team through the tool engine (same
    permissions, approval and audit as the support agent's own call) before
    the person takes over. Returns the ToolExecution, or None when the
    support agent is off or not allowed the tool."""
    from ..tools import engine
    from ..tools.agent_tools import RULES_SOURCE
    from ..tools.context import ExecutionContext

    support = config.effective(conversation.business, 'support')
    if support is None or not support.enabled or 'record_support_issue' not in support.tools:
        return None
    context = ExecutionContext.for_agent(conversation, 'support', support.tools)
    context.model = RULES_SOURCE
    args = {'issue': (message or '').strip()[:500] or 'Reported a problem', 'category': CATEGORY.get(reason, 'OTHER'),
            'severity': 'HIGH' if reason in ('safety', 'financial') else 'MEDIUM', 'escalation_reason': reason}
    return engine.request(context, 'record_support_issue', args).execution
