"""
Trusted execution context. Built only by server code from objects Django
already resolved (the live conversation, the authenticated user) - never
from anything a model produced. Tenant, business, conversation and role
come from here; tool arguments can never widen them.
"""
from dataclasses import dataclass, field

from .. import roles


@dataclass
class ExecutionContext:
    business: object
    role: str                      # 'RECEPTIONIST' (customer-facing AI) | 'STAFF'
    actor: str                     # ToolExecution.actor: RECEPTIONIST | USER | SYSTEM
    conversation: object = None
    user: object = None            # acting person (the approver when an approved action runs)
    provider: str = ''
    model: str = ''
    ai_request_id: str = ''
    agent: str = ''                 # Milestone 5: the specialised agent acting, if any
    allowed_tools: frozenset = None # the agent's granted tools (None = no agent restriction)
    customer_text: str = ''         # the customer message being answered (may not be saved yet)
    _lead_cache: dict = field(default_factory=dict, repr=False)

    @property
    def tenant(self):
        return self.business.tenant

    @property
    def scope(self):
        """The acting person's location/department scope (Phase 2 fix: staff
        tools see only what that person may open in the app). Without a
        person (the customer-facing AI, bound to its own conversation, or a
        system job) records are limited by other means and the scope is open."""
        from ..platform import access
        if self.user is None:
            return access.Scope('SYSTEM')
        return access.scope_for(self.user, self.business)

    @classmethod
    def for_receptionist(cls, conversation):
        """The AI receptionist answering this conversation: limited to it."""
        return cls(business=conversation.business, conversation=conversation, role='RECEPTIONIST', actor='RECEPTIONIST')

    @classmethod
    def for_agent(cls, conversation, agent_id, allowed_tools):
        """A customer-facing specialised agent (receptionist, sales, support)
        answering this conversation: limited to it and to its granted tools."""
        return cls(business=conversation.business, conversation=conversation, role='RECEPTIONIST',
                   actor='RECEPTIONIST', agent=agent_id, allowed_tools=frozenset(allowed_tools))

    @classmethod
    def for_staff_agent(cls, user, business, agent_id, allowed_tools):
        """A staff-facing agent (business assistant, follow-up) working for a
        signed-in team member. Sees staff data, but its actions are its own
        (actor STAFF_AGENT): approval rules apply as for any AI request."""
        if roles.business_role(user, business) is None:
            raise PermissionError('Not a member of this business.')
        return cls(business=business, role='STAFF', actor='STAFF_AGENT', user=user, agent=agent_id,
                   allowed_tools=frozenset(allowed_tools))

    @classmethod
    def for_user(cls, user, business, conversation=None):
        """A signed-in team member (or an internal agent acting for one)."""
        if roles.business_role(user, business) is None:
            raise PermissionError('Not a member of this business.')
        if conversation is not None and conversation.business_id != business.pk:
            raise PermissionError('Conversation belongs to another business.')
        return cls(business=business, conversation=conversation, role='STAFF', actor='USER', user=user)

    @classmethod
    def for_execution(cls, execution, user):
        """Re-create the context of a stored execution to run it after a
        person approved it. The approver becomes the acting user; the role
        stays what the original requester had."""
        role = 'RECEPTIONIST' if execution.actor == 'RECEPTIONIST' else 'STAFF'
        return cls(business=execution.business, conversation=execution.conversation, role=role,
                   actor=execution.actor, user=user, provider=execution.provider, model=execution.model,
                   ai_request_id=execution.ai_request_id, agent=execution.agent)
