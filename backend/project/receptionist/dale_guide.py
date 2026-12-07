"""
Dale, the in-app LeadGenius guide (AI reliability overhaul, 2026-12).

Dale answers a signed-in user's questions about how to use LeadGenius. It is
not a second AI runtime: it is one task ('product_guide',
ai_registry.PLATFORM_TASK_PROFILES) routed through ai_providers.run, so it
shares the provider chain, approvals, circuit breakers and usage records
with everything else. The deprecated daleai app is not used.

Dale only knows the curated PRODUCT_GUIDE below. It has no tools and no
access to the user's data, so it cannot read or change anything in the
account. Greetings and thanks are answered instantly without a model call.
When no provider answers, the view returns source='unavailable' and the
apps fall back to their scripted answers, so Dale always replies.
"""
import re

from . import ai_providers, tone

MAX_MESSAGE_CHARS = 500
MAX_HISTORY_TURNS = 6
MAX_HISTORY_CHARS = 600
MAX_TOKENS = 350

# Page ids used by the web app (receptionist.html `page`) and the Flutter
# app, with the name the user sees in the menu.
PAGES = {
    'home': 'Home', 'inbox': 'Inbox', 'performance': 'Business performance', 'pipeline': 'Guest enquiries / Lead Pipeline',
    'customers': 'Customers', 'sales': 'Sales', 'follow_ups': 'Follow-ups', 'customer_requests': 'Customer requests',
    'requests': 'Requests', 'restaurant': 'Restaurant', 'orders': 'Orders & kitchen', 'menu': 'Menu',
    'table_requests': 'Table requests', 'leads': 'Leads', 'campaigns': 'Campaigns', 'meetings': 'Meetings',
    'knowledge': 'Knowledge Bases', 'chatbot': 'Chat Bots', 'agents': 'AI Agents', 'setup': 'Business setup',
    'install': 'Install', 'channels': 'Channels', 'customer_page': 'Customer page', 'settings': 'Settings',
    'billing': 'Billing',
}

PRODUCT_GUIDE = """\
WHAT LEADGENIUS IS
LeadGenius gives a business an AI receptionist. It learns about the business from its website and the information the owner adds, answers customers on the website chat and connected channels from that real information, captures leads and requests, and helps the team follow up. Dale is only the guide to the product, not the receptionist itself; the receptionist is set up under Chat Bots and AI Agents.

GETTING STARTED
Add a business from Home. LeadGenius reads (crawls) its website and builds a knowledge base from it. Business setup asks a few questions so only the features the business needs are switched on; answers can be changed at any time. Test the receptionist in the Chat Bots sandbox, then put it on the website from Install.

MENU PAGES
- Home: today's figures for the selected business and things that need attention across your businesses.
- Business performance: combined figures for every business you manage: conversations, leads and how the pipeline is moving. Conversion rate is captured leads divided by total conversations, as a percentage; it is a simple count, not revenue. A conversation is one customer chat from the first message onwards; sandbox test messages do not count.
- Inbox: every customer conversation from the website chat and connected channels. Open one to read it, assign it to a teammate, or press "Take over" so the AI stops replying and you answer yourself; press "Hand back to AI" when done. Channel problems are flagged at the top of the Inbox.
- Lead Pipeline (shown as Guest enquiries for restaurants): every lead the receptionist captured from real conversations. Open a lead to change its stage: New, Contacted, Qualified, Booked, Won or Lost. "No contact info" means the customer left before giving a name, email or phone; the conversation is still there to read.
- Customers: one profile per person, built from their conversations and what the team records, with contact details, history and notes. Details can be added or edited by hand.
- Sales: deals (opportunities with a customer). A deal's value is an estimate until you press "Mark won".
- Follow-ups: calls, emails and tasks the team owes customers. Overdue ones are flagged in the menu. Completing a follow-up only marks the task done; it never closes a deal.
- Customer requests / Requests: enquiries, bookings and service requests from the customer page or taken by the AI receptionist, each with how to reach the customer. A request is not a booking until the team accepts it.
- Restaurant (restaurants only): reservations, walk-ins, the waitlist and the floor. Availability comes from service periods, tables and existing bookings, and the database refuses two overlapping bookings for the same table, so a table is never double-booked.
- Orders & kitchen (restaurants only): orders moving through the kitchen; totals are calculated from the menu. The kitchen screen refreshes about every 5 seconds. There is no online payment: customers pay at the restaurant and staff press "Record payment" on the order.
- Menu and Table requests (restaurants only): the menu with prices, allergens and dietary labels that the receptionist answers from, and table requests to confirm.
- Leads (Outbound): people you add yourself to contact through campaigns. Different from the Lead Pipeline, which fills itself from conversations.
- Campaigns: a sequence of follow-up messages to outbound leads. Messages do not send in the background yet: open Campaigns and press "Check for sends" to send every step that is due.
- Meetings: a simple log of meetings booked through follow-ups. There is no calendar sync.
- Knowledge Bases: what the receptionist knows. "Learn website" crawls up to 8 pages of the site, usually in under a minute; the button shows "Learning..." and a success or error message appears when it finishes. A crawl fails if the site cannot be reached, does not return normal HTML, or times out; the reason shows next to the button and it is safe to try again. Knowledge gaps are real customer questions the information could not answer, grouped by topic; press "Answer" to teach the receptionist or dismiss the gap.
- Chat Bots: name the bot, pick a tone (Friendly, Professional, Casual or Formal), write a greeting, and test in the sandbox before saving. Sandbox messages never create real leads. Nothing goes live until you press Save.
- AI Agents: the AI team. The receptionist talks to every customer, and a specialist (for example sales or support) can take over in the same chat when someone is ready to buy or reports a problem. Customers only ever see the business. There is also an "Ask your team" assistant that answers questions from the business's own records, and an activity log.
- Business setup: tabs for an overview of setup progress, your workspace answers, business details (including location), what the receptionist knows, and which features are on.
- Install: puts the receptionist on the real website. Paste the website address; WordPress and Webflow connect in a few clicks, any other site gets one short snippet to paste. No coding needed.
- Channels: connect your own email, SMS, WhatsApp, Instagram or Facebook Messenger accounts so customers can reach you there, and set opening hours. Website chat needs no connection. A channel only shows as working after a real message has been received and sent on it.
- Customer page: a public page where customers see what you offer, send enquiries and requests, and follow up on them. Tabs: Page & details, Branding & links, Customer options, Catalogue, Public information, Analytics. Nothing is public until it is published, only items marked public are shown, and only the owner or an admin can publish.
- Settings (bottom of the menu): account, security, team members and notifications. Invite teammates by email; what they can see and change depends on the role and access you give them.
- Billing (bottom of the menu): the current plan, usage, and what each plan includes. Dale cannot see your billing details.
- Log out is the red button at the top right.

HOW THE RECEPTIONIST BEHAVES
It answers only from the business's information and does not guess. When it cannot answer, it tells the customer it has passed the question to the team, the question appears as a knowledge gap, and the customer can leave contact details. When a customer asks for a person, the conversation is handed to the team in the Inbox. Bookings and appointments it takes are requests until the team confirms them, unless the restaurant has automatic confirmation switched on.
"""

SYSTEM_PROMPT = """You are Dale, the friendly in-app guide for LeadGenius, a business software product. You help the signed-in user understand how to use LeadGenius.

Rules:
- Answer only from the LEADGENIUS GUIDE below. If the guide does not cover the question, say you are not sure and suggest the page most likely to help, or say they can check Settings or Billing. Never invent features, buttons, prices, limits or integrations, and only name buttons and steps the guide names.
- You cannot see or change anything in the user's account (their leads, messages, settings or billing). Never claim to have done something or looked something up.
- Keep answers short: one to four sentences, plain text, no markdown headings or tables. Name the page and button to use.
- If the user writes in another language, answer in that language.
- If asked about something unrelated to LeadGenius, briefly say you can only help with LeadGenius.

The user is currently on the "{page}" page.

LEADGENIUS GUIDE
{guide}"""

_GREETING_REPLY = "Hi, I'm Dale. Ask me how anything in LeadGenius works, or where to find something."
_REPLIES = {
    'hi_reply': _GREETING_REPLY,
    'wellbeing': "I'm doing well, thanks for asking! What would you like to know about LeadGenius?",
    'thanks': "You're welcome! Ask me anything else about LeadGenius whenever you like.",
    'bye': "Bye for now! I'm here whenever you need help with LeadGenius.",
    'ack': "Great. Anything else you'd like to know about LeadGenius?",
}
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
_MARKDOWN = re.compile(r'\*\*|__|^#+\s*', re.MULTILINE)


def _clean(text, limit):
    return _CONTROL.sub('', str(text or '')).strip()[:limit]


def _history(raw):
    """Last few valid turns from the client. Only user/assistant text is
    kept, so a client cannot inject a system message."""
    turns = []
    for item in (raw if isinstance(raw, list) else [])[-MAX_HISTORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        role = {'user': 'user', 'dale': 'assistant', 'assistant': 'assistant'}.get(item.get('role'))
        text = _clean(item.get('text') or item.get('content'), MAX_HISTORY_CHARS)
        if role and text:
            turns.append({'role': role, 'content': text})
    return turns


def answer(message, *, page='', history=None, tenant=None):
    """{'reply', 'source'}: source is 'instant' (greeting, no model call),
    'ai', or 'unavailable' (reply None; the app uses its scripted answer)."""
    message = _clean(message, MAX_MESSAGE_CHARS)
    turns = _history(history)
    kind = tone.smalltalk_kind(message, turns, names=('Dale',))
    if kind in _REPLIES:
        return {'reply': _REPLIES[kind], 'source': 'instant'}
    system = SYSTEM_PROMPT.format(page=PAGES.get(page, 'Home'), guide=PRODUCT_GUIDE)
    messages = [{'role': 'system', 'content': system}, *turns, {'role': 'user', 'content': message}]
    result = ai_providers.run('product_guide', messages, MAX_TOKENS, tenant=tenant, temperature=0.2)
    # Both apps show plain text, so strip the bold and heading marks models add.
    text = _MARKDOWN.sub('', result.text or '').strip()
    if not text:
        return {'reply': None, 'source': 'unavailable'}
    return {'reply': text, 'source': 'ai'}
