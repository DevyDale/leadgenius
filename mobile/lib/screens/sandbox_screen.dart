// Owner-facing bot test chat + AI connection diagnostics - mirrors
// receptionist.html's Chat Bots sandbox panel ("Test conversation" with
// quick prompts, response time, and "AI connection details"). Uses the
// dedicated /sandbox/ endpoint (never /chat/): side-effect-free, doesn't
// create leads or count against trial/plan conversation limits.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';

class SandboxScreen extends StatefulWidget {
  final int businessId;
  const SandboxScreen({super.key, required this.businessId});

  @override
  State<SandboxScreen> createState() => _SandboxScreenState();
}

class _SandboxScreenState extends State<SandboxScreen> {
  Future<List<ChatbotPersona>>? _botsFuture;
  int? _botId;
  final List<({bool fromUser, String text})> _messages = [];
  final _inputCtrl = TextEditingController();
  final _scrollCtrl = ScrollController();
  bool _sending = false;
  int? _lastElapsedMs;
  bool _showDiagnostics = false;
  Future<AiConnectionStatus>? _aiStatusFuture;

  static const _quickPrompts = ['Services', 'Opening hours', 'Talk to a person'];

  @override
  void initState() {
    super.initState();
    _botsFuture = DashboardApi.instance.listBots(widget.businessId).then((bots) {
      if (bots.isNotEmpty && mounted) {
        setState(() => _botId = bots.firstWhere((b) => b.isDefault, orElse: () => bots.first).id);
      }
      return bots;
    });
  }

  @override
  void dispose() {
    _inputCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _reset() {
    setState(() {
      _messages.clear();
      _lastElapsedMs = null;
    });
  }

  Future<void> _send([String? text]) async {
    final message = (text ?? _inputCtrl.text).trim();
    if (message.isEmpty || _botId == null || _sending) return;
    setState(() {
      _messages.add((fromUser: true, text: message));
      _sending = true;
      _inputCtrl.clear();
    });
    _scrollToBottom();
    try {
      final history = [
        for (final m in _messages)
          {'role': m.fromUser ? 'user' : 'assistant', 'content': m.text},
      ];
      final reply = await DashboardApi.instance.sandboxChat(
        widget.businessId,
        botId: _botId!,
        message: message,
        history: history.length > 1 ? history.sublist(0, history.length - 1) : [],
      );
      if (!mounted) return;
      setState(() {
        _messages.add((fromUser: false, text: reply.reply));
        _lastElapsedMs = reply.elapsedMs;
      });
      _scrollToBottom();
    } on ApiException catch (e) {
      if (mounted) {
        setState(() => _messages.add((fromUser: false, text: 'Error: ${e.message}')));
      }
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollCtrl.hasClients) return;
      _scrollCtrl.animateTo(
        _scrollCtrl.position.maxScrollExtent,
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOut,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(
        title: Text('Test conversation', style: LGText.orbitron(size: 16)),
        actions: [
          IconButton(
            tooltip: 'Reset',
            onPressed: _reset,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: FutureBuilder<List<ChatbotPersona>>(
        future: _botsFuture,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final bots = snapshot.data ?? [];
          if (bots.isEmpty) {
            return const Center(child: Text('Add a chatbot first to test it here.'));
          }
          return Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                child: DropdownButtonFormField<int>(
                  initialValue: _botId,
                  dropdownColor: LGColors.surfaceAlt,
                  decoration: const InputDecoration(
                    prefixIcon: Icon(Icons.smart_toy_rounded),
                    labelText: 'Testing',
                  ),
                  items: [
                    for (final bot in bots)
                      DropdownMenuItem(value: bot.id, child: Text(bot.name)),
                  ],
                  onChanged: (v) => setState(() {
                    _botId = v;
                    _reset();
                  }),
                ),
              ),
              Expanded(
                child: _messages.isEmpty
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(24),
                          child: Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            alignment: WrapAlignment.center,
                            children: [
                              for (final p in _quickPrompts)
                                ActionChip(
                                  label: Text(p),
                                  onPressed: () => _send(p),
                                ),
                            ],
                          ),
                        ),
                      )
                    : ListView.builder(
                        controller: _scrollCtrl,
                        padding: const EdgeInsets.all(16),
                        itemCount: _messages.length,
                        itemBuilder: (context, i) {
                          final m = _messages[i];
                          return Align(
                            alignment: m.fromUser
                                ? Alignment.centerRight
                                : Alignment.centerLeft,
                            child: Container(
                              margin: const EdgeInsets.symmetric(vertical: 4),
                              constraints: const BoxConstraints(maxWidth: 280),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                                vertical: 10,
                              ),
                              decoration: BoxDecoration(
                                gradient: m.fromUser ? LGColors.accentGradient : null,
                                color: m.fromUser ? null : LGColors.surfaceAlt,
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Text(
                                m.text,
                                style: LGText.inter(
                                  size: 13.5,
                                  color: m.fromUser ? Colors.white : LGColors.textPrimary,
                                ),
                              ),
                            ),
                          );
                        },
                      ),
              ),
              if (_lastElapsedMs != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text(
                    'Replied in ${_lastElapsedMs}ms · test messages never create leads',
                    style: LGText.inter(size: 11, color: LGColors.textMuted),
                  ),
                ),
              Theme(
                data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                child: ExpansionTile(
                  title: Text(
                    'AI connection details',
                    style: LGText.inter(size: 13, weight: FontWeight.w600),
                  ),
                  onExpansionChanged: (open) {
                    setState(() => _showDiagnostics = open);
                  },
                  children: [
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          OutlinedButton(
                            onPressed: () => setState(() {
                              _aiStatusFuture =
                                  DashboardApi.instance.checkAi(widget.businessId);
                            }),
                            child: const Text('Check AI connection'),
                          ),
                          if (_showDiagnostics && _aiStatusFuture != null) ...[
                            const SizedBox(height: 12),
                            FutureBuilder<AiConnectionStatus>(
                              future: _aiStatusFuture,
                              builder: (context, snap) {
                                if (snap.connectionState != ConnectionState.done) {
                                  return const AppLoaderInline();
                                }
                                final ai = snap.data;
                                if (ai == null) {
                                  return Text(
                                    'Could not check the AI connection.',
                                    style: LGText.inter(size: 12, color: LGColors.danger),
                                  );
                                }
                                return Row(
                                  children: [
                                    Icon(
                                      ai.connected
                                          ? Icons.check_circle_rounded
                                          : Icons.error_outline_rounded,
                                      color: ai.connected ? LGColors.green : LGColors.danger,
                                      size: 18,
                                    ),
                                    const SizedBox(width: 8),
                                    Text(
                                      ai.connected
                                          ? 'Connected (${ai.model ?? ai.status})'
                                          : 'Not connected (${ai.status})',
                                      style: LGText.inter(size: 12.5),
                                    ),
                                  ],
                                );
                              },
                            ),
                          ],
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              SafeArea(
                top: false,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _inputCtrl,
                          enabled: !_sending,
                          decoration: const InputDecoration(
                            hintText: 'Type a test message…',
                          ),
                          onSubmitted: _send,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Material(
                        color: Colors.transparent,
                        child: Ink(
                          decoration: const BoxDecoration(
                            gradient: LGColors.accentGradient,
                            shape: BoxShape.circle,
                          ),
                          child: IconButton(
                            onPressed: _sending ? null : () => _send(),
                            icon: _sending
                                ? const SizedBox(
                                    height: 18,
                                    width: 18,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                      color: Colors.white,
                                    ),
                                  )
                                : const Icon(Icons.send_rounded, color: Colors.white),
                          ),
                        ),
                      ),
                    ],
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

class AppLoaderInline extends StatelessWidget {
  const AppLoaderInline({super.key});
  @override
  Widget build(BuildContext context) => const SizedBox(
    height: 16,
    width: 16,
    child: CircularProgressIndicator(strokeWidth: 2, color: LGColors.cyan),
  );
}
