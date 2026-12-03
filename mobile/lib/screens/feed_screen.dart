import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Home shows aggregate business performance; action queues live in Chat, Leads and Notifications.
import 'package:flutter/material.dart';

import '../home_shell.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/dashboard_widgets.dart';
import '../widgets/brand_logo.dart';
import 'notifications_screen.dart';

class FeedScreen extends StatefulWidget {
  const FeedScreen({super.key, this.loadOverview});
  final Future<(BusinessOverview, QuickActions)> Function()? loadOverview;

  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> {
  Future<(BusinessOverview, QuickActions)>? _future;

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<(BusinessOverview, QuickActions)> _load() async {
    if (widget.loadOverview != null) {
      final result = await widget.loadOverview!();
      return result;
    }
    final results = await Future.wait([
      DashboardApi.instance.overview(),
      DashboardApi.instance.quickActions(),
    ]);
    final overview = results[0] as BusinessOverview;
    final actions = results[1] as QuickActions;
    return (overview, actions);
  }

  Future<void> _refresh() async {
    setState(() {
      _future = _load();
    });
    await _future;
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
          if (snapshot.hasError) {
            return _ErrorState(onRetry: _refresh);
          }
          final (overview, _) = snapshot.data!;
          final activeOpportunities =
              (overview.leadStages['NEW'] ?? 0) +
              (overview.leadStages['CONTACTED'] ?? 0) +
              (overview.leadStages['QUALIFIED'] ?? 0) +
              (overview.leadStages['BOOKED'] ?? 0);
          final won = overview.leadStages['WON'] ?? 0;

          return CustomScrollView(
            key: const ValueKey('home-scroll'),
            physics: const AlwaysScrollableScrollPhysics(),
            slivers: [
              SliverPadding(
                padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
                sliver: SliverToBoxAdapter(
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                const BrandLogo(size: 32),
                                const SizedBox(width: 8),
                                Flexible(
                                  child: FittedBox(
                                    fit: BoxFit.scaleDown,
                                    child: Text(
                                      'leadgenius',
                                      style: LGText.inter(
                                        size: 20,
                                        weight: FontWeight.w700,
                                        color: Colors.white,
                                      ).copyWith(letterSpacing: -.7),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 8),
                            Text(
                              'Home · All businesses',
                              style: LGText.inter(
                                size: 13,
                                color: LGColors.textMuted,
                                height: 1.5,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      _NotificationBell(
                        count:
                            overview.escalatedConversations +
                            overview.newLeads +
                            overview.overdueFollowUps,
                        onTap: () => Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => const NotificationsScreen(),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      _HeaderIconButton(
                        icon: Icons.add_rounded,
                        tooltip: 'New business',
                        onTap: () => showCreateBusinessSheet(context),
                      ),
                    ],
                  ),
                ),
              ),
              SliverPadding(
                padding: const EdgeInsets.fromLTRB(20, 18, 20, 0),
                sliver: SliverToBoxAdapter(
                  child: GradientText(
                    'BUSINESS NEVER SLEEPS',
                    style: LGText.orbitron(
                      size: 13,
                      weight: FontWeight.w700,
                      letterSpacing: 2,
                    ),
                  ),
                ),
              ),
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(20, 16, 20, 24),
                  child: Column(
                    children: [
                      DashboardMetrics(
                        singleRow: true,
                        compact: true,
                        items: [
                          (
                            label: 'Leads captured',
                            value: '${overview.capturedLeads}',
                            detail: '',
                          ),
                          (
                            label: 'Active opportunities',
                            value: '$activeOpportunities',
                            detail: '',
                          ),
                          (
                            label: 'Customers won',
                            value: '$won',
                            detail: '',
                          ),
                          (
                            label: 'Conversations',
                            value: '${overview.totalConversations}',
                            detail: '',
                          ),
                        ],
                      ),
                      const SizedBox(height: 18),
                      DashboardPipeline(
                        compact: true,
                        stages: overview.leadStages,
                        total: overview.capturedLeads,
                      ),
                      const SizedBox(height: 16),
                      Row(
                        children: [
                          const Icon(
                            Icons.business_outlined,
                            size: 16,
                            color: LGColors.textMuted,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              '${overview.liveBusinesses} live / ${overview.businessCount} businesses',
                              style: LGText.inter(
                                size: 12,
                                color: LGColors.textMuted,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ],
          );
        },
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
