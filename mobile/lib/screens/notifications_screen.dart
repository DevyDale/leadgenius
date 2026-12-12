import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Full-page notifications list: every escalated conversation, new lead and
// overdue follow-up across every business the tenant owns - the same data
// as Home's "Across your businesses" feed (businesses/quick-actions/), just
// as its own dedicated page instead of a quick in-place panel, reusing the
// same action cards (reply / mark contacted / snooze) so behaviour matches
// exactly.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../services/session.dart';
import 'conversation_detail_screen.dart';
import 'feed_screen.dart' show EscalatedCard, NewLeadCard, OverdueCard;
import '../widgets/page_help.dart';

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key, this.loadActions, this.initialTab = 0});
  final int initialTab;
  final Future<QuickActions> Function()? loadActions;

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  Future<QuickActions>? _future;
  String? _username;
  String? _tenantName;
  List<EscalatedItem> _escalated = [];
  List<NewLeadItem> _newLeads = [];
  List<OverdueLeadItem> _overdue = [];
  final Map<String, bool> _busy = {};
  final Map<int, TextEditingController> _replyDrafts = {};

  @override
  void initState() {
    super.initState();
    _future = _load();
    _loadIdentity();
  }

  Future<void> _loadIdentity() async {
    final name = await Session.instance.currentUsername();
    final tenant = await Session.instance.currentTenantName();
    if (mounted) {
      setState(() {
        _username = name;
        _tenantName = tenant;
      });
    }
  }

  @override
  void dispose() {
    for (final c in _replyDrafts.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<QuickActions> _load() async {
    final actions =
        await (widget.loadActions ?? DashboardApi.instance.quickActions)();
    _escalated = actions.escalated;
    _newLeads = actions.newLeads;
    _overdue = actions.overdue;
    return actions;
  }

  Future<void> _refresh() async {
    setState(() {
      _future = _load();
    });
    await _future;
  }

  bool _isBusy(String key) => _busy[key] ?? false;

  Future<void> _sendReply(EscalatedItem item) async {
    final draft = _replyDrafts[item.conversationId];
    final text = (draft?.text ?? '').trim();
    if (text.isEmpty) return;
    final key = 'reply-${item.conversationId}';
    setState(() => _busy[key] = true);
    try {
      await DashboardApi.instance.replyToConversation(
        item.businessId,
        item.conversationId,
        text,
      );
      setState(() {
        _escalated = _escalated
            .where((e) => e.conversationId != item.conversationId)
            .toList();
        draft?.clear();
      });
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Your reply was not sent. Please try again.'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _busy[key] = false);
    }
  }

  Future<void> _markLeadContacted(int businessId, int leadId) async {
    final key = 'lead-$leadId';
    setState(() => _busy[key] = true);
    try {
      await DashboardApi.instance.updateLead(
        businessId,
        leadId,
        status: 'CONTACTED',
      );
      setState(() {
        _newLeads = _newLeads.where((l) => l.leadId != leadId).toList();
        _overdue = _overdue.where((l) => l.leadId != leadId).toList();
      });
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Could not update that lead. Please try again.'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _busy[key] = false);
    }
  }

  Future<void> _snoozeLead(int businessId, int leadId) async {
    final key = 'snooze-$leadId';
    setState(() => _busy[key] = true);
    try {
      await DashboardApi.instance.updateLead(
        businessId,
        leadId,
        followUpAt: DateTime.now().add(const Duration(days: 1)),
      );
      setState(() {
        _overdue = _overdue.where((l) => l.leadId != leadId).toList();
      });
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Could not snooze that follow-up. Please try again.'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _busy[key] = false);
    }
  }

  void _openConversation(EscalatedItem item) {
    context.read<AppState>().selectBusiness(item.businessId);
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ConversationDetailScreen(
          businessId: item.businessId,
          conversationId: item.conversationId,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 3,
      initialIndex: widget.initialTab,
      child: Scaffold(
        backgroundColor: LGColors.background,
        body: SafeArea(
          child: FutureBuilder<QuickActions>(
            future: _future,
            builder: (context, snapshot) {
              final loading = snapshot.connectionState != ConnectionState.done;
              final failed = snapshot.hasError;
              final total =
                  _escalated.length + _newLeads.length + _overdue.length;
              return NestedScrollView(
                headerSliverBuilder: (context, innerBoxIsScrolled) => [
                  SliverToBoxAdapter(
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(20, 16, 20, 20),
                      child: Container(
                        padding: const EdgeInsets.all(20),
                        decoration: BoxDecoration(
                          gradient: const LinearGradient(
                            colors: [Color(0xFF153140), Color(0xFF141B2C)],
                            begin: Alignment.topLeft,
                            end: Alignment.bottomRight,
                          ),
                          borderRadius: BorderRadius.circular(24),
                          border: Border.all(
                            color: LGColors.cyan.withValues(alpha: .2),
                          ),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                CircleAvatar(
                                  radius: 25,
                                  backgroundColor: LGColors.cyan.withValues(
                                    alpha: .16,
                                  ),
                                  child: Text(
                                    _username?.isNotEmpty == true
                                        ? _username!.characters.first
                                              .toUpperCase()
                                        : '•',
                                    style: LGText.inter(
                                      size: 22,
                                      weight: FontWeight.w700,
                                      color: LGColors.cyan,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        _username?.isNotEmpty == true
                                            ? _username!
                                            : 'Your account',
                                        style: LGText.inter(
                                          size: 17,
                                          weight: FontWeight.w700,
                                        ),
                                      ),
                                      const SizedBox(height: 4),
                                      Text(
                                        _tenantName?.isNotEmpty == true
                                            ? _tenantName!
                                            : 'LeadGenius',
                                        style: LGText.inter(
                                          size: 12,
                                          color: LGColors.textMuted,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                                const PageHelpButton('notifications'),
                                if (Navigator.of(context).canPop())
                                  IconButton(
                                    tooltip: 'Close notifications',
                                    onPressed: () =>
                                        Navigator.of(context).pop(),
                                    icon: const Icon(
                                      Icons.close_rounded,
                                      size: 20,
                                    ),
                                  ),
                              ],
                            ),
                            const SizedBox(height: 24),
                            GradientText(
                              'Notifications',
                              style: LGText.orbitron(size: 23),
                            ),
                            const SizedBox(height: 12),
                            Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Icon(
                                  loading
                                      ? Icons.sync_rounded
                                      : failed
                                      ? Icons.wifi_off_rounded
                                      : total == 0
                                      ? Icons.check_circle_outline_rounded
                                      : Icons.bolt_rounded,
                                  color: LGColors.cyan,
                                  size: 18,
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: Text(
                                    loading
                                        ? 'Checking your activity…'
                                        : failed
                                        ? 'Activity unavailable. Pull to retry.'
                                        : total == 0
                                        ? "You're all caught up"
                                        : '$total ${total == 1 ? 'item needs' : 'items need'} your attention',
                                    style: LGText.inter(
                                      size: 12,
                                      height: 1.5,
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
                  ),
                ],
                body: Column(
                  children: [
                    TabBar(
                      isScrollable: true,
                      tabAlignment: TabAlignment.start,
                      padding: const EdgeInsets.symmetric(horizontal: 20),
                      labelColor: LGColors.cyan,
                      unselectedLabelColor: LGColors.textMuted,
                      indicator: BoxDecoration(
                        color: LGColors.cyan.withValues(alpha: .12),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: LGColors.cyan.withValues(alpha: .3),
                        ),
                      ),
                      indicatorSize: TabBarIndicatorSize.tab,
                      indicatorPadding: const EdgeInsets.symmetric(
                        horizontal: 3,
                        vertical: 4,
                      ),
                      dividerColor: Colors.transparent,
                      labelStyle: LGText.inter(
                        size: 13,
                        weight: FontWeight.w700,
                      ),
                      tabs: [
                        Tab(
                          text:
                              'Replies${loading || failed ? '' : ' · ${_escalated.length}'}',
                        ),
                        Tab(
                          text:
                              'New leads${loading || failed ? '' : ' · ${_newLeads.length}'}',
                        ),
                        Tab(
                          text:
                              'Follow-ups${loading || failed ? '' : ' · ${_overdue.length}'}',
                        ),
                      ],
                    ),
                    Expanded(
                      child: TabBarView(
                        children: [
                          _tabView(
                            'replies',
                            loading,
                            failed,
                            Icons.forum_outlined,
                            'No replies waiting',
                            'Customers who need a person will appear here.',
                            [
                              for (final item in _escalated)
                                EscalatedCard(
                                  item: item,
                                  busy: _isBusy('reply-${item.conversationId}'),
                                  controller: _replyDrafts.putIfAbsent(
                                    item.conversationId,
                                    () => TextEditingController(),
                                  ),
                                  onSend: () => _sendReply(item),
                                  onOpen: () => _openConversation(item),
                                ),
                            ],
                          ),
                          _tabView(
                            'leads',
                            loading,
                            failed,
                            Icons.person_add_alt_1_rounded,
                            'No new leads',
                            'New contacts ready for your first hello will appear here.',
                            [
                              for (final item in _newLeads)
                                NewLeadCard(
                                  item: item,
                                  busy: _isBusy('lead-${item.leadId}'),
                                  onMarkContacted: () => _markLeadContacted(
                                    item.businessId,
                                    item.leadId,
                                  ),
                                ),
                            ],
                          ),
                          _tabView(
                            'followups',
                            loading,
                            failed,
                            Icons.schedule_rounded,
                            'Follow-ups are clear',
                            'Overdue follow-ups will appear here so you can keep things moving.',
                            [
                              for (final item in _overdue)
                                OverdueCard(
                                  item: item,
                                  busySnooze: _isBusy('snooze-${item.leadId}'),
                                  busyContact: _isBusy('lead-${item.leadId}'),
                                  onSnooze: () =>
                                      _snoozeLead(item.businessId, item.leadId),
                                  onMarkContacted: () => _markLeadContacted(
                                    item.businessId,
                                    item.leadId,
                                  ),
                                ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
        ),
      ),
    );
  }

  Widget _tabView(
    String id,
    bool loading,
    bool failed,
    IconData icon,
    String title,
    String subtitle,
    List<Widget> cards,
  ) {
    return AppRefreshIndicator(
      onRefresh: _refresh,
      child: ListView(
        key: PageStorageKey(id),
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 24, 20, 32),
        children: loading
            ? [
                const Padding(
                  padding: EdgeInsets.all(48),
                  child: Center(child: AppLoader()),
                ),
              ]
            : failed
            ? [
                LGEmptyState(
                  icon: Icons.wifi_off_rounded,
                  title: 'Could not load notifications',
                  subtitle: 'Check your connection and try again.',
                  action: TextButton(
                    onPressed: _refresh,
                    child: const Text('Retry'),
                  ),
                ),
              ]
            : cards.isEmpty
            ? [
                Padding(
                  padding: const EdgeInsets.only(top: 24),
                  child: Column(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(22),
                        decoration: BoxDecoration(
                          color: LGColors.cyan.withValues(alpha: .06),
                          shape: BoxShape.circle,
                        ),
                        child: Icon(icon, size: 32, color: LGColors.cyan),
                      ),
                      const SizedBox(height: 22),
                      Text(
                        title,
                        textAlign: TextAlign.center,
                        style: LGText.inter(size: 19, weight: FontWeight.w700),
                      ),
                      const SizedBox(height: 10),
                      Text(
                        subtitle,
                        textAlign: TextAlign.center,
                        style: LGText.inter(
                          size: 13,
                          height: 1.6,
                          color: LGColors.textMuted,
                        ),
                      ),
                    ],
                  ),
                ),
              ]
            : [
                Padding(
                  padding: const EdgeInsets.only(bottom: 18),
                  child: Text(
                    id == 'replies'
                        ? 'WAITING FOR YOUR REPLY'
                        : id == 'leads'
                        ? 'READY FOR FIRST CONTACT'
                        : 'TIME TO FOLLOW UP',
                    style: LGText.inter(
                      size: 10,
                      weight: FontWeight.w700,
                      color: LGColors.textMuted,
                    ).copyWith(letterSpacing: 1.3),
                  ),
                ),
                for (final card in cards)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: card,
                  ),
              ],
      ),
    );
  }
}
