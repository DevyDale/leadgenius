// AI actions (Milestone 4): the mobile equivalent of the web dashboard's
// Settings → AI actions tab. Same Django endpoints and rules. The app only
// shows settings, pending approvals and history, and sends an owner's or
// admin's decisions; every action runs, is validated and is recorded on the
// server. Nothing here can run an action directly.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/page_help.dart';

String _errorText(Object e, String fallback) => e is ApiException ? e.message : fallback;

String _ago(DateTime? at) {
  if (at == null) return '';
  final d = DateTime.now().difference(at.toLocal());
  if (d.inMinutes < 1) return 'just now';
  if (d.inHours < 1) return '${d.inMinutes}m ago';
  if (d.inDays < 1) return '${d.inHours}h ago';
  return '${d.inDays}d ago';
}

Color aiActionStatusColor(String status) => switch (status) {
  'COMPLETED' => LGColors.green,
  'AWAITING_APPROVAL' => LGColors.warning,
  'FAILED' => LGColors.danger,
  _ => LGColors.textMuted,
};

Color _riskColor(String risk) => switch (risk) {
  'LOW' => LGColors.green,
  'MEDIUM' => LGColors.warning,
  _ => LGColors.danger,
};

class AiActionsScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  const AiActionsScreen({super.key, required this.businessId, required this.businessName});

  @override
  State<AiActionsScreen> createState() => _AiActionsScreenState();
}

class _AiActionsScreenState extends State<AiActionsScreen> {
  final _api = DashboardApi.instance;
  AiToolSettings? _settings;
  List<AiToolExecution> _approvals = const [];
  List<AiToolExecution> _history = const [];
  String _filter = '';
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final settings = await _api.aiTools(widget.businessId);
      var approvals = const <AiToolExecution>[];
      var history = const <AiToolExecution>[];
      if (settings.canManage) {
        approvals = await _api.aiToolApprovals(widget.businessId);
        history = await _api.aiToolHistory(widget.businessId, status: _filter);
      }
      if (!mounted) return;
      setState(() {
        _settings = settings;
        _approvals = approvals;
        _history = history;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not load AI actions.'));
    }
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<bool> _confirm(String title, String body, String action) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(action)),
        ],
      ),
    );
    return ok ?? false;
  }

  Future<void> _save(Future<AiToolSettings> Function() request, String message) async {
    setState(() => _busy = true);
    try {
      final settings = await request();
      if (!mounted) return;
      setState(() => _settings = settings);
      _toast(message);
    } catch (e) {
      _toast(_errorText(e, 'Could not save.'));
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _toggleMaster(bool on) async {
    if (on &&
        !await _confirm('Turn on AI actions?',
            'Your receptionist will be able to take the actions you allow in ${widget.businessName}’s live chats. Anything that needs approval will wait for you.',
            'Turn on')) {
      return;
    }
    await _save(() => _api.setAiActionsEnabled(widget.businessId, on), on ? 'AI actions turned on.' : 'AI actions turned off.');
  }

  Future<void> _decide(AiToolExecution e, bool approve) async {
    final note = await showDialog<String>(
      context: context,
      builder: (context) => _DecisionDialog(toolName: e.toolName, approve: approve),
    );
    if (note == null) return;
    setState(() => _busy = true);
    try {
      final result = await _api.decideAiTool(widget.businessId, e.id, approve: approve, note: note);
      _toast(!approve
          ? '${e.toolName}: rejected.'
          : result.status == 'COMPLETED'
              ? '${e.toolName}: done. ${result.resultSummary}'
              : '${e.toolName} couldn’t be completed: ${result.errorMessage}');
    } catch (err) {
      _toast(_errorText(err, 'Could not record your decision.'));
    } finally {
      if (mounted) setState(() => _busy = false);
      await _load();
    }
  }

  Future<void> _chooseApproval(AiTool tool) async {
    final options = <(String, String)>[
      ('DEFAULT', 'Default (${tool.defaultRequiresApproval ? 'ask me' : 'automatic'})'),
      ('ALWAYS', 'Always ask me'),
      if (tool.risk != 'HIGH') ('AUTO', 'Don’t ask'),
    ];
    final choice = await showModalBottomSheet<String>(
      context: context,
      backgroundColor: LGColors.surface,
      useSafeArea: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 12),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(tool.name, style: LGText.inter(size: 17, weight: FontWeight.w700)),
              const SizedBox(height: 8),
              for (final (value, label) in options)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(tool.approval == value ? Icons.radio_button_checked : Icons.radio_button_off,
                      color: LGColors.cyan),
                  title: Text(label),
                  onTap: () => Navigator.pop(context, value),
                ),
            ],
          ),
        ),
      ),
    );
    if (choice == null || choice == tool.approval) return;
    await _save(() => _api.updateAiTool(widget.businessId, tool.id, approval: choice), '${tool.name} updated.');
  }

  @override
  Widget build(BuildContext context) {
    final settings = _settings;
    return Scaffold(
      appBar: AppBar(title: const Text('AI actions'), actions: const [PageHelpButton('ai_actions')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            Text(
              'Let your AI receptionist do more than answer: save customer details, pass appointment requests and '
              'urgent conversations to your team, and add follow-ups. Anything that changes your pipeline or '
              'contacts your team waits for your approval first.',
              style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.45),
            ),
            const SizedBox(height: 16),
            if (_error != null && settings == null)
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(_error!, style: LGText.inter(size: 13)),
                    TextButton(onPressed: _load, child: const Text('Try again')),
                  ],
                ),
              )
            else if (settings == null)
              const _Card(child: Text('Loading AI actions…'))
            else ...[
              if (!settings.canManage) ...[
                Row(
                  children: [
                    const Icon(Icons.lock_outline_rounded, size: 16, color: LGColors.textMuted),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text('Only the business owner or an admin can change AI actions or approve them.',
                          style: LGText.inter(size: 12, color: LGColors.textMuted)),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
              ],
              _masterCard(settings),
              if (settings.canManage) ...[
                const SizedBox(height: 14),
                _approvalsCard(),
              ],
              const SizedBox(height: 14),
              _toolsCard(settings),
              if (settings.canManage) ...[
                const SizedBox(height: 14),
                _historyCard(),
              ],
            ],
          ],
        ),
      ),
    );
  }

  Widget _masterCard(AiToolSettings settings) => _Card(
    child: Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(settings.actionsEnabled ? 'AI actions are on' : 'AI actions are off',
                  style: LGText.inter(size: 15, weight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text(
                settings.actionsEnabled
                    ? 'Your receptionist can take the actions you allow below during live chats.'
                    : 'Your receptionist only answers questions and hands conversations to your team.',
                style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4),
              ),
            ],
          ),
        ),
        Switch(
          value: settings.actionsEnabled,
          onChanged: settings.canManage && !_busy ? _toggleMaster : null,
        ),
      ],
    ),
  );

  Widget _approvalsCard() => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: Text('Waiting for your approval', style: LGText.inter(size: 15, weight: FontWeight.w700))),
            if (_approvals.isNotEmpty)
              LGStatusPill(
                label: '${_approvals.length}',
                color: LGColors.warning,
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                fontSize: 11,
              ),
          ],
        ),
        if (_approvals.isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('Nothing is waiting. You’ll get a notification when something needs your OK.',
                style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          ),
        for (final e in _approvals) ...[
          const Divider(height: 22, color: LGColors.border),
          Text(e.toolName, style: LGText.inter(size: 14, weight: FontWeight.w700)),
          Text('${e.leadName ?? 'New customer'} · ${_ago(e.createdAt)}',
              style: LGText.inter(size: 12, color: LGColors.textMuted)),
          const SizedBox(height: 6),
          _Details(rows: e.details),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            children: [
              FilledButton(onPressed: _busy ? null : () => _decide(e, true), child: const Text('Approve')),
              OutlinedButton(onPressed: _busy ? null : () => _decide(e, false), child: const Text('Reject')),
            ],
          ),
        ],
      ],
    ),
  );

  Widget _toolsCard(AiToolSettings settings) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('What the receptionist may do', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        for (final t in settings.receptionistTools) ...[
          const Divider(height: 22, color: LGColors.border),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 8,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(t.name, style: LGText.inter(size: 14, weight: FontWeight.w700)),
                        LGStatusPill(
                          label: t.riskLabel,
                          color: _riskColor(t.risk),
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          fontSize: 10,
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(t.description, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
                    const SizedBox(height: 4),
                    InkWell(
                      onTap: settings.canManage && t.enabled && !_busy ? () => _chooseApproval(t) : null,
                      child: Text(
                        !t.enabled
                            ? 'The receptionist won’t do this.'
                            : t.requiresApproval
                                ? 'Waits for your approval each time.'
                                : 'Happens straight away.',
                        style: LGText.inter(size: 12, weight: FontWeight.w600,
                            color: settings.canManage && t.enabled ? LGColors.cyan : LGColors.textPrimary),
                      ),
                    ),
                  ],
                ),
              ),
              Switch(
                value: t.enabled,
                onChanged: settings.canManage && !_busy
                    ? (on) => _save(() => _api.updateAiTool(widget.businessId, t.id, enabled: on), '${t.name} updated.')
                    : null,
              ),
            ],
          ),
        ],
      ],
    ),
  );

  Widget _historyCard() => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(child: Text('History', style: LGText.inter(size: 15, weight: FontWeight.w700))),
            DropdownButton<String>(
              value: _filter,
              underline: const SizedBox.shrink(),
              items: const [
                DropdownMenuItem(value: '', child: Text('Everything')),
                DropdownMenuItem(value: 'COMPLETED', child: Text('Done')),
                DropdownMenuItem(value: 'FAILED', child: Text('Didn’t work')),
                DropdownMenuItem(value: 'REJECTED', child: Text('Rejected')),
              ],
              onChanged: (v) {
                setState(() => _filter = v ?? '');
                _load();
              },
            ),
          ],
        ),
        if (_history.isEmpty)
          Text('No actions yet.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
        for (final e in _history)
          Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: const EdgeInsets.only(bottom: 10),
              expandedCrossAxisAlignment: CrossAxisAlignment.start,
              title: Text(e.toolName, style: LGText.inter(size: 14, weight: FontWeight.w600)),
              subtitle: Text('${e.leadName ?? 'Customer'} · ${_ago(e.createdAt)}',
                  style: LGText.inter(size: 12, color: LGColors.textMuted)),
              trailing: LGStatusPill(
                label: e.statusLabel,
                color: aiActionStatusColor(e.status),
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                fontSize: 10,
              ),
              children: [
                _Details(rows: [
                  ...e.details,
                  ('Requested by', e.actor == 'RECEPTIONIST' ? 'AI receptionist' : e.requestedByName),
                  if (e.decidedByName.isNotEmpty)
                    (e.status == 'REJECTED' ? 'Rejected by' : 'Approved by',
                        e.decisionNote.isEmpty ? e.decidedByName : '${e.decidedByName} — “${e.decisionNote}”'),
                  if (e.status == 'COMPLETED' && e.resultSummary.isNotEmpty) ('Result', e.resultSummary),
                  if (e.errorMessage.isNotEmpty) ('Why it didn’t run', e.errorMessage),
                ]),
              ],
            ),
          ),
      ],
    ),
  );
}

/// Confirms a decision; pops the (optional) note, or null when cancelled.
class _DecisionDialog extends StatefulWidget {
  final String toolName;
  final bool approve;
  const _DecisionDialog({required this.toolName, required this.approve});
  @override
  State<_DecisionDialog> createState() => _DecisionDialogState();
}

class _DecisionDialogState extends State<_DecisionDialog> {
  final _note = TextEditingController();

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.approve ? 'Approve “${widget.toolName}”?' : 'Reject “${widget.toolName}”?'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(widget.approve ? 'It will happen straight away.' : 'Nothing will happen.'),
        const SizedBox(height: 12),
        TextField(controller: _note, maxLength: 500, decoration: const InputDecoration(labelText: 'Note (optional)')),
      ],
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      TextButton(
        onPressed: () => Navigator.pop(context, _note.text),
        child: Text(widget.approve ? 'Approve' : 'Reject'),
      ),
    ],
  );
}

class _Details extends StatelessWidget {
  final List<(String, String)> rows;
  const _Details({required this.rows});
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      for (final (label, value) in rows)
        Padding(
          padding: const EdgeInsets.only(bottom: 3),
          child: Text.rich(TextSpan(children: [
            TextSpan(text: '$label: ', style: LGText.inter(size: 12, color: LGColors.textMuted)),
            TextSpan(text: value, style: LGText.inter(size: 12)),
          ])),
        ),
    ],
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
