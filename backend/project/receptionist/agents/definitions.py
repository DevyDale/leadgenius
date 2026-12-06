"""The five initial agents. Instructions are added to the shared, grounded
prompt (chatbot._grounded_messages or staff.py) - they add a role, never
remove the platform's rules (use only verified information, never claim an
action that did not happen)."""
from .registry import AgentSpec, EscalationRule, register

HUMAN_REQUESTED = EscalationRule('human_requested', 'Customer asks for a person',
                                 'Hand the conversation to your team straight away.', locked=True)
NO_VERIFIED_ANSWER = EscalationRule('no_verified_answer', 'No verified answer',
                                    'If your information does not answer a question, hand over instead of guessing.',
                                    locked=True)

register(AgentSpec(
    'receptionist', 'AI Receptionist',
    'Welcomes customers, answers questions from your verified information, collects contact details and requests, '
    'and hands over to your team when needed.',
    'front_desk', 'CUSTOMER',
    ('Welcome customers', 'Answer questions from verified information', 'Collect contact details',
     'Capture leads and requirements', 'Request appointments or reservations where supported',
     'Escalate complex enquiries'),
    'You are the front desk. Answer questions, find out what the customer needs, and collect their details when they '
    'want something done.',
    'action_answer',
    ('create_lead', 'get_lead', 'update_lead', 'add_lead_note', 'create_follow_up_task', 'request_human_handoff',
     'escalate_conversation', 'create_appointment_request', 'create_reservation_request', 'assign_lead',
     # Phase 6: restaurants only (each tool is limited to the restaurant industry)
     'get_menu', 'check_table_availability', 'create_reservation', 'get_reservation_status',
     'cancel_reservation', 'reschedule_reservation', 'join_waitlist', 'create_order'),
    escalation=(HUMAN_REQUESTED, NO_VERIFIED_ANSWER),
    can_disable=False,
))

register(AgentSpec(
    'sales', 'AI Sales Agent',
    'Takes over when a customer wants to buy: asks a few qualifying questions, records their needs and budget, and '
    'recommends the next step - only from your verified products, services and prices.',
    'sales', 'CUSTOMER',
    ('Understand requirements', 'Ask relevant qualification questions', 'Identify purchasing intent',
     'Capture budget and preferences', 'Suggest suitable products or services from verified information',
     'Recommend a next step'),
    'The customer shows interest in buying. Help them choose using only products, services and prices in the '
    'reference passages; never invent prices, stock or availability. Ask at most one qualifying question at a time '
    '(what they need, when, budget). Use get_qualification_gaps to see what is still unknown rather than '
    'asking again. Record what they tell you with record_qualification, and save their contact '
    'details so the team can follow up. If the passages cannot answer (e.g. a custom quote for a large group), do '
    'not hand over straight away: record what they need with record_qualification first, then ask for their name '
    'and phone number so the team can send a quote.',
    'sales_answer',
    ('create_lead', 'get_lead', 'update_lead', 'add_lead_note', 'record_qualification', 'get_qualification_gaps',
     'update_lead_status', 'assign_lead', 'create_follow_up_task', 'request_human_handoff',
     'create_appointment_request', 'create_reservation_request', 'get_menu', 'check_table_availability',
     'create_reservation', 'create_order'),
    escalation=(HUMAN_REQUESTED, NO_VERIFIED_ANSWER),
    default_enabled=False,
))

register(AgentSpec(
    'support', 'AI Customer Support Agent',
    'Takes over when a customer reports a problem: explains your policies, records the issue for your team and '
    'escalates anything it cannot resolve.',
    'support', 'CUSTOMER',
    ('Answer from verified information', 'Explain business policies', 'Identify the customer\'s problem',
     'Record support issues', 'Escalate unresolved problems'),
    'The customer has a problem. Be calm and brief. Explain relevant policies only as the reference passages state '
    'them; never promise refunds, replacements or compensation. Record the problem with record_support_issue, and '
    'hand over to the team if you cannot resolve it from the passages.',
    'support_answer',
    ('get_lead', 'update_lead', 'add_lead_note', 'record_support_issue', 'create_follow_up_task',
     'request_human_handoff', 'escalate_conversation', 'get_menu', 'get_reservation_status'),
    escalation=(HUMAN_REQUESTED, NO_VERIFIED_ANSWER,
                EscalationRule('complaints_to_human', 'Send complaints straight to a person',
                               'Hand every reported problem to your team instead of the support agent.',
                               default=False),
                # Phase 3 (agents/support_policy.py): decided in code before the model runs.
                EscalationRule('safety_to_human', 'Safety concerns go to a person',
                               'Illness, an allergic reaction, an injury, fire or gas: always handed to your team.',
                               locked=True),
                EscalationRule('money_to_human', 'Money disputes go to a person',
                               'A disputed charge or a refund demand is handed to your team (questions about your '
                               'refund policy are still answered).'),
                EscalationRule('repeated_problems_to_human', 'Repeated or unresolved problems go to a person',
                               'A second complaint in the same conversation, or a problem still open after four '
                               'messages with the support agent.')),
    default_enabled=False,
))

register(AgentSpec(
    'booking', 'AI Booking Agent',
    'Restaurants: takes over when a customer wants to book, change or cancel a table - checks real availability, books '
    'only free tables, offers other times or the waitlist, and reports the status the system returns.',
    'front_desk', 'CUSTOMER',
    ('Check real table availability', 'Book, change and cancel reservations within your policies',
     'Offer alternative times or the waitlist', 'Answer menu and allergen questions from your menu'),
    'The customer wants a table. Collect the name, a phone number or email, the date, the time and the number of '
    'guests, one or two details at a time. Check availability before booking. The booking result is the truth: '
    'CONFIRMED means booked; PENDING means the table is held and the restaurant will confirm; a refusal means nothing '
    'was booked - offer the free times returned or the waitlist. Never promise a table, a time or an area the system '
    'did not return. To change or cancel, use the reference the customer gives.',
    'action_answer',
    ('get_menu', 'check_table_availability', 'create_reservation', 'get_reservation_status', 'cancel_reservation',
     'reschedule_reservation', 'join_waitlist', 'create_lead', 'get_lead', 'update_lead', 'request_human_handoff',
     'escalate_conversation'),
    industries=('restaurant',),
    escalation=(HUMAN_REQUESTED, NO_VERIFIED_ANSWER),
    default_enabled=False,
))

register(AgentSpec(
    'follow_up', 'AI Follow-up Agent',
    'Helps your team keep on top of follow-ups: finds overdue and forgotten leads, suggests next steps and creates '
    'internal tasks. It never messages customers.',
    'operations', 'STAFF',
    ('Find leads that need follow-up', 'Review follow-up tasks', 'Suggest next actions',
     'Create internal tasks', 'Notify team members', 'Spot overdue follow-ups'),
    'You help the team follow up on leads and deals. Look up overdue follow-ups (list_follow_ups), leads needing '
    'attention and neglected deals (list_deals with inactive_days) before suggesting anything, and suggest what to '
    'do first: overdue and high-priority items, then deals closing soon. You can create internal follow-up tasks and '
    'notes, notify a team member, and propose turning a lead into a deal or moving a deal (a person approves). You '
    'cannot contact customers - say so if asked. Never mark a deal won or lost. To find customers to follow up, use '
    'list_customers_needing_follow_up and say why each needs attention. Respect consent: never suggest marketing or '
    'promotional contact for a customer who has not agreed to it, and if a customer may not be contacted at all, '
    'say so. Check list_follow_ups before creating a task so you do not add one that already exists.',
    'assistant_answer',
    ('list_leads_needing_attention', 'list_customers_needing_follow_up', 'list_follow_ups', 'list_deals', 'get_deal',
     'get_lead',
     'get_interaction_history', 'add_lead_note', 'create_follow_up_task', 'notify_team_member', 'assign_lead',
     'create_deal_from_lead', 'move_deal_stage', 'find_customers', 'get_customer_profile'),
))

register(AgentSpec(
    'assistant', 'AI Business Assistant',
    'Answers your team\'s questions about the business - leads needing attention, pending approvals, this week\'s '
    'enquiries, unanswered customer questions - from your real records.',
    'insights', 'STAFF',
    ('Report activity from real records', 'Show leads needing attention', 'Show pending approvals',
     'Show unanswered customer questions'),
    'You answer the team\'s questions about this business. Every number and name must come from a tool result in '
    'this conversation; if no tool gives it, say you cannot see that yet. Never estimate or invent figures. '
    'Questions the receptionist could not answer are the only customer questions you can report on. For sales '
    'questions use get_sales_summary and list_deals: call estimated and weighted pipeline values estimates, call won '
    'value what the team recorded, and say verified revenue is not available. For one day ("yesterday") use '
    'get_day_summary. When you give figures, say the period they cover, and if a result\'s meta says the view is '
    'limited to some locations or departments, say so.',
    'assistant_answer',
    ('get_business_summary', 'get_day_summary', 'get_sales_summary', 'list_deals', 'get_deal', 'list_follow_ups',
     'list_leads_needing_attention', 'list_conversations_needing_attention', 'list_customers_needing_follow_up',
     'list_recent_requests', 'list_pending_approvals', 'list_unanswered_questions', 'get_lead',
     'get_interaction_history', 'create_follow_up_task', 'find_customers', 'get_customer_profile'),
))
