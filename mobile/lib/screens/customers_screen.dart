// Customers (LeadGenius 3.0 Phase 1): the mobile companion to the website's
// Customers page. Directory, profile, verification, memory, consent and
// internal notes. Merging, export and erasure are deliberate desk tasks and
// stay on the website (docs/CUSTOMER_INTELLIGENCE.md); the server enforces
// every rule either way.
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import 'sales_screen.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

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

/// A profile panel: gradient icon tile, title, optional trailing control
/// (usually a + that opens the add form), then its rows.
class _Panel extends StatelessWidget {
  final IconData icon;
  final String title;
  final Widget? trailing;
  final List<Widget> children;
  final Color? border;
  const _Panel({required this.icon, required this.title, this.trailing, required this.children, this.border});
  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 14),
    padding: const EdgeInsets.fromLTRB(16, 14, 16, 16),
    decoration: BoxDecoration(
      borderRadius: BorderRadius.circular(20),
      gradient: LinearGradient(
        begin: Alignment.topCenter,
        end: Alignment.bottomCenter,
        colors: [LGColors.surface.withValues(alpha: .95), LGColors.surface.withValues(alpha: .75)],
      ),
      border: Border.all(color: border ?? LGColors.textMuted.withValues(alpha: .16)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Container(
              width: 30,
              height: 30,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(10),
                gradient: LinearGradient(colors: [LGColors.cyan.withValues(alpha: .85), LGColors.purple.withValues(alpha: .85)]),
                boxShadow: [BoxShadow(color: LGColors.cyan.withValues(alpha: .25), blurRadius: 12, offset: const Offset(0, 4))],
              ),
              child: Icon(icon, size: 15, color: Colors.white),
            ),
            const SizedBox(width: 10),
            Expanded(child: Text(title, style: LGText.inter(size: 15, weight: FontWeight.w700))),
            ?trailing,
          ],
        ),
        const SizedBox(height: 10),
        ...children,
      ],
    ),
  );
}

/// The round + on a panel; turns into an × while its form is open.
Widget _addButton({required bool open, required String label, required VoidCallback onTap}) => Tooltip(
  message: label,
  child: Semantics(
    button: true,
    label: label,
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(10),
      child: Container(
        width: 34,
        height: 34,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(10),
          color: LGColors.cyan.withValues(alpha: open ? .2 : .08),
          border: Border.all(color: LGColors.cyan.withValues(alpha: .4)),
        ),
        child: AnimatedRotation(
          turns: open ? .125 : 0,
          duration: const Duration(milliseconds: 200),
          child: const Icon(Icons.add_rounded, size: 20, color: LGColors.cyan),
        ),
      ),
    ),
  ),
);

Widget _empty(String text) => Text(text, style: LGText.inter(size: 13.5, color: LGColors.textMuted));

BoxDecoration _formBox() => BoxDecoration(
  borderRadius: BorderRadius.circular(14),
  color: Colors.white.withValues(alpha: .03),
  border: Border.all(color: LGColors.textMuted.withValues(alpha: .16)),
);

String _ago(DateTime? time) {
  if (time == null) return '';
  final diff = DateTime.now().difference(time.toLocal());
  if (diff.inMinutes < 1) return 'just now';
  if (diff.inHours < 1) return '${diff.inMinutes} min ago';
  if (diff.inDays < 1) return '${diff.inHours} h ago';
  if (diff.inDays < 30) return '${diff.inDays}d ago';
  return _date(time);
}

const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
String _longDate(DateTime? d) => d == null ? '' : '${d.day} ${_months[d.month - 1]} ${d.year}';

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
      appBar: AppBar(title: const Text('Customers'), actions: const [PageHelpButton('customers')]),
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
            GuideTarget('customers.list', child: Text(
              'One profile per person, built from their conversations and what your team records.',
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            )),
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
  final _contactValue = TextEditingController();
  final _name = TextEditingController();
  final _tags = TextEditingController();
  String _memoryKind = 'STATED', _contactKind = 'EMAIL';
  String _open = '';
  int? _verifyOpen;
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
      _contactValue,
      _name,
      _tags,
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
        final summary = _data!.summary;
        _name.text = summary.hasName ? summary.name : '';
        _tags.text = summary.tags.join(', ');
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

  void _toggle(String which) => setState(() => _open = _open == which ? '' : which);

  String get _initials {
    final parts = (_data?.summary.name ?? '').trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    return (parts.first[0] + (parts.length > 1 ? parts.last[0] : '')).toUpperCase();
  }

  Future<void> _launch(Uri uri) async {
    if (!await launchUrl(uri) && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Could not open ${uri.path}')));
    }
  }

  // ── Hero: who they are, how to reach them, the numbers ──────────────────

  Widget _quick(IconData icon, String label, VoidCallback? onTap, {bool on = false}) => Expanded(
    child: Material(
      color: on ? LGColors.cyan.withValues(alpha: .12) : Colors.white.withValues(alpha: .04),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: BorderSide(color: on ? LGColors.cyan.withValues(alpha: .55) : LGColors.textMuted.withValues(alpha: .18)),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: SizedBox(
          height: 60,
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 19, color: onTap == null ? LGColors.textMuted : LGColors.cyan),
              const SizedBox(height: 4),
              Text(label, style: LGText.inter(size: 12, weight: FontWeight.w600)),
            ],
          ),
        ),
      ),
    ),
  );

  Widget _stat(int value, String label) => Expanded(
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        color: Colors.white.withValues(alpha: .035),
        border: Border.all(color: LGColors.textMuted.withValues(alpha: .12)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('$value', style: LGText.orbitron(size: 20, color: Colors.white).copyWith(
            shadows: [Shadow(color: LGColors.cyan.withValues(alpha: .55), blurRadius: 16)],
          )),
          const SizedBox(height: 2),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(label.toUpperCase(),
                style: LGText.inter(size: 10.5, weight: FontWeight.w600, color: LGColors.textMuted).copyWith(letterSpacing: .5)),
          ),
        ],
      ),
    ),
  );

  Widget _hero(CustomerDetail d) {
    final s = d.summary;
    final phone = d.contacts.where((c) => c.kind == 'PHONE').firstOrNull;
    final email = d.contacts.where((c) => c.kind == 'EMAIL').firstOrNull;
    final editable = s.status == 'ACTIVE' || s.status == 'ARCHIVED';
    return Container(
      key: const Key('customer-hero'),
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: LGColors.purple.withValues(alpha: .3)),
        gradient: const RadialGradient(
          center: Alignment(-1, -1),
          radius: 1.6,
          colors: [Color(0x3306B6D4), Color(0x228B5CF6), Color(0xF20F172A)],
          stops: [0, .45, 1],
        ),
        boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: .3), blurRadius: 30, offset: const Offset(0, 14))],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 58,
                height: 58,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(18),
                  gradient: const LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [LGColors.cyan, LGColors.purple, LGColors.pink],
                    stops: [0, .6, 1],
                  ),
                  boxShadow: [BoxShadow(color: LGColors.purple.withValues(alpha: .45), blurRadius: 24, offset: const Offset(0, 8))],
                ),
                child: s.hasName
                    ? Text(_initials, style: LGText.orbitron(size: 20, color: Colors.white))
                    : const Icon(Icons.person_rounded, color: Colors.white, size: 28),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    GradientText(
                      s.name,
                      style: LGText.orbitron(size: 22, height: 1.15),
                      gradient: const LinearGradient(colors: [Colors.white, Color(0xFFA5F3FC), Color(0xFFC4B5FD)]),
                    ),
                    if (s.status != 'ACTIVE')
                      Padding(padding: const EdgeInsets.only(top: 4), child: _pill(s.status.toLowerCase(), LGColors.textMuted)),
                    const SizedBox(height: 4),
                    Text(
                      'Since ${_longDate(s.firstSeen)} · seen ${_ago(s.lastSeen)}',
                      style: LGText.inter(size: 12.5, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
            ],
          ),
          if (s.tags.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [for (final t in s.tags) _pill(t, const Color(0xFFC4B5FD))],
              ),
            ),
          const SizedBox(height: 14),
          Row(
            children: [
              if (phone != null) ...[
                _quick(Icons.call_rounded, 'Call', () => _launch(Uri(scheme: 'tel', path: phone.value.replaceAll(RegExp(r'[^\d+]'), '')))),
                const SizedBox(width: 8),
              ],
              if (email != null) ...[
                _quick(Icons.mail_rounded, 'Email', () => _launch(Uri(scheme: 'mailto', path: email.value))),
                const SizedBox(width: 8),
              ],
              if (editable) ...[
                _quick(Icons.edit_rounded, 'Edit', () => _toggle('edit'), on: _open == 'edit'),
                const SizedBox(width: 8),
                _quick(
                  s.status == 'ACTIVE' ? Icons.archive_rounded : Icons.unarchive_rounded,
                  s.status == 'ACTIVE' ? 'Archive' : 'Restore',
                  _busy
                      ? null
                      : () => _run(
                          () => _api.updateCustomer(widget.businessId, widget.customerId,
                              {'status': s.status == 'ACTIVE' ? 'ARCHIVED' : 'ACTIVE'}),
                          s.status == 'ACTIVE' ? 'Archived.' : 'Restored.',
                        ),
                ),
              ],
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              _stat(d.conversations, d.conversations == 1 ? 'Chat' : 'Chats'),
              const SizedBox(width: 8),
              _stat(d.leads, d.leads == 1 ? 'Lead' : 'Leads'),
              const SizedBox(width: 8),
              _stat(d.deals.length, d.deals.length == 1 ? 'Deal' : 'Deals'),
              const SizedBox(width: 8),
              _stat(d.memories.length, d.memories.length == 1 ? 'Fact' : 'Facts'),
            ],
          ),
          if (_open == 'edit' && editable) ...[
            const SizedBox(height: 14),
            TextField(key: const Key('edit-name'), controller: _name, decoration: const InputDecoration(labelText: 'Name')),
            const SizedBox(height: 8),
            TextField(controller: _tags, decoration: const InputDecoration(labelText: 'Tags', hintText: 'e.g. regular, vip')),
            const SizedBox(height: 10),
            Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                TextButton(onPressed: () => setState(() => _open = ''), child: const Text('Cancel')),
                const SizedBox(width: 8),
                FilledButton(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          await _api.updateCustomer(widget.businessId, widget.customerId, {
                            'name': _name.text.trim(),
                            'tags': _tags.text.split(',').map((t) => t.trim()).where((t) => t.isNotEmpty).toList(),
                          });
                          _open = '';
                        }, 'Saved.'),
                  child: const Text('Save'),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  // ── Rows ────────────────────────────────────────────────────────────────

  Widget _iconButton(IconData icon, String label, VoidCallback? onTap, {Color hover = LGColors.danger}) => Tooltip(
    message: label,
    child: Semantics(
      button: true,
      label: label,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(9),
        child: Container(
          width: 32,
          height: 32,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(9),
            border: Border.all(color: LGColors.textMuted.withValues(alpha: .2)),
          ),
          child: Icon(icon, size: 16, color: onTap == null ? LGColors.textMuted.withValues(alpha: .4) : hover),
        ),
      ),
    ),
  );

  Widget _contactRow(CustomerContactInfo c) {
    final mail = c.kind == 'EMAIL';
    final color = mail ? const Color(0xFFA78BFA) : const Color(0xFF22D3EE);
    final open = _verifyOpen == c.id && !c.verified;
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(borderRadius: BorderRadius.circular(12), color: color.withValues(alpha: .14)),
                child: Icon(mail ? Icons.mail_rounded : Icons.call_rounded, size: 17, color: color),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(c.value, style: LGText.inter(size: 14.5, weight: FontWeight.w600)),
                    Text(
                      c.verified ? '${c.method} (${c.verifiedBy})' : (c.source == 'CONVERSATION' ? 'Given in a chat' : c.source == 'STAFF' ? 'Added by your team' : 'Imported'),
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              if (c.verified)
                _pill('Verified', LGColors.green)
              else
                ActionChip(
                  label: const Text('Verify'),
                  labelStyle: LGText.inter(size: 12, weight: FontWeight.w700, color: LGColors.cyan),
                  backgroundColor: LGColors.cyan.withValues(alpha: open ? .2 : .08),
                  side: BorderSide(color: LGColors.cyan.withValues(alpha: .4)),
                  shape: const StadiumBorder(),
                  visualDensity: VisualDensity.compact,
                  onPressed: () => setState(() => _verifyOpen = open ? null : c.id),
                ),
            ],
          ),
          if (open)
            Container(
              margin: const EdgeInsets.only(top: 10),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                color: LGColors.cyan.withValues(alpha: .06),
                border: Border.all(color: LGColors.cyan.withValues(alpha: .3)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextField(
                    controller: _method(c.id),
                    decoration: const InputDecoration(isDense: true, hintText: 'How you checked it (e.g. called them)'),
                  ),
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.centerRight,
                    child: FilledButton(
                      onPressed: _busy
                          ? null
                          : () => _run(() async {
                              await _api.verifyCustomerContact(widget.businessId, widget.customerId, c.id, _method(c.id).text.trim());
                              _verifyOpen = null;
                            }, 'Marked as verified.'),
                      child: const Text('Mark verified'),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _memoryRow(CustomerMemoryInfo m) {
    final guess = m.kind == 'INFERRED' && m.status != 'VERIFIED';
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 10),
      decoration: BoxDecoration(border: Border(top: BorderSide(color: LGColors.textMuted.withValues(alpha: .1)))),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(m.key.replaceAll('_', ' ').toUpperCase(),
                    style: LGText.inter(size: 10.5, weight: FontWeight.w700, color: LGColors.textMuted).copyWith(letterSpacing: .6)),
                const SizedBox(height: 2),
                Text(m.fact, style: LGText.inter(size: 14.5, weight: FontWeight.w600, color: guess ? const Color(0xFFCBD5E1) : LGColors.textPrimary)
                    .copyWith(fontStyle: guess ? FontStyle.italic : FontStyle.normal)),
                const SizedBox(height: 4),
                _pill(m.label, m.status == 'VERIFIED' ? LGColors.green : guess ? LGColors.warning : LGColors.textMuted),
              ],
            ),
          ),
          if (m.status != 'VERIFIED') ...[
            _iconButton(Icons.check_rounded, 'Confirm', _busy
                ? null
                : () => _run(() => _api.setCustomerMemoryStatus(widget.businessId, widget.customerId, m.id, 'VERIFIED'), 'Confirmed.'),
                hover: LGColors.green),
            const SizedBox(width: 6),
          ],
          _iconButton(Icons.close_rounded, 'Not true', _busy
              ? null
              : () => _run(() => _api.setCustomerMemoryStatus(widget.businessId, widget.customerId, m.id, 'REJECTED'), 'Marked as not true.')),
        ],
      ),
    );
  }

  Widget _consentTile(String label, bool ok, String yes, String no) => Expanded(
    child: Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        color: ok ? LGColors.green.withValues(alpha: .07) : LGColors.textMuted.withValues(alpha: .06),
        border: Border.all(color: ok ? LGColors.green.withValues(alpha: .3) : LGColors.textMuted.withValues(alpha: .12)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(ok ? Icons.check_circle_rounded : Icons.remove_circle_rounded, size: 17, color: ok ? LGColors.green : LGColors.textMuted),
          const SizedBox(height: 6),
          Text(label, style: LGText.inter(size: 12, color: LGColors.textMuted)),
          Text(ok ? yes : no, style: LGText.inter(size: 14, weight: FontWeight.w700)),
        ],
      ),
    ),
  );

  Widget _timelineRow(CustomerTimelineItem t, bool last) {
    final color = switch (t.type) {
      'lead' => LGColors.warning,
      'note' => const Color(0xFFFACC15),
      'event' => const Color(0xFFA78BFA),
      _ => LGColors.cyan,
    };
    final icon = switch (t.type) {
      'conversation' => Icons.forum_rounded,
      'lead' => Icons.track_changes_rounded,
      'note' => Icons.sticky_note_2_rounded,
      _ => Icons.history_rounded,
    };
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 36,
            child: Column(
              children: [
                Container(
                  width: 34,
                  height: 34,
                  margin: const EdgeInsets.only(top: 6),
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: const Color(0xFF0B1222),
                    border: Border.all(color: color.withValues(alpha: .6), width: 2),
                    boxShadow: [BoxShadow(color: color.withValues(alpha: .35), blurRadius: 12)],
                  ),
                  child: Icon(icon, size: 15, color: color),
                ),
                if (!last)
                  Expanded(
                    child: Container(
                      width: 2,
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                          colors: [LGColors.cyan.withValues(alpha: .5), LGColors.purple.withValues(alpha: .3)],
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Container(
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                color: Colors.white.withValues(alpha: .03),
                border: Border.all(color: LGColors.textMuted.withValues(alpha: .1)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 8,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(t.title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
                      if (t.status.isNotEmpty) _pill(t.status.toLowerCase(), LGColors.textMuted),
                    ],
                  ),
                  if (t.text.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(t.text, style: LGText.inter(size: 13, color: const Color(0xFFCBD5E1))),
                    ),
                  const SizedBox(height: 2),
                  Text([_ago(t.at), if (t.by.isNotEmpty) t.by].join(' · '),
                      style: LGText.inter(size: 12, color: LGColors.textMuted)),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final d = _data;
    final id = widget.customerId;
    final bid = widget.businessId;
    return Scaffold(
      appBar: AppBar(title: const Text('Customer')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
          children: [
            if (_message != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Text(
                  _message!,
                  style: LGText.inter(size: 13, color: _error ? LGColors.danger : LGColors.green),
                ),
              ),
            if (d == null && !_error)
              const Padding(
                padding: EdgeInsets.all(24),
                child: Center(child: CircularProgressIndicator()),
              ),
            if (d != null) ...[
              _hero(d),
              if (d.duplicates > 0)
                _Panel(
                  icon: Icons.copy_all_rounded,
                  title: 'Possible duplicate',
                  border: LGColors.warning.withValues(alpha: .4),
                  children: [_empty('Another profile shares these contact details. Review it on the website.')],
                ),
              _Panel(
                icon: Icons.contact_phone_rounded,
                title: 'Contact',
                trailing: _addButton(open: _open == 'contact', label: 'Add email or phone', onTap: () => _toggle('contact')),
                children: [
                  if (d.contacts.isEmpty && _open != 'contact') _empty('No email or phone yet.'),
                  for (final c in d.contacts) _contactRow(c),
                  if (_open == 'contact')
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: _formBox(),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          SegmentedButton<String>(
                            segments: const [
                              ButtonSegment(value: 'EMAIL', label: Text('Email'), icon: Icon(Icons.mail_rounded)),
                              ButtonSegment(value: 'PHONE', label: Text('Phone'), icon: Icon(Icons.call_rounded)),
                            ],
                            selected: {_contactKind},
                            onSelectionChanged: (v) => setState(() => _contactKind = v.first),
                          ),
                          const SizedBox(height: 8),
                          TextField(
                            controller: _contactValue,
                            keyboardType: _contactKind == 'EMAIL' ? TextInputType.emailAddress : TextInputType.phone,
                            decoration: InputDecoration(hintText: _contactKind == 'EMAIL' ? 'name@example.com' : 'Phone number'),
                          ),
                          const SizedBox(height: 8),
                          Align(
                            alignment: Alignment.centerRight,
                            child: FilledButton(
                              onPressed: _busy
                                  ? null
                                  : () => _run(() async {
                                      await _api.addCustomerContact(bid, id, _contactKind, _contactValue.text.trim());
                                      _contactValue.clear();
                                      _open = '';
                                    }, 'Contact added (not verified).'),
                              child: const Text('Add'),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
              _Panel(
                icon: Icons.lightbulb_rounded,
                title: 'What we know',
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Tooltip(
                      message: 'Stated: the customer said it. Inferred: a guess, removed after a year unless someone confirms it.',
                      triggerMode: TooltipTriggerMode.tap,
                      child: Padding(
                        padding: EdgeInsets.all(8),
                        child: Icon(Icons.info_outline_rounded, size: 18, color: LGColors.textMuted),
                      ),
                    ),
                    _addButton(open: _open == 'fact', label: 'Add something you know', onTap: () => _toggle('fact')),
                  ],
                ),
                children: [
                  if (d.memories.isEmpty && _open != 'fact') _empty('Nothing yet. Things customers mention in chats show up here.'),
                  for (final m in d.memories) _memoryRow(m),
                  if (_open == 'fact')
                    Container(
                      margin: const EdgeInsets.only(top: 8),
                      padding: const EdgeInsets.all(12),
                      decoration: _formBox(),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          TextField(controller: _memoryKey, decoration: const InputDecoration(labelText: 'About (e.g. goal)')),
                          TextField(controller: _memoryFact, decoration: const InputDecoration(labelText: 'What you know')),
                          const SizedBox(height: 10),
                          SegmentedButton<String>(
                            segments: const [
                              ButtonSegment(value: 'STATED', label: Text('They said it')),
                              ButtonSegment(value: 'INFERRED', label: Text('A guess')),
                            ],
                            selected: {_memoryKind},
                            onSelectionChanged: (v) => setState(() => _memoryKind = v.first),
                          ),
                          const SizedBox(height: 8),
                          Align(
                            alignment: Alignment.centerRight,
                            child: FilledButton(
                              onPressed: _busy
                                  ? null
                                  : () {
                                      final key = _memoryKey.text
                                          .trim()
                                          .toLowerCase()
                                          .replaceAll(RegExp(r'[^a-z0-9]+'), '_')
                                          .replaceAll(RegExp(r'^_+|_+$'), '');
                                      _run(() async {
                                        await _api.addCustomerMemory(bid, id, key.isEmpty ? 'note' : key, _memoryFact.text.trim(),
                                            kind: _memoryKind);
                                        _memoryKey.clear();
                                        _memoryFact.clear();
                                        _open = '';
                                      }, 'Added.');
                                    },
                              child: const Text('Add'),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
              _Panel(
                icon: Icons.shield_rounded,
                title: 'Consent',
                trailing: _addButton(open: _open == 'consent', label: 'Record consent', onTap: () => _toggle('consent')),
                children: [
                  Row(
                    children: [
                      _consentTile('Marketing', d.marketingAllowed, 'Allowed', 'Not given'),
                      const SizedBox(width: 8),
                      _consentTile('Service updates', d.serviceAllowed, 'Allowed', 'Withdrawn'),
                    ],
                  ),
                  if (d.consent.isNotEmpty)
                    Theme(
                      data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                      child: ExpansionTile(
                        tilePadding: EdgeInsets.zero,
                        title: Text('Record (${d.consent.length})', style: LGText.inter(size: 12.5, weight: FontWeight.w600, color: LGColors.textMuted)),
                        children: [
                          for (final c in d.consent)
                            Align(
                              alignment: Alignment.centerLeft,
                              child: Text(
                                '${c.purpose == 'MARKETING' ? 'Marketing' : 'Service'} · ${c.channel == 'ANY' ? 'any channel' : c.channel.toLowerCase()}: '
                                '${c.status.toLowerCase()} ${_date(c.at)}${c.evidence.isEmpty ? '' : ' — ${c.evidence}'}',
                                style: LGText.inter(size: 12, color: LGColors.textMuted),
                              ),
                            ),
                        ],
                      ),
                    ),
                  if (_open == 'consent')
                    Container(
                      margin: const EdgeInsets.only(top: 10),
                      padding: const EdgeInsets.all(12),
                      decoration: _formBox(),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          SegmentedButton<String>(
                            segments: const [
                              ButtonSegment(value: 'MARKETING', label: Text('Marketing')),
                              ButtonSegment(value: 'SERVICE', label: Text('Service')),
                            ],
                            selected: {_consentPurpose},
                            onSelectionChanged: (v) => setState(() => _consentPurpose = v.first),
                          ),
                          const SizedBox(height: 8),
                          SegmentedButton<String>(
                            segments: const [
                              ButtonSegment(value: 'GRANTED', label: Text('Granted')),
                              ButtonSegment(value: 'WITHDRAWN', label: Text('Withdrawn')),
                            ],
                            selected: {_consentStatus},
                            onSelectionChanged: (v) => setState(() => _consentStatus = v.first),
                          ),
                          TextField(controller: _evidence, decoration: const InputDecoration(labelText: 'How was it given?')),
                          const SizedBox(height: 8),
                          Align(
                            alignment: Alignment.centerRight,
                            child: FilledButton(
                              onPressed: _busy
                                  ? null
                                  : () => _run(() async {
                                      await _api.recordCustomerConsent(bid, id,
                                          purpose: _consentPurpose, status: _consentStatus, evidence: _evidence.text.trim());
                                      _evidence.clear();
                                      _open = '';
                                    }, 'Consent recorded.'),
                              child: const Text('Record'),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
              _Panel(
                icon: Icons.sticky_note_2_rounded,
                title: 'Notes',
                trailing: Tooltip(
                  message: 'Only your team sees notes — never the customer or the AI that talks to customers.',
                  triggerMode: TooltipTriggerMode.tap,
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.lock_rounded, size: 13, color: LGColors.textMuted),
                      const SizedBox(width: 4),
                      Text('Team only', style: LGText.inter(size: 12, color: LGColors.textMuted)),
                    ],
                  ),
                ),
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _note,
                          maxLength: 2000,
                          decoration: const InputDecoration(hintText: 'Add a note for your team…', counterText: ''),
                        ),
                      ),
                      const SizedBox(width: 8),
                      FilledButton(
                        onPressed: _busy
                            ? null
                            : () => _run(() async {
                                await _api.addCustomerNote(bid, id, _note.text.trim());
                                _note.clear();
                              }, 'Note added.'),
                        child: const Text('Add'),
                      ),
                    ],
                  ),
                  for (final n in d.notes)
                    Container(
                      margin: const EdgeInsets.only(top: 10),
                      padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(12),
                        color: const Color(0xFFFACC15).withValues(alpha: .05),
                        border: Border(left: BorderSide(color: const Color(0xFFFACC15).withValues(alpha: .55), width: 3)),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(n.text, style: LGText.inter(size: 14)),
                          const SizedBox(height: 2),
                          Text('${n.by} · ${_ago(n.at)}', style: LGText.inter(size: 12, color: LGColors.textMuted)),
                        ],
                      ),
                    ),
                ],
              ),
              if (d.deals.isNotEmpty || d.openFollowUps > 0)
                _Panel(
                  icon: Icons.paid_rounded,
                  title: 'Deals',
                  children: [
                    for (final deal in d.deals)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Material(
                          color: Colors.white.withValues(alpha: .03),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                            side: BorderSide(color: LGColors.textMuted.withValues(alpha: .12)),
                          ),
                          child: ListTile(
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(builder: (_) => DealDetailScreen(businessId: widget.businessId, dealId: deal.id)),
                            ),
                            title: Text(deal.title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
                            subtitle: Text(
                              [deal.stage, if (deal.estimatedValue != null) '${formatMoney(deal.estimatedValue, deal.currency)} (estimate)'].join(' · '),
                              style: LGText.inter(size: 12, color: LGColors.textMuted),
                            ),
                            trailing: _pill(
                              deal.status == 'WON' ? 'Won' : deal.status == 'LOST' ? 'Lost' : 'Open',
                              deal.status == 'WON' ? LGColors.green : deal.status == 'LOST' ? LGColors.danger : LGColors.cyan,
                            ),
                          ),
                        ),
                      ),
                    if (d.openFollowUps > 0)
                      _empty('${d.openFollowUps} open follow-up${d.openFollowUps == 1 ? '' : 's'}.'),
                  ],
                ),
              _Panel(
                icon: Icons.history_rounded,
                title: 'History',
                children: [
                  if (_timeline.isEmpty) _empty('No history yet.'),
                  for (var i = 0; i < _timeline.length; i++) _timelineRow(_timeline[i], i == _timeline.length - 1),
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
