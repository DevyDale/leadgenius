// Business setup (Milestone 5): the mobile equivalent of the web dashboard's
// "Business setup" page. Same endpoint (GET/PUT businesses/{id}/industry/).
// The form is generated from the industry template the server sends, and
// every answer is validated on the server, which also writes the verified
// knowledge entries the receptionist answers from.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import 'ai_actions_screen.dart';
import 'knowledge_centre.dart' show KnowledgeEntryFormScreen;
import '../widgets/page_help.dart';
import '../services/guide.dart';

String _errorText(Object e, String fallback) => e is ApiException ? e.message : fallback;

const _days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const _dayNames = {
  'mon': 'Monday', 'tue': 'Tuesday', 'wed': 'Wednesday', 'thu': 'Thursday',
  'fri': 'Friday', 'sat': 'Saturday', 'sun': 'Sunday',
};

TimeOfDay? _parseTime(Object? v) {
  final m = RegExp(r'^(\d{1,2}):(\d{2})$').firstMatch('${v ?? ''}');
  return m == null ? null : TimeOfDay(hour: int.parse(m[1]!), minute: int.parse(m[2]!));
}

String _hhmm(TimeOfDay t) => '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

Color moduleStatusColor(String status) => switch (status) {
  'available' => LGColors.green,
  'partial' => LGColors.cyan,
  'request_only' => LGColors.warning,
  _ => LGColors.textMuted,
};

class BusinessSetupScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  const BusinessSetupScreen({super.key, required this.businessId, required this.businessName});

  @override
  State<BusinessSetupScreen> createState() => _BusinessSetupScreenState();
}

class _BusinessSetupScreenState extends State<BusinessSetupScreen> {
  final _api = DashboardApi.instance;
  BusinessSetup? _setup;
  String? _error;
  bool _busy = false;
  Map<String, String> _fieldErrors = const {};
  // Profile answers being edited.
  final Map<String, TextEditingController> _text = {};
  final Map<String, bool?> _bools = {};
  final Map<String, Set<String>> _multi = {};
  final Map<String, String> _choice = {};
  // Hours and location.
  final Map<String, String> _dayState = {};
  final Map<String, TimeOfDay> _opens = {};
  final Map<String, TimeOfDay> _closes = {};
  final Map<String, TextEditingController> _location = {
    for (final k in ['address', 'city', 'map_url', 'directions']) k: TextEditingController(),
  };

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final c in [..._text.values, ..._location.values]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final setup = await _api.businessSetup(widget.businessId);
      if (!mounted) return;
      setState(() => _apply(setup));
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not load your business setup.'));
    }
  }

  void _apply(BusinessSetup setup) {
    _setup = setup;
    _error = null;
    for (final f in setup.profileFields) {
      final v = setup.profile[f.id];
      switch (f.type) {
        case 'bool':
          _bools[f.id] = v is bool ? v : null;
        case 'multichoice':
          _multi[f.id] = {...((v as List?) ?? const []).map((e) => '$e')};
        case 'choice':
          _choice[f.id] = v is String ? v : '';
        default:
          (_text[f.id] ??= TextEditingController()).text = v == null ? '' : '$v';
      }
    }
    final hours = setup.hours ?? const {};
    for (final day in _days) {
      final periods = hours[day] as List?;
      _dayState[day] = periods == null ? 'unset' : (periods.isEmpty ? 'closed' : 'open');
      final first = periods != null && periods.isNotEmpty ? (periods.first as Map) : const {};
      _opens[day] = _parseTime(first['open']) ?? const TimeOfDay(hour: 9, minute: 0);
      _closes[day] = _parseTime(first['close']) ?? const TimeOfDay(hour: 17, minute: 0);
    }
    for (final e in _location.entries) {
      e.value.text = '${setup.location?[e.key] ?? ''}';
    }
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  /// The body for PUT industry/, built only from fields the template defines.
  Map<String, dynamic> payload() {
    final setup = _setup!;
    final profile = <String, dynamic>{};
    for (final f in setup.profileFields) {
      switch (f.type) {
        case 'bool':
          if (_bools[f.id] != null) profile[f.id] = _bools[f.id];
        case 'multichoice':
          final chosen = f.choices.map((c) => c.$1).where((v) => _multi[f.id]?.contains(v) ?? false).toList();
          if (chosen.isNotEmpty) profile[f.id] = chosen;
        case 'choice':
          if ((_choice[f.id] ?? '').isNotEmpty) profile[f.id] = _choice[f.id];
        case 'int':
          final text = _text[f.id]?.text.trim() ?? '';
          if (text.isNotEmpty) profile[f.id] = int.tryParse(text) ?? text; // the server explains a bad number
        default:
          final text = _text[f.id]?.text.trim() ?? '';
          if (text.isNotEmpty) profile[f.id] = text;
      }
    }
    final body = <String, dynamic>{'industry': setup.industry, 'profile': profile};
    final days = <String, dynamic>{};
    for (final day in _days) {
      if (_dayState[day] == 'closed') days[day] = [];
      if (_dayState[day] == 'open') days[day] = [{'open': _hhmm(_opens[day]!), 'close': _hhmm(_closes[day]!)}];
    }
    if (days.isNotEmpty) body['hours'] = days;
    final location = {
      for (final e in _location.entries)
        if (e.value.text.trim().isNotEmpty) e.key: e.value.text.trim(),
    };
    if (location.isNotEmpty) body['location'] = location;
    return body;
  }

  Future<void> _put(Map<String, dynamic> body, String message) async {
    setState(() {
      _busy = true;
      _fieldErrors = const {};
    });
    try {
      final setup = await _api.saveBusinessSetup(widget.businessId, body);
      if (!mounted) return;
      setState(() => _apply(setup));
      _toast(setup.indexing == 'not_queued'
          ? 'Saved, but the new details still need processing. Open the Knowledge Centre and re-index.'
          : message);
    } on FieldErrors catch (e) {
      if (mounted) setState(() => _fieldErrors = e.fields);
      _toast(e.message);
    } catch (e) {
      _toast(_errorText(e, 'Could not save.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _switchIndustry(String id) async {
    final setup = _setup!;
    final name = setup.templates.where((t) => t.$1 == id).map((t) => t.$2).firstOrNull ?? id;
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Set up as “$name”?'),
        content: const Text('Answers that don’t apply to this type of business will be removed from the profile.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Switch')),
        ],
      ),
    );
    if (ok == true) await _put({'industry': id}, 'Now set up as $name.');
  }

  Future<void> _pickTime(String day, bool opening) async {
    final picked = await showTimePicker(context: context, initialTime: (opening ? _opens : _closes)[day]!);
    if (picked != null) setState(() => (opening ? _opens : _closes)[day] = picked);
  }

  Future<void> _addKnowledge(KnowledgeCategoryStatus c) async {
    final kind = knowledgeEntryKinds.containsKey(c.kind) ? c.kind : null;
    final saved = await Navigator.of(context).push<bool>(MaterialPageRoute(
      builder: (_) => KnowledgeEntryFormScreen(
        businessId: widget.businessId,
        canVerify: _setup?.canManage ?? false,
        initialKind: kind,
        initialTitle: c.suggestedTitle.isEmpty ? null : c.suggestedTitle,
      ),
    ));
    if (saved == true) await _load();
  }

  @override
  Widget build(BuildContext context) {
    final setup = _setup;
    return Scaffold(
      appBar: AppBar(title: const Text('Business profile'), actions: const [PageHelpButton('business_profile')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: GuideTarget('setup.overview', child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            if (_error != null && setup == null)
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(_error!, style: LGText.inter(size: 13)),
                    TextButton(onPressed: _load, child: const Text('Try again')),
                  ],
                ),
              )
            else if (setup == null)
              const _Card(child: Text('Loading your business setup…'))
            else ...[
              _overviewCard(setup),
              const SizedBox(height: 14),
              _profileCard(setup),
              const SizedBox(height: 14),
              _knowledgeCard(setup),
              const SizedBox(height: 14),
              _modulesCard(setup),
            ],
          ],
        )),
      ),
    );
  }

  Widget _overviewCard(BusinessSetup setup) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('${widget.businessName} · ${setup.templateName}', style: LGText.inter(size: 16, weight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text(setup.description, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
        if (setup.canManage)
          DropdownButton<String>(
            value: setup.industry,
            isExpanded: true,
            items: [for (final t in setup.templates) DropdownMenuItem(value: t.$1, child: Text(t.$2))],
            onChanged: _busy ? null : (v) => v == null || v == setup.industry ? null : _switchIndustry(v),
          )
        else
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text('Only the business owner or an admin can change the business setup.',
                style: LGText.inter(size: 12, color: LGColors.textMuted)),
          ),
        const SizedBox(height: 10),
        ClipRRect(
          borderRadius: BorderRadius.circular(99),
          child: LinearProgressIndicator(
            value: setup.steps.isEmpty ? 0 : setup.stepsDone / setup.steps.length,
            minHeight: 8,
            backgroundColor: LGColors.border,
            color: LGColors.cyan,
          ),
        ),
        const SizedBox(height: 6),
        Text('${setup.stepsDone} of ${setup.steps.length} setup steps done',
            style: LGText.inter(size: 13, weight: FontWeight.w600)),
        for (final s in setup.steps)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Row(
              children: [
                Icon(s.done ? Icons.check_circle_rounded : Icons.circle_outlined, size: 18,
                    color: s.done ? LGColors.green : LGColors.textMuted),
                const SizedBox(width: 8),
                Expanded(child: Text(s.label, style: LGText.inter(size: 13))),
                if (!s.done && s.id == 'actions')
                  TextButton(
                    onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                        builder: (_) => AiActionsScreen(businessId: widget.businessId, businessName: widget.businessName))),
                    child: const Text('Open'),
                  ),
              ],
            ),
          ),
        if (setup.plannedIndustries.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Text('Coming later: ${setup.plannedIndustries.join(', ')}.',
                style: LGText.inter(size: 11, color: LGColors.textMuted)),
          ),
      ],
    ),
  );

  Widget _profileCard(BusinessSetup setup) {
    final enabled = setup.canManage && !_busy;
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('About your business', style: LGText.inter(size: 15, weight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text('Your receptionist uses these answers. Saving adds them to your Knowledge Centre as verified information.',
              style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          for (final f in setup.profileFields) _field(f, enabled),
          const SizedBox(height: 16),
          Text('Opening hours', style: LGText.inter(size: 14, weight: FontWeight.w700)),
          for (final day in _days) _dayRow(day, enabled),
          for (final e in _fieldErrors.entries.where((e) => e.key.startsWith('hours')))
            Text(e.value, style: LGText.inter(size: 12, color: LGColors.danger)),
          const SizedBox(height: 16),
          Text('Location', style: LGText.inter(size: 14, weight: FontWeight.w700)),
          _locationField('address', 'Address', enabled),
          _locationField('city', 'Town or city', enabled),
          _locationField('map_url', 'Map link', enabled),
          _locationField('directions', 'Directions', enabled, lines: 2),
          if (setup.canManage)
            Padding(
              padding: const EdgeInsets.only(top: 16),
              child: FilledButton(
                onPressed: enabled ? () => _put(payload(), 'Saved. Your receptionist will use these details within a minute.') : null,
                child: Text(_busy ? 'Saving…' : 'Save business details'),
              ),
            ),
        ],
      ),
    );
  }

  Widget _field(ProfileFieldSpec f, bool enabled) {
    final error = _fieldErrors[f.id];
    final help = f.help.isEmpty ? null : f.help;
    final Widget input = switch (f.type) {
      'bool' => DropdownButtonFormField<bool?>(
          key: ValueKey('su-${f.id}-${_bools[f.id]}'),
          initialValue: _bools[f.id],
          decoration: InputDecoration(labelText: f.label, helperText: help, errorText: error, helperMaxLines: 3),
          items: const [
            DropdownMenuItem(value: null, child: Text('Not stated')),
            DropdownMenuItem(value: true, child: Text('Yes')),
            DropdownMenuItem(value: false, child: Text('No')),
          ],
          onChanged: enabled ? (v) => setState(() => _bools[f.id] = v) : null,
        ),
      'choice' => DropdownButtonFormField<String>(
          initialValue: _choice[f.id] ?? '',
          decoration: InputDecoration(labelText: f.label, helperText: help, errorText: error),
          items: [
            const DropdownMenuItem(value: '', child: Text('Not stated')),
            for (final c in f.choices) DropdownMenuItem(value: c.$1, child: Text(c.$2)),
          ],
          onChanged: enabled ? (v) => setState(() => _choice[f.id] = v ?? '') : null,
        ),
      'multichoice' => Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(f.label, style: LGText.inter(size: 13, color: LGColors.textMuted)),
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final c in f.choices)
                  FilterChip(
                    label: Text(c.$2),
                    selected: _multi[f.id]?.contains(c.$1) ?? false,
                    onSelected: enabled
                        ? (on) => setState(() => on ? (_multi[f.id] ??= {}).add(c.$1) : _multi[f.id]?.remove(c.$1))
                        : null,
                  ),
              ],
            ),
            if (error != null) Text(error, style: LGText.inter(size: 12, color: LGColors.danger)),
          ],
        ),
      _ => TextField(
          key: ValueKey('su-${f.id}'),
          controller: _text[f.id] ??= TextEditingController(),
          enabled: enabled,
          minLines: f.type == 'longtext' ? 2 : 1,
          maxLines: f.type == 'longtext' ? 5 : 1,
          maxLength: f.type == 'longtext' ? 2000 : f.maxLength,
          keyboardType: switch (f.type) {
            'int' => TextInputType.number,
            'email' => TextInputType.emailAddress,
            'phone' => TextInputType.phone,
            _ => null,
          },
          decoration: InputDecoration(labelText: f.label, helperText: help, errorText: error, helperMaxLines: 3,
              counterText: ''),
        ),
    };
    return Padding(padding: const EdgeInsets.only(top: 12), child: input);
  }

  Widget _dayRow(String day, bool enabled) => Padding(
    padding: const EdgeInsets.only(top: 6),
    child: Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 8,
      children: [
        SizedBox(width: 92, child: Text(_dayNames[day]!, style: LGText.inter(size: 13))),
        DropdownButton<String>(
          key: ValueKey('su-day-$day'),
          value: _dayState[day],
          items: const [
            DropdownMenuItem(value: 'unset', child: Text('Not stated')),
            DropdownMenuItem(value: 'open', child: Text('Open')),
            DropdownMenuItem(value: 'closed', child: Text('Closed')),
          ],
          onChanged: enabled ? (v) => setState(() => _dayState[day] = v ?? 'unset') : null,
        ),
        if (_dayState[day] == 'open') ...[
          TextButton(onPressed: enabled ? () => _pickTime(day, true) : null, child: Text(_hhmm(_opens[day]!))),
          const Text('to'),
          TextButton(onPressed: enabled ? () => _pickTime(day, false) : null, child: Text(_hhmm(_closes[day]!))),
        ],
      ],
    ),
  );

  Widget _locationField(String key, String label, bool enabled, {int lines = 1}) {
    final error = _fieldErrors['location.$key'] ?? (key == 'address' ? _fieldErrors['location'] : null);
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: TextField(
        key: ValueKey('su-location-$key'),
        controller: _location[key],
        enabled: enabled,
        minLines: lines,
        maxLines: lines,
        keyboardType: key == 'map_url' ? TextInputType.url : null,
        decoration: InputDecoration(labelText: label, errorText: error),
      ),
    );
  }

  Widget _knowledgeCard(BusinessSetup setup) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('What your receptionist should know', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('Essential ones are what customers ask most.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
        for (final c in setup.categories)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(c.done ? Icons.check_circle_rounded : Icons.circle_outlined,
                color: c.done ? LGColors.green : LGColors.textMuted),
            title: Text(c.essential ? '${c.label} · essential' : c.label),
            subtitle: Text(c.help),
            trailing: c.done
                ? Text('${c.saved} saved', style: LGText.inter(size: 11, color: LGColors.textMuted))
                : TextButton(onPressed: () => _addKnowledge(c), child: const Text('Add')),
          ),
      ],
    ),
  );

  Widget _modulesCard(BusinessSetup setup) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('What LeadGenius does for you', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('An honest view of what works today and what is still to come.',
            style: LGText.inter(size: 12, color: LGColors.textMuted)),
        for (final m in setup.modules)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(m.name, style: LGText.inter(size: 14, weight: FontWeight.w600)),
                      Text(m.note.isEmpty ? m.description : m.note,
                          style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.35)),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                LGStatusPill(
                  label: m.statusLabel,
                  color: moduleStatusColor(m.status),
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  fontSize: 11,
                ),
              ],
            ),
          ),
      ],
    ),
  );
}

class _Card extends StatelessWidget {
  final Widget child;
  const _Card({required this.child});
  @override
  Widget build(BuildContext context) => Material(
    color: LGColors.surfaceAlt,
    borderRadius: BorderRadius.circular(16),
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}
