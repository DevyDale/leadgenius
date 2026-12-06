// Restaurant features of a business page in customer mode
// (docs/RESTAURANT_OPERATIONS.md §20): the menu with allergen information,
// booking a table, the waitlist, ordering for collection/takeaway, and the
// bookings, orders and waitlist places in "My requests".
//
// Every decision is the backend's: which times are free, prices, totals,
// whether a booking is confirmed, what may still be cancelled. These screens
// only show its answers and send the customer's choices back to it.
import 'dart:math';

import 'package:flutter/material.dart';

import '../../services/customer_api.dart';

String _key() {
  final r = Random.secure();
  return List.generate(24, (_) => 'abcdefghijklmnopqrstuvwxyz0123456789'[r.nextInt(36)]).join();
}

/// "25000" + "UGX" -> "UGX 25,000"; "12.50" + "USD" -> "USD 12.50".
String money(Object? amount, Object? currency) {
  final text = '${amount ?? ''}';
  if (text.isEmpty) return '';
  final parts = text.split('.');
  final whole = parts[0].replaceAllMapped(RegExp(r'(\d)(?=(\d{3})+$)'), (m) => '${m[1]},');
  final value = parts.length > 1 && RegExp(r'[1-9]').hasMatch(parts[1]) ? '$whole.${parts[1]}' : whole;
  final cur = '${currency ?? ''}';
  return cur.isEmpty ? value : '$cur $value';
}

String _day(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

void _snack(BuildContext context, String text) =>
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));

/// Shown on the About tab of a restaurant's page: what the restaurant takes
/// online, as the backend reports it.
class RestaurantHomeCard extends StatefulWidget {
  const RestaurantHomeCard({super.key, required this.slug, required this.api, required this.onMine});
  final String slug;
  final CustomerApi api;
  final VoidCallback onMine;
  @override
  State<RestaurantHomeCard> createState() => _RestaurantHomeCardState();
}

class _RestaurantHomeCardState extends State<RestaurantHomeCard> {
  Map<String, dynamic>? _info;
  Map<String, dynamic>? _menu;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final info = await widget.api.restaurant(widget.slug);
      Map<String, dynamic>? menu;
      try {
        menu = await widget.api.menu(widget.slug);
      } on CustomerApiException {
        menu = null;
      }
      if (mounted) {
        setState(() {
          _info = info;
          _menu = menu;
        });
      }
    } on CustomerApiException {
      /* not a restaurant page, or the plan does not include it: show nothing */
    }
  }

  Future<void> _open(Widget screen) async {
    final theme = Theme.of(context);
    final done = await Navigator.of(context).push<bool>(MaterialPageRoute(builder: (_) => Theme(data: theme, child: screen)));
    if (done == true) widget.onMine();
  }

  @override
  Widget build(BuildContext context) {
    final info = _info;
    if (info == null) return const SizedBox.shrink();
    final reservations = info['reservations'] as Map? ?? {};
    final orders = info['orders'] as Map? ?? {};
    final menu = _menu;
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          if (menu != null)
            OutlinedButton.icon(
              key: const Key('rs-menu'),
              icon: const Icon(Icons.restaurant_menu),
              label: const Text('Menu'),
              onPressed: () => _open(RestaurantMenuScreen(menu: menu)),
            ),
          if (reservations['enabled'] == true)
            FilledButton.icon(
              key: const Key('rs-reserve'),
              icon: const Icon(Icons.event_seat_outlined),
              label: const Text('Book a table'),
              onPressed: () => _open(ReserveScreen(slug: widget.slug, api: widget.api, info: info)),
            ),
          if (orders['enabled'] == true && menu != null)
            FilledButton.tonalIcon(
              key: const Key('rs-order'),
              icon: const Icon(Icons.shopping_bag_outlined),
              label: const Text('Order'),
              onPressed: () => _open(OrderScreen(slug: widget.slug, api: widget.api, info: info, menu: menu)),
            ),
        ],
      ),
    );
  }
}

// ── menu ───────────────────────────────────────────────────────────────

class RestaurantMenuScreen extends StatelessWidget {
  const RestaurantMenuScreen({super.key, required this.menu, this.onAdd});
  final Map<String, dynamic> menu;
  final void Function(Map<String, dynamic> item)? onAdd;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Menu')),
    body: MenuList(menu: menu, onAdd: onAdd),
  );
}

class MenuList extends StatelessWidget {
  const MenuList({super.key, required this.menu, this.onAdd, this.shrinkWrap = false});
  final Map<String, dynamic> menu;
  final void Function(Map<String, dynamic> item)? onAdd;
  final bool shrinkWrap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final currency = menu['currency'];
    final menus = menu['menus'] as List? ?? [];
    return ListView(
      shrinkWrap: shrinkWrap,
      physics: shrinkWrap ? const NeverScrollableScrollPhysics() : null,
      padding: const EdgeInsets.all(16),
      children: [
        Text('${menu['allergen_notice'] ?? ''}', style: theme.textTheme.bodySmall),
        if (menus.isEmpty) const Padding(padding: EdgeInsets.only(top: 16), child: Text('The menu is not published yet.')),
        for (final m in menus) ...[
          const SizedBox(height: 16),
          Text('${m['name']}', style: theme.textTheme.titleLarge),
          if ('${m['description'] ?? ''}'.isNotEmpty) Text('${m['description']}'),
          for (final c in (m['categories'] as List? ?? []))
            if ((c['items'] as List? ?? []).isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('${c['name']}', style: theme.textTheme.titleMedium),
              for (final it in (c['items'] as List))
                Card(
                  margin: const EdgeInsets.only(top: 8),
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(child: Text('${it['name']}', style: theme.textTheme.titleSmall)),
                            if (it['price'] != null) Text(money(it['price'], currency)),
                          ],
                        ),
                        if ('${it['description'] ?? ''}'.isNotEmpty) Text('${it['description']}'),
                        if ((it['dietary'] as List? ?? []).isNotEmpty)
                          Wrap(
                            spacing: 4,
                            children: [
                              for (final d in it['dietary'] as List)
                                Chip(label: Text('$d'.replaceAll('_', ' ').toLowerCase()), visualDensity: VisualDensity.compact),
                            ],
                          ),
                        Text('${(it['allergens'] as Map?)?['text'] ?? ''}', style: theme.textTheme.bodySmall),
                        if (it['available'] != true)
                          Text('${it['availability']}', style: TextStyle(color: theme.colorScheme.error))
                        else if (onAdd != null)
                          Align(
                            alignment: Alignment.centerRight,
                            child: TextButton.icon(
                              key: Key('rs-add-${it['id']}'),
                              icon: const Icon(Icons.add),
                              label: const Text('Add'),
                              onPressed: () => onAdd!(Map<String, dynamic>.from(it)),
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
            ],
        ],
      ],
    );
  }
}

// ── booking a table ────────────────────────────────────────────────────

class ReserveScreen extends StatefulWidget {
  const ReserveScreen({super.key, required this.slug, required this.api, required this.info});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> info;
  @override
  State<ReserveScreen> createState() => _ReserveScreenState();
}

class _ReserveScreenState extends State<ReserveScreen> {
  late DateTime _date = DateTime.tryParse('${widget.info['today']}') ?? DateTime.now();
  int _party = 2;
  int? _area;
  String _time = '';
  List<Map<String, dynamic>>? _times;
  List<Map<String, dynamic>> _alternatives = [];
  bool _busy = false;
  String? _error;
  Map<String, String> _fields = {};
  Map<String, dynamic>? _done;
  String? _waitlistDone;
  bool _offerWaitlist = false;
  String _idempotency = _key();
  final _name = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _occasion = TextEditingController();
  final _requests = TextEditingController();

  Map get _res => widget.info['reservations'] as Map? ?? {};

  @override
  void initState() {
    super.initState();
    _loadTimes();
  }

  @override
  void dispose() {
    for (final c in [_name, _phone, _email, _occasion, _requests]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _loadTimes() async {
    setState(() {
      _times = null;
      _time = '';
      _error = null;
      _fields = {};
    });
    try {
      final times = await widget.api.availability(widget.slug, _day(_date), _party, area: _area);
      if (mounted) {
        setState(() {
          _times = times;
          _offerWaitlist = times.isEmpty && widget.info['waitlist']?['enabled'] == true;
        });
      }
    } on CustomerApiException catch (e) {
      if (mounted) {
        setState(() {
          _times = [];
          _error = e.fields.isEmpty ? e.message : null;
          _fields = e.fields;
        });
      }
    }
  }

  Future<void> _pickDate() async {
    final first = DateTime.tryParse('${widget.info['today']}') ?? DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: first,
      lastDate: first.add(Duration(days: (_res['max_advance_days'] as int?) ?? 60)),
    );
    if (picked != null) {
      setState(() => _date = picked);
      _loadTimes();
    }
  }

  Future<void> _book() async {
    setState(() {
      _busy = true;
      _error = null;
      _fields = {};
      _alternatives = [];
    });
    try {
      final body = await widget.api.reserve(widget.slug, {
        'date': _day(_date),
        'time': _time,
        'party_size': _party,
        'area': ?_area,
        'name': _name.text.trim(),
        'phone': _phone.text.trim(),
        'email': _email.text.trim(),
        'occasion': _occasion.text.trim(),
        'special_requests': _requests.text.trim(),
        'idempotency_key': _idempotency,
      });
      if (mounted) setState(() => _done = body);
    } on CustomerApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _fields = e.fields;
        _alternatives = [for (final a in (e.data['alternatives'] as List? ?? [])) Map<String, dynamic>.from(a)];
        if (e.code == 'no_table') {
          _idempotency = _key();
          _offerWaitlist = widget.info['waitlist']?['enabled'] == true;
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _waitlist() async {
    setState(() => _busy = true);
    try {
      final body = await widget.api.joinWaitlist(widget.slug, {
        'name': _name.text.trim(),
        'phone': _phone.text.trim(),
        'email': _email.text.trim(),
        'party_size': _party,
        'date': _day(_date),
        if (_time.isNotEmpty) 'time': _time,
      });
      final w = body['waitlist'] as Map;
      if (mounted) setState(() => _waitlistDone = 'You are on the waitlist (${w['ahead']} ahead of you). ${w['note']}');
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.fields.isEmpty ? e.message : e.fields.values.join(' '));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final done = _done;
    if (done != null) {
      final r = done['reservation'] as Map;
      return Scaffold(
        appBar: AppBar(title: const Text('Book a table')),
        body: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text(r['confirmed'] == true ? 'Your table is booked' : 'Your table is held', style: theme.textTheme.headlineSmall),
            const SizedBox(height: 8),
            Text('${done['message'] ?? ''}'),
            const SizedBox(height: 8),
            Text('Reference ${r['reference']} · ${r['date']} ${r['time']} · ${r['party_size']} guests'),
            Text('${r['status_label']}', key: const Key('rs-booked-status')),
            if ('${r['cancellation_policy'] ?? ''}'.isNotEmpty) Text('${r['cancellation_policy']}', style: theme.textTheme.bodySmall),
            const SizedBox(height: 16),
            FilledButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('See my bookings')),
          ],
        ),
      );
    }
    final times = _times;
    final areas = widget.info['areas'] as List? ?? [];
    return Scaffold(
      appBar: AppBar(title: const Text('Book a table')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if ('${_res['policy'] ?? ''}'.isNotEmpty) Text('${_res['policy']}'),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.calendar_today_outlined),
            title: Text(_day(_date)),
            subtitle: _fields['date'] != null ? Text(_fields['date']!, style: TextStyle(color: theme.colorScheme.error)) : null,
            trailing: const Icon(Icons.edit_calendar_outlined),
            onTap: _pickDate,
          ),
          Wrap(
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              const Text('Guests'),
              IconButton(
                tooltip: 'Fewer guests',
                onPressed: _party > 1 ? () => setState(() => _party--) : null,
                icon: const Icon(Icons.remove_circle_outline),
              ),
              Text('$_party', key: const Key('rs-party')),
              IconButton(
                tooltip: 'More guests',
                onPressed: _party < ((_res['max_party_size'] as int?) ?? 20) ? () => setState(() => _party++) : null,
                icon: const Icon(Icons.add_circle_outline),
              ),
              TextButton(onPressed: _loadTimes, child: const Text('Check times')),
            ],
          ),
          if (_fields['party_size'] != null) Text(_fields['party_size']!, style: TextStyle(color: theme.colorScheme.error)),
          if (areas.isNotEmpty)
            DropdownButtonFormField<int?>(
              initialValue: _area,
              decoration: const InputDecoration(labelText: 'Seating area'),
              items: [
                const DropdownMenuItem(value: null, child: Text('No preference')),
                for (final a in areas) DropdownMenuItem(value: a['id'] as int, child: Text('${a['name']}')),
              ],
              onChanged: (v) {
                setState(() => _area = v);
                _loadTimes();
              },
            ),
          const SizedBox(height: 12),
          Text('Time', style: theme.textTheme.titleSmall),
          if (times == null)
            const Padding(padding: EdgeInsets.all(8), child: LinearProgressIndicator())
          else if (times.isEmpty)
            const Text('No table is free for that party on this day.')
          else
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final t in times)
                  ChoiceChip(
                    key: Key('rs-time-${t['time']}'),
                    label: Text('${t['time']}'),
                    selected: _time == t['time'],
                    onSelected: (_) => setState(() => _time = '${t['time']}'),
                  ),
              ],
            ),
          const SizedBox(height: 12),
          TextField(
            key: const Key('rs-name'),
            controller: _name,
            decoration: InputDecoration(labelText: 'Name *', errorText: _fields['name']),
          ),
          const SizedBox(height: 8),
          TextField(
            key: const Key('rs-phone'),
            controller: _phone,
            keyboardType: TextInputType.phone,
            decoration: InputDecoration(labelText: 'Phone', errorText: _fields['phone']),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            decoration: InputDecoration(labelText: 'Email', errorText: _fields['email']),
          ),
          const SizedBox(height: 8),
          TextField(controller: _occasion, decoration: const InputDecoration(labelText: 'Occasion')),
          const SizedBox(height: 8),
          TextField(
            controller: _requests,
            maxLines: 3,
            decoration: const InputDecoration(
              labelText: 'Special requests',
              helperText: 'Tell us about allergies here and to the staff when you arrive.',
            ),
          ),
          if ('${_res['cancellation_policy'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text('${_res['cancellation_policy']}', style: theme.textTheme.bodySmall),
          ],
          if (_error != null) ...[
            const SizedBox(height: 8),
            Text(_error!, key: const Key('rs-error'), style: TextStyle(color: theme.colorScheme.error)),
          ],
          if (_alternatives.isNotEmpty)
            Wrap(
              spacing: 6,
              children: [
                for (final a in _alternatives)
                  ActionChip(label: Text('${a['time']}'), onPressed: () => setState(() => _time = '${a['time']}')),
              ],
            ),
          const SizedBox(height: 12),
          FilledButton(
            key: const Key('rs-book'),
            onPressed: _busy || _time.isEmpty ? null : _book,
            child: Text(_busy ? 'Booking…' : 'Book'),
          ),
          if (_offerWaitlist) ...[
            const Divider(height: 32),
            Text('Waitlist', style: theme.textTheme.titleMedium),
            const Text('Being on the waitlist is not a reservation. The restaurant will contact you if a table frees up.'),
            if (_waitlistDone != null)
              Text(_waitlistDone!, key: const Key('rs-waitlist-done'))
            else
              OutlinedButton(key: const Key('rs-waitlist'), onPressed: _busy ? null : _waitlist, child: const Text('Join the waitlist')),
          ],
        ],
      ),
    );
  }
}

// ── ordering ───────────────────────────────────────────────────────────

class _CartLine {
  _CartLine(this.item, this.quantity, this.options, this.optionNames);
  final Map<String, dynamic> item;
  final int quantity;
  final List<int> options;
  final List<String> optionNames;
  Map<String, dynamic> toJson() => {'item': item['id'], 'quantity': quantity, 'options': options};
}

class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.slug, required this.api, required this.info, required this.menu});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> info;
  final Map<String, dynamic> menu;
  @override
  State<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends State<OrderScreen> {
  final List<_CartLine> _cart = [];
  Map<String, dynamic>? _quote;
  String? _error;
  Map<String, String> _fields = {};
  bool _busy = false;
  Map<String, dynamic>? _done;
  late String _type = ((widget.info['orders'] as Map?)?['types'] as List? ?? ['TAKEAWAY']).firstOrNull?.toString() ?? 'TAKEAWAY';
  String _idempotency = _key();
  final _name = TextEditingController();
  final _phone = TextEditingController();
  final _email = TextEditingController();
  final _notes = TextEditingController();

  @override
  void dispose() {
    for (final c in [_name, _phone, _email, _notes]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _add(Map<String, dynamic> item) async {
    final line = await showModalBottomSheet<_CartLine>(
      context: context,
      isScrollControlled: true,
      builder: (_) => Theme(data: Theme.of(context), child: _OptionsSheet(item: item, currency: widget.menu['currency'])),
    );
    if (line == null) return;
    setState(() => _cart.add(line));
    _requote();
  }

  Future<void> _requote() async {
    setState(() => _error = null);
    if (_cart.isEmpty) {
      setState(() => _quote = null);
      return;
    }
    try {
      final q = await widget.api.quote(widget.slug, {'order_type': _type, 'lines': [for (final l in _cart) l.toJson()]});
      if (mounted) setState(() => _quote = q);
    } on CustomerApiException catch (e) {
      if (mounted) {
        setState(() {
          _quote = null;
          _error = e.message;
        });
      }
    }
  }

  Future<void> _place() async {
    setState(() {
      _busy = true;
      _error = null;
      _fields = {};
    });
    try {
      final body = await widget.api.placeOrder(widget.slug, {
        'order_type': _type,
        'lines': [for (final l in _cart) l.toJson()],
        'name': _name.text.trim(),
        'phone': _phone.text.trim(),
        'email': _email.text.trim(),
        'notes': _notes.text.trim(),
        'idempotency_key': _idempotency,
      });
      if (mounted) {
        setState(() {
          _done = body;
          _idempotency = _key();
        });
      }
    } on CustomerApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _fields = e.fields;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final orders = widget.info['orders'] as Map? ?? {};
    final done = _done;
    if (done != null) {
      final o = done['order'] as Map;
      return Scaffold(
        appBar: AppBar(title: const Text('Order')),
        body: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text('Order ${o['reference']} sent', style: theme.textTheme.headlineSmall),
            const SizedBox(height: 8),
            Text('${done['message'] ?? ''}'),
            const SizedBox(height: 8),
            Text('${o['status_label']} · ${o['payment_label']}', key: const Key('rs-order-status')),
            Text('Total: ${money(o['total'], o['currency'])}'),
            const SizedBox(height: 16),
            FilledButton(onPressed: () => Navigator.of(context).pop(true), child: const Text('Follow my order')),
          ],
        ),
      );
    }
    final quote = _quote;
    final types = (orders['types'] as List? ?? []).map((t) => '$t').toList();
    return Scaffold(
      appBar: AppBar(title: const Text('Order')),
      body: ListView(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
            child: Text('${orders['payment'] ?? ''} Online payment is not available.', style: theme.textTheme.bodyMedium),
          ),
          MenuList(menu: widget.menu, onAdd: _add, shrinkWrap: true),
          const Divider(),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text('Your order', style: theme.textTheme.titleMedium),
                if (_cart.isEmpty) const Text('Nothing added yet.'),
                for (var i = 0; i < _cart.length; i++)
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text('${_cart[i].quantity} × ${_cart[i].item['name']}'),
                    subtitle: _cart[i].optionNames.isEmpty ? null : Text(_cart[i].optionNames.join(', ')),
                    trailing: IconButton(
                      tooltip: 'Remove',
                      icon: const Icon(Icons.close),
                      onPressed: () {
                        setState(() => _cart.removeAt(i));
                        _requote();
                      },
                    ),
                  ),
                if (quote != null) ...[
                  Text('Subtotal: ${money(quote['subtotal'], quote['currency'])}'),
                  if (num.tryParse('${quote['service_charge']}') != 0)
                    Text('Service charge: ${money(quote['service_charge'], quote['currency'])}'),
                  if (num.tryParse('${quote['tax_total']}') != 0) Text('Tax: ${money(quote['tax_total'], quote['currency'])}'),
                  Text(
                    'Total: ${money(quote['total'], quote['currency'])}',
                    key: const Key('rs-total'),
                    style: theme.textTheme.titleMedium,
                  ),
                  Text('Prices are calculated by the restaurant.', style: theme.textTheme.bodySmall),
                ],
                if (_cart.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  if (types.length > 1)
                    DropdownButtonFormField<String>(
                      initialValue: _type,
                      decoration: const InputDecoration(labelText: 'Type'),
                      items: [for (final t in types) DropdownMenuItem(value: t, child: Text(t[0] + t.substring(1).toLowerCase()))],
                      onChanged: (v) {
                        setState(() => _type = v ?? _type);
                        _requote();
                      },
                    ),
                  const SizedBox(height: 8),
                  TextField(
                    key: const Key('rs-order-name'),
                    controller: _name,
                    decoration: InputDecoration(labelText: 'Name *', errorText: _fields['name']),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    key: const Key('rs-order-phone'),
                    controller: _phone,
                    keyboardType: TextInputType.phone,
                    decoration: InputDecoration(labelText: 'Phone', errorText: _fields['phone']),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _email,
                    keyboardType: TextInputType.emailAddress,
                    decoration: InputDecoration(labelText: 'Email', errorText: _fields['email']),
                  ),
                  const SizedBox(height: 8),
                  TextField(controller: _notes, decoration: const InputDecoration(labelText: 'Notes')),
                ],
                if (_error != null) ...[
                  const SizedBox(height: 8),
                  Text(_error!, key: const Key('rs-order-error'), style: TextStyle(color: theme.colorScheme.error)),
                ],
                if (_cart.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  FilledButton(
                    key: const Key('rs-place'),
                    onPressed: _busy ? null : _place,
                    child: Text(_busy ? 'Sending…' : 'Send order (pay at the restaurant)'),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _OptionsSheet extends StatefulWidget {
  const _OptionsSheet({required this.item, required this.currency});
  final Map<String, dynamic> item;
  final Object? currency;
  @override
  State<_OptionsSheet> createState() => _OptionsSheetState();
}

class _OptionsSheetState extends State<_OptionsSheet> {
  final Set<int> _chosen = {};
  int _qty = 1;

  void _toggle(Map g, Map o) {
    final id = o['id'] as int;
    setState(() {
      if (g['max_select'] == 1) {
        _chosen.removeAll([for (final x in g['options'] as List) x['id'] as int]);
        _chosen.add(id);
      } else if (!_chosen.remove(id)) {
        _chosen.add(id);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final it = widget.item;
    final groups = it['modifier_groups'] as List? ?? [];
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, 16 + MediaQuery.of(context).viewInsets.bottom),
      child: ListView(
        shrinkWrap: true,
        children: [
          Text('${it['name']}', style: Theme.of(context).textTheme.titleLarge),
          Text('${(it['allergens'] as Map?)?['text'] ?? ''}', style: Theme.of(context).textTheme.bodySmall),
          for (final g in groups) ...[
            const SizedBox(height: 12),
            Text(
              '${g['name']} · ${g['min_select'] > 0 ? 'choose ${g['min_select']}${g['max_select'] > g['min_select'] ? '–${g['max_select']}' : ''}' : 'optional, up to ${g['max_select']}'}',
            ),
            for (final o in g['options'] as List)
              CheckboxListTile(
                key: Key('rs-opt-${o['id']}'),
                contentPadding: EdgeInsets.zero,
                value: _chosen.contains(o['id']),
                title: Text(
                  '${o['name']}${num.tryParse('${o['price_delta']}') != null && num.parse('${o['price_delta']}') != 0 ? ' (+${money(o['price_delta'], widget.currency)})' : ''}',
                ),
                onChanged: (_) => _toggle(g as Map, o as Map),
              ),
          ],
          Row(
            children: [
              const Text('Quantity'),
              IconButton(
                tooltip: 'Fewer',
                onPressed: _qty > 1 ? () => setState(() => _qty--) : null,
                icon: const Icon(Icons.remove_circle_outline),
              ),
              Text('$_qty'),
              IconButton(
                tooltip: 'More',
                onPressed: _qty < 50 ? () => setState(() => _qty++) : null,
                icon: const Icon(Icons.add_circle_outline),
              ),
            ],
          ),
          FilledButton(
            key: const Key('rs-add-confirm'),
            onPressed: () {
              final names = [
                for (final g in groups)
                  for (final o in g['options'] as List)
                    if (_chosen.contains(o['id'])) '${o['name']}',
              ];
              Navigator.of(context).pop(_CartLine(it, _qty, _chosen.toList(), names));
            },
            child: const Text('Add to order'),
          ),
        ],
      ),
    );
  }
}

// ── "My requests": bookings, orders, waitlist ──────────────────────────

class RestaurantPortalSection extends StatefulWidget {
  const RestaurantPortalSection({super.key, required this.slug, required this.api, required this.data, required this.onChanged});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> data;
  final VoidCallback onChanged;
  @override
  State<RestaurantPortalSection> createState() => _RestaurantPortalSectionState();
}

class _RestaurantPortalSectionState extends State<RestaurantPortalSection> {
  bool _busy = false;

  Future<void> _run(Future<void> Function() action) async {
    setState(() => _busy = true);
    try {
      await action();
      widget.onChanged();
    } on CustomerApiException catch (e) {
      if (mounted) _snack(context, e.fields.isEmpty ? e.message : e.fields.values.join(' '));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<bool> _confirm(String text) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          content: Text(text),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Keep')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Yes, cancel')),
          ],
        ),
      ) ==
      true;

  Future<void> _change(Map r) async {
    var date = DateTime.tryParse('${r['date']}') ?? DateTime.now();
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: int.parse('${r['time']}'.split(':')[0]), minute: int.parse('${r['time']}'.split(':')[1])),
    );
    if (time == null || !mounted) return;
    final picked = await showDatePicker(context: context, initialDate: date, firstDate: DateTime.now(), lastDate: DateTime.now().add(const Duration(days: 365)));
    if (picked != null) date = picked;
    final hhmm = '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';
    await _run(() => widget.api.changeReservation(widget.slug, '${r['_token']}', '${r['reference']}', {'date': _day(date), 'time': hhmm}));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final reservations = widget.data['reservations'] as List? ?? [];
    final orders = widget.data['orders'] as List? ?? [];
    final waitlist = widget.data['waitlist'] as List? ?? [];
    final portal = widget.data['scope'] == 'PORTAL';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (reservations.isNotEmpty) ...[
          const SizedBox(height: 16),
          Text('Table bookings', style: theme.textTheme.titleMedium),
          for (final r in reservations)
            Card(
              margin: const EdgeInsets.only(top: 8),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${r['date']} ${r['time']} · ${r['party_size']} guests', style: theme.textTheme.titleSmall),
                    Text('${r['status_label']} · ${r['reference']}'),
                    if (r['can_change'] == true || r['can_cancel'] == true)
                      Wrap(
                        spacing: 8,
                        children: [
                          if (r['can_change'] == true)
                            TextButton(onPressed: _busy ? null : () => _change(r as Map), child: const Text('Change')),
                          if (r['can_cancel'] == true)
                            TextButton(
                              key: Key('rs-cancel-${r['reference']}'),
                              onPressed: _busy
                                  ? null
                                  : () async {
                                      if (await _confirm('Cancel this table booking?')) {
                                        await _run(() => widget.api.cancelReservation(widget.slug, '${r['_token']}', '${r['reference']}'));
                                      }
                                    },
                              child: const Text('Cancel'),
                            ),
                        ],
                      ),
                  ],
                ),
              ),
            ),
        ],
        if (orders.isNotEmpty) ...[
          const SizedBox(height: 16),
          Text('Orders', style: theme.textTheme.titleMedium),
          for (final o in orders)
            Card(
              margin: const EdgeInsets.only(top: 8),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${o['reference']} · ${money(o['total'], o['currency'])}', style: theme.textTheme.titleSmall),
                    Text([for (final l in (o['lines'] as List? ?? [])) '${l['quantity']} × ${l['name']}'].join(', ')),
                    Text('${o['status_label']} · ${o['payment_label']}'),
                    Text('${o['payment_note'] ?? ''}', style: theme.textTheme.bodySmall),
                    if (o['can_cancel'] == true)
                      TextButton(
                        key: Key('rs-cancel-${o['reference']}'),
                        onPressed: _busy
                            ? null
                            : () async {
                                if (await _confirm('Cancel this order?')) {
                                  await _run(() => widget.api.cancelOrder(widget.slug, '${o['_token']}', '${o['reference']}'));
                                }
                              },
                        child: const Text('Cancel'),
                      ),
                  ],
                ),
              ),
            ),
        ],
        if (waitlist.isNotEmpty) ...[
          const SizedBox(height: 16),
          Text('Waitlist', style: theme.textTheme.titleMedium),
          for (final w in waitlist)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text('${w['date']} · ${w['party_size']} guests · ${w['status_label']}'),
              subtitle: Text('${w['ahead'] != null ? '${w['ahead']} ahead. ' : ''}${w['note']}'),
              trailing: portal && ['WAITING', 'NOTIFIED'].contains(w['status'])
                  ? TextButton(
                      onPressed: _busy ? null : () => _run(() => widget.api.leaveWaitlist(widget.slug, w['id'] as int)),
                      child: const Text('Leave'),
                    )
                  : null,
            ),
        ],
      ],
    );
  }
}
