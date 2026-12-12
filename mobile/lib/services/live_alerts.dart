// Pop-up alerts while the app is open: the mobile counterpart of the web's
// push notifications. Every 20 seconds (and whenever the app comes back to
// the foreground) it reads the same list as the notification bell
// (businesses/quick-actions/) and pops a banner for anything new: a customer
// waiting for a reply (at or above the business's chosen urgency), a new
// lead, or a follow-up that just became overdue. Tapping opens the matching
// tab of Notifications.
//
// Limits, honestly: this needs the app open (or just reopened). Alerts while
// the app is closed need a native push service (Firebase / APNs), which this
// build does not include; the web dashboard's browser push still covers that.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../theme.dart';
import 'dashboard_api.dart';
import 'navigation.dart';
import 'session.dart';

const _rank = {'LOW': 0, 'MEDIUM': 1, 'HIGH': 2, 'CRITICAL': 3};

class LiveAlert {
  final String key, title, body;
  final int tab;
  final Color color;
  final IconData icon;
  const LiveAlert(this.key, this.title, this.body, this.tab, this.color, this.icon);
}

/// Pure: which alerts are new since [seen], respecting each business's
/// minimum urgency. Kept separate so it can be tested without a server.
List<LiveAlert> newAlerts(QuickActions q, Set<String> seen, Map<int, String> minUrgency) {
  final out = <LiveAlert>[];
  for (final e in q.escalated) {
    final key = 'c${e.conversationId}';
    final min = _rank[minUrgency[e.businessId] ?? 'HIGH'] ?? 2;
    if (seen.contains(key) || (_rank[e.urgency] ?? 1) < min) continue;
    out.add(LiveAlert(
      key,
      e.urgency == 'CRITICAL' ? 'Urgent: a customer needs you' : 'A customer is waiting',
      '${e.businessName}: ${e.lastMessage.length > 90 ? '${e.lastMessage.substring(0, 90)}…' : e.lastMessage}',
      0,
      e.urgency == 'CRITICAL' ? LGColors.danger : LGColors.warning,
      Icons.chat_bubble_rounded,
    ));
  }
  for (final l in q.newLeads) {
    final key = 'l${l.leadId}';
    if (seen.contains(key)) continue;
    out.add(LiveAlert(key, 'New lead: ${l.name.isEmpty ? 'a visitor' : l.name}',
        '${l.businessName}${l.contact.isEmpty ? '' : ' · ${l.contact}'}', 1, LGColors.cyan, Icons.star_rounded));
  }
  for (final o in q.overdue) {
    final key = 'o${o.leadId}@${o.followUpAt.toIso8601String()}';
    if (seen.contains(key)) continue;
    out.add(LiveAlert(key, 'Follow-up overdue: ${o.name.isEmpty ? 'a lead' : o.name}', o.businessName, 2,
        LGColors.pink, Icons.alarm_rounded));
  }
  return out;
}

Set<String> allKeys(QuickActions q) => {
  for (final e in q.escalated) 'c${e.conversationId}',
  for (final l in q.newLeads) 'l${l.leadId}',
  for (final o in q.overdue) 'o${o.leadId}@${o.followUpAt.toIso8601String()}',
};

class LiveAlerts with WidgetsBindingObserver {
  LiveAlerts._();
  static final instance = LiveAlerts._();

  static const _prefsKey = 'live_alerts_seen_v1';
  static const interval = Duration(seconds: 20);

  /// Opens Notifications on a tab; set by the shell (avoids an import cycle).
  void Function(int tab)? openTab;
  Map<int, String> Function()? minUrgency;

  Timer? _timer;
  Set<String>? _seen;
  bool _running = false, _busy = false;
  OverlayEntry? _entry;
  Timer? _hide;
  final _queue = <LiveAlert>[];

  void start() {
    if (_running) return;
    _running = true;
    WidgetsBinding.instance.addObserver(this);
    _tick();
    _timer = Timer.periodic(interval, (_) => _tick());
  }

  void stop() {
    _running = false;
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _timer = null;
    _queue.clear();
    _dismiss();
    _seen = null;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!_running) return;
    if (state == AppLifecycleState.resumed) {
      _timer ??= Timer.periodic(interval, (_) => _tick());
      _tick();
    } else if (state == AppLifecycleState.paused) {
      _timer?.cancel();
      _timer = null;
    }
  }

  Future<void> _tick() async {
    if (_busy || await Session.instance.currentToken() == null) return;
    _busy = true;
    try {
      final prefs = await SharedPreferences.getInstance();
      // Per account, so signing in to another workspace doesn't pop its backlog.
      final key = '$_prefsKey:${await Session.instance.currentTenantId() ?? 0}';
      final firstRun = _seen == null && !prefs.containsKey(key);
      _seen ??= (prefs.getStringList(key) ?? const []).toSet();
      final q = await DashboardApi.instance.quickActions();
      final fresh = newAlerts(q, _seen!, minUrgency?.call() ?? const {});
      // Forget items that are no longer open, so the list stays small.
      _seen = {..._seen!.intersection(allKeys(q)), ...fresh.map((a) => a.key)};
      await prefs.setStringList(key, _seen!.toList());
      if (firstRun || fresh.isEmpty) return; // the first look only learns what is already there
      if (fresh.length > 3) {
        _show(LiveAlert('summary', '${fresh.length} new things need you',
            'Customers waiting, new leads and follow-ups.', fresh.first.tab, LGColors.cyan, Icons.notifications_active_rounded));
      } else {
        fresh.forEach(_show);
      }
    } catch (_) {
      // Offline or signed out: try again next time.
    } finally {
      _busy = false;
    }
  }

  void _show(LiveAlert a) {
    if (_entry != null) {
      _queue.add(a);
      return;
    }
    final overlay = AppNavigator.key.currentState?.overlay;
    if (overlay == null) return;
    HapticFeedback.mediumImpact();
    SystemSound.play(SystemSoundType.alert);
    _entry = OverlayEntry(builder: (_) => _AlertBanner(alert: a, onTap: () {
      _dismiss();
      openTab?.call(a.tab);
    }, onClose: _dismiss));
    overlay.insert(_entry!);
    _hide = Timer(const Duration(seconds: 6), _dismiss);
  }

  void _dismiss() {
    _hide?.cancel();
    _entry?.remove();
    _entry = null;
    if (_queue.isNotEmpty && _running) _show(_queue.removeAt(0));
  }
}

class _AlertBanner extends StatelessWidget {
  final LiveAlert alert;
  final VoidCallback onTap, onClose;
  const _AlertBanner({required this.alert, required this.onTap, required this.onClose});

  @override
  Widget build(BuildContext context) => Positioned(
    top: MediaQuery.of(context).padding.top + 8,
    left: 12,
    right: 12,
    child: TweenAnimationBuilder<double>(
      tween: Tween(begin: -1, end: 0),
      duration: const Duration(milliseconds: 260),
      curve: Curves.easeOutCubic,
      builder: (_, v, child) => Transform.translate(offset: Offset(0, v * 80), child: child),
      child: Dismissible(
        key: ValueKey(alert.key),
        direction: DismissDirection.up,
        onDismissed: (_) => onClose(),
        child: Material(
          color: Colors.transparent,
          child: Semantics(
            liveRegion: true,
            label: '${alert.title}. ${alert.body}',
            child: InkWell(
              onTap: onTap,
              borderRadius: BorderRadius.circular(16),
              child: Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: LGColors.surface,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: alert.color.withValues(alpha: .6)),
                  boxShadow: [BoxShadow(color: alert.color.withValues(alpha: .25), blurRadius: 18)],
                ),
                child: Row(children: [
                  Container(
                    width: 36,
                    height: 36,
                    decoration: BoxDecoration(color: alert.color.withValues(alpha: .15), shape: BoxShape.circle),
                    child: Icon(alert.icon, color: alert.color, size: 19),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                      Text(alert.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 13.5, weight: FontWeight.w700)),
                      const SizedBox(height: 2),
                      Text(alert.body,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 12, color: LGColors.textMuted)),
                    ]),
                  ),
                  IconButton(
                    tooltip: 'Dismiss',
                    onPressed: onClose,
                    icon: const Icon(Icons.close_rounded, size: 18, color: LGColors.textMuted),
                  ),
                ]),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
