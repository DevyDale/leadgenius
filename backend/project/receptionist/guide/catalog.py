"""
Product Knowledge and Navigation for the guide: one structured description
of every LeadGenius feature the apps actually have.

Each feature names:
  page     the page id both apps use (receptionist.html `page`, Flutter
           daleTabFor / guide routes), which is also the navigation target;
  section  an optional sub-view of that page the apps open first
           (e.g. the "Added by you" tab of Business information);
  anchor   an optional on-screen element: `data-guide="<anchor>"` on the
           web, a GuideTarget('<anchor>') in Flutter. The spotlight only
           highlights an element that is really there; when it is not on
           screen the apps say so instead of guessing a position.

Wording follows the app's own labels (dale_guide.PRODUCT_GUIDE is the prose
version the AI answers from). Nothing here may describe a button or setting
the apps do not have: test_guide.CatalogTests checks every anchor is
present in the web page.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    page: str
    what: str                      # what it is, one or two plain sentences
    why: str = ''                  # why it matters
    how: tuple = ()                # how to use it, short steps
    notes: tuple = ()              # what to know before using it
    section: str = ''
    anchor: str = ''
    managers_only: bool = False    # changing it needs an owner or admin
    capability: str = ''           # plan capability it needs, if any
    industry: str = ''             # 'restaurant' when only restaurants have it
    keywords: tuple = ()
    related: tuple = ()

    def as_dict(self):
        return {
            'id': self.id, 'title': self.title, 'page': self.page, 'section': self.section,
            'anchor': self.anchor, 'what': self.what, 'why': self.why, 'how': list(self.how),
            'notes': list(self.notes), 'managers_only': self.managers_only, 'related': list(self.related),
        }


F = Feature
FEATURES = {f.id: f for f in [
    # ── everyday work ────────────────────────────────────────────────
    F('home', 'Home', 'home',
      "Today's figures for the selected business and the things waiting for you across your businesses.",
      why='It is the quickest way to see what needs you right now.',
      how=('Read the "Needs you" items first: each one opens the place to deal with it.',
           'Switch business with the picker at the top of the menu.'),
      anchor='home.attention', keywords=('home', 'dashboard', 'today', 'overview', 'start page')),
    F('inbox', 'Inbox', 'inbox',
      'Every customer conversation from the website chat and connected channels, in one list.',
      why='This is where you see what customers asked and step in when they need a person.',
      how=('Open a conversation to read it.', 'Assign it to a teammate, or press "Take over" to answer yourself.',
           'Press "Hand back to AI" when you are done.'),
      notes=('While you have taken over, the AI does not reply in that conversation.',),
      anchor='inbox.list', capability='inbox', keywords=('inbox', 'conversation', 'conversations', 'chats', 'messages',
                                                         'enquiries', 'enquiry', 'reply to customer'),
      related=('take_over',)),
    F('take_over', 'Take over a conversation', 'inbox',
      '"Take over" stops the AI replying in one conversation so a person can answer.',
      why='Use it when a customer needs a human: a complaint, a special request, a sale to close.',
      how=('Open the conversation in the Inbox.', 'Press "Take over" and type your reply.',
           'Press "Hand back to AI" when finished.'),
      capability='inbox', keywords=('take over', 'takeover', 'human', 'answer myself', 'reply myself', 'hand back'),
      related=('inbox',)),
    F('performance', 'Performance (analytics)', 'performance',
      'Combined figures for every business you manage: conversations, leads and how the pipeline is moving.',
      why='It shows whether the receptionist is turning chats into customers.',
      how=('Choose the period at the top.', 'Compare conversations with captured leads.'),
      notes=('A conversation is one customer chat from its first message; sandbox tests do not count.',
             'Conversion rate is captured leads divided by conversations, as a percentage. It is a count, not revenue.'),
      anchor='performance.metrics', keywords=('performance', 'analytics', 'reports', 'metrics', 'statistics', 'stats',
                                              'conversion', 'conversion rate', 'numbers', 'figures')),
    F('pipeline', 'Customer opportunities (Lead pipeline)', 'pipeline',
      'Every lead the receptionist captured from real conversations, by stage.',
      why='Leads are people who want something from you; moving them along is how they become customers.',
      how=('Open a lead to see what they asked.', 'Change its stage: New, Contacted, Qualified, Booked, Won or Lost.'),
      notes=('"No contact info" means the customer left before giving a name, email or phone. '
             'The conversation is still there to read.',),
      anchor='pipeline.board', capability='lead_management',
      keywords=('lead', 'leads', 'pipeline', 'opportunities', 'guest enquiries', 'stage', 'stages')),
    F('customers', 'Customers', 'customers',
      'One profile per person, built from their conversations and what your team records.',
      why='You see a customer\'s whole history before you reply.',
      how=('Search or open a profile.', 'Add or edit details by hand.',
           'Combine two profiles of the same person with "Possible duplicates" then "Merge".'),
      notes=('LeadGenius never merges profiles on its own: a name or phone a customer types is not verified.',
             'Only owners and admins can merge.'),
      anchor='customers.list', keywords=('customer', 'customers', 'profile', 'profiles', 'duplicate', 'merge',
                                         'contact details')),
    F('follow_ups', 'Tasks & reminders', 'follow_ups',
      'Calls, emails and tasks your team owes customers. Overdue ones are flagged in the menu.',
      how=('Open a task to see who it is for.', 'Mark it done when you have finished it.'),
      notes=('Completing a task never closes a deal.',
             'LeadGenius cannot place phone calls: a call task is a reminder to call from your own phone.'),
      anchor='follow_ups.list', capability='follow_ups',
      keywords=('follow up', 'follow-up', 'follow ups', 'tasks', 'reminders', 'overdue', 'call back')),
    F('sales', 'Sales', 'sales',
      'Deals: opportunities with a customer, on a board by stage.',
      notes=('A deal\'s value is an estimate until you press "Mark won".',),
      capability='deal_management', keywords=('sales', 'deal', 'deals', 'mark won', 'revenue')),
    F('customer_requests', 'Customer support requests', 'customer_requests',
      'Enquiries and service requests from your customer page or taken by the receptionist.',
      notes=('A request is not a booking until your team accepts it.',),
      keywords=('support request', 'customer request', 'requests', 'service request')),
    F('requests', 'Appointment requests', 'requests',
      'Booking and appointment requests the receptionist took, each with how to reach the customer.',
      notes=('A request is not confirmed until your team accepts it.',),
      keywords=('appointment', 'appointments', 'booking', 'bookings', 'book')),
    F('restaurant', 'Restaurant', 'restaurant',
      'Reservations, walk-ins, the waitlist and the floor.',
      notes=('Availability comes from your service periods, tables and existing bookings; a table is never '
             'double-booked.',),
      industry='restaurant', keywords=('reservation', 'reservations', 'tables', 'walk-in', 'waitlist', 'floor')),
    F('orders', 'Orders & kitchen', 'orders',
      'Orders moving through the kitchen; totals come from your menu.',
      notes=('There is no online payment: customers pay at the restaurant and staff press "Record payment".',),
      industry='restaurant', keywords=('order', 'orders', 'kitchen', 'record payment')),
    F('campaigns', 'Campaigns', 'campaigns',
      'A sequence of follow-up messages to prospects you added yourself.',
      notes=('Messages do not send in the background yet: open Campaigns and press "Check for sends".',),
      capability='outbound_prospecting', keywords=('campaign', 'campaigns', 'sequence', 'outbound', 'prospects')),

    # ── what the AI knows ────────────────────────────────────────────
    F('knowledge', 'Business information (Knowledge centre)', 'knowledge',
      'Everything your receptionist knows: what it learned from your website, what you added yourself, '
      'and documents.',
      why='The receptionist only answers from this, so the better it is, the better the answers.',
      how=('"Added by you" holds your own information: services, prices, hours, policies, questions and answers.',
           '"Website" shows what was learned from your site.',
           '"Unanswered" lists real customer questions it could not answer.'),
      notes=('The receptionist never guesses: if the answer is not here, it passes the question to your team.',),
      anchor='knowledge.tabs', keywords=('knowledge', 'knowledge centre', 'knowledge center', 'knowledge base',
                                         'business information', 'what the ai knows', 'information'),
      related=('business_entries', 'opening_hours', 'knowledge_gaps', 'learn_website', 'trust_settings')),
    F('business_entries', 'Add business information', 'knowledge',
      'Information you type in yourself: services, products, prices, opening hours, policies, delivery, '
      'locations and questions with answers.',
      why='Anything your website does not say clearly, add here and the receptionist uses it straight away.',
      how=('Open Business information, then "Added by you".', 'Press "Add information".',
           'Choose the type of information, fill it in and save.'),
      section='entries', anchor='knowledge.add',
      keywords=('add information', 'business info', 'services', 'prices', 'pricing', 'faq', 'policy', 'policies',
                'products'), related=('knowledge', 'opening_hours')),
    F('opening_hours', 'Opening hours', 'knowledge',
      'Your opening hours for each day, kept as business information the receptionist answers from.',
      why='"When are you open?" is one of the most common customer questions.',
      how=('Open Business information, then "Added by you".', 'Press "Add information".',
           'Choose "Opening hours" as the type, set each day and save.'),
      notes=('The receptionist gives the hours exactly as listed for each day.',
             'Channel opening hours (when messages are answered) are a separate setting under Channels.'),
      section='entries', anchor='knowledge.add',
      keywords=('opening hours', 'hours', 'open', 'closing time', 'business hours', 'when are you open'),
      related=('business_entries',)),
    F('knowledge_gaps', 'Unanswered customer questions', 'knowledge',
      'Real questions customers asked that your information could not answer, grouped by topic.',
      why='Answering one teaches the receptionist, so the next customer gets an answer.',
      how=('Open Business information, then "Unanswered".', 'Press "Answer", type the answer and save, '
                                                           'or "Dismiss" to hide it.'),
      section='gaps', anchor='knowledge.tabs',
      keywords=('knowledge gap', 'gaps', 'unanswered', 'couldn\'t answer', 'could not answer', 'questions it missed')),
    F('learn_website', 'Learn your website', 'knowledge',
      'Reads up to 8 pages of your website so the receptionist can answer from them.',
      how=('Open Business information, then "Website".', 'Check the website address and press "Learn website" '
                                                        '("Refresh knowledge" once it has learned).'),
      notes=('It usually takes under a minute.',
             'It fails if the site cannot be reached, does not return normal web pages, or times out; '
             'the reason shows next to the button and it is safe to try again.',
             'Only an owner or admin can change the website address.'),
      section='website', anchor='knowledge.website',
      keywords=('learn website', 'crawl', 'crawling', 'refresh knowledge', 'website address', 'read my website',
                'retrain')),
    F('trust_settings', 'Trust settings', 'knowledge',
      'How long information stays trusted before it is flagged "possibly outdated", and whether answers prefer '
      'what you verified.',
      how=('Open Business information and press "Trust settings".',), managers_only=True,
      anchor='knowledge.trust', keywords=('trust settings', 'outdated', 'verified', 'verify information',
                                          'conflict', 'disagree')),

    # ── the AI assistant ─────────────────────────────────────────────
    F('personality', 'Personality & testing', 'chatbot',
      'Your receptionist\'s name, tone (Friendly, Professional, Casual or Formal) and the greeting customers see, '
      'with a sandbox to test it.',
      why='It is how your business sounds to every customer.',
      how=('Open AI team, then "Personality".', 'Set the name, tone and greeting.',
           'Try questions in the test chat, then press Save.'),
      notes=('Sandbox messages never create real leads.', 'Nothing changes for customers until you press Save.'),
      anchor='chatbot.personality', keywords=('personality', 'tone', 'greeting', 'bot name', 'chatbot', 'chat bot',
                                              'sandbox', 'test the bot', 'test my assistant', 'assistant name')),
    F('ai_team', 'AI team', 'agents',
      'Your AI receptionist plus specialists (for example sales or support) that take over in the same chat '
      'when a customer is ready to buy or has a problem. Customers only ever see your business.',
      why='Each specialist follows your instructions for its kind of conversation.',
      how=('Open AI team.', 'Choose an agent to see what it does.',
           'Under "Responsibilities, instructions and permissions" write its instructions and save.'),
      notes=('Only owners and admins can change agents.',),
      anchor='agents.team', keywords=('ai team', 'agents', 'agent', 'specialist', 'sales agent', 'support agent'),
      related=('ai_instructions',)),
    F('ai_instructions', 'AI instructions', 'agents',
      'Your own instructions for an AI agent: what to say, what to avoid, how to handle your kind of customer.',
      why='Instructions shape how the agent behaves; your business information is what it knows.',
      how=('Open AI team and choose the agent.', 'Open "Responsibilities, instructions and permissions".',
           'Write in "Your instructions" and save.'),
      notes=('Instructions cannot give an agent information it does not have: put facts in Business information.',
             'Only owners and admins can change them.'),
      anchor='agents.team', managers_only=True,
      keywords=('ai instruction', 'ai instructions', 'instructions', 'instruction', 'prompt', 'tell the ai',
                'rules for the ai')),
    F('website_chat', 'Website chat', 'install',
      'Puts the receptionist on your website, and gives you a chat link that works without a website.',
      why='Customers can only talk to the receptionist where it is installed.',
      how=('The top card says what is true now and gives the one button needed.',
           '"Copy chat link" gives a link for Instagram, WhatsApp or Google.',
           '"Add to website" shows how to add it to your site, or sends the steps to whoever runs it.'),
      notes=('LeadGenius notices by itself when the chat appears on your site.',
             'Only owners and admins can turn it on or connect the website.'),
      anchor='install.status',
      keywords=('website chat', 'install', 'widget', 'embed', 'add to website', 'chat link', 'code snippet',
                'wordpress', 'webflow', 'shopify', 'wix', 'squarespace', 'connect website'),
      related=('go_live',)),
    F('go_live', 'Turn your assistant on', 'install',
      'Going live lets the receptionist answer real customers. Pausing stops AI answers until you turn it back on.',
      why='Until it is live, customers who open the chat are told it is not available.',
      how=('Open Website chat.', 'Press the button in the top card ("Turn it on" or "Turn back on").'),
      notes=('It needs some business information first.', 'Only owners and admins can go live or pause.'),
      anchor='install.status', managers_only=True,
      keywords=('go live', 'activate', 'turn on', 'switch on', 'enable', 'pause', 'resume', 'turn back on',
                'activate assistant')),
    F('channels', 'Channels', 'channels',
      'Connect your own email, SMS, WhatsApp, Instagram or Messenger so customers can reach you there, and set '
      'when messages are answered.',
      notes=('Website chat needs no connection.',
             'A channel shows as working only after a real message has been received and sent on it.'),
      anchor='channels.list', managers_only=True, capability='communication_integrations',
      keywords=('channel', 'channels', 'whatsapp', 'sms', 'email channel', 'instagram', 'messenger', 'facebook')),
    F('business_setup', 'Business setup', 'setup',
      'A few questions about your business so only the features you need are switched on.',
      how=('Open Business setup.', 'Answer the questions; you can change them any time.'),
      anchor='setup.overview', keywords=('business setup', 'setup', 'set up', 'onboarding', 'business type',
                                         'industry', 'location', 'address', 'business profile')),
    F('customer_page', 'Customer page', 'customer_page',
      'A public page where customers see what you offer, send enquiries and follow them up.',
      notes=('Nothing is public until it is published, and only an owner or admin can publish.',),
      keywords=('customer page', 'public page', 'catalogue', 'catalog', 'publish')),

    # ── administration ───────────────────────────────────────────────
    F('ai_approvals', 'AI approvals', 'settings',
      'Actions the AI wants to take that change your pipeline or contact your team wait here until someone '
      'approves or rejects them.',
      how=('Open Settings, then "AI approvals".', 'Press "Approve" or "Reject".'),
      notes=('Customers are told their request was passed on, never that it is confirmed.',),
      section='approvals', managers_only=True,
      keywords=('approval', 'approvals', 'approve', 'reject', 'waiting for approval', 'ai actions')),
    F('team', 'Team members', 'settings',
      'Invite teammates by email; what they see and change depends on their role and access.',
      how=('Open Settings, then the team section.', 'Invite by email and choose the role.'),
      section='team', managers_only=True,
      keywords=('team', 'invite', 'teammate', 'staff', 'member', 'members', 'role', 'permissions', 'user')),
    F('billing', 'Billing', 'billing',
      'Your plan, what each plan includes, monthly or yearly billing, and payment details.',
      notes=('Plans are Starter, Growth and Scale; the page shows prices and what each adds.',
             'Only the account owner can choose or change a plan.'),
      anchor='billing.plans', keywords=('billing', 'plan', 'plans', 'price', 'pricing plan', 'subscription',
                                        'upgrade', 'trial', 'invoice', 'card', 'payment')),
]}


# Walkthroughs: short guided sequences. A step with `check` waits for that
# setup step (progress.py) to be really done before it shows as complete;
# steps without one are explanations the user moves through themselves.
@dataclass(frozen=True)
class Step:
    feature: str
    title: str
    body: str
    check: str = ''
    anchor: str = ''               # defaults to the feature's anchor
    section: str = ''              # defaults to the feature's section

    def as_dict(self):
        f = FEATURES[self.feature]
        return {'feature': self.feature, 'page': f.page, 'section': self.section or f.section,
                'anchor': self.anchor or f.anchor, 'title': self.title, 'body': self.body, 'check': self.check}


@dataclass(frozen=True)
class Walkthrough:
    id: str
    title: str
    summary: str
    steps: tuple = field(default_factory=tuple)
    managers_only: bool = False
    keywords: tuple = ()

    def as_dict(self):
        return {'id': self.id, 'title': self.title, 'summary': self.summary, 'managers_only': self.managers_only,
                'steps': [s.as_dict() for s in self.steps]}


S = Step
WALKTHROUGHS = {w.id: w for w in [
    Walkthrough(
        'setup_assistant', 'Set up your AI receptionist',
        'Give it your information and hours, choose how it sounds, turn it on and put it on your website.',
        steps=(
            S('business_entries', 'Tell it about your business',
              'Press "Add information" and add what you offer and your prices. The receptionist answers only from '
              'what is here.', check='business_info'),
            S('opening_hours', 'Add your opening hours',
              'Press "Add information" again and choose "Opening hours" as the type. Set each day, then save.',
              check='opening_hours'),
            S('personality', 'Choose how it sounds',
              'Give your receptionist a name, pick a tone and write the greeting customers see. Try it in the test '
              'chat, then press Save.', check='personality'),
            S('go_live', 'Turn it on',
              'This button turns your receptionist on. Once it is on, it answers customers from your information.',
              check='go_live'),
            S('website_chat', 'Put it on your website',
              'Copy the chat link to share anywhere, or press "Add to website". LeadGenius notices by itself when '
              'the chat appears on your site.', check='website', anchor='install.site'),
        ),
        managers_only=True,
        keywords=('set up', 'setup', 'configure', 'get started', 'getting started', 'onboard', 'start',
                  'set up my assistant', 'configure my assistant', 'configure the ai')),
    Walkthrough(
        'knowledge_tour', 'Tour of Business information',
        'What your receptionist knows, where it came from and how to improve it.',
        steps=(
            S('knowledge', 'What your AI knows',
              'These counts show what the receptionist learned from your website, what you added and your '
              'documents.', anchor='knowledge.stats'),
            S('knowledge', 'The sections',
              '"Added by you" is your own information, "Unanswered" lists customer questions it could not '
              'answer, "Website" is what it learned from your site.'),
            S('business_entries', 'Add something new',
              'Press "Add information" whenever customers ask something your website does not answer.'),
        ),
        keywords=('knowledge tour', 'business information tour', 'knowledge centre tour')),
    Walkthrough(
        'inbox_tour', 'Tour of the Inbox',
        'Where customer conversations arrive and how to step in.',
        steps=(
            S('inbox', 'Every conversation', 'Each row is one customer conversation, newest first. Open one to read '
                                             'it.'),
            S('take_over', 'Step in when needed', 'Inside a conversation, "Take over" stops the AI so you can reply '
                                                  'yourself. "Hand back to AI" lets it carry on.', anchor='inbox.list'),
        ),
        keywords=('inbox tour', 'show me the inbox', 'how does the inbox work')),
    Walkthrough(
        'analytics_tour', 'Understand your performance',
        'What the figures mean and how to read them.',
        steps=(
            S('performance', 'Your figures',
              'Conversations are customer chats; leads are the people who left details. Conversion rate is leads '
              'divided by conversations.'),
        ),
        keywords=('analytics tour', 'performance tour', 'explain the numbers', 'explain analytics')),
]}


def feature_visible(feature, *, industry='general', is_manager=True):
    """Whether to offer a feature at all: restaurant-only features only to
    restaurants. Manager-only features are still explained to members (with
    a note that an owner or admin makes the change)."""
    return not feature.industry or feature.industry == industry


def page_feature(page):
    """The feature that describes a whole page (its first feature)."""
    return next((f for f in FEATURES.values() if f.page == page), None)


def _words(text):
    import re
    return re.findall(r"[a-z0-9']+", (text or '').lower())


def match_feature(text, *, industry='general'):
    """The feature a message is about, by its keywords and title; None when
    nothing matches clearly. Longer phrases win over single words."""
    low = ' ' + ' '.join(_words(text)) + ' '
    best, best_score = None, 0
    for f in FEATURES.values():
        if not feature_visible(f, industry=industry):
            continue
        score = 0
        for phrase in f.keywords + (f.title.lower(),):
            p = ' ' + ' '.join(_words(phrase)) + ' '
            if p.strip() and p in low:
                score = max(score, len(p.strip()))
        if score > best_score:
            best, best_score = f, score
    return best if best_score >= 3 else None


def match_walkthrough(text):
    low = ' ' + ' '.join(_words(text)) + ' '
    best, best_score = None, 0
    for w in WALKTHROUGHS.values():
        for phrase in w.keywords:
            p = ' ' + ' '.join(_words(phrase)) + ' '
            if p in low and len(p) > best_score:
                best, best_score = w, len(p)
    return best


def payload(*, industry='general'):
    """Everything the apps need to explain, navigate and run walkthroughs."""
    return {
        'features': [f.as_dict() for f in FEATURES.values() if feature_visible(f, industry=industry)],
        'walkthroughs': [w.as_dict() for w in WALKTHROUGHS.values()],
    }
