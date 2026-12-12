// Follow-ups (LeadGenius 3.0 Phase 2): the one task queue for calls, emails,
// meetings and check-ins (docs/CRM.md). Overdue / today / upcoming /
// completed, only-mine, complete with notes and the next one, reschedule,
// cancel, and the in-app copy of follow-up alerts. Completing a follow-up
// never wins a deal; that is always a person's decision on the deal.
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import 'sales_screen.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

class FollowUpsScreen extends StatefulWidget {
  final int businessId;
  final String title;
  const FollowUpsScreen({super.key, required this.businessId, this.title = 'Follow-ups'});
  @override
  State<FollowUpsScreen> createState() => _FollowUpsScreenState();
}

class _FollowUpsScreenState extends State<FollowUpsScreen> {
  static const _views = {'overdue': 'Overdue', 'today': 'Today', 'upcoming': 'Upcoming', 'completed': 'Completed'};
  final _api = DashboardApi.instance;
  final List<FollowUpItem> _rows = [];
  FollowUpPage? _page;
  int _unreadAlerts = 0;
  String _view = 'overdue';
  bool _mine = false;
  bool _loading = true;
  String? _error;
  String? _message;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool more = false, String? message}) async {
    setState(() {
      _loading = true;
      _error = null;
      if (!more) _message = message;
    });
    try {
      final page = await _api.followUps(
        widget.businessId,
        view: _view,
        assigned: _mine ? 'me' : '',
        page: more ? (_page?.page ?? 0) + 1 : 1,
      );
      if (!mounted) return;
      setState(() {
        if (!more) _rows.clear();
        _rows.addAll(page.results);
        _page = page;
      });
      if (!more) _loadAlertCount();
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load follow-ups.'));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _loadAlertCount() async {
    try {
      final alerts = await _api.crmAlerts(widget.businessId);
      if (mounted) setState(() => _unreadAlerts = alerts.unread);
    } catch (_) {
      // The count is a convenience; the alerts screen shows its own error.
    }
  }

  int _count(String view) {
    final c = _page?.counts;
    if (c == null) return 0;
    return switch (view) {
      'overdue' => c.overdue,
      'today' => c.today,
      'upcoming' => c.upcoming,
      _ => -1,
    };
  }

  Future<void> _complete(FollowUpItem f) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => CompleteFollowUpDialog(businessId: widget.businessId, followUp: f),
    );
    if (ok == true) await _load(message: 'Marked as done.');
  }

  Future<void> _reschedule(FollowUpItem f) async {
    final when = await pickCrmDateTime(context, initial: f.dueAt);
    if (when == null) return;
    try {
      await _api.rescheduleFollowUp(widget.businessId, f.id, when);
      await _load(message: 'Rescheduled to ${crmWhen(when)}.');
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not reschedule it.'));
    }
  }

  Future<void> _cancel(FollowUpItem f) async {
    final sure = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('Cancel this follow-up?'),
        content: Text('"${f.title}" will no longer be due. It stays in the history.'),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: const Text('Keep it')),
          FilledButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('Cancel follow-up')),
        ],
      ),
    );
    if (sure != true) return;
    try {
      await _api.cancelFollowUp(widget.businessId, f.id);
      await _load(message: 'Cancelled.');
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not cancel it.'));
    }
  }

  Future<void> _openDeal(int dealId) async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => DealDetailScreen(businessId: widget.businessId, dealId: dealId)),
    );
    if (mounted) _load();
  }

  Future<void> _actions(FollowUpItem f) async {
    final choice = await showModalBottomSheet<String>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(title: Text(f.title, style: LGText.inter(size: 15, weight: FontWeight.w700))),
            if (f.isOpen) ...[
              ListTile(
                leading: const Icon(Icons.check_circle_outline),
                title: const Text('Mark done…'),
                onTap: () => Navigator.of(context).pop('done'),
              ),
              ListTile(
                leading: const Icon(Icons.schedule_rounded),
                title: const Text('Reschedule'),
                onTap: () => Navigator.of(context).pop('reschedule'),
              ),
              ListTile(
                leading: const Icon(Icons.block_rounded),
                title: const Text('Cancel follow-up'),
                onTap: () => Navigator.of(context).pop('cancel'),
              ),
            ],
            if (f.deal != null)
              ListTile(
                leading: const Icon(Icons.handshake_outlined),
                title: Text('Open deal: ${f.dealTitle}'),
                onTap: () => Navigator.of(context).pop('deal'),
              ),
          ],
        ),
      ),
    );
    if (!mounted) return;
    switch (choice) {
      case 'done':
        await _complete(f);
      case 'reschedule':
        await _reschedule(f);
      case 'cancel':
        await _cancel(f);
      case 'deal':
        await _openDeal(f.deal!);
    }
  }

  Future<void> _add() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AddFollowUpDialog(businessId: widget.businessId),
    );
    if (ok == true) await _load(message: 'Follow-up added.');
  }

  String _subtitle(FollowUpItem f) {
    final when = f.isOpen
        ? '${f.overdue ? 'Overdue — was due' : 'Due'} ${crmWhen(f.dueAt)}'
        : f.status == 'DONE'
        ? 'Done ${crmWhen(f.completedAt)}${f.completedBy.isEmpty ? '' : ' by ${f.completedBy}'}'
        : 'Cancelled';
    final about = [
      if (f.dealTitle.isNotEmpty) f.dealTitle,
      if (f.customerName.isNotEmpty) f.customerName,
    ].join(' · ');
    return [
      when,
      [f.kindLabel, f.assignedToName.isEmpty ? 'Unassigned' : f.assignedToName].join(' · '),
      if (about.isNotEmpty) about,
      if (!f.isOpen && f.completionNotes.isNotEmpty) f.completionNotes,
    ].join('\n');
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        actions: [
          const PageHelpButton('follow_ups'),
          IconButton(
            tooltip: _unreadAlerts > 0 ? 'Alerts ($_unreadAlerts unread)' : 'Alerts',
            icon: Badge(
              isLabelVisible: _unreadAlerts > 0,
              label: Text('$_unreadAlerts'),
              child: const Icon(Icons.notifications_none_rounded),
            ),
            onPressed: () async {
              await Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => CrmAlertsScreen(businessId: widget.businessId)),
              );
              if (mounted) _loadAlertCount();
            },
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.add_alarm_rounded),
        label: const Text('New follow-up'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
          children: [
            GuideTarget('follow_ups.list', child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final e in _views.entries)
                  ChoiceChip(
                    label: Text(_count(e.key) > 0 ? '${e.value} (${_count(e.key)})' : e.value),
                    selected: _view == e.key,
                    onSelected: (_) {
                      setState(() => _view = e.key);
                      _load();
                    },
                  ),
                FilterChip(
                  label: const Text('Only mine'),
                  selected: _mine,
                  onSelected: (v) {
                    setState(() => _mine = v);
                    _load();
                  },
                ),
              ],
            )),
            const SizedBox(height: 8),
            if (_message != null)
              Semantics(liveRegion: true, child: crmNote(_message!, color: LGColors.green)),
            if (_error != null) crmNote(_error!, color: LGColors.danger),
            if (_loading && _rows.isEmpty)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
            if (!_loading && _rows.isEmpty && _error == null)
              crmNote(switch (_view) {
                'overdue' => 'Nothing overdue.',
                'today' => 'Nothing due today.',
                'upcoming' => 'Nothing scheduled.',
                _ => 'Nothing completed yet.',
              }),
            for (final f in _rows)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  onTap: () => _actions(f),
                  title: Text(f.title, style: LGText.inter(size: 15, weight: FontWeight.w600)),
                  subtitle: Text(
                    _subtitle(f),
                    style: LGText.inter(size: 12, color: f.overdue ? LGColors.danger : LGColors.textMuted),
                  ),
                  isThreeLine: true,
                  trailing: f.isOpen
                      ? IconButton(
                          tooltip: 'Mark done',
                          icon: const Icon(Icons.check_circle_outline),
                          onPressed: () => _complete(f),
                        )
                      : null,
                ),
              ),
            if (_page?.hasMore == true)
              Center(
                child: TextButton(
                  onPressed: _loading ? null : () => _load(more: true),
                  child: const Text('Load more'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// The signed-in person's follow-up alerts (reminders, overdue,
/// escalations, daily summaries). This is the in-app copy; it is shown
/// whether or not a phone notification was delivered.
class CrmAlertsScreen extends StatefulWidget {
  final int businessId;
  const CrmAlertsScreen({super.key, required this.businessId});
  @override
  State<CrmAlertsScreen> createState() => _CrmAlertsScreenState();
}

class _CrmAlertsScreenState extends State<CrmAlertsScreen> {
  CrmAlerts? _alerts;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final alerts = await DashboardApi.instance.crmAlerts(widget.businessId);
      if (mounted) setState(() => _alerts = alerts);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load alerts.'));
    }
  }

  Future<void> _markAllRead() async {
    setState(() => _busy = true);
    try {
      await DashboardApi.instance.markCrmAlertsRead(widget.businessId);
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not update alerts.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  IconData _icon(String kind) => switch (kind) {
    'OVERDUE' => Icons.warning_amber_rounded,
    'ESCALATION' => Icons.priority_high_rounded,
    'DIGEST' => Icons.today_rounded,
    _ => Icons.alarm_rounded,
  };

  @override
  Widget build(BuildContext context) {
    final alerts = _alerts;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Alerts'),
        actions: [
          if ((alerts?.unread ?? 0) > 0)
            TextButton(onPressed: _busy ? null : _markAllRead, child: const Text('Mark all read')),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            if (_error != null) crmNote(_error!, color: LGColors.danger),
            if (alerts == null && _error == null)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
            if (alerts != null && alerts.results.isEmpty)
              crmNote('No alerts. Reminders and overdue follow-ups assigned to you appear here.'),
            for (final a in alerts?.results ?? const <CrmAlertItem>[])
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  leading: Icon(_icon(a.kind), color: a.kind == 'OVERDUE' || a.kind == 'ESCALATION' ? LGColors.warning : LGColors.cyan),
                  title: Text(
                    a.title,
                    style: LGText.inter(size: 14, weight: a.read ? FontWeight.w400 : FontWeight.w700),
                  ),
                  subtitle: Text(
                    [if (a.body.isNotEmpty) a.body, crmWhen(a.createdAt)].join('\n'),
                    style: LGText.inter(size: 12, color: LGColors.textMuted),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
