// AI agents (Milestone 5): the mobile equivalent of the web dashboard's
// "AI Agents" page, on the same Django endpoints. The app shows each agent,
// its responsibilities, permissions and performance, and sends an owner's or
// admin's changes. Which agent answers a customer, and which actions it may
// take, is decided and enforced on the server; nothing here runs an action.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import 'ai_actions_screen.dart';

String _errorText(Object e, String fallback) => e is ApiException ? e.message : fallback;

String _ago(DateTime? at) {
  if (at == null) return '';
  final d = DateTime.now().difference(at.toLocal());
  if (d.inMinutes < 1) return 'just now';
  if (d.inHours < 1) return '${d.inMinutes}m ago';
  if (d.inDays < 1) return '${d.inHours}h ago';
  return '${d.inDays}d ago';
}

class AgentsScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  const AgentsScreen({super.key, required this.businessId, required this.businessName});

  @override
  State<AgentsScreen> createState() => _AgentsScreenState();
}

/// What the owner is editing for one agent before pressing Save.
class _Draft {
  final TextEditingController instructions;
  final Set<String> tools;
  final Map<String, bool> escalation;
  _Draft(AiAgent a)
      : instructions = TextEditingController(text: a.instructions),
        tools = a.tools.where((t) => t.granted).map((t) => t.id).toSet(),
        escalation = {for (final r in a.escalation) r.id: r.enabled};
}

class _ChatTurn {
  final String role; // user | assistant
  final String text;
  final List<AgentFact> facts;
  _ChatTurn(this.role, this.text, [this.facts = const []]);
}

class _AgentsScreenState extends State<AgentsScreen> {
  final _api = DashboardApi.instance;
  AgentTeam? _team;
  AgentPerformance? _performance;
  AgentActivity? _activity;
  int _days = 30;
  String? _error;
  bool _busy = false;
  final Map<String, _Draft> _drafts = {};
  final _question = TextEditingController();
  String? _chatAgent;
  final List<_ChatTurn> _chat = [];
  bool _asking = false;
  String? _chatError;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final d in _drafts.values) {
      d.instructions.dispose();
    }
    _question.dispose();
    super.dispose();
  }

  void _resetDrafts(AgentTeam team) {
    for (final d in _drafts.values) {
      d.instructions.dispose();
    }
    _drafts
      ..clear()
      ..addEntries(team.agents.map((a) => MapEntry(a.id, _Draft(a))));
  }

  Future<void> _load() async {
    try {
      final team = await _api.agents(widget.businessId);
      final performance = await _api.agentPerformance(widget.businessId, days: _days).then<AgentPerformance?>((p) => p,
          onError: (_) => null);
      final activity = team.canManage
          ? await _api.agentActivity(widget.businessId).then<AgentActivity?>((a) => a, onError: (_) => null)
          : null;
      if (!mounted) return;
      setState(() {
        _team = team;
        _performance = performance;
        _activity = activity;
        _error = null;
        _resetDrafts(team);
        final staff = team.staffAgents;
        if (staff.every((a) => a.id != _chatAgent)) _chatAgent = staff.isEmpty ? null : staff.first.id;
      });
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not load your AI team.'));
    }
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _update(AiAgent a, String message,
      {bool? enabled, String? instructions, List<String>? tools, Map<String, bool>? escalation}) async {
    setState(() => _busy = true);
    try {
      final team = await _api.updateAgent(widget.businessId, a.id,
          enabled: enabled, instructions: instructions, tools: tools, escalation: escalation);
      if (!mounted) return;
      setState(() {
        _team = team;
        _resetDrafts(team);
        final staff = team.staffAgents;
        if (staff.every((s) => s.id != _chatAgent)) _chatAgent = staff.isEmpty ? null : staff.first.id;
      });
      _toast(message);
    } catch (e) {
      _toast(_errorText(e, 'Could not save.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save(AiAgent a) {
    final d = _drafts[a.id]!;
    return _update(
      a,
      '${a.name} saved.',
      instructions: d.instructions.text.trim(),
      tools: a.tools.where((t) => d.tools.contains(t.id)).map((t) => t.id).toList(),
      escalation: {for (final r in a.escalation.where((r) => !r.locked)) r.id: d.escalation[r.id] ?? false},
    );
  }

  Future<void> _ask([String? preset]) async {
    final text = (preset ?? _question.text).trim();
    final agent = _chatAgent;
    if (text.isEmpty || agent == null || _asking) return;
    final history = _chat
        .skip(_chat.length > 6 ? _chat.length - 6 : 0)
        .map((t) => {'role': t.role, 'content': t.text})
        .toList();
    setState(() {
      _chat.add(_ChatTurn('user', text));
      _question.clear();
      _asking = true;
      _chatError = null;
    });
    try {
      final answer = await _api.askAgent(widget.businessId, agent, text, history: history);
      if (!mounted) return;
      setState(() {
        _chat.add(_ChatTurn('assistant', agentPlainText(answer.reply), answer.facts));
        if (answer.waitingForApproval > 0) {
          _chat.add(_ChatTurn('assistant',
              '${answer.waitingForApproval} action(s) are waiting for approval in AI actions. Nothing has changed yet.'));
        }
      });
    } catch (e) {
      if (mounted) setState(() => _chatError = _errorText(e, 'The assistant could not answer right now.'));
    } finally {
      if (mounted) setState(() => _asking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final team = _team;
    return Scaffold(
      appBar: AppBar(title: const Text('AI agents')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            Text(
              'Your receptionist talks to every customer. When a customer is ready to buy or reports a problem, a '
              'specialist can take over in the same chat; customers only ever see ${widget.businessName}. Team agents '
              'work for you and answer only from your real records.',
              style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.45),
            ),
            const SizedBox(height: 16),
            if (_error != null && team == null)
              _Card(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(_error!, style: LGText.inter(size: 13)),
                    TextButton(onPressed: _load, child: const Text('Try again')),
                  ],
                ),
              )
            else if (team == null)
              const _Card(child: Text('Loading your AI team…'))
            else ...[
              if (!team.canManage)
                _Note(icon: Icons.lock_outline_rounded,
                    text: 'Only the business owner or an admin can change agents. You can still ask the team agents.'),
              if (!team.actionsEnabled)
                _Note(
                  icon: Icons.info_outline_rounded,
                  text: 'AI actions are off, so agents answer and pass conversations to your team but don’t save '
                      'details or take requests.',
                  action: TextButton(
                    onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                        builder: (_) => AiActionsScreen(businessId: widget.businessId, businessName: widget.businessName))),
                    child: const Text('Open AI actions'),
                  ),
                ),
              Row(
                children: [
                  Text('Performance', style: LGText.inter(size: 13, color: LGColors.textMuted)),
                  const Spacer(),
                  DropdownButton<int>(
                    value: _days,
                    underline: const SizedBox.shrink(),
                    items: const [
                      DropdownMenuItem(value: 7, child: Text('Last 7 days')),
                      DropdownMenuItem(value: 30, child: Text('Last 30 days')),
                      DropdownMenuItem(value: 90, child: Text('Last 90 days')),
                    ],
                    onChanged: (v) {
                      if (v == null) return;
                      setState(() => _days = v);
                      _load();
                    },
                  ),
                ],
              ),
              for (final a in team.agents) ...[
                _agentCard(team, a),
                const SizedBox(height: 14),
              ],
              if (team.staffAgents.isNotEmpty) ...[
                _askCard(team),
                const SizedBox(height: 14),
              ],
              if (team.canManage && _activity != null) _activityCard(team, _activity!),
              if (_performance != null)
                Padding(
                  padding: const EdgeInsets.only(top: 14),
                  child: Text(
                    'How we count: “resolved by AI” means ${_lowerFirst(_performance!.definitions['resolved'] ?? '')} '
                    'An answered conversation that later went to your team counts as answered, not resolved.',
                    style: LGText.inter(size: 11, color: LGColors.textMuted, height: 1.4),
                  ),
                ),
            ],
          ],
        ),
      ),
    );
  }

  static String _lowerFirst(String s) => s.isEmpty ? s : s[0].toLowerCase() + s.substring(1);

  Widget _agentCard(AgentTeam team, AiAgent a) {
    final perf = _performance?.byAgent[a.id];
    final draft = _drafts[a.id];
    return _Card(
      key: ValueKey('agent-${a.id}'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(a.name, style: LGText.inter(size: 16, weight: FontWeight.w700)),
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        _Pill(a.enabled ? 'On' : 'Off', a.enabled ? LGColors.green : LGColors.textMuted),
                        _Pill(a.forCustomers ? 'Talks to customers' : 'Works for your team', LGColors.textMuted),
                        if (a.recommended) _Pill('Recommended for you', LGColors.cyan),
                      ],
                    ),
                  ],
                ),
              ),
              if (a.canDisable)
                Switch(
                  value: a.enabled,
                  onChanged: team.canManage && !_busy
                      ? (on) => _update(a, '${a.name} is now ${on ? 'on' : 'off'}.', enabled: on)
                      : null,
                ),
            ],
          ),
          if (!a.canDisable)
            Text('Always on · pause it from Chat bots', style: LGText.inter(size: 11, color: LGColors.textMuted)),
          const SizedBox(height: 8),
          Text(a.description, style: LGText.inter(size: 13, height: 1.4)),
          if (perf != null) ...[
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (perf.forCustomers) ...[
                  _Stat('${perf.conversations}', 'conversations'),
                  _Stat('${perf.answered}', 'answered'),
                  _Stat('${perf.resolved}', 'resolved by AI'),
                  _Stat('${perf.escalations}', 'passed to your team'),
                  _Stat('${perf.leadsCaptured}', 'leads captured'),
                ],
                _Stat('${perf.actionsCompleted}', 'actions done'),
                if (perf.actionsAwaiting > 0) _Stat('${perf.actionsAwaiting}', 'awaiting approval'),
                _Stat('${perf.aiRequests}', 'AI requests'),
              ],
            ),
          ],
          if (draft != null)
            Theme(
              data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
              child: ExpansionTile(
                tilePadding: EdgeInsets.zero,
                childrenPadding: EdgeInsets.zero,
                expandedCrossAxisAlignment: CrossAxisAlignment.start,
                title: Text('Responsibilities and permissions', style: LGText.inter(size: 13, weight: FontWeight.w600)),
                children: [
                  _Heading('What it is responsible for'),
                  for (final o in a.objectives)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 2),
                      child: Text('• $o', style: LGText.inter(size: 13, height: 1.4)),
                    ),
                  if (a.industryGuidance.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(a.industryGuidance, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
                    ),
                  _Heading('Your instructions'),
                  TextField(
                    controller: draft.instructions,
                    enabled: team.canManage,
                    minLines: 2,
                    maxLines: 5,
                    maxLength: a.maxInstructions,
                    decoration: const InputDecoration(
                        hintText: 'Tone, what to mention, what to avoid. Can’t override safety rules.'),
                  ),
                  _Heading('Actions it may take'),
                  if (a.tools.isEmpty)
                    Text('This agent only answers; it takes no actions.',
                        style: LGText.inter(size: 12, color: LGColors.textMuted)),
                  for (final t in a.tools)
                    CheckboxListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      controlAffinity: ListTileControlAffinity.leading,
                      value: draft.tools.contains(t.id),
                      title: Text(t.name),
                      subtitle: t.needsApproval ? const Text('Needs your approval') : null,
                      onChanged: team.canManage
                          ? (v) => setState(() => v == true ? draft.tools.add(t.id) : draft.tools.remove(t.id))
                          : null,
                    ),
                  if (a.escalation.isNotEmpty) _Heading('When it hands over to your team'),
                  for (final r in a.escalation)
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      value: draft.escalation[r.id] ?? r.enabled,
                      title: Text(r.locked ? '${r.label} (always)' : r.label),
                      subtitle: r.description.isEmpty ? null : Text(r.description),
                      onChanged: team.canManage && !r.locked ? (v) => setState(() => draft.escalation[r.id] = v) : null,
                    ),
                  if (team.canManage)
                    Padding(
                      padding: const EdgeInsets.only(top: 8, bottom: 4),
                      child: FilledButton(onPressed: _busy ? null : () => _save(a), child: Text('Save ${a.name}')),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _askCard(AgentTeam team) {
    final suggestions = _chatAgent == 'follow_up'
        ? const ['Who needs a follow-up today?', 'Which follow-ups are overdue?']
        : const ['How did we do this week?', 'Which leads need attention?'];
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Ask your team agents', style: LGText.inter(size: 15, weight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text('Answers come from your records; anything an agent wants to change waits for approval.',
              style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          const SizedBox(height: 8),
          DropdownButton<String>(
            value: _chatAgent,
            isExpanded: true,
            items: [for (final a in team.staffAgents) DropdownMenuItem(value: a.id, child: Text(a.name))],
            onChanged: (v) => setState(() {
              _chatAgent = v;
              _chat.clear();
              _chatError = null;
            }),
          ),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final q in suggestions)
                ActionChip(label: Text(q), onPressed: _asking ? null : () => _ask(q)),
            ],
          ),
          for (final turn in _chat) _Bubble(turn: turn),
          if (_asking)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('Looking it up…', style: LGText.inter(size: 12, color: LGColors.textMuted)),
            ),
          if (_chatError != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(_chatError!, style: LGText.inter(size: 12, color: LGColors.danger)),
            ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _question,
                  maxLength: 2000,
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => _ask(),
                  decoration: const InputDecoration(hintText: 'e.g. Which leads need attention today?', counterText: ''),
                ),
              ),
              IconButton(
                tooltip: 'Ask',
                onPressed: _asking ? null : () => _ask(),
                icon: const Icon(Icons.send_rounded, color: LGColors.cyan),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _activityCard(AgentTeam team, AgentActivity activity) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Recent agent activity', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        if (activity.isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text('Nothing yet. Handovers between agents and actions they take will appear here.',
                style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          ),
        for (final h in activity.handovers.take(20))
          _ActivityRow(
            icon: Icons.swap_horiz_rounded,
            text: '${team.nameOf(h.fromAgent)} → ${team.nameOf(h.toAgent)} · ${agentHandoverReason(h.reason)}',
            when: _ago(h.createdAt),
          ),
        for (final e in activity.actions.take(20))
          _ActivityRow(
            icon: Icons.bolt_rounded,
            text: '${team.nameOf(e.agent)}: ${e.toolName}',
            when: _ago(e.createdAt),
            status: e.status,
          ),
      ],
    ),
  );
}

class _Card extends StatelessWidget {
  final Widget child;
  const _Card({super.key, required this.child});
  @override
  Widget build(BuildContext context) => Material(
    color: LGColors.surfaceAlt,
    borderRadius: BorderRadius.circular(16),
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}

class _Note extends StatelessWidget {
  final IconData icon;
  final String text;
  final Widget? action;
  const _Note({required this.icon, required this.text, this.action});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 16, color: LGColors.textMuted),
            const SizedBox(width: 8),
            Expanded(child: Text(text, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4))),
          ],
        ),
        ?action,
      ],
    ),
  );
}

class _Pill extends StatelessWidget {
  final String label;
  final Color color;
  const _Pill(this.label, this.color);
  @override
  Widget build(BuildContext context) => LGStatusPill(
    label: label,
    color: color,
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
    fontSize: 11,
  );
}

class _Stat extends StatelessWidget {
  final String value;
  final String label;
  const _Stat(this.value, this.label);
  @override
  Widget build(BuildContext context) => Container(
    constraints: const BoxConstraints(minWidth: 92),
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
    decoration: BoxDecoration(border: Border.all(color: LGColors.border), borderRadius: BorderRadius.circular(10)),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(value, style: LGText.inter(size: 16, weight: FontWeight.w700)),
        Text(label, style: LGText.inter(size: 11, color: LGColors.textMuted)),
      ],
    ),
  );
}

class _Heading extends StatelessWidget {
  final String text;
  const _Heading(this.text);
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 12, bottom: 4),
    child: Text(text, style: LGText.inter(size: 13, weight: FontWeight.w700)),
  );
}

class _Bubble extends StatelessWidget {
  final _ChatTurn turn;
  const _Bubble({required this.turn});
  @override
  Widget build(BuildContext context) {
    final mine = turn.role == 'user';
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.only(top: 8),
        padding: const EdgeInsets.all(10),
        constraints: const BoxConstraints(maxWidth: 520),
        decoration: BoxDecoration(
          color: mine ? LGColors.cyan.withValues(alpha: 0.12) : null,
          border: Border.all(color: LGColors.border),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SelectableText(turn.text, style: LGText.inter(size: 13, height: 1.4)),
            for (final f in turn.facts)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  '${f.status == 'COMPLETED' ? '✓' : f.status == 'AWAITING_APPROVAL' ? '⏳' : '✕'} '
                  '${f.summary.isEmpty ? f.tool : f.summary}',
                  style: LGText.inter(size: 11, color: LGColors.textMuted),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _ActivityRow extends StatelessWidget {
  final IconData icon;
  final String text;
  final String when;
  final String? status;
  const _ActivityRow({required this.icon, required this.text, required this.when, this.status});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 10),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 16, color: LGColors.textMuted),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: LGText.inter(size: 13, height: 1.35))),
        if (status != null) ...[
          const SizedBox(width: 6),
          _Pill(status == 'COMPLETED' ? 'Done' : status == 'AWAITING_APPROVAL' ? 'Waiting' : status!.toLowerCase(),
              aiActionStatusColor(status!)),
        ],
        const SizedBox(width: 6),
        Text(when, style: LGText.inter(size: 11, color: LGColors.textMuted)),
      ],
    ),
  );
}
