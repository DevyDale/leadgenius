// Customers (LeadGenius 3.0 Phase 1): the mobile companion to the website's
// Customers page. Directory, profile, verification, memory, consent and
// internal notes. Merging, export and erasure are deliberate desk tasks and
// stay on the website (docs/CUSTOMER_INTELLIGENCE.md); the server enforces
// every rule either way.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import 'sales_screen.dart';

String _errorText(Object e, String fallback) =>
    e is ApiException ? e.message : fallback;

String _date(DateTime? d) => d == null ? '' : '${d.day}/${d.month}/${d.year}';

Widget _pill(String label, Color color) => Container(
  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
  decoration: BoxDecoration(
    color: color.withValues(alpha: .15),
    borderRadius: BorderRadius.circular(99),
  ),
  child: Text(
    label,
    style: LGText.inter(size: 11, color: color, weight: FontWeight.w600),
  ),
);

class _Section extends StatelessWidget {
  final String title;
  final String? subtitle;
  final List<Widget> children;
  const _Section({required this.title, this.subtitle, required this.children});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Material(
      color: LGColors.surfaceAlt,
      borderRadius: BorderRadius.circular(16),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: LGText.inter(size: 15, weight: FontWeight.w700)),
            if (subtitle != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  subtitle!,
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
              ),
            const SizedBox(height: 8),
            ...children,
          ],
        ),
      ),
    ),
  );
}

// ── Directory ─────────────────────────────────────────────────────────────

class CustomersScreen extends StatefulWidget {
  final int businessId;
  const CustomersScreen({super.key, required this.businessId});
  @override
  State<CustomersScreen> createState() => _CustomersScreenState();
}

class _CustomersScreenState extends State<CustomersScreen> {
  final _api = DashboardApi.instance;
  final _search = TextEditingController();
  final List<CustomerSummary> _rows = [];
  CustomerPage? _page;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _load({bool more = false}) async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final page = await _api.customers(
        widget.businessId,
        query: _search.text,
        page: more ? (_page?.page ?? 0) + 1 : 1,
      );
      if (!mounted) return;
      setState(() {
        if (!more) _rows.clear();
        _rows.addAll(page.results);
        _page = page;
      });
    } catch (e) {
      if (mounted) {
        setState(() => _error = _errorText(e, 'Could not load customers.'));
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _open(int id) async {
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) =>
            CustomerDetailScreen(businessId: widget.businessId, customerId: id),
      ),
    );
    if (mounted) _load();
  }

  Future<void> _add() async {
    final created = await showDialog<int>(
      context: context,
      builder: (_) => _AddCustomerDialog(businessId: widget.businessId),
    );
    if (created != null && mounted) _open(created);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Customers')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _add,
        icon: const Icon(Icons.person_add_alt_1_rounded),
        label: const Text('Add customer'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
          children: [
            Text(
              'One profile per person, built from their conversations and what your team records.',
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _search,
              textInputAction: TextInputAction.search,
              onSubmitted: (_) => _load(),
              decoration: InputDecoration(
                hintText: 'Search name, email or phone',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: IconButton(
                  tooltip: 'Search',
                  icon: const Icon(Icons.arrow_forward),
                  onPressed: _load,
                ),
              ),
            ),
            const SizedBox(height: 12),
            if (_error != null)
              Text(
                _error!,
                style: LGText.inter(size: 13, color: LGColors.danger),
              ),
            if (_loading && _rows.isEmpty)
              const Padding(
                padding: EdgeInsets.all(24),
                child: Center(child: CircularProgressIndicator()),
              ),
            if (!_loading && _rows.isEmpty && _error == null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 24),
                child: Text(
                  _search.text.trim().isEmpty
                      ? 'No customers yet. They appear when someone leaves their details in a chat, or when your team adds them.'
                      : 'No customers match.',
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
              ),
            for (final c in _rows)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: ListTile(
                  onTap: () => _open(c.id),
                  title: Text(
                    c.name,
                    style: LGText.inter(
                      size: 15,
                      weight: FontWeight.w600,
                      color: c.hasName
                          ? LGColors.textPrimary
                          : LGColors.textMuted,
                    ),
                  ),
                  subtitle: Text(
                    [
                      c.contactLine.isEmpty
                          ? 'No contact details'
                          : c.contactLine,
                      if (c.lastSeen != null) 'Last seen ${_date(c.lastSeen)}',
                    ].join('\n'),
                    style: LGText.inter(size: 12, color: LGColors.textMuted),
                  ),
                  isThreeLine: true,
                  trailing: c.emailVerified || c.phoneVerified
                      ? const Icon(
                          Icons.verified_rounded,
                          color: LGColors.green,
                          semanticLabel: 'Verified contact',
                        )
                      : const Icon(Icons.chevron_right),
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

class _AddCustomerDialog extends StatefulWidget {
  final int businessId;
  const _AddCustomerDialog({required this.businessId});
  @override
  State<_AddCustomerDialog> createState() => _AddCustomerDialogState();
}

class _AddCustomerDialogState extends State<_AddCustomerDialog> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    _phone.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      final created = await DashboardApi.instance.createCustomer(
        widget.businessId,
        name: _name.text.trim(),
        email: _email.text.trim(),
        phone: _phone.text.trim(),
      );
      if (mounted) Navigator.of(context).pop(created.summary.id);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = _errorText(e, 'Could not add that customer.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Add customer'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _name,
            decoration: InputDecoration(
              labelText: 'Name',
              errorText: _fields['name'],
            ),
          ),
          TextField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            decoration: InputDecoration(
              labelText: 'Email',
              errorText: _fields['email'],
            ),
          ),
          TextField(
            controller: _phone,
            keyboardType: TextInputType.phone,
            decoration: InputDecoration(
              labelText: 'Phone',
              errorText: _fields['phone'],
            ),
          ),
          if (_error != null && _fields.isEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                _error!,
                style: LGText.inter(size: 12, color: LGColors.danger),
              ),
            ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Cancel'),
      ),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Save')),
    ],
  );
}

// ── Profile ───────────────────────────────────────────────────────────────

class CustomerDetailScreen extends StatefulWidget {
  final int businessId, customerId;
  const CustomerDetailScreen({
    super.key,
    required this.businessId,
    required this.customerId,
  });
  @override
  State<CustomerDetailScreen> createState() => _CustomerDetailScreenState();
}

class _CustomerDetailScreenState extends State<CustomerDetailScreen> {
  final _api = DashboardApi.instance;
  CustomerDetail? _data;
  List<CustomerTimelineItem> _timeline = const [];
  String? _message;
  bool _error = false, _busy = false;
  final _note = TextEditingController();
  final _memoryKey = TextEditingController();
  final _memoryFact = TextEditingController();
  final _evidence = TextEditingController();
  final Map<int, TextEditingController> _methods = {};
  String _memoryKind = 'STATED';
  String _consentPurpose = 'MARKETING', _consentStatus = 'GRANTED';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final c in [
      _note,
      _memoryKey,
      _memoryFact,
      _evidence,
      ..._methods.values,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final results = await Future.wait([
        _api.customer(widget.businessId, widget.customerId),
        _api.customerTimeline(widget.businessId, widget.customerId),
      ]);
      if (!mounted) return;
      setState(() {
        _data = results[0] as CustomerDetail;
        _timeline = results[1] as List<CustomerTimelineItem>;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = _errorText(e, 'Could not open that customer.');
        });
      }
    }
  }

  Future<void> _run(Future<void> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      await action();
      _error = false;
      _message = done;
      await _load();
    } catch (e) {
      _error = true;
      _message = _errorText(e, 'That did not work. Please try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  TextEditingController _method(int id) =>
      _methods.putIfAbsent(id, TextEditingController.new);

  @override
  Widget build(BuildContext context) {
    final d = _data;
    final id = widget.customerId;
    final bid = widget.businessId;
    return Scaffold(
      appBar: AppBar(title: Text(d?.summary.name ?? 'Customer')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            if (_message != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Text(
                  _message!,
                  style: LGText.inter(
                    size: 13,
                    color: _error ? LGColors.danger : LGColors.green,
                  ),
                ),
              ),
            if (d == null && !_error)
              const Padding(
                padding: EdgeInsets.all(24),
                child: Center(child: CircularProgressIndicator()),
              ),
            if (d != null) ...[
              Text(
                'First seen ${_date(d.summary.firstSeen)} · last seen ${_date(d.summary.lastSeen)}\n'
                '${d.conversations} conversation${d.conversations == 1 ? '' : 's'} · ${d.leads} lead${d.leads == 1 ? '' : 's'}',
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
              if (d.duplicates > 0)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    'Possible duplicate: another profile shares these contact details. Review it on the website.',
                    style: LGText.inter(size: 12, color: LGColors.warning),
                  ),
                ),
              const SizedBox(height: 12),
              _Section(
                title: 'Contact details',
                children: [
                  for (final c in d.contacts)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Wrap(
                            spacing: 8,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Text(
                                c.value,
                                style: LGText.inter(
                                  size: 14,
                                  weight: FontWeight.w600,
                                ),
                              ),
                              c.verified
                                  ? _pill('Verified', LGColors.green)
                                  : _pill('Not verified', LGColors.textMuted),
                            ],
                          ),
                          if (c.verified)
                            Text(
                              '${c.method} (${c.verifiedBy})',
                              style: LGText.inter(
                                size: 12,
                                color: LGColors.textMuted,
                              ),
                            )
                          else
                            Row(
                              children: [
                                Expanded(
                                  child: TextField(
                                    controller: _method(c.id),
                                    decoration: const InputDecoration(
                                      isDense: true,
                                      hintText: 'How did you verify it?',
                                    ),
                                  ),
                                ),
                                TextButton(
                                  onPressed: _busy
                                      ? null
                                      : () => _run(
                                          () => _api.verifyCustomerContact(
                                            bid,
                                            id,
                                            c.id,
                                            _method(c.id).text.trim(),
                                          ),
                                          'Marked as verified.',
                                        ),
                                  child: const Text('Verify'),
                                ),
                              ],
                            ),
                        ],
                      ),
                    ),
                  if (d.contacts.isEmpty)
                    Text(
                      'No contact details yet.',
                      style: LGText.inter(size: 13, color: LGColors.textMuted),
                    ),
                ],
              ),
              _Section(
                title: 'What we know',
                subtitle:
                    'Stated = the customer said it. Inferred = a guess, removed after a year unless someone confirms it.',
                children: [
                  for (final m in d.memories)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            m.key.replaceAll('_', ' '),
                            style: LGText.inter(
                              size: 11,
                              color: LGColors.textMuted,
                            ),
                          ),
                          Wrap(
                            spacing: 8,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Text(
                                m.fact,
                                style: LGText.inter(
                                  size: 14,
                                  weight: FontWeight.w600,
                                ),
                              ),
                              _pill(
                                m.label,
                                m.status == 'VERIFIED'
                                    ? LGColors.green
                                    : m.kind == 'INFERRED'
                                    ? LGColors.purple
                                    : LGColors.textMuted,
                              ),
                            ],
                          ),
                          Wrap(
                            spacing: 4,
                            children: [
                              if (m.status != 'VERIFIED')
                                TextButton(
                                  onPressed: _busy
                                      ? null
                                      : () => _run(
                                          () => _api.setCustomerMemoryStatus(
                                            bid,
                                            id,
                                            m.id,
                                            'VERIFIED',
                                          ),
                                          'Confirmed.',
                                        ),
                                  child: const Text('Confirm'),
                                ),
                              TextButton(
                                onPressed: _busy
                                    ? null
                                    : () => _run(
                                        () => _api.setCustomerMemoryStatus(
                                          bid,
                                          id,
                                          m.id,
                                          'REJECTED',
                                        ),
                                        'Marked as not true.',
                                      ),
                                child: const Text('Not true'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  TextField(
                    controller: _memoryKey,
                    decoration: const InputDecoration(
                      labelText: 'About (e.g. seating)',
                    ),
                  ),
                  TextField(
                    controller: _memoryFact,
                    decoration: const InputDecoration(
                      labelText: 'What is known',
                    ),
                  ),
                  Row(
                    children: [
                      Expanded(
                        child: DropdownButton<String>(
                          isExpanded: true,
                          value: _memoryKind,
                          items: const [
                            DropdownMenuItem(
                              value: 'STATED',
                              child: Text('Stated'),
                            ),
                            DropdownMenuItem(
                              value: 'INFERRED',
                              child: Text('Inferred'),
                            ),
                          ],
                          onChanged: (v) =>
                              setState(() => _memoryKind = v ?? 'STATED'),
                        ),
                      ),
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () {
                                final key = _memoryKey.text
                                    .trim()
                                    .toLowerCase()
                                    .replaceAll(RegExp(r'[^a-z0-9]+'), '_')
                                    .replaceAll(RegExp(r'^_+|_+$'), '');
                                _run(() async {
                                  await _api.addCustomerMemory(
                                    bid,
                                    id,
                                    key.isEmpty ? 'note' : key,
                                    _memoryFact.text.trim(),
                                    kind: _memoryKind,
                                  );
                                  _memoryKey.clear();
                                  _memoryFact.clear();
                                }, 'Added.');
                              },
                        child: const Text('Add'),
                      ),
                    ],
                  ),
                ],
              ),
              _Section(
                title: 'Consent',
                children: [
                  Text(
                    'Marketing: ${d.marketingAllowed ? 'allowed' : 'not given'} · Service updates: ${d.serviceAllowed ? 'allowed' : 'withdrawn'}',
                    style: LGText.inter(size: 13),
                  ),
                  for (final c in d.consent)
                    Text(
                      '${c.purpose.toLowerCase()} · ${c.channel == 'ANY' ? 'any channel' : c.channel.toLowerCase()}: '
                      '${c.status.toLowerCase()} ${_date(c.at)}${c.evidence.isEmpty ? '' : ' — ${c.evidence}'}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  Row(
                    children: [
                      Expanded(
                        child: DropdownButton<String>(
                          isExpanded: true,
                          value: _consentPurpose,
                          items: const [
                            DropdownMenuItem(
                              value: 'MARKETING',
                              child: Text('Marketing'),
                            ),
                            DropdownMenuItem(
                              value: 'SERVICE',
                              child: Text('Service updates'),
                            ),
                          ],
                          onChanged: (v) => setState(
                            () => _consentPurpose = v ?? 'MARKETING',
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: DropdownButton<String>(
                          isExpanded: true,
                          value: _consentStatus,
                          items: const [
                            DropdownMenuItem(
                              value: 'GRANTED',
                              child: Text('Granted'),
                            ),
                            DropdownMenuItem(
                              value: 'WITHDRAWN',
                              child: Text('Withdrawn'),
                            ),
                          ],
                          onChanged: (v) =>
                              setState(() => _consentStatus = v ?? 'GRANTED'),
                        ),
                      ),
                    ],
                  ),
                  TextField(
                    controller: _evidence,
                    decoration: const InputDecoration(
                      labelText: 'How was it given?',
                    ),
                  ),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: _busy
                          ? null
                          : () => _run(() async {
                              await _api.recordCustomerConsent(
                                bid,
                                id,
                                purpose: _consentPurpose,
                                status: _consentStatus,
                                evidence: _evidence.text.trim(),
                              );
                              _evidence.clear();
                            }, 'Consent recorded.'),
                      child: const Text('Record'),
                    ),
                  ),
                ],
              ),
              if (d.deals.isNotEmpty || d.openFollowUps > 0)
                _Section(
                  title: 'Deals',
                  subtitle: d.openFollowUps > 0
                      ? '${d.openFollowUps} open follow-up${d.openFollowUps == 1 ? '' : 's'} for this customer.'
                      : null,
                  children: [
                    for (final deal in d.deals)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        onTap: () => Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => DealDetailScreen(businessId: widget.businessId, dealId: deal.id),
                          ),
                        ),
                        title: Text(deal.title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
                        subtitle: Text(
                          [
                            deal.stage,
                            if (deal.estimatedValue != null)
                              '${formatMoney(deal.estimatedValue, deal.currency)} (estimate)',
                          ].join(' · '),
                          style: LGText.inter(size: 12, color: LGColors.textMuted),
                        ),
                        trailing: _pill(
                          deal.status == 'WON' ? 'Won' : deal.status == 'LOST' ? 'Lost' : 'Open',
                          deal.status == 'WON'
                              ? LGColors.green
                              : deal.status == 'LOST'
                              ? LGColors.danger
                              : LGColors.cyan,
                        ),
                      ),
                  ],
                ),
              _Section(
                title: 'Internal notes',
                subtitle:
                    'Only your team sees these — never the customer or the AI that talks to customers.',
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _note,
                          maxLength: 2000,
                          decoration: const InputDecoration(
                            hintText: 'Add a note',
                            counterText: '',
                          ),
                        ),
                      ),
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () => _run(() async {
                                await _api.addCustomerNote(
                                  bid,
                                  id,
                                  _note.text.trim(),
                                );
                                _note.clear();
                              }, 'Note added.'),
                        child: const Text('Add'),
                      ),
                    ],
                  ),
                  for (final n in d.notes)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        '${n.text}\n${n.by} · ${_date(n.at)}',
                        style: LGText.inter(size: 13),
                      ),
                    ),
                ],
              ),
              _Section(
                title: 'History',
                children: [
                  if (_timeline.isEmpty)
                    Text(
                      'No history yet.',
                      style: LGText.inter(size: 13, color: LGColors.textMuted),
                    ),
                  for (final t in _timeline)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(
                        '${t.title}${t.status.isEmpty ? '' : ' · ${t.status.toLowerCase()}'}'
                        '${t.by.isEmpty ? '' : ' · ${t.by}'} — ${_date(t.at)}',
                        style: LGText.inter(size: 12),
                      ),
                    ),
                ],
              ),
              if (d.canManage)
                Text(
                  'Merging duplicates, exporting a customer’s data and erasing it are on the website.',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
