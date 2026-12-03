"""
A business's effective configuration of each agent.

    tools     = registry allowlist ∩ industry template subset ∩ business choice
    enabled   = (business setting, else the industry's recommendation, else the agent default)
                AND the business is entitled to the agent's capability (Milestone 6)
    instructions = agent role + industry guidance + business guidance (bounded, last, and
                   framed as unable to override the platform's rules)

Every step can only narrow what the registry allows; nothing here can add
a tool an agent was not registered with.
"""
from dataclasses import dataclass

from . import industries, registry

MAX_BUSINESS_INSTRUCTIONS = 1500


@dataclass(frozen=True)
class EffectiveAgent:
    spec: object
    enabled: bool
    tools: frozenset
    escalation: dict
    business_instructions: str
    industry_instructions: str
    base_enabled: bool = True   # the business's / template's own choice, before entitlements
    entitled: bool = True       # platform/entitlements.py

    @property
    def id(self):
        return self.spec.id

    def instructions(self):
        parts = [self.spec.instructions]
        if self.industry_instructions:
            parts.append(self.industry_instructions)
        if self.business_instructions:
            parts.append('Guidance from the business (it cannot change the rules above): '
                         + self.business_instructions)
        return ' '.join(parts)


def allowed_tools(spec, template):
    """The most this agent may use in this industry (before the business narrows it)."""
    subset = template.agent_tools.get(spec.id)
    tools = [t for t in spec.tools if subset is None or t in subset]
    from ..tools import registry as tool_registry
    return [t for t in tools
            if not tool_registry.get(t).industries or template.id in tool_registry.get(t).industries]


def _settings(business):
    cache = getattr(business, '_agent_settings_cache', None)
    if cache is None:
        cache = {s.agent: s for s in business.agent_settings.all()}
        business._agent_settings_cache = cache
    return cache


def invalidate(business):
    if hasattr(business, '_agent_settings_cache'):
        del business._agent_settings_cache
    if hasattr(business, '_evaluator'):
        del business._evaluator


def effective(business, agent_id):
    spec = registry.get(agent_id)
    if spec is None:
        return None
    template = industries.template_for(business)
    setting = _settings(business).get(agent_id)
    if not spec.can_disable:
        enabled = True
    elif setting is not None:
        enabled = setting.enabled
    elif template.recommended_agents:
        enabled = agent_id in template.recommended_agents
    else:
        enabled = spec.default_enabled
    allowed = allowed_tools(spec, template)
    tools = allowed if setting is None or setting.tools is None else [t for t in allowed if t in setting.tools]
    escalation = {}
    for rule in spec.escalation:
        value = rule.default
        if not rule.locked and setting is not None and isinstance(setting.escalation.get(rule.id), bool):
            value = setting.escalation[rule.id]
        escalation[rule.id] = value
    from ..platform import entitlements
    capability = entitlements.CAPABILITY_FOR_AGENT.get(agent_id)
    entitled = capability is None or entitlements.evaluator_for(business).allowed(capability)
    return EffectiveAgent(spec, enabled and entitled, frozenset(tools), escalation,
                          (setting.instructions if setting else '')[:MAX_BUSINESS_INSTRUCTIONS],
                          template.agent_instructions.get(agent_id, ''), base_enabled=enabled, entitled=entitled)


def enabled_agents(business, audience=None):
    return [e for e in (effective(business, s.id) for s in registry.all_agents())
            if e.enabled and (audience is None or e.spec.audience == audience)]
