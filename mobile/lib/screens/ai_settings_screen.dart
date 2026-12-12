// AI providers (Milestone 3): the mobile equivalent of the web dashboard's
// Settings → AI providers tab. Same Django endpoints and rules - which
// provider answers, model selection, fallback and permissions are all
// decided on the server; this screen only shows them and sends an owner's
// or admin's choices. No credential ever reaches the app.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../widgets/page_help.dart';

Color aiProviderStatusColor(String status) => switch (status) {
  'available' => LGColors.green,
  'not_approved' => LGColors.warning,
  'temporarily_unavailable' => LGColors.danger,
  _ => LGColors.textMuted,
};

String _errorText(Object e, String fallback) => e is ApiException ? e.message : fallback;

String _tokens(int count) => count >= 1000000
    ? '${(count / 1000000).toStringAsFixed(1)}M'
    : count >= 1000
        ? '${(count / 1000).toStringAsFixed(1)}K'
        : '$count';

class AiSettingsScreen extends StatefulWidget {
  final int businessId;
  final String businessName;
  const AiSettingsScreen({super.key, required this.businessId, required this.businessName});

  @override
  State<AiSettingsScreen> createState() => _AiSettingsScreenState();
}

class _AiSettingsScreenState extends State<AiSettingsScreen> {
  final _api = DashboardApi.instance;
  AiSettings? _settings;
  AiUsageReport? _usage;
  String? _error;
  bool _busy = false;
  int _days = 30;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final results = await Future.wait([
        _api.aiSettings(widget.businessId),
        _api.aiUsage(widget.businessId, days: _days),
      ]);
      if (!mounted) return;
      setState(() {
        _settings = results[0] as AiSettings;
        _usage = results[1] as AiUsageReport;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not load AI settings.'));
    }
  }

  Future<void> _changeDays(int days) async {
    setState(() => _days = days);
    try {
      final usage = await _api.aiUsage(widget.businessId, days: days);
      if (mounted) setState(() => _usage = usage);
    } catch (e) {
      _toast(_errorText(e, 'Could not load AI activity.'));
    }
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _save(Future<AiSettings> Function() request, String message) async {
    setState(() => _busy = true);
    try {
      final settings = await request();
      if (!mounted) return;
      setState(() => _settings = settings);
      _toast(message);
    } catch (e) {
      _toast(_errorText(e, 'Could not save the AI settings.'));
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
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

  Future<void> _setApproval(AiProviderInfo provider, bool? approved) async {
    if (approved == true && provider.requiresExplicitApproval) {
      final ok = await _confirm(
        'Allow ${provider.name}?',
        '${provider.name} will be able to process ${widget.businessName}’s customer conversations and business information.',
        'Allow',
      );
      if (!ok) return;
    }
    if (approved == false) {
      final ok = await _confirm('Stop using ${provider.name}?',
          'LeadGenius will use your other allowed services for ${widget.businessName}.', 'Block');
      if (!ok) return;
    }
    final message = approved == null
        ? '${provider.name} now follows the LeadGenius default.'
        : '${provider.name} ${approved ? 'allowed' : 'blocked'}.';
    await _save(() => _api.setAiProviderApproval(widget.businessId, provider.id, approved), message);
  }

  Future<void> _chooseModel(AiTaskSetting task) async {
    final settings = _settings!;
    const defaultChoice = '__default__';
    final choice = await showModalBottomSheet<String>(
      context: context,
      backgroundColor: LGColors.surface,
      isScrollControlled: true,
      useSafeArea: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (context) => SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(task.label, style: LGText.inter(size: 17, weight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text('Only services you allow are listed.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
              const SizedBox(height: 8),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(task.preference == null ? Icons.radio_button_checked : Icons.radio_button_off,
                    color: LGColors.cyan),
                title: const Text('LeadGenius default'),
                subtitle: const Text('Recommended'),
                onTap: () => Navigator.pop(context, defaultChoice),
              ),
              for (final m in settings.selectableModels)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(task.preference?.id == m.id ? Icons.radio_button_checked : Icons.radio_button_off,
                      color: LGColors.cyan),
                  title: Text('${m.name} (${settings.providerName(m.provider)})'),
                  subtitle: Text(m.priced
                      ? '\$${m.inputPrice} in / \$${m.outputPrice} out per million tokens'
                      : 'Price not published'),
                  onTap: () => Navigator.pop(context, m.id),
                ),
            ],
          ),
        ),
      ),
    );
    if (choice == null) return;
    if (choice == defaultChoice) {
      if (task.preference == null) return;
      await _save(() => _api.setAiTaskModel(widget.businessId, task.id, null), '${task.label} uses the default again.');
    } else if (choice != task.preference?.id) {
      await _save(() => _api.setAiTaskModel(widget.businessId, task.id, choice), '${task.label} updated.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final settings = _settings;
    return Scaffold(
      appBar: AppBar(title: const Text('AI services'), actions: const [PageHelpButton('ai_services')]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
          children: [
            Text(
              'Choose which AI services may handle ${widget.businessName}’s conversations and information. '
              'LeadGenius picks the right one for each job and switches automatically when one is unavailable '
              '— only ever to services you allow.',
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
              const _Card(child: Text('Loading AI settings…'))
            else ...[
              if (!settings.canManage) ...[
                Row(
                  children: [
                    const Icon(Icons.lock_outline_rounded, size: 16, color: LGColors.textMuted),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text('Only the business owner or an admin can change these settings.',
                          style: LGText.inter(size: 12, color: LGColors.textMuted)),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
              ],
              _usageCard(),
              const SizedBox(height: 14),
              _providersCard(settings),
              const SizedBox(height: 14),
              _tasksCard(settings),
              if (settings.recentChanges.isNotEmpty) ...[
                const SizedBox(height: 14),
                _changesCard(settings),
              ],
            ],
          ],
        ),
      ),
    );
  }

  Widget _usageCard() {
    final usage = _usage;
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('AI activity', style: LGText.inter(size: 15, weight: FontWeight.w700))),
              DropdownButton<int>(
                value: _days,
                underline: const SizedBox.shrink(),
                items: const [7, 30, 90]
                    .map((d) => DropdownMenuItem(value: d, child: Text('$d days')))
                    .toList(),
                onChanged: (d) => d == null ? null : _changeDays(d),
              ),
            ],
          ),
          if (usage == null)
            Text('Loading…', style: LGText.inter(size: 12, color: LGColors.textMuted))
          else ...[
            const SizedBox(height: 8),
            LayoutBuilder(builder: (context, constraints) {
              final width = (constraints.maxWidth - 10) / 2;
              return Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  _Stat(width: width, label: 'AI requests', value: '${usage.requests}',
                      note: usage.failedRequests > 0 ? '${usage.failedRequests} couldn’t be answered by AI' : 'All answered'),
                  _Stat(width: width, label: 'Estimated spend', value: formatAiCost(usage.estimatedCost),
                      note: usage.unpricedAttempts > 0 ? '${usage.unpricedAttempts} not priced' : 'Published prices'),
                  _Stat(width: width, label: 'Average response',
                      value: usage.avgLatencyMs == null ? '—' : '${(usage.avgLatencyMs! / 1000).toStringAsFixed(1)}s',
                      note: usage.fallbackAnswers > 0 ? '${usage.fallbackAnswers} by a backup' : 'No backups needed'),
                  _Stat(width: width, label: 'Words processed', value: _tokens(usage.totalTokens), note: 'tokens in and out'),
                ],
              );
            }),
            if (usage.byTask.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('By job', style: LGText.inter(size: 12, weight: FontWeight.w600, color: LGColors.textMuted)),
              for (final row in usage.byTask) _UsageRow(row: row),
            ],
          ],
        ],
      ),
    );
  }

  Widget _providersCard(AiSettings settings) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Services', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        for (final p in settings.providers) ...[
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
                        Text(p.name, style: LGText.inter(size: 14, weight: FontWeight.w700)),
                        LGStatusPill(
                          label: p.statusLabel,
                          color: aiProviderStatusColor(p.status),
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          fontSize: 10,
                        ),
                        if (p.requiresExplicitApproval)
                          const LGStatusPill(
                            label: 'Needs your approval',
                            color: LGColors.textMuted,
                            padding: EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                            fontSize: 10,
                          ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${p.description} ${p.approved ? (p.approvedByBusiness ? 'Approved by your team.' : 'Allowed by default.') : (p.approvedByBusiness ? 'Blocked by your team.' : 'Not approved.')}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4),
                    ),
                    if (!p.configured)
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text('Not connected to LeadGenius yet.',
                            style: LGText.inter(size: 12, color: LGColors.textMuted)),
                      ),
                  ],
                ),
              ),
              if (settings.canManage)
                PopupMenuButton<String>(
                  tooltip: 'Change ${p.name}',
                  enabled: !_busy,
                  onSelected: (value) => _setApproval(p, switch (value) { 'allow' => true, 'block' => false, _ => null }),
                  itemBuilder: (_) => [
                    if (!p.approved) const PopupMenuItem(value: 'allow', child: Text('Allow')),
                    if (p.approved) const PopupMenuItem(value: 'block', child: Text('Block')),
                    if (p.approvedByBusiness) const PopupMenuItem(value: 'default', child: Text('Use default')),
                  ],
                ),
            ],
          ),
        ],
      ],
    ),
  );

  Widget _tasksCard(AiSettings settings) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Which model does each job', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        const SizedBox(height: 4),
        Text('Fast models for simple questions, stronger ones for complex questions.',
            style: LGText.inter(size: 12, color: LGColors.textMuted)),
        for (final t in settings.tasks) ...[
          const Divider(height: 22, color: LGColors.border),
          InkWell(
            onTap: settings.canManage && !_busy ? () => _chooseModel(t) : null,
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(t.label, style: LGText.inter(size: 14, weight: FontWeight.w600)),
                      const SizedBox(height: 3),
                      Text(
                        t.active == null
                            ? 'No allowed service can do this right now — customers are passed to your team.'
                            : 'Uses ${t.active!.name} (${settings.providerName(t.active!.provider)})'
                                '${t.fallbacks.isEmpty ? '' : ', with ${t.fallbacks.length} backup${t.fallbacks.length == 1 ? '' : 's'}'}',
                        style: LGText.inter(
                            size: 12, color: t.active == null ? LGColors.danger : LGColors.textMuted, height: 1.4),
                      ),
                      if (t.preference != null && !t.preferenceInUse)
                        Text('Your choice, ${t.preference!.name}, isn’t available, so the default is used.',
                            style: LGText.inter(size: 12, color: LGColors.warning, height: 1.4)),
                    ],
                  ),
                ),
                if (settings.canManage) const Icon(Icons.chevron_right_rounded, color: LGColors.textMuted),
              ],
            ),
          ),
        ],
      ],
    ),
  );

  Widget _changesCard(AiSettings settings) => _Card(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Recent changes', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        for (final c in settings.recentChanges)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(
              '${c.label}'
              '${c.provider != null ? ': ${settings.providerName(c.provider!)}' : ''}'
              '${c.task != null ? ' for ${settings.taskLabel(c.task!)}' : ''}'
              ' · ${c.userName.isEmpty ? 'Someone' : c.userName}',
              style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4),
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

class _Stat extends StatelessWidget {
  final double width;
  final String label;
  final String value;
  final String note;
  const _Stat({required this.width, required this.label, required this.value, required this.note});
  @override
  Widget build(BuildContext context) => Container(
    width: width,
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      border: Border.all(color: LGColors.border),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: LGText.inter(size: 11, color: LGColors.textMuted)),
        const SizedBox(height: 4),
        Text(value, style: LGText.inter(size: 18, weight: FontWeight.w700)),
        const SizedBox(height: 2),
        Text(note, style: LGText.inter(size: 10, color: LGColors.textMuted)),
      ],
    ),
  );
}

class _UsageRow extends StatelessWidget {
  final AiUsageRow row;
  const _UsageRow({required this.row});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 6),
    child: Row(
      children: [
        Expanded(child: Text(row.label, style: LGText.inter(size: 12))),
        Text(
          '${row.requests} · ${formatAiCost(row.cost)}${row.failed > 0 ? ' · ${row.failed} failed' : ''}',
          style: LGText.inter(size: 12, color: row.failed > 0 ? LGColors.warning : LGColors.textMuted),
        ),
      ],
    ),
  );
}
