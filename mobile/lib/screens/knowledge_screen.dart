import 'dart:async';

import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import 'knowledge_centre.dart';
import '../services/guide.dart';

class KnowledgeScreen extends StatefulWidget {
  const KnowledgeScreen({super.key});
  @override
  State<KnowledgeScreen> createState() => _KnowledgeScreenState();
}

class _KnowledgeScreenState extends State<KnowledgeScreen> {
  bool _crawling = false;
  String? _crawlMessage;
  // Bumped whenever knowledge changes (crawl finished, document indexed,
  // source removed) so every section below reloads from the API.
  int _revision = 0;

  void _knowledgeChanged() {
    if (mounted) setState(() => _revision++);
  }
  Future<void> _crawl(int businessId) async {
    setState(() {
      _crawling = true;
      _crawlMessage = 'Learning your website — this can take a minute…';
    });
    try {
      await DashboardApi.instance.crawl(businessId);
      await _pollCrawlStatus(businessId);
    } on ApiException catch (e) {
      if (mounted) setState(() => _crawlMessage = e.message);
    } catch (_) {
      if (mounted) setState(() => _crawlMessage = 'Crawl failed. Try again.');
    } finally {
      if (mounted) setState(() => _crawling = false);
    }
  }

  // Mirrors receptionist.html's pollCrawlStatus: the crawl runs on a
  // background worker, so this polls the real crawl_in_progress/crawl_error
  // fields instead of assuming the crawl finished by the time the queueing
  // request returns.
  Future<void> _pollCrawlStatus(int businessId) async {
    for (var i = 0; i < 40; i++) {
      await Future.delayed(const Duration(seconds: 3));
      if (!mounted) return;
      Business business;
      try {
        business = await DashboardApi.instance.getBusiness(businessId);
      } catch (_) {
        continue;
      }
      if (business.crawlInProgress) continue;
      if (!mounted) return;
      if (business.crawlError.isNotEmpty) {
        setState(() => _crawlMessage = business.crawlError);
      } else {
        setState(() => _crawlMessage = 'Your website has been learned.');
        await context.read<AppState>().refreshSelectedBusiness();
        _knowledgeChanged();
      }
      return;
    }
    if (mounted) {
      setState(
        () => _crawlMessage =
            'Still learning your website in the background — check back in a bit.',
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;
    final businessId = app.selectedBusinessId;
    if (businessId == null) return const SizedBox.shrink();
    return AppRefreshIndicator(
      onRefresh: app.refreshSelectedBusiness,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 24, 20, 32),
        children: [
          Row(
            children: [
              const LGIconBadge(icon: Icons.menu_book_rounded, size: 32),
              const SizedBox(width: 10),
              Expanded(
                child: Text('Knowledge Base', style: LGText.orbitron(size: 18)),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            'One shared knowledge base for this business. Website information is available to its bots automatically.',
            style: LGText.inter(
              size: 13,
              color: LGColors.textMuted,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 24),
          Text(
            'WEBSITE SOURCE',
            style: LGText.inter(
              size: 11,
              color: LGColors.cyan,
              weight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 8),
          SelectableText(
            business?.websiteUrl ?? '',
            style: LGText.inter(size: 14),
          ),
          const SizedBox(height: 20),
          Material(
            color: LGColors.surfaceAlt,
            elevation: 4,
            borderRadius: BorderRadius.circular(16),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 20,
                    runSpacing: 12,
                    children: [
                      _MiniStat(
                        icon: Icons.description_rounded,
                        value: '${business?.knowledgePageCount ?? 0}',
                        label: 'Pages',
                      ),
                      _MiniStat(
                        icon: Icons.layers_rounded,
                        value: '${business?.knowledgeChunkCount ?? 0}',
                        label: 'Passages',
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),
                  GuideTarget('knowledge.website', child: SizedBox(
                    width: double.infinity,
                    child: GradientButton(
                      label: _crawling ? 'Learning…' : 'Refresh website',
                      loading: _crawling,
                      onPressed: () => _crawl(businessId),
                    ),
                  )),
                  if (_crawlMessage != null) ...[
                    const SizedBox(height: 8),
                    Text(
                      _crawlMessage!,
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                  const SizedBox(height: 14),
                  GuideTarget(
                    'knowledge.stats',
                    child: _KnowledgeStatusCard(
                      key: ValueKey('status-$businessId-$_revision'),
                      businessId: businessId,
                      onSettled: _knowledgeChanged,
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 20),
          GuideTarget('knowledge.trust', child: _KnowledgeSourcesSection(
            key: ValueKey('sources-$businessId-$_revision'),
            businessId: businessId,
            onChanged: _knowledgeChanged,
          )),
          const SizedBox(height: 12),
          GuideTarget(
            'knowledge.tabs',
            child: KnowledgeCentrePanel(
              key: ValueKey('centre-$businessId-$_revision'),
              businessId: businessId,
              onChanged: _knowledgeChanged,
            ),
          ),
          const SizedBox(height: 12),
          _KnowledgeChunksSection(
            key: ValueKey('chunks-$businessId-$_revision'),
            businessId: businessId,
          ),
          const SizedBox(height: 24),
        ],
      ),
    );
  }
}

/// Browse what the AI actually learned, grouped by source page, with
/// inline correction - mirrors receptionist.html's "Source pages /
/// passages" panel (GET .../knowledge/, PATCH .../knowledge/{id}/).
class _KnowledgeChunksSection extends StatefulWidget {
  final int businessId;
  const _KnowledgeChunksSection({super.key, required this.businessId});

  @override
  State<_KnowledgeChunksSection> createState() => _KnowledgeChunksSectionState();
}

class _KnowledgeChunksSectionState extends State<_KnowledgeChunksSection> {
  Future<List<KnowledgeChunk>>? _future;

  @override
  void initState() {
    super.initState();
    _future = DashboardApi.instance.knowledgeChunks(widget.businessId);
  }

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(16),
      child: ExpansionTile(
        shape: const Border(),
        collapsedShape: const Border(),
        leading: const Icon(Icons.library_books_outlined, color: LGColors.purple),
        title: Text(
          'What your AI learned',
          style: LGText.inter(size: 14, weight: FontWeight.w700),
        ),
        subtitle: Text(
          'Source pages and the passages pulled from each',
          style: LGText.inter(size: 11, color: LGColors.textMuted),
        ),
        children: [
          FutureBuilder<List<KnowledgeChunk>>(
            future: _future,
            builder: (context, snapshot) {
              if (snapshot.connectionState != ConnectionState.done) {
                return const Padding(
                  padding: EdgeInsets.all(20),
                  child: AppLoader(compact: true, color: LGColors.cyan),
                );
              }
              final chunks = snapshot.data ?? [];
              if (chunks.isEmpty) {
                return const Padding(
                  padding: EdgeInsets.fromLTRB(16, 0, 16, 16),
                  child: Text('Nothing learned yet - refresh your website above.'),
                );
              }
              final bySource = <String, List<KnowledgeChunk>>{};
              for (final chunk in chunks) {
                bySource.putIfAbsent(chunk.sourceUrl, () => []).add(chunk);
              }
              return Column(
                children: [
                  for (final entry in bySource.entries)
                    ExpansionTile(
                      tilePadding: const EdgeInsets.only(left: 16, right: 16),
                      title: Text(
                        entry.key.isEmpty ? '(unknown page)' : entry.key,
                        style: LGText.inter(size: 12.5, weight: FontWeight.w600),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      subtitle: Text(
                        '${entry.value.length} passage${entry.value.length == 1 ? '' : 's'}',
                        style: LGText.inter(size: 11, color: LGColors.textMuted),
                      ),
                      children: [
                        for (final chunk in entry.value)
                          _KnowledgeChunkTile(
                            businessId: widget.businessId,
                            chunk: chunk,
                          ),
                      ],
                    ),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

class _KnowledgeChunkTile extends StatefulWidget {
  final int businessId;
  final KnowledgeChunk chunk;
  const _KnowledgeChunkTile({required this.businessId, required this.chunk});

  @override
  State<_KnowledgeChunkTile> createState() => _KnowledgeChunkTileState();
}

class _KnowledgeChunkTileState extends State<_KnowledgeChunkTile> {
  bool _editing = false;
  bool _saving = false;
  late final _ctrl = TextEditingController(text: widget.chunk.text);

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      await DashboardApi.instance.updateKnowledgeChunk(
        widget.businessId,
        widget.chunk.id,
        _ctrl.text,
      );
      if (mounted) setState(() => _editing = false);
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Could not save that correction.')),
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_editing)
            TextField(
              controller: _ctrl,
              maxLines: null,
              style: LGText.inter(size: 13),
            )
          else
            Text(widget.chunk.text, style: LGText.inter(size: 13, height: 1.4)),
          const SizedBox(height: 6),
          Align(
            alignment: Alignment.centerRight,
            child: _editing
                ? Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      TextButton(
                        onPressed: _saving
                            ? null
                            : () => setState(() {
                                _ctrl.text = widget.chunk.text;
                                _editing = false;
                              }),
                        child: const Text('Cancel'),
                      ),
                      const SizedBox(width: 4),
                      TextButton(
                        onPressed: _saving ? null : _save,
                        child: _saving
                            ? const SizedBox(
                                height: 14,
                                width: 14,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : const Text('Save'),
                      ),
                    ],
                  )
                : TextButton(
                    onPressed: () => setState(() => _editing = true),
                    child: const Text('Correct information'),
                  ),
          ),
        ],
      ),
    );
  }
}

class _MiniStat extends StatelessWidget {
  final IconData icon;
  final String value;
  final String label;
  const _MiniStat({
    required this.icon,
    required this.value,
    required this.label,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 18, color: LGColors.cyan),
        const SizedBox(width: 6),
        Text(value, style: LGText.orbitron(size: 16)),
        const SizedBox(width: 4),
        Text(label, style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ],
    );
  }
}


// ── Knowledge status, sources and documents ────────────────────────────────
// Same endpoints and wording as receptionist.html's knowledge page
// (GET .../knowledge/status/, .../knowledge/sources/; docs/API_KNOWLEDGE.md).
// No retrieval or indexing logic lives here: the backend does all of it.

String _statusLabel(String status) => const {
      'EMPTY': 'No knowledge yet',
      'PENDING': 'Queued',
      'PROCESSING': 'Processing',
      'INDEXED': 'Up to date',
      'PARTIAL': 'Partially updated',
      'FAILED': 'Failed',
    }[status] ??
    status;

Color _statusColor(String status) => switch (status) {
      'INDEXED' => LGColors.green,
      'PARTIAL' => LGColors.warning,
      'FAILED' => LGColors.danger,
      'PENDING' || 'PROCESSING' => LGColors.cyan,
      _ => LGColors.textMuted,
    };

String _timeAgo(DateTime? time) {
  if (time == null) return 'never';
  final diff = DateTime.now().difference(time.toLocal());
  if (diff.inMinutes < 1) return 'just now';
  if (diff.inHours < 1) return '${diff.inMinutes} min ago';
  if (diff.inDays < 1) return '${diff.inHours} h ago';
  return '${diff.inDays} d ago';
}

class _StatusChip extends StatelessWidget {
  final String status;
  final bool busy;
  const _StatusChip({required this.status, this.busy = false});

  @override
  Widget build(BuildContext context) {
    final color = _statusColor(status);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (busy) ...[
            SizedBox(
              width: 10,
              height: 10,
              child: CircularProgressIndicator(strokeWidth: 1.5, color: color),
            ),
            const SizedBox(width: 6),
          ],
          Text(
            _statusLabel(status),
            style: LGText.inter(size: 11, color: color, weight: FontWeight.w600),
          ),
        ],
      ),
    );
  }
}

/// Overall indexing state + last update summary; polls while a job runs.
class _KnowledgeStatusCard extends StatefulWidget {
  final int businessId;
  final VoidCallback onSettled;
  const _KnowledgeStatusCard({super.key, required this.businessId, required this.onSettled});

  @override
  State<_KnowledgeStatusCard> createState() => _KnowledgeStatusCardState();
}

class _KnowledgeStatusCardState extends State<_KnowledgeStatusCard> {
  KnowledgeStatus? _status;
  Timer? _timer;
  int _polls = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    KnowledgeStatus status;
    try {
      status = await DashboardApi.instance.knowledgeStatus(widget.businessId);
    } catch (_) {
      return; // non-critical: the rest of the screen still works
    }
    if (!mounted) return;
    final wasBusy = _status?.jobInProgress ?? false;
    setState(() => _status = status);
    if (status.jobInProgress && _polls < 60) {
      _polls++;
      _timer = Timer(const Duration(seconds: 3), _load);
    } else if (wasBusy && !status.jobInProgress) {
      widget.onSettled();
    }
  }

  String _jobSummary(KnowledgeJob job) {
    final s = job.stats;
    int n(String key) => (s[key] as num?)?.toInt() ?? 0;
    if (job.kind == 'CRAWL') {
      final parts = ['${n('pages_indexed')} updated', '${n('pages_unchanged')} unchanged'];
      if (n('pages_failed') > 0) parts.add('${n('pages_failed')} could not be fetched');
      if (n('pages_removed') > 0) parts.add('${n('pages_removed')} removed');
      return 'Last website update: ${parts.join(' · ')}';
    }
    if (job.kind == 'REINDEX') return 'Last re-index: ${n('sources_indexed')} sources rebuilt';
    return '';
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    if (status == null) return const SizedBox.shrink();
    final job = status.latestJob;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            _StatusChip(status: status.status, busy: status.jobInProgress),
            Text(
              'Updated ${_timeAgo(status.lastIndexedAt)} · ${status.sourceCount} sources',
              style: LGText.inter(size: 11, color: LGColors.textMuted),
            ),
          ],
        ),
        if (job != null && (job.status == 'SUCCEEDED' || job.status == 'PARTIAL') && _jobSummary(job).isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(_jobSummary(job), style: LGText.inter(size: 11, color: LGColors.textMuted)),
        ],
        if (job != null && job.failures.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(
            '${job.failures.length} item(s) could not be updated — previous information kept:',
            style: LGText.inter(size: 11, color: LGColors.warning),
          ),
          for (final f in job.failures.take(5))
            Text(
              '• ${f['url'] ?? f['source'] ?? ''} — ${f['error'] ?? ''}',
              style: LGText.inter(size: 11, color: LGColors.textMuted),
            ),
        ],
        if (job != null && job.status == 'FAILED' && job.error.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text('Last update failed: ${job.error}', style: LGText.inter(size: 11, color: LGColors.danger)),
        ],
      ],
    );
  }
}

/// Documents, pasted text and failed pages, with add / re-index / remove.
class _KnowledgeSourcesSection extends StatefulWidget {
  final int businessId;
  final VoidCallback onChanged;
  const _KnowledgeSourcesSection({super.key, required this.businessId, required this.onChanged});

  @override
  State<_KnowledgeSourcesSection> createState() => _KnowledgeSourcesSectionState();
}

class _KnowledgeSourcesSectionState extends State<_KnowledgeSourcesSection> {
  Future<List<KnowledgeSource>>? _future;
  bool _busy = false;
  // Only OWNER/ADMIN see trust actions; the server enforces it regardless.
  bool _canCurate = false;

  static const _extensions = ['pdf', 'txt', 'md', 'markdown', 'csv', 'html', 'htm'];

  @override
  void initState() {
    super.initState();
    _future = DashboardApi.instance.knowledgeSources(widget.businessId);
    DashboardApi.instance.knowledgeCentre(widget.businessId).then((c) {
      if (mounted) setState(() => _canCurate = c.canCurate);
    }).catchError((_) {});
  }

  void _toast(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _run(Future<void> Function() action, String success) async {
    setState(() => _busy = true);
    try {
      await action();
      _toast(success);
      widget.onChanged();
    } on ApiException catch (e) {
      _toast(e.message);
    } catch (_) {
      _toast('Something went wrong. Please try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickFile() async {
    final files = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: _extensions);
    if (files.isEmpty) return;
    final file = files.first;
    final size = file.lengthSync() ?? await file.length() ?? 0;
    if (size > 10 * 1024 * 1024) {
      _toast('Files are limited to 10 MB.');
      return;
    }
    final bytes = await file.readAsBytes();
    await _run(
      () => DashboardApi.instance.uploadKnowledgeFile(widget.businessId, file.name, bytes),
      '"${file.name}" is being added to your knowledge.',
    );
  }

  Future<void> _pasteText() async {
    final title = TextEditingController();
    final text = TextEditingController();
    final submitted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Add information'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: title, decoration: const InputDecoration(labelText: 'Title'), maxLength: 300),
              TextField(
                controller: text,
                decoration: const InputDecoration(
                  labelText: 'Information',
                  hintText: 'Start a line with # for a heading, e.g. # Delivery',
                ),
                minLines: 4,
                maxLines: 10,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Add')),
        ],
      ),
    );
    final titleText = title.text.trim();
    final bodyText = text.text.trim();
    title.dispose();
    text.dispose();
    if (submitted != true || titleText.isEmpty || bodyText.isEmpty) return;
    await _run(
      () => DashboardApi.instance.addKnowledgeText(widget.businessId, titleText, bodyText),
      '"$titleText" is being added to your knowledge.',
    );
  }

  Future<void> _remove(KnowledgeSource source) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Remove source?'),
        content: Text('Remove "${source.displayName}" and everything learned from it?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: const Text('Remove')),
        ],
      ),
    );
    if (confirmed != true) return;
    await _run(() => DashboardApi.instance.deleteKnowledgeSource(widget.businessId, source.id), 'Source removed.');
  }

  String _kindLabel(KnowledgeSource s) => switch (s.kind) {
        'WEBSITE' => 'Website page',
        'TEXT' => 'Pasted text',
        'ENTRY' => 'Business information',
        _ => '${s.fileName.contains('.') ? s.fileName.split('.').last.toUpperCase() : 'File'} document',
      };

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(16),
      child: ExpansionTile(
        shape: const Border(),
        collapsedShape: const Border(),
        leading: const Icon(Icons.upload_file_rounded, color: LGColors.cyan),
        title: Text('Documents & extra information', style: LGText.inter(size: 14, weight: FontWeight.w700)),
        subtitle: Text(
          'Price lists, menus, policies or FAQs',
          style: LGText.inter(size: 11, color: LGColors.textMuted),
        ),
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: _busy ? null : _pickFile,
                  icon: const Icon(Icons.attach_file_rounded, size: 18),
                  label: const Text('Upload file'),
                ),
                OutlinedButton.icon(
                  onPressed: _busy ? null : _pasteText,
                  icon: const Icon(Icons.notes_rounded, size: 18),
                  label: const Text('Paste text'),
                ),
                TextButton.icon(
                  onPressed: _busy
                      ? null
                      : () => _run(
                            () => DashboardApi.instance.reindexKnowledge(widget.businessId),
                            'Re-indexing started.',
                          ),
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  label: const Text('Re-index all'),
                ),
              ],
            ),
          ),
          FutureBuilder<List<KnowledgeSource>>(
            future: _future,
            builder: (context, snapshot) {
              if (snapshot.connectionState != ConnectionState.done) {
                return const Padding(
                  padding: EdgeInsets.all(20),
                  child: AppLoader(compact: true, color: LGColors.cyan),
                );
              }
              final sources = (snapshot.data ?? [])
                  .where((s) => s.kind != 'ENTRY' && (s.kind != 'WEBSITE' || s.status == 'FAILED' || s.error.isNotEmpty))
                  .toList();
              if (sources.isEmpty) {
                return const Padding(
                  padding: EdgeInsets.fromLTRB(16, 0, 16, 16),
                  child: Text('No documents yet. PDF, TXT, Markdown, CSV or HTML up to 10 MB.'),
                );
              }
              return Column(
                children: [
                  for (final source in sources)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 8, 12),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(source.displayName, style: LGText.inter(size: 13, weight: FontWeight.w600)),
                                const SizedBox(height: 2),
                                Text(
                                  '${_kindLabel(source)} · ${source.chunkCount} passages'
                                  '${source.pageCount != null ? ' · ${source.pageCount} pages' : ''}'
                                  ' · updated ${_timeAgo(source.lastIndexedAt)}',
                                  style: LGText.inter(size: 11, color: LGColors.textMuted),
                                ),
                                if (source.error.isNotEmpty)
                                  Text(source.error, style: LGText.inter(size: 11, color: LGColors.danger)),
                                const SizedBox(height: 4),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  children: [
                                    _StatusChip(status: source.status, busy: source.busy),
                                    if (source.status == 'INDEXED' && source.trust.isNotEmpty)
                                      KnowledgeTrustPill(source.trust),
                                  ],
                                ),
                              ],
                            ),
                          ),
                          PopupMenuButton<String>(
                            enabled: !_busy && !source.busy,
                            onSelected: (value) {
                              if (value == 'reindex') {
                                _run(
                                  () => DashboardApi.instance.reindexKnowledgeSource(widget.businessId, source.id),
                                  'Re-indexing "${source.displayName}".',
                                );
                              } else if (value == 'verify' || value == 'unverify') {
                                _run(
                                  () => DashboardApi.instance.verifyKnowledgeSource(
                                    widget.businessId,
                                    source.id,
                                    verified: value == 'verify',
                                  ),
                                  value == 'verify' ? 'Marked as verified.' : 'Verification removed.',
                                );
                              } else {
                                _remove(source);
                              }
                            },
                            itemBuilder: (context) => [
                              if (_canCurate && source.status == 'INDEXED' && source.trust != 'VERIFIED')
                                const PopupMenuItem(value: 'verify', child: Text('Verify')),
                              if (_canCurate && source.trust == 'VERIFIED')
                                const PopupMenuItem(value: 'unverify', child: Text('Remove verification')),
                              if (source.kind != 'WEBSITE')
                                const PopupMenuItem(value: 'reindex', child: Text('Re-index')),
                              const PopupMenuItem(value: 'remove', child: Text('Remove')),
                            ],
                          ),
                        ],
                      ),
                    ),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}
