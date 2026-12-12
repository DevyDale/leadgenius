// Support requests (web: Operations > Support requests, page id
// `customer_requests`). Questions, complaints, bookings and service requests
// customers send from the customer page or the chat. Same endpoints, statuses
// and wording as receptionist.html; the server decides what may change.
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import 'customers_screen.dart';
import 'inbox_screen.dart';
import '../widgets/page_help.dart';

const _statuses = {
  'REQUESTED': 'Requested',
  'UNDER_REVIEW': 'Under review',
  'ACCEPTED': 'Accepted',
  'DECLINED': 'Declined',
  'CANCELLED': 'Cancelled',
  'CLOSED': 'Closed',
};
const _kinds = {'ENQUIRY': 'Enquiry', 'BOOKING': 'Booking', 'APPOINTMENT': 'Appointment', 'SERVICE': 'Service request'};
const _actions = {
  'UNDER_REVIEW': 'Mark under review',
  'ACCEPTED': 'Accept',
  'DECLINED': 'Decline',
  'CANCELLED': 'Cancel',
  'CLOSED': 'Close',
  'REQUESTED': 'Reopen',
};
const _events = {
  'REQUEST_RECEIVED': 'Request received',
  'REQUEST_UPDATED': 'Status update',
  'REQUEST_ACCEPTED': 'Accepted',
  'REQUEST_DECLINED': 'Declined',
  'REQUEST_CANCELLED': 'Cancelled',
  'STAFF_REPLY': 'Reply',
};

String requestStatusName(String s) => _statuses[s] ?? s;

Color requestStatusColor(String s) => switch (s) {
  'REQUESTED' => LGColors.cyan,
  'UNDER_REVIEW' => LGColors.warning,
  'ACCEPTED' => LGColors.green,
  'DECLINED' => LGColors.danger,
  _ => LGColors.textMuted,
};

IconData requestKindIcon(String k) => switch (k) {
  'ENQUIRY' => Icons.help_outline_rounded,
  'BOOKING' => Icons.event_available_rounded,
  'APPOINTMENT' => Icons.event_note_rounded,
  'SERVICE' => Icons.build_outlined,
  _ => Icons.mark_email_unread_outlined,
};

DateTime? _date(Object? v) => DateTime.tryParse('${v ?? ''}')?.toLocal();

class SupportRequestsScreen extends StatefulWidget {
  final int businessId, userId;
  final bool canManage;
  final String title;
  const SupportRequestsScreen({
    super.key,
    required this.businessId,
    required this.userId,
    required this.canManage,
    this.title = 'Support requests',
  });
  @override
  State<SupportRequestsScreen> createState() => _SupportRequestsScreenState();
}

class _SupportRequestsScreenState extends State<SupportRequestsScreen> {
  String _status = 'OPEN', _kind = '', _q = '';
  Map<String, dynamic>? _data;
  List<Map<String, dynamic>> _rows = [];
  String? _error;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({int offset = 0}) async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final params = {'status': _status, 'kind': _kind, 'q': _q, if (offset > 0) 'offset': '$offset'}
      ..removeWhere((_, v) => v.isEmpty);
    final query = params.isEmpty ? '' : '?${Uri(queryParameters: params).query}';
    try {
      final data = await DashboardApi.instance.request(
          'GET', '${DashboardApi.instance.bizPath(widget.businessId)}/customer-requests/$query', 'Could not load requests.');
      final rows = [for (final r in (data['results'] as List? ?? const [])) (r as Map).cast<String, dynamic>()];
      if (!mounted) return;
      setState(() {
        _data = data;
        _rows = offset > 0 ? [..._rows, ...rows] : rows;
      });
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load requests.'));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _open(Map<String, dynamic> row) async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => SupportRequestDetailScreen(
        businessId: widget.businessId,
        requestId: row['id'] as int,
        userId: widget.userId,
        canManage: widget.canManage,
      ),
    ));
    if (mounted) _load();
  }

  @override
  Widget build(BuildContext context) {
    final open = _data?['open'] as int? ?? 0;
    final tabs = [('OPEN', 'Open'), ('ACCEPTED', 'Accepted'), ('DECLINED', 'Declined'), ('CLOSED', 'Closed'), ('', 'All')];
    return Scaffold(
      appBar: AppBar(title: Text(widget.title, style: LGText.orbitron(size: 16)), actions: const [PageHelpButton('support_requests')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
          children: [
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(children: [
                for (final t in tabs)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(t.$1 == 'OPEN' && open > 0 ? '${t.$2} · $open' : t.$2),
                      selected: _status == t.$1,
                      onSelected: (_) {
                        setState(() => _status = t.$1);
                        _load();
                      },
                    ),
                  ),
              ]),
            ),
            const SizedBox(height: 10),
            Row(children: [
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: ['REQUESTED', 'UNDER_REVIEW', 'CANCELLED'].contains(_status) ? _status : '',
                  decoration: const InputDecoration(labelText: 'More statuses', isDense: true),
                  items: const [
                    DropdownMenuItem(value: '', child: Text('—')),
                    DropdownMenuItem(value: 'REQUESTED', child: Text('Requested')),
                    DropdownMenuItem(value: 'UNDER_REVIEW', child: Text('Under review')),
                    DropdownMenuItem(value: 'CANCELLED', child: Text('Cancelled')),
                  ],
                  onChanged: (v) {
                    setState(() => _status = (v == null || v.isEmpty) ? 'OPEN' : v);
                    _load();
                  },
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: _kind,
                  decoration: const InputDecoration(labelText: 'Kind', isDense: true),
                  items: [
                    const DropdownMenuItem(value: '', child: Text('All kinds')),
                    for (final k in _kinds.entries) DropdownMenuItem(value: k.key, child: Text(k.value)),
                  ],
                  onChanged: (v) {
                    setState(() => _kind = v ?? '');
                    _load();
                  },
                ),
              ),
            ]),
            const SizedBox(height: 10),
            TextField(
              decoration: const InputDecoration(
                hintText: 'Reference, name or email',
                prefixIcon: Icon(Icons.search_rounded),
                isDense: true,
              ),
              textInputAction: TextInputAction.search,
              onSubmitted: (v) {
                _q = v.trim();
                _load();
              },
            ),
            const SizedBox(height: 10),
            crmNote('Accepting tells the customer. Only accept once you’ve really agreed.', color: LGColors.cyan),
            crmErrorText(_error),
            if (_data == null && _loading)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))
            else if (_rows.isEmpty && _error == null)
              _empty()
            else
              for (final r in _rows) _tile(r),
            if (_data?['next_offset'] != null)
              TextButton(
                onPressed: _loading ? null : () => _load(offset: _data!['next_offset'] as int),
                child: const Text('Show more'),
              ),
          ],
        ),
      ),
    );
  }

  Widget _empty() {
    final filtered = _q.isNotEmpty || _kind.isNotEmpty || _status != 'OPEN';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 32),
      child: Column(children: [
        const Icon(Icons.support_agent_rounded, size: 44, color: LGColors.cyan),
        const SizedBox(height: 12),
        Text(filtered ? 'No requests match' : 'No requests to handle',
            style: LGText.inter(size: 16, weight: FontWeight.w700)),
        const SizedBox(height: 6),
        Text(
          'When a customer sends a question, complaint or request from your customer page or the chat, it lands here for your team to answer.',
          textAlign: TextAlign.center,
          style: LGText.inter(size: 13, color: LGColors.textMuted),
        ),
      ]),
    );
  }

  Widget _tile(Map<String, dynamic> r) {
    final status = '${r['status']}';
    final when = crmWhen(_date(r['created_at']));
    final pref = r['preferred_date'] == null ? '' : ' · ${r['preferred_date']} ${r['preferred_time'] ?? ''}'.trimRight();
    return Card(
      color: LGColors.surfaceAlt,
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => _open(r),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Icon(requestKindIcon('${r['kind']}'), color: LGColors.cyan),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(
                    child: Text('${r['name'] ?? ''}'.isEmpty ? 'No name' : '${r['name']}',
                        style: LGText.inter(size: 14, weight: FontWeight.w700)),
                  ),
                  Text(when, style: LGText.inter(size: 11, color: LGColors.textMuted)),
                ]),
                Text('${r['kind_label']} · #${r['reference']}$pref',
                    style: LGText.inter(size: 12, color: LGColors.textMuted)),
                if ('${r['message'] ?? ''}'.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text('${r['message']}', maxLines: 2, overflow: TextOverflow.ellipsis,
                        style: LGText.inter(size: 13)),
                  ),
                const SizedBox(height: 6),
                Wrap(spacing: 6, runSpacing: 4, children: [
                  crmPill(requestStatusName(status), requestStatusColor(status)),
                  crmPill('${r['source_label'] ?? ''}', LGColors.textMuted),
                  if ('${r['item'] ?? ''}'.isNotEmpty) crmPill('${r['item']}', LGColors.purple),
                ]),
              ]),
            ),
          ]),
        ),
      ),
    );
  }
}

class SupportRequestDetailScreen extends StatefulWidget {
  final int businessId, requestId, userId;
  final bool canManage;
  const SupportRequestDetailScreen({
    super.key,
    required this.businessId,
    required this.requestId,
    required this.userId,
    required this.canManage,
  });
  @override
  State<SupportRequestDetailScreen> createState() => _SupportRequestDetailScreenState();
}

class _SupportRequestDetailScreenState extends State<SupportRequestDetailScreen> {
  Map<String, dynamic>? _r;
  String? _error, _message;
  bool _busy = false;
  final _response = TextEditingController();
  final _note = TextEditingController();

  String get _path => '${DashboardApi.instance.bizPath(widget.businessId)}/customer-requests/${widget.requestId}/';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _response.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final r = await DashboardApi.instance.request('GET', _path, 'Could not load this request.');
      if (mounted) setState(() => _r = r);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load this request.'));
    }
  }

  Future<void> _transition(String status) async {
    setState(() {
      _busy = true;
      _error = null;
      _message = null;
    });
    try {
      final body = <String, Object?>{
        if (status.isNotEmpty) 'status': status,
        'note': _note.text.trim(),
        if (status.isNotEmpty && _response.text.trim().isNotEmpty) 'response_note': _response.text.trim(),
      };
      final r = await DashboardApi.instance.request('PATCH', _path, 'Could not update this request.', body: body);
      if (!mounted) return;
      _note.clear();
      _response.clear();
      setState(() {
        _r = r;
        _message = status.isEmpty ? 'Note saved.' : 'Request ${requestStatusName(status).toLowerCase()}.';
      });
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not update this request.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _r;
    return Scaffold(
      appBar: AppBar(title: Text(r == null ? 'Request' : '#${r['reference']}', style: LGText.orbitron(size: 16))),
      body: r == null
          ? Center(child: _error != null ? crmErrorText(_error) : const CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
              children: [
                Row(children: [
                  Icon(requestKindIcon('${r['kind']}'), color: LGColors.cyan, size: 30),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text('${r['name'] ?? ''}'.isEmpty ? '${r['kind_label']}' : '${r['name']}',
                          style: LGText.inter(size: 18, weight: FontWeight.w700)),
                      Text('${r['kind_label']} · #${r['reference']}',
                          style: LGText.inter(size: 12, color: LGColors.textMuted)),
                    ]),
                  ),
                ]),
                const SizedBox(height: 10),
                Wrap(spacing: 8, children: [
                  crmPill(requestStatusName('${r['status']}'), requestStatusColor('${r['status']}')),
                  if ('${r['decided_by'] ?? ''}'.isNotEmpty) crmNote('by ${r['decided_by']}'),
                ]),
                if (_message != null) crmNote(_message!, color: LGColors.green),
                crmErrorText(_error),
                CrmSection(title: 'Details', children: [
                  _row('Name', r['name']),
                  _row('Email', r['email']),
                  _row('Phone', r['phone']),
                  if ('${r['item'] ?? ''}'.isNotEmpty) _row('Item', r['item']),
                  if ('${r['category'] ?? ''}'.isNotEmpty) _row('Topic', r['category']),
                  if (r['preferred_date'] != null) _row('Preferred', '${r['preferred_date']} ${r['preferred_time'] ?? ''}'),
                  if (r['party_size'] != null) _row('People', r['party_size']),
                  for (final f in ((r['fields'] as Map?) ?? const {}).entries) _row('${f.key}', f.value),
                  if ('${r['message'] ?? ''}'.isNotEmpty)
                    Padding(padding: const EdgeInsets.only(top: 8), child: Text('${r['message']}', style: LGText.inter(size: 14))),
                ]),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  if (r['conversation'] != null)
                    OutlinedButton.icon(
                      icon: const Icon(Icons.forum_outlined, size: 18),
                      label: const Text('Open conversation'),
                      onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                        builder: (_) => InboxConversationScreen(
                          businessId: widget.businessId,
                          conversationId: r['conversation'] as int,
                          userId: widget.userId,
                          canManage: widget.canManage,
                        ),
                      )),
                    ),
                  if (r['customer'] != null)
                    TextButton(
                      onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                        builder: (_) => CustomerDetailScreen(businessId: widget.businessId, customerId: r['customer'] as int),
                      )),
                      child: const Text('Customer profile'),
                    ),
                ]),
                const SizedBox(height: 12),
                if ((r['allowed'] as List? ?? const []).isNotEmpty)
                  CrmSection(
                    title: 'Update the status',
                    subtitle: ['BOOKING', 'APPOINTMENT', 'SERVICE'].contains(r['kind'])
                        ? 'Accept only when your business has really agreed to it. The customer is told.'
                        : null,
                    children: [
                      TextField(
                        controller: _response,
                        maxLength: 1000,
                        minLines: 1,
                        maxLines: 3,
                        decoration: const InputDecoration(labelText: 'Message for the customer (optional)'),
                      ),
                      TextField(
                        controller: _note,
                        maxLength: 1000,
                        minLines: 1,
                        maxLines: 3,
                        decoration: const InputDecoration(labelText: 'Internal note (optional, never shown to the customer)'),
                      ),
                      Wrap(spacing: 8, runSpacing: 8, children: [
                        for (final s in (r['allowed'] as List).map((e) => '$e'))
                          s == 'ACCEPTED'
                              ? FilledButton(onPressed: _busy ? null : () => _transition(s), child: Text(_actions[s] ?? s))
                              : OutlinedButton(
                                  style: s == 'DECLINED' ? OutlinedButton.styleFrom(foregroundColor: LGColors.danger) : null,
                                  onPressed: _busy ? null : () => _transition(s),
                                  child: Text(_actions[s] ?? s),
                                ),
                        TextButton(
                          onPressed: _busy ? null : () => _note.text.trim().isEmpty ? null : _transition(''),
                          child: const Text('Save note only'),
                        ),
                      ]),
                    ],
                  ),
                CrmSection(title: 'History', children: [
                  for (final h in (r['history'] as List? ?? const []).cast<Map>())
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(
                          '${crmWhen(_date(h['at']))} · ${h['by']}${h['visible_to_customer'] == false ? ' · internal' : ''}',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                        Text(
                          '${h['status'] != null && '${h['status']}'.isNotEmpty ? requestStatusName('${h['status']}') : 'Note'}'
                          '${'${h['note'] ?? ''}'.isNotEmpty ? ': ${h['note']}' : ''}',
                          style: LGText.inter(size: 13),
                        ),
                      ]),
                    ),
                ]),
                if ((r['notifications'] as List? ?? const []).isNotEmpty)
                  CrmSection(title: 'Messages to the customer', children: [
                    for (final n in (r['notifications'] as List).cast<Map>())
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Wrap(spacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
                          crmPill('${n['status_label']}', n['status'] == 'SENT'
                              ? LGColors.green
                              : ['FAILED', 'UNKNOWN'].contains(n['status']) ? LGColors.warning : LGColors.textMuted),
                          Text('${_events[n['event']] ?? n['event']}${'${n['channel_type'] ?? ''}'.isNotEmpty ? ' · ${n['channel_type']}' : ''}',
                              style: LGText.inter(size: 13)),
                          if ('${n['detail'] ?? ''}'.isNotEmpty)
                            Text('${n['detail']}', style: LGText.inter(size: 11, color: LGColors.textMuted)),
                        ]),
                      ),
                  ]),
              ],
            ),
    );
  }

  Widget _row(String label, Object? value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 3),
    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SizedBox(width: 90, child: Text(label, style: LGText.inter(size: 13, color: LGColors.textMuted))),
      Expanded(child: Text('${value ?? ''}'.isEmpty ? '–' : '$value', style: LGText.inter(size: 13))),
    ]),
  );
}
