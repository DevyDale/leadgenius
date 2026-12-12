// Knowledge Centre (Milestone 2): the mobile equivalent of the web
// dashboard's Knowledge Centre. Same Django endpoints, same rules - all
// validation, permissions and trust decisions stay on the server; this
// screen only shows them and sends the owner's choices.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import '../services/guide.dart';

Color knowledgeTrustColor(String trust) => switch (trust) {
  'VERIFIED' => LGColors.green,
  'AWAITING_VERIFICATION' => LGColors.cyan,
  'OUTDATED' => LGColors.warning,
  'CONFLICTING' => LGColors.danger,
  _ => LGColors.textMuted,
};

class KnowledgeTrustPill extends StatelessWidget {
  final String trust;
  const KnowledgeTrustPill(this.trust, {super.key});
  @override
  Widget build(BuildContext context) => LGStatusPill(
    label: knowledgeTrustLabel(trust),
    color: knowledgeTrustColor(trust),
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
    fontSize: 10,
  );
}

void _toast(BuildContext context, String message) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
}

String _errorText(Object e, String fallback) => e is ApiException ? e.message : fallback;

/// Summary, unanswered questions, conflicts and business information for
/// one business. Reloads when [onChanged] makes the parent bump its key.
class KnowledgeCentrePanel extends StatefulWidget {
  final int businessId;
  final VoidCallback onChanged;
  const KnowledgeCentrePanel({super.key, required this.businessId, required this.onChanged});

  @override
  State<KnowledgeCentrePanel> createState() => _KnowledgeCentrePanelState();
}

class _KnowledgeCentrePanelState extends State<KnowledgeCentrePanel> {
  final _api = DashboardApi.instance;
  KnowledgeCentreSummary? _summary;
  List<KnowledgeGap> _gaps = const [];
  List<KnowledgeConflict> _conflicts = const [];
  List<KnowledgeEntry> _entries = const [];
  bool _loading = true;
  String? _error;
  String _filter = '';
  final Set<String> _busy = {};

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final results = await Future.wait([
        _api.knowledgeCentre(widget.businessId),
        _api.knowledgeGaps(widget.businessId),
        _api.knowledgeConflicts(widget.businessId),
        _api.knowledgeEntries(widget.businessId),
      ]);
      if (!mounted) return;
      setState(() {
        _summary = results[0] as KnowledgeCentreSummary;
        _gaps = results[1] as List<KnowledgeGap>;
        _conflicts = results[2] as List<KnowledgeConflict>;
        _entries = results[3] as List<KnowledgeEntry>;
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = _errorText(e, 'Could not load the Knowledge Centre.');
          _loading = false;
        });
      }
    }
  }

  bool get _canCurate => _summary?.canCurate ?? false;

  /// Runs an action keyed for a per-item spinner, then reloads everything.
  Future<void> _run(String key, Future<void> Function() action, String success) async {
    setState(() => _busy.add(key));
    try {
      await action();
      if (!mounted) return;
      _toast(context, success);
      widget.onChanged();
    } catch (e) {
      if (mounted) _toast(context, _errorText(e, 'Something went wrong. Please try again.'));
    } finally {
      if (mounted) setState(() => _busy.remove(key));
    }
  }

  // ── Actions ──────────────────────────────────────────────────────────

  Future<void> _answerGap(KnowledgeGap gap) async {
    final result = await showModalBottomSheet<({String answer, bool verify})>(
      context: context,
      isScrollControlled: true,
      backgroundColor: LGColors.surface,
      builder: (_) => _AnswerSheet(question: gap.question, canVerify: _canCurate),
    );
    if (result == null || !mounted) return;
    await _run(
      'gap-${gap.id}',
      () => _api.answerKnowledgeGap(
        widget.businessId,
        gap.id,
        result.answer,
        verify: _canCurate ? result.verify : null,
      ),
      'Answer saved. Your receptionist will use it from now on.',
    );
  }

  Future<void> _resolveConflict(KnowledgeConflict c, String resolution) async {
    var answer = '';
    if (resolution == 'NEW_ANSWER') {
      final text = await _askText(
        title: 'Enter the correct information',
        hint: c.kind == 'HOURS' ? 'e.g. On Saturday we open 9am to 2pm.' : 'e.g. A sourdough loaf costs UGX 15,000.',
      );
      if (text == null || !mounted) return;
      answer = text;
    }
    await _run(
      'conflict-${c.id}',
      () => _api.resolveKnowledgeConflict(widget.businessId, c.id, resolution, answer: answer),
      resolution == 'DISMISSED' ? 'Dismissed.' : 'Thanks — your AI will use the information you chose.',
    );
  }

  Future<String?> _askText({required String title, required String hint}) {
    final controller = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: LGColors.surface,
        title: Text(title, style: LGText.inter(size: 16, weight: FontWeight.w700)),
        content: TextField(
          controller: controller,
          autofocus: true,
          minLines: 2,
          maxLines: 5,
          maxLength: 20000,
          decoration: InputDecoration(hintText: hint),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          TextButton(
            onPressed: () {
              final text = controller.text.trim();
              if (text.isNotEmpty) Navigator.pop(ctx, text);
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );
  }

  Future<void> _openEntry([KnowledgeEntry? entry]) async {
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => KnowledgeEntryFormScreen(
          businessId: widget.businessId,
          entry: entry,
          canVerify: _canCurate,
        ),
      ),
    );
    if (saved == true) widget.onChanged();
  }

  Future<void> _entryAction(KnowledgeEntry e, String action) async {
    switch (action) {
      case 'edit':
        await _openEntry(e);
      case 'verify':
        await _run('entry-${e.id}', () => _api.verifyKnowledgeSource(widget.businessId, e.sourceId),
            'Marked as verified. Your AI will prefer this information.');
      case 'unverify':
        await _run('entry-${e.id}',
            () => _api.verifyKnowledgeSource(widget.businessId, e.sourceId, verified: false), 'Verification removed.');
      case 'outdated':
        await _run('entry-${e.id}', () => _api.markKnowledgeSourceOutdated(widget.businessId, e.sourceId),
            'Marked as possibly outdated.');
      case 'retry':
        await _run('entry-${e.id}', () => _api.reindexKnowledgeSource(widget.businessId, e.sourceId),
            'Trying again…');
      case 'delete':
        final ok = await showDialog<bool>(
          context: context,
          builder: (ctx) => AlertDialog(
            backgroundColor: LGColors.surface,
            title: const Text('Remove this information?'),
            content: Text('“${e.title}” will no longer be used by your AI.'),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
              TextButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: const Text('Remove', style: TextStyle(color: LGColors.danger)),
              ),
            ],
          ),
        );
        if (ok == true) {
          await _run('entry-${e.id}', () => _api.deleteKnowledgeEntry(widget.businessId, e.id), 'Removed.');
        }
    }
  }

  Future<void> _editPolicy() async {
    final summary = _summary;
    if (summary == null) return;
    final result = await showDialog<({int days, bool prefer})>(
      context: context,
      builder: (_) => _PolicyDialog(reviewDays: summary.reviewDays, preferVerified: summary.preferVerified),
    );
    if (result == null || !mounted) return;
    await _run(
      'policy',
      () => _api.updateKnowledgePolicy(widget.businessId, reviewDays: result.days, preferVerified: result.prefer),
      'Settings saved.',
    );
  }

  // ── Build ────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    if (_loading) {
      // Static on purpose (like the other knowledge sections): an endless
      // animation here would keep the whole screen from ever settling.
      return _Card(
        child: Row(
          children: [
            const Icon(Icons.fact_check_rounded, color: LGColors.textMuted),
            const SizedBox(width: 10),
            Expanded(
              child: Text('Loading your Knowledge Centre…', style: LGText.inter(size: 13, color: LGColors.textMuted)),
            ),
          ],
        ),
      );
    }
    if (_error != null) {
      return _Card(
        child: Row(
          children: [
            const Icon(Icons.error_outline_rounded, color: LGColors.danger),
            const SizedBox(width: 10),
            Expanded(child: Text(_error!, style: LGText.inter(size: 13))),
            TextButton(
              onPressed: () {
                setState(() => _loading = true);
                _load();
              },
              child: const Text('Retry'),
            ),
          ],
        ),
      );
    }
    final summary = _summary!;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _summaryCard(summary),
        if (_gaps.isNotEmpty) ...[const SizedBox(height: 12), _gapsCard()],
        if (_conflicts.isNotEmpty) ...[const SizedBox(height: 12), _conflictsCard()],
        const SizedBox(height: 12),
        _entriesCard(),
      ],
    );
  }

  Widget _summaryCard(KnowledgeCentreSummary s) {
    final todo = s.unansweredQuestions + s.openConflicts;
    final headline = todo > 0
        ? '$todo thing${todo == 1 ? '' : 's'} need${todo == 1 ? 's' : ''} your attention so your AI can answer customers correctly.'
        : (s.needsAttention > 0
              ? 'Your AI is answering from your information. A few items could use a quick check.'
              : 'Everything your AI knows is up to date.');
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const LGIconBadge(icon: Icons.fact_check_rounded, size: 28),
              const SizedBox(width: 10),
              Expanded(child: Text('Knowledge Centre', style: LGText.inter(size: 15, weight: FontWeight.w700))),
              if (s.canCurate)
                IconButton(
                  tooltip: 'Trust settings',
                  onPressed: _busy.contains('policy') ? null : _editPolicy,
                  icon: const Icon(Icons.tune_rounded, color: LGColors.textMuted),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(headline, style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.4)),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (s.unansweredQuestions > 0)
                _CountChip(
                  count: s.unansweredQuestions,
                  label: 'question${s.unansweredQuestions == 1 ? '' : 's'} your AI couldn’t answer',
                  color: LGColors.warning,
                ),
              if (s.openConflicts > 0)
                _CountChip(count: s.openConflicts, label: 'disagreeing', color: LGColors.danger),
              if (s.trustCount('AWAITING_VERIFICATION') > 0)
                _CountChip(
                  count: s.trustCount('AWAITING_VERIFICATION'),
                  label: 'awaiting verification',
                  color: LGColors.cyan,
                  onTap: () => setState(() => _filter = 'AWAITING_VERIFICATION'),
                ),
              if (s.trustCount('OUTDATED') > 0)
                _CountChip(
                  count: s.trustCount('OUTDATED'),
                  label: 'possibly outdated',
                  color: LGColors.warning,
                  onTap: () => setState(() => _filter = 'OUTDATED'),
                ),
              _CountChip(count: s.trustCount('VERIFIED'), label: 'verified', color: LGColors.green),
            ],
          ),
        ],
      ),
    );
  }

  Widget _gapsCard() {
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _SectionTitle(
            icon: Icons.help_outline_rounded,
            color: LGColors.warning,
            title: 'Questions your AI couldn’t answer',
            subtitle: 'Answer once and your receptionist uses it from then on.',
          ),
          for (final gap in _gaps)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('“${gap.question}”', style: LGText.inter(size: 13, weight: FontWeight.w600)),
                        const SizedBox(height: 2),
                        Text(
                          '${gap.occurrenceCount} customer${gap.occurrenceCount == 1 ? '' : 's'} asked',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                  if (_busy.contains('gap-${gap.id}'))
                    const Padding(
                      padding: EdgeInsets.all(12),
                      child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    )
                  else ...[
                    TextButton(onPressed: () => _answerGap(gap), child: const Text('Answer')),
                    IconButton(
                      tooltip: 'Dismiss',
                      icon: const Icon(Icons.close_rounded, size: 18, color: LGColors.textMuted),
                      onPressed: () => _run(
                        'gap-${gap.id}',
                        () => _api.resolveKnowledgeGap(widget.businessId, gap.id),
                        'Dismissed.',
                      ),
                    ),
                  ],
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _conflictsCard() {
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _SectionTitle(
            icon: Icons.compare_arrows_rounded,
            color: LGColors.danger,
            title: 'Information that disagrees',
            subtitle: 'Until you choose, your receptionist gives both answers and offers your team.',
          ),
          for (final c in _conflicts) ...[
            const SizedBox(height: 14),
            Text(c.headline, style: LGText.inter(size: 13, weight: FontWeight.w700)),
            for (final (side, key) in [(c.a, 'KEEP_A'), (c.b, 'KEEP_B')])
              Container(
                margin: const EdgeInsets.only(top: 8),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  border: Border.all(color: LGColors.border),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(side.displayName, style: LGText.inter(size: 11, color: LGColors.textMuted)),
                    const SizedBox(height: 4),
                    Text('“${side.excerpt}”', style: LGText.inter(size: 13)),
                    if (_canCurate)
                      Align(
                        alignment: Alignment.centerLeft,
                        child: TextButton.icon(
                          onPressed: _busy.contains('conflict-${c.id}') ? null : () => _resolveConflict(c, key),
                          icon: const Icon(Icons.check_rounded, size: 16),
                          label: const Text('This is correct'),
                        ),
                      ),
                  ],
                ),
              ),
            if (_canCurate)
              Wrap(
                spacing: 4,
                children: [
                  TextButton(
                    onPressed: _busy.contains('conflict-${c.id}') ? null : () => _resolveConflict(c, 'NEW_ANSWER'),
                    child: const Text('Neither — enter it'),
                  ),
                  TextButton(
                    onPressed: _busy.contains('conflict-${c.id}') ? null : () => _resolveConflict(c, 'DISMISSED'),
                    child: const Text('Not a real conflict'),
                  ),
                ],
              )
            else
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  'Ask the business owner or an admin to choose the correct information.',
                  style: LGText.inter(size: 11, color: LGColors.textMuted),
                ),
              ),
          ],
        ],
      ),
    );
  }

  Widget _entriesCard() {
    final present = _entries.map((e) => e.kind).toSet();
    final filters = <(String, String)>[
      ('', 'All (${_entries.length})'),
      for (final k in knowledgeEntryKinds.entries)
        if (present.contains(k.key)) (k.key, k.value),
      if (_entries.any((e) => e.trust == 'AWAITING_VERIFICATION')) ('AWAITING_VERIFICATION', 'Awaiting verification'),
      if (_entries.any((e) => e.trust == 'OUTDATED')) ('OUTDATED', 'Possibly outdated'),
    ];
    final visible = _filter.isEmpty
        ? _entries
        : _entries.where((e) => e.kind == _filter || e.trust == _filter).toList();
    return _Card(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: _SectionTitle(
                  icon: Icons.storefront_rounded,
                  color: LGColors.cyan,
                  title: 'Business information',
                  subtitle: 'FAQs, prices, hours, delivery and policies. Verified information is used first.',
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          GuideTarget(
            'knowledge.add',
            child: SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: () => _openEntry(),
                icon: const Icon(Icons.add_rounded),
                label: const Text('Add information'),
              ),
            ),
          ),
          if (_entries.isNotEmpty) ...[
            const SizedBox(height: 10),
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final (value, label) in filters)
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: ChoiceChip(
                        label: Text(label, style: LGText.inter(size: 11)),
                        selected: _filter == value,
                        onSelected: (_) => setState(() => _filter = value),
                      ),
                    ),
                ],
              ),
            ),
          ],
          if (_entries.isEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(
                'Nothing added yet. Start with what customers ask most — opening hours, prices and delivery.',
                style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4),
              ),
            )
          else if (visible.isEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: TextButton(onPressed: () => setState(() => _filter = ''), child: const Text('Nothing matches — show all')),
            ),
          for (final e in visible) _entryTile(e),
        ],
      ),
    );
  }

  Widget _entryTile(KnowledgeEntry e) {
    final busy = _busy.contains('entry-${e.id}');
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: InkWell(
              onTap: () => _openEntry(e),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(e.title, style: LGText.inter(size: 13, weight: FontWeight.w600)),
                  const SizedBox(height: 2),
                  Text(
                    [e.kindLabel, entrySummary(e)].where((x) => x.isNotEmpty).join(' · '),
                    style: LGText.inter(size: 11, color: LGColors.textMuted),
                  ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      if (e.busy)
                        const LGStatusPill(label: 'Being added', fontSize: 10)
                      else if (e.status == 'FAILED')
                        const LGStatusPill(label: 'Not available to your AI', color: LGColors.danger, fontSize: 10),
                      KnowledgeTrustPill(e.trust),
                    ],
                  ),
                  if (e.error.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(e.error, style: LGText.inter(size: 11, color: LGColors.danger)),
                    ),
                ],
              ),
            ),
          ),
          if (busy)
            const Padding(
              padding: EdgeInsets.all(12),
              child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
            )
          else
            PopupMenuButton<String>(
              tooltip: 'Actions',
              onSelected: (action) => _entryAction(e, action),
              itemBuilder: (_) => [
                const PopupMenuItem(value: 'edit', child: Text('Edit')),
                if (_canCurate && e.trust != 'VERIFIED' && e.status == 'INDEXED')
                  const PopupMenuItem(value: 'verify', child: Text('Verify')),
                if (_canCurate && e.trust == 'VERIFIED')
                  const PopupMenuItem(value: 'unverify', child: Text('Remove verification')),
                if (_canCurate && e.trust != 'OUTDATED')
                  const PopupMenuItem(value: 'outdated', child: Text('Mark outdated')),
                if (e.status == 'FAILED') const PopupMenuItem(value: 'retry', child: Text('Try again')),
                const PopupMenuItem(
                  value: 'delete',
                  child: Text('Remove', style: TextStyle(color: LGColors.danger)),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

/// One-line description of an entry for lists (mirrors the web's kcEntrySummary).
String entrySummary(KnowledgeEntry e) {
  final d = e.data;
  String money(Object? price, Object? currency) {
    if (price == null || '$price'.isEmpty) return '';
    final c = '${currency ?? ''}';
    return RegExp(r'^[A-Z]+$').hasMatch(c) ? '$c $price' : '$c$price';
  }

  switch (e.kind) {
    case 'PRODUCT' || 'SERVICE':
      final m = money(d['price'], d['currency']);
      return m.isNotEmpty ? m : '${d['price_note'] ?? ''}';
    case 'PRICING':
      final n = (d['items'] as List?)?.length ?? 0;
      return '$n item${n == 1 ? '' : 's'}';
    case 'HOURS':
      final n = (d['days'] as Map?)?.length ?? 0;
      return '$n day${n == 1 ? '' : 's'} set';
    case 'DELIVERY':
      return ((d['areas'] as List?) ?? const []).take(3).join(', ');
    case 'LOCATION':
      return [d['address'], d['city']].whereType<String>().where((x) => x.isNotEmpty).join(', ');
  }
  return '';
}

class _Card extends StatelessWidget {
  final Widget child;
  const _Card({required this.child});
  @override
  Widget build(BuildContext context) => Material(
    color: LGColors.surfaceAlt,
    elevation: 4,
    borderRadius: BorderRadius.circular(16),
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}

class _SectionTitle extends StatelessWidget {
  final IconData icon;
  final Color color;
  final String title;
  final String subtitle;
  const _SectionTitle({required this.icon, required this.color, required this.title, required this.subtitle});
  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Icon(icon, color: color, size: 20),
      const SizedBox(width: 10),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: LGText.inter(size: 14, weight: FontWeight.w700)),
            const SizedBox(height: 2),
            Text(subtitle, style: LGText.inter(size: 11, color: LGColors.textMuted, height: 1.4)),
          ],
        ),
      ),
    ],
  );
}

class _CountChip extends StatelessWidget {
  final int count;
  final String label;
  final Color color;
  final VoidCallback? onTap;
  const _CountChip({required this.count, required this.label, required this.color, this.onTap});
  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onTap,
    borderRadius: BorderRadius.circular(999),
    child: Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Text.rich(
        TextSpan(
          children: [
            TextSpan(text: '$count ', style: LGText.inter(size: 13, weight: FontWeight.w700, color: color)),
            TextSpan(text: label, style: LGText.inter(size: 12)),
          ],
        ),
      ),
    ),
  );
}

class _AnswerSheet extends StatefulWidget {
  final String question;
  final bool canVerify;
  const _AnswerSheet({required this.question, required this.canVerify});
  @override
  State<_AnswerSheet> createState() => _AnswerSheetState();
}

class _AnswerSheetState extends State<_AnswerSheet> {
  final _controller = TextEditingController();
  late bool _verify = widget.canVerify;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('“${widget.question}”', style: LGText.inter(size: 15, weight: FontWeight.w700)),
        const SizedBox(height: 12),
        TextField(
          controller: _controller,
          autofocus: true,
          minLines: 3,
          maxLines: 6,
          maxLength: 20000,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(
            labelText: 'Your answer',
            hintText: 'e.g. Yes, we deliver to Entebbe on Tuesdays and Fridays.',
          ),
        ),
        if (widget.canVerify)
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _verify,
            onChanged: (v) => setState(() => _verify = v),
            title: Text('This is confirmed and current', style: LGText.inter(size: 13)),
          ),
        const SizedBox(height: 8),
        GradientButton(
          label: 'Save answer',
          onPressed: _controller.text.trim().isEmpty
              ? null
              : () => Navigator.pop(context, (answer: _controller.text.trim(), verify: _verify)),
        ),
      ],
    ),
  );
}

class _PolicyDialog extends StatefulWidget {
  final int reviewDays;
  final bool preferVerified;
  const _PolicyDialog({required this.reviewDays, required this.preferVerified});
  @override
  State<_PolicyDialog> createState() => _PolicyDialogState();
}

class _PolicyDialogState extends State<_PolicyDialog> {
  late final _days = TextEditingController(text: '${widget.reviewDays}');
  late bool _prefer = widget.preferVerified;

  @override
  void dispose() {
    _days.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    backgroundColor: LGColors.surface,
    title: const Text('Trust settings'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        TextField(
          controller: _days,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(
            labelText: 'Flag as possibly outdated after (days)',
            helperText: '0 = never',
          ),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          value: _prefer,
          onChanged: (v) => setState(() => _prefer = v),
          title: const Text('When information disagrees, answer from what I verified'),
        ),
      ],
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      TextButton(
        onPressed: () {
          final days = int.tryParse(_days.text.trim());
          if (days == null || days < 0) return;
          Navigator.pop(context, (days: days, prefer: _prefer));
        },
        child: const Text('Save'),
      ),
    ],
  );
}

/// Add or edit one piece of business information. Field rules mirror
/// knowledge/entries.py; the server's per-field errors are shown inline.
class KnowledgeEntryFormScreen extends StatefulWidget {
  final int businessId;
  final KnowledgeEntry? entry;
  final bool canVerify;
  // For a new entry: start on this kind and title (e.g. from the business setup checklist).
  final String? initialKind;
  final String? initialTitle;
  const KnowledgeEntryFormScreen({super.key, required this.businessId, this.entry, required this.canVerify,
      this.initialKind, this.initialTitle});

  @override
  State<KnowledgeEntryFormScreen> createState() => _KnowledgeEntryFormScreenState();
}

class _KnowledgeEntryFormScreenState extends State<KnowledgeEntryFormScreen> {
  static const _days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
  static const _dayNames = {
    'mon': 'Monday', 'tue': 'Tuesday', 'wed': 'Wednesday', 'thu': 'Thursday',
    'fri': 'Friday', 'sat': 'Saturday', 'sun': 'Sunday',
  };
  late String _kind = widget.entry?.kind ?? widget.initialKind ?? 'FAQ';
  late final _title = TextEditingController(text: widget.entry?.title ?? widget.initialTitle ?? '');
  late final _body = TextEditingController(text: widget.entry?.body ?? '');
  final Map<String, TextEditingController> _fields = {};
  // day -> 'unset' | 'open' | 'closed', with times
  final Map<String, String> _dayState = {};
  final Map<String, TimeOfDay> _opens = {};
  final Map<String, TimeOfDay> _closes = {};
  final List<({TextEditingController name, TextEditingController price, TextEditingController unit})> _items = [];
  late bool _verify = widget.entry == null ? widget.canVerify : widget.entry!.trust == 'VERIFIED';
  bool _saving = false;
  String? _error;
  Map<String, String> _fieldErrors = const {};

  TextEditingController _f(String key) => _fields.putIfAbsent(key, () {
    final value = widget.entry?.data[key];
    return TextEditingController(text: value is List ? value.join(', ') : (value?.toString() ?? ''));
  });

  @override
  void initState() {
    super.initState();
    final days = (widget.entry?.data['days'] as Map?)?.cast<String, dynamic>() ?? const {};
    for (final day in _days) {
      final periods = days[day] as List?;
      _dayState[day] = periods == null ? 'unset' : (periods.isEmpty ? 'closed' : 'open');
      _opens[day] = _parse(periods != null && periods.isNotEmpty ? periods.first['open'] : null) ??
          const TimeOfDay(hour: 9, minute: 0);
      _closes[day] = _parse(periods != null && periods.isNotEmpty ? periods.first['close'] : null) ??
          const TimeOfDay(hour: 17, minute: 0);
    }
    final items = (widget.entry?.data['items'] as List?) ?? const [];
    for (final item in items.whereType<Map>()) {
      _addItem(name: '${item['name'] ?? ''}', price: '${item['price'] ?? ''}', unit: '${item['unit'] ?? ''}');
    }
    if (_items.isEmpty) _addItem();
  }

  TimeOfDay? _parse(Object? value) {
    final parts = '${value ?? ''}'.split(':');
    if (parts.length != 2) return null;
    final h = int.tryParse(parts[0]), m = int.tryParse(parts[1]);
    return (h == null || m == null) ? null : TimeOfDay(hour: h, minute: m);
  }

  String _fmt(TimeOfDay t) => '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

  void _addItem({String name = '', String price = '', String unit = ''}) {
    _items.add((
      name: TextEditingController(text: name),
      price: TextEditingController(text: price),
      unit: TextEditingController(text: unit),
    ));
  }

  @override
  void dispose() {
    _title.dispose();
    _body.dispose();
    for (final c in _fields.values) {
      c.dispose();
    }
    for (final item in _items) {
      item.name.dispose();
      item.price.dispose();
      item.unit.dispose();
    }
    super.dispose();
  }

  Map<String, dynamic> _data() {
    final data = <String, dynamic>{};
    void put(String key) {
      final text = _f(key).text.trim();
      if (text.isNotEmpty) data[key] = text;
    }

    switch (_kind) {
      case 'PRODUCT' || 'SERVICE':
        for (final k in ['price', 'currency', 'price_note', 'availability', if (_kind == 'SERVICE') 'duration']) {
          put(k);
        }
      case 'PRICING':
        put('currency');
        data['items'] = [
          for (final item in _items)
            if (item.name.text.trim().isNotEmpty || item.price.text.trim().isNotEmpty)
              {'name': item.name.text.trim(), 'price': item.price.text.trim(), 'unit': item.unit.text.trim()},
        ];
      case 'HOURS':
        data['days'] = {
          for (final day in _days)
            if (_dayState[day] == 'closed')
              day: <Map<String, String>>[]
            else if (_dayState[day] == 'open')
              day: [{'open': _fmt(_opens[day]!), 'close': _fmt(_closes[day]!)}],
        };
      case 'DELIVERY':
        for (final k in ['areas', 'excluded_areas', 'fee', 'currency', 'fee_note', 'time']) {
          put(k);
        }
      case 'LOCATION':
        for (final k in ['address', 'city', 'phone', 'email', 'directions', 'map_url', 'hours_note']) {
          put(k);
        }
    }
    return data;
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _error = null;
      _fieldErrors = const {};
    });
    try {
      final result = await DashboardApi.instance.saveKnowledgeEntry(
        widget.businessId,
        entryId: widget.entry?.id,
        kind: _kind,
        title: _title.text.trim(),
        body: _body.text.trim(),
        data: _data(),
        verify: widget.canVerify ? _verify : null,
      );
      if (!mounted) return;
      _toast(
        context,
        result.queued
            ? '“${result.entry.title}” saved. Your AI can use it in a few seconds.'
            : '“${result.entry.title}” saved.',
      );
      Navigator.pop(context, true);
    } on FieldErrorsException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _fieldErrors = e.fields;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, 'Could not save that information.'));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Widget _text(String key, String label, {String? hint, TextInputType? keyboard, int maxLength = 200}) => Padding(
    padding: const EdgeInsets.only(top: 12),
    child: TextField(
      controller: _f(key),
      keyboardType: keyboard,
      maxLength: maxLength,
      decoration: InputDecoration(labelText: label, hintText: hint, errorText: _fieldErrors[key], counterText: ''),
    ),
  );

  String get _titleLabel => switch (_kind) {
    'FAQ' => 'Question customers ask',
    'PRODUCT' => 'Product name',
    'SERVICE' => 'Service name',
    'PRICING' => 'Price list name',
    'LOCATION' => 'Location name',
    'POLICY' => 'Policy name',
    _ => 'Title',
  };

  String get _bodyLabel => switch (_kind) {
    'FAQ' => 'Answer',
    'POLICY' => 'Policy',
    'GENERAL' => 'Information',
    'PRODUCT' || 'SERVICE' => 'Description',
    _ => 'Notes (optional)',
  };

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(
        backgroundColor: LGColors.background,
        title: Text(widget.entry == null ? 'Add information' : 'Edit information'),
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 32),
        children: [
          DropdownButtonFormField<String>(
            initialValue: _kind,
            decoration: const InputDecoration(labelText: 'Type of information'),
            items: [
              for (final k in knowledgeEntryKinds.entries) DropdownMenuItem(value: k.key, child: Text(k.value)),
            ],
            onChanged: widget.entry != null ? null : (v) => setState(() => _kind = v ?? _kind),
          ),
          if (_kind != 'HOURS')
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: TextField(
                controller: _title,
                maxLength: 300,
                decoration: InputDecoration(labelText: _titleLabel, errorText: _fieldErrors['title'], counterText: ''),
              ),
            ),
          if (_kind == 'PRODUCT' || _kind == 'SERVICE') ...[
            _text('price', 'Price', hint: 'e.g. 25000', keyboard: const TextInputType.numberWithOptions(decimal: true)),
            _text('currency', 'Currency', hint: 'UGX', maxLength: 8),
            _text('price_note', 'Price note', hint: 'e.g. per hour, from'),
            _text('availability', 'Availability', hint: 'e.g. In stock, by order'),
            if (_kind == 'SERVICE') _text('duration', 'Duration', hint: 'e.g. 45 minutes'),
          ],
          if (_kind == 'HOURS') ...[
            const SizedBox(height: 12),
            for (final day in _days) _hoursRow(day),
            if (_fieldErrors['days'] != null)
              Text(_fieldErrors['days']!, style: LGText.inter(size: 12, color: LGColors.danger)),
          ],
          if (_kind == 'PRICING') ...[
            _text('currency', 'Currency', hint: 'UGX', maxLength: 8),
            for (var i = 0; i < _items.length; i++) _itemRow(i),
            TextButton.icon(
              onPressed: () => setState(_addItem),
              icon: const Icon(Icons.add_rounded),
              label: const Text('Add item'),
            ),
            for (final e in _fieldErrors.entries.where((e) => e.key.startsWith('items')))
              Text(e.value, style: LGText.inter(size: 12, color: LGColors.danger)),
          ],
          if (_kind == 'DELIVERY') ...[
            _text('areas', 'Areas you deliver to', hint: 'Kampala, Entebbe, Mukono', maxLength: 2000),
            _text('excluded_areas', 'Areas you don’t deliver to', maxLength: 2000),
            _text('fee', 'Delivery fee', hint: 'e.g. 5000', keyboard: const TextInputType.numberWithOptions(decimal: true)),
            _text('currency', 'Currency', hint: 'UGX', maxLength: 8),
            _text('fee_note', 'Fee note', hint: 'e.g. free over UGX 100,000'),
            _text('time', 'Delivery time', hint: 'e.g. Same day if ordered by noon'),
          ],
          if (_kind == 'LOCATION') ...[
            _text('address', 'Address', maxLength: 500),
            _text('city', 'Town or city'),
            _text('phone', 'Phone', keyboard: TextInputType.phone, maxLength: 50),
            _text('email', 'Email', keyboard: TextInputType.emailAddress, maxLength: 254),
            _text('map_url', 'Map link', hint: 'https://', keyboard: TextInputType.url, maxLength: 2048),
            _text('hours_note', 'Hours at this location'),
          ],
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: TextField(
              controller: _body,
              minLines: 3,
              maxLines: 8,
              maxLength: 20000,
              decoration: InputDecoration(labelText: _bodyLabel, errorText: _fieldErrors['body'], counterText: ''),
            ),
          ),
          if (widget.canVerify)
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              value: _verify,
              onChanged: (v) => setState(() => _verify = v),
              title: Text('This is confirmed and current (verified)', style: LGText.inter(size: 13)),
            )
          else
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                'The business owner or an admin will be able to verify this.',
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
            ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(_error!, style: LGText.inter(size: 13, color: LGColors.danger)),
            ),
          const SizedBox(height: 16),
          GradientButton(
            label: widget.entry == null ? 'Add information' : 'Save changes',
            loading: _saving,
            onPressed: _saving ? null : _save,
          ),
        ],
      ),
    );
  }

  Widget _hoursRow(String day) {
    final state = _dayState[day]!;
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: [
          SizedBox(width: 92, child: Text(_dayNames[day]!, style: LGText.inter(size: 13))),
          DropdownButton<String>(
            value: state,
            items: const [
              DropdownMenuItem(value: 'unset', child: Text('Not stated')),
              DropdownMenuItem(value: 'open', child: Text('Open')),
              DropdownMenuItem(value: 'closed', child: Text('Closed')),
            ],
            onChanged: (v) => setState(() => _dayState[day] = v ?? state),
          ),
          if (state == 'open') ...[
            const SizedBox(width: 8),
            Expanded(
              child: Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  TextButton(
                    onPressed: () => _pickTime(day, opening: true),
                    child: Text(_opens[day]!.format(context)),
                  ),
                  const Text('–'),
                  TextButton(
                    onPressed: () => _pickTime(day, opening: false),
                    child: Text(_closes[day]!.format(context)),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Future<void> _pickTime(String day, {required bool opening}) async {
    final picked = await showTimePicker(context: context, initialTime: opening ? _opens[day]! : _closes[day]!);
    if (picked != null && mounted) {
      setState(() => (opening ? _opens : _closes)[day] = picked);
    }
  }

  Widget _itemRow(int i) {
    final item = _items[i];
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Row(
        children: [
          Expanded(flex: 3, child: TextField(controller: item.name, decoration: const InputDecoration(labelText: 'Item'))),
          const SizedBox(width: 8),
          Expanded(
            flex: 2,
            child: TextField(
              controller: item.price,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: 'Price'),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(flex: 2, child: TextField(controller: item.unit, decoration: const InputDecoration(labelText: 'Per'))),
          IconButton(
            tooltip: 'Remove item',
            onPressed: _items.length == 1
                ? null
                : () {
                    final removed = _items.removeAt(i);
                    setState(() {});
                    WidgetsBinding.instance.addPostFrameCallback((_) {
                      removed.name.dispose();
                      removed.price.dispose();
                      removed.unit.dispose();
                    });
                  },
            icon: const Icon(Icons.close_rounded, size: 18),
          ),
        ],
      ),
    );
  }
}
