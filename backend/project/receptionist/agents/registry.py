"""
The central agent registry (Milestone 5, docs/AGENTS.md).

An agent is a specialised responsibility on top of the ONE shared
infrastructure: it answers through ai_providers (Milestone 3) with its own
task profile, and acts only through the tool engine (Milestone 4) with an
explicit tool allowlist. Agents are registered here in code; a business can
configure them (receptionist/agents/config.py) but never widen what is
registered, and nothing a model produces can add an agent or a tool.
"""
import re
from dataclasses import dataclass, field

from .. import ai_registry
from ..tools import registry as tool_registry

AUDIENCES = ('CUSTOMER', 'STAFF')
CATEGORIES = ('front_desk', 'sales', 'support', 'operations', 'insights')


@dataclass(frozen=True)
class EscalationRule:
    id: str
    label: str
    description: str
    default: bool = True
    locked: bool = False        # always on; shown so owners know it exists


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    description: str
    category: str
    audience: str               # CUSTOMER (answers customers) | STAFF (answers the team)
    objectives: tuple
    instructions: str           # role guidance added to the shared prompt
    task: str                   # ai_registry task profile -> model choice and usage accounting
    tools: tuple                # the most this agent may ever be granted
    industries: tuple = ()      # empty = suitable for every industry
    escalation: tuple = ()      # EscalationRule
    default_enabled: bool = True
    can_disable: bool = True
    configurable: tuple = ('instructions', 'tools', 'escalation')
    extra: dict = field(default_factory=dict)


_REGISTRY = {}


def register(spec):
    """Explicit registration with checks: unique id, known audience/category,
    a real task profile, and only registered tools the audience may use."""
    if spec.id in _REGISTRY:
        raise ValueError(f'Agent {spec.id} is already registered')
    if not re.fullmatch(r'[a-z][a-z0-9_]{2,39}', spec.id):
        raise ValueError(f'Invalid agent id {spec.id!r}')
    if spec.audience not in AUDIENCES or spec.category not in CATEGORIES:
        raise ValueError('Unknown audience or category')
    if spec.task not in ai_registry.TASK_PROFILES:
        raise ValueError(f'Unknown task profile {spec.task!r}')
    role = 'RECEPTIONIST' if spec.audience == 'CUSTOMER' else 'STAFF'
    for tool_id in spec.tools:
        tool = tool_registry.get(tool_id)
        if tool is None:
            raise ValueError(f'{spec.id}: unknown tool {tool_id!r}')
        if role not in tool.roles:
            raise ValueError(f'{spec.id}: tool {tool_id!r} is not available to {spec.audience.lower()}-facing agents')
    ids = [rule.id for rule in spec.escalation]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate escalation rule')
    _REGISTRY[spec.id] = spec
    return spec


def get(agent_id):
    return _REGISTRY.get(agent_id)


def all_agents():
    return list(_REGISTRY.values())
