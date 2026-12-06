import 'inbox_screen.dart';
import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../services/dashboard_api.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/dashboard_widgets.dart';
import 'campaigns_screen.dart';
import 'chatbot_screen.dart';
import 'customers_screen.dart';
import 'follow_ups_screen.dart';
import 'sales_screen.dart';
import 'install_screen.dart';
import 'knowledge_screen.dart';
import 'meetings_screen.dart';
import 'outbound_leads_screen.dart';
import 'performance_screen.dart';
import 'platform_screens.dart';
import 'restaurant_screens.dart';

class WorkspaceScreen extends StatefulWidget {
  const WorkspaceScreen({super.key});

  @override
  State<WorkspaceScreen> createState() => _WorkspaceScreenState();
}

/// Milestone 6: which tools appear here comes from the server's navigation
/// for this business (plan, industry, role, what is switched on). Until it
/// loads - or if it cannot - the tools show as before; every screen is still
/// checked on the server.
class _WorkspaceScreenState extends State<WorkspaceScreen> {
  Workspace? _ws;
  List<DashboardWidgetData> _widgets = const [];
  int? _loadedFor;

  Future<void> _loadPlatform(int businessId) async {
    _loadedFor = businessId;
    try {
      final results = await Future.wait([
        DashboardApi.instance.workspace(businessId),
        DashboardApi.instance.dashboardWidgets(businessId),
      ]);
      if (!mounted || _loadedFor != businessId) return;
      setState(() {
        _ws = results[0] as Workspace;
        _widgets = results[1] as List<DashboardWidgetData>;
      });
    } catch (_) {
      if (mounted && _loadedFor == businessId) {
        setState(() {
          _ws = null;
          _widgets = const [];
        });
      }
    }
  }

  bool _shows(String id) => _ws == null || _ws!.shows(id);

  Future<List<TeamPerson>> _team() async {
    final tenantId = await Session.instance.currentTenantId();
    if (tenantId == null) return const [];
    final team = await DashboardApi.instance.listTeam(tenantId);
    return [for (final t in team) TeamPerson(t.userId, t.username)];
  }

  void _push(BuildContext context, Widget screen) {
    final businessId = _loadedFor;
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => screen)).then((
      _,
    ) {
      if (mounted && businessId != null) _loadPlatform(businessId);
    });
  }

  List<Widget> _platformTiles(
    BuildContext context,
    int businessId,
    String businessName,
  ) {
    final ws = _ws;
    if (ws == null) return const [];
    final tiles = <Widget>[];
    void add(Widget w) {
      tiles
        ..add(w)
        ..add(const SizedBox(height: 8));
    }

    if (ws.shows('requests')) {
      final title = ws.label('requests', 'Requests');
      add(
        _WorkspaceTile(
          icon: Icons.event_note_rounded,
          title: title,
          description:
              'Requests from customers. You confirm each one with them.',
          detail: 'Requests only — not confirmed bookings',
          color: LGColors.warning,
          onTap: () => _push(
            context,
            RequestsScreen(
              businessId: businessId,
              title: title,
              locations: ws.locations,
            ),
          ),
        ),
      );
    }
    if (ws.shows('restaurant')) {
      final title = ws.label('restaurant', 'Restaurant');
      add(
        _WorkspaceTile(
          icon: Icons.restaurant_rounded,
          title: title,
          description: 'Today\'s bookings, the waitlist and walk-ins, the floor and dish availability.',
          detail: 'Tables are allocated by LeadGenius',
          color: LGColors.green,
          onTap: () => _push(context, RestaurantOpsScreen(businessId: businessId, title: title)),
        ),
      );
    }
    if (ws.shows('orders')) {
      final title = ws.label('orders', 'Orders & kitchen');
      add(
        _WorkspaceTile(
          icon: Icons.receipt_long_rounded,
          title: title,
          description: 'Orders, the kitchen display and payments taken at the restaurant.',
          detail: 'No online payment',
          color: LGColors.pink,
          onTap: () => _push(context, OrdersKitchenScreen(businessId: businessId, title: title)),
        ),
      );
    }
    if (ws.shows('inbox')) {
      add(
        _WorkspaceTile(
          icon: Icons.inbox_rounded,
          title: ws.label('inbox', 'Inbox'),
          description:
              'Website chat, email, WhatsApp, Instagram, Messenger and SMS conversations in one place.',
          detail: 'Reply, take over from the AI, assign',
          color: LGColors.cyan,
          onTap: () => _push(
            context,
            InboxScreen(businessId: businessId, userId: ws.userId, canManage: ws.canManage),
          ),
        ),
      );
    }
    if (ws.shows('customers')) {
      add(
        _WorkspaceTile(
          icon: Icons.people_alt_outlined,
          title: ws.label('customers', 'Customers'),
          description:
              'One profile per person: contact details, what they told you, consent and notes.',
          detail: 'Only verified details count as confirmed',
          color: LGColors.purple,
          onTap: () => _push(context, CustomersScreen(businessId: businessId)),
        ),
      );
    }
    if (ws.shows('sales')) {
      final title = ws.label('sales', 'Sales');
      add(
        _WorkspaceTile(
          icon: Icons.handshake_outlined,
          title: title,
          description: 'Deals by stage: move them on, mark them won or lost, and see the sales report.',
          detail: 'Values are estimates until a deal is won',
          color: LGColors.cyan,
          onTap: () => _push(context, SalesScreen(businessId: businessId, title: title)),
        ),
      );
    }
    if (ws.shows('follow_ups')) {
      final title = ws.label('follow_ups', 'Follow-ups');
      add(
        _WorkspaceTile(
          icon: Icons.alarm_on_rounded,
          title: title,
          description: 'Calls, emails and check-ins that are due, with reminders when they slip.',
          detail: 'Overdue, today and upcoming',
          color: LGColors.pink,
          onTap: () => _push(context, FollowUpsScreen(businessId: businessId, title: title)),
        ),
      );
    }
    if (ws.canManage && ws.shows('business_setup')) {
      add(
        _WorkspaceTile(
          icon: Icons.route_rounded,
          title: 'Set up your workspace',
          description:
              'Tell us how you work so only what you need is switched on.',
          detail: '${ws.onboardingDone} of ${ws.onboardingTotal} answered',
          color: LGColors.cyan,
          onTap: () => _push(context, OnboardingScreen(businessId: businessId)),
        ),
      );
    }
    if (ws.shows('locations')) {
      add(
        _WorkspaceTile(
          icon: Icons.location_on_outlined,
          title: 'Locations',
          description:
              'Branches, offices or stores your receptionist tells customers about.',
          detail:
              '${ws.locations.length} location${ws.locations.length == 1 ? '' : 's'}',
          color: LGColors.pink,
          onTap: () => _push(
            context,
            LocationsScreen(businessId: businessId, businessName: businessName),
          ),
        ),
      );
    }
    if (ws.shows('departments')) {
      add(
        _WorkspaceTile(
          icon: Icons.account_tree_outlined,
          title: 'Departments',
          description: 'Teams that leads and conversations can be assigned to.',
          detail:
              '${ws.departments.length} department${ws.departments.length == 1 ? '' : 's'}',
          color: LGColors.purple,
          onTap: () => _push(
            context,
            DepartmentsScreen(
              businessId: businessId,
              businessName: businessName,
              loadTeam: _team,
            ),
          ),
        ),
      );
    }
    if (ws.shows('team_access')) {
      add(
        _WorkspaceTile(
          icon: Icons.lock_person_outlined,
          title: 'Team access',
          description:
              'Limit a team member to their own locations or departments.',
          detail: 'Owners and admins see everything',
          color: LGColors.green,
          onTap: () => _push(
            context,
            TeamAccessScreen(businessId: businessId, locations: ws.locations),
          ),
        ),
      );
    }
    if (ws.shows('plan')) {
      add(
        _WorkspaceTile(
          icon: Icons.workspace_premium_outlined,
          title: 'Your plan',
          description:
              'What this business can use, and what needs a different plan.',
          detail: ws.planLabel,
          color: LGColors.warning,
          onTap: () => _push(context, PlanScreen(workspace: ws)),
        ),
      );
    }
    if (tiles.isEmpty) return const [];
    return [
      const SizedBox(height: 10),
      Text(
        'YOUR BUSINESS',
        style: LGText.inter(
          size: 9.5,
          weight: FontWeight.w700,
          color: LGColors.textMuted,
        ).copyWith(letterSpacing: 1.8),
      ),
      const SizedBox(height: 10),
      ...tiles,
    ];
  }

  void _open(
    BuildContext context,
    String title,
    Widget child, {
    bool showTitle = true,
  }) {
    final app = context.read<AppState>();
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider.value(
          value: app,
          child: Scaffold(
            appBar: AppBar(
              title: showTitle
                  ? Text(title, style: LGText.orbitron(size: 16))
                  : null,
            ),
            body: SafeArea(child: child),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;
    if (business != null && business.id != _loadedFor) {
      final id = business.id;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _loadPlatform(id);
      });
      _loadedFor = id;
    }
    final status = business?.status ?? 'DRAFT';
    final learning = business?.crawlInProgress ?? false;
    final host = Uri.tryParse(business?.websiteUrl ?? '')?.host;
    return AppRefreshIndicator(
      onRefresh: () async {
        await app.refreshSelectedBusiness();
        if (business != null) await _loadPlatform(business.id);
      },
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
        children: [
          Row(
            children: [
              const LGIconBadge(icon: Icons.dashboard_rounded, size: 28),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text('Workspace', style: LGText.orbitron(size: 17)),
                    Text(
                      'Make it yours.',
                      style: LGText.inter(size: 11, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
              if (app.businesses.length > 1)
                PopupMenuButton<int>(
                  tooltip: 'Switch business',
                  icon: const Icon(
                    Icons.swap_horiz_rounded,
                    color: LGColors.cyan,
                  ),
                  onSelected: app.selectBusiness,
                  itemBuilder: (_) => [
                    for (final item in app.businesses)
                      PopupMenuItem(value: item.id, child: Text(item.name)),
                  ],
                ),
            ],
          ),
          const SizedBox(height: 16),
          DashboardPanel(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: LGColors.cyan.withValues(alpha: .12),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Center(
                        child: Text(
                          business?.name.isNotEmpty == true
                              ? business!.name.characters.first.toUpperCase()
                              : 'W',
                          style: LGText.orbitron(
                            size: 18,
                            color: LGColors.cyan,
                          ),
                        ),
                      ),
                    ),
                    const Spacer(),
                    LGStatusPill(
                      label: status,
                      color: status == 'LIVE' ? LGColors.green : LGColors.cyan,
                    ),
                  ],
                ),
                const SizedBox(height: 14),
                Text(
                  business?.name ?? 'Choose a business',
                  style: LGText.inter(
                    size: 18,
                    weight: FontWeight.w700,
                    height: 1.15,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  host?.isNotEmpty == true ? host! : business?.websiteUrl ?? '',
                  style: LGText.inter(size: 11, color: LGColors.textMuted),
                ),
                const SizedBox(height: 14),
                const Divider(color: LGColors.border, height: 1),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 20,
                  runSpacing: 10,
                  children: [
                    _WorkspaceCount(
                      '${business?.botCount ?? 0}',
                      'receptionists',
                    ),
                    _WorkspaceCount(
                      '${business?.knowledgePageCount ?? 0}',
                      'source pages',
                    ),
                    _WorkspaceCount(
                      '${business?.knowledgeChunkCount ?? 0}',
                      'passages',
                    ),
                  ],
                ),
              ],
            ),
          ),
          if (_widgets.isNotEmpty && business != null) ...[
            const SizedBox(height: 14),
            Text(
              '${business.name} today',
              style: LGText.inter(size: 14, weight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            WorkspaceWidgets(
              widgets: _widgets,
              onOpen: (w) {
                if (w.link == 'requests' && _ws != null) {
                  _push(
                    context,
                    RequestsScreen(
                      businessId: business.id,
                      title: _ws!.label('requests', 'Requests'),
                      locations: _ws!.locations,
                    ),
                  );
                }
              },
            ),
          ],
          const SizedBox(height: 14),
          if (_shows('chatbots'))
            _WorkspaceTile(
              icon: Icons.auto_awesome_rounded,
              title: 'Your AI team',
              description: 'Shape how your receptionists sound and respond.',
              detail: '${business?.botCount ?? 0} bots',
              color: LGColors.cyan,
              featured: true,
              onTap: () => _open(
                context,
                business?.name ?? 'Chatbots',
                const ChatbotScreen(),
              ),
            ),
          const SizedBox(height: 18),
          Text(
            'WORKSPACE TOOLS',
            style: LGText.inter(
              size: 9.5,
              weight: FontWeight.w700,
              color: LGColors.textMuted,
            ).copyWith(letterSpacing: 1.8),
          ),
          const SizedBox(height: 10),
          if (_shows('knowledge'))
            _WorkspaceTile(
              icon: Icons.layers_outlined,
              title: 'Knowledge base',
              description: learning
                  ? 'Learning your website…'
                  : 'Give your AI the right answers.',
              detail: '${business?.knowledgePageCount ?? 0} website sources',
              color: LGColors.purple,
              loading: learning,
              onTap: () => _open(
                context,
                business?.name ?? 'Knowledge base',
                const KnowledgeScreen(),
              ),
            ),
          const SizedBox(height: 8),
          if (business != null && _shows('install'))
            _WorkspaceTile(
              icon: Icons.integration_instructions_outlined,
              title: 'Install on your website',
              description: business.status == 'LIVE'
                  ? 'Live on your website.'
                  : 'Connect your site so visitors can chat with it.',
              detail: business.status == 'LIVE' ? 'Connected' : 'Not connected',
              color: LGColors.pink,
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => InstallScreen(businessId: business.id),
                ),
              ),
            ),
          const SizedBox(height: 8),
          if (_shows('reports'))
            _WorkspaceTile(
              icon: Icons.insights_rounded,
              title: 'Business performance',
              description: 'See what’s working across your businesses.',
              detail: 'All businesses · All time',
              color: LGColors.green,
              onTap: () => _open(
                context,
                'Business performance',
                const PerformanceScreen(),
              ),
            ),
          if (business != null)
            ..._platformTiles(context, business.id, business.name),
          if (_shows('outbound_leads')) ...[
            const SizedBox(height: 24),
            Text(
              'OUTBOUND',
              style: LGText.inter(
                size: 9.5,
                weight: FontWeight.w700,
                color: LGColors.textMuted,
              ).copyWith(letterSpacing: 1.8),
            ),
            const SizedBox(height: 10),
            _WorkspaceTile(
              icon: Icons.contacts_rounded,
              title: 'Leads',
              description: 'Manually-added contacts for outbound outreach.',
              detail: 'Separate from your chatbot Lead Pipeline',
              color: LGColors.cyan,
              onTap: () => _open(
                context,
                'Leads',
                const OutboundLeadsScreen(),
                showTitle: false,
              ),
            ),
            const SizedBox(height: 8),
            _WorkspaceTile(
              icon: Icons.campaign_rounded,
              title: 'Campaigns',
              description: 'Run outbound sequences to your leads.',
              detail: 'Email connected',
              color: LGColors.purple,
              onTap: () => _open(
                context,
                'Campaigns',
                const CampaignsScreen(),
                showTitle: false,
              ),
            ),
            const SizedBox(height: 8),
            _WorkspaceTile(
              icon: Icons.event_available_rounded,
              title: 'Meetings',
              description: 'Track meetings booked through campaigns.',
              detail: 'Internal scheduling only',
              color: LGColors.warning,
              onTap: () => _open(
                context,
                'Meetings',
                const MeetingsScreen(),
                showTitle: false,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _WorkspaceCount extends StatelessWidget {
  const _WorkspaceCount(this.value, this.label);
  final String value, label;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(value, style: LGText.inter(size: 16, weight: FontWeight.w700)),
      const SizedBox(height: 3),
      Text(label, style: LGText.inter(size: 9.5, color: LGColors.textMuted)),
    ],
  );
}

class _WorkspaceTile extends StatelessWidget {
  const _WorkspaceTile({
    required this.icon,
    required this.title,
    required this.description,
    required this.detail,
    required this.color,
    required this.onTap,
    this.featured = false,
    this.loading = false,
  });
  final IconData icon;
  final String title, description, detail;
  final Color color;
  final VoidCallback onTap;
  final bool featured, loading;
  @override
  Widget build(BuildContext context) => Material(
    color: featured ? const Color(0xFF10313D) : LGColors.surface,
    borderRadius: BorderRadius.circular(20),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(20),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icon, size: 20, color: color),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        style: LGText.inter(
                          size: featured ? 16 : 14,
                          weight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 5),
                      Text(
                        description,
                        style: LGText.inter(
                          size: 11,
                          height: 1.4,
                          color: LGColors.textMuted,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        detail,
                        style: LGText.inter(size: 10.5, color: color),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                if (loading)
                  const AppLoader(compact: true)
                else
                  Icon(Icons.arrow_forward_rounded, size: 16, color: color),
              ],
            ),
            if (featured) ...[
              const SizedBox(height: 14),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: LGColors.cyan,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(
                  'Manage receptionists',
                  textAlign: TextAlign.center,
                  style: LGText.inter(
                    size: 12,
                    weight: FontWeight.w700,
                    color: LGColors.background,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    ),
  );
}
