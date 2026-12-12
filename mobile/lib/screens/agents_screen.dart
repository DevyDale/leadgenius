// AI agents (Milestone 5): the mobile equivalent of the web dashboard's
// "AI Agents" page, on the same Django endpoints. The app shows each agent,
// its responsibilities, permissions and performance, and sends an owner's or
// admin's changes. Which agent answers a customer, and which actions it may
// take, is decided and enforced on the server; nothing here runs an action.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/page_help.dart';
import 'ai_actions_screen.dart';
import '../services/guide.dart';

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
  final List<String> unverified;
  _ChatTurn(this.role, this.text, [this.facts = const [], this.unverified = const []]);
}

class _AgentsScreenState extends State<AgentsScreen> {
  final _api = DashboardApi.instance;
  AgentTeam? _team;
  AgentPerformance? _performance;
  AgentActivity? _activity;
  AgentObservability? _observability;
  String _activityAgent = '';
  int _activityDays = 7;
  String? _activityError;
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
      if (!mounted) return;
      setState(() {
        _team = team;
        _performance = performance;
        _error = null;
        _resetDrafts(team);
        final staff = team.staffAgents;
        if (staff.every((a) => a.id != _chatAgent)) _chatAgent = staff.isEmpty ? null : staff.first.id;
      });
      if (team.canManage) await _loadActivity();
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not load your AI team.'));
    }
  }

  Future<void> _loadActivity() async {
    // Loaded separately: if the summary fails, the activity list still shows.
    final activity = _api.agentActivity(widget.businessId, agent: _activityAgent, days: _activityDays)
        .then<AgentActivity?>((a) => a, onError: (_) => null);
    final summary = _api.agentObservability(widget.businessId, agent: _activityAgent, days: _activityDays)
        .then<AgentObservability?>((o) => o, onError: (_) => null);
    final a = await activity;
    final o = await summary;
    if (!mounted) return;
    setState(() {
      _activity = a;
      _observability = o;
      _activityError = a == null && o == null ? 'Could not load agent activity.' : null;
    });
  }

  Future<void> _setCustomerContext(String value) async {
    setState(() => _busy = true);
    try {
      final team = await _api.setCustomerContext(widget.businessId, value);
      if (!mounted) return;
      setState(() => _team = team);
      _toast(value == 'OFF' ? 'Agents will treat every conversation as new.'
          : 'Agents can use what returning customers told you before.');
    } catch (e) {
      _toast(_errorText(e, 'Could not save.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<bool> _update(AiAgent a, String message,
      {bool? enabled, String? instructions, List<String>? tools, Map<String, bool>? escalation}) async {
    setState(() => _busy = true);
    var ok = false;
    try {
      final team = await _api.updateAgent(widget.businessId, a.id,
          enabled: enabled, instructions: instructions, tools: tools, escalation: escalation);
      if (!mounted) return true;
      setState(() {
        _team = team;
        _resetDrafts(team);
        final staff = team.staffAgents;
        if (staff.every((s) => s.id != _chatAgent)) _chatAgent = staff.isEmpty ? null : staff.first.id;
      });
      _toast(message);
      ok = true;
    } catch (e) {
      _toast(_errorText(e, 'Could not save.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    return ok;
  }

  Future<bool> _save(AiAgent a, [_Draft? draft]) {
    final d = draft ?? _drafts[a.id]!;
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
        _chat.add(_ChatTurn('assistant', agentPlainText(answer.reply), answer.facts, answer.unverifiedNumbers));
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
    final tabs = [
      const Tab(text: 'Team'),
      const Tab(text: 'Ask'),
      if (team?.canManage == true) const Tab(text: 'Activity'),
    ];
    return DefaultTabController(
      key: ValueKey('agents-tabs-${tabs.length}'),
      length: tabs.length,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('AI agents'),
          actions: const [PageHelpButton('agents')],
          bottom: team == null ? null : TabBar(tabs: tabs),
        ),
        body: team == null
            ? (_error != null
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(_error!, textAlign: TextAlign.center, style: LGText.inter(size: 13)),
                          TextButton(onPressed: _load, child: const Text('Try again')),
                        ],
                      ),
                    ),
                  )
                : const Center(child: Text('Loading your AI team…')))
            : TabBarView(
                children: [
                  _teamTab(team),
                  _askTab(team),
                  if (team.canManage) _activityTab(team),
                ],
              ),
      ),
    );
  }

  // ── Team ────────────────────────────────────────────────────────────

  Widget _teamTab(AgentTeam team) {
    final customer = team.agents.where((a) => a.forCustomers).toList();
    final staff = team.agents.where((a) => !a.forCustomers).toList();
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 32),
        children: [
          GuideTarget('agents.team', child: _HowItWorks(businessName: widget.businessName)),
          const SizedBox(height: 12),
          if (!team.canManage)
            const _Note(icon: Icons.lock_outline_rounded,
                text: 'Only the owner or an admin can change agents. You can still use Ask.'),
          if (!team.actionsEnabled)
            _Note(
              icon: Icons.info_outline_rounded,
              text: 'AI actions are off: agents answer and pass chats to your team, but don’t save details or take requests.',
              action: TextButton(
                onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                    builder: (_) => AiActionsScreen(businessId: widget.businessId, businessName: widget.businessName))),
                child: const Text('Turn on AI actions'),
              ),
            ),
          Row(
            children: [
              Expanded(child: _SectionLabel('Results')),
              SegmentedButton<int>(
                showSelectedIcon: false,
                style: const ButtonStyle(visualDensity: VisualDensity.compact),
                segments: const [
                  ButtonSegment(value: 7, label: Text('7d')),
                  ButtonSegment(value: 30, label: Text('30d')),
                  ButtonSegment(value: 90, label: Text('90d')),
                ],
                selected: {_days},
                onSelectionChanged: (s) {
                  setState(() => _days = s.first);
                  _load();
                },
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (customer.isNotEmpty) ...[
            _SectionLabel('Talk to your customers'),
            for (final a in customer) _agentTile(team, a),
            const SizedBox(height: 12),
          ],
          if (staff.isNotEmpty) ...[
            _SectionLabel('Work for your team'),
            for (final a in staff) _agentTile(team, a),
            const SizedBox(height: 12),
          ],
          _SectionLabel('Settings'),
          _SettingRow(
            icon: Icons.history_rounded,
            title: 'Returning customers',
            value: team.customerContext == 'OFF' ? 'Every chat starts fresh' : 'Remember what they told you',
            onTap: () => _customerContextSheet(team),
          ),
        ],
      ),
    );
  }

  Widget _agentTile(AgentTeam team, AiAgent a) {
    final perf = _performance?.byAgent[a.id];
    final stats = perf == null
        ? ''
        : perf.forCustomers
        ? '${perf.conversations} chat${perf.conversations == 1 ? '' : 's'} · ${perf.resolved} solved · '
            '${perf.leadsCaptured} lead${perf.leadsCaptured == 1 ? '' : 's'}'
        : '${perf.actionsCompleted} task${perf.actionsCompleted == 1 ? '' : 's'} done';
    return Padding(
      key: ValueKey('agent-${a.id}'),
      padding: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: LGColors.surfaceAlt,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: () => _openAgent(team, a),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 12, 4, 12),
            child: Row(
              children: [
                _AgentAvatar(a, enabled: a.enabled),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Flexible(
                            child: Text(a.name,
                                maxLines: 1, overflow: TextOverflow.ellipsis,
                                style: LGText.inter(size: 14.5, weight: FontWeight.w700)),
                          ),
                          if (a.recommended && !a.enabled) ...[
                            const SizedBox(width: 6),
                            const _Pill('Suggested', LGColors.cyan),
                          ],
                        ],
                      ),
                      const SizedBox(height: 2),
                      Text(agentRole(a),
                          maxLines: 2, overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.3)),
                      if (stats.isNotEmpty && a.enabled) ...[
                        const SizedBox(height: 4),
                        Text(stats, style: LGText.inter(size: 11.5, weight: FontWeight.w600, color: LGColors.cyan)),
                      ],
                    ],
                  ),
                ),
                if (a.canDisable)
                  Switch(
                    value: a.enabled,
                    onChanged: team.canManage && !_busy
                        ? (on) => _update(a, '${a.name} is now ${on ? 'on' : 'off'}.', enabled: on)
                        : null,
                  )
                else
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 8),
                    child: Text('Always on', style: LGText.inter(size: 11, color: LGColors.green, weight: FontWeight.w700)),
                  ),
                const Icon(Icons.chevron_right_rounded, color: LGColors.textMuted),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _openAgent(AgentTeam team, AiAgent a) {
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => _AgentDetail(
        agent: a,
        canManage: team.canManage,
        performance: _performance?.byAgent[a.id],
        days: _days,
        definitions: _performance?.definitions ?? const {},
        onSave: (draft) => _save(a, draft),
      ),
    ));
  }

  void _customerContextSheet(AgentTeam team) {
    showModalBottomSheet<void>(
      context: context,
      useSafeArea: true,
      isScrollControlled: true,
      backgroundColor: LGColors.surface,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(22))),
      builder: (sheet) {
        final editable = team.canManage && !_busy;
        Widget option(String value, String title, String sub) => RadioListTile<String>(
              value: value,
              enabled: editable,
              contentPadding: EdgeInsets.zero,
              title: Text(title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
              subtitle: Text(sub, style: LGText.inter(size: 12, color: LGColors.textMuted)),
            );
        return Padding(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Returning customers', style: LGText.orbitron(size: 17)),
              const SizedBox(height: 8),
              Text('When someone chats again, should the AI remember what they told you before?',
                  style: LGText.inter(size: 13.5, height: 1.4)),
              const SizedBox(height: 8),
              RadioGroup<String>(
                groupValue: team.customerContext,
                onChanged: (v) {
                  if (!editable || v == null || v == team.customerContext) return;
                  Navigator.pop(sheet);
                  _setCustomerContext(v);
                },
                child: Column(children: [
                  option('PREFERENCES', 'Use stated and confirmed preferences', 'e.g. “prefers mornings”, as they said it or your team confirmed it'),
                  option('OFF', 'Off: treat every conversation as new', 'Nothing carries over between chats'),
                ]),
              ),
              const SizedBox(height: 6),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.shield_outlined, size: 16, color: LGColors.textMuted),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Never used: guesses, contact details, internal notes or deal values. A typed email doesn’t prove who someone is.',
                      style: LGText.inter(size: 11.5, color: LGColors.textMuted, height: 1.4),
                    ),
                  ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }

  // ── Ask ─────────────────────────────────────────────────────────────

  Widget _askTab(AgentTeam team) {
    final staff = team.staffAgents;
    if (staff.isEmpty) {
      return const Padding(
        padding: EdgeInsets.all(24),
        child: LGEmptyState(
          icon: Icons.chat_bubble_outline_rounded,
          title: 'No team agents are on',
          subtitle: 'Switch on the Business Assistant or Follow-up agent in Team to ask questions here.',
        ),
      );
    }
    final suggestions = _chatAgent == 'follow_up'
        ? const ['Who needs a follow-up today?', 'Which follow-ups are overdue?']
        : const ['How did we do this week?', 'Which leads need attention?'];
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: 8,
                children: [
                  for (final a in staff)
                    ChoiceChip(
                      label: Text(a.name),
                      selected: _chatAgent == a.id,
                      onSelected: (_) => setState(() {
                        _chatAgent = a.id;
                        _chat.clear();
                        _chatError = null;
                      }),
                    ),
                ],
              ),
              const SizedBox(height: 6),
              Text('Answers come from your records. Anything it wants to change waits for your approval.',
                  style: LGText.inter(size: 11.5, color: LGColors.textMuted, height: 1.4)),
            ],
          ),
        ),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
            children: [
              if (_chat.isEmpty) ...[
                const SizedBox(height: 24),
                Icon(Icons.forum_outlined, size: 40, color: LGColors.cyan.withValues(alpha: .7)),
                const SizedBox(height: 10),
                Text('Ask about your leads, chats or tasks', textAlign: TextAlign.center,
                    style: LGText.inter(size: 14, weight: FontWeight.w700)),
                const SizedBox(height: 12),
              ],
              Wrap(
                alignment: _chat.isEmpty ? WrapAlignment.center : WrapAlignment.start,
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
            ],
          ),
        ),
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 4, 8, 10),
            child: Row(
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
                IconButton.filled(
                  tooltip: 'Ask',
                  onPressed: _asking ? null : () => _ask(),
                  icon: const Icon(Icons.send_rounded),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  // ── Activity ────────────────────────────────────────────────────────

  Widget _activityTab(AgentTeam team) {
    final obs = _observability;
    final activity = _activity;
    Widget fold(String title, List<Widget> children, {bool open = false, String? count}) => Container(
          margin: const EdgeInsets.only(bottom: 8),
          decoration: BoxDecoration(color: LGColors.surfaceAlt, borderRadius: BorderRadius.circular(14)),
          child: ExpansionTile(
            initiallyExpanded: open,
            shape: const Border(),
            collapsedShape: const Border(),
            title: Text(title, style: LGText.inter(size: 14, weight: FontWeight.w700)),
            trailing: count == null ? null : Text(count, style: LGText.inter(size: 12, color: LGColors.textMuted)),
            childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
            expandedCrossAxisAlignment: CrossAxisAlignment.start,
            children: children,
          ),
        );
    return RefreshIndicator(
      onRefresh: _loadActivity,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
        children: [
          Text('Agent activity', style: LGText.inter(size: 16, weight: FontWeight.w800)),
          const SizedBox(height: 2),
          Text('What each agent did and why. Only decisions are kept, never messages.',
              style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          const SizedBox(height: 8),
          Wrap(
            spacing: 12,
            children: [
              DropdownButton<String>(
                value: _activityAgent,
                underline: const SizedBox.shrink(),
                items: [
                  const DropdownMenuItem(value: '', child: Text('All agents')),
                  for (final a in team.agents) DropdownMenuItem(value: a.id, child: Text(a.name)),
                ],
                onChanged: (v) {
                  setState(() => _activityAgent = v ?? '');
                  _loadActivity();
                },
              ),
              DropdownButton<int>(
                value: _activityDays,
                underline: const SizedBox.shrink(),
                items: const [
                  DropdownMenuItem(value: 1, child: Text('Last 24 hours')),
                  DropdownMenuItem(value: 7, child: Text('Last 7 days')),
                  DropdownMenuItem(value: 30, child: Text('Last 30 days')),
                ],
                onChanged: (v) {
                  setState(() => _activityDays = v ?? 7);
                  _loadActivity();
                },
              ),
            ],
          ),
          if (_activityError != null)
            Text(_activityError!, style: LGText.inter(size: 12, color: LGColors.danger)),
          if (obs != null) ...[
            const SizedBox(height: 4),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _Stat('${obs.turns}', 'AI replies'),
                for (final a in obs.agents)
                  _Stat('${a.turns}', a.avgMs == null ? a.name : '${a.name} · ${(a.avgMs! / 1000).toStringAsFixed(1)}s'),
                _Stat('${obs.customerContextTurns}', 'used customer context'),
              ],
            ),
            const SizedBox(height: 12),
            if (obs.intents.isNotEmpty)
              fold('What customers wanted', [for (final r in obs.intents) _CountRow(agentIntentLabel(r.key), r.count)],
                  open: true),
            if (obs.reasons.isNotEmpty)
              fold('Why an agent answered', [for (final r in obs.reasons) _CountRow(agentSelectionLabel(r.key), r.count)]),
            if (obs.handovers.isNotEmpty)
              fold('Handovers', [
                for (final h in obs.handovers)
                  _CountRow('${team.nameOf(h.fromAgent)} → ${team.nameOf(h.toAgent)} · ${agentHandoverReason(h.reason)}',
                      h.count),
              ], count: '${obs.handovers.fold<int>(0, (n, h) => n + h.count)}'),
            if (obs.flags.isNotEmpty)
              fold('Worth checking', [for (final r in obs.flags) _CountRow(agentFlagLabel(r.key), r.count)],
                  open: true, count: '${obs.flags.fold<int>(0, (n, r) => n + r.count)}'),
            if (obs.usage != null)
              fold('AI usage and cost', [
                _CountRow('Requests to the AI', obs.usage!.requests),
                _CountRow('Text processed (tokens)', obs.usage!.totalTokens),
                _TextRow('Estimated cost', obs.usage!.estimatedCost.isEmpty ? 'Not available'
                    : obs.usage!.estimatedCost.map((c) => '${c.currency} ${c.amount}').join(' + ')),
                if (obs.usage!.unpricedCalls > 0)
                  _TextRow('Not in the estimate', '${obs.usage!.unpricedCalls} call(s) with no known price or usage'),
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(obs.usage!.note, style: LGText.inter(size: 11, color: LGColors.textMuted, height: 1.4)),
                ),
              ]),
          ],
          fold('Turn by turn', [
            if (activity == null || activity.isEmpty)
              Text('Nothing in this period.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
            if (activity != null) ...[
              for (final t in activity.turns.take(30)) _TurnRow(turn: t, when: _ago(t.createdAt)),
              if (activity.handovers.isNotEmpty || activity.actions.isNotEmpty) const _Heading('Recent handovers and actions'),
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
          ], open: true, count: activity == null ? null : '${activity.turns.length}'),
          if (obs != null) ...[
            for (final l in obs.limitations)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(l, style: LGText.inter(size: 11, color: LGColors.textMuted, height: 1.4)),
              ),
            Text(obs.periodLabel, style: LGText.inter(size: 11, color: LGColors.textMuted)),
          ],
        ],
      ),
    );
  }
}

/// The first sentence of an agent's description: its job in a line.
String agentRole(AiAgent a) {
  final d = a.description.trim();
  final cut = d.indexOf(RegExp(r'[.:;]\s'));
  final first = cut > 20 ? d.substring(0, cut) : d;
  final role = first.replaceFirst(RegExp(r'^Restaurants:\s*'), '');
  return role.isEmpty ? role : role[0].toUpperCase() + role.substring(1);
}

IconData agentIcon(String id) => switch (id) {
  'receptionist' => Icons.support_agent_rounded,
  'sales' => Icons.sell_rounded,
  'support' => Icons.build_circle_rounded,
  'booking' || 'reservations' => Icons.event_available_rounded,
  'follow_up' => Icons.alarm_rounded,
  'business_assistant' || 'assistant' => Icons.insights_rounded,
  _ => Icons.smart_toy_rounded,
};

class _AgentAvatar extends StatelessWidget {
  const _AgentAvatar(this.agent, {required this.enabled, this.size = 42});
  final AiAgent agent;
  final bool enabled;
  final double size;
  @override
  Widget build(BuildContext context) => Container(
    width: size,
    height: size,
    decoration: BoxDecoration(
      gradient: enabled ? LGColors.accentGradient : null,
      color: enabled ? null : Colors.white.withValues(alpha: .06),
      borderRadius: BorderRadius.circular(size * .3),
    ),
    child: Icon(agentIcon(agent.id), size: size * .5, color: enabled ? Colors.white : LGColors.textMuted),
  );
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8, top: 4),
    child: Text(text.toUpperCase(),
        style: LGText.inter(size: 11, weight: FontWeight.w800, color: LGColors.textMuted).copyWith(letterSpacing: 1.4)),
  );
}

class _SettingRow extends StatelessWidget {
  const _SettingRow({required this.icon, required this.title, required this.value, required this.onTap});
  final IconData icon;
  final String title, value;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => Material(
    color: LGColors.surfaceAlt,
    borderRadius: BorderRadius.circular(16),
    child: ListTile(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      leading: Icon(icon, color: LGColors.cyan),
      title: Text(title, style: LGText.inter(size: 14, weight: FontWeight.w700)),
      subtitle: Text(value, style: LGText.inter(size: 12, color: LGColors.textMuted)),
      trailing: const Icon(Icons.chevron_right_rounded, color: LGColors.textMuted),
      onTap: onTap,
    ),
  );
}

/// How the agents share a conversation, as a picture.
class _HowItWorks extends StatelessWidget {
  const _HowItWorks({required this.businessName});
  final String businessName;
  @override
  Widget build(BuildContext context) {
    Widget step(IconData icon, String title, String sub) => Expanded(
          child: Column(
            children: [
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(color: LGColors.cyan.withValues(alpha: .12), shape: BoxShape.circle),
                child: Icon(icon, size: 20, color: LGColors.cyan),
              ),
              const SizedBox(height: 6),
              Text(title, textAlign: TextAlign.center, style: LGText.inter(size: 12, weight: FontWeight.w700)),
              Text(sub, textAlign: TextAlign.center,
                  style: LGText.inter(size: 10.5, color: LGColors.textMuted, height: 1.3)),
            ],
          ),
        );
    const arrow = Padding(
      padding: EdgeInsets.only(top: 12),
      child: Icon(Icons.arrow_forward_rounded, size: 16, color: LGColors.textMuted),
    );
    return Container(
      padding: const EdgeInsets.fromLTRB(10, 14, 10, 12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: LGColors.border),
        gradient: LinearGradient(colors: [LGColors.cyan.withValues(alpha: .06), LGColors.purple.withValues(alpha: .06)]),
      ),
      child: Column(
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              step(Icons.support_agent_rounded, 'Receptionist', 'greets everyone'),
              arrow,
              step(Icons.swap_horiz_rounded, 'Specialist', 'sells, fixes or books'),
              arrow,
              step(Icons.groups_rounded, 'Your team', 'when AI can’t help'),
            ],
          ),
          const SizedBox(height: 10),
          Text('All in one chat. Customers only see $businessName.',
              textAlign: TextAlign.center, style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
        ],
      ),
    );
  }
}

/// One agent: what it does, how it did, and what it may do.
class _AgentDetail extends StatefulWidget {
  const _AgentDetail({
    required this.agent,
    required this.canManage,
    required this.performance,
    required this.days,
    required this.definitions,
    required this.onSave,
  });
  final AiAgent agent;
  final bool canManage;
  final AgentPerformanceRow? performance;
  final int days;
  final Map<String, String> definitions;
  final Future<bool> Function(_Draft draft) onSave;

  @override
  State<_AgentDetail> createState() => _AgentDetailState();
}

class _AgentDetailState extends State<_AgentDetail> {
  bool _saving = false;
  // This page's own copy of the form, so a reload of the team list
  // underneath never pulls it away mid-edit.
  late final _Draft _draft = _Draft(widget.agent);

  @override
  void dispose() {
    _draft.instructions.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    final ok = await widget.onSave(_draft);
    if (!mounted) return;
    setState(() => _saving = false);
    if (ok) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.agent, d = _draft, perf = widget.performance, can = widget.canManage;
    Widget section(String title, String? hint, List<Widget> children) => Padding(
          padding: const EdgeInsets.only(top: 22),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: LGText.inter(size: 15, weight: FontWeight.w800)),
              if (hint != null) ...[
                const SizedBox(height: 2),
                Text(hint, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.35)),
              ],
              const SizedBox(height: 8),
              ...children,
            ],
          ),
        );
    return Scaffold(
      appBar: AppBar(title: Text(a.name)),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        children: [
          Row(
            children: [
              _AgentAvatar(a, enabled: a.enabled, size: 52),
              const SizedBox(width: 14),
              Expanded(
                child: Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    _Pill(a.enabled ? 'On' : 'Off', a.enabled ? LGColors.green : LGColors.textMuted),
                    _Pill(a.forCustomers ? 'Talks to customers' : 'Works for your team', LGColors.textMuted),
                    if (a.recommended) const _Pill('Recommended for you', LGColors.cyan),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Text(a.description, style: LGText.inter(size: 14, height: 1.45)),
          if (!a.canDisable)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text('Always on · pause it from Chat bots', style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
            ),
          if (perf != null)
            section('Results', 'Last ${widget.days} days', [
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
                  if (perf.aiRequests != null) _Stat('${perf.aiRequests}', 'AI requests'),
                ],
              ),
              if (perf.forCustomers && (widget.definitions['resolved'] ?? '').isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('“Resolved by AI”: ${widget.definitions['resolved']}',
                      style: LGText.inter(size: 11, color: LGColors.textMuted, height: 1.4)),
                ),
            ]),
          section('Its job', null, [
            for (final o in a.objectives)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Padding(
                      padding: EdgeInsets.only(top: 2),
                      child: Icon(Icons.check_circle_outline_rounded, size: 16, color: LGColors.cyan),
                    ),
                    const SizedBox(width: 8),
                    Expanded(child: Text(o, style: LGText.inter(size: 13, height: 1.4))),
                  ],
                ),
              ),
            if (a.industryGuidance.isNotEmpty)
              Text(a.industryGuidance, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
          ]),
          section('Your instructions', 'Tone, what to mention, what to avoid. Safety rules always apply.', [
            TextField(
              controller: d.instructions,
              enabled: can,
              minLines: 3,
              maxLines: 6,
              maxLength: a.maxInstructions,
              decoration: const InputDecoration(hintText: 'e.g. Mention our lunch special. Never discuss discounts.'),
            ),
          ]),
          section('What it may do', a.tools.isEmpty ? null : 'Tick what this agent is allowed to do for you.', [
            if (a.tools.isEmpty)
              Text('This agent only answers; it takes no actions.',
                  style: LGText.inter(size: 12.5, color: LGColors.textMuted)),
            for (final t in a.tools)
              CheckboxListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                value: d.tools.contains(t.id),
                title: Text(t.name),
                subtitle: t.needsApproval ? const Text('Waits for your OK first') : null,
                onChanged: can ? (v) => setState(() => v == true ? d.tools.add(t.id) : d.tools.remove(t.id)) : null,
              ),
          ]),
          if (a.escalation.isNotEmpty)
            section('When it hands over to your team', 'The chat goes to a person in these cases.', [
              for (final r in a.escalation)
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  value: d.escalation[r.id] ?? r.enabled,
                  title: Text(r.locked ? '${r.label} (always)' : r.label),
                  subtitle: r.description.isEmpty ? null : Text(r.description),
                  onChanged: can && !r.locked ? (v) => setState(() => d.escalation[r.id] = v) : null,
                ),
            ]),
        ],
      ),
      bottomNavigationBar: !can
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: FilledButton(
                  onPressed: _saving ? null : _save,
                  child: Text(_saving ? 'Saving…' : 'Save ${a.name}'),
                ),
              ),
            ),
    );
  }
}

class _CountRow extends StatelessWidget {
  final String label;
  final int count;
  const _CountRow(this.label, this.count);
  @override
  Widget build(BuildContext context) => _TextRow(label, '$count');
}

class _TextRow extends StatelessWidget {
  final String label;
  final String value;
  const _TextRow(this.label, this.value);
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 4),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(child: Text(label, style: LGText.inter(size: 13))),
        const SizedBox(width: 8),
        Flexible(child: Text(value, textAlign: TextAlign.right, style: LGText.inter(size: 13, weight: FontWeight.w600))),
      ],
    ),
  );
}

class _TurnRow extends StatelessWidget {
  final AgentTurn turn;
  final String when;
  const _TurnRow({required this.turn, required this.when});
  @override
  Widget build(BuildContext context) {
    final t = turn;
    final what = t.kind == 'STAFF'
        ? 'answered ${t.askedBy.isEmpty ? 'a team member' : t.askedBy}'
        : [
            if (t.intent.isNotEmpty)
              '${agentIntentLabel(t.intent)}${t.intentConfidence == null ? '' : ' (${(t.intentConfidence! * 100).round()}% sure)'}',
            agentSelectionLabel(t.selection),
            agentHandoverReason(t.outcome),
          ].join(' · ');
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(t.kind == 'STAFF' ? Icons.badge_outlined : Icons.chat_bubble_outline_rounded,
                  size: 16, color: LGColors.textMuted),
              const SizedBox(width: 8),
              Expanded(
                child: Text('${t.agentName}: $what${t.location.isEmpty ? '' : ' · ${t.location}'}',
                    style: LGText.inter(size: 13, height: 1.35)),
              ),
              const SizedBox(width: 6),
              Text(when, style: LGText.inter(size: 11, color: LGColors.textMuted)),
            ],
          ),
          if (t.tools.isNotEmpty || t.flags.isNotEmpty || t.customerContextUsed)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 4),
              child: Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  for (final x in t.tools)
                    _Pill('${x.tool.replaceAll('_', ' ')}${x.byRules ? ' · rules' : ''}', aiActionStatusColor(x.status)),
                  if (t.customerContextUsed) const _Pill('returning customer', LGColors.textMuted),
                  for (final f in t.flags) _Pill(agentFlagLabel(f), LGColors.warning),
                ],
              ),
            ),
        ],
      ),
    );
  }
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
                  '${f.summary.isEmpty ? f.tool : f.summary}'
                  '${f.scope.isEmpty || f.scope == 'the whole business' ? '' : ' (${f.scope})'}',
                  style: LGText.inter(size: 11, color: LGColors.textMuted),
                ),
              ),
            if (turn.unverified.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  '⚠ ${turn.unverified.join(', ')} ${turn.unverified.length == 1 ? 'was' : 'were'} not found in the '
                  'records the agent looked at. Check before relying on ${turn.unverified.length == 1 ? 'it' : 'them'}.',
                  style: LGText.inter(size: 11, color: LGColors.warning, height: 1.35),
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
