// Business platform screens (Milestone 6): the mobile equivalents of the web
// dashboard's Reservations / Appointment requests page, the Locations,
// Departments and Team access settings, the plan view and the workspace
// questions. Same Django endpoints; every rule (plan, role, scope) is
// enforced on the server and the app only shows the answer.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/page_help.dart';

String platformErrorText(Object e, String fallback) =>
    e is ApiException ? e.message : fallback;

class _Card extends StatelessWidget {
  final Widget child;
  const _Card({required this.child});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Material(
      color: LGColors.surfaceAlt,
      borderRadius: BorderRadius.circular(16),
      child: Padding(padding: const EdgeInsets.all(14), child: child),
    ),
  );
}

class _Message extends StatelessWidget {
  final String? text;
  final bool error;
  const _Message(this.text, {this.error = false});
  @override
  Widget build(BuildContext context) => text == null || text!.isEmpty
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: Text(
            text!,
            style: LGText.inter(
              size: 13,
              color: error ? LGColors.danger : LGColors.green,
            ),
          ),
        );
}

Widget _intro(String text) => Padding(
  padding: const EdgeInsets.only(bottom: 14),
  child: Text(
    text,
    style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.45),
  ),
);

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

// ── Dashboard widgets ─────────────────────────────────────────────────────

class WorkspaceWidgets extends StatelessWidget {
  final List<DashboardWidgetData> widgets;
  final void Function(DashboardWidgetData)? onOpen;
  const WorkspaceWidgets({super.key, required this.widgets, this.onOpen});

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final columns = c.maxWidth >= 560 ? 3 : 2;
      final width = (c.maxWidth - 8 * (columns - 1)) / columns;
      return Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final w in widgets)
            SizedBox(
              width: width,
              child: Semantics(
                label: '${w.title}: ${w.value}. ${w.detail}',
                child: Material(
                  color: LGColors.surface,
                  borderRadius: BorderRadius.circular(14),
                  child: InkWell(
                    borderRadius: BorderRadius.circular(14),
                    onTap: onOpen == null ? null : () => onOpen!(w),
                    child: Container(
                      padding: const EdgeInsets.fromLTRB(12, 10, 12, 11),
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(
                          color: w.value > 0 ? LGColors.cyan.withValues(alpha: .35) : LGColors.border,
                        ),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '${w.value}',
                            // Inter: Orbitron's slashed zero reads as an icon.
                            style: LGText.inter(
                              size: 22,
                              weight: FontWeight.w800,
                              color: w.value > 0 ? LGColors.cyan : LGColors.textMuted,
                            ),
                          ),
                          const SizedBox(height: 3),
                          Text(
                            w.title,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: LGText.inter(size: 11.5, height: 1.25, weight: FontWeight.w600,
                                color: w.value > 0 ? LGColors.textPrimary : LGColors.textMuted),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      );
    },
  );
}

// ── Requests (reservations / appointment requests) ───────────────────────

class RequestsScreen extends StatefulWidget {
  final int businessId;
  final String title;
  final List<PlaceRef> locations;
  const RequestsScreen({
    super.key,
    required this.businessId,
    required this.title,
    this.locations = const [],
  });
  @override
  State<RequestsScreen> createState() => _RequestsScreenState();
}

class _RequestsScreenState extends State<RequestsScreen> {
  final _api = DashboardApi.instance;
  BookingRequests? _data;
  String _status = '';
  int? _location;
  String? _message;
  bool _error = false;
  int? _busy;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final data = await _api.bookingRequests(
        widget.businessId,
        status: _status,
        locationId: _location,
      );
      if (mounted) setState(() => _data = data);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = platformErrorText(e, 'Could not load requests.');
        });
      }
    }
  }

  Future<void> _set(BookingRequest r, String status) async {
    setState(() => _busy = r.id);
    try {
      await _api.setRequestStatus(widget.businessId, r.id, status);
      _error = false;
      _message = switch (status) {
        'CONFIRMED' => 'Marked as confirmed. Remember to tell the customer.',
        'DECLINED' => 'Marked as declined. Let the customer know.',
        _ => 'Moved back to waiting.',
      };
      await _load();
    } catch (e) {
      _error = true;
      _message = platformErrorText(e, 'Could not update that request.');
    } finally {
      if (mounted) setState(() => _busy = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    return Scaffold(
      appBar: AppBar(title: Text(widget.title), actions: const [PageHelpButton('requests')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            _intro(
              data?.note ??
                  'Requests customers made through your receptionist.',
            ),
            Wrap(
              spacing: 10,
              runSpacing: 8,
              children: [
                DropdownButton<String>(
                  value: _status,
                  items: const [
                    DropdownMenuItem(value: '', child: Text('All')),
                    DropdownMenuItem(
                      value: 'REQUESTED',
                      child: Text('Waiting for you'),
                    ),
                    DropdownMenuItem(
                      value: 'CONFIRMED',
                      child: Text('Confirmed'),
                    ),
                    DropdownMenuItem(
                      value: 'DECLINED',
                      child: Text('Declined'),
                    ),
                  ],
                  onChanged: (v) {
                    setState(() => _status = v ?? '');
                    _load();
                  },
                ),
                if (widget.locations.length > 1)
                  DropdownButton<int?>(
                    value: _location,
                    items: [
                      const DropdownMenuItem<int?>(
                        value: null,
                        child: Text('All locations'),
                      ),
                      for (final l in widget.locations)
                        DropdownMenuItem<int?>(
                          value: l.id,
                          child: Text(l.name),
                        ),
                    ],
                    onChanged: (v) {
                      setState(() => _location = v);
                      _load();
                    },
                  ),
              ],
            ),
            const SizedBox(height: 8),
            _Message(_message, error: _error),
            if (data == null && _message == null)
              const Center(child: CircularProgressIndicator()),
            if (data != null && data.requests.isEmpty)
              Text(
                'No requests here yet.',
                style: LGText.inter(size: 13, color: LGColors.textMuted),
              ),
            for (final r in data?.requests ?? const <BookingRequest>[])
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 8,
                      runSpacing: 4,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          r.name.isEmpty ? 'Customer' : r.name,
                          style: LGText.inter(
                            size: 15,
                            weight: FontWeight.w700,
                          ),
                        ),
                        _pill(
                          r.statusLabel,
                          r.confirmed
                              ? LGColors.green
                              : r.status == 'DECLINED'
                              ? LGColors.textMuted
                              : LGColors.warning,
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(r.when, style: LGText.inter(size: 13)),
                    Text(
                      [r.phone, r.email].where((p) => p.isNotEmpty).join(' · '),
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                    if (r.specialRequests.isNotEmpty)
                      Text(
                        '“${r.specialRequests}”',
                        style: LGText.inter(
                          size: 12,
                          color: LGColors.textMuted,
                        ),
                      ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        if (r.status == 'REQUESTED') ...[
                          FilledButton(
                            onPressed: _busy == r.id
                                ? null
                                : () => _set(r, 'CONFIRMED'),
                            child: const Text('I’ve confirmed it'),
                          ),
                          OutlinedButton(
                            onPressed: _busy == r.id
                                ? null
                                : () => _set(r, 'DECLINED'),
                            child: const Text('Decline'),
                          ),
                        ] else
                          TextButton(
                            onPressed: _busy == r.id
                                ? null
                                : () => _set(r, 'REQUESTED'),
                            child: const Text('Undo'),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 8),
            Text(
              'Marking a request confirmed only records it here. Contact the customer yourself — LeadGenius does not message them.',
              style: LGText.inter(
                size: 12,
                color: LGColors.textMuted,
                height: 1.4,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

// ── Locations ─────────────────────────────────────────────────────────────

class LocationsScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  const LocationsScreen({
    super.key,
    required this.businessId,
    required this.businessName,
  });
  @override
  State<LocationsScreen> createState() => _LocationsScreenState();
}

class _LocationsScreenState extends State<LocationsScreen> {
  final _api = DashboardApi.instance;
  LocationList? _data;
  String? _message;
  bool _error = false, _busy = false;
  final _name = TextEditingController(),
      _address = TextEditingController(),
      _city = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    _address.dispose();
    _city.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final data = await _api.locations(widget.businessId);
      if (mounted) setState(() => _data = data);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = platformErrorText(e, 'Could not load locations.');
        });
      }
    }
  }

  Future<void> _run(Future<void> Function() action, String done) async {
    setState(() => _busy = true);
    _billingNote = '';
    try {
      await action();
      _error = false;
      _message = _billingNote.isEmpty ? done : '$done $_billingNote';
      await _load();
    } on PriceChangeRequired catch (quote) {
      if (!mounted) return;
      final ok = await showDialog<bool>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('Confirm price change'),
          content: Text(quote.message),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Confirm'),
            ),
          ],
        ),
      );
      final retry = _retryConfirmed;
      if (ok == true && retry != null) {
        _busy = false;
        _retryConfirmed = null;
        return _run(retry, done);
      }
    } catch (e) {
      _error = true;
      _message = platformErrorText(e, 'Could not save that location.');
    } finally {
      _retryConfirmed = null;
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> Function()? _retryConfirmed;

  Future<void> _add() {
    final fields = {
      'name': _name.text.trim(),
      'address': _address.text.trim(),
      'city': _city.text.trim(),
    };
    _retryConfirmed = () async {
      await _api.saveLocation(widget.businessId, fields, confirmPrice: true);
      _name.clear();
      _address.clear();
      _city.clear();
    };
    return _run(() async {
      await _api.saveLocation(widget.businessId, fields);
      _name.clear();
      _address.clear();
      _city.clear();
    }, 'Location added. Your receptionist now knows about it.');
  }

  Future<void> _patch(LocationInfo l, Map<String, dynamic> body) {
    Future<void> save({bool confirmPrice = false}) async {
      final saved = await _api.saveLocation(
        widget.businessId,
        body,
        id: l.id,
        confirmPrice: confirmPrice,
      );
      _billingNote = saved.billingNote;
    }

    _retryConfirmed = () => save(confirmPrice: true);
    return _run(save, 'Location updated.');
  }

  String _billingNote = '';

  @override
  Widget build(BuildContext context) {
    final data = _data;
    return Scaffold(
      appBar: AppBar(title: const Text('Locations'), actions: const [PageHelpButton('locations')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            _intro(
              'Branches, offices or stores of ${widget.businessName}. Your receptionist tells customers about each active one. '
              'A business without premises doesn’t need one.',
            ),
            _Message(_message, error: _error),
            if (data == null && _message == null)
              const Center(child: CircularProgressIndicator()),
            for (final l in data?.locations ?? const <LocationInfo>[])
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 8,
                      runSpacing: 4,
                      children: [
                        Text(
                          l.name,
                          style: LGText.inter(
                            size: 15,
                            weight: FontWeight.w700,
                          ),
                        ),
                        if (l.isPrimary) _pill('main', LGColors.cyan),
                        if (!l.active) _pill('inactive', LGColors.textMuted),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      l.place.isEmpty ? 'No address yet' : l.place,
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                    if (data!.canManage && !l.isPrimary)
                      Wrap(
                        spacing: 8,
                        children: [
                          if (l.active)
                            TextButton(
                              onPressed: _busy
                                  ? null
                                  : () => _patch(l, {'is_primary': true}),
                              child: const Text('Make main'),
                            ),
                          TextButton(
                            onPressed: _busy
                                ? null
                                : () => _patch(l, {
                                    'status': l.active ? 'INACTIVE' : 'ACTIVE',
                                  }),
                            child: Text(
                              l.active ? 'Mark inactive' : 'Reactivate',
                            ),
                          ),
                        ],
                      ),
                  ],
                ),
              ),
            if (data != null && data.canManage) ...[
              const SizedBox(height: 10),
              Text(
                'Add a location',
                style: LGText.inter(size: 14, weight: FontWeight.w700),
              ),
              if (data.locations.isNotEmpty && !data.multipleAllowed)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    data.multipleMessage,
                    style: LGText.inter(size: 12, color: LGColors.warning),
                  ),
                ),
              TextField(
                controller: _name,
                decoration: const InputDecoration(labelText: 'Name'),
                maxLength: 150,
              ),
              TextField(
                controller: _address,
                decoration: const InputDecoration(labelText: 'Address'),
                maxLength: 500,
              ),
              TextField(
                controller: _city,
                decoration: const InputDecoration(labelText: 'Town or city'),
                maxLength: 200,
              ),
              const SizedBox(height: 8),
              FilledButton(
                onPressed: _busy ? null : _add,
                child: const Text('Add location'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

// ── Departments ───────────────────────────────────────────────────────────

class TeamPerson {
  final int userId;
  final String name;
  const TeamPerson(this.userId, this.name);
}

class DepartmentsScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  final Future<List<TeamPerson>> Function()? loadTeam;
  const DepartmentsScreen({
    super.key,
    required this.businessId,
    required this.businessName,
    this.loadTeam,
  });
  @override
  State<DepartmentsScreen> createState() => _DepartmentsScreenState();
}

class _DepartmentsScreenState extends State<DepartmentsScreen> {
  final _api = DashboardApi.instance;
  DepartmentList? _data;
  List<TeamPerson> _team = const [];
  String? _message;
  bool _error = false, _busy = false;
  final _name = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final data = await _api.departments(widget.businessId);
      final team = widget.loadTeam == null
          ? const <TeamPerson>[]
          : await widget.loadTeam!();
      if (mounted) {
        setState(() {
          _data = data;
          _team = team;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = platformErrorText(e, 'Could not load departments.');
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
      _message = platformErrorText(e, 'Could not save.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    return Scaffold(
      appBar: AppBar(title: const Text('Departments'), actions: const [PageHelpButton('departments')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            _intro(
              'Teams inside ${widget.businessName}. When a lead or conversation is assigned to a department, '
              'its members get a notification.',
            ),
            _Message(_message, error: _error),
            if (data == null && _message == null)
              const Center(child: CircularProgressIndicator()),
            if (data != null && data.departments.isEmpty)
              Text(
                'No departments yet.',
                style: LGText.inter(size: 13, color: LGColors.textMuted),
              ),
            for (final d in data?.departments ?? const <DepartmentInfo>[])
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      d.name,
                      style: LGText.inter(size: 15, weight: FontWeight.w700),
                    ),
                    Text(
                      '${d.openLeads} open leads · ${d.waitingConversations} waiting conversations',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        for (final m in d.members)
                          InputChip(
                            label: Text(
                              m.role == 'MANAGER'
                                  ? '${m.name} (manager)'
                                  : m.name,
                            ),
                            onDeleted:
                                d.canManage &&
                                    (data!.canManage || m.role != 'MANAGER') &&
                                    !_busy
                                ? () => _run(
                                    () => _api.removeDepartmentMember(
                                      widget.businessId,
                                      d.id,
                                      m.userId,
                                    ),
                                    'Removed from ${d.name}.',
                                  )
                                : null,
                          ),
                      ],
                    ),
                    if (d.canManage &&
                        _team.any(
                          (t) => !d.members.any((m) => m.userId == t.userId),
                        ))
                      PopupMenuButton<int>(
                        tooltip: 'Add a team member',
                        onSelected: (id) => _run(
                          () => _api.addDepartmentMember(
                            widget.businessId,
                            d.id,
                            id,
                          ),
                          'Added to ${d.name}.',
                        ),
                        itemBuilder: (_) => [
                          for (final t in _team.where(
                            (t) => !d.members.any((m) => m.userId == t.userId),
                          ))
                            PopupMenuItem(value: t.userId, child: Text(t.name)),
                        ],
                        child: const Padding(
                          padding: EdgeInsets.only(top: 8),
                          child: Text('+ Add a team member'),
                        ),
                      ),
                  ],
                ),
              ),
            if (data != null && data.canManage) ...[
              const SizedBox(height: 10),
              TextField(
                controller: _name,
                decoration: const InputDecoration(
                  labelText: 'New department, e.g. Kitchen',
                ),
                maxLength: 120,
              ),
              FilledButton(
                onPressed: _busy
                    ? null
                    : () {
                        final name = _name.text.trim();
                        if (name.isEmpty) return;
                        _run(() async {
                          await _api.createDepartment(widget.businessId, name);
                          _name.clear();
                        }, 'Department added.');
                      },
                child: const Text('Add department'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

// ── Team access ───────────────────────────────────────────────────────────

class TeamAccessScreen extends StatefulWidget {
  final int businessId;
  final List<PlaceRef> locations;
  const TeamAccessScreen({
    super.key,
    required this.businessId,
    this.locations = const [],
  });
  @override
  State<TeamAccessScreen> createState() => _TeamAccessScreenState();
}

class _TeamAccessScreenState extends State<TeamAccessScreen> {
  final _api = DashboardApi.instance;
  List<MemberAccessInfo>? _members;
  String? _message;
  bool _error = false, _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final members = await _api.memberAccess(widget.businessId);
      if (mounted) setState(() => _members = members);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = platformErrorText(e, 'Could not load team access.');
        });
      }
    }
  }

  Future<void> _save(MemberAccessInfo m) async {
    setState(() => _busy = true);
    try {
      await _api.saveMemberAccess(widget.businessId, m);
      _error = false;
      _message = 'Access saved for ${m.name}.';
    } catch (e) {
      _error = true;
      _message = platformErrorText(e, 'Could not save access.');
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Team access'), actions: const [PageHelpButton('team_access')]),
    body: ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
      children: [
        _intro(
          'By default everyone sees the whole business. Limit a team member to their own locations or departments. '
          'Conversations and leads not placed anywhere stay visible to everyone.',
        ),
        _Message(_message, error: _error),
        if (_members == null && _message == null)
          const Center(child: CircularProgressIndicator()),
        for (final m in _members ?? const <MemberAccessInfo>[])
          _Card(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${m.name} · ${m.role}',
                  style: LGText.inter(size: 15, weight: FontWeight.w700),
                ),
                if (!m.restrictable)
                  Text(
                    'Owners and admins always see everything.',
                    style: LGText.inter(size: 12, color: LGColors.textMuted),
                  )
                else ...[
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Only selected locations'),
                    value: m.locationScope == 'SELECTED',
                    onChanged: (v) => setState(
                      () => m.locationScope = v ? 'SELECTED' : 'ALL',
                    ),
                  ),
                  if (m.locationScope == 'SELECTED')
                    Wrap(
                      spacing: 6,
                      children: [
                        for (final l in widget.locations)
                          FilterChip(
                            label: Text(l.name),
                            selected: m.locationIds.contains(l.id),
                            onSelected: (v) => setState(
                              () => v
                                  ? m.locationIds.add(l.id)
                                  : m.locationIds.remove(l.id),
                            ),
                          ),
                      ],
                    ),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Only their own departments'),
                    value: m.departmentScope == 'SELECTED',
                    onChanged: (v) => setState(
                      () => m.departmentScope = v ? 'SELECTED' : 'ALL',
                    ),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _save(m),
                    child: const Text('Save access'),
                  ),
                ],
              ],
            ),
          ),
      ],
    ),
  );
}

// ── Plan ──────────────────────────────────────────────────────────────────

class PlanScreen extends StatelessWidget {
  final Workspace workspace;
  const PlanScreen({super.key, required this.workspace});

  @override
  Widget build(BuildContext context) {
    final ws = workspace;
    return Scaffold(
      appBar: AppBar(title: const Text('Your plan')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
        children: [
          _intro(
            'What ${ws.businessName} can use on your ${ws.planLabel} plan'
            '${ws.billedLocationsUsed != null ? ' · ${ws.billedLocationsUsed} location${ws.billedLocationsUsed == 1 ? '' : 's'} counted for billing' : ''}. '
            'Plans are changed on the web dashboard (Billing).',
          ),
          Text(
            'Included',
            style: LGText.inter(size: 14, weight: FontWeight.w700),
          ),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final c in ws.included) _pill(c.name, LGColors.green),
            ],
          ),
          if (ws.locked.isNotEmpty) ...[
            const SizedBox(height: 16),
            Text(
              'Not in your plan',
              style: LGText.inter(size: 14, weight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            for (final c in ws.locked)
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        const Icon(
                          Icons.lock_outline,
                          size: 16,
                          color: LGColors.textMuted,
                        ),
                        const SizedBox(width: 6),
                        Expanded(
                          child: Text(
                            c.name,
                            style: LGText.inter(
                              size: 14,
                              weight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                    Text(
                      c.description,
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      c.upgradeMessage.isNotEmpty
                          ? c.upgradeMessage
                          : c.message,
                      style: LGText.inter(size: 12, color: LGColors.warning),
                    ),
                  ],
                ),
              ),
          ],
          if (ws.comingLater.isNotEmpty) ...[
            const SizedBox(height: 16),
            Text(
              'Coming later (not available on any plan yet): ${ws.comingLater.map((c) => c['name']).join(', ')}.',
              style: LGText.inter(size: 12, color: LGColors.textMuted),
            ),
          ],
        ],
      ),
    );
  }
}

// ── Workspace questions (progressive onboarding) ─────────────────────────

class OnboardingScreen extends StatefulWidget {
  final int businessId;
  const OnboardingScreen({super.key, required this.businessId});
  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends State<OnboardingScreen> {
  final _api = DashboardApi.instance;
  OnboardingState? _data;
  String _teamSize = '';
  String _premises = '';
  final Set<String> _ops = {};
  String? _message;
  bool _error = false, _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  void _apply(OnboardingState d) {
    _data = d;
    _teamSize = d.teamSize;
    _premises = d.hasPrimaryLocation
        ? 'yes'
        : d.noPremises == true
        ? 'no'
        : '';
    _ops
      ..clear()
      ..addAll(
        d.operations.where((o) => o.selected && o.available).map((o) => o.id),
      );
  }

  Future<void> _load() async {
    try {
      final d = await _api.onboarding(widget.businessId);
      if (mounted) setState(() => _apply(d));
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = true;
          _message = platformErrorText(e, 'Could not load your setup.');
        });
      }
    }
  }

  Future<void> _save() async {
    setState(() => _busy = true);
    try {
      final d = await _api.saveOnboarding(widget.businessId, {
        'operations': _ops.toList(),
        'completed': true,
        if (_teamSize.isNotEmpty) 'team_size': _teamSize,
        if (_premises.isNotEmpty) 'no_premises': _premises == 'no',
      });
      _apply(d);
      _error = false;
      _message = 'Saved. We switched on what you chose.';
    } catch (e) {
      _error = true;
      _message = platformErrorText(e, 'Could not save your answers.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = _data;
    return Scaffold(
      appBar: AppBar(title: const Text('Setup guide'), actions: const [PageHelpButton('setup_guide')]),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
        children: [
          _intro(
            'A few questions so LeadGenius only switches on what you need. You can change these at any time.',
          ),
          _Message(_message, error: _error),
          if (d == null && _message == null)
            const Center(child: CircularProgressIndicator()),
          if (d != null) ...[
            Text(
              '${d.done} of ${d.total} answered',
              style: LGText.inter(size: 12, color: LGColors.cyan),
            ),
            if (!d.canManage)
              Text(
                'Only the business owner or an admin can answer these.',
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
            const SizedBox(height: 8),
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _teamSize,
              decoration: const InputDecoration(
                labelText: 'How big is your team?',
              ),
              items: [
                const DropdownMenuItem(value: '', child: Text('Choose…')),
                for (final t in d.teamSizes)
                  DropdownMenuItem(value: t['id'], child: Text(t['label']!)),
              ],
              onChanged: d.canManage
                  ? (v) => setState(() => _teamSize = v ?? '')
                  : null,
            ),
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _premises,
              decoration: const InputDecoration(
                labelText: 'Do customers visit you?',
              ),
              items: const [
                DropdownMenuItem(value: '', child: Text('Choose…')),
                DropdownMenuItem(
                  value: 'yes',
                  child: Text('Yes — we have premises'),
                ),
                DropdownMenuItem(
                  value: 'no',
                  child: Text('No — online or at the customer'),
                ),
              ],
              onChanged: d.canManage
                  ? (v) => setState(() => _premises = v ?? '')
                  : null,
            ),
            const SizedBox(height: 14),
            Text(
              'What should LeadGenius do for you?',
              style: LGText.inter(size: 14, weight: FontWeight.w700),
            ),
            for (final o in d.operations)
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _ops.contains(o.id),
                title: Text(o.label),
                subtitle: Text(o.available ? o.help : o.unavailableReason),
                onChanged: d.canManage && o.available
                    ? (v) => setState(
                        () => v == true ? _ops.add(o.id) : _ops.remove(o.id),
                      )
                    : null,
              ),
            if (d.canManage)
              FilledButton(
                onPressed: _busy ? null : _save,
                child: Text(_busy ? 'Saving…' : 'Save answers'),
              ),
          ],
        ],
      ),
    );
  }
}
