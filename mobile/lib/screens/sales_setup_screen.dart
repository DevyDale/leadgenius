// Sales > Set up (web: Sales page, "Set up" tab; owners and admins only).
// Pipelines and their stages, lost reasons and sales settings, through the
// same crm/ endpoints as receptionist.html. The server checks every rule
// (stage names, categories, at least one active reason, plan limits).
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';

class SalesSetupScreen extends StatefulWidget {
  final int businessId;
  const SalesSetupScreen({super.key, required this.businessId});
  @override
  State<SalesSetupScreen> createState() => _SalesSetupScreenState();
}

class _SalesSetupScreenState extends State<SalesSetupScreen> {
  final _api = DashboardApi.instance;
  Map<String, dynamic>? _o;
  String? _error, _message;
  bool _busy = false;

  String get _base => '${_api.bizPath(widget.businessId)}/crm';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final o = await _api.request('GET', '$_base/overview/', 'Could not load sales setup.');
      if (mounted) setState(() => _o = o);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load sales setup.'));
    }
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

  List<Map<String, dynamic>> _list(String key, [Map? from]) =>
      [for (final x in ((from ?? _o)?[key] as List? ?? const [])) (x as Map).cast<String, dynamic>()];

  Future<String?> _ask(String title, {String initial = '', String label = 'Name'}) async {
    final c = TextEditingController(text: initial);
    final result = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(controller: c, autofocus: true, decoration: InputDecoration(labelText: label)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, c.text.trim()), child: const Text('Save')),
        ],
      ),
    );
    c.dispose();
    return (result == null || result.isEmpty) ? null : result;
  }

  Future<void> _newPipeline() async {
    final templates = _list('templates');
    String template = templates.isEmpty ? 'general' : '${templates.first['id']}';
    final name = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, update) => AlertDialog(
          title: const Text('New pipeline'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: name, autofocus: true, decoration: const InputDecoration(labelText: 'Name')),
            const SizedBox(height: 10),
            DropdownButtonFormField<String>(
              initialValue: template,
              decoration: const InputDecoration(labelText: 'Start from'),
              items: [for (final t in templates) DropdownMenuItem(value: '${t['id']}', child: Text('${t['label']}'))],
              onChanged: (v) => update(() => template = v ?? template),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
          ],
        ),
      ),
    );
    final text = name.text.trim();
    name.dispose();
    if (ok == true && text.isNotEmpty) {
      await _run(() => _api.request('POST', '$_base/pipelines/', 'Could not create the pipeline.',
          body: {'name': text, 'template': template}), 'Pipeline created.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final o = _o;
    return Scaffold(
      appBar: AppBar(title: Text('Sales setup', style: LGText.orbitron(size: 16))),
      body: o == null
          ? Center(child: _error != null ? crmErrorText(_error) : const CircularProgressIndicator())
          : o['can_manage'] != true
              ? Padding(padding: const EdgeInsets.all(20), child: crmNote('Only the business owner or an admin can set up sales.'))
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
                    children: [
                      if (_message != null) crmNote(_message!, color: LGColors.green),
                      crmErrorText(_error),
                      _pipelines(o),
                      _LostReasons(
                        key: ValueKey(o['lost_reasons'].toString()),
                        reasons: _list('lost_reasons'),
                        busy: _busy,
                        onSave: (rows) => _run(() => _api.request('PUT', '$_base/lost-reasons/', 'Could not save the reasons.',
                            body: {'reasons': rows}), 'Lost reasons saved.'),
                      ),
                      _CrmSettingsForm(
                        key: ValueKey(o['settings'].toString()),
                        settings: (o['settings'] as Map? ?? const {}).cast<String, dynamic>(),
                        followUps: (o['capabilities'] as Map?)?['follow_ups'] == true,
                        busy: _busy,
                        onSave: (body) => _run(() => _api.request('PATCH', '$_base/settings/', 'Could not save.', body: body),
                            'Sales settings saved.'),
                      ),
                    ],
                  ),
                ),
    );
  }

  Widget _pipelines(Map<String, dynamic> o) {
    final pipelines = _list('pipelines');
    final multiple = (o['capabilities'] as Map?)?['multiple_pipelines'] == true;
    final hasActive = pipelines.any((p) => p['status'] == 'ACTIVE');
    return CrmSection(
      title: 'Pipelines',
      subtitle: 'The stages a deal moves through. Stages with open deals are switched off rather than deleted.',
      children: [
        for (final p in pipelines)
          Card(
            color: LGColors.surface,
            margin: const EdgeInsets.only(bottom: 8),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 4, 6),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text('${p['name']}', style: LGText.inter(size: 15, weight: FontWeight.w700))),
                  if (p['is_default'] == true) crmPill('Default', LGColors.cyan),
                  if (p['status'] != 'ACTIVE') crmPill('Archived', LGColors.textMuted),
                ]),
                Text(
                  [for (final s in _list('stages', p)) if (s['is_active'] != false) '${s['name']}'].join(' → '),
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
                Wrap(spacing: 2, children: [
                  TextButton(
                    onPressed: _busy ? null : () async {
                      final changed = await Navigator.of(context).push<bool>(MaterialPageRoute(
                        builder: (_) => _StagesEditor(businessId: widget.businessId, pipeline: p),
                      ));
                      if (changed == true) {
                        setState(() => _message = 'Stages saved.');
                        _load();
                      }
                    },
                    child: const Text('Edit stages'),
                  ),
                  TextButton(
                    onPressed: _busy ? null : () async {
                      final name = await _ask('Rename pipeline', initial: '${p['name']}');
                      if (name != null) {
                        await _run(() => _api.request('PATCH', '$_base/pipelines/${p['id']}/', 'Could not rename.',
                            body: {'name': name}), 'Renamed.');
                      }
                    },
                    child: const Text('Rename'),
                  ),
                  if (p['is_default'] != true && p['status'] == 'ACTIVE')
                    TextButton(
                      onPressed: _busy ? null : () => _run(() => _api.request('PATCH', '$_base/pipelines/${p['id']}/',
                          'Could not change the default.', body: {'is_default': true}), 'Default pipeline changed.'),
                      child: const Text('Make default'),
                    ),
                  if (p['is_default'] != true)
                    TextButton(
                      onPressed: _busy ? null : () => _run(() => _api.request('PATCH', '$_base/pipelines/${p['id']}/',
                          'Could not change it.', body: {'status': p['status'] == 'ACTIVE' ? 'ARCHIVED' : 'ACTIVE'}),
                          p['status'] == 'ACTIVE' ? 'Pipeline archived.' : 'Pipeline restored.'),
                      child: Text(p['status'] == 'ACTIVE' ? 'Archive' : 'Restore'),
                    ),
                ]),
              ]),
            ),
          ),
        if (!hasActive || multiple)
          OutlinedButton.icon(
            icon: const Icon(Icons.add_rounded, size: 18),
            label: const Text('New pipeline'),
            onPressed: _busy ? null : _newPipeline,
          )
        else
          crmNote('More than one pipeline needs a plan that includes multiple pipelines.'),
      ],
    );
  }
}

class _StagesEditor extends StatefulWidget {
  final int businessId;
  final Map<String, dynamic> pipeline;
  const _StagesEditor({required this.businessId, required this.pipeline});
  @override
  State<_StagesEditor> createState() => _StagesEditorState();
}

class _StagesEditorState extends State<_StagesEditor> {
  late List<Map<String, dynamic>> _stages;
  final _names = <TextEditingController>[];
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _stages = [for (final s in (widget.pipeline['stages'] as List? ?? const [])) Map<String, dynamic>.from(s as Map)];
    for (final s in _stages) {
      _names.add(TextEditingController(text: '${s['name']}'));
    }
  }

  @override
  void dispose() {
    for (final c in _names) {
      c.dispose();
    }
    super.dispose();
  }

  void _add() => setState(() {
    final firstClosed = _stages.indexWhere((s) => s['category'] != 'OPEN');
    final at = firstClosed < 0 ? _stages.length : firstClosed;
    _stages.insert(at, {'name': '', 'category': 'OPEN', 'probability': 50, 'is_active': true});
    _names.insert(at, TextEditingController());
  });

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    final rows = [
      for (final (i, s) in _stages.indexed)
        {
          if (s['id'] != null) 'id': s['id'],
          'name': _names[i].text.trim(),
          'category': s['category'],
          if (s['probability'] != null) 'probability': s['probability'],
          if ('${s['color'] ?? ''}'.isNotEmpty) 'color': s['color'],
          'description': s['description'] ?? '',
          'is_active': s['is_active'] != false,
        },
    ];
    final api = DashboardApi.instance;
    try {
      await api.request('PUT', '${api.bizPath(widget.businessId)}/crm/pipelines/${widget.pipeline['id']}/stages/',
          'Could not save the stages.', body: {'stages': rows});
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not save the stages.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text('Stages · ${widget.pipeline['name']}', style: LGText.orbitron(size: 15))),
    body: ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 40),
      children: [
        crmNote('Drag to reorder. Won and lost stages close a deal. Probability is how likely a deal at that stage is to be won.'),
        ReorderableListView(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          buildDefaultDragHandles: true,
          onReorder: (from, to) => setState(() {
            if (to > from) to -= 1;
            _stages.insert(to, _stages.removeAt(from));
            _names.insert(to, _names.removeAt(from));
          }),
          children: [
            for (final (i, s) in _stages.indexed)
              Card(
                key: ObjectKey(s),
                color: LGColors.surfaceAlt,
                margin: const EdgeInsets.only(bottom: 8),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 8, 40, 8),
                  child: Column(children: [
                    TextField(controller: _names[i], decoration: const InputDecoration(labelText: 'Stage name', isDense: true)),
                    Row(children: [
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          initialValue: '${s['category']}',
                          isDense: true,
                          items: const [
                            DropdownMenuItem(value: 'OPEN', child: Text('Open')),
                            DropdownMenuItem(value: 'WON', child: Text('Won')),
                            DropdownMenuItem(value: 'LOST', child: Text('Lost')),
                          ],
                          onChanged: (v) => setState(() => s['category'] = v ?? 'OPEN'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      if (s['category'] == 'OPEN')
                        SizedBox(
                          width: 90,
                          child: TextFormField(
                            initialValue: '${s['probability'] ?? ''}',
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(labelText: '% likely', isDense: true),
                            onChanged: (v) => s['probability'] = int.tryParse(v),
                          ),
                        ),
                      Switch(value: s['is_active'] != false, onChanged: (v) => setState(() => s['is_active'] = v)),
                    ]),
                    if ((s['open_deals'] as int? ?? 0) > 0)
                      Align(
                        alignment: Alignment.centerLeft,
                        child: crmNote('${s['open_deals']} open deals here'),
                      )
                    else if (s['id'] == null)
                      Align(
                        alignment: Alignment.centerRight,
                        child: TextButton(
                          onPressed: () => setState(() {
                            _stages.removeAt(i);
                            _names.removeAt(i).dispose();
                          }),
                          child: const Text('Remove'),
                        ),
                      ),
                  ]),
                ),
              ),
          ],
        ),
        OutlinedButton.icon(onPressed: _add, icon: const Icon(Icons.add_rounded, size: 18), label: const Text('Add a stage')),
        crmErrorText(_error),
        const SizedBox(height: 8),
        FilledButton(onPressed: _busy ? null : _save, child: const Text('Save stages')),
      ],
    ),
  );
}

class _LostReasons extends StatefulWidget {
  final List<Map<String, dynamic>> reasons;
  final bool busy;
  final Future<void> Function(List<Map<String, Object?>>) onSave;
  const _LostReasons({super.key, required this.reasons, required this.busy, required this.onSave});
  @override
  State<_LostReasons> createState() => _LostReasonsState();
}

class _LostReasonsState extends State<_LostReasons> {
  late final List<Map<String, dynamic>> _rows = [for (final r in widget.reasons) Map<String, dynamic>.from(r)];
  late final List<TextEditingController> _labels = [for (final r in _rows) TextEditingController(text: '${r['label']}')];

  @override
  void dispose() {
    for (final c in _labels) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CrmSection(
    title: 'Lost reasons',
    subtitle: 'Shown when someone marks a deal lost. Reasons that need a note ask for one.',
    children: [
      for (final (i, r) in _rows.indexed)
        Padding(
          padding: const EdgeInsets.only(bottom: 6),
          child: Row(children: [
            Expanded(child: TextField(controller: _labels[i], decoration: const InputDecoration(isDense: true))),
            Tooltip(
              message: 'Needs a note',
              child: Checkbox(value: r['requires_note'] == true, onChanged: (v) => setState(() => r['requires_note'] = v == true)),
            ),
            Tooltip(
              message: 'In use',
              child: Switch(value: r['is_active'] != false, onChanged: (v) => setState(() => r['is_active'] = v)),
            ),
          ]),
        ),
      Row(children: [
        TextButton.icon(
          icon: const Icon(Icons.add_rounded, size: 18),
          label: const Text('Add a reason'),
          onPressed: () => setState(() {
            _rows.add({'label': '', 'is_active': true, 'requires_note': false});
            _labels.add(TextEditingController());
          }),
        ),
        const Spacer(),
        FilledButton(
          onPressed: widget.busy
              ? null
              : () => widget.onSave([
                    for (final (i, r) in _rows.indexed)
                      if (_labels[i].text.trim().isNotEmpty || r['id'] != null)
                        {
                          if (r['id'] != null) 'id': r['id'],
                          'label': _labels[i].text.trim(),
                          'is_active': r['is_active'] != false,
                          'requires_note': r['requires_note'] == true,
                        },
                  ]),
          child: const Text('Save reasons'),
        ),
      ]),
    ],
  );
}

class _CrmSettingsForm extends StatefulWidget {
  final Map<String, dynamic> settings;
  final bool followUps, busy;
  final Future<void> Function(Map<String, Object?>) onSave;
  const _CrmSettingsForm({super.key, required this.settings, required this.followUps, required this.busy, required this.onSave});
  @override
  State<_CrmSettingsForm> createState() => _CrmSettingsFormState();
}

class _CrmSettingsFormState extends State<_CrmSettingsForm> {
  late bool _overdue = widget.settings['overdue_alerts'] == true;
  late bool _summary = widget.settings['daily_summary'] == true;
  late int _hour = widget.settings['daily_summary_hour'] as int? ?? 8;
  late final _currency = TextEditingController(text: '${widget.settings['currency'] ?? ''}');
  late final _escalate = TextEditingController(text: '${widget.settings['escalate_after_hours'] ?? ''}');

  @override
  void dispose() {
    _currency.dispose();
    _escalate.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CrmSection(
    title: 'Sales settings',
    children: [
      TextField(
        controller: _currency,
        maxLength: 3,
        textCapitalization: TextCapitalization.characters,
        decoration: const InputDecoration(labelText: 'Default currency (e.g. UGX)'),
      ),
      if (widget.followUps) ...[
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Alert when a follow-up is overdue'),
          value: _overdue,
          onChanged: (v) => setState(() => _overdue = v),
        ),
        TextField(
          controller: _escalate,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: 'Tell a manager after (hours overdue, empty for never)'),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Daily summary'),
          value: _summary,
          onChanged: (v) => setState(() => _summary = v),
        ),
        if (_summary)
          DropdownButtonFormField<int>(
            initialValue: _hour,
            decoration: const InputDecoration(labelText: 'Send it at'),
            items: [for (var h = 0; h < 24; h++) DropdownMenuItem(value: h, child: Text('${h.toString().padLeft(2, '0')}:00'))],
            onChanged: (v) => setState(() => _hour = v ?? _hour),
          ),
      ],
      const SizedBox(height: 10),
      FilledButton(
        onPressed: widget.busy
            ? null
            : () => widget.onSave({
                  'currency': _currency.text.trim().toUpperCase(),
                  if (widget.followUps) ...{
                    'overdue_alerts': _overdue,
                    'escalate_after_hours': _escalate.text.trim(),
                    'daily_summary': _summary,
                    'daily_summary_hour': _hour,
                  },
                }),
        child: const Text('Save settings'),
      ),
    ],
  );
}
