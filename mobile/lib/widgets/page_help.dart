// "How this page works": a ? button on every main page that opens a short,
// plain-words guide - what the page is for and the few things you do there.
// The wording lives here, in one place, so every page explains itself the
// same way.
import 'package:flutter/material.dart';

import '../services/guide.dart';
import '../theme.dart';

class PageHelp {
  const PageHelp(this.title, this.purpose, this.steps);
  final String title;
  /// One sentence: what this page is for.
  final String purpose;
  /// What you can do here, one short line each.
  final List<(IconData, String)> steps;
}

const Map<String, PageHelp> pageHelp = {
  'home': PageHelp('Home', 'A one-screen look at your day.', [
    (Icons.auto_awesome_rounded, 'The top card shows what your AI handled this week.'),
    (Icons.priority_high_rounded, '“Needs you” lists only what is waiting for you. Tap a row to deal with it.'),
    (Icons.person_add_alt_1_rounded, '“Latest leads” are the newest people who left their details.'),
    (Icons.swap_horiz_rounded, 'Tap the business name to switch business.'),
  ]),
  'inbox': PageHelp('Inbox', 'Every conversation with your customers, from every channel.', [
    (Icons.filter_list_rounded, 'Open, Waiting and Mine filter the list. “Waiting” means a customer needs a person.'),
    (Icons.touch_app_rounded, 'Tap a conversation to read it and reply.'),
    (Icons.back_hand_rounded, '“Take over” pauses the AI so you can reply yourself. Hand it back when done.'),
    (Icons.event_note_rounded, 'The cards at the top hold requests customers sent outside a chat.'),
  ]),
  'leads': PageHelp('Leads', 'People who showed interest, and where each one stands.', [
    (Icons.view_week_rounded, 'Stages: New → Contacted → Qualified → Booked → Won or Lost.'),
    (Icons.touch_app_rounded, 'Tap a lead to see details, change its stage or add a value.'),
    (Icons.filter_list_rounded, 'Search, or filter by stage and urgency.'),
    (Icons.apps_rounded, 'The cards at the top open customers, deals, tasks and outreach.'),
  ]),
  'business': PageHelp('Business', 'Set up your AI and your business.', [
    (Icons.auto_awesome_rounded, 'AI assistant: how your AI talks, what it knows and where it answers.'),
    (Icons.route_rounded, 'Setup: your profile, channels, public page, locations and teams.'),
    (Icons.pan_tool_alt_rounded, 'Press and hold a card to see what it does.'),
  ]),
  'account': PageHelp('Account', 'Your own settings.', [
    (Icons.shield_outlined, 'Security: password, two-step sign-in and signed-in devices.'),
    (Icons.people_outline_rounded, 'Team: invite people and choose what they can do.'),
    (Icons.credit_card_rounded, 'Billing: your plan, price and subscription.'),
    (Icons.notifications_none_rounded, 'Business alerts: which customer messages notify your phone.'),
  ]),
  'agents': PageHelp('AI agents', 'A team of AIs that share the work. Customers only ever see your business name.', [
    (Icons.support_agent_rounded, 'The receptionist greets every customer and answers questions.'),
    (Icons.swap_horiz_rounded, 'When someone wants to buy, has a problem or wants to book, a specialist takes over in the same chat.'),
    (Icons.groups_rounded, 'If the AI can’t help, it hands the chat to your team.'),
    (Icons.tune_rounded, 'Tap an agent to give it instructions and choose what it may do.'),
    (Icons.chat_rounded, '“Ask” lets you question the team agents about your own records.'),
  ]),
  'ai_team': PageHelp('AI team', 'How your receptionist sounds and greets people.', [
    (Icons.badge_rounded, 'Give it a name and pick a tone.'),
    (Icons.waving_hand_rounded, 'Write the first message customers see.'),
    (Icons.science_rounded, 'Try a test conversation before customers do.'),
  ]),
  'knowledge': PageHelp('Business information', 'Everything your AI knows about your business.', [
    (Icons.travel_explore_rounded, 'It learns from your website automatically.'),
    (Icons.add_rounded, 'Add or correct anything it should know: prices, hours, policies.'),
    (Icons.help_outline_rounded, 'Questions it couldn’t answer are listed so you can add the answer once.'),
  ]),
  'install': PageHelp('Website chat', 'Your chat link works now. We help get it on your website too.', [
    (Icons.link_rounded, 'Share your chat link on WhatsApp, Instagram or Google. No website needed.'),
    (Icons.send_rounded, 'Type the email of whoever runs your website. We send them the steps.'),
    (Icons.visibility_rounded, 'We watch your site and tell you when the chat is on it.'),
  ]),
  'ai_actions': PageHelp('AI actions', 'Things the AI may do for you, like saving details or taking requests.', [
    (Icons.toggle_on_rounded, 'Switch each action on or off.'),
    (Icons.verified_user_rounded, 'Some actions wait for your OK before anything changes.'),
    (Icons.history_rounded, 'See everything the AI did, and approve or reject what’s waiting.'),
  ]),
  'ai_services': PageHelp('AI services', 'Which AI services answer for this business, and what they cost.', [
    (Icons.memory_rounded, 'The default works out of the box. You can add your own service key.'),
    (Icons.bar_chart_rounded, 'Usage shows how much was used and the estimated cost.'),
  ]),
  'setup_guide': PageHelp('Setup guide', 'A few questions about how you work.', [
    (Icons.quiz_rounded, 'Answer them so only the tools you need are switched on.'),
    (Icons.edit_rounded, 'You can change your answers later.'),
  ]),
  'business_profile': PageHelp('Business profile', 'The facts your AI uses about your business.', [
    (Icons.storefront_rounded, 'Type of business, contact details and location.'),
    (Icons.schedule_rounded, 'Opening hours, so the AI never promises a closed day.'),
    (Icons.save_rounded, 'Save, and the AI uses the new details within a minute.'),
  ]),
  'channels': PageHelp('Channels', 'Where customers can reach you besides website chat.', [
    (Icons.add_link_rounded, 'Connect email, WhatsApp, SMS, Instagram or Messenger with your provider account.'),
    (Icons.check_circle_rounded, 'A channel shows “Working” only after a message has gone both ways.'),
    (Icons.schedule_rounded, 'Set opening hours and an away message.'),
  ]),
  'customer_page': PageHelp('Customer page', 'Your public page where customers browse, ask and book.', [
    (Icons.palette_rounded, 'Add your details, colours and logo.'),
    (Icons.photo_library_rounded, 'List products or services with photos and prices.'),
    (Icons.share_rounded, 'Share the link anywhere.'),
  ]),
  'locations': PageHelp('Locations', 'Branches, offices or stores.', [
    (Icons.add_location_alt_rounded, 'Add each place with its address and hours.'),
    (Icons.star_rounded, 'The main location is the default for new conversations.'),
  ]),
  'departments': PageHelp('Departments', 'Teams that conversations and leads can go to.', [
    (Icons.group_add_rounded, 'Create a department and add its people.'),
    (Icons.assignment_ind_rounded, 'Assign conversations or leads to it.'),
  ]),
  'team_access': PageHelp('Team access', 'Limit what each person sees.', [
    (Icons.lock_person_rounded, 'Pick a person, then the locations or departments they may see.'),
    (Icons.visibility_rounded, 'Owners and admins always see everything.'),
  ]),
  'customers': PageHelp('Customers', 'One profile per person, across every channel.', [
    (Icons.search_rounded, 'Search by name, email or phone.'),
    (Icons.touch_app_rounded, 'Tap a customer for their history, notes and consent.'),
    (Icons.merge_rounded, 'Merge duplicates when the same person appears twice.'),
  ]),
  'sales': PageHelp('Sales', 'Your deals, by stage.', [
    (Icons.add_rounded, 'Create a deal from a lead or from scratch.'),
    (Icons.swap_horiz_rounded, 'Move deals through stages; mark them won or lost.'),
    (Icons.bar_chart_rounded, 'The report shows value and win rate.'),
  ]),
  'follow_ups': PageHelp('Tasks & reminders', 'Calls, emails and check-ins you promised.', [
    (Icons.alarm_rounded, 'Overdue tasks are at the top.'),
    (Icons.check_rounded, 'Mark a task done, or move its date.'),
  ]),
  'meetings': PageHelp('Meetings', 'Meetings booked with prospects.', [
    (Icons.event_available_rounded, 'See upcoming meetings and who they’re with.'),
  ]),
  'prospects': PageHelp('Prospects', 'People you want to reach out to.', [
    (Icons.person_add_rounded, 'Add a prospect with their contact details.'),
    (Icons.campaign_rounded, 'Put them in a campaign to send a series of messages.'),
  ]),
  'campaigns': PageHelp('Campaigns', 'A short series of messages to prospects, spaced over days.', [
    (Icons.list_alt_rounded, 'Write the messages and the wait between them.'),
    (Icons.play_arrow_rounded, 'Add prospects, then start. Pause any time.'),
    (Icons.mail_rounded, 'Campaigns send by email for now.'),
  ]),
  'performance': PageHelp('Performance', 'How each business is doing.', [
    (Icons.insights_rounded, 'Conversations, leads and wins, side by side.'),
    (Icons.touch_app_rounded, 'Tap a business for its details.'),
  ]),
  'requests': PageHelp('Requests', 'Bookings and requests customers sent.', [
    (Icons.call_rounded, 'Confirm each one with the customer, then mark it confirmed.'),
    (Icons.cancel_rounded, 'Decline with a reason if you can’t do it.'),
  ]),
  'support_requests': PageHelp('Support requests', 'Questions, complaints and service requests.', [
    (Icons.back_hand_rounded, 'Accept a request to make it yours.'),
    (Icons.reply_rounded, 'Reply; the customer sees it on your customer page.'),
    (Icons.done_all_rounded, 'Resolve it when it’s done.'),
  ]),
  'restaurant': PageHelp('Restaurant', 'Today’s bookings, waitlist and tables.', [
    (Icons.event_seat_rounded, 'Seat guests and manage the waitlist.'),
    (Icons.restaurant_menu_rounded, 'Mark dishes unavailable when they run out.'),
  ]),
  'orders': PageHelp('Orders & kitchen', 'Orders from start to paid.', [
    (Icons.receipt_long_rounded, 'New orders appear here and on the kitchen screen.'),
    (Icons.payments_rounded, 'Record payments when they’re made.'),
  ]),
  'billing': PageHelp('Billing', 'Your plan and what you pay.', [
    (Icons.layers_rounded, 'Plans differ by features. Each includes one location; more cost extra.'),
    (Icons.table_chart_rounded, '“Compare all features” shows what each plan adds.'),
    (Icons.event_busy_rounded, 'Cancel any time; you keep access until the period ends.'),
  ]),
  'notifications': PageHelp('Alerts', 'Everything that needs a person.', [
    (Icons.reply_rounded, 'Replies: customers waiting for your team.'),
    (Icons.person_add_rounded, 'New leads: people to contact.'),
    (Icons.alarm_rounded, 'Follow-ups: things you promised that are due.'),
  ]),
};

/// Where the guide can point on each page (the same anchors as the web's
/// `data-guide`), and the walkthrough that covers it, if any.
const Map<String, (String, String?)> pageGuide = {
  'home': ('home.attention', null),
  'inbox': ('inbox.list', 'inbox_tour'),
  'leads': ('pipeline.board', null),
  'business': ('', 'setup_assistant'),
  'knowledge': ('knowledge.stats', 'knowledge_tour'),
  'install': ('install.status', 'setup_assistant'),
  'ai_team': ('chatbot.personality', null),
  'agents': ('agents.team', null),
  'billing': ('billing.plans', null),
  'channels': ('channels.list', null),
  'customers': ('customers.list', null),
  'follow_ups': ('follow_ups.list', null),
  'performance': ('performance.metrics', 'analytics_tour'),
  'business_profile': ('setup.overview', null),
};

/// The ? button. Shows nothing if the page has no guide.
class PageHelpButton extends StatelessWidget {
  const PageHelpButton(this.page, {super.key, this.color});
  final String page;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final help = pageHelp[page];
    if (help == null) return const SizedBox.shrink();
    return IconButton(
      tooltip: 'How this page works',
      icon: Icon(Icons.help_outline_rounded, color: color),
      onPressed: () => showPageHelp(context, help, page: page),
    );
  }
}

/// "Point it out" (spotlight on this page's key element, when it is on
/// screen) and "Walk me through" (when a walkthrough covers this page and
/// this person may start it; the guide context says so once loaded).
List<Widget> _guideButtons(BuildContext context, String? page, PageHelp help) {
  final (anchor, tour) = pageGuide[page] ?? ('', null);
  final canPoint = anchor.isNotEmpty && GuideTarget.rectOf(anchor) != null;
  final walks = GuideContext.instance.data?['walkthroughs'];
  final canWalk = tour != null &&
      walks is List &&
      walks.any((w) => w is Map && w['id'] == tour && w['startable'] == true);
  if (!canPoint && !canWalk) return const [];
  return [
    Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        if (canPoint)
          OutlinedButton.icon(
            key: const ValueKey('page-help-point'),
            onPressed: () {
              Navigator.pop(context);
              GuideSpotlight.instance.point(anchor, title: help.title, body: help.purpose);
            },
            icon: const Icon(Icons.center_focus_strong_rounded, size: 18),
            label: const Text('Point it out'),
          ),
        if (canWalk)
          OutlinedButton.icon(
            key: const ValueKey('page-help-walk'),
            onPressed: () {
              Navigator.pop(context);
              GuideSpotlight.instance.startTour(tour);
            },
            icon: const Icon(Icons.route_rounded, size: 18),
            label: const Text('Walk me through'),
          ),
      ],
    ),
    const SizedBox(height: 14),
  ];
}

Future<void> showPageHelp(BuildContext context, PageHelp help, {String? page}) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  useSafeArea: true,
  backgroundColor: LGColors.surface,
  shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(22))),
  builder: (context) => SingleChildScrollView(
    padding: const EdgeInsets.fromLTRB(20, 10, 20, 24),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Center(
          child: Container(
            width: 38,
            height: 4,
            margin: const EdgeInsets.only(bottom: 16),
            decoration: BoxDecoration(color: Colors.white24, borderRadius: BorderRadius.circular(2)),
          ),
        ),
        Row(
          children: [
            const LGIconBadge(icon: Icons.lightbulb_outline_rounded, size: 34),
            const SizedBox(width: 12),
            Expanded(child: Text(help.title, style: LGText.orbitron(size: 17))),
          ],
        ),
        const SizedBox(height: 12),
        Text(help.purpose, style: LGText.inter(size: 15, weight: FontWeight.w600, height: 1.4)),
        const SizedBox(height: 16),
        for (final (icon, text) in help.steps)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 30,
                  height: 30,
                  decoration: BoxDecoration(
                    color: LGColors.cyan.withValues(alpha: .12),
                    borderRadius: BorderRadius.circular(9),
                  ),
                  child: Icon(icon, size: 16, color: LGColors.cyan),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 5),
                    child: Text(text, style: LGText.inter(size: 13.5, height: 1.4)),
                  ),
                ),
              ],
            ),
          ),
        const SizedBox(height: 4),
        ..._guideButtons(context, page, help),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: LGColors.purple.withValues(alpha: .08),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: LGColors.purple.withValues(alpha: .25)),
          ),
          child: Row(
            children: [
              const Icon(Icons.smart_toy_rounded, color: LGColors.purple, size: 20),
              const SizedBox(width: 10),
              Expanded(
                child: Text('Still unsure? Ask Dale, the robot button, about anything on this page.',
                    style: LGText.inter(size: 12.5, height: 1.4)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        SizedBox(
          width: double.infinity,
          child: FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Got it')),
        ),
      ],
    ),
  ),
);
