import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Home answers three questions, in order: how is my AI doing, what needs me
// now, and who just came in. Totals and the pipeline sit underneath.
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../home_shell.dart';
import '../services/dashboard_api.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/dashboard_widgets.dart';
import '../widgets/brand_logo.dart';
import 'ai_actions_screen.dart';
import 'knowledge_screen.dart';
import 'notifications_screen.dart';
import 'performance_screen.dart';
import 'platform_screens.dart';
import 'tab_shortcuts.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

class FeedScreen extends StatefulWidget {
  const FeedScreen({super.key, this.loadOverview, this.business, this.workspace});
  final Future<(BusinessOverview, QuickActions)> Function()? loadOverview;
  /// The business picked in the app; its "today" numbers feed "Needs you".
  final Business? business;
  final Workspace? workspace;

  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> {
  Future<(BusinessOverview, QuickActions)>? _future;
  List<DashboardWidgetData> _widgets = const [];
  String? _username;

  @override
  void initState() {
    super.initState();
    _future = _load();
    Session.instance.currentUsername().then((u) {
      if (mounted) setState(() => _username = u);
    }).catchError((_) {});
  }

  @override
  void didUpdateWidget(FeedScreen old) {
    super.didUpdateWidget(old);
    if (old.business?.id != widget.business?.id) _loadWidgets();
  }

  Future<void> _loadWidgets() async {
    final id = widget.business?.id;
    if (id == null || widget.loadOverview != null) return;
    try {
      final w = await DashboardApi.instance.dashboardWidgets(id);
      if (mounted && widget.business?.id == id) setState(() => _widgets = w);
    } catch (_) {/* "Needs you" falls back to the totals */}
  }

  Future<(BusinessOverview, QuickActions)> _load() async {
    _loadWidgets();
    if (widget.loadOverview != null) return widget.loadOverview!();
    final results = await Future.wait([
      DashboardApi.instance.overview(),
      DashboardApi.instance.quickActions(),
    ]);
    return (results[0] as BusinessOverview, results[1] as QuickActions);
  }

  Future<void> _refresh() async {
    setState(() {
      _future = _load();
    });
    await _future;
  }

  DashboardWidgetData? _widget(String id) {
    for (final w in _widgets) {
      if (w.id == id) return w;
    }
    return null;
  }

  void _goTab(int index) => TabNavigator.of(context)(index);

  String get _greeting {
    final h = DateTime.now().hour;
    return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
  }

  @override
  Widget build(BuildContext context) {
    return AppRefreshIndicator(
      color: LGColors.cyan,
      onRefresh: _refresh,
      child: FutureBuilder(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: AppLoader(color: LGColors.cyan));
          }
          if (snapshot.hasError) return _ErrorState(onRetry: _refresh);
          final (overview, actions) = snapshot.data!;
          // Home never scrolls: everything is laid out to fit the space the
          // tab has. Pull down still refreshes.
          return LayoutBuilder(
            builder: (context, box) {
              final wide = box.maxWidth >= 720;
              // Below this the page is scaled down as a whole rather than cut.
              final minHeight = wide ? 460.0 : 540.0;
              final height = math.max(box.maxHeight, minHeight);
              final page = SizedBox(
                width: box.maxWidth,
                height: height,
                child: Padding(
                  padding: EdgeInsets.fromLTRB(wide ? 24 : 16, 8, wide ? 24 : 16, 10),
                  child: wide ? _wideLayout(overview, actions, height) : _phoneLayout(overview, actions, height),
                ),
              );
              return SingleChildScrollView(
                key: const ValueKey('home-scroll'),
                physics: const AlwaysScrollableScrollPhysics(),
                child: SizedBox(
                  height: box.maxHeight,
                  child: height > box.maxHeight
                      ? FittedBox(fit: BoxFit.scaleDown, alignment: Alignment.topCenter, child: page)
                      : page,
                ),
              );
            },
          );
        },
      ),
    );
  }

  Widget _phoneLayout(BusinessOverview overview, QuickActions actions, double height) {
    final roomy = height >= 700;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _header(overview),
        SizedBox(height: roomy ? 14 : 10),
        _hero(overview, roomy: roomy),
        SizedBox(height: roomy ? 16 : 12),
        Expanded(child: _lists(overview, actions)),
        const SizedBox(height: 8),
        _footer(),
      ],
    );
  }

  Widget _wideLayout(BusinessOverview overview, QuickActions actions, double height) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      _header(overview),
      const SizedBox(height: 16),
      Expanded(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [_hero(overview, roomy: height >= 560), const SizedBox(height: 12), _footer()],
              ),
            ),
            const SizedBox(width: 18),
            Expanded(child: _lists(overview, actions)),
          ],
        ),
      ),
    ],
  );

  /// "Needs you" first, then the latest leads in whatever room is left.
  Widget _lists(BusinessOverview overview, QuickActions actions) => LayoutBuilder(
    builder: (context, box) {
      // Row heights grow with the phone's text size setting.
      final ts = MediaQuery.textScalerOf(context).scale(1).clamp(1.0, 1.8);
      final titleH = 26.0 * ts, needRowH = 50.0 * ts + 12, leadRowH = 44.0 * ts + 4, gap = 14.0;
      final needs = _needRows(overview);
      final leads = actions.newLeads;
      var room = box.maxHeight - titleH;
      // Keep space for at least one lead when there are leads to show.
      final leadReserve = leads.isEmpty ? 0.0 : gap + titleH + leadRowH + 8;
      final needFit = math.max(1, ((room - leadReserve) / needRowH).floor());
      final shownNeeds = needs.isEmpty ? 0 : math.min(needs.length, needFit);
      room -= (needs.isEmpty ? needRowH : shownNeeds * needRowH) + gap + titleH + 8;
      final leadFit = math.max(0, (room / leadRowH).floor());
      final shownLeads = math.min(leads.length, leadFit);
      final many = leads.map((l) => l.businessId).toSet().length > 1;
      final hiddenNeeds = needs.length - shownNeeds;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          GuideTarget('home.attention', child: SizedBox(
            height: titleH,
            child: _SectionTitle('NEEDS YOU',
                count: needs.length,
                action: hiddenNeeds > 0 ? '+$hiddenNeeds more' : null,
                onAction: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotificationsScreen()))),
          )),
          if (needs.isEmpty)
            SizedBox(height: needRowH - 8, child: const _AllClear())
          else
            for (var i = 0; i < shownNeeds; i++)
              Padding(padding: const EdgeInsets.only(bottom: 8), child: SizedBox(height: needRowH - 8, child: needs[i])),
          if (shownLeads > 0) ...[
            const SizedBox(height: 6),
            SizedBox(
              height: titleH,
              child: _SectionTitle('LATEST LEADS', action: 'See all', onAction: () => _goTab(tabIndexLeads)),
            ),
            DashboardPanel(
              padding: EdgeInsets.zero,
              child: Column(
                children: [
                  for (var i = 0; i < shownLeads; i++) ...[
                    if (i > 0) Divider(height: 1, indent: 58, color: Colors.white.withValues(alpha: .06)),
                    SizedBox(
                      height: leadRowH - (i > 0 ? 1 : 0),
                      child: _LeadRow(lead: leads[i], showBusiness: many, onTap: () => _goTab(tabIndexLeads)),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      );
    },
  );

  /// Performance, kept short on the left so Dale's corner stays free.
  Widget _footer() => Row(
    children: [
      Flexible(
        child: Material(
          color: LGColors.surface,
          borderRadius: BorderRadius.circular(999),
          child: InkWell(
            borderRadius: BorderRadius.circular(999),
            onTap: () => pushToolPage(context, 'Performance', const PerformanceScreen(), help: 'performance'),
            child: Container(
              height: 40,
              padding: const EdgeInsets.symmetric(horizontal: 14),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(999),
                border: Border.all(color: LGColors.border),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.insights_rounded, size: 17, color: LGColors.green),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Text('Performance across all businesses',
                        maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 12, weight: FontWeight.w700)),
                  ),
                  const SizedBox(width: 4),
                  const Icon(Icons.chevron_right_rounded, size: 18, color: LGColors.textMuted),
                ],
              ),
            ),
          ),
        ),
      ),
      const PageHelpButton('home', color: LGColors.textMuted),
      const SizedBox(width: 68),
    ],
  );

  Widget _header(BusinessOverview overview) {
    final name = (_username ?? '').trim();
    final business = widget.business;
    final app = context.read<AppState?>();
    return Row(
      children: [
        const BrandLogo(size: 34),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                name.isEmpty ? _greeting : '$_greeting, $name',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: LGText.inter(size: 17, weight: FontWeight.w800, color: Colors.white),
              ),
              const SizedBox(height: 5),
              if (business != null)
                _BusinessChip(
                  business: business,
                  canSwitch: (app?.businesses.length ?? 0) > 1,
                  businesses: app?.businesses ?? const [],
                  onSelect: (id) => app?.selectBusiness(id),
                )
              else
                Text('All businesses', style: LGText.inter(size: 12, color: LGColors.textMuted)),
            ],
          ),
        ),
        _NotificationBell(
          count: overview.escalatedConversations + overview.newLeads + overview.overdueFollowUps,
          onTap: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotificationsScreen())),
        ),
        const SizedBox(width: 8),
        _HeaderIconButton(
          icon: Icons.add_rounded,
          tooltip: 'New business',
          onTap: () => showCreateBusinessSheet(context),
        ),
      ],
    );
  }

  Widget _hero(BusinessOverview overview, {bool roomy = true}) {
    final ai = _widget('ai_performance');
    final active = ['NEW', 'CONTACTED', 'QUALIFIED', 'BOOKED']
        .fold<int>(0, (n, s) => n + (overview.leadStages[s] ?? 0));
    final won = overview.leadStages['WON'] ?? 0;
    final big = ai?.value ?? overview.totalConversations;
    final label = ai != null ? 'chats answered by your AI this week' : 'conversations so far';
    final total = overview.capturedLeads;
    return Container(
      decoration: BoxDecoration(
        gradient: LGColors.accentGradient,
        borderRadius: BorderRadius.circular(22),
        boxShadow: [BoxShadow(color: LGColors.cyan.withValues(alpha: .16), blurRadius: 28, offset: const Offset(0, 8))],
      ),
      padding: const EdgeInsets.all(1.3),
      child: Container(
        padding: EdgeInsets.fromLTRB(16, roomy ? 14 : 12, 16, roomy ? 14 : 12),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(21),
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xFF0E1A33), Color(0xFF120F2B)],
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            GradientText(
              'BUSINESS NEVER SLEEPS',
              style: LGText.orbitron(size: 10, weight: FontWeight.w700, letterSpacing: 2),
            ),
            SizedBox(height: roomy ? 10 : 8),
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text('$big',
                    key: const ValueKey('home-hero-value'),
                    style: LGText.inter(size: roomy ? 40 : 34, weight: FontWeight.w800, color: Colors.white, height: 1)),
                const SizedBox(width: 10),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(bottom: 3),
                    child: Text(label,
                        maxLines: 2,
                        style: LGText.inter(size: 12.5, color: LGColors.textPrimary, weight: FontWeight.w600, height: 1.3)),
                  ),
                ),
              ],
            ),
            if (roomy && ai != null && ai.detail.isNotEmpty) ...[
              const SizedBox(height: 6),
              Text(ai.detail,
                  maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 11, color: LGColors.textMuted)),
            ],
            SizedBox(height: roomy ? 12 : 10),
            Row(
              children: [
                _HeroStat(value: '$total', label: 'Leads', valueKey: 'home-leads'),
                _HeroStat(value: '$active', label: 'Active', valueKey: 'home-active'),
                _HeroStat(value: '$won', label: 'Won', valueKey: 'home-won', color: won > 0 ? LGColors.green : null),
                _HeroStat(value: '${overview.liveBusinesses}/${overview.businessCount}', label: 'Live'),
              ],
            ),
            SizedBox(height: roomy ? 12 : 10),
            // The pipeline, as one bar: each stage's share of all leads.
            ClipRRect(
              borderRadius: BorderRadius.circular(5),
              child: SizedBox(
                height: 7,
                child: total == 0
                    ? Container(color: Colors.white.withValues(alpha: .08))
                    : Row(
                        children: [
                          for (final s in dashboardStages)
                            if ((overview.leadStages[s] ?? 0) > 0)
                              Expanded(
                                flex: overview.leadStages[s]!,
                                child: Container(margin: const EdgeInsets.only(right: 2), color: dashboardStageColor(s)),
                              ),
                        ],
                      ),
              ),
            ),
            const SizedBox(height: 7),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              physics: const NeverScrollableScrollPhysics(),
              child: Row(
                children: [
                  for (final s in dashboardStages)
                    if (total == 0 || (overview.leadStages[s] ?? 0) > 0) ...[
                      Container(width: 6, height: 6, decoration: BoxDecoration(color: dashboardStageColor(s), shape: BoxShape.circle)),
                      const SizedBox(width: 5),
                      Text('${s[0]}${s.substring(1).toLowerCase()} ${overview.leadStages[s] ?? 0}',
                          style: LGText.inter(size: 10.5, color: LGColors.textMuted, weight: FontWeight.w600)),
                      const SizedBox(width: 12),
                    ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _needRows(BusinessOverview overview) {
    final rows = <Widget>[];
    void add(int n, IconData icon, Color color, String title, String sub, VoidCallback onTap) {
      if (n > 0) rows.add(_ActionRow(count: n, icon: icon, color: color, title: title, subtitle: sub, onTap: onTap));
    }

    final b = widget.business, ws = widget.workspace;
    add(overview.escalatedConversations, Icons.forum_rounded, LGColors.danger, 'Customers waiting for you',
        'The AI handed these to your team', () => _goTab(tabIndexInbox));
    add(overview.newLeads, Icons.person_add_alt_1_rounded, LGColors.cyan, 'New leads to contact',
        'Reach out while they’re warm', () => _goTab(tabIndexLeads));
    add(overview.overdueFollowUps, Icons.alarm_rounded, LGColors.warning, 'Overdue follow-ups', 'Promised and not done yet',
        () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => const NotificationsScreen(initialTab: 2))));
    if (b != null) {
      add(_widget('pending_approvals')?.value ?? 0, Icons.verified_user_rounded, LGColors.purple,
          'AI actions to approve', 'The AI is waiting for your OK',
          () => pushTool(context, AiActionsScreen(businessId: b.id, businessName: b.name)));
      add(_widget('unanswered_questions')?.value ?? 0, Icons.help_outline_rounded, LGColors.pink,
          'Questions the AI couldn’t answer', 'Add the answer once, it learns',
          () => pushToolPage(context, b.name, const KnowledgeScreen(), help: 'knowledge'));
      if (ws != null) {
        add(_widget('reservation_requests')?.value ?? 0, Icons.event_seat_rounded, LGColors.green,
            'Table requests to confirm', 'Upcoming, not confirmed',
            () => pushTool(context, RequestsScreen(
                businessId: b.id, title: ws.label('requests', 'Requests'), locations: ws.locations)));
      }
    }
    return rows;
  }
}

class _BusinessChip extends StatelessWidget {
  const _BusinessChip({required this.business, required this.canSwitch, required this.businesses, required this.onSelect});
  final Business business;
  final bool canSwitch;
  final List<Business> businesses;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (business.status) {
      'LIVE' => ('Live', LGColors.green),
      'PAUSED' => ('Paused', LGColors.warning),
      'READY' => ('Ready', LGColors.cyan),
      _ => ('Setting up', LGColors.cyan),
    };
    final chip = Container(
      padding: const EdgeInsets.fromLTRB(10, 7, 12, 7),
      decoration: BoxDecoration(
        color: LGColors.surface,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: LGColors.border),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(
              color: color,
              shape: BoxShape.circle,
              boxShadow: [BoxShadow(color: color.withValues(alpha: .6), blurRadius: 8)],
            ),
          ),
          const SizedBox(width: 8),
          Flexible(
            child: Text(business.name,
                maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 12.5, weight: FontWeight.w700)),
          ),
          const SizedBox(width: 6),
          Text('· $label', style: LGText.inter(size: 12, color: color, weight: FontWeight.w600)),
          if (canSwitch) ...[
            const SizedBox(width: 4),
            const Icon(Icons.expand_more_rounded, size: 18, color: LGColors.textMuted),
          ],
        ],
      ),
    );
    if (!canSwitch) return Align(alignment: Alignment.centerLeft, child: chip);
    return Align(
      alignment: Alignment.centerLeft,
      child: PopupMenuButton<int>(
        tooltip: 'Switch business',
        onSelected: onSelect,
        itemBuilder: (_) => [for (final b in businesses) PopupMenuItem(value: b.id, child: Text(b.name))],
        child: chip,
      ),
    );
  }
}

class _HeroStat extends StatelessWidget {
  const _HeroStat({required this.value, required this.label, this.valueKey, this.color});
  final String value, label;
  final String? valueKey;
  final Color? color;

  @override
  Widget build(BuildContext context) => Expanded(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(value,
            key: valueKey == null ? null : ValueKey<String>(valueKey!),
            style: LGText.inter(size: 18, weight: FontWeight.w800, color: color ?? Colors.white)),
        const SizedBox(height: 2),
        Text(label, style: LGText.inter(size: 11, color: LGColors.textMuted)),
      ],
    ),
  );
}

class _SectionTitle extends StatelessWidget {
  const _SectionTitle(this.text, {this.count, this.action, this.onAction});
  final String text;
  final int? count;
  final String? action;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Text(text, style: LGText.inter(size: 11, weight: FontWeight.w800, color: LGColors.textMuted).copyWith(letterSpacing: 1.6)),
      if (count != null && count! > 0) ...[
        const SizedBox(width: 8),
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 1),
          decoration: BoxDecoration(color: LGColors.pink, borderRadius: BorderRadius.circular(999)),
          child: Text('$count', style: LGText.inter(size: 10.5, weight: FontWeight.w800, color: Colors.white)),
        ),
      ],
      const Spacer(),
      if (action != null)
        GestureDetector(
          onTap: onAction,
          child: Text(action!, style: LGText.inter(size: 12, weight: FontWeight.w700, color: LGColors.cyan)),
        ),
    ],
  );
}

class _ActionRow extends StatelessWidget {
  const _ActionRow({required this.count, required this.icon, required this.color, required this.title, required this.subtitle, required this.onTap});
  final int count;
  final IconData icon;
  final Color color;
  final String title, subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: LGColors.surface,
    borderRadius: BorderRadius.circular(16),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(16),
      child: Container(
        padding: const EdgeInsets.fromLTRB(12, 0, 10, 0),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(16),
          border: Border(left: BorderSide(color: color, width: 3)),
        ),
        child: Row(
          children: [
            Container(
              width: 38,
              height: 38,
              decoration: BoxDecoration(color: color.withValues(alpha: .14), borderRadius: BorderRadius.circular(12)),
              child: Icon(icon, size: 19, color: color),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 13.5, weight: FontWeight.w700)),
                  const SizedBox(height: 2),
                  Text(subtitle, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Text('$count', style: LGText.inter(size: 20, weight: FontWeight.w800, color: color)),
            const SizedBox(width: 2),
            Icon(Icons.chevron_right_rounded, size: 20, color: LGColors.textMuted.withValues(alpha: .7)),
          ],
        ),
      ),
    ),
  );
}

class _AllClear extends StatelessWidget {
  const _AllClear();
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12),
    decoration: BoxDecoration(
      color: LGColors.green.withValues(alpha: .07),
      borderRadius: BorderRadius.circular(16),
      border: Border.all(color: LGColors.green.withValues(alpha: .25)),
    ),
    child: Row(
      children: [
        Container(
          width: 38,
          height: 38,
          decoration: BoxDecoration(color: LGColors.green.withValues(alpha: .15), shape: BoxShape.circle),
          child: const Icon(Icons.check_rounded, color: LGColors.green, size: 20),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('All clear', maxLines: 1, style: LGText.inter(size: 14, weight: FontWeight.w700)),
              Text('Nothing needs you right now. Your AI is on it.',
                  maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
            ],
          ),
        ),
      ],
    ),
  );
}

class _LeadRow extends StatelessWidget {
  const _LeadRow({required this.lead, required this.showBusiness, required this.onTap});
  final NewLeadItem lead;
  final bool showBusiness;
  final VoidCallback onTap;

  static const _tints = [LGColors.cyan, LGColors.purple, LGColors.pink, LGColors.green, LGColors.warning];

  String get _ago {
    final d = DateTime.now().difference(lead.createdAt);
    if (d.inMinutes < 1) return 'now';
    if (d.inMinutes < 60) return '${d.inMinutes}m';
    if (d.inHours < 24) return '${d.inHours}h';
    return '${d.inDays}d';
  }

  @override
  Widget build(BuildContext context) {
    final name = lead.name.trim().isEmpty ? 'New lead' : lead.name.trim();
    final parts = name.split(RegExp(r'\s+'));
    final unnamed = lead.name.trim().isEmpty || lead.name.trim() == 'New lead';
    final initials = unnamed ? '?' : (parts.length > 1 ? '${parts[0][0]}${parts[1][0]}' : parts[0][0]).toUpperCase();
    final tint = unnamed ? LGColors.textMuted : _tints[name.codeUnits.fold<int>(0, (a, c) => a + c) % _tints.length];
    final sub = [
      if (lead.contact.isNotEmpty) lead.contact else 'No contact yet',
      if (showBusiness) lead.businessName,
    ].join(' · ');
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14),
        child: Row(
          children: [
            CircleAvatar(
              radius: 16,
              backgroundColor: tint.withValues(alpha: .2),
              child: Text(initials, style: LGText.inter(size: 12, weight: FontWeight.w800, color: tint)),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(name, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 13.5, weight: FontWeight.w700)),
                  Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(_ago, style: LGText.inter(size: 11, color: LGColors.textMuted)),
                const SizedBox(height: 5),
                Container(width: 7, height: 7, decoration: BoxDecoration(color: urgencyColor(lead.urgency), shape: BoxShape.circle)),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _NotificationBell extends StatelessWidget {
  final int count;
  final VoidCallback onTap;
  const _NotificationBell({required this.count, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(10),
          child: Stack(
            clipBehavior: Clip.none,
            children: [
              const Icon(
                Icons.notifications_rounded,
                color: LGColors.textPrimary,
                size: 22,
              ),
              if (count > 0)
                Positioned(
                  right: -4,
                  top: -4,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 5,
                      vertical: 1,
                    ),
                    constraints: const BoxConstraints(minWidth: 16),
                    decoration: const BoxDecoration(
                      color: LGColors.danger,
                      borderRadius: BorderRadius.all(Radius.circular(999)),
                    ),
                    child: Text(
                      count > 99 ? '99+' : '$count',
                      textAlign: TextAlign.center,
                      style: LGText.inter(
                        size: 10,
                        weight: FontWeight.w700,
                        color: Colors.white,
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _HeaderIconButton extends StatelessWidget {
  final IconData icon;
  final String tooltip;
  final VoidCallback onTap;
  const _HeaderIconButton({
    required this.icon,
    required this.tooltip,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      shape: const CircleBorder(),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(10),
          child: Tooltip(
            message: tooltip,
            child: Icon(icon, color: LGColors.cyan, size: 22),
          ),
        ),
      ),
    );
  }
}

Color urgencyColor(String urgency) => switch (urgency) {
  'CRITICAL' => LGColors.danger,
  'HIGH' => LGColors.warning,
  'MEDIUM' => LGColors.cyan,
  _ => LGColors.textMuted,
};

class EscalatedCard extends StatelessWidget {
  final EscalatedItem item;
  final bool busy;
  final TextEditingController controller;
  final VoidCallback onSend;
  final VoidCallback onOpen;
  const EscalatedCard({
    super.key,
    required this.item,
    required this.busy,
    required this.controller,
    required this.onSend,
    required this.onOpen,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Material(
        color: LGColors.surfaceAlt,
        borderRadius: BorderRadius.circular(14),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: onOpen,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        item.businessName,
                        style: LGText.inter(size: 12, weight: FontWeight.w700),
                      ),
                    ),
                    LGStatusPill(
                      label: item.urgency,
                      color: urgencyColor(item.urgency),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  item.lastMessage.isEmpty
                      ? '(no messages yet)'
                      : item.lastMessage,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: controller,
                        onTap: () {},
                        style: LGText.inter(size: 13),
                        decoration: const InputDecoration(
                          isDense: true,
                          hintText: 'Reply as yourself…',
                        ),
                        onSubmitted: (_) => onSend(),
                      ),
                    ),
                    const SizedBox(width: 8),
                    SizedBox(
                      width: 88,
                      height: 40,
                      child: GradientButton(
                        label: 'Send',
                        loading: busy,
                        onPressed: onSend,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class NewLeadCard extends StatelessWidget {
  final NewLeadItem item;
  final bool busy;
  final VoidCallback onMarkContacted;
  const NewLeadCard({
    super.key,
    required this.item,
    required this.busy,
    required this.onMarkContacted,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Material(
        color: LGColors.surfaceAlt,
        borderRadius: BorderRadius.circular(14),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      item.name,
                      style: LGText.inter(size: 13, weight: FontWeight.w700),
                    ),
                  ),
                  LGStatusPill(
                    label: item.urgency,
                    color: urgencyColor(item.urgency),
                  ),
                ],
              ),
              const SizedBox(height: 2),
              Text(
                [
                  item.businessName,
                  if (item.contact.isNotEmpty) item.contact,
                ].join(' · '),
                style: LGText.inter(size: 11, color: LGColors.textMuted),
              ),
              const SizedBox(height: 10),
              SizedBox(
                height: 36,
                child: OutlinedButton(
                  onPressed: busy ? null : onMarkContacted,
                  child: busy
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: AppLoader(compact: true),
                        )
                      : const Text('Mark contacted'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class OverdueCard extends StatelessWidget {
  final OverdueLeadItem item;
  final bool busySnooze;
  final bool busyContact;
  final VoidCallback onSnooze;
  final VoidCallback onMarkContacted;
  const OverdueCard({
    super.key,
    required this.item,
    required this.busySnooze,
    required this.busyContact,
    required this.onSnooze,
    required this.onMarkContacted,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Material(
        color: LGColors.surfaceAlt,
        borderRadius: BorderRadius.circular(14),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      item.name,
                      style: LGText.inter(size: 13, weight: FontWeight.w700),
                    ),
                  ),
                  Text(
                    'Due ${formatTimeAgo(item.followUpAt)}',
                    style: LGText.inter(size: 11, color: LGColors.danger),
                  ),
                ],
              ),
              const SizedBox(height: 2),
              Text(
                [
                  item.businessName,
                  if (item.contact.isNotEmpty) item.contact,
                ].join(' · '),
                style: LGText.inter(size: 11, color: LGColors.textMuted),
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  SizedBox(
                    height: 36,
                    child: OutlinedButton(
                      onPressed: busySnooze ? null : onSnooze,
                      child: busySnooze
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: AppLoader(compact: true),
                            )
                          : const Text('Snooze 1 day'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  SizedBox(
                    width: 140,
                    height: 36,
                    child: GradientButton(
                      label: 'Mark contacted',
                      loading: busyContact,
                      onPressed: onMarkContacted,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

String formatTimeAgo(DateTime when) {
  final seconds = DateTime.now().difference(when).inSeconds;
  if (seconds.abs() < 60) return 'now';
  final minutes = seconds ~/ 60;
  if (minutes.abs() < 60) return '${minutes.abs()}m ago';
  final hours = minutes ~/ 60;
  if (hours.abs() < 24) return '${hours.abs()}h ago';
  final days = hours ~/ 24;
  return '${days.abs()}d ago';
}

class _ErrorState extends StatelessWidget {
  final VoidCallback onRetry;
  const _ErrorState({required this.onRetry});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: LGEmptyState(
        icon: Icons.wifi_off_rounded,
        title: 'Could not load your overview',
        subtitle: 'Check your connection and try again.',
        action: SizedBox(
          width: 140,
          child: GradientButton(label: 'RETRY', onPressed: onRetry),
        ),
      ),
    );
  }
}
