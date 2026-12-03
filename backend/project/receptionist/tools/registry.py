"""
The central registry of AI-executable tools.

A tool is an explicitly registered ToolSpec: a schema the arguments must
match exactly, the risk level, who may use it, whether it needs a person's
approval, a handler (ordinary Django code calling existing models and
services) and limits. Nothing else can run: there is no way to execute
model-generated code, SQL, shell commands or arbitrary HTTP requests.

Argument schemas use a small, strict subset of JSON Schema (object with
typed properties). The same schema produces the OpenAI-format tool
definition sent to models that support tool calling, and validates what
comes back: unknown fields, wrong types, values outside an enum or over a
length limit are rejected, never coerced into something else.
"""
import re
from dataclasses import dataclass, field
from datetime import datetime

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.dateparse import parse_date, parse_datetime, parse_time

RISK_LEVELS = ('LOW', 'MEDIUM', 'HIGH')
# Roles an execution context can carry. RECEPTIONIST is the customer-facing
# AI; it only gets the tools granted to it below (never owner/admin powers).
ROLES = ('RECEPTIONIST', 'STAFF')


class ToolArgumentError(ValueError):
    def __init__(self, errors):
        super().__init__('; '.join(f'{k}: {v}' for k, v in errors.items()))
        self.errors = errors


@dataclass(frozen=True)
class ToolSpec:
    id: str
    name: str
    description: str          # shown to the model and to people
    category: str
    parameters: dict          # {field: {"type": ..., "description": ..., "enum"/"max_length"/"format"/...}}
    required: tuple
    risk: str
    handler: object           # handler(context, args) -> dict (see handlers.py)
    output: str               # what the result contains (documentation)
    roles: tuple = ('RECEPTIONIST', 'STAFF')
    default_approval: bool = False
    timeout_seconds: float = 5.0
    # 'conversation': at most one effect per conversation and arguments
    # (repeated identical requests return the first result).
    idempotency: str = 'conversation'
    available: bool = True
    unavailable_reason: str = ''
    needs_conversation: bool = False
    customer_message_hint: str = ''   # how the AI should describe a pending/finished result
    # Milestone 5: limit a tool to businesses of these industry templates
    # (empty = every industry), e.g. table reservations for restaurants.
    industries: tuple = ()

    def openai_definition(self):
        properties = {}
        for name, rule in self.parameters.items():
            prop = {'type': rule['type'], 'description': rule.get('description', '')}
            if 'enum' in rule:
                prop['enum'] = list(rule['enum'])
            if rule['type'] == 'string' and 'max_length' in rule:
                prop['maxLength'] = rule['max_length']
            properties[name] = prop
        return {'type': 'function', 'function': {
            'name': self.id, 'description': self.description,
            'parameters': {'type': 'object', 'properties': properties, 'required': list(self.required),
                           'additionalProperties': False}}}


_REGISTRY = {}


def register(spec):
    """Add a tool. Refuses duplicates, malformed schemas, and any HIGH-risk
    tool that could run without a person's approval."""
    if spec.id in _REGISTRY:
        raise ValueError(f'Tool {spec.id} is already registered')
    if not re.fullmatch(r'[a-z][a-z0-9_]{2,59}', spec.id):
        raise ValueError(f'Invalid tool id {spec.id!r}')
    if spec.risk not in RISK_LEVELS:
        raise ValueError(f'Invalid risk {spec.risk!r}')
    if spec.risk == 'HIGH' and not spec.default_approval:
        raise ValueError('HIGH-risk tools must require approval')
    if not set(spec.required) <= set(spec.parameters):
        raise ValueError('Required fields must be declared parameters')
    for name, rule in spec.parameters.items():
        if rule.get('type') not in ('string', 'integer', 'boolean'):
            raise ValueError(f'{spec.id}.{name}: unsupported type')
    if any(role not in ROLES for role in spec.roles):
        raise ValueError('Unknown role')
    _REGISTRY[spec.id] = spec
    return spec


def get(tool_id):
    return _REGISTRY.get(tool_id)


def all_tools():
    return list(_REGISTRY.values())


def validate_arguments(spec, raw):
    """Strictly validated, cleaned arguments or ToolArgumentError."""
    if not isinstance(raw, dict):
        raise ToolArgumentError({'arguments': 'Must be an object.'})
    errors, clean = {}, {}
    for key in raw:
        if key not in spec.parameters:
            errors[key] = 'Unknown field.'
    for name, rule in spec.parameters.items():
        if name not in raw or raw[name] is None or raw[name] == '':
            if name in spec.required:
                errors[name] = 'Required.'
            continue
        value = raw[name]
        kind = rule['type']
        if kind == 'string':
            if not isinstance(value, str):
                errors[name] = 'Must be text.'
                continue
            value = value.strip()
            if not value and name in spec.required:
                errors[name] = 'Required.'
                continue
            if len(value) > rule.get('max_length', 500):
                errors[name] = f"At most {rule.get('max_length', 500)} characters."
                continue
            if 'enum' in rule and value not in rule['enum']:
                errors[name] = 'Not an allowed value.'
                continue
            fmt = rule.get('format')
            if fmt == 'email':
                try:
                    validate_email(value)
                except ValidationError:
                    errors[name] = 'Not a valid email address.'
                    continue
            elif fmt == 'phone' and not re.fullmatch(r'\+?[\d\s().-]{6,30}', value):
                errors[name] = 'Not a valid phone number.'
                continue
            elif fmt == 'date':
                try:
                    ok = parse_date(value) is not None
                except ValueError:
                    ok = False
                if not ok:
                    errors[name] = 'Use a date like 2027-01-05.'
                    continue
            elif fmt == 'time':
                try:
                    ok = re.fullmatch(r'\d{1,2}:\d{2}', value) is not None and parse_time(value) is not None
                except ValueError:
                    ok = False
                if not ok:
                    errors[name] = 'Use a 24-hour time like 19:30.'
                    continue
            elif fmt == 'datetime':
                parsed = parse_datetime(value)
                if not isinstance(parsed, datetime):
                    errors[name] = 'Use an ISO date and time, e.g. 2027-01-05T09:30:00+03:00.'
                    continue
        elif kind == 'integer':
            if isinstance(value, bool) or not isinstance(value, int):
                errors[name] = 'Must be a whole number.'
                continue
            if value < rule.get('min', value) or value > rule.get('max', value):
                errors[name] = f"Must be between {rule.get('min')} and {rule.get('max')}."
                continue
        elif kind == 'boolean' and not isinstance(value, bool):
            errors[name] = 'Must be true or false.'
            continue
        clean[name] = value
    if errors:
        raise ToolArgumentError(errors)
    return clean
