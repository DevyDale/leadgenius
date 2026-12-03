"""
Progressive workspace setup (Milestone 6). A new business answers a few
plain questions; the answers are stored on Business.onboarding and the
choices are applied through each feature's existing switch (agents:
AgentSetting, AI actions: Business.ai_actions_enabled, outbound: a
BusinessCapabilitySetting). Nothing is offered that is not implemented, and
nothing the plan does not include can be switched on.

It extends, not duplicates, the Milestone 5 setup checklist (profile,
essential knowledge, AI actions, live on the website) - those steps are
appended from agent_views._industry_payload.
"""
TEAM_SIZES = (('just_me', 'Just me'), ('2_5', '2–5 people'), ('6_20', '6–20 people'), ('21_plus', 'More than 20'))

# operation id -> (label, help, capabilities it switches on). Only implemented things.
_OPERATIONS = {
    'answer_questions': ('Answer customer questions', 'The AI receptionist answers from your information.',
                         ('ai_receptionist',)),
    'capture_leads': ('Collect enquiries and contact details', 'The AI saves customer details for your team.',
                      ('ai_actions',)),
    'reservations': ('Take table requests', 'Name, phone, date, time and guests, checked against your hours - '
                     'your team confirms each one.', ('ai_actions', 'restaurant_reservations')),
    'appointments': ('Take appointment requests', 'Requests for your team to confirm (there is no calendar yet).',
                     ('ai_actions', 'appointment_requests')),
    'sales': ('Help customers who want to buy', 'The Sales agent qualifies buyers and records what they need.',
              ('ai_sales_agent', 'ai_actions')),
    'support': ('Handle complaints and problems', 'The Support agent records issues and passes them to your team.',
                ('ai_support_agent', 'ai_actions')),
    'team_follow_up': ('Help my team follow up', 'The Follow-up agent finds overdue and forgotten leads.',
                       ('ai_follow_up_agent',)),
    'outbound': ('Find new customers by email (outbound)', 'Prospect lists, email campaigns and meetings.',
                 ('outbound_prospecting',)),
}
_FOR_INDUSTRY = {
    'restaurant': ('answer_questions', 'reservations', 'capture_leads', 'support', 'sales', 'team_follow_up', 'outbound'),
    'general': ('answer_questions', 'capture_leads', 'appointments', 'sales', 'support', 'team_follow_up', 'outbound'),
}
_RECOMMENDED = {
    'restaurant': ('answer_questions', 'reservations', 'capture_leads', 'support'),
    'general': ('answer_questions', 'capture_leads'),
}
SWITCHABLE = {'ai_actions', 'ai_sales_agent', 'ai_support_agent', 'ai_follow_up_agent', 'outbound_prospecting'}


def operations_for(business, evaluator):
    industry = business.industry if business.industry in _FOR_INDUSTRY else 'general'
    chosen = (business.onboarding or {}).get('operations')
    out = []
    for op_id in _FOR_INDUSTRY[industry]:
        label, help_text, caps = _OPERATIONS[op_id]
        blocked = next((c for c in caps if not evaluator.allowed(c)), None)
        out.append({'id': op_id, 'label': label, 'help': help_text, 'capabilities': list(caps),
                    'recommended': op_id in _RECOMMENDED[industry],
                    'available': blocked is None,
                    'unavailable_reason': evaluator.evaluate(blocked).message if blocked else '',
                    # Before the owner answers, show what is actually switched on today -
                    # saving the untouched form must never change anything.
                    'selected': (op_id in chosen) if chosen is not None else (
                        blocked is None and all(evaluator.active(c) for c in caps))})
    return out


def activation_plan(business, evaluator, selected):
    """{capability: on/off} the selection implies, for switchable capabilities.
    Refuses (ValueError) selections that are unknown or not entitled."""
    industry = business.industry if business.industry in _FOR_INDUSTRY else 'general'
    offered = set(_FOR_INDUSTRY[industry])
    unknown = [s for s in selected if s not in offered]
    if unknown:
        raise ValueError(f'Not available for this business: {", ".join(unknown)}.')
    wanted = set()
    for op_id in selected:
        for cap in _OPERATIONS[op_id][2]:
            if not evaluator.allowed(cap):
                raise PermissionError(cap)
            wanted.add(cap)
    plan = {}
    for op_id in offered:
        for cap in _OPERATIONS[op_id][2]:
            if cap in SWITCHABLE:
                plan[cap] = cap in wanted
    return plan


def steps(business, has_primary_location):
    answers = business.onboarding or {}
    return [
        {'id': 'business', 'label': 'Name your business', 'done': bool(business.name)},
        {'id': 'industry', 'label': 'Choose your type of business',
         'done': bool(answers.get('industry_confirmed')) or business.industry != 'general'},
        {'id': 'location', 'label': 'Tell us where you are',
         'done': has_primary_location or bool(answers.get('no_premises'))},
        {'id': 'team', 'label': 'How big is your team?', 'done': bool(answers.get('team_size'))},
        {'id': 'operations', 'label': 'Choose what LeadGenius should do', 'done': answers.get('operations') is not None},
    ]
