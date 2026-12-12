import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../services/dashboard_api.dart';
import '../services/guide.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/dashboard_widgets.dart';
import 'channels_screen.dart';
import 'customer_page_screen.dart';
import 'agents_screen.dart';
import 'ai_actions_screen.dart';
import 'ai_settings_screen.dart';
import 'business_setup_screen.dart';
import 'chatbot_screen.dart';
import 'install_screen.dart';
import 'knowledge_screen.dart';
import 'platform_screens.dart';
import '../widgets/page_help.dart';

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
  int? _loadedFor;

  Future<void> _loadPlatform(int businessId) async {
    _loadedFor = businessId;
    try {
      final ws = await DashboardApi.instance.workspace(businessId);
      if (!mounted || _loadedFor != businessId) return;
      setState(() => _ws = ws);
    } catch (_) {
      if (mounted && _loadedFor == businessId) {
        setState(() => _ws = null);
      }
    }
  }

  bool _shows(String id) => _ws == null || _ws!.shows(id);

  // The guide's "Show me" opens these screens the same way the tiles do.
  late final Map<String, void Function(String)> _guideOpeners = {
    'knowledge': (_) => _guideOpen((c, b) => _open(c, b.name, const KnowledgeScreen(), help: 'knowledge')),
    'chatbot': (_) => _guideOpen((c, b) => _open(c, b.name, const ChatbotScreen(), help: 'ai_team')),
    'agents': (_) => _guideOpen((c, b) => _push(c, AgentsScreen(businessId: b.id, businessName: b.name))),
    'install': (_) => _guideOpen((c, b) => _push(c, InstallScreen(businessId: b.id))),
    'setup': (_) => _guideOpen((c, b) => _push(c, BusinessSetupScreen(businessId: b.id, businessName: b.name))),
    'channels': (_) => _guideOpen((c, b) => _push(c, CommunicationChannelsScreen(businessId: b.id))),
    'customer_page': (_) =>
        _guideOpen((c, b) => _push(c, CustomerPageScreen(businessId: b.id, businessName: b.name))),
    'settings:approvals': (_) =>
        _guideOpen((c, b) => _push(c, AiActionsScreen(businessId: b.id, businessName: b.name))),
  };

  void _guideOpen(void Function(BuildContext context, Business business) open) {
    if (!mounted) return;
    final business = context.read<AppState>().selectedBusiness;
    if (business != null) open(context, business);
  }

  @override
  void initState() {
    super.initState();
    _guideOpeners.forEach(GuideRouter.instance.register);
  }

  @override
  void dispose() {
    _guideOpeners.forEach(GuideRouter.instance.unregister);
    super.dispose();
  }

  Future<List<TeamPerson>> _team() async {
    final tenantId = await Session.instance.currentTenantId();
    if (tenantId == null) return const [];
    final team = await DashboardApi.instance.listTeam(tenantId);
    return [for (final t in team) TeamPerson(t.userId, t.username)];
  }

  void _push(BuildContext context, Widget screen) {
    final businessId = _loadedFor;
    // AppState is provided inside the shell, not above the Navigator: pass it
    // on so pushed screens (Website chat reads it) can find it.
    final app = context.read<AppState>();
    Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => ChangeNotifierProvider.value(value: app, child: screen)))
        .then((
      _,
    ) {
      if (mounted && businessId != null) _loadPlatform(businessId);
    });
  }

  /// The tools, grouped and named as on the web (Customers, Operations,
  /// Growth, AI Assistant, Administration). The server decides which appear.
  List<Widget> _sections(BuildContext context, Business business, bool learning) {
    final ws = _ws;
    final businessId = business.id;
    final out = <Widget>[];
    void group(String name, List<Widget?> tiles) {
      final shown = tiles.whereType<Widget>().toList();
      if (shown.isEmpty) return;
      out
        ..add(const SizedBox(height: 20))
        ..add(LGSectionLabel(name.toUpperCase()))
        ..add(const SizedBox(height: 10))
        ..add(LayoutBuilder(
          builder: (context, c) {
            final columns = c.maxWidth >= 560 ? 3 : 2;
            final width = (c.maxWidth - 8 * (columns - 1)) / columns;
            return Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [for (final t in shown) SizedBox(width: width, child: t)],
            );
          },
        ));
    }

    Widget? tile(bool show, IconData icon, String title, String description, String detail, Color color,
            VoidCallback onTap, {bool featured = false, bool loading = false}) =>
        !show
            ? null
            : _WorkspaceTile(
                icon: icon,
                title: title,
                description: description,
                detail: detail,
                color: color,
                featured: featured,
                loading: loading,
                onTap: onTap,
              );

    final hasWs = ws != null;
    final name = business.name;
    group('AI Assistant', [
      tile(_shows('chatbots'), Icons.auto_awesome_rounded, 'AI team', 'How your receptionists sound and respond.',
          business.botCount == 1 ? '1 receptionist' : '${business.botCount} receptionists', LGColors.cyan, featured: true,
          () => _open(context, name, const ChatbotScreen(), help: 'ai_team')),
      tile(true, Icons.support_agent_rounded, 'AI agents',
          'Who answers for $name, what each may do, and how they are doing.', 'Sales, support & more', LGColors.purple,
          () => _push(context, AgentsScreen(businessId: businessId, businessName: name))),
      tile(_shows('knowledge'), Icons.layers_outlined, 'Business information',
          learning ? 'Learning your website…' : 'What your AI knows about the business.',
          learning ? 'Learning…' : '${business.knowledgeChunkCount} facts', LGColors.purple, loading: learning,
          () => _open(context, name, const KnowledgeScreen(), help: 'knowledge')),
      tile(_shows('install'), Icons.language_rounded, 'Website chat',
          business.status == 'LIVE' ? 'Live and answering on your website.' : 'Put the chat on your website.',
          business.status == 'LIVE' ? 'Live' : 'Not live yet', LGColors.pink,
          () => _push(context, InstallScreen(businessId: businessId))),
      tile(true, Icons.auto_fix_high_rounded, 'AI actions',
          'What the receptionist may do for $name, and what waits for you.', 'Approvals', LGColors.warning,
          () => _push(context, AiActionsScreen(businessId: businessId, businessName: name))),
      tile(true, Icons.memory_rounded, 'AI services',
          'Which services answer for $name, and what they cost.', 'Providers & usage', LGColors.green,
          () => _push(context, AiSettingsScreen(businessId: businessId, businessName: name))),
    ]);
    group('Setup', [
      tile(hasWs && ws.canManage && ws.shows('business_setup'), Icons.route_rounded, 'Setup guide',
          'Tell us how you work so only what you need is switched on.',
          hasWs ? '${ws.onboardingDone} of ${ws.onboardingTotal} answered' : '', LGColors.cyan,
          () => _push(context, OnboardingScreen(businessId: businessId))),
      tile(true, Icons.storefront_rounded, 'Business profile',
          'Type of business, profile, opening hours and location.', 'Type, hours, location', LGColors.purple,
          () => _push(context, BusinessSetupScreen(businessId: businessId, businessName: name))),
      tile(hasWs && ws.shows('channels'), Icons.hub_outlined, 'Channels',
          'Email, WhatsApp, Instagram, Messenger and SMS, opening hours and stats.', 'Email, WhatsApp, SMS', LGColors.purple,
          () => _push(context, CommunicationChannelsScreen(businessId: businessId))),
      tile(hasWs && ws.shows('customer_page'), Icons.public_rounded, 'Customer page',
          'Your public page: details, branding, catalogue with photos, and what customers can do.',
          'Your public page', LGColors.pink,
          () => _push(context, CustomerPageScreen(businessId: businessId, businessName: name))),
      if (hasWs)
        tile(ws.shows('locations'), Icons.location_on_outlined, 'Locations',
            'Branches, offices or stores your receptionist tells customers about.',
            '${ws.locations.length} location${ws.locations.length == 1 ? '' : 's'}', LGColors.pink,
            () => _push(context, LocationsScreen(businessId: businessId, businessName: name))),
      if (hasWs)
        tile(ws.shows('departments'), Icons.account_tree_outlined, 'Departments',
            'Teams that leads and conversations can be assigned to.',
            '${ws.departments.length} department${ws.departments.length == 1 ? '' : 's'}', LGColors.green,
            () => _push(context, DepartmentsScreen(
                businessId: businessId, businessName: name, loadTeam: _team))),
    ]);
    return out;
  }

  void _open(
    BuildContext context,
    String title,
    Widget child, {
    bool showTitle = true,
    String? help,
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
              actions: [if (help != null) PageHelpButton(help)],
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
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 110),
        children: [
          LGTabHeader(
            icon: Icons.business_center_rounded,
            title: 'Business',
            subtitle: business?.name,
            actions: [
              const PageHelpButton('business'),
              if (app.businesses.length > 1)
                PopupMenuButton<int>(
                  tooltip: 'Switch business',
                  icon: const Icon(Icons.swap_horiz_rounded, color: LGColors.cyan),
                  onSelected: app.selectBusiness,
                  itemBuilder: (_) => [
                    for (final item in app.businesses) PopupMenuItem(value: item.id, child: Text(item.name)),
                  ],
                ),
            ],
          ),
          const SizedBox(height: 14),
          if (business != null)
            DashboardPanel(
              padding: const EdgeInsets.all(14),
              child: Row(
                children: [
                  Container(
                    width: 42,
                    height: 42,
                    decoration: BoxDecoration(
                      gradient: LGColors.accentGradient,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    alignment: Alignment.center,
                    child: Text(
                      business.name.isNotEmpty ? business.name.characters.first.toUpperCase() : 'W',
                      style: LGText.orbitron(size: 18, color: Colors.white),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(business.name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: LGText.inter(size: 15, weight: FontWeight.w700)),
                        const SizedBox(height: 2),
                        Text(
                          [
                            if (host?.isNotEmpty == true) host!,
                            '${business.botCount} AI · ${business.knowledgeChunkCount} facts',
                          ].join(' · '),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                  LGStatusPill(
                    label: switch (status) { 'LIVE' => 'Live', 'PAUSED' => 'Paused', 'READY' => 'Ready', _ => 'Setting up' },
                    color: switch (status) { 'LIVE' => LGColors.green, 'PAUSED' => LGColors.warning, _ => LGColors.cyan },
                  ),
                ],
              ),
            ),
          if (business != null) ..._sections(context, business, learning),
        ],
      ),
    );
  }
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

  /// A compact tool tile: tinted icon, name, one short hint. The longer
  /// description is read out by screen readers and shown on long-press.
  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: '$title. $description',
    excludeSemantics: true,
    child: Tooltip(
      message: description,
      triggerMode: TooltipTriggerMode.longPress,
      child: Material(
        color: featured ? const Color(0xFF10313D) : LGColors.surface,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(16),
          child: Container(
            constraints: const BoxConstraints(minHeight: 92),
            padding: const EdgeInsets.fromLTRB(12, 12, 10, 10),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: featured ? LGColors.cyan.withValues(alpha: .45) : LGColors.border),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 30,
                      height: 30,
                      decoration: BoxDecoration(
                        color: color.withValues(alpha: .14),
                        borderRadius: BorderRadius.circular(9),
                      ),
                      child: loading
                          ? const Padding(padding: EdgeInsets.all(7), child: AppLoader(compact: true))
                          : Icon(icon, size: 17, color: color),
                    ),
                    const Spacer(),
                    Icon(Icons.chevron_right_rounded, size: 18, color: LGColors.textMuted.withValues(alpha: .7)),
                  ],
                ),
                const SizedBox(height: 12),
                Text(
                  title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: LGText.inter(size: 13.5, weight: FontWeight.w700),
                ),
                const SizedBox(height: 2),
                Text(
                  detail,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: LGText.inter(size: 10.5, color: color),
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}
