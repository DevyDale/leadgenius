// Which tools sit on which tab. Each tab carries the tools for its own job:
//   Home    - today at a glance, performance
//   Inbox   - everything customers send (conversations, requests)
//   Leads   - customers and selling (customers, deals, tasks, outreach)
//   Business- the AI and how the business is set up
//   Account - you (security, team, billing, alerts)
// The server's navigation still decides what each person can see.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/shortcut_strip.dart';
import 'campaigns_screen.dart';
import 'customers_screen.dart';
import 'follow_ups_screen.dart';
import 'meetings_screen.dart';
import 'outbound_leads_screen.dart';
import 'performance_screen.dart';
import 'platform_screens.dart';
import 'restaurant_screens.dart';
import 'sales_screen.dart';
import 'support_requests_screen.dart';
import '../widgets/page_help.dart';

/// Opens [screen] with the app state available, as every pushed tool needs.
Future<void> pushTool(BuildContext context, Widget screen) {
  final app = context.read<AppState>();
  return Navigator.of(context).push(MaterialPageRoute(
    builder: (_) => ChangeNotifierProvider.value(value: app, child: screen),
  ));
}

/// For tool bodies that have no app bar of their own.
Future<void> pushToolPage(BuildContext context, String title, Widget body, {bool showTitle = true, String? help}) =>
    pushTool(
      context,
      Scaffold(
        appBar: AppBar(
          title: showTitle ? Text(title, style: LGText.orbitron(size: 16)) : null,
          actions: [if (help != null) PageHelpButton(help)],
        ),
        body: SafeArea(child: body),
      ),
    );

bool _shows(Workspace? ws, String id) => ws == null || ws.shows(id);

/// Inbox: what customers ask for outside a chat.
List<LGShortcut> inboxShortcuts(BuildContext context, int businessId, Workspace? ws) => [
  if (ws != null && ws.shows('restaurant'))
    LGShortcut(
      icon: Icons.restaurant_rounded,
      title: 'Restaurant',
      detail: 'Bookings & floor',
      color: LGColors.green,
      onTap: () => pushTool(context, RestaurantOpsScreen(businessId: businessId, title: 'Restaurant')),
    ),
  if (ws != null && ws.shows('orders'))
    LGShortcut(
      icon: Icons.receipt_long_rounded,
      title: 'Orders',
      detail: 'Kitchen & payments',
      color: LGColors.pink,
      onTap: () => pushTool(context, OrdersKitchenScreen(businessId: businessId, title: 'Orders & kitchen')),
    ),
  if (ws != null && ws.shows('requests'))
    LGShortcut(
      icon: Icons.event_note_rounded,
      // "Appointment requests" -> "Appointments", so it fits half a row.
      title: ws.label('requests', 'Requests').replaceFirst(RegExp(r' requests$', caseSensitive: false), 's'),
      detail: 'You confirm each one',
      color: LGColors.warning,
      onTap: () => pushTool(context, RequestsScreen(
          businessId: businessId, title: ws.label('requests', 'Requests'), locations: ws.locations)),
    ),
  if (ws != null && ws.shows('customer_requests'))
    LGShortcut(
      icon: Icons.support_agent_rounded,
      title: 'Support',
      detail: 'Accept or reply',
      color: LGColors.cyan,
      onTap: () => pushTool(context, SupportRequestsScreen(
          businessId: businessId, userId: ws.userId, canManage: ws.canManage)),
    ),
];

/// Leads: the people and the selling around them.
List<LGShortcut> salesShortcuts(BuildContext context, int businessId, Workspace? ws) => [
  if (_shows(ws, 'customers'))
    LGShortcut(
      icon: Icons.people_alt_outlined,
      title: 'Customers',
      detail: 'Profiles',
      color: LGColors.purple,
      onTap: () => pushTool(context, CustomersScreen(businessId: businessId)),
    ),
  if (_shows(ws, 'sales'))
    LGShortcut(
      icon: Icons.handshake_outlined,
      title: 'Deals',
      detail: 'By stage',
      color: LGColors.cyan,
      onTap: () => pushTool(context, SalesScreen(businessId: businessId, title: 'Sales')),
    ),
  if (_shows(ws, 'follow_ups'))
    LGShortcut(
      icon: Icons.alarm_on_rounded,
      title: 'Tasks',
      detail: 'Due & overdue',
      color: LGColors.pink,
      onTap: () => pushTool(context, FollowUpsScreen(businessId: businessId, title: 'Tasks & reminders')),
    ),
  if (_shows(ws, 'meetings'))
    LGShortcut(
      icon: Icons.event_available_rounded,
      title: 'Meetings',
      detail: 'With prospects',
      color: LGColors.warning,
      onTap: () => pushToolPage(context, 'Meetings', const MeetingsScreen(), showTitle: false, help: 'meetings'),
    ),
  if (_shows(ws, 'outbound_leads'))
    LGShortcut(
      icon: Icons.contacts_rounded,
      title: 'Prospects',
      detail: 'Outreach contacts',
      color: LGColors.green,
      onTap: () => pushToolPage(context, 'Prospects', const OutboundLeadsScreen(), showTitle: false, help: 'prospects'),
    ),
  if (_shows(ws, 'campaigns'))
    LGShortcut(
      icon: Icons.campaign_rounded,
      title: 'Campaigns',
      detail: 'Email sequences',
      color: LGColors.purple,
      onTap: () => pushToolPage(context, 'Campaigns', const CampaignsScreen(), showTitle: false, help: 'campaigns'),
    ),
];

/// The guide's "Show me" for tools opened from a tab's shortcuts: the same
/// screens the shortcuts open. Registered once by the shell (home_shell.dart),
/// which is always mounted.
Map<String, void Function(String section)> guideToolOpeners(BuildContext Function() context) {
  void withBusiness(void Function(BuildContext context, int businessId) open) {
    final c = context();
    if (!c.mounted) return;
    final id = c.read<AppState>().selectedBusinessId;
    if (id != null) open(c, id);
  }

  return {
    'performance': (_) {
      final c = context();
      if (c.mounted) pushToolPage(c, 'Performance', const PerformanceScreen(), help: 'performance');
    },
    'customers': (_) => withBusiness((c, id) => pushTool(c, CustomersScreen(businessId: id))),
    'sales': (_) => withBusiness((c, id) => pushTool(c, SalesScreen(businessId: id, title: 'Sales'))),
    'follow_ups': (_) =>
        withBusiness((c, id) => pushTool(c, FollowUpsScreen(businessId: id, title: 'Tasks & reminders'))),
    'campaigns': (_) {
      final c = context();
      if (c.mounted) pushToolPage(c, 'Campaigns', const CampaignsScreen(), showTitle: false, help: 'campaigns');
    },
  };
}
