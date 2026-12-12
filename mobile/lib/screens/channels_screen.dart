// Communication channels (web: Administration > Communication channels, page
// id `channels`). Connect, test, rename and disconnect channels, opening hours
// and routing, and per-channel stats - the same endpoints as receptionist.html.
// Owners and admins change things; team members see the status only, exactly
// as the server allows.
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

const _days = [('mon', 'Monday'), ('tue', 'Tuesday'), ('wed', 'Wednesday'), ('thu', 'Thursday'),
  ('fri', 'Friday'), ('sat', 'Saturday'), ('sun', 'Sunday')];

const _typeLabels = {'WEBSITE': 'Website chat', 'EMAIL': 'Email', 'WHATSAPP': 'WhatsApp', 'INSTAGRAM': 'Instagram',
  'MESSENGER': 'Messenger', 'SMS': 'SMS'};

IconData _typeIcon(String t) => switch (t) {
  'WEBSITE' => Icons.language_rounded,
  'EMAIL' => Icons.email_outlined,
  'WHATSAPP' => Icons.chat_rounded,
  'INSTAGRAM' => Icons.camera_alt_outlined,
  'MESSENGER' => Icons.messenger_outline_rounded,
  'SMS' => Icons.sms_outlined,
  _ => Icons.forum_outlined,
};

String _stateLabel(String s) => switch (s) {
  'messages_verified' => 'Working',
  'connected_untested' => 'Connected, not tested yet',
  'awaiting_credentials' => 'Needs setup',
  'error' => 'Problem',
  'disconnected' => 'Disconnected',
  'live' => 'Live',
  'not_live' => 'Not live yet',
  _ => s,
};

Color _stateColor(String s) => switch (s) {
  'messages_verified' || 'live' => LGColors.green,
  'connected_untested' => LGColors.cyan,
  'error' => LGColors.danger,
  'awaiting_credentials' => LGColors.warning,
  _ => LGColors.textMuted,
};

class CommunicationChannelsScreen extends StatefulWidget {
  final int businessId;
  final String title;
  const CommunicationChannelsScreen({super.key, required this.businessId, this.title = 'Communication channels'});
  @override
  State<CommunicationChannelsScreen> createState() => _CommunicationChannelsScreenState();
}

class _CommunicationChannelsScreenState extends State<CommunicationChannelsScreen> {
  final _api = DashboardApi.instance;
  Map<String, dynamic>? _data, _settings, _stats;
  String? _error, _message;
  bool _busy = false;
  int _days30 = 30;

  String get _base => _api.bizPath(widget.businessId);
  bool get _manager => _data?['can_manage'] == true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final results = await Future.wait([
        _api.request('GET', '$_base/channels/', 'Could not load channels.'),
        _api.request('GET', '$_base/communication-settings/', 'Could not load settings.'),
      ]);
      if (!mounted) return;
      setState(() {
        _data = results[0];
        _settings = results[1];
        _error = null;
      });
      _loadStats();
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load channels.'));
    }
  }

  Future<void> _loadStats() async {
    try {
      final stats = await _api.request('GET', '$_base/communication/analytics/?days=$_days30', 'Could not load stats.');
      if (mounted) setState(() => _stats = stats);
    } catch (_) {}
  }

  Future<void> _run(Future<void> Function() action, String done) async {
    setState(() {
      _busy = true;
      _error = null;
      _message = null;
    });
    try {
      await action();
      if (mounted) setState(() => _message = done);
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'That did not work. Please try again.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: AppBar(
          title: Text(widget.title, style: LGText.orbitron(size: 16)),
          actions: const [PageHelpButton('channels')],
          bottom: const TabBar(tabs: [Tab(text: 'Channels'), Tab(text: 'Hours & settings'), Tab(text: 'Stats')]),
        ),
        body: _data == null
            ? Center(child: _error != null ? Padding(padding: const EdgeInsets.all(16), child: crmErrorText(_error)) : const CircularProgressIndicator())
            : TabBarView(children: [_channelsTab(), _settingsTab(), _statsTab()]),
      ),
    );
  }

  Widget _banner() => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
    if (_message != null) crmNote(_message!, color: LGColors.green),
    crmErrorText(_error),
  ]);

  // ── Channels ──────────────────────────────────────────────────────────

  Widget _channelsTab() {
    final channels = [for (final c in (_data!['channels'] as List? ?? const [])) (c as Map).cast<String, dynamic>()];
    final website = (_data!['website'] as Map? ?? const {}).cast<String, dynamic>();
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
        children: [
          _banner(),
          crmNote('A channel shows as working only after a real message has been received and sent on it.'),
          GuideTarget('channels.list', child: _websiteTile(website)),
          for (final c in channels) _channelTile(c),
          if (channels.isEmpty) crmNote('No other channels are connected yet. Website chat needs no connection.'),
          if (_manager) ...[
            const SizedBox(height: 12),
            FilledButton.icon(
              icon: const Icon(Icons.add_link_rounded),
              label: const Text('Connect a channel'),
              onPressed: _busy ? null : _connect,
            ),
          ] else
            crmNote('Only the business owner or an admin can connect or change channels.'),
        ],
      ),
    );
  }

  Widget _websiteTile(Map<String, dynamic> w) => Card(
    color: LGColors.surfaceAlt,
    margin: const EdgeInsets.only(top: 8),
    child: ListTile(
      leading: Icon(_typeIcon('WEBSITE'), color: LGColors.cyan),
      title: const Text('Website chat'),
      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const SizedBox(height: 4),
        crmPill(_stateLabel('${w['integration']}'), _stateColor('${w['integration']}')),
        if ('${w['status_detail'] ?? ''}'.isNotEmpty)
          Text('${w['status_detail']}', style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ]),
    ),
  );

  Widget _channelTile(Map<String, dynamic> c) {
    final state = '${c['integration']}';
    final health = (c['health'] as Map? ?? const {});
    final disabled = c['status'] == 'DISABLED';
    return Card(
      color: LGColors.surfaceAlt,
      margin: const EdgeInsets.only(top: 8),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 8, 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(_typeIcon('${c['channel_type']}'), color: LGColors.cyan),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${c['name']}', style: LGText.inter(size: 15, weight: FontWeight.w700)),
                Text('${_typeLabels[c['channel_type']] ?? c['channel_type']} · ${c['provider_label']}',
                    style: LGText.inter(size: 12, color: LGColors.textMuted)),
              ]),
            ),
            crmPill(_stateLabel(state), _stateColor(state)),
          ]),
          const SizedBox(height: 6),
          if ('${health['detail'] ?? ''}'.isNotEmpty)
            Text('${health['detail']}', style: LGText.inter(size: 12, color: LGColors.textMuted)),
          if ('${c['last_error'] ?? ''}'.isNotEmpty)
            Text('${c['last_error']}', style: LGText.inter(size: 12, color: LGColors.danger)),
          Text(
            'Last received ${c['last_inbound_at'] == null ? 'never' : crmWhen(DateTime.tryParse('${c['last_inbound_at']}')?.toLocal())}'
            ' · last sent ${c['last_outbound_at'] == null ? 'never' : crmWhen(DateTime.tryParse('${c['last_outbound_at']}')?.toLocal())}',
            style: LGText.inter(size: 12, color: LGColors.textMuted),
          ),
          if (_manager && !disabled)
            Wrap(spacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
              Row(mainAxisSize: MainAxisSize.min, children: [
                Text('AI replies', style: LGText.inter(size: 13)),
                Switch(
                  value: c['ai_enabled'] == true,
                  onChanged: _busy
                      ? null
                      : (v) => _run(() => _api.request('PATCH', '$_base/channels/${c['id']}/', 'Could not save.',
                          body: {'ai_enabled': v}), v ? 'The AI answers on this channel.' : 'The AI no longer answers here.'),
                ),
              ]),
              TextButton(
                onPressed: _busy ? null : () => _run(() => _api.request('POST', '$_base/channels/${c['id']}/test/', 'The test failed.',
                    body: const {}), 'Connection checked.'),
                child: const Text('Test'),
              ),
              TextButton(onPressed: _busy ? null : () => _edit(c), child: const Text('Edit')),
              TextButton(
                style: TextButton.styleFrom(foregroundColor: LGColors.danger),
                onPressed: _busy ? null : () => _disconnect(c),
                child: const Text('Disconnect'),
              ),
            ]),
        ]),
      ),
    );
  }

  Future<void> _disconnect(Map<String, dynamic> c) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Disconnect ${c['name']}?'),
        content: const Text('Messages on this channel stop reaching LeadGenius. Past conversations are kept.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Disconnect')),
        ],
      ),
    );
    if (ok == true) {
      await _run(() => _api.request('DELETE', '$_base/channels/${c['id']}/', 'Could not disconnect.'), 'Disconnected.');
    }
  }

  Future<void> _connect() async {
    final providers = [for (final p in (_data!['providers'] as List? ?? const [])) (p as Map).cast<String, dynamic>()];
    if (providers.isEmpty) {
      setState(() => _error = 'No channel providers are available on this server.');
      return;
    }
    final provider = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      backgroundColor: LGColors.surface,
      builder: (ctx) => SafeArea(
        child: ListView(shrinkWrap: true, children: [
          Padding(padding: const EdgeInsets.all(16), child: Text('Connect a channel', style: LGText.orbitron(size: 16))),
          for (final p in providers)
            ListTile(
              leading: Icon(_typeIcon('${p['channel_type']}'), color: LGColors.cyan),
              title: Text('${p['label']}'),
              subtitle: Text(_typeLabels[p['channel_type']] ?? '${p['channel_type']}'),
              onTap: () => Navigator.pop(ctx, p),
            ),
        ]),
      ),
    );
    if (provider == null || !mounted) return;
    final result = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => _ChannelFormScreen(businessId: widget.businessId, provider: provider),
    ));
    if (result == true) {
      setState(() => _message = 'Channel connected. It shows as working once a real message goes both ways.');
      _load();
    }
  }

  Future<void> _edit(Map<String, dynamic> c) async {
    final providers = [for (final p in (_data!['providers'] as List? ?? const [])) (p as Map).cast<String, dynamic>()];
    final provider = providers.firstWhere((p) => p['provider'] == c['provider'], orElse: () => const {});
    final result = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => _ChannelFormScreen(businessId: widget.businessId, provider: provider, channel: c),
    ));
    if (result == true) {
      setState(() => _message = 'Saved.');
      _load();
    }
  }

  // ── Hours & settings ─────────────────────────────────────────────────

  Widget _settingsTab() => _SettingsForm(
    key: ValueKey(_settings?['updated_at']),
    settings: _settings ?? const {},
    canManage: _manager,
    onSave: (body) => _run(() => _api.request('PUT', '$_base/communication-settings/', 'Could not save.', body: body), 'Saved.'),
    busy: _busy,
    banner: _banner(),
  );

  // ── Stats ─────────────────────────────────────────────────────────────

  Widget _statsTab() {
    final s = _stats;
    String dur(Map? m) {
      final secs = m?['median_seconds'];
      if (secs == null) return '–';
      final n = (secs as num).round();
      if (n < 60) return '${n}s';
      if (n < 3600) return '${(n / 60).round()} min';
      return '${(n / 3600).toStringAsFixed(1)} h';
    }

    final byChannel = (s?['conversations']?['by_channel'] as Map? ?? const {});
    final incoming = (s?['messages']?['incoming'] as Map? ?? const {});
    final outgoing = (s?['messages']?['outgoing'] as Map? ?? const {});
    return RefreshIndicator(
      onRefresh: _loadStats,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
        children: [
          SegmentedButton<int>(
            segments: const [ButtonSegment(value: 7, label: Text('7 days')), ButtonSegment(value: 30, label: Text('30 days')),
              ButtonSegment(value: 90, label: Text('90 days'))],
            selected: {_days30},
            onSelectionChanged: (v) {
              setState(() => _days30 = v.first);
              _loadStats();
            },
          ),
          const SizedBox(height: 12),
          if (s == null)
            const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()))
          else ...[
            Wrap(spacing: 10, runSpacing: 10, children: [
              _stat('Conversations', '${s['conversations']?['total'] ?? 0}'),
              _stat('Waiting for a reply', '${s['unanswered_now'] ?? 0}'),
              _stat('First reply (median)', dur(s['first_response']?['any'] as Map?)),
              _stat('Team first reply', dur(s['first_response']?['team'] as Map?)),
              _stat('Handed to a person', '${s['human_handoffs'] ?? 0}'),
              _stat('Answered with AI', '${s['ai_assisted_conversations'] ?? 0}'),
            ]),
            const SizedBox(height: 12),
            CrmSection(title: 'By channel', subtitle: '${s['period']?['label'] ?? ''}', children: [
              if (byChannel.isEmpty) crmNote('No conversations in this period.'),
              for (final e in byChannel.entries)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(_typeIcon('${e.key}'), color: LGColors.cyan),
                  title: Text(_typeLabels[e.key] ?? '${e.key}'),
                  subtitle: Text('${e.value} conversations · ${incoming[e.key] ?? 0} in · '
                      '${(outgoing[e.key] as Map?)?['ai'] ?? 0} AI replies · ${(outgoing[e.key] as Map?)?['team'] ?? 0} team replies'),
                ),
            ]),
            for (final d in (s['delivery'] as List? ?? const []).cast<Map>())
              crmNote('${_typeLabels[d['channel_type']] ?? d['channel_type']}: ${d['provider_confirmed']} delivered, '
                  '${d['failed']} failed, ${d['accepted_not_confirmed']} sent without confirmation.'),
          ],
        ],
      ),
    );
  }

  Widget _stat(String label, String value) => Container(
    width: 160,
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(color: LGColors.surfaceAlt, borderRadius: BorderRadius.circular(14),
        border: Border.all(color: LGColors.border)),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(value, style: LGText.orbitron(size: 18, color: LGColors.cyan)),
      const SizedBox(height: 4),
      Text(label, style: LGText.inter(size: 12, color: LGColors.textMuted)),
    ]),
  );
}

class _SettingsForm extends StatefulWidget {
  final Map<String, dynamic> settings;
  final bool canManage, busy;
  final Future<void> Function(Map<String, Object?>) onSave;
  final Widget banner;
  const _SettingsForm({super.key, required this.settings, required this.canManage, required this.onSave,
    required this.busy, required this.banner});
  @override
  State<_SettingsForm> createState() => _SettingsFormState();
}

class _SettingsFormState extends State<_SettingsForm> {
  late Map<String, List<List<String>>> _hours;
  late bool _alwaysOpen, _aiOutside, _continue, _notify;
  late final TextEditingController _afterHours;

  @override
  void initState() {
    super.initState();
    final raw = (widget.settings['business_hours'] as Map? ?? const {});
    _hours = {
      for (final d in _days)
        d.$1: [for (final r in (raw[d.$1] as List? ?? const [])) [for (final x in (r as List)) '$x']],
    };
    _alwaysOpen = raw.isEmpty;
    _aiOutside = widget.settings['ai_outside_hours'] != false;
    _continue = widget.settings['continue_across_channels'] != false;
    _notify = widget.settings['notify_new_conversations'] != false;
    _afterHours = TextEditingController(text: '${widget.settings['after_hours_message'] ?? ''}');
  }

  @override
  void dispose() {
    _afterHours.dispose();
    super.dispose();
  }

  Future<String?> _pick(String current) async {
    final parts = current.split(':');
    final t = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: int.tryParse(parts.first) ?? 9, minute: int.tryParse(parts.length > 1 ? parts[1] : '0') ?? 0),
    );
    if (t == null) return null;
    return '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final edit = widget.canManage;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
      children: [
        widget.banner,
        CrmSection(title: 'Opening hours', subtitle: 'When your team answers. Outside these hours the after-hours message is used.', children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Always open'),
            value: _alwaysOpen,
            onChanged: edit ? (v) => setState(() {
              _alwaysOpen = v;
              if (!v && _hours.values.every((r) => r.isEmpty)) {
                for (final d in _days.take(5)) {
                  _hours[d.$1] = [['09:00', '17:00']];
                }
              }
            }) : null,
          ),
          if (!_alwaysOpen)
            for (final d in _days)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(children: [
                  SizedBox(width: 92, child: Text(d.$2, style: LGText.inter(size: 13))),
                  Expanded(
                    child: _hours[d.$1]!.isEmpty
                        ? Text('Closed', style: LGText.inter(size: 13, color: LGColors.danger))
                        : Wrap(spacing: 6, children: [
                            for (final (i, r) in _hours[d.$1]!.indexed)
                              ActionChip(
                                label: Text('${r[0]}–${r[1]}'),
                                onPressed: !edit ? null : () async {
                                  final open = await _pick(r[0]);
                                  if (open == null || !mounted) return;
                                  final close = await _pick(r[1]);
                                  if (close == null) return;
                                  setState(() => _hours[d.$1]![i] = [open, close]);
                                },
                              ),
                          ]),
                  ),
                  if (edit)
                    IconButton(
                      tooltip: _hours[d.$1]!.isEmpty ? 'Open this day' : 'Closed this day',
                      icon: Icon(_hours[d.$1]!.isEmpty ? Icons.add_circle_outline : Icons.remove_circle_outline, size: 20),
                      onPressed: () => setState(() => _hours[d.$1] = _hours[d.$1]!.isEmpty ? [['09:00', '17:00']] : []),
                    ),
                ]),
              ),
        ]),
        CrmSection(title: 'Outside opening hours', children: [
          TextField(
            controller: _afterHours,
            enabled: edit,
            maxLength: 500,
            minLines: 2,
            maxLines: 4,
            decoration: const InputDecoration(labelText: 'After-hours message'),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('AI keeps answering outside opening hours'),
            value: _aiOutside,
            onChanged: edit ? (v) => setState(() => _aiOutside = v) : null,
          ),
        ]),
        CrmSection(title: 'Conversations', children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('One conversation across channels'),
            subtitle: const Text('A customer who writes on another channel continues the same conversation.'),
            value: _continue,
            onChanged: edit ? (v) => setState(() => _continue = v) : null,
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Notify the team about new conversations'),
            value: _notify,
            onChanged: edit ? (v) => setState(() => _notify = v) : null,
          ),
        ]),
        if (edit)
          FilledButton(
            onPressed: widget.busy
                ? null
                : () => widget.onSave({
                      'business_hours': _alwaysOpen ? {} : {for (final e in _hours.entries) if (e.value.isNotEmpty) e.key: e.value},
                      'after_hours_message': _afterHours.text.trim(),
                      'ai_outside_hours': _aiOutside,
                      'continue_across_channels': _continue,
                      'notify_new_conversations': _notify,
                    }),
            child: const Text('Save changes'),
          )
        else
          crmNote('Only the business owner or an admin can change these settings.'),
      ],
    );
  }
}

/// Connects a new channel (provider given) or edits one (channel given), with
/// the provider's own fields. Secrets are write-only: stored keys are never
/// sent back, so leaving a secret empty keeps the saved one.
class _ChannelFormScreen extends StatefulWidget {
  final int businessId;
  final Map<String, dynamic> provider;
  final Map<String, dynamic>? channel;
  const _ChannelFormScreen({required this.businessId, required this.provider, this.channel});
  @override
  State<_ChannelFormScreen> createState() => _ChannelFormScreenState();
}

class _ChannelFormScreenState extends State<_ChannelFormScreen> {
  final _config = <String, TextEditingController>{};
  final _secrets = <String, TextEditingController>{};
  late final TextEditingController _name;
  Map<String, String> _fieldErrors = {};
  String? _error;
  bool _busy = false;

  List<Map<String, dynamic>> _fields(String key) =>
      [for (final f in (widget.provider[key] as List? ?? const [])) (f as Map).cast<String, dynamic>()];

  @override
  void initState() {
    super.initState();
    final config = (widget.channel?['config'] as Map? ?? const {});
    for (final f in _fields('config_fields')) {
      _config[f['name'] as String] = TextEditingController(text: '${config[f['name']] ?? ''}');
    }
    for (final f in _fields('secret_fields')) {
      _secrets[f['name'] as String] = TextEditingController();
    }
    _name = TextEditingController(text: '${widget.channel?['name'] ?? ''}');
  }

  @override
  void dispose() {
    for (final c in [..._config.values, ..._secrets.values, _name]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _fieldErrors = {};
    });
    final config = {for (final e in _config.entries) e.key: e.value.text.trim()};
    final secrets = {for (final e in _secrets.entries) if (e.value.text.trim().isNotEmpty) e.key: e.value.text.trim()};
    final api = DashboardApi.instance;
    try {
      if (widget.channel == null) {
        await api.request('POST', '${api.bizPath(widget.businessId)}/channels/', 'Could not connect this channel.',
            body: {'provider': widget.provider['provider'], 'config': config, 'secrets': secrets});
      } else {
        await api.request('PATCH', '${api.bizPath(widget.businessId)}/channels/${widget.channel!['id']}/', 'Could not save.',
            body: {'name': _name.text.trim(), 'config': config, if (secrets.isNotEmpty) 'secrets': secrets});
      }
      if (mounted) Navigator.pop(context, true);
    } on FieldErrors catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _fieldErrors = e.fields;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not save this channel.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _input(Map<String, dynamic> f, TextEditingController c, {bool secret = false}) {
    final name = f['name'] as String;
    final stored = (widget.channel?['secrets_stored'] as List? ?? const []).contains(name);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: TextField(
        controller: c,
        obscureText: secret,
        decoration: InputDecoration(
          labelText: '${f['label']}${f['required'] == true ? '' : ' (optional)'}',
          helperText: secret && stored ? 'Saved. Leave empty to keep it.' : ('${f['help'] ?? ''}'.isEmpty ? null : '${f['help']}'),
          helperMaxLines: 3,
          errorText: _fieldErrors[name],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final editing = widget.channel != null;
    final requirements = (widget.provider['requirements'] as List? ?? const []);
    return Scaffold(
      appBar: AppBar(title: Text(editing ? 'Edit ${widget.channel!['name']}' : 'Connect ${widget.provider['label'] ?? ''}',
          style: LGText.orbitron(size: 15))),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
        children: [
          if (requirements.isNotEmpty)
            CrmSection(title: 'You will need', children: [for (final r in requirements) crmNote('• $r')]),
          if (editing) _input({'name': 'name', 'label': 'Name', 'required': true}, _name),
          for (final f in _fields('config_fields')) _input(f, _config[f['name']]!),
          for (final f in _fields('secret_fields')) _input(f, _secrets[f['name']]!, secret: true),
          crmNote('Keys are stored encrypted and never shown again.'),
          crmErrorText(_error),
          FilledButton(onPressed: _busy ? null : _save, child: Text(editing ? 'Save' : 'Connect')),
        ],
      ),
    );
  }
}
