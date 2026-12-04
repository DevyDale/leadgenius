import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Mirrors receptionist.html's Lead Pipeline: captured leads with their
// Kanban stage (New/Qualified/Booked/Won/Lost) and urgency, filterable by
// stage, tap to edit stage/deal value (the two fields the API allows
// changing - name/email/phone/notes are extracted automatically and stay
// read-only, same as the web dashboard).
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import 'notifications_screen.dart';
import 'sales_screen.dart';
import '../widgets/dashboard_widgets.dart';
import 'package:intl/intl.dart';
import 'package:share_plus/share_plus.dart';
import 'dart:io';

class LeadsScreen extends StatefulWidget {
  const LeadsScreen({super.key, this.loadItems});
  final Future<List<CapturedLead>> Function(int businessId)? loadItems;

  @override
  State<LeadsScreen> createState() => _LeadsScreenState();
}

class _LeadsScreenState extends State<LeadsScreen> {
  int? _loadedForBusinessId;
  Future<List<CapturedLead>>? _future;
  String _stageFilter = '';
  String _search = '';
  String _urgency = '';
  String _sort = 'newest';

  void _loadIfNeeded(int businessId) {
    if (_loadedForBusinessId == businessId) return;
    _loadedForBusinessId = businessId;
    _future = (widget.loadItems ?? DashboardApi.instance.listLeads)(businessId);
  }

  Future<void> _refresh(int businessId) async {
    setState(() {
      _future = (widget.loadItems ?? DashboardApi.instance.listLeads)(
        businessId,
      );
    });
    await _future;
  }

  Widget _queueButton(
    BuildContext context,
    String label,
    IconData icon,
    int tab,
  ) => OutlinedButton.icon(
    onPressed: () => Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => NotificationsScreen(initialTab: tab)),
    ),
    icon: Icon(icon, size: 16),
    label: Text(label, style: LGText.inter(size: 11, weight: FontWeight.w600)),
    style: OutlinedButton.styleFrom(
      foregroundColor: LGColors.cyan,
      side: const BorderSide(color: LGColors.border),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
    ),
  );

  Color _stageColor(String stage) => dashboardStageColor(stage);

  bool _exporting = false;

  Future<void> _exportCsv(int businessId) async {
    setState(() => _exporting = true);
    try {
      final bytes = await DashboardApi.instance.exportLeadsCsv(businessId);
      final dir = Directory.systemTemp;
      final file = File('${dir.path}/leadgenius-leads.csv');
      await file.writeAsBytes(bytes);
      await SharePlus.instance.share(
        ShareParams(files: [XFile(file.path)], subject: 'LeadGenius leads export'),
      );
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Could not export leads.')),
        );
      }
    } finally {
      if (mounted) setState(() => _exporting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final businessId = app.selectedBusinessId;
    if (businessId == null) return const SizedBox.shrink();
    _loadIfNeeded(businessId);

    return AppRefreshIndicator(
      color: LGColors.cyan,
      onRefresh: () => _refresh(businessId),
      child: FutureBuilder<List<CapturedLead>>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: AppLoader(color: LGColors.cyan));
          }
          if (snapshot.hasError) {
            return ListView(
              children: const [
                SizedBox(height: 80),
                LGEmptyState(
                  icon: Icons.wifi_off_rounded,
                  title: 'Could not load leads',
                  subtitle: 'Check your connection and pull to retry.',
                ),
              ],
            );
          }
          final all = snapshot.data ?? [];
          final leads = all.where((lead) {
            final matchesStage =
                _stageFilter.isEmpty || lead.status == _stageFilter;
            final text = '${lead.name} ${lead.email} ${lead.phone}'
                .toLowerCase();
            return matchesStage &&
                (_urgency.isEmpty || lead.urgency == _urgency) &&
                text.contains(_search.trim().toLowerCase());
          }).toList();

          leads.sort(
            (a, b) => _sort == 'value'
                ? (b.estimatedValue ?? 0).compareTo(a.estimatedValue ?? 0)
                : b.createdAt.compareTo(a.createdAt),
          );
          final wonValue = all
              .where((l) => l.status == 'WON')
              .fold<double>(0, (v, l) => v + (l.estimatedValue ?? 0));
          return ListView(
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 28),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              Row(
                children: [
                  const LGIconBadge(icon: Icons.leaderboard_rounded, size: 28),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('Lead Pipeline', style: LGText.orbitron(size: 17)),
                        Text(
                          app.selectedBusiness?.name ?? 'Your opportunities',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: 'Export as CSV',
                    onPressed: _exporting ? null : () => _exportCsv(businessId),
                    icon: _exporting
                        ? const SizedBox(
                            height: 18,
                            width: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.file_download_outlined),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              DashboardPanel(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'OPPORTUNITIES',
                      style: LGText.inter(
                        size: 9,
                        weight: FontWeight.w700,
                        color: LGColors.cyan,
                      ).copyWith(letterSpacing: 1.8),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 10,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          '${all.length}',
                          style: LGText.inter(
                            size: 28,
                            weight: FontWeight.w700,
                          ),
                        ),
                        Text(
                          'leads captured',
                          style: LGText.inter(
                            size: 12,
                            color: LGColors.textMuted,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    const Divider(height: 1, color: LGColors.border),
                    const SizedBox(height: 10),
                    Wrap(
                      spacing: 24,
                      runSpacing: 10,
                      children: [
                        _PipelineMetric(
                          value:
                              '${all.where((l) => const ['NEW', 'CONTACTED', 'QUALIFIED', 'BOOKED'].contains(l.status)).length}',
                          label: 'Active opportunities',
                        ),
                        _PipelineMetric(
                          value: NumberFormat.simpleCurrency(
                            decimalDigits: 0,
                          ).format(wonValue),
                          label: 'Revenue won',
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              Wrap(
                spacing: 10,
                runSpacing: 8,
                children: [
                  _queueButton(
                    context,
                    'New leads to contact',
                    Icons.person_add_alt_1_rounded,
                    1,
                  ),
                  _queueButton(
                    context,
                    'Overdue follow-ups',
                    Icons.schedule_rounded,
                    2,
                  ),
                ],
              ),
              const SizedBox(height: 24),
              TextField(
                decoration: const InputDecoration(
                  hintText: 'Search name, email or phone',
                  prefixIcon: Icon(Icons.search),
                ),
                onChanged: (value) => setState(() => _search = value),
              ),
              const SizedBox(height: 18),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    for (final stage in ['', ...CapturedLead.stageChoices])
                      Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                          label: Text(
                            stage.isEmpty
                                ? 'All stages'
                                : '${stage[0]}${stage.substring(1).toLowerCase()} (${all.where((l) => l.status == stage).length})',
                          ),
                          selected: _stageFilter == stage,
                          showCheckmark: false,
                          selectedColor:
                              (stage.isEmpty
                                      ? LGColors.cyan
                                      : _stageColor(stage))
                                  .withValues(alpha: .18),
                          labelStyle: LGText.inter(
                            size: 12,
                            weight: FontWeight.w600,
                            color: _stageFilter == stage
                                ? (stage.isEmpty
                                      ? LGColors.cyan
                                      : _stageColor(stage))
                                : LGColors.textMuted,
                          ),
                          onSelected: (_) =>
                              setState(() => _stageFilter = stage),
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 20,
                runSpacing: 8,
                children: [
                  DropdownButton<String>(
                    value: _urgency,
                    underline: const SizedBox.shrink(),
                    items: [
                      for (final value in [
                        '',
                        'CRITICAL',
                        'HIGH',
                        'MEDIUM',
                        'LOW',
                      ])
                        DropdownMenuItem(
                          value: value,
                          child: Text(
                            value.isEmpty ? 'All urgencies' : value,
                            style: LGText.inter(size: 12),
                          ),
                        ),
                    ],
                    onChanged: (value) =>
                        setState(() => _urgency = value ?? ''),
                  ),
                  DropdownButton<String>(
                    value: _sort,
                    underline: const SizedBox.shrink(),
                    items: const [
                      DropdownMenuItem(
                        value: 'newest',
                        child: Text('Newest first'),
                      ),
                      DropdownMenuItem(
                        value: 'value',
                        child: Text('Highest value'),
                      ),
                    ],
                    style: LGText.inter(size: 12),
                    onChanged: (value) =>
                        setState(() => _sort = value ?? 'newest'),
                  ),
                ],
              ),
              Text(
                '${leads.length} of ${all.length} leads',
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
              const SizedBox(height: 8),
              if (leads.isEmpty)
                LGEmptyState(
                  icon: Icons.person_search_rounded,
                  title: all.isEmpty ? 'No leads yet' : 'Nothing here',
                  subtitle: all.isEmpty
                      ? 'Captured leads from your chat widget show up here.'
                      : 'Try another stage, urgency or search.',
                )
              else
                for (final lead in leads)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: _LeadCard(
                      lead: lead,
                      businessId: businessId,
                      stageColor: _stageColor(lead.status),
                      onChanged: () => _refresh(businessId),
                    ),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _PipelineMetric extends StatelessWidget {
  const _PipelineMetric({required this.value, required this.label});
  final String value, label;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(value, style: LGText.inter(size: 16, weight: FontWeight.w700)),
      const SizedBox(height: 3),
      Text(label, style: LGText.inter(size: 10.5, color: LGColors.textMuted)),
    ],
  );
}

class _LeadCard extends StatelessWidget {
  final CapturedLead lead;
  final int businessId;
  final Color stageColor;
  final VoidCallback onChanged;
  const _LeadCard({
    required this.lead,
    required this.businessId,
    required this.stageColor,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFF111B2C),
      elevation: 0,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => showModalBottomSheet(
          context: context,
          isScrollControlled: true,
          backgroundColor: LGColors.surface,
          shape: const RoundedRectangleBorder(
            borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
          ),
          builder: (_) => LeadEditSheet(
            lead: lead,
            businessId: businessId,
            onSaved: onChanged,
          ),
        ),
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  CircleAvatar(
                    radius: 22,
                    backgroundColor: stageColor.withValues(alpha: .12),
                    child: Text(
                      lead.name.isNotEmpty
                          ? lead.name.characters.first.toUpperCase()
                          : '?',
                      style: LGText.inter(
                        size: 17,
                        weight: FontWeight.w700,
                        color: stageColor,
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          lead.name.isNotEmpty ? lead.name : 'Unnamed lead',
                          style: LGText.inter(
                            size: 16,
                            weight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 5),
                        Text(
                          lead.email.isNotEmpty
                              ? lead.email
                              : lead.phone.isNotEmpty
                              ? lead.phone
                              : 'No contact info',
                          style: LGText.inter(
                            size: 12,
                            color: LGColors.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  const Icon(
                    Icons.north_east_rounded,
                    size: 18,
                    color: LGColors.textMuted,
                  ),
                ],
              ),
              const SizedBox(height: 18),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  LGStatusPill(label: lead.status, color: stageColor),
                  LGStatusPill(
                    label: '${lead.urgency.toLowerCase()} priority',
                    color: lead.urgency == 'CRITICAL'
                        ? LGColors.danger
                        : lead.urgency == 'HIGH'
                        ? LGColors.warning
                        : LGColors.textMuted,
                  ),
                  if (lead.estimatedValue != null)
                    LGStatusPill(
                      label: NumberFormat.simpleCurrency(
                        decimalDigits: 0,
                      ).format(lead.estimatedValue),
                      color: LGColors.green,
                    ),
                ],
              ),
              const SizedBox(height: 16),
              const Divider(height: 1, color: LGColors.border),
              const SizedBox(height: 12),
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                spacing: 16,
                runSpacing: 8,
                children: [
                  Text(
                    'Added ${DateFormat.MMMd().format(lead.createdAt)}',
                    style: LGText.inter(size: 11, color: LGColors.textMuted),
                  ),
                  Text(
                    'Update stage & value →',
                    style: LGText.inter(
                      size: 12,
                      weight: FontWeight.w600,
                      color: LGColors.cyan,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class LeadEditSheet extends StatefulWidget {
  final CapturedLead lead;
  final int businessId;
  final VoidCallback onSaved;
  const LeadEditSheet({
    super.key,
    required this.lead,
    required this.businessId,
    required this.onSaved,
  });

  @override
  State<LeadEditSheet> createState() => _LeadEditSheetState();
}

class _LeadEditSheetState extends State<LeadEditSheet> {
  late String _status = widget.lead.status;
  late final _valueCtrl = TextEditingController(
    text: widget.lead.estimatedValue?.toStringAsFixed(2) ?? '',
  );
  late final _notesCtrl = TextEditingController(text: widget.lead.notes);
  DateTime? _followUpAt;
  int? _assignedTo;
  bool _saving = false;
  Future<List<TeamMember>>? _teamFuture;

  @override
  void initState() {
    super.initState();
    _followUpAt = widget.lead.followUpAt;
    _assignedTo = widget.lead.assignedTo;
    Session.instance.currentTenantId().then((tenantId) {
      if (tenantId != null && mounted) {
        setState(() {
          _teamFuture = DashboardApi.instance.listTeam(tenantId);
        });
      }
    });
  }

  @override
  void dispose() {
    _valueCtrl.dispose();
    _notesCtrl.dispose();
    super.dispose();
  }

  Future<void> _pickFollowUp() async {
    final date = await showDatePicker(
      context: context,
      initialDate: _followUpAt ?? DateTime.now(),
      firstDate: DateTime.now().subtract(const Duration(days: 365)),
      lastDate: DateTime.now().add(const Duration(days: 365 * 2)),
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(_followUpAt ?? DateTime.now()),
    );
    if (time == null) return;
    setState(() {
      _followUpAt = DateTime(date.year, date.month, date.day, time.hour, time.minute);
    });
  }

  bool _converting = false;
  String? _convertError;

  /// Turns the lead into a sales deal (once: a converted lead opens its
  /// existing deal). The lead and its conversation are left as they are.
  Future<void> _convert() async {
    setState(() {
      _converting = true;
      _convertError = null;
    });
    try {
      final result = await DashboardApi.instance.convertLead(widget.businessId, widget.lead.id);
      if (!mounted) return;
      final navigator = Navigator.of(context);
      navigator.pop();
      widget.onSaved();
      navigator.push(
        MaterialPageRoute(
          builder: (_) => DealDetailScreen(
            businessId: widget.businessId,
            dealId: result.dealId,
            initialMessage: result.alreadyConverted
                ? 'This lead is already a deal.'
                : 'Deal created from the lead. The lead and its conversation are unchanged.',
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        setState(() => _convertError = e is ApiException ? e.message : 'Could not turn this lead into a deal.');
      }
    } finally {
      if (mounted) setState(() => _converting = false);
    }
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    try {
      await DashboardApi.instance.updateLead(
        widget.businessId,
        widget.lead.id,
        status: _status,
        estimatedValue: double.tryParse(_valueCtrl.text.trim()),
        notes: _notesCtrl.text,
        followUpAt: _followUpAt,
        assignedTo: _assignedTo,
        clearAssignedTo: _assignedTo == null,
      );
      widget.onSaved();
      if (mounted) Navigator.of(context).pop();
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final lead = widget.lead;
    return DraggableScrollableSheet(
      initialChildSize: 0.85,
      minChildSize: 0.4,
      maxChildSize: 0.95,
      expand: false,
      builder: (context, scrollController) => SingleChildScrollView(
        controller: scrollController,
        child: Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            lead.name.isNotEmpty ? lead.name : 'Unnamed lead',
            style: LGText.orbitron(size: 18),
          ),
          const SizedBox(height: 4),
          if (lead.email.isNotEmpty)
            Text(
              lead.email,
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            ),
          if (lead.phone.isNotEmpty)
            Text(
              lead.phone,
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            ),
          const SizedBox(height: 20),
          Text(
            'Stage',
            style: LGText.inter(
              size: 12,
              weight: FontWeight.w700,
              color: LGColors.textMuted,
            ),
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final stage in CapturedLead.stageChoices)
                ChoiceChip(
                  label: Text(stage),
                  selected: _status == stage,
                  onSelected: (_) => setState(() => _status = stage),
                  selectedColor: LGColors.cyan.withValues(alpha: 0.25),
                  backgroundColor: LGColors.surfaceAlt,
                  labelStyle: LGText.inter(
                    size: 12,
                    color: _status == stage
                        ? LGColors.cyan
                        : LGColors.textMuted,
                  ),
                ),
            ],
          ),
          const SizedBox(height: 20),
          TextField(
            controller: _valueCtrl,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.attach_money_rounded),
              hintText: 'Estimated deal value',
            ),
          ),
          const SizedBox(height: 16),
          InkWell(
            onTap: _pickFollowUp,
            borderRadius: BorderRadius.circular(12),
            child: InputDecorator(
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.event_rounded),
                hintText: 'Next follow-up',
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      _followUpAt != null
                          ? DateFormat('MMM d, y · h:mm a').format(_followUpAt!)
                          : 'Not scheduled',
                      style: LGText.inter(size: 14),
                    ),
                  ),
                  if (_followUpAt != null)
                    IconButton(
                      icon: const Icon(Icons.clear_rounded, size: 18),
                      onPressed: () => setState(() => _followUpAt = null),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          FutureBuilder<List<TeamMember>>(
            future: _teamFuture,
            builder: (context, snapshot) {
              final team = snapshot.data ?? [];
              return DropdownButtonFormField<int?>(
                initialValue: _assignedTo,
                dropdownColor: LGColors.surfaceAlt,
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.person_outline_rounded),
                  labelText: 'Assigned to',
                ),
                items: [
                  const DropdownMenuItem(value: null, child: Text('Unassigned')),
                  for (final member in team)
                    DropdownMenuItem(
                      value: member.userId,
                      child: Text(member.username),
                    ),
                ],
                onChanged: (v) => setState(() => _assignedTo = v),
              );
            },
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _notesCtrl,
            minLines: 2,
            maxLines: 5,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.notes_rounded),
              hintText: 'Notes',
            ),
          ),
          const SizedBox(height: 20),
          GradientButton(
            label: 'SAVE CHANGES',
            loading: _saving,
            onPressed: _save,
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: _converting ? null : _convert,
            icon: const Icon(Icons.handshake_outlined),
            label: const Text('Turn into a deal'),
          ),
          if (_convertError != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                _convertError!,
                style: LGText.inter(size: 12, color: LGColors.danger),
              ),
            ),
        ],
      ),
        ),
      ),
    );
  }
}
