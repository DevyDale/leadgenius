// Restaurant operations in the workspace (Phase 6,
// docs/RESTAURANT_OPERATIONS.md §14, §17, §18): today's bookings, the
// waitlist and walk-ins, the floor, menu availability, orders and the
// kitchen display.
//
// The backend is authoritative. These screens never work out which tables
// are free, prices, totals, kitchen transitions, payment states or who may
// do what: they show the server's answers (`allowed`, `allowed_status`,
// `can_seat`, `duties`) and send the staff member's choice back. A button
// shown here that the role may not use is refused by the server anyway.
import 'dart:async';

import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/page_help.dart';

String _money(Object? amount, Object? currency) {
  final text = '${amount ?? ''}';
  if (text.isEmpty) return '';
  final parts = text.split('.');
  final whole = parts[0].replaceAllMapped(RegExp(r'(\d)(?=(\d{3})+$)'), (m) => '${m[1]},');
  final value = parts.length > 1 && RegExp(r'[1-9]').hasMatch(parts[1]) ? '$whole.${parts[1]}' : whole;
  return '${currency ?? ''} $value'.trim();
}

String _day(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

String _clock(Object? iso) {
  final d = DateTime.tryParse('$iso')?.toLocal();
  return d == null ? '' : '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
}

const _actionLabels = {
  'CONFIRMED': ('confirm', 'Confirm'),
  'DECLINED': ('decline', 'Decline'),
  'CANCELLED': ('cancel', 'Cancel'),
  'CHECKED_IN': ('check_in', 'Check in'),
  'NO_SHOW': ('no_show', 'No-show'),
  'PENDING': ('mark_pending', 'Back to pending'),
};

const _orderLabels = {
  'ACCEPTED': 'Accept',
  'REJECTED': 'Reject',
  'IN_PREPARATION': 'Start preparing',
  'READY': 'Ready',
  'SERVED': 'Served',
  'COMPLETED': 'Complete',
  'CANCELLED': 'Cancel order',
  'SUBMITTED': 'Submit',
};

const _lineLabels = {'PREPARING': 'Start', 'READY': 'Ready', 'SERVED': 'Served', 'CANCELLED': 'Cancel'};

Color _statusColor(String status) => switch (status) {
  'CONFIRMED' || 'SEATED' || 'READY' || 'AVAILABLE' || 'COMPLETED' || 'PAID' => LGColors.green,
  'PENDING' || 'REQUESTED' || 'SUBMITTED' || 'CLEANING' || 'RESERVED' || 'WAITING' || 'NOTIFIED' => LGColors.warning,
  'CANCELLED' || 'DECLINED' || 'NO_SHOW' || 'REJECTED' || 'OUT_OF_SERVICE' => LGColors.danger,
  _ => LGColors.cyan,
};

Widget _pill(String text, String status) => Container(
  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
  decoration: BoxDecoration(color: _statusColor(status).withValues(alpha: 0.18), borderRadius: BorderRadius.circular(999)),
  child: Text(text, style: TextStyle(color: _statusColor(status), fontSize: 12, fontWeight: FontWeight.w600)),
);

mixin _Runs<T extends StatefulWidget> on State<T> {
  final api = DashboardApi.instance;
  bool busy = false;

  void snack(String text) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  /// Runs one server call; the server's refusal is shown as it was written.
  Future<bool> run(Future<void> Function() call, {String? done}) async {
    setState(() => busy = true);
    try {
      await call();
      if (done != null) snack(done);
      return true;
    } on FieldErrors catch (e) {
      snack('${e.message} ${e.fields.values.join(' ')}');
    } on ApiException catch (e) {
      snack(e.message);
    } catch (_) {
      snack('Could not reach LeadGenius. Check your connection.');
    } finally {
      if (mounted) setState(() => busy = false);
    }
    return false;
  }
}

// ═══ Restaurant: today, floor, menu availability ═══════════════════════

class RestaurantOpsScreen extends StatefulWidget {
  const RestaurantOpsScreen({super.key, required this.businessId, this.title = 'Restaurant'});
  final int businessId;
  final String title;
  @override
  State<RestaurantOpsScreen> createState() => _RestaurantOpsScreenState();
}

class _RestaurantOpsScreenState extends State<RestaurantOpsScreen> with _Runs {
  Map<String, dynamic>? _me;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final me = await api.restaurant(widget.businessId, 'GET', 'me/');
      if (mounted) setState(() => _me = me);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final me = _me;
    if (me == null) {
      return Scaffold(
        appBar: AppBar(title: Text(widget.title)),
        body: Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator()),
      );
    }
    final duties = (me['duties'] as List? ?? []).map((e) => '$e').toSet();
    final caps = Map<String, dynamic>.from(me['capabilities'] ?? {});
    final tabs = <(String, Widget)>[
      if (duties.contains('front') && caps['restaurant_reservations'] == true)
        ('Today', _TodayTab(businessId: widget.businessId, me: me)),
      ('Floor', _FloorTab(businessId: widget.businessId, duties: duties)),
      if (caps['restaurant_menu'] == true && (duties.contains('menu') || duties.contains('menu_availability')))
        ('Menu', _MenuAvailabilityTab(businessId: widget.businessId)),
    ];
    return DefaultTabController(
      length: tabs.length,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.title),
          actions: const [PageHelpButton('restaurant')],
          bottom: TabBar(tabs: [for (final t in tabs) Tab(text: t.$1)]),
        ),
        body: TabBarView(children: [for (final t in tabs) t.$2]),
      ),
    );
  }
}

class _TodayTab extends StatefulWidget {
  const _TodayTab({required this.businessId, required this.me});
  final int businessId;
  final Map<String, dynamic> me;
  @override
  State<_TodayTab> createState() => _TodayTabState();
}

class _TodayTabState extends State<_TodayTab> with _Runs {
  late DateTime _date = DateTime.tryParse('${widget.me['today']}') ?? DateTime.now();
  List<Map<String, dynamic>>? _rows;
  List<Map<String, dynamic>> _waitlist = [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final res = await api.restaurant(widget.businessId, 'GET', 'reservations/', query: {'date': _day(_date)});
      final wl = widget.me['waitlist_enabled'] == true
          ? await api.restaurant(widget.businessId, 'GET', 'waitlist/', query: {'date': _day(_date)})
          : const {'results': []};
      if (!mounted) return;
      setState(() {
        _rows = [for (final r in res['results'] as List) Map<String, dynamic>.from(r)];
        _waitlist = [for (final w in wl['results'] as List? ?? []) Map<String, dynamic>.from(w)];
        _error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _act(Map r, String action) async {
    String note = '';
    if (action == 'decline' || action == 'cancel') {
      final text = await _ask(context, action == 'decline' ? 'Why decline?' : 'Why cancel?');
      if (text == null) return;
      note = text;
    }
    if (await run(() => api.restaurant(widget.businessId, 'POST', 'reservations/${r['id']}/action/', body: {'action': action, 'note': note}))) {
      _load();
    }
  }

  Future<void> _walkIn() async {
    final name = TextEditingController();
    var party = 2;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: const Text('Walk-in'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: name, decoration: const InputDecoration(labelText: 'Name (optional)')),
              Row(
                children: [
                  const Text('Guests'),
                  IconButton(onPressed: party > 1 ? () => set(() => party--) : null, icon: const Icon(Icons.remove)),
                  Text('$party'),
                  IconButton(onPressed: () => set(() => party++), icon: const Icon(Icons.add)),
                ],
              ),
              const Text('LeadGenius picks a free table; you can move them after.', style: TextStyle(fontSize: 12)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Seat')),
          ],
        ),
      ),
    );
    if (ok != true) return;
    if (await run(
      () => api.restaurant(widget.businessId, 'POST', 'walk-ins/', body: {'name': name.text.trim(), 'party_size': party}),
      done: 'Seated.',
    )) {
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = _rows;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          Row(
            children: [
              IconButton(
                tooltip: 'Previous day',
                onPressed: () {
                  setState(() => _date = _date.subtract(const Duration(days: 1)));
                  _load();
                },
                icon: const Icon(Icons.chevron_left),
              ),
              Expanded(child: Text(_day(_date), textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w600))),
              IconButton(
                tooltip: 'Next day',
                onPressed: () {
                  setState(() => _date = _date.add(const Duration(days: 1)));
                  _load();
                },
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
          if (widget.me['reservations_enabled'] != true)
            const Card(child: Padding(padding: EdgeInsets.all(12), child: Text('Reservations are off: customers and the AI cannot book.'))),
          if (widget.me['walk_ins_enabled'] == true)
            Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.icon(onPressed: busy ? null : _walkIn, icon: const Icon(Icons.directions_walk), label: const Text('Walk-in')),
            ),
          if (_error != null) Text(_error!, style: const TextStyle(color: LGColors.danger)),
          if (rows == null) const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          if (rows != null && rows.isEmpty) const Padding(padding: EdgeInsets.all(16), child: Text('No bookings on this day.')),
          for (final r in rows ?? <Map<String, dynamic>>[])
            Card(
              margin: const EdgeInsets.only(top: 8),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text('${r['time']} · ${r['party_size']} · ${r['name']}', style: const TextStyle(fontWeight: FontWeight.w600)),
                        ),
                        _pill('${r['status_label']}', '${r['status']}'),
                      ],
                    ),
                    Text(
                      [
                        r['reference'],
                        if ((r['tables'] as List? ?? []).isNotEmpty)
                          'Table ${(r['tables'] as List).map((t) => t is Map ? t['number'] : t).join('+')}',
                        if ('${r['phone'] ?? ''}'.isNotEmpty) r['phone'],
                      ].join(' · '),
                      style: const TextStyle(color: LGColors.textMuted, fontSize: 13),
                    ),
                    if ('${r['special_requests'] ?? ''}'.isNotEmpty) Text('${r['special_requests']}'),
                    Wrap(
                      spacing: 6,
                      children: [
                        for (final to in (r['allowed'] as List? ?? []))
                          if (_actionLabels.containsKey(to))
                            TextButton(
                              onPressed: busy ? null : () => _act(r, _actionLabels[to]!.$1),
                              child: Text(_actionLabels[to]!.$2),
                            ),
                        if (r['can_seat'] == true)
                          FilledButton.tonal(onPressed: busy ? null : () => _act(r, 'seat'), child: const Text('Seat')),
                        if (r['can_complete'] == true)
                          FilledButton.tonal(onPressed: busy ? null : () => _act(r, 'complete'), child: const Text('Table free')),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          if (_waitlist.isNotEmpty) ...[
            const SizedBox(height: 16),
            const Text('Waitlist', style: TextStyle(fontWeight: FontWeight.w700)),
            for (final w in _waitlist)
              Card(
                margin: const EdgeInsets.only(top: 8),
                child: ListTile(
                  title: Text('${w['name']} · ${w['party_size']} · waiting ${w['waiting_minutes']} min'),
                  subtitle: Text(
                    [
                      w['status_label'],
                      if ((w['options']?['free_now'] as List? ?? []).isNotEmpty)
                        'Free now: ${(w['options']['free_now'] as List).map((u) => u['label']).join(', ')}',
                      if ((w['options']?['times'] as List? ?? []).isNotEmpty)
                        'Times: ${(w['options']['times'] as List).map((t) => t['time']).join(', ')}',
                    ].join('\n'),
                  ),
                  isThreeLine: true,
                  trailing: PopupMenuButton<String>(
                    onSelected: (to) async {
                      if (await run(() => api.restaurant(widget.businessId, 'PATCH', 'waitlist/${w['id']}/', body: {'status': to}))) _load();
                    },
                    itemBuilder: (_) => [for (final to in (w['allowed'] as List? ?? [])) PopupMenuItem(value: '$to', child: Text('$to'))],
                  ),
                ),
              ),
          ],
        ],
      ),
    );
  }
}

Future<String?> _ask(BuildContext context, String title) {
  final c = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (d) => AlertDialog(
      title: Text(title),
      content: TextField(controller: c, autofocus: true, maxLength: 300),
      actions: [
        TextButton(onPressed: () => Navigator.pop(d), child: const Text('Back')),
        FilledButton(onPressed: () => Navigator.pop(d, c.text.trim()), child: const Text('OK')),
      ],
    ),
  );
}

class _FloorTab extends StatefulWidget {
  const _FloorTab({required this.businessId, required this.duties});
  final int businessId;
  final Set<String> duties;
  @override
  State<_FloorTab> createState() => _FloorTabState();
}

class _FloorTabState extends State<_FloorTab> with _Runs {
  Map<String, dynamic>? _floor;
  List<Map<String, dynamic>> _sessions = [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final floor = await api.restaurant(widget.businessId, 'GET', 'floor/');
      final sessions = widget.duties.contains('service')
          ? await api.restaurant(widget.businessId, 'GET', 'sessions/')
          : const {'results': []};
      if (!mounted) return;
      setState(() {
        _floor = floor;
        _sessions = [for (final s in sessions['results'] as List? ?? []) Map<String, dynamic>.from(s)];
        _error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _tableStatus(Map t, String to) async {
    if (await run(() => api.restaurant(widget.businessId, 'POST', 'tables/${t['id']}/status/', body: {'status': to}))) _load();
  }

  Future<void> _session(Map s, String action, [Map<String, dynamic> extra = const {}]) async {
    if (await run(() => api.restaurant(widget.businessId, 'POST', 'sessions/${s['id']}/action/', body: {'action': action, ...extra}))) {
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final floor = _floor;
    if (floor == null) {
      return Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator());
    }
    final areas = floor['areas'] as List? ?? [];
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          if (areas.isEmpty) const Text('No tables yet. Add areas and tables in the web workspace (Restaurant → Floor & tables).'),
          for (final a in areas) ...[
            const SizedBox(height: 8),
            Text('${a['name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final t in a['tables'] as List)
                  SizedBox(
                    width: 160,
                    child: Card(
                      child: Padding(
                        padding: const EdgeInsets.all(10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Expanded(child: Text('Table ${t['number']}', style: const TextStyle(fontWeight: FontWeight.w600))),
                                Text('${t['min_seats']}–${t['max_seats']}', style: const TextStyle(fontSize: 12)),
                              ],
                            ),
                            _pill('${t['status_label']}', '${t['status']}'),
                            if (t['now'] != null)
                              Text('Now: ${t['now']['name']} (${t['now']['party_size']})', style: const TextStyle(fontSize: 12)),
                            if (t['next'] != null)
                              Text(
                                'Next: ${_clock(t['next']['start_at'] ?? t['next']['since'])} ${t['next']['name']}',
                                style: const TextStyle(fontSize: 12, color: LGColors.textMuted),
                              ),
                            if (widget.duties.contains('service') && (t['allowed_status'] as List? ?? []).isNotEmpty)
                              PopupMenuButton<String>(
                                tooltip: 'Change table status',
                                onSelected: (to) => _tableStatus(t as Map, to),
                                itemBuilder: (_) => [
                                  for (final s in t['allowed_status'] as List)
                                    PopupMenuItem(value: '$s', child: Text('$s'.replaceAll('_', ' ').toLowerCase())),
                                ],
                                child: const Padding(padding: EdgeInsets.only(top: 4), child: Text('Set status ▾', style: TextStyle(color: LGColors.cyan))),
                              ),
                          ],
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ],
          if (_sessions.isNotEmpty) ...[
            const SizedBox(height: 16),
            const Text('Seated now', style: TextStyle(fontWeight: FontWeight.w700)),
            for (final s in _sessions)
              Card(
                margin: const EdgeInsets.only(top: 8),
                child: ListTile(
                  title: Text('${s['name']} · ${s['party_size']} · table ${(s['tables'] as List).map((t) => t['number']).join('+')}'),
                  subtitle: Text('Since ${_clock(s['seated_at'])}, expected until ${_clock(s['expected_end_at'])}'),
                  trailing: Wrap(
                    children: [
                      IconButton(
                        tooltip: 'Extend 30 minutes',
                        onPressed: busy ? null : () => _session(s, 'extend', {'minutes': 30}),
                        icon: const Icon(Icons.more_time),
                      ),
                      IconButton(
                        tooltip: 'Table free (end)',
                        onPressed: busy ? null : () => _session(s, 'end'),
                        icon: const Icon(Icons.check_circle_outline),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ],
      ),
    );
  }
}

class _MenuAvailabilityTab extends StatefulWidget {
  const _MenuAvailabilityTab({required this.businessId});
  final int businessId;
  @override
  State<_MenuAvailabilityTab> createState() => _MenuAvailabilityTabState();
}

class _MenuAvailabilityTabState extends State<_MenuAvailabilityTab> with _Runs {
  Map<String, dynamic>? _data;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await api.restaurant(widget.businessId, 'GET', 'menus/');
      if (mounted) setState(() => _data = d);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _set(Map item, bool available) async {
    if (await run(() => api.restaurant(widget.businessId, 'PATCH', 'items/${item['id']}/',
        body: {'status': available ? 'AVAILABLE' : 'UNAVAILABLE', 'paused_until': null}))) {
      _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    if (data == null) return Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator());
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          const Text('Mark dishes sold out or back on. Prices and dishes are edited in the web workspace.',
              style: TextStyle(color: LGColors.textMuted)),
          for (final m in data['menus'] as List? ?? [])
            for (final c in m['categories'] as List? ?? []) ...[
              const SizedBox(height: 12),
              Text('${m['name']} · ${c['name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
              for (final it in c['items'] as List? ?? [])
                SwitchListTile(
                  key: Key('rs-avail-${it['id']}'),
                  contentPadding: EdgeInsets.zero,
                  title: Text('${it['name']}'),
                  subtitle: Text('${_money(it['price'], data['currency'])} · ${it['availability']}'),
                  value: it['status'] == 'AVAILABLE',
                  onChanged: busy ? null : (v) => _set(it as Map, v),
                ),
            ],
        ],
      ),
    );
  }
}

// ═══ Orders and the kitchen display ═══════════════════════════════════

class OrdersKitchenScreen extends StatefulWidget {
  const OrdersKitchenScreen({super.key, required this.businessId, this.title = 'Orders & kitchen'});
  final int businessId;
  final String title;
  @override
  State<OrdersKitchenScreen> createState() => _OrdersKitchenScreenState();
}

class _OrdersKitchenScreenState extends State<OrdersKitchenScreen> with _Runs {
  Set<String>? _duties;
  String? _error;

  @override
  void initState() {
    super.initState();
    api.restaurant(widget.businessId, 'GET', 'me/').then((me) {
      if (mounted) setState(() => _duties = (me['duties'] as List? ?? []).map((e) => '$e').toSet());
    }).catchError((Object e) {
      if (mounted) setState(() => _error = e is ApiException ? e.message : 'Could not load.');
    });
  }

  @override
  Widget build(BuildContext context) {
    final duties = _duties;
    if (duties == null) {
      return Scaffold(
        appBar: AppBar(title: Text(widget.title)),
        body: Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator()),
      );
    }
    final tabs = <(String, Widget)>[
      if (duties.contains('service')) ('Orders', _OrdersTab(businessId: widget.businessId)),
      if (duties.contains('kitchen')) ('Kitchen', _KitchenTab(businessId: widget.businessId)),
    ];
    if (tabs.isEmpty) {
      return Scaffold(
        appBar: AppBar(title: Text(widget.title)),
        body: const Center(child: Text('Your role does not include orders or the kitchen.')),
      );
    }
    return DefaultTabController(
      length: tabs.length,
      child: Scaffold(
        appBar: AppBar(title: Text(widget.title), actions: const [PageHelpButton('orders')], bottom: TabBar(tabs: [for (final t in tabs) Tab(text: t.$1)])),
        body: TabBarView(children: [for (final t in tabs) t.$2]),
      ),
    );
  }
}

class _OrdersTab extends StatefulWidget {
  const _OrdersTab({required this.businessId});
  final int businessId;
  @override
  State<_OrdersTab> createState() => _OrdersTabState();
}

class _OrdersTabState extends State<_OrdersTab> with _Runs {
  Map<String, dynamic>? _list;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await api.restaurant(widget.businessId, 'GET', 'orders/');
      if (mounted) setState(() => _list = d);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _open(Map o) async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => OrderDetailScreen(
        businessId: widget.businessId,
        orderId: o['id'] as int,
        canTakePayments: _list?['can_take_payments'] == true,
      ),
    ));
    _load();
  }

  @override
  Widget build(BuildContext context) {
    final list = _list;
    if (list == null) return Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator());
    final rows = list['results'] as List? ?? [];
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(12),
        children: [
          const Text('Totals are calculated by LeadGenius. There is no online payment: record payments taken at the restaurant.',
              style: TextStyle(color: LGColors.textMuted)),
          if (rows.isEmpty) const Padding(padding: EdgeInsets.all(16), child: Text('No open or recent orders.')),
          for (final o in rows)
            Card(
              margin: const EdgeInsets.only(top: 8),
              child: ListTile(
                key: Key('rs-order-${o['id']}'),
                title: Text('#${o['number']} · ${o['type_label']} · ${_money(o['total'], o['currency'])}'),
                subtitle: Text([
                  if ('${o['name'] ?? ''}'.isNotEmpty) o['name'],
                  if ((o['tables'] as List? ?? []).isNotEmpty) 'Table ${(o['tables'] as List).join('+')}',
                  _clock(o['created_at']),
                ].join(' · ')),
                trailing: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    _pill('${o['status_label']}', '${o['status']}'),
                    const SizedBox(height: 4),
                    _pill('${o['payment_label']}', '${o['payment_status']}'),
                  ],
                ),
                onTap: () => _open(o as Map),
              ),
            ),
        ],
      ),
    );
  }
}

class OrderDetailScreen extends StatefulWidget {
  const OrderDetailScreen({super.key, required this.businessId, required this.orderId, required this.canTakePayments});
  final int businessId;
  final int orderId;
  final bool canTakePayments;
  @override
  State<OrderDetailScreen> createState() => _OrderDetailScreenState();
}

class _OrderDetailScreenState extends State<OrderDetailScreen> with _Runs {
  Map<String, dynamic>? _o;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final o = await api.restaurant(widget.businessId, 'GET', 'orders/${widget.orderId}/');
      if (mounted) setState(() => _o = o);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _status(String to) async {
    var reason = '';
    if (to == 'CANCELLED' || to == 'REJECTED') {
      final text = await _ask(context, to == 'REJECTED' ? 'Why reject?' : 'Why cancel?');
      if (text == null) return;
      reason = text;
    }
    await run(() async {
      final o = await api.restaurant(widget.businessId, 'POST', 'orders/${widget.orderId}/status/', body: {'status': to, 'reason': reason});
      if (mounted) setState(() => _o = o);
    });
  }

  Future<void> _payment(String kind) async {
    final amount = TextEditingController();
    final note = TextEditingController();
    var method = 'CASH';
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: Text(kind == 'PAYMENT' ? 'Record payment taken' : 'Record refund given'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<String>(
                initialValue: method,
                decoration: const InputDecoration(labelText: 'Method'),
                items: const [
                  DropdownMenuItem(value: 'CASH', child: Text('Cash')),
                  DropdownMenuItem(value: 'CARD_TERMINAL', child: Text('Card terminal')),
                  DropdownMenuItem(value: 'MOBILE_MONEY', child: Text('Mobile money')),
                  DropdownMenuItem(value: 'BANK_TRANSFER', child: Text('Bank transfer')),
                  DropdownMenuItem(value: 'OTHER', child: Text('Other')),
                ],
                onChanged: (v) => set(() => method = v ?? method),
              ),
              TextField(controller: amount, keyboardType: const TextInputType.numberWithOptions(decimal: true), decoration: const InputDecoration(labelText: 'Amount')),
              TextField(controller: note, decoration: InputDecoration(labelText: kind == 'REFUND' ? 'Reason (required)' : 'Note')),
              const SizedBox(height: 8),
              const Text('This records money taken outside LeadGenius. It is not verified by a payment provider.', style: TextStyle(fontSize: 12)),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Record')),
          ],
        ),
      ),
    );
    if (ok != true) return;
    await run(() async {
      final o = await api.restaurant(widget.businessId, 'POST', 'orders/${widget.orderId}/payments/',
          body: {'kind': kind, 'method': method, 'amount': amount.text.trim(), 'note': note.text.trim()});
      if (mounted) setState(() => _o = o);
    });
  }

  @override
  Widget build(BuildContext context) {
    final o = _o;
    return Scaffold(
      appBar: AppBar(title: Text(o == null ? 'Order' : 'Order #${o['number']}')),
      body: o == null
          ? Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Wrap(spacing: 8, children: [_pill('${o['status_label']}', '${o['status']}'), _pill('${o['payment_label']}', '${o['payment_status']}')]),
                const SizedBox(height: 8),
                Text('${o['type_label']} · ${o['reference']}${'${o['name'] ?? ''}'.isNotEmpty ? ' · ${o['name']}' : ''}'),
                if ('${o['notes'] ?? ''}'.isNotEmpty) Text('${o['notes']}'),
                const Divider(),
                for (final l in o['lines'] as List? ?? [])
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text('${l['quantity']} × ${l['name']}'),
                    subtitle: Text([
                      ...(l['modifiers'] as List? ?? []).map((m) => m['name']),
                      l['kitchen_label'],
                    ].join(' · ')),
                    trailing: Text(_money(l['line_total'], o['currency'])),
                  ),
                const Divider(),
                Text('Subtotal ${_money(o['subtotal'], o['currency'])}'),
                if (num.tryParse('${o['discount_total']}') != 0) Text('Discount −${_money(o['discount_total'], o['currency'])}'),
                if (num.tryParse('${o['service_charge']}') != 0) Text('Service charge ${_money(o['service_charge'], o['currency'])}'),
                if (num.tryParse('${o['tax_total']}') != 0) Text('Tax ${_money(o['tax_total'], o['currency'])}'),
                Text('Total ${_money(o['total'], o['currency'])}', style: const TextStyle(fontWeight: FontWeight.w700)),
                if (o['amount_paid'] != null) Text('Recorded as paid ${_money(o['amount_paid'], o['currency'])}'),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final to in o['allowed'] as List? ?? [])
                      if (_orderLabels.containsKey(to))
                        (to == 'CANCELLED' || to == 'REJECTED' ? OutlinedButton.new : FilledButton.new)(
                          onPressed: busy ? null : () => _status('$to'),
                          child: Text(_orderLabels[to]!),
                        ),
                    if (widget.canTakePayments) ...[
                      OutlinedButton(onPressed: busy ? null : () => _payment('PAYMENT'), child: const Text('Record payment')),
                      OutlinedButton(onPressed: busy ? null : () => _payment('REFUND'), child: const Text('Record refund given')),
                    ],
                  ],
                ),
                if ((o['payments'] as List? ?? []).isNotEmpty) ...[
                  const SizedBox(height: 12),
                  const Text('Payments recorded', style: TextStyle(fontWeight: FontWeight.w700)),
                  for (final p in o['payments'] as List)
                    Text('${p['kind'] == 'REFUND' ? 'Refund' : 'Payment'} ${p['amount']} · ${p['method_label']}'
                        '${p['verified'] == true ? '' : ' · recorded by staff, not verified'}${'${p['note'] ?? ''}'.isNotEmpty ? ' · ${p['note']}' : ''}'),
                ],
              ],
            ),
    );
  }
}

class _KitchenTab extends StatefulWidget {
  const _KitchenTab({required this.businessId});
  final int businessId;
  @override
  State<_KitchenTab> createState() => _KitchenTabState();
}

class _KitchenTabState extends State<_KitchenTab> with _Runs {
  Map<String, dynamic>? _board;
  String? _error;
  int? _station;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 5), (_) => _load(quiet: true));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load({bool quiet = false}) async {
    try {
      final d = await api.restaurant(widget.businessId, 'GET', 'kitchen/', query: {
        if (_station != null) 'station': '$_station',
        if (quiet && _board != null) 'version': '${_board!['version']}',
      });
      if (!mounted || d['unchanged'] == true) return;
      setState(() {
        _board = d;
        _error = null;
      });
    } on ApiException catch (e) {
      if (mounted && !quiet) setState(() => _error = e.message);
    }
  }

  Future<void> _line(Map l, String to) async {
    if (await run(() => api.restaurant(widget.businessId, 'POST', 'kitchen/lines/${l['id']}/', body: {'status': to}))) _load();
  }

  @override
  Widget build(BuildContext context) {
    final board = _board;
    if (board == null) return Center(child: _error != null ? Text(_error!) : const CircularProgressIndicator());
    final orders = board['orders'] as List? ?? [];
    final stations = board['stations'] as List? ?? [];
    return ListView(
      padding: const EdgeInsets.all(12),
      children: [
        if (stations.isNotEmpty)
          Wrap(
            spacing: 6,
            children: [
              ChoiceChip(label: const Text('All stations'), selected: _station == null, onSelected: (_) {
                setState(() => _station = null);
                _load();
              }),
              for (final s in stations)
                ChoiceChip(label: Text('${s['name']}'), selected: _station == s['id'], onSelected: (_) {
                  setState(() => _station = s['id'] as int);
                  _load();
                }),
            ],
          ),
        if (orders.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Text('Nothing to cook. Accepted orders appear here.')),
        for (final o in orders)
          Card(
            margin: const EdgeInsets.only(top: 8),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
              side: BorderSide(color: o['late'] == true ? LGColors.danger : LGColors.border, width: o['late'] == true ? 2 : 1),
            ),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '#${o['number']} · ${o['type_label']}${(o['tables'] as List? ?? []).isNotEmpty ? ' · table ${(o['tables'] as List).join('+')}' : ''}',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                      Text('${o['minutes']} min', style: TextStyle(color: o['late'] == true ? LGColors.danger : LGColors.textMuted)),
                    ],
                  ),
                  if ('${o['notes'] ?? ''}'.isNotEmpty) Text('${o['notes']}', style: const TextStyle(color: LGColors.warning)),
                  for (final l in o['lines'] as List)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text('${l['quantity']} × ${l['name']}', style: const TextStyle(fontSize: 16)),
                                if ((l['modifiers'] as List? ?? []).isNotEmpty)
                                  Text((l['modifiers'] as List).map((m) => m['name']).join(', '), style: const TextStyle(color: LGColors.textMuted)),
                                if ('${l['note'] ?? ''}'.isNotEmpty) Text('${l['note']}', style: const TextStyle(color: LGColors.warning)),
                              ],
                            ),
                          ),
                          _pill('${l['kitchen_label']}', '${l['kitchen_status']}'),
                          for (final to in (l['allowed'] as List? ?? []))
                            if (_lineLabels.containsKey(to) && to != 'CANCELLED')
                              TextButton(
                                key: Key('rs-line-${l['id']}-$to'),
                                onPressed: busy ? null : () => _line(l as Map, '$to'),
                                child: Text(_lineLabels[to]!),
                              ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}
