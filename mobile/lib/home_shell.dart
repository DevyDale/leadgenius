import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Shared mobile navigation and business-scoped workspace.
import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';

import 'screens/tab_shortcuts.dart';
import 'widgets/shortcut_strip.dart';
import 'screens/inbox_screen.dart';
import 'screens/install_screen.dart';
import 'screens/workspace_screen.dart';
import 'screens/feed_screen.dart';
import 'screens/leads_screen.dart';
import 'screens/notifications_screen.dart';
import 'screens/settings_screen.dart';
import 'services/dale_guide.dart';
import 'services/dashboard_api.dart';
import 'services/live_alerts.dart';
import 'services/navigation.dart';
import 'state/app_state.dart';
import 'theme.dart';
import 'widgets/create_business_sheet.dart';
import 'widgets/dale_fab.dart';
import 'widgets/floating_navigation.dart';
import 'services/guide.dart';

class _Tab {
  final String label;
  final IconData icon;
  final Widget Function() builder;
  const _Tab(this.label, this.icon, this.builder);
}

const tabIndexOverview = 0;
const tabIndexInbox = 1;
const tabIndexLeads = 2;

final _tabs = <_Tab>[
  _Tab('Home', CupertinoIcons.house, () => const _HomeTab()),
  _Tab('Inbox', CupertinoIcons.chat_bubble_2, () => const _InboxTab()),
  _Tab('Leads', CupertinoIcons.chart_bar, () => const _LeadsTab()),
  _Tab('Business', CupertinoIcons.briefcase, () => const WorkspaceScreen()),
  _Tab('Account', CupertinoIcons.person, () => const SettingsScreen()),
];

/// Lets a tab's own content switch the bottom nav/rail to another tab (the
/// Home page's notification bell jumps straight to Inbox or Leads) without
/// every screen needing a callback threaded through its constructor.
class TabNavigator extends InheritedWidget {
  final ValueChanged<int> navigateTo;
  const TabNavigator({
    super.key,
    required this.navigateTo,
    required super.child,
  });

  static ValueChanged<int> of(BuildContext context) {
    final widget = context.dependOnInheritedWidgetOfExactType<TabNavigator>();
    assert(widget != null, 'TabNavigator.of() called outside a HomeShell tab');
    return widget!.navigateTo;
  }

  @override
  bool updateShouldNotify(TabNavigator oldWidget) =>
      navigateTo != oldWidget.navigateTo;
}

/// The Inbox tab is the web's Inbox: every channel, take over, assign.
class _InboxTab extends StatelessWidget {
  const _InboxTab();
  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;
    if (business == null) return const SizedBox.shrink();
    final ws = app.selectedWorkspace;
    return InboxScreen(
      key: ValueKey('inbox-${business.id}-${ws?.userId}'),
      businessId: business.id,
      businessName: business.name,
      userId: ws?.userId ?? 0,
      canManage: app.canManageSelected,
      embedded: true,
      shortcuts: LGShortcutStrip(
        items: inboxShortcuts(context, business.id, ws),
      ),
    );
  }
}

/// Home: totals for every business, then today for the selected one.
class _HomeTab extends StatelessWidget {
  const _HomeTab();
  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;
    return FeedScreen(business: business, workspace: app.selectedWorkspace);
  }
}

/// Leads: the pipeline, with customers, deals, tasks and outreach on top.
class _LeadsTab extends StatelessWidget {
  const _LeadsTab();
  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;
    return LeadsScreen(
      shortcuts: business == null
          ? null
          : LGShortcutStrip(
              items: salesShortcuts(
                context,
                business.id,
                app.selectedWorkspace,
              ),
            ),
    );
  }
}

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  late final AppState _appState;

  @override
  void initState() {
    super.initState();
    _appState = AppState()
      // Dale sees the business on screen, like the web guide.
      ..addListener(() {
        daleBusinessId = _appState.selectedBusinessId;
        GuideContext.instance.switchBusiness(daleBusinessId);
      });
    _appState.loadBusinesses();
    // Pop-up alerts while the app is open (see services/live_alerts.dart).
    LiveAlerts.instance
      ..minUrgency = (() => {
        for (final b in _appState.businesses) b.id: b.pushMinUrgency,
      })
      ..openTab = ((tab) {
        AppNavigator.content?.push(
          MaterialPageRoute(
            builder: (_) => ChangeNotifierProvider<AppState>.value(
              value: _appState,
              child: NotificationsScreen(initialTab: tab),
            ),
          ),
        );
      })
      ..start();
  }

  @override
  void dispose() {
    LiveAlerts.instance.stop();
    _appState.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider<AppState>.value(
      value: _appState,
      child: const _MaterialShell(),
    );
  }
}

class _MaterialShell extends StatefulWidget {
  const _MaterialShell();

  @override
  State<_MaterialShell> createState() => _MaterialShellState();
}

class _MaterialShellState extends State<_MaterialShell> {
  int _index = 0;
  late final _guideOpeners = guideToolOpeners(() => context);

  // The tab on show, for the rail layout's content navigator (its first
  // page is built once, so it listens rather than being rebuilt).
  final _tab = ValueNotifier<int>(0);

  void _navigateTo(int index) {
    // Changing tab closes any screen opened beside the rail.
    AppNavigator.contentKey.currentState?.popUntil((route) => route.isFirst);
    _tab.value = index;
    setState(() => _index = index);
  }

  @override
  void initState() {
    super.initState();
    _guideOpeners.forEach(GuideRouter.instance.register);
  }

  @override
  void dispose() {
    _guideOpeners.forEach(GuideRouter.instance.unregister);
    _tab.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // Three layouts, like the web dashboard:
    // phones (under 700): floating bottom bar;
    // tablets and unfolded foldables (700-1179): a rail, labels under icons;
    // large screens (1180+): an extended rail, labels beside icons.
    // On the rail layouts a tab's screens open beside the rail.
    final width = MediaQuery.sizeOf(context).width;
    if (width >= 700) {
      final extended = width >= 1180;
      return Scaffold(
        body: DraggableDale(
          currentScreen: _tabs[_index].label.toLowerCase(),
          onOpenTab: _navigateTo,
          child: SafeArea(
            child: Row(
              children: [
                NavigationRail(
                  backgroundColor: LGColors.surface,
                  selectedIndex: _index,
                  onDestinationSelected: _navigateTo,
                  extended: extended,
                  minExtendedWidth: 208,
                  labelType: extended
                      ? NavigationRailLabelType.none
                      : NavigationRailLabelType.all,
                  groupAlignment: -0.85,
                  destinations: [
                    for (final tab in _tabs)
                      NavigationRailDestination(
                        icon: Icon(tab.icon),
                        label: Text(tab.label),
                      ),
                  ],
                ),
                const VerticalDivider(
                  width: 1,
                  thickness: 1,
                  color: LGColors.border,
                ),
                Expanded(
                  // Its own semantics container: a nested navigator would
                  // otherwise hide the rail from screen readers.
                  child: Semantics(
                    container: true,
                    child: NavigatorPopHandler(
                      onPopWithResult: (_) =>
                          AppNavigator.contentKey.currentState?.maybePop(),
                      child: Navigator(
                        key: AppNavigator.contentKey,
                        onGenerateRoute: (_) => MaterialPageRoute(
                          builder: (_) => ValueListenableBuilder<int>(
                            valueListenable: _tab,
                            builder: (_, index, _) => TabNavigator(
                              navigateTo: _navigateTo,
                              child: _ShellScaffold(
                                index: index,
                                embedded: true,
                              ),
                            ),
                          ),
                        ),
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
    return Scaffold(
      body: DraggableDale(
        currentScreen: _tabs[_index].label.toLowerCase(),
        onOpenTab: _navigateTo,
        child: TabNavigator(
          navigateTo: _navigateTo,
          child: _ShellScaffold(index: _index, embedded: true),
        ),
      ),
      bottomNavigationBar: FloatingNavigation(
        selectedIndex: _index,
        onSelected: _navigateTo,
        destinations: [
          for (final tab in _tabs) (label: tab.label, icon: tab.icon),
        ],
      ),
    );
  }
}

/// The shared chrome every tab sits inside: a title + business switcher app
/// bar (mirrors receptionist.html's top bar, present on every page there),
/// then either the tab's content or a "create your first business" prompt
/// if the account has none yet.
class _ShellScaffold extends StatelessWidget {
  final int index;
  final bool embedded;
  const _ShellScaffold({required this.index, this.embedded = false});

  @override
  Widget build(BuildContext context) {
    final tab = _tabs[index];
    final body = Stack(
      children: [
        const LGHeaderGlow(),
        Column(
          children: [
            const SafeArea(bottom: false, child: SizedBox(height: 12)),
            Expanded(
              child: Consumer<AppState>(
                builder: (context, app, _) {
                  // Settings (last tab) works with zero businesses too -
                  // signing out or changing your password shouldn't
                  // require adding a business first. Every other tab
                  // needs a selected business.
                  final isSettingsTab = index == _tabs.length - 1;
                  if (app.loading && app.businesses.isEmpty && !isSettingsTab) {
                    return const Center(child: AppLoader(color: LGColors.cyan));
                  }
                  if (app.businesses.isEmpty && !isSettingsTab) {
                    if (app.error != null) {
                      return Center(
                        child: SingleChildScrollView(
                          child: LGEmptyState(
                            icon: Icons.cloud_off_rounded,
                            title: 'Unable to load businesses',
                            subtitle: app.error!,
                            action: OutlinedButton.icon(
                              onPressed: app.loadBusinesses,
                              icon: const Icon(Icons.refresh_rounded, size: 18),
                              label: const Text('Try again'),
                            ),
                          ),
                        ),
                      );
                    }
                    return const _NoBusinessState();
                  }
                  return Align(
                    alignment: Alignment.topCenter,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1100),
                      child: tab.builder(),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ],
    );

    if (embedded) return body;
    return Scaffold(body: body);
  }
}

class BusinessPickerButton extends StatelessWidget {
  final AppState app;
  const BusinessPickerButton({super.key, required this.app});

  @override
  Widget build(BuildContext context) {
    return OutlinedButton.icon(
      icon: const Icon(Icons.business_rounded, size: 18),
      label: Text(
        app.businesses
            .firstWhere(
              (b) => b.id == app.selectedBusinessId,
              orElse: () => app.businesses.first,
            )
            .name,
        overflow: TextOverflow.ellipsis,
      ),
      onPressed: () => showDialog<void>(
        context: context,
        builder: (dialogContext) {
          var query = '';
          // Loaded once per dialog open - same per-business stats
          // (chats/leads/needs attention) as receptionist.html's Business
          // performance table, so picking a business shows which ones
          // actually need you, not just a bare name list.
          final statsFuture = DashboardApi.instance.overview();
          return StatefulBuilder(
            builder: (context, update) {
              return Dialog(
                backgroundColor: LGColors.surface,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(
                    maxWidth: 520,
                    maxHeight: 560,
                  ),
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                'Your businesses',
                                style: LGText.orbitron(size: 18),
                              ),
                            ),
                            IconButton(
                              tooltip: 'Close',
                              onPressed: () => Navigator.pop(dialogContext),
                              icon: const Icon(Icons.close),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          autofocus: true,
                          decoration: const InputDecoration(
                            labelText: 'Search businesses',
                            prefixIcon: Icon(Icons.search),
                          ),
                          onChanged: (value) => update(() => query = value),
                        ),
                        const SizedBox(height: 12),
                        Flexible(
                          child: FutureBuilder<BusinessOverview>(
                            future: statsFuture,
                            builder: (context, snapshot) {
                              final rowsById = {
                                for (final row
                                    in snapshot.data?.businesses ?? const [])
                                  row.id: row,
                              };
                              final matches = app.businesses
                                  .where(
                                    (b) => b.name.toLowerCase().contains(
                                      query.toLowerCase(),
                                    ),
                                  )
                                  .toList();
                              // Businesses needing a reply or follow-up
                              // first, same ordering as the web dashboard's
                              // Business performance table.
                              matches.sort((a, b) {
                                final ra = rowsById[a.id];
                                final rb = rowsById[b.id];
                                final na =
                                    (ra?.escalatedConversations ?? 0) +
                                    (ra?.overdueFollowUps ?? 0);
                                final nb =
                                    (rb?.escalatedConversations ?? 0) +
                                    (rb?.overdueFollowUps ?? 0);
                                if (na != nb) return nb.compareTo(na);
                                final newA = ra?.newLeads ?? 0;
                                final newB = rb?.newLeads ?? 0;
                                if (newA != newB) return newB.compareTo(newA);
                                return a.name.toLowerCase().compareTo(
                                  b.name.toLowerCase(),
                                );
                              });
                              if (matches.isEmpty) {
                                return const Padding(
                                  padding: EdgeInsets.all(20),
                                  child: Text(
                                    'No businesses match your search.',
                                  ),
                                );
                              }
                              return ListView.builder(
                                shrinkWrap: true,
                                itemCount: matches.length,
                                itemBuilder: (context, index) {
                                  final business = matches[index];
                                  final stats = rowsById[business.id];
                                  return ListTile(
                                    title: Text(business.name),
                                    subtitle: stats == null
                                        ? Text(business.status)
                                        : _BusinessStatsLine(stats: stats),
                                    isThreeLine:
                                        stats != null &&
                                        (stats.escalatedConversations > 0 ||
                                            stats.newLeads > 0 ||
                                            stats.overdueFollowUps > 0),
                                    trailing: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        if (business.id ==
                                            app.selectedBusinessId)
                                          const Padding(
                                            padding: EdgeInsets.only(right: 4),
                                            child: Icon(
                                              Icons.check_circle,
                                              color: LGColors.cyan,
                                            ),
                                          ),
                                        IconButton(
                                          tooltip: 'Delete business',
                                          icon: const Icon(
                                            Icons.delete_outline_rounded,
                                            color: LGColors.danger,
                                            size: 20,
                                          ),
                                          onPressed: () =>
                                              _confirmDeleteBusiness(
                                                dialogContext,
                                                context,
                                                app,
                                                business,
                                              ),
                                        ),
                                      ],
                                    ),
                                    onTap: () {
                                      app.selectBusiness(business.id);
                                      Navigator.pop(dialogContext);
                                    },
                                  );
                                },
                              );
                            },
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              );
            },
          );
        },
      ),
    );
  }
}

class _BusinessStatsLine extends StatelessWidget {
  final BusinessOverviewRow stats;
  const _BusinessStatsLine({required this.stats});

  @override
  Widget build(BuildContext context) {
    final needsAttention =
        stats.escalatedConversations + stats.overdueFollowUps;
    return Padding(
      padding: const EdgeInsets.only(top: 2),
      child: Wrap(
        spacing: 8,
        runSpacing: 4,
        children: [
          Text(
            stats.status,
            style: LGText.inter(size: 11, color: LGColors.textMuted),
          ),
          Text(
            '${stats.totalConversations} chats · ${stats.capturedLeads} leads',
            style: LGText.inter(size: 11, color: LGColors.textMuted),
          ),
          if (needsAttention > 0)
            Text(
              '$needsAttention need a reply',
              style: LGText.inter(
                size: 11,
                weight: FontWeight.w700,
                color: LGColors.danger,
              ),
            ),
          if (stats.newLeads > 0)
            Text(
              '${stats.newLeads} new leads',
              style: LGText.inter(
                size: 11,
                weight: FontWeight.w700,
                color: LGColors.purple,
              ),
            ),
        ],
      ),
    );
  }
}

void _confirmDeleteBusiness(
  BuildContext dialogContext,
  BuildContext pickerContext,
  AppState app,
  Business business,
) {
  showDialog<void>(
    context: dialogContext,
    builder: (confirmContext) => AlertDialog(
      backgroundColor: LGColors.surface,
      title: Text('Delete ${business.name}?'),
      content: const Text(
        'This permanently deletes this business and all of its '
        "conversations, leads, and knowledge base. This can't be undone.",
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(confirmContext),
          child: const Text('Cancel'),
        ),
        TextButton(
          onPressed: () async {
            Navigator.pop(confirmContext);
            try {
              await app.deleteBusiness(business.id);
              if (dialogContext.mounted) Navigator.pop(dialogContext);
            } catch (_) {
              if (pickerContext.mounted) {
                ScaffoldMessenger.of(pickerContext).showSnackBar(
                  const SnackBar(
                    content: Text('Could not delete that business.'),
                  ),
                );
              }
            }
          },
          child: Text(
            'Delete permanently',
            style: TextStyle(color: LGColors.danger),
          ),
        ),
      ],
    ),
  );
}

void showCreateBusinessSheet(BuildContext context) {
  final appState = context.read<AppState>();
  final previousIds = {for (final b in appState.businesses) b.id};
  showModalBottomSheet(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    backgroundColor: const Color(0xFF090C10),
    constraints: const BoxConstraints(maxWidth: 480),
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
    ),
    clipBehavior: Clip.antiAlias,
    builder: (_) => CreateBusinessSheet(onCreate: appState.createBusiness),
  ).then((_) {
    // Like the web: a new business with a website goes straight to
    // Website chat, which connects and starts learning by itself.
    final before = previousIds;
    final added = appState.businesses
        .where((b) => !before.contains(b.id))
        .toList();
    if (added.isEmpty || added.first.websiteUrl.isEmpty || !context.mounted) {
      return;
    }
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider.value(
          value: appState,
          child: InstallScreen(businessId: added.first.id),
        ),
      ),
    );
  });
}

class _NoBusinessState extends StatelessWidget {
  const _NoBusinessState();

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        return SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: constraints.maxHeight),
            child: Center(
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 28,
                  vertical: 24,
                ),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 360),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      ExcludeSemantics(
                        child: Lottie.asset(
                          'assets/empty_box.json',
                          width: 270,
                          height: 270,
                          fit: BoxFit.contain,
                          animate: !MediaQuery.disableAnimationsOf(context),
                        ),
                      ),
                      const SizedBox(height: 20),
                      Text(
                        "Let's build your first AI receptionist",
                        textAlign: TextAlign.center,
                        style: LGText.orbitron(size: 20, height: 1.45),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        'Add your website. We’ll learn your business and get your chatbot ready to help customers.',
                        textAlign: TextAlign.center,
                        style: LGText.inter(
                          size: 14,
                          color: LGColors.textMuted,
                          height: 1.6,
                        ),
                      ),
                      const SizedBox(height: 28),
                      SizedBox(
                        width: double.infinity,
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            gradient: const LinearGradient(
                              colors: [LGColors.cyan, LGColors.purple],
                            ),
                            borderRadius: BorderRadius.circular(16),
                            boxShadow: [
                              BoxShadow(
                                color: LGColors.cyan.withValues(alpha: .18),
                                blurRadius: 20,
                                offset: const Offset(0, 6),
                              ),
                            ],
                          ),
                          child: Material(
                            color: Colors.transparent,
                            borderRadius: BorderRadius.circular(16),
                            child: InkWell(
                              borderRadius: BorderRadius.circular(16),
                              onTap: () => showCreateBusinessSheet(context),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 20,
                                  vertical: 18,
                                ),
                                child: Row(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    const Icon(
                                      Icons.add_rounded,
                                      size: 20,
                                      color: Colors.white,
                                    ),
                                    const SizedBox(width: 10),
                                    Flexible(
                                      child: Text(
                                        'Add your business',
                                        textAlign: TextAlign.center,
                                        style: LGText.inter(
                                          size: 15,
                                          weight: FontWeight.w700,
                                          color: Colors.white,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
