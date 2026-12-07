// Mirrors receptionist.html's Campaigns page - outbound sequence
// management (name/channel/daily limit, a message+delay step sequence
// builder, start/pause, adding leads). Only the Email channel is actually
// connected today, same as web. Was entirely missing from mobile.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/outbound_api.dart';
import '../theme.dart';

class CampaignsScreen extends StatefulWidget {
  const CampaignsScreen({super.key});

  @override
  State<CampaignsScreen> createState() => _CampaignsScreenState();
}

class _CampaignsScreenState extends State<CampaignsScreen> {
  Future<List<Campaign>>? _future;

  @override
  void initState() {
    super.initState();
    _future = OutboundApi.instance.listCampaigns();
  }

  Future<void> _refresh() async {
    final future = OutboundApi.instance.listCampaigns();
    setState(() {
      _future = future;
    });
    await future;
  }

  Color _statusColor(String status) => switch (status) {
    'ACTIVE' => LGColors.green,
    'PAUSED' => LGColors.warning,
    'COMPLETED' => LGColors.cyan,
    _ => LGColors.textMuted,
  };

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      color: LGColors.cyan,
      onRefresh: _refresh,
      child: FutureBuilder<List<Campaign>>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final campaigns = snapshot.data ?? [];
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              Row(
                children: [
                  const LGIconBadge(icon: Icons.campaign_rounded, size: 28),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('Campaigns', style: LGText.orbitron(size: 17)),
                        Text(
                          'Outbound sequences to your leads',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: 'New campaign',
                    icon: const Icon(Icons.add_circle_rounded, color: LGColors.cyan),
                    onPressed: () => showModalBottomSheet(
                      context: context,
                      isScrollControlled: true,
                      useSafeArea: true,
                      backgroundColor: LGColors.surface,
                      shape: const RoundedRectangleBorder(
                        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                      ),
                      builder: (_) => _NewCampaignSheet(onCreated: _refresh),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: LGColors.warning.withValues(alpha: .1),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.info_outline_rounded, size: 16, color: LGColors.warning),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Email is the only connected channel right now.',
                        style: LGText.inter(size: 11.5, color: LGColors.textMuted),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              if (campaigns.isEmpty)
                const LGEmptyState(
                  icon: Icons.campaign_outlined,
                  title: 'No campaigns yet',
                  subtitle: 'Tap + to create your first outbound sequence.',
                )
              else
                for (final campaign in campaigns)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Material(
                      color: LGColors.surfaceAlt,
                      borderRadius: BorderRadius.circular(14),
                      child: InkWell(
                        borderRadius: BorderRadius.circular(14),
                        onTap: () async {
                          await Navigator.of(context).push(
                            MaterialPageRoute(
                              builder: (_) => CampaignDetailScreen(campaignId: campaign.id),
                            ),
                          );
                          _refresh();
                        },
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      campaign.name,
                                      style: LGText.inter(size: 15, weight: FontWeight.w700),
                                    ),
                                  ),
                                  LGStatusPill(
                                    label: campaign.status,
                                    color: _statusColor(campaign.status),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Text(
                                '${campaign.leadCount} leads · ${campaign.totalSent} sent',
                                style: LGText.inter(size: 12, color: LGColors.textMuted),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _NewCampaignSheet extends StatefulWidget {
  final VoidCallback onCreated;
  const _NewCampaignSheet({required this.onCreated});

  @override
  State<_NewCampaignSheet> createState() => _NewCampaignSheetState();
}

class _NewCampaignSheetState extends State<_NewCampaignSheet> {
  final _name = TextEditingController();
  final _description = TextEditingController();
  final _dailyLimit = TextEditingController(text: '50');
  String _channel = 'EMAIL';
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _description.dispose();
    _dailyLimit.dispose();
    super.dispose();
  }

  Future<void> _create() async {
    if (_name.text.trim().isEmpty) {
      setState(() => _error = 'Enter a campaign name.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await OutboundApi.instance.createCampaign(
        name: _name.text.trim(),
        description: _description.text.trim(),
        primaryChannel: _channel,
        dailyLimit: int.tryParse(_dailyLimit.text.trim()) ?? 50,
      );
      widget.onCreated();
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('New Campaign', style: LGText.orbitron(size: 18)),
            const SizedBox(height: 16),
            TextField(
              controller: _name,
              decoration: const InputDecoration(hintText: 'Campaign name'),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _description,
              minLines: 2,
              maxLines: 4,
              decoration: const InputDecoration(hintText: 'Description'),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<String>(
              initialValue: _channel,
              dropdownColor: LGColors.surfaceAlt,
              decoration: const InputDecoration(labelText: 'Channel'),
              items: [
                for (final channel in Campaign.channelChoices)
                  DropdownMenuItem(
                    value: channel,
                    child: Text(
                      Campaign.connectedChannels.contains(channel)
                          ? channel
                          : '$channel (not connected yet)',
                    ),
                  ),
              ],
              onChanged: (v) => setState(() => _channel = v ?? _channel),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _dailyLimit,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(labelText: 'Daily send limit'),
            ),
            if (_error != null) ...[
              const SizedBox(height: 10),
              Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
            ],
            const SizedBox(height: 20),
            GradientButton(label: 'CREATE CAMPAIGN', loading: _busy, onPressed: _create),
          ],
        ),
      ),
    );
  }
}

class CampaignDetailScreen extends StatefulWidget {
  final int campaignId;
  const CampaignDetailScreen({super.key, required this.campaignId});

  @override
  State<CampaignDetailScreen> createState() => _CampaignDetailScreenState();
}

class _CampaignDetailScreenState extends State<CampaignDetailScreen> {
  Future<(Campaign, List<CampaignLead>)>? _future;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  void _load() {
    _future = Future.wait([
      OutboundApi.instance.getCampaign(widget.campaignId),
      OutboundApi.instance.campaignLeads(widget.campaignId),
    ]).then((r) => (r[0] as Campaign, r[1] as List<CampaignLead>));
  }

  Future<void> _toggleStatus(Campaign campaign) async {
    setState(() => _busy = true);
    try {
      if (campaign.status == 'ACTIVE') {
        await OutboundApi.instance.pauseCampaign(widget.campaignId);
      } else {
        await OutboundApi.instance.startCampaign(widget.campaignId);
      }
      if (mounted) setState(_load);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(title: Text('Campaign', style: LGText.orbitron(size: 16))),
      body: FutureBuilder<(Campaign, List<CampaignLead>)>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final data = snapshot.data;
          if (data == null) {
            return const Center(child: Text('Could not load this campaign.'));
          }
          final (campaign, leads) = data;
          return ListView(
            padding: const EdgeInsets.all(20),
            children: [
              Text(campaign.name, style: LGText.orbitron(size: 20)),
              if (campaign.description.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text(
                  campaign.description,
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
              ],
              const SizedBox(height: 16),
              Wrap(
                spacing: 20,
                runSpacing: 10,
                children: [
                  _Stat(label: 'Leads', value: '${campaign.leadCount}'),
                  _Stat(label: 'Sent', value: '${campaign.totalSent}'),
                  _Stat(label: 'Reply rate', value: '${campaign.replyRate}%'),
                  _Stat(label: 'Meetings', value: '${campaign.meetingRate}%'),
                ],
              ),
              const SizedBox(height: 20),
              Row(
                children: [
                  Expanded(
                    child: GradientButton(
                      label: campaign.status == 'ACTIVE' ? 'PAUSE' : 'START',
                      loading: _busy,
                      onPressed: () => _toggleStatus(campaign),
                    ),
                  ),
                  const SizedBox(width: 10),
                  OutlinedButton(
                    onPressed: _busy
                        ? null
                        : () async {
                            final messenger = ScaffoldMessenger.of(context);
                            final n = await OutboundApi.instance.processDueCampaignSends();
                            if (mounted) {
                              messenger.showSnackBar(
                                SnackBar(content: Text('$n message${n == 1 ? '' : 's'} sent.')),
                              );
                              setState(_load);
                            }
                          },
                    child: const Text('Check for sends'),
                  ),
                ],
              ),
              const SizedBox(height: 24),
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: Text(
                  'Sequence (${campaign.steps.length} steps)',
                  style: LGText.inter(size: 14, weight: FontWeight.w700),
                ),
                children: [
                  for (final step in campaign.steps)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: LGColors.surfaceAlt,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              step.stepType == 'DELAY'
                                  ? 'Wait ${step.delayDays}d ${step.delayHours}h'
                                  : 'Step ${step.order + 1} · ${step.channel}',
                              style: LGText.inter(size: 12, weight: FontWeight.w700),
                            ),
                            if (step.subject.isNotEmpty) ...[
                              const SizedBox(height: 4),
                              Text(step.subject, style: LGText.inter(size: 12)),
                            ],
                            if (step.messageTemplate.isNotEmpty) ...[
                              const SizedBox(height: 4),
                              Text(
                                step.messageTemplate,
                                style: LGText.inter(size: 12, color: LGColors.textMuted),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  if (campaign.steps.isEmpty)
                    Text(
                      'No sequence steps yet.',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                ],
              ),
              const SizedBox(height: 16),
              Text('Leads in this campaign', style: LGText.inter(size: 14, weight: FontWeight.w700)),
              const SizedBox(height: 10),
              if (leads.isEmpty)
                Text(
                  'No leads added yet.',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                )
              else
                for (final lead in leads)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Material(
                      color: LGColors.surfaceAlt,
                      borderRadius: BorderRadius.circular(12),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    lead.leadName.isNotEmpty ? lead.leadName : lead.leadEmail,
                                    style: LGText.inter(size: 13, weight: FontWeight.w600),
                                  ),
                                  Text(
                                    'Sent ${lead.totalSent}${lead.hasReplied ? ' · replied' : ''}',
                                    style: LGText.inter(size: 11, color: LGColors.textMuted),
                                  ),
                                ],
                              ),
                            ),
                            LGStatusPill(label: lead.status),
                          ],
                        ),
                      ),
                    ),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _Stat extends StatelessWidget {
  final String label;
  final String value;
  const _Stat({required this.label, required this.value});

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(value, style: LGText.inter(size: 18, weight: FontWeight.w700)),
      Text(label, style: LGText.inter(size: 11, color: LGColors.textMuted)),
    ],
  );
}
