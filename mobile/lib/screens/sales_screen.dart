// Sales (LeadGenius 3.0 Phase 2): the mobile companion to the website's
// Sales page. Deals by stage, a deal's window (stage, win/lose/reopen,
// details, follow-ups, notes, activity) and the sales report. Setting up
// pipelines, stages and lost reasons and deleting deals are desk tasks on the
// website (docs/CRM.md); the server enforces every rule either way.
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import 'sales_setup_screen.dart';
import '../widgets/page_help.dart';

// ── Deals by stage ─────────────────────────────────────────────────────────

class SalesScreen extends StatefulWidget {
  final int businessId;
  final String title;
  const SalesScreen({super.key, required this.businessId, this.title = 'Sales'});
  @override
  State<SalesScreen> createState() => _SalesScreenState();
}

class _SalesScreenState extends State<SalesScreen> {
  final _api = DashboardApi.instance;
  CrmOverview? _overview;
  DealBoard? _board;
  int? _pipelineId;
  int? _stageId;
  bool _mine = false;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  SalesPipeline? get _pipeline {
    final o = _overview;
    if (o == null) return null;
    for (final p in o.activePipelines) {
      if (p.id == _pipelineId) return p;
    }
    return o.defaultPipeline;
  }

  List<PipelineStage> get _stages => (_pipeline?.stages ?? const <PipelineStage>[]).where((s) => s.isActive).toList();

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final overview = await _api.crmOverview(widget.businessId);
      _overview = overview;
      final pipeline = _pipeline;
      if (pipeline == null) {
        setState(() => _board = null);
        return;
      }
      _pipelineId = pipeline.id;
      final board = await _api.dealBoard(widget.businessId, pipeline.id, assigned: _mine ? 'me' : '');
      if (!mounted) return;
      setState(() {
        _board = board;
        if (_stageId == null || !_stages.any((s) => s.id == _stageId)) {
          _stageId = _stages.isEmpty ? null : _stages.first.id;
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not load sales.'));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _open(int dealId) async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => DealDetailScreen(businessId: widget.businessId, dealId: dealId)),
    );
    if (mounted) _load();
  }

  Future<void> _newDeal() async {
    final created = await showDialog<int>(
      context: context,
      builder: (_) => _NewDealDialog(
        businessId: widget.businessId,
        pipelineId: _pipelineId,
        currency: _overview?.currency ?? '',
      ),
    );
    if (created != null && mounted) _open(created);
  }

  int _countIn(PipelineStage s) => (_board?.deals ?? const <Deal>[]).where((d) => d.stage == s.id).length;

  @override
  Widget build(BuildContext context) {
    final overview = _overview;
    final pipelines = overview?.activePipelines ?? const <SalesPipeline>[];
    final deals = (_board?.deals ?? const <Deal>[]).where((d) => d.stage == _stageId).toList();
    PipelineStage? stage;
    for (final s in _stages) {
      if (s.id == _stageId) stage = s;
    }
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        actions: [
          const PageHelpButton('sales'),
          if (overview?.canManage == true)
            IconButton(
              tooltip: 'Set up',
              icon: const Icon(Icons.tune_rounded),
              onPressed: () async {
                await Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => SalesSetupScreen(businessId: widget.businessId)),
                );
                if (mounted) _load();
              },
            ),
          if (overview?.reportsEnabled == true)
            IconButton(
              tooltip: 'Sales report',
              icon: const Icon(Icons.insights_rounded),
              onPressed: () => Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => SalesReportScreen(businessId: widget.businessId)),
              ),
            ),
        ],
      ),
      floatingActionButton: overview == null
          ? null
          : FloatingActionButton.extended(
              onPressed: _newDeal,
              icon: const Icon(Icons.add_rounded),
              label: const Text('New deal'),
            ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 96),
          children: [
            Text(
              'Deals are opportunities with a customer. Values are your estimates until a deal is won.',
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            ),
            const SizedBox(height: 12),
            if (_error != null) crmNote(_error!, color: LGColors.danger),
            if (_loading && overview == null)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
            if (pipelines.length > 1)
              DropdownButtonFormField<int>(
                initialValue: _pipelineId,
                dropdownColor: LGColors.surfaceAlt,
                decoration: const InputDecoration(labelText: 'Pipeline'),
                items: [for (final p in pipelines) DropdownMenuItem(value: p.id, child: Text(p.name))],
                onChanged: (v) {
                  setState(() {
                    _pipelineId = v;
                    _stageId = null;
                  });
                  _load();
                },
              ),
            if (overview != null && pipelines.isEmpty)
              crmNote('There is no active pipeline. A manager can set one up on the website.'),
            if (overview != null && pipelines.isNotEmpty) ...[
              Row(
                children: [
                  Expanded(
                    child: Text('Stages', style: LGText.inter(size: 12, weight: FontWeight.w700, color: LGColors.textMuted)),
                  ),
                  FilterChip(
                    label: const Text('Only mine'),
                    selected: _mine,
                    onSelected: (v) {
                      setState(() => _mine = v);
                      _load();
                    },
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final s in _stages)
                    ChoiceChip(
                      label: Text('${s.name} (${_countIn(s)})'),
                      selected: s.id == _stageId,
                      onSelected: (_) => setState(() => _stageId = s.id),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              if (_board?.truncated == true)
                crmNote('Showing the first 500 deals. Use the website list to search them all.'),
              if (stage != null && stage.probability != null)
                crmNote('${stage.probability}% likely at this stage.'),
              if (!_loading && deals.isEmpty)
                crmNote(_mine ? 'None of your deals are at this stage.' : 'No deals at this stage.'),
              for (final d in deals) _DealCard(deal: d, onTap: () => _open(d.id)),
            ],
            const SizedBox(height: 8),
            crmNote('Pipelines, stages and lost reasons are set up on the website.'),
          ],
        ),
      ),
    );
  }
}

class _DealCard extends StatelessWidget {
  final Deal deal;
  final VoidCallback onTap;
  const _DealCard({required this.deal, required this.onTap});
  @override
  Widget build(BuildContext context) {
    final value = deal.status == 'WON' && deal.wonValue != null ? deal.wonDisplay : deal.valueDisplay;
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        onTap: onTap,
        title: Text(deal.title, style: LGText.inter(size: 15, weight: FontWeight.w600)),
        subtitle: Text(
          [
            deal.customerName.isEmpty ? 'No customer linked' : deal.customerName,
            [value.isEmpty ? 'No value' : value, deal.assignedToName.isEmpty ? 'Unassigned' : deal.assignedToName]
                .join(' · '),
          ].join('\n'),
          style: LGText.inter(size: 12, color: LGColors.textMuted),
        ),
        isThreeLine: true,
        trailing: deal.isOpen
            ? const Icon(Icons.chevron_right)
            : crmPill(dealStatusLabel(deal.status), dealStatusColor(deal.status)),
      ),
    );
  }
}

class _NewDealDialog extends StatefulWidget {
  final int businessId;
  final int? pipelineId;
  final String currency;
  const _NewDealDialog({required this.businessId, required this.pipelineId, required this.currency});
  @override
  State<_NewDealDialog> createState() => _NewDealDialogState();
}

class _NewDealDialogState extends State<_NewDealDialog> {
  final _title = TextEditingController();
  final _value = TextEditingController();
  late final _currency = TextEditingController(text: widget.currency);
  DateTime? _close;
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _title.dispose();
    _value.dispose();
    _currency.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      final deal = await DashboardApi.instance.createDeal(widget.businessId, {
        'title': _title.text.trim(),
        if (_value.text.trim().isNotEmpty) 'estimated_value': _value.text.trim(),
        if (_currency.text.trim().isNotEmpty) 'currency': _currency.text.trim().toUpperCase(),
        if (_close != null) 'expected_close_date': _isoDay(_close!),
        'pipeline': ?widget.pipelineId,
      });
      if (mounted) Navigator.of(context).pop(deal.id);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not create the deal.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('New deal'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _title,
            decoration: InputDecoration(labelText: 'What is the deal?', errorText: _fields['title']),
          ),
          TextField(
            controller: _value,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: 'Estimated value (optional)', errorText: _fields['estimated_value']),
          ),
          TextField(
            controller: _currency,
            textCapitalization: TextCapitalization.characters,
            maxLength: 3,
            decoration: InputDecoration(labelText: 'Currency', hintText: 'e.g. UGX', errorText: _fields['currency']),
          ),
          _DateField(
            label: 'Expected close (optional)',
            value: _close,
            errorText: _fields['expected_close_date'],
            onChanged: (d) => setState(() => _close = d),
          ),
          crmNote('Link a customer from the website, or turn a lead into a deal from its window.'),
          crmErrorText(_error),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Create deal')),
    ],
  );
}

String _isoDay(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

class _DateField extends StatelessWidget {
  final String label;
  final DateTime? value;
  final String? errorText;
  final ValueChanged<DateTime?> onChanged;
  const _DateField({required this.label, required this.value, required this.onChanged, this.errorText});
  @override
  Widget build(BuildContext context) => InkWell(
    onTap: () async {
      final now = DateTime.now();
      final picked = await showDatePicker(
        context: context,
        initialDate: value ?? now,
        firstDate: now.subtract(const Duration(days: 365 * 2)),
        lastDate: now.add(const Duration(days: 365 * 5)),
      );
      if (picked != null) onChanged(picked);
    },
    child: InputDecorator(
      decoration: InputDecoration(
        labelText: label,
        errorText: errorText,
        suffixIcon: value == null
            ? null
            : IconButton(tooltip: 'Clear', icon: const Icon(Icons.clear_rounded, size: 18), onPressed: () => onChanged(null)),
      ),
      child: Text(value == null ? 'Not set' : crmDay(value), style: LGText.inter(size: 14)),
    ),
  );
}

// ── One deal ───────────────────────────────────────────────────────────────

class DealDetailScreen extends StatefulWidget {
  final int businessId;
  final int dealId;
  final String? initialMessage;
  const DealDetailScreen({super.key, required this.businessId, required this.dealId, this.initialMessage});
  @override
  State<DealDetailScreen> createState() => _DealDetailScreenState();
}

class _DealDetailScreenState extends State<DealDetailScreen> {
  final _api = DashboardApi.instance;
  final _note = TextEditingController();
  Deal? _deal;
  CrmOverview? _overview;
  bool _busy = false;
  String? _message;
  bool _messageIsError = false;

  @override
  void initState() {
    super.initState();
    _message = widget.initialMessage;
    _load();
  }

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _load({String? message, bool error = false}) async {
    try {
      final results = await Future.wait([
        _api.deal(widget.businessId, widget.dealId),
        if (_overview == null) _api.crmOverview(widget.businessId),
      ]);
      if (!mounted) return;
      setState(() {
        _deal = results[0] as Deal;
        if (results.length > 1) _overview = results[1] as CrmOverview;
        if (message != null) {
          _message = message;
          _messageIsError = error;
        }
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _message = crmError(e, 'Could not open that deal.');
          _messageIsError = true;
        });
      }
    }
  }

  /// Runs an action, then reloads; a refusal (including "someone else
  /// changed this deal") is shown and the deal reloaded as it now is.
  Future<void> _run(Future<void> Function() action, String done, String fallback) async {
    setState(() => _busy = true);
    try {
      await action();
      await _load(message: done);
    } catch (e) {
      await _load(message: crmError(e, fallback), error: true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  SalesPipeline? get _pipeline {
    for (final p in _overview?.pipelines ?? const <SalesPipeline>[]) {
      if (p.id == _deal?.pipeline) return p;
    }
    return null;
  }

  Future<void> _move(int stageId) async {
    final deal = _deal!;
    if (stageId == deal.stage) return;
    await _run(() => _api.moveDeal(widget.businessId, deal.id, stageId, fromStage: deal.stage), 'Stage changed.',
        'Could not move the deal.');
  }

  Future<void> _win() async {
    final deal = _deal!;
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => _WinDialog(businessId: widget.businessId, deal: deal),
    );
    if (ok == true) await _load(message: 'Marked as won.');
  }

  Future<void> _lose() async {
    final deal = _deal!;
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => _LoseDialog(
        businessId: widget.businessId,
        deal: deal,
        reasons: _overview?.activeLostReasons ?? const [],
      ),
    );
    if (ok == true) await _load(message: 'Marked as lost.');
  }

  Future<void> _edit() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => _EditDealDialog(businessId: widget.businessId, deal: _deal!),
    );
    if (ok == true) {
      await _load(message: 'Saved.');
    } else {
      await _load(); // a stale save shows its own message; pick up the current version
    }
  }

  Future<void> _addFollowUp() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => AddFollowUpDialog(businessId: widget.businessId, dealId: widget.dealId),
    );
    if (ok == true) await _load(message: 'Follow-up added.');
  }

  Future<void> _complete(FollowUpItem f) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (_) => CompleteFollowUpDialog(businessId: widget.businessId, followUp: f),
    );
    if (ok == true) await _load(message: 'Marked as done.');
  }

  Future<void> _addNote() async {
    final text = _note.text.trim();
    if (text.isEmpty) return;
    await _run(() => _api.addDealNote(widget.businessId, widget.dealId, text), 'Added.', 'Could not add that.');
    if (mounted && !_messageIsError) _note.clear();
  }

  @override
  Widget build(BuildContext context) {
    final deal = _deal;
    return Scaffold(
      appBar: AppBar(title: Text(deal?.title ?? 'Deal')),
      body: deal == null
          ? Center(
              child: _message != null
                  ? Padding(padding: const EdgeInsets.all(24), child: crmNote(_message!, color: LGColors.danger))
                  : const CircularProgressIndicator(),
            )
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
                children: [
                  if (_message != null)
                    Semantics(
                      liveRegion: true,
                      child: crmNote(_message!, color: _messageIsError ? LGColors.danger : LGColors.green),
                    ),
                  _header(deal),
                  if (deal.isOpen) _stageSection(deal),
                  _detailsSection(deal),
                  _followUpSection(deal),
                  _activitySection(deal),
                  crmNote('Deleting a deal is done on the website, by a manager.'),
                ],
              ),
            ),
    );
  }

  Widget _header(Deal deal) => CrmSection(
    title: deal.title,
    children: [
      Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          crmPill(dealStatusLabel(deal.status), dealStatusColor(deal.status)),
          Text('${deal.pipelineName} · ${deal.stageName}', style: LGText.inter(size: 13, color: LGColors.textMuted)),
        ],
      ),
      const SizedBox(height: 8),
      Text(deal.customerName.isEmpty ? 'No customer linked' : deal.customerName, style: LGText.inter(size: 14)),
      if (deal.status == 'WON') ...[
        const SizedBox(height: 6),
        Text(
          deal.wonValue == null ? 'Won (no amount recorded)' : 'Won ${deal.wonDisplay}',
          style: LGText.inter(size: 14, weight: FontWeight.w600),
        ),
        Text('Recorded by your team, not a verified payment.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ],
      if (deal.status == 'LOST') ...[
        const SizedBox(height: 6),
        Text(
          'Lost: ${deal.lostReason}${deal.lostNote.isEmpty ? '' : ' — ${deal.lostNote}'}',
          style: LGText.inter(size: 14),
        ),
        if (deal.closedFromStage.isNotEmpty)
          Text('Was at ${deal.closedFromStage}', style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ],
      if (!deal.isOpen && deal.canManage) ...[
        const SizedBox(height: 8),
        OutlinedButton(
          onPressed: _busy
              ? null
              : () => _run(() => _api.reopenDeal(widget.businessId, deal.id), 'Reopened.', 'Could not reopen the deal.'),
          child: const Text('Reopen'),
        ),
      ],
      if (deal.canManage) ...[
        const SizedBox(height: 8),
        TextButton.icon(
          style: TextButton.styleFrom(foregroundColor: LGColors.danger),
          icon: const Icon(Icons.delete_outline_rounded, size: 18),
          label: const Text('Delete deal'),
          onPressed: _busy ? null : () => _delete(deal),
        ),
      ],
    ],
  );

  Future<void> _delete(Deal deal) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete this deal?'),
        content: const Text('The deal and its history are removed. The customer, lead and conversation stay.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Delete')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await _api.request('DELETE', '${_api.bizPath(widget.businessId)}/deals/${deal.id}/', 'Could not delete the deal.',
          ok: const {204});
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(crmError(e, 'Could not delete the deal.'))));
      }
    }
  }

  Widget _stageSection(Deal deal) {
    final stages = _pipeline?.openStages ?? const <PipelineStage>[];
    final known = stages.any((s) => s.id == deal.stage);
    return CrmSection(
      title: 'Stage',
      children: [
        if (known)
          DropdownButtonFormField<int>(
            key: ValueKey('stage-${deal.stage}-${deal.version}'),
            initialValue: deal.stage,
            dropdownColor: LGColors.surfaceAlt,
            decoration: const InputDecoration(labelText: 'Move to'),
            items: [for (final s in stages) DropdownMenuItem(value: s.id, child: Text(s.name))],
            onChanged: _busy ? null : (v) => v == null ? null : _move(v),
          )
        else
          crmNote('Currently at ${deal.stageName}.'),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: _busy ? null : _win,
                icon: const Icon(Icons.emoji_events_outlined),
                label: const Text('Mark won'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: _busy ? null : _lose,
                icon: const Icon(Icons.close_rounded),
                label: const Text('Mark lost'),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _detailsSection(Deal deal) {
    Widget row(String label, String value) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(width: 130, child: Text(label, style: LGText.inter(size: 13, color: LGColors.textMuted))),
          Expanded(child: Text(value, style: LGText.inter(size: 13))),
        ],
      ),
    );
    final probability = deal.probability != null
        ? '${deal.probability}%'
        : deal.effectiveProbability != null
        ? '${deal.effectiveProbability}% (from the stage)'
        : 'Not set';
    return CrmSection(
      title: 'Details',
      children: [
        row('Estimated value', deal.valueDisplay.isEmpty ? 'Not set' : '${deal.valueDisplay} (estimate)'),
        row('Probability', probability),
        row('Expected close', deal.expectedCloseDate == null ? 'Not set' : crmDay(deal.expectedCloseDate)),
        row('Owner', deal.assignedToName.isEmpty ? 'Unassigned' : deal.assignedToName),
        row('Priority', deal.priority.isEmpty ? '—' : deal.priority[0] + deal.priority.substring(1).toLowerCase()),
        if (deal.description.isNotEmpty) row('Description', deal.description),
        const SizedBox(height: 6),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: _busy ? null : _edit,
            icon: const Icon(Icons.edit_outlined, size: 18),
            label: const Text('Edit details'),
          ),
        ),
      ],
    );
  }

  Widget _followUpSection(Deal deal) => CrmSection(
    title: 'Follow-ups',
    children: [
      if (deal.followUps.isEmpty) crmNote('No follow-ups on this deal.'),
      for (final f in deal.followUps)
        ListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(
            f.title,
            style: LGText.inter(
              size: 14,
              color: f.isOpen ? LGColors.textPrimary : LGColors.textMuted,
              weight: FontWeight.w600,
            ),
          ),
          subtitle: Text(
            f.isOpen
                ? '${f.overdue ? 'Overdue — was due' : 'Due'} ${crmWhen(f.dueAt)}'
                      '${f.assignedToName.isEmpty ? '' : ' · ${f.assignedToName}'}'
                : f.status == 'DONE'
                ? 'Done ${crmWhen(f.completedAt)}${f.completionNotes.isEmpty ? '' : ' — ${f.completionNotes}'}'
                : 'Cancelled',
            style: LGText.inter(size: 12, color: f.overdue ? LGColors.danger : LGColors.textMuted),
          ),
          trailing: f.isOpen
              ? TextButton(onPressed: _busy ? null : () => _complete(f), child: const Text('Done'))
              : null,
        ),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          onPressed: _busy ? null : _addFollowUp,
          icon: const Icon(Icons.add_alarm_rounded, size: 18),
          label: const Text('Add follow-up'),
        ),
      ),
    ],
  );

  Widget _activitySection(Deal deal) => CrmSection(
    title: 'Activity',
    subtitle: 'Internal: only your team sees this.',
    children: [
      Row(
        children: [
          Expanded(
            child: TextField(
              controller: _note,
              minLines: 1,
              maxLines: 3,
              decoration: const InputDecoration(hintText: 'Add a note'),
            ),
          ),
          const SizedBox(width: 8),
          IconButton(tooltip: 'Add note', onPressed: _busy ? null : _addNote, icon: const Icon(Icons.send_rounded)),
        ],
      ),
      const SizedBox(height: 8),
      for (final a in deal.activity)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                [a.title, if (a.stageChange.isNotEmpty) a.stageChange].join('  '),
                style: LGText.inter(size: 13, weight: FontWeight.w600),
              ),
              if (a.text.isNotEmpty) Text(a.text, style: LGText.inter(size: 13)),
              Text(
                '${a.by.isEmpty ? 'System' : a.by} · ${crmWhen(a.at)}',
                style: LGText.inter(size: 11, color: LGColors.textMuted),
              ),
            ],
          ),
        ),
    ],
  );
}

class _WinDialog extends StatefulWidget {
  final int businessId;
  final Deal deal;
  const _WinDialog({required this.businessId, required this.deal});
  @override
  State<_WinDialog> createState() => _WinDialogState();
}

class _WinDialogState extends State<_WinDialog> {
  late final _value = TextEditingController(text: widget.deal.estimatedValue ?? '');
  final _note = TextEditingController();
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _value.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      await DashboardApi.instance.winDeal(widget.businessId, widget.deal.id, wonValue: _value.text, note: _note.text.trim());
      if (mounted) Navigator.of(context).pop(true);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not mark the deal won.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Mark as won'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _value,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(
              labelText: 'Won value${widget.deal.currency.isEmpty ? '' : ' (${widget.deal.currency})'}',
              helperText: 'What your team agreed. Not a verified payment.',
              errorText: _fields['won_value'],
            ),
          ),
          TextField(controller: _note, decoration: const InputDecoration(labelText: 'Note (optional)')),
          crmErrorText(_error),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Confirm won')),
    ],
  );
}

class _LoseDialog extends StatefulWidget {
  final int businessId;
  final Deal deal;
  final List<LostReasonOption> reasons;
  const _LoseDialog({required this.businessId, required this.deal, required this.reasons});
  @override
  State<_LoseDialog> createState() => _LoseDialogState();
}

class _LoseDialogState extends State<_LoseDialog> {
  final _note = TextEditingController();
  int? _reason;
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  bool get _needsNote => widget.reasons.any((r) => r.id == _reason && r.requiresNote);

  Future<void> _save() async {
    if (_reason == null) {
      setState(() => _error = 'Choose why the deal was lost.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      await DashboardApi.instance.loseDeal(widget.businessId, widget.deal.id, reasonId: _reason!, note: _note.text.trim());
      if (mounted) Navigator.of(context).pop(true);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not mark the deal lost.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Mark as lost'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          DropdownButtonFormField<int>(
            initialValue: _reason,
            isExpanded: true,
            dropdownColor: LGColors.surfaceAlt,
            decoration: InputDecoration(labelText: 'Why was it lost?', errorText: _fields['reason']),
            items: [for (final r in widget.reasons) DropdownMenuItem(value: r.id, child: Text(r.label))],
            onChanged: (v) => setState(() => _reason = v),
          ),
          TextField(
            controller: _note,
            minLines: 1,
            maxLines: 3,
            decoration: InputDecoration(
              labelText: _needsNote ? 'Explain briefly (needed for this reason)' : 'Note (optional)',
              errorText: _fields['note'],
            ),
          ),
          crmErrorText(_error),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Confirm lost')),
    ],
  );
}

class _EditDealDialog extends StatefulWidget {
  final int businessId;
  final Deal deal;
  const _EditDealDialog({required this.businessId, required this.deal});
  @override
  State<_EditDealDialog> createState() => _EditDealDialogState();
}

class _EditDealDialogState extends State<_EditDealDialog> {
  late final _title = TextEditingController(text: widget.deal.title);
  late final _value = TextEditingController(text: widget.deal.estimatedValue ?? '');
  late final _currency = TextEditingController(text: widget.deal.currency);
  late final _probability = TextEditingController(text: widget.deal.probability?.toString() ?? '');
  late final _description = TextEditingController(text: widget.deal.description);
  late DateTime? _close = widget.deal.expectedCloseDate;
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    for (final c in [_title, _value, _currency, _probability, _description]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    final open = widget.deal.isOpen;
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      await DashboardApi.instance.updateDeal(widget.businessId, widget.deal.id, widget.deal.version, {
        'title': _title.text.trim(),
        'description': _description.text.trim(),
        // Estimates are frozen once a deal is closed (the server refuses them).
        if (open) ...{
          'estimated_value': _value.text.trim().isEmpty ? null : _value.text.trim(),
          'currency': _currency.text.trim().toUpperCase(),
          'probability': _probability.text.trim().isEmpty ? null : _probability.text.trim(),
          'expected_close_date': _close == null ? null : _isoDay(_close!),
        },
      });
      if (mounted) Navigator.of(context).pop(true);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not save the deal.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final open = widget.deal.isOpen;
    return AlertDialog(
      title: const Text('Edit details'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: _title, decoration: InputDecoration(labelText: 'Title', errorText: _fields['title'])),
            if (open) ...[
              TextField(
                controller: _value,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(labelText: 'Estimated value', errorText: _fields['estimated_value']),
              ),
              TextField(
                controller: _currency,
                maxLength: 3,
                textCapitalization: TextCapitalization.characters,
                decoration: InputDecoration(labelText: 'Currency', errorText: _fields['currency']),
              ),
              TextField(
                controller: _probability,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: 'Probability % (blank = use the stage)',
                  errorText: _fields['probability'],
                ),
              ),
              _DateField(
                label: 'Expected close',
                value: _close,
                errorText: _fields['expected_close_date'],
                onChanged: (d) => setState(() => _close = d),
              ),
            ],
            TextField(
              controller: _description,
              minLines: 2,
              maxLines: 5,
              decoration: InputDecoration(labelText: 'Description', errorText: _fields['description']),
            ),
            crmErrorText(_error),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
        FilledButton(onPressed: _busy ? null : _save, child: const Text('Save')),
      ],
    );
  }
}

// ── Sales report ───────────────────────────────────────────────────────────

class SalesReportScreen extends StatefulWidget {
  final int businessId;
  const SalesReportScreen({super.key, required this.businessId});
  @override
  State<SalesReportScreen> createState() => _SalesReportScreenState();
}

class _SalesReportScreenState extends State<SalesReportScreen> {
  static const _periods = {30: 'Last 30 days', 90: 'Last 90 days', 365: 'Last 12 months'};
  int _days = 30;
  SalesReport? _report;
  String? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final end = DateTime.now();
    final start = end.subtract(Duration(days: _days - 1));
    try {
      final report = await DashboardApi.instance.salesReport(widget.businessId, start: _isoDay(start), end: _isoDay(end));
      if (mounted) setState(() => _report = report);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not calculate the report.'));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String _pct(double? v) => v == null ? '—' : '${v.toStringAsFixed(v == v.roundToDouble() ? 0 : 1)}%';

  Widget _metric(String label, String value, [String? hint]) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: LGText.inter(size: 13)),
              if (hint != null && hint.isNotEmpty)
                Text(hint, style: LGText.inter(size: 11, color: LGColors.textMuted)),
            ],
          ),
        ),
        const SizedBox(width: 12),
        Flexible(
          child: Text(value, textAlign: TextAlign.right, style: LGText.inter(size: 14, weight: FontWeight.w700)),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    final r = _report;
    final d = r?.definitions ?? const <String, String>{};
    return Scaffold(
      appBar: AppBar(title: const Text('Sales report')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            Wrap(
              spacing: 8,
              children: [
                for (final e in _periods.entries)
                  ChoiceChip(
                    label: Text(e.value),
                    selected: _days == e.key,
                    onSelected: (_) {
                      setState(() => _days = e.key);
                      _load();
                    },
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (_error != null) crmNote(_error!, color: LGColors.danger),
            if (_loading && r == null)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
            if (r != null) ...[
              crmNote('${r.start} to ${r.end}. Figures you can see, from your own records.'),
              CrmSection(
                title: 'Values',
                children: [
                  _metric('Estimated pipeline', moneyList(r.estimatedPipeline), d['estimated_pipeline']),
                  if (r.withoutValue > 0) crmNote('${r.withoutValue} open deal(s) have no value and are not counted.'),
                  _metric('Weighted pipeline', moneyList(r.weightedPipeline), d['weighted_pipeline']),
                  _metric('Won value', moneyList(r.wonValue), d['won_value']),
                  _metric('Average won deal', moneyList(r.averageWonValue)),
                  _metric(
                    'Verified revenue',
                    r.verifiedRevenueAvailable ? 'Available' : 'Not available',
                    r.verifiedRevenueReason,
                  ),
                ],
              ),
              CrmSection(
                title: 'Deals',
                children: [
                  _metric('Active', '${r.activeDeals}'),
                  _metric('Won', '${r.wonDeals}'),
                  _metric('Lost', '${r.lostDeals}'),
                  _metric('Win rate', _pct(r.winRate), d['win_rate']),
                  _metric(
                    'Average sales cycle',
                    r.averageCycleDays == null ? '—' : '${r.averageCycleDays} days',
                    d['average_sales_cycle_days'],
                  ),
                  for (final s in r.byStage) _metric('At ${s.name}', '${s.count}'),
                ],
              ),
              CrmSection(
                title: 'Leads',
                children: [
                  _metric('New leads', '${r.newLeads}', d['new']),
                  _metric('Qualified', '${r.qualifiedLeads}', d['qualified']),
                  _metric('Became deals', '${r.convertedLeads}'),
                  _metric('Lead to deal rate', _pct(r.leadToDealRate), d['lead_to_deal_rate']),
                ],
              ),
              CrmSection(
                title: 'Why deals were lost',
                children: [
                  if (r.lostReasons.isEmpty) crmNote('No deals were lost in this period.'),
                  for (final x in r.lostReasons) _metric(x.name, '${x.count}'),
                ],
              ),
              CrmSection(
                title: 'Follow-ups',
                children: [
                  _metric('Due in the period', '${r.followUpsDue}'),
                  _metric('Completed', '${r.followUpsCompleted}'),
                  _metric('Completion rate', _pct(r.followUpCompletionRate), d['completion_rate']),
                  _metric('Completed on time', '${r.completedOnTime}'),
                  _metric('Overdue now', '${r.overdueNow}'),
                  for (final p in r.byAssignee) _metric(p.name, '${p.count} open · ${p.extra} overdue'),
                ],
              ),
              if (r.byLocation.isNotEmpty)
                CrmSection(
                  title: 'Leads by location',
                  children: [for (final l in r.byLocation) _metric(l.name, '${l.count} new · ${l.extra} qualified')],
                ),
            ],
          ],
        ),
      ),
    );
  }
}
