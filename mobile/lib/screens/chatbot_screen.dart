import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Business-scoped Chatbot Manager: the bot list (businesses/{id}/bots/)
// and persona editing (name/tone/greeting via bots/{id}/ PUT). Knowledge
// base stats and the crawl/retrain button now live in knowledge_screen.dart.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import 'sandbox_screen.dart';
import '../services/guide.dart';

class ChatbotScreen extends StatefulWidget {
  const ChatbotScreen({super.key});

  @override
  State<ChatbotScreen> createState() => _ChatbotScreenState();
}

class _ChatbotScreenState extends State<ChatbotScreen> {
  int? _loadedForBusinessId;
  Future<List<ChatbotPersona>>? _future;
  void _loadIfNeeded(int businessId) {
    if (_loadedForBusinessId == businessId) return;
    _loadedForBusinessId = businessId;
    _future = DashboardApi.instance.listBots(businessId);
  }

  Future<void> _refresh(int businessId) async {
    setState(() {
      _future = DashboardApi.instance.listBots(businessId);
    });
    await _future;
  }

  bool _statusBusy = false;

  Future<void> _changeStatus(
    int businessId,
    Future<Business> Function() action,
  ) async {
    setState(() => _statusBusy = true);
    try {
      await action();
      if (mounted) await context.read<AppState>().refreshSelectedBusiness();
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _statusBusy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final businessId = app.selectedBusinessId;
    if (businessId == null) return const SizedBox.shrink();
    _loadIfNeeded(businessId);
    final status = app.selectedBusiness?.status ?? 'DRAFT';
    // Members can try bots but not change them or the business's status.
    final canManage = app.canManageSelected;

    return AppRefreshIndicator(
      color: LGColors.cyan,
      onRefresh: () => _refresh(businessId),
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 24, 20, 32),
        physics: const AlwaysScrollableScrollPhysics(),
        children: [
          Row(
            children: [
              const LGIconBadge(icon: Icons.smart_toy_rounded, size: 32),
              const SizedBox(width: 10),
              Expanded(
                child: Text('Chatbots', style: LGText.orbitron(size: 18)),
              ),
              IconButton(
                tooltip: 'Test a bot',
                icon: const Icon(
                  Icons.science_outlined,
                  color: LGColors.purple,
                ),
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => SandboxScreen(businessId: businessId),
                  ),
                ),
              ),
              if (canManage)
                IconButton(
                  tooltip: 'Add chatbot',
                  icon: const Icon(
                    Icons.add_circle_rounded,
                    color: LGColors.cyan,
                  ),
                  onPressed: () => _showAddBotSheet(
                    context,
                    businessId,
                    () => _refresh(businessId),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            'Give every department its own voice. Customize a bot and try its replies.',
            style: LGText.inter(
              size: 13,
              color: LGColors.textMuted,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 14),
          if (!canManage)
            Text(
              'Only the owner or an admin can change bots or pause replies.',
              style: LGText.inter(size: 12, color: LGColors.textMuted),
            )
          else if (status == 'READY')
            SizedBox(
              width: double.infinity,
              child: GradientButton(
                label: 'GO LIVE',
                loading: _statusBusy,
                onPressed: () => _changeStatus(
                  businessId,
                  () => DashboardApi.instance.goLive(businessId),
                ),
              ),
            )
          else if (status == 'LIVE')
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: _statusBusy
                    ? null
                    : () => _changeStatus(
                        businessId,
                        () => DashboardApi.instance.archiveBusiness(businessId),
                      ),
                icon: const Icon(Icons.pause_circle_outline_rounded, size: 18),
                label: const Text('Pause replies'),
              ),
            )
          else if (status == 'PAUSED')
            SizedBox(
              width: double.infinity,
              child: GradientButton(
                label: 'RESUME REPLIES',
                loading: _statusBusy,
                onPressed: () => _changeStatus(
                  businessId,
                  () => DashboardApi.instance.reactivateBusiness(businessId),
                ),
              ),
            ),
          const SizedBox(height: 18),
          FutureBuilder<List<ChatbotPersona>>(
            future: _future,
            builder: (context, snapshot) {
              if (snapshot.connectionState != ConnectionState.done) {
                return const Padding(
                  padding: EdgeInsets.symmetric(vertical: 32),
                  child: Center(child: AppLoader(color: LGColors.cyan)),
                );
              }
              if (snapshot.hasError) {
                return const Padding(
                  padding: EdgeInsets.symmetric(vertical: 12),
                  child: LGEmptyState(
                    icon: Icons.wifi_off_rounded,
                    title: 'Could not load chatbots',
                    subtitle: 'Pull down to try again.',
                  ),
                );
              }
              final bots = snapshot.data ?? [];
              if (bots.isEmpty) {
                return const LGEmptyState(
                  icon: Icons.smart_toy_outlined,
                  title: 'Your first chatbot',
                  subtitle: 'Tap + to create a bot for this business.',
                );
              }
              return Column(
                children: [
                  for (final (i, bot) in bots.indexed)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: GuideTarget(
                        i == 0 ? 'chatbot.personality' : 'chatbot.bot$i',
                        child: _BotCard(
                          bot: bot,
                          businessId: businessId,
                          canManage: canManage,
                          onChanged: () => _refresh(businessId),
                        ),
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

void _showAddBotSheet(
  BuildContext context,
  int businessId,
  VoidCallback onCreated,
) {
  // A new bot only needs a name up front - tone/greeting are edited right
  // after via the same bot-detail sheet used for existing bots.
  final nameCtrl = TextEditingController();
  bool busy = false;
  String? error;

  showModalBottomSheet(
    context: context,
    isScrollControlled: true,
    backgroundColor: LGColors.surface,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
    ),
    builder: (sheetContext) => StatefulBuilder(
      builder: (sheetContext, setState) => Padding(
        padding: EdgeInsets.only(
          left: 24,
          right: 24,
          top: 24,
          bottom: MediaQuery.of(sheetContext).viewInsets.bottom + 24,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('New Bot', style: LGText.orbitron(size: 18)),
            const SizedBox(height: 6),
            Text(
              'Add a bot per department (e.g. Sales, Support) - visitors '
              'pick one when they open the chat widget.',
              style: LGText.inter(size: 13, color: LGColors.textMuted),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: nameCtrl,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.smart_toy_rounded),
                hintText: 'Bot name (e.g. Ava)',
              ),
            ),
            if (error != null) ...[
              const SizedBox(height: 8),
              Text(
                error!,
                style: LGText.inter(size: 12, color: LGColors.danger),
              ),
            ],
            const SizedBox(height: 20),
            GradientButton(
              label: 'ADD BOT',
              loading: busy,
              onPressed: () async {
                if (nameCtrl.text.trim().isEmpty) {
                  setState(() => error = 'Enter a name for this bot.');
                  return;
                }
                setState(() {
                  busy = true;
                  error = null;
                });
                try {
                  await DashboardApi.instance.createBot(
                    businessId,
                    nameCtrl.text.trim(),
                  );
                  onCreated();
                  if (sheetContext.mounted) Navigator.of(sheetContext).pop();
                } on ApiException catch (e) {
                  setState(() {
                    error = e.message;
                    busy = false;
                  });
                } catch (_) {
                  setState(() {
                    error = 'Could not add bot. Try again.';
                    busy = false;
                  });
                }
              },
            ),
          ],
        ),
      ),
    ),
  );
}

class _BotCard extends StatelessWidget {
  final ChatbotPersona bot;
  final int businessId;
  final VoidCallback onChanged;
  final bool canManage;
  const _BotCard({
    required this.bot,
    required this.businessId,
    required this.onChanged,
    this.canManage = true,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: !canManage
            ? () => ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text(
                    'Only the owner or an admin can change bots. Use the test button to try one.',
                  ),
                ),
              )
            : () => showModalBottomSheet(
                context: context,
                isScrollControlled: true,
                backgroundColor: LGColors.surface,
                shape: const RoundedRectangleBorder(
                  borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                ),
                builder: (_) => BotEditSheet(
                  bot: bot,
                  businessId: businessId,
                  onSaved: onChanged,
                ),
              ),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              Container(
                width: 44,
                height: 44,
                decoration: const BoxDecoration(
                  gradient: LGColors.accentGradient,
                  shape: BoxShape.circle,
                ),
                child: Center(
                  child: Text(
                    bot.name.isNotEmpty ? bot.name[0].toUpperCase() : '?',
                    style: LGText.orbitron(size: 18, color: Colors.white),
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          bot.name,
                          style: LGText.inter(
                            size: 14,
                            weight: FontWeight.w700,
                          ),
                        ),
                        if (bot.isDefault) ...[
                          const SizedBox(width: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 6,
                              vertical: 1,
                            ),
                            decoration: BoxDecoration(
                              color: LGColors.cyan.withValues(alpha: 0.15),
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              'DEFAULT',
                              style: LGText.inter(
                                size: 9,
                                weight: FontWeight.w700,
                                color: LGColors.cyan,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text(
                      bot.languages.length == 1 && bot.languages.first == 'en'
                          ? (ChatbotPersona.toneChoices[bot.tone] ?? bot.tone)
                          : '${ChatbotPersona.toneChoices[bot.tone] ?? bot.tone} · ${bot.languages.map((c) => ChatbotPersona.languageChoices[c] ?? c).join(', ')}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
              const Icon(
                Icons.chevron_right_rounded,
                color: LGColors.textMuted,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class BotEditSheet extends StatefulWidget {
  final ChatbotPersona bot;
  final int businessId;
  final VoidCallback onSaved;
  const BotEditSheet({
    super.key,
    required this.bot,
    required this.businessId,
    required this.onSaved,
  });

  @override
  State<BotEditSheet> createState() => _BotEditSheetState();
}

class _BotEditSheetState extends State<BotEditSheet> {
  late final _nameCtrl = TextEditingController(text: widget.bot.name);
  late final _greetingCtrl = TextEditingController(text: widget.bot.greeting);
  late String _tone = widget.bot.tone;
  late final List<String> _languages = List<String>.from(widget.bot.languages);
  bool _saving = false;
  bool _deleting = false;

  @override
  void dispose() {
    _nameCtrl.dispose();
    _greetingCtrl.dispose();
    super.dispose();
  }

  Future<void> _save({bool setDefault = false}) async {
    if (_languages.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Choose at least one language.')),
      );
      return;
    }
    setState(() => _saving = true);
    try {
      final greeting = _greetingCtrl.text.trim();
      await DashboardApi.instance.updateBot(
        widget.businessId,
        widget.bot.id,
        name: _nameCtrl.text.trim(),
        tone: _tone,
        languages: _languages,
        // The backend field can't be saved as an empty string (it always
        // needs a real greeting) - omitting it here on a cleared field
        // leaves the bot's existing greeting untouched instead of failing
        // the whole save with no feedback.
        greeting: greeting.isEmpty ? null : greeting,
        isDefault: setDefault ? true : null,
      );
      widget.onSaved();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              e is ApiException ? e.message : 'Could not save that bot.',
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _delete() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        backgroundColor: LGColors.surface,
        title: Text('Delete ${widget.bot.name}?'),
        content: const Text(
          'This bot will stop answering visitors immediately.',
        ),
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
    if (confirmed != true) return;
    setState(() => _deleting = true);
    try {
      await DashboardApi.instance.deleteBot(widget.businessId, widget.bot.id);
      widget.onSaved();
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _deleting = false);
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
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text('Edit Bot', style: LGText.orbitron(size: 18)),
              ),
              if (!widget.bot.isDefault)
                TextButton(
                  onPressed: _saving ? null : () => _save(setDefault: true),
                  child: const Text('Set as default'),
                ),
            ],
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _nameCtrl,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.badge_rounded),
              hintText: 'Name',
            ),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _tone,
            dropdownColor: LGColors.surfaceAlt,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.mood_rounded),
            ),
            items: [
              for (final entry in ChatbotPersona.toneChoices.entries)
                DropdownMenuItem(value: entry.key, child: Text(entry.value)),
            ],
            onChanged: (v) => setState(() => _tone = v ?? _tone),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              const Icon(
                Icons.translate_rounded,
                color: LGColors.textMuted,
                size: 20,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Languages — the first one you pick is the default',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final entry in ChatbotPersona.languageChoices.entries)
                FilterChip(
                  label: Text(entry.value),
                  selected: _languages.contains(entry.key),
                  onSelected: (selected) => setState(() {
                    if (selected) {
                      _languages.add(entry.key);
                    } else {
                      _languages.remove(entry.key);
                    }
                  }),
                ),
            ],
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _greetingCtrl,
            minLines: 2,
            maxLines: 4,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.waving_hand_rounded),
              hintText: 'Greeting message',
            ),
          ),
          const SizedBox(height: 20),
          GradientButton(
            label: 'SAVE CHANGES',
            loading: _saving,
            onPressed: () => _save(),
          ),
          const SizedBox(height: 10),
          SizedBox(
            width: double.infinity,
            child: TextButton.icon(
              onPressed: _deleting ? null : _delete,
              style: TextButton.styleFrom(foregroundColor: LGColors.danger),
              icon: _deleting
                  ? const SizedBox(
                      height: 16,
                      width: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.delete_outline_rounded, size: 18),
              label: const Text('Delete this bot'),
            ),
          ),
        ],
      ),
    );
  }
}
