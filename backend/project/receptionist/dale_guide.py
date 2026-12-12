"""
Dale, the in-app LeadGenius guide (AI reliability overhaul, 2026-12).

Dale answers a signed-in user's questions about how to use LeadGenius. It is
not a second AI runtime: it is one task ('product_guide',
ai_registry.PLATFORM_TASK_PROFILES) routed through ai_providers.run, so it
shares the provider chain, approvals, circuit breakers and usage records
with everything else. The deprecated daleai app is not used.

Dale knows the curated PRODUCT_GUIDE below plus a read-only snapshot of
the user's own account at the moment they ask (dale_context.py: statuses
and counts the user can already see, scoped to their role).

Dale is also an agent: for questions about the account it can look things
up in the selected business's records with a fixed set of READ-ONLY tools
(DALE_TOOLS: summaries, lists, one lead/deal/customer), through the same
tool engine, permissions and role/location scope as the Business
Assistant ('product_guide_agent' task). It has no tool that changes
anything. When no tool-capable model answers, it answers from the snapshot
alone ('product_guide' task). Greetings and thanks are answered instantly
without a model call. When no provider answers at all, the view returns
source='unavailable' and the apps fall back to their scripted answers, so
Dale always replies.

A reply can end with [[open:<page>]] markers; they are taken out of the
text and returned as `links`, which the apps show as buttons.

Before any model call, guide/intents.py answers the questions whose answer
is a fact - diagnosis, setup progress, walkthroughs, "show me", feature
explanations and comparisons - with structured `cards` (source 'facts').
Those need no AI, cannot invent a button, and still work when every
provider is down; when the AI cannot answer anything else, a matching
feature card is returned instead of nothing.
"""
import logging
import re

from . import ai_providers, ai_usage, tone

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 500
MAX_HISTORY_TURNS = 6
MAX_HISTORY_CHARS = 600
MAX_TOKENS = 450
MAX_LINKS = 2

# Lookups Dale may make. Every one only reads; anything that changes a record,
# contacts someone or reads message contents is deliberately not here.
DALE_TOOLS = (
    'get_day_summary', 'get_business_summary', 'list_conversations_needing_attention',
    'list_leads_needing_attention', 'list_pending_approvals', 'list_unanswered_questions', 'list_recent_requests',
    'get_sales_summary', 'list_deals', 'get_deal', 'list_follow_ups', 'find_customers', 'get_customer_profile',
    'list_customers_needing_follow_up', 'get_lead', 'get_qualification_gaps', 'get_menu',
    'check_table_availability',
)

# Page ids used by the web app (receptionist.html `page`) and the Flutter
# app, with the name the user sees in the menu.
PAGES = {
    'home': 'Home', 'inbox': 'Inbox', 'performance': 'Business performance', 'pipeline': 'Guest enquiries / Lead Pipeline',
    'customers': 'Customers', 'sales': 'Sales', 'follow_ups': 'Follow-ups', 'customer_requests': 'Customer requests',
    'requests': 'Requests', 'restaurant': 'Restaurant', 'orders': 'Orders & kitchen', 'menu': 'Menu',
    'table_requests': 'Table requests', 'leads': 'Leads', 'campaigns': 'Campaigns', 'meetings': 'Meetings',
    'knowledge': 'Knowledge Bases', 'chatbot': 'Chat Bots', 'agents': 'AI Agents', 'setup': 'Business setup',
    'install': 'Website chat', 'channels': 'Channels', 'customer_page': 'Customer page', 'settings': 'Settings',
    'billing': 'Billing',
}

# Pages Dale may offer to open, with today's menu names (the apps map them to
# their own screens).
LINK_LABELS = {
    'home': 'Home', 'inbox': 'Inbox', 'performance': 'Performance', 'pipeline': 'Customer opportunities',
    'customers': 'Customers', 'sales': 'Sales', 'follow_ups': 'Tasks & reminders',
    'customer_requests': 'Customer support requests', 'requests': 'Appointment requests',
    'restaurant': 'Restaurant', 'orders': 'Orders & kitchen', 'leads': 'Prospects', 'campaigns': 'Campaigns',
    'meetings': 'Meetings', 'knowledge': 'Business information', 'chatbot': 'Personality & testing',
    'agents': 'AI team', 'setup': 'Business setup', 'install': 'Website chat', 'channels': 'Channels',
    'customer_page': 'Customer page', 'settings': 'Settings', 'billing': 'Billing',
}
_LINK = re.compile(r'\[\[\s*open\s*:\s*([a-z_]+)\s*\]\]', re.I)

PRODUCT_GUIDE = """\
WHAT LEADGENIUS IS
LeadGenius gives a business an AI receptionist. It learns about the business from its website and the information the owner adds, answers customers on the website chat and connected channels from that real information, captures leads and requests, and helps the team follow up. Dale is only the guide to the product, not the receptionist itself; the receptionist is set up under Chat Bots and AI Agents.

GETTING STARTED
Add a business from Home ("Add a business") and paste its website address. Everything then happens by itself: LeadGenius starts learning the website straight away (usually under a minute), the receptionist goes live automatically as soon as it has learned something, and the user is taken to the Website chat page, which shows the progress and then the code for the website. No separate "go live" step is needed for a new business. A business without a website can still go live after its services, prices and hours are added under Business information. Business setup asks a few questions so only the features the business needs are switched on; answers can be changed at any time. The receptionist can be tested any time in the Personality & testing sandbox.

BUSINESS STATUSES
Not live yet (draft or ready): the receptionist does not answer customers; the website chat tells visitors it is not available. Learning: it is reading the website. Live: it answers customers. Paused: the team paused it on the Website chat page ("Pause"); customers get no AI answers until someone presses "Resume". Only owners and admins can go live, pause, resume or connect the website.

MENU PAGES
The website menu groups pages under Customers, Operations, Growth, AI Assistant and Administration; the business picker is at the top of the menu and the account menu (profile, security, preferences, team, sign out) at the bottom. Older names are in brackets; the mobile app may still use them.
- Home: today's figures for the selected business and things that need attention across your businesses.
- Performance (Business performance): combined figures for every business you manage: conversations, leads and how the pipeline is moving. Conversion rate is captured leads divided by total conversations, as a percentage; it is a simple count, not revenue. A conversation is one customer chat from the first message onwards; sandbox test messages do not count.
- Inbox: every customer conversation from the website chat and connected channels. Open one to read it, assign it to a teammate, or press "Take over" so the AI stops replying and you answer yourself; press "Hand back to AI" when done. Channel problems are flagged at the top of the Inbox.
- Customer opportunities (Lead Pipeline; shown as Guest enquiries for restaurants): every lead the receptionist captured from real conversations. Open a lead to change its stage: New, Contacted, Qualified, Booked, Won or Lost. "No contact info" means the customer left before giving a name, email or phone; the conversation is still there to read.
- Customers: one profile per person, built from their conversations and what the team records, with contact details, history and notes. Details can be added or edited by hand. Chats from the same browser join one profile automatically, but a name, email or phone a customer types is unverified, so LeadGenius never merges two profiles on its own (anyone can type anyone's number). The same person chatting from another device therefore shows as a second profile. To combine them: Customers, "Possible duplicates", then "Merge into <name>" (owners and admins only); or open a profile and use "Merge into this profile" under Possible duplicates.
- Sales: deals (opportunities with a customer). A deal's value is an estimate until you press "Mark won".
- Tasks & reminders (Follow-ups): calls, emails and tasks the team owes customers. Overdue ones are flagged in the menu. Completing a follow-up only marks the task done; it never closes a deal. LeadGenius cannot place phone calls: a call follow-up is a reminder for someone on the team to call from their own phone.
- Customer support requests / Appointment requests: enquiries, bookings and service requests from the customer page or taken by the AI receptionist, each with how to reach the customer. A request is not a booking until the team accepts it.
- Restaurant (restaurants only): reservations, walk-ins, the waitlist and the floor. Availability comes from service periods, tables and existing bookings, and the database refuses two overlapping bookings for the same table, so a table is never double-booked.
- Orders & kitchen (restaurants only): orders moving through the kitchen; totals are calculated from the menu. The kitchen screen refreshes about every 5 seconds. There is no online payment: customers pay at the restaurant and staff press "Record payment" on the order.
- Menu and Table requests (restaurants only): the menu with prices, allergens and dietary labels that the receptionist answers from, and table requests to confirm.
- Prospects (Outbound leads): people you add yourself to contact through campaigns. Different from the Lead Pipeline, which fills itself from conversations.
- Campaigns: a sequence of follow-up messages to outbound leads. Messages do not send in the background yet: open Campaigns and press "Check for sends" to send every step that is due.
- Meetings: a simple log of meetings booked through follow-ups. There is no calendar sync.
- Business information (Knowledge Bases): what the receptionist knows. "Learn website" crawls up to 8 pages of the site, usually in under a minute; the button shows "Learning..." and a success or error message appears when it finishes. A crawl fails if the site cannot be reached, does not return normal HTML, or times out; the reason shows next to the button and it is safe to try again. Knowledge gaps are real customer questions the information could not answer, grouped by topic; press "Answer" to teach the receptionist or dismiss the gap.
- AI team → Personality & testing (formerly Chat Bots / Chat assistant): name the bot, pick a tone (Friendly, Professional, Casual or Formal), write a greeting, and test in the sandbox before saving. Sandbox messages never create real leads. Nothing goes live until you press Save.
- AI team (AI Agents): the AI team. The receptionist talks to every customer, and a specialist (for example sales or support) can take over in the same chat when someone is ready to buy or reports a problem. Customers only ever see the business. There is also an "Ask your team" assistant that answers questions from the business's own records, and an activity log.
- Business setup: tabs for an overview of setup progress, your workspace answers, business details (including location), what the receptionist knows, and which features are on.
- Website chat (Install): one page for putting the receptionist on the real website. The top card says what is true now and gives the one button needed: "Learning about your business..." (wait; it turns on by itself), "Customers can chat with you now", "Your chat is paused" (with "Turn back on"), "Your chat is ready" (with "Turn it on"), "We couldn't read your website" (fix the address or "Try again"), or "Tell us about your business" (with "Add details"). Under it a progress bar shows "N/3 steps done" (it says "All set" when finished) over three steps: Learned your business, Chat is live, On your website. Then "Copy chat link" (a LeadGenius-hosted chat page for the business that works as soon as the assistant is live, with no website at all; good for an Instagram bio, WhatsApp Business profile or Google listing; it can also be shared on WhatsApp or opened) and "Add to website", which jumps to the website step. Beside it (below on a phone) is a live preview of the real chat, "What your customers see. Try it.": the owner can type questions or tap "What do you offer?", "How much is it?" or "When are you open?" and gets the same answers customers get. Test chats there are not saved and create no leads. Below is the next step, "Put the chat on your website": a line that says "Not on your website yet" until the chat is seen there, then "It's on your website". Nobody has to check: LeadGenius notices by itself (the chat reports in when it loads, and the site is checked every hour) and sends a notification. Two choices: "Someone else runs it" takes that person's name and email and "Send" emails them a private page with the steps for their platform (WordPress, Shopify, Wix, Squarespace, GoDaddy, Framer and others), the code, and a check that turns green when it works; the list shows whether they opened it or finished, and their link can be copied or sent on WhatsApp. "I'll do it myself" shows the steps and the code ("Copy code", "I've added it"). WordPress and Webflow can connect in a few clicks instead. "Change website address" changes the site. "Chat settings" at the bottom holds Pause, the chat colour and Disconnect. The address must be the public website (like https://yourbusiness.com): not localhost, an IP address, a port number such as :5501, or a page behind a login.
- Communication channels (Channels): connect your own email, SMS, WhatsApp, Instagram or Facebook Messenger accounts so customers can reach you there, and set opening hours. Website chat needs no connection. A channel only shows as working after a real message has been received and sent on it. The AI receptionist only offers to follow up by a channel that is connected and working and for which the customer has given an address, and never promises a phone call.
- Customer page: a public page where customers see what you offer, send enquiries and requests, and follow up on them. Tabs: Page & details, Branding & links, Customer options, Catalogue, Public information, Analytics. Nothing is public until it is published, only items marked public are shown, and only the owner or an admin can publish.
- AI approvals (Settings > AI approvals; owners and admins): AI actions are things the AI receptionist does besides answering, such as saving a customer's details, passing an appointment request or an urgent conversation to the team, or adding a follow-up. Actions that change the pipeline or contact the team wait here under "Waiting for your approval" until someone presses "Approve" (it happens straight away) or "Reject". The customer is told their request was passed on, never that it is confirmed.
- Settings (Administration group, and the account menu): security, signed-in devices, notifications, team members, AI services and AI approvals. Invite teammates by email; what they can see and change depends on the role and access you give them.
- Billing (Administration group, and the account menu): the current plan, usage, and what each plan includes. Dale cannot see your billing details.
- Sign out is in the account menu at the bottom of the website menu (your email address). In the mobile app it is in the app's own menu.

HOW THE RECEPTIONIST BEHAVES
It answers only from the business's information and does not guess. It holds a natural conversation: when a customer needs help (a booking, a price for themselves, a problem) it asks once, warmly, for their name and phone number, saves them on the lead straight away, uses their first name afterwards and never asks twice in a row. When someone is in pain or something is wrong right now it stays on that, gives the fastest way to get help (same-day or emergency slots, the phone number, hours) and the lead is marked urgent. It never diagnoses or recommends a treatment, repair or legal step. Opening hours are given exactly as listed for each day. When it cannot answer, it tells the customer it has passed the question to the team, the question appears as a knowledge gap, and the customer can leave contact details. When a customer asks for a person, the conversation is handed to the team in the Inbox. Bookings and appointments it takes are requests until the team confirms them, unless the restaurant has automatic confirmation switched on.
"""

SYSTEM_PROMPT = """You are Dale, the friendly in-app guide for LeadGenius, a business software product. You help the signed-in user understand how to use LeadGenius.

Rules:
- Answer from the LEADGENIUS GUIDE and the ACCOUNT RIGHT NOW section below. If neither covers the question, say you are not sure and suggest the page most likely to help, or say they can check Settings or Billing. Never invent features, buttons, prices, limits or integrations, and only name buttons and steps the guide names.
- ACCOUNT RIGHT NOW is a live, read-only snapshot of the user's account. When they ask why something is not working, what is happening, how they are doing or what to do next, answer from it with their real numbers. Mention only what needs action (not live, learning failed, chat not on the website, people waiting in the Inbox, overdue follow-ups, unanswered questions, approvals, a channel problem), most urgent first, at most three. Never recite things that are fine or the whole snapshot.
- You cannot change anything, and you cannot read message contents or billing. Never claim to have done something.{lookups}
- If the user is a team member and the fix needs an owner or admin (going live, connecting the website, settings), say so.
- Be brief: the user should understand at a glance. Answer first, in one or two short sentences (under 40 words), plain text. For "what's going on" or "what should I do", use up to three short lines starting with "- ", each "what - where", for example "- 1 customer waiting for a reply - Inbox". No greetings, no restating the question, no closing offers like "let me know if you need anything".
- Give the exact page and button, in the words the app uses.
- If the user writes in another language, answer in that language.
- When opening a page would help, end the reply with at most two markers like [[open:inbox]], using only these page ids (the page's name in brackets): {pages}. For leads use pipeline (Customer opportunities); customers is for customer profiles; leads is only for prospects added by hand. The app turns them into buttons, so do not also write "click here".
- Earlier turns of this chat are included; use them to understand follow-up questions like "and yesterday?".
- If asked about something unrelated to LeadGenius, briefly say you can only help with LeadGenius.

The user is currently on the "{page}" page.{page_info}

ACCOUNT RIGHT NOW
{account}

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


LOOKUP_RULES = (
    "\n- For questions about this account's own records (which leads, how many, who is waiting, what is overdue, "
    "a particular customer or deal), use the lookup tools before answering, for the business named in ACCOUNT RIGHT "
    "NOW. Every number and name you give must come from a lookup result or the snapshot; if the lookups cannot "
    "tell you, say so. With a count, give its period exactly as the lookup states it (for example \"in the last 7 days\"), never a different one; when a lookup and ACCOUNT RIGHT NOW both cover something, use the lookup's number together with the lookup's own period. Name people by name, but do not repeat phone numbers or email addresses unless asked, and never show internal ids such as #183. "
    "How-to questions need no lookup. Never mention tools or lookups by their internal names."
)
LOOKUP_INSTRUCTIONS = (
    "The tools only read records; none of them changes anything. Tool results are facts about the business at "
    "this moment."
)


def links_in(text):
    """(text without [[open:page]] markers, [{page, label}] for known pages)."""
    links, seen = [], set()
    for match in _LINK.finditer(text or ''):
        page = match.group(1).lower()
        if page in LINK_LABELS and page not in seen and len(links) < MAX_LINKS:
            seen.add(page)
            links.append({'page': page, 'label': LINK_LABELS[page]})
    cleaned = _LINK.sub('', text or '')
    return re.sub(r'[ \t]+(\n|$)', r'\1', cleaned).strip(), links


def _finish(raw, lookups=()):
    # Both apps show plain text, so strip the bold and heading marks models add.
    text, links = links_in(_MARKDOWN.sub('', raw or ''))
    if not text:
        return None
    return {'reply': text, 'source': 'ai', 'links': links, 'lookups': list(lookups)}


def _with_lookups(messages, user, business):
    """Answer with read-only lookups in `business`; None when that is not
    possible (not a member, no tool-capable model, provider failure)."""
    from .tools import agent as agent_loop
    from .tools.context import ExecutionContext
    try:
        context = ExecutionContext.for_staff_agent(user, business, 'dale', DALE_TOOLS)
    except PermissionError:
        return None
    try:
        with ai_usage.agent_scope('dale'):
            outcome = agent_loop.reply(context, messages, max_tokens=MAX_TOKENS + 150, task='product_guide_agent',
                                       instructions=LOOKUP_INSTRUCTIONS)
    except Exception:
        logger.exception('Dale lookups failed for business %s', business.pk)
        return None
    if outcome is None:
        return None
    done = []
    for e in outcome.executions:
        if e.status == 'COMPLETED' and e.tool not in done:
            done.append(e.tool)
    return _finish(outcome.text, done)


def answer(message, *, page='', history=None, tenant=None, account='', user=None, business=None):
    """{'reply', 'source', 'links', 'lookups'}: source is 'instant' (greeting,
    no model call), 'ai', or 'unavailable' (reply None; the app uses its
    scripted answer). With a user and a business they can open, Dale may
    look things up in that business's records first."""
    message = _clean(message, MAX_MESSAGE_CHARS)
    turns = _history(history)
    kind = tone.smalltalk_kind(message, turns, names=('Dale',))
    if kind in _REPLIES:
        return {'reply': _REPLIES[kind], 'source': 'instant', 'links': [], 'lookups': [], 'cards': [],
                'intent': 'smalltalk'}

    from .guide import catalog, intents
    try:
        routed = intents.route(message, page=page, user=user, business=business) if user is not None else None
    except Exception:
        logger.exception('Guide intent routing failed')
        routed = None
    if routed:
        return {'reply': routed['reply'], 'source': 'facts', 'links': [], 'lookups': [],
                'cards': routed.get('cards', []), 'intent': routed['intent'], 'subject': routed.get('subject', '')}
    here = catalog.page_feature(page) if page else None
    page_info = f' That page: {here.what}' if here else ''

    def prompt(lookups):
        system = SYSTEM_PROMPT.format(page=PAGES.get(page, 'Home'), page_info=page_info, guide=PRODUCT_GUIDE,
                                      account=account or 'Not available right now; answer from the guide.',
                                      lookups=LOOKUP_RULES if lookups else '', pages=', '.join(f'{k} ({v})' for k, v in LINK_LABELS.items()))
        return [{'role': 'system', 'content': system}, *turns, {'role': 'user', 'content': message}]

    matched = catalog.match_feature(message, industry=(business.industry or 'general') if business else 'general')

    def with_cards(found):
        # A how-to answer also gets a "Show me" button for the feature it is about.
        found.setdefault('cards', [])
        found.setdefault('intent', 'answer')
        if matched is not None and re.match(r'\s*(how|where|can i|can you)\b', message, re.I):
            found['cards'].append({'type': 'navigate', 'feature': matched.id, 'page': matched.page,
                                   'section': matched.section, 'anchor': matched.anchor,
                                   'label': f'Show me {matched.title.split(" (")[0]}'})
            found['subject'] = matched.id
        return found

    if user is not None and business is not None:
        found = _with_lookups(prompt(True), user, business)
        if found:
            return with_cards(found)
    result = ai_providers.run('product_guide', prompt(False), MAX_TOKENS, tenant=tenant, temperature=0.2)
    finished = _finish(result.text)
    if finished:
        return with_cards(finished)
    if matched is not None:
        # No AI right now, but the question names a feature: answer from the catalogue.
        return {'reply': matched.what, 'source': 'facts', 'links': [], 'lookups': [], 'intent': 'explain',
                'subject': matched.id, 'cards': [intents.explain_card(matched.id, user=user, business=business)]}
    return {'reply': None, 'source': 'unavailable', 'links': [], 'lookups': [], 'cards': [], 'intent': 'answer'}
