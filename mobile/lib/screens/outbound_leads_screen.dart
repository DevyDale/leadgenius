// Mirrors receptionist.html's "Leads" (outbound) page - manually-added or
// API-sourced contacts for cold outreach, a separate surface from the
// chatbot-captured Lead Pipeline (leads_screen.dart). Was entirely missing
// from mobile.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/outbound_api.dart';
import '../theme.dart';

class OutboundLeadsScreen extends StatefulWidget {
  const OutboundLeadsScreen({super.key});

  @override
  State<OutboundLeadsScreen> createState() => _OutboundLeadsScreenState();
}

class _OutboundLeadsScreenState extends State<OutboundLeadsScreen> {
  Future<List<OutboundLead>>? _future;
  String _search = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  void _load() {
    _future = OutboundApi.instance.listLeads();
  }

  Future<void> _refresh() async {
    setState(_load);
    await _future;
  }

  Future<void> _delete(OutboundLead lead) async {
    try {
      await OutboundApi.instance.deleteLead(lead.id);
      if (mounted) setState(_load);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      color: LGColors.cyan,
      onRefresh: _refresh,
      child: FutureBuilder<List<OutboundLead>>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final all = snapshot.data ?? [];
          final leads = all
              .where(
                (l) => '${l.fullName} ${l.email} ${l.company}'
                    .toLowerCase()
                    .contains(_search.toLowerCase()),
              )
              .toList();
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              Row(
                children: [
                  const LGIconBadge(icon: Icons.contacts_rounded, size: 28),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('Leads', style: LGText.orbitron(size: 17)),
                        Text(
                          'Outbound contacts for campaigns',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: 'New lead',
                    icon: const Icon(Icons.add_circle_rounded, color: LGColors.cyan),
                    onPressed: () => showModalBottomSheet(
                      context: context,
                      isScrollControlled: true,
                      useSafeArea: true,
                      backgroundColor: LGColors.surface,
                      shape: const RoundedRectangleBorder(
                        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                      ),
                      builder: (_) => _NewLeadSheet(onCreated: () => setState(_load)),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              TextField(
                decoration: const InputDecoration(
                  hintText: 'Search name, email or company',
                  prefixIcon: Icon(Icons.search),
                ),
                onChanged: (v) => setState(() => _search = v),
              ),
              const SizedBox(height: 16),
              if (leads.isEmpty)
                LGEmptyState(
                  icon: Icons.person_search_rounded,
                  title: all.isEmpty ? 'No leads yet' : 'Nothing here',
                  subtitle: all.isEmpty
                      ? 'Add a lead or capture them via your API webhook.'
                      : 'Try a different search.',
                )
              else
                for (final lead in leads)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: _LeadRow(lead: lead, onDelete: () => _delete(lead)),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _LeadRow extends StatelessWidget {
  final OutboundLead lead;
  final VoidCallback onDelete;
  const _LeadRow({required this.lead, required this.onDelete});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      borderRadius: BorderRadius.circular(14),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Row(
          children: [
            CircleAvatar(
              radius: 20,
              backgroundColor: LGColors.cyan.withValues(alpha: .15),
              child: Text(
                lead.fullName.isNotEmpty ? lead.fullName[0].toUpperCase() : '?',
                style: LGText.inter(size: 15, weight: FontWeight.w700, color: LGColors.cyan),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    lead.fullName.isNotEmpty ? lead.fullName : 'Unnamed',
                    style: LGText.inter(size: 14, weight: FontWeight.w700),
                  ),
                  Text(
                    [
                      lead.company,
                      lead.email,
                    ].where((s) => s.isNotEmpty).join(' · '),
                    style: LGText.inter(size: 11.5, color: LGColors.textMuted),
                  ),
                ],
              ),
            ),
            LGStatusPill(label: lead.status),
            const SizedBox(width: 4),
            if (lead.campaignCount > 0)
              Padding(
                padding: const EdgeInsets.only(left: 6),
                child: Text(
                  '${lead.campaignCount} campaign${lead.campaignCount == 1 ? '' : 's'}',
                  style: LGText.inter(size: 10.5, color: LGColors.textMuted),
                ),
              ),
            IconButton(
              icon: const Icon(Icons.delete_outline_rounded, size: 18, color: LGColors.danger),
              onPressed: () async {
                final confirmed = await showDialog<bool>(
                  context: context,
                  builder: (dialogContext) => AlertDialog(
                    backgroundColor: LGColors.surface,
                    title: Text('Delete ${lead.fullName.isEmpty ? 'this lead' : lead.fullName}?'),
                    actions: [
                      TextButton(
                        onPressed: () => Navigator.pop(dialogContext, false),
                        child: const Text('Cancel'),
                      ),
                      TextButton(
                        onPressed: () => Navigator.pop(dialogContext, true),
                        child: Text('Delete', style: TextStyle(color: LGColors.danger)),
                      ),
                    ],
                  ),
                );
                if (confirmed == true) onDelete();
              },
            ),
          ],
        ),
      ),
    );
  }
}

class _NewLeadSheet extends StatefulWidget {
  final VoidCallback onCreated;
  const _NewLeadSheet({required this.onCreated});

  @override
  State<_NewLeadSheet> createState() => _NewLeadSheetState();
}

class _NewLeadSheetState extends State<_NewLeadSheet> {
  final _first = TextEditingController();
  final _last = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  final _company = TextEditingController();
  final _title = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_first, _last, _email, _phone, _company, _title]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _create() async {
    if (_first.text.trim().isEmpty && _last.text.trim().isEmpty) {
      setState(() => _error = 'Enter at least a first or last name.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await OutboundApi.instance.createLead(
        firstName: _first.text.trim(),
        lastName: _last.text.trim(),
        email: _email.text.trim(),
        phone: _phone.text.trim(),
        company: _company.text.trim(),
        jobTitle: _title.text.trim(),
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
            Text('New Lead', style: LGText.orbitron(size: 18)),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _first,
                    decoration: const InputDecoration(hintText: 'First name'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: _last,
                    decoration: const InputDecoration(hintText: 'Last name'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _email,
              keyboardType: TextInputType.emailAddress,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.email_outlined),
                hintText: 'Email',
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _phone,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.phone_outlined),
                hintText: 'Phone',
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _company,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.business_outlined),
                hintText: 'Company',
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _title,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.badge_outlined),
                hintText: 'Job title',
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: 10),
              Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
            ],
            const SizedBox(height: 20),
            GradientButton(label: 'ADD LEAD', loading: _busy, onPressed: _create),
          ],
        ),
      ),
    );
  }
}
