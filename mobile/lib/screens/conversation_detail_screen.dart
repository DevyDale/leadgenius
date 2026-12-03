import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Mirrors receptionist.html's notification drawer conversation thread:
// full message history (visitor/assistant/staff) plus a reply box that
// posts as the business owner (Phase 6's "reply" half of the Unified
// Inbox). Reused by both the Feed tab (tap a priority conversation) and
// the Takeover tab (tap any open conversation).
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';

class ConversationDetailScreen extends StatefulWidget {
  final int businessId;
  final int conversationId;
  const ConversationDetailScreen({
    super.key,
    required this.businessId,
    required this.conversationId,
  });

  @override
  State<ConversationDetailScreen> createState() =>
      _ConversationDetailScreenState();
}

class _ConversationDetailScreenState extends State<ConversationDetailScreen> {
  Future<ConversationDetail>? _future;
  final _replyCtrl = TextEditingController();
  bool _sending = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _replyCtrl.dispose();
    super.dispose();
  }

  void _load() {
    _future = DashboardApi.instance.conversationDetail(
      widget.businessId,
      widget.conversationId,
    );
  }

  Future<void> _send({bool resolve = false}) async {
    if (_sending || (_replyCtrl.text.trim().isEmpty && !resolve)) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      await DashboardApi.instance.replyToConversation(
        widget.businessId,
        widget.conversationId,
        _replyCtrl.text.trim().isEmpty
            ? "Marking this conversation resolved."
            : _replyCtrl.text.trim(),
        resolve: resolve,
      );
      if (!mounted) return;
      _replyCtrl.clear();
      setState(_load);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    } catch (_) {
      if (!mounted) return;
      setState(() => _error = 'Could not send reply.');
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(
        title: Text(
          'Conversation',
          style: LGText.orbitron(size: 16, color: LGColors.cyan),
        ),
      ),
      body: FutureBuilder<ConversationDetail>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: AppLoader(color: LGColors.cyan));
          }
          if (snapshot.hasError || !snapshot.hasData) {
            return Center(
              child: Text(
                'Could not load this conversation.',
                style: LGText.inter(size: 14, color: LGColors.textMuted),
              ),
            );
          }
          final convo = snapshot.data!;
          return Column(
            children: [
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 8,
                ),
                child: Row(
                  children: [
                    _StatusChip(status: convo.status),
                    const SizedBox(width: 8),
                    _HandlerChip(convo: convo),
                    const Spacer(),
                    if (convo.status != 'CLOSED')
                      TextButton.icon(
                        onPressed: _sending ? null : () => _send(resolve: true),
                        icon: const Icon(
                          Icons.check_circle_outline_rounded,
                          size: 18,
                          color: LGColors.green,
                        ),
                        label: Text(
                          'Resolve',
                          style: LGText.inter(size: 13, color: LGColors.green),
                        ),
                      ),
                  ],
                ),
              ),
              Expanded(
                child: ListView.builder(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  itemCount: convo.messages.length,
                  itemBuilder: (context, i) => _MessageBubble(
                    message: convo.messages[i],
                    personaName: convo.personaName,
                    handledByUsername: convo.handledByUsername,
                  ),
                ),
              ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Text(
                    _error!,
                    style: LGText.inter(size: 12, color: LGColors.danger),
                  ),
                ),
              SafeArea(
                top: false,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _replyCtrl,
                          enabled: !_sending,
                          minLines: 1,
                          maxLines: 4,
                          decoration: const InputDecoration(
                            hintText: 'Reply as yourself…',
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Material(
                        color: Colors.transparent,
                        child: Ink(
                          decoration: const BoxDecoration(
                            color: LGColors.cyan,
                            shape: BoxShape.circle,
                          ),
                          child: IconButton(
                            tooltip: 'Send reply',
                            onPressed: _sending ? null : () => _send(),
                            icon: _sending
                                ? const SizedBox(
                                    width: 18,
                                    height: 18,
                                    child: AppLoader(
                                      compact: true,
                                      color: Colors.white,
                                    ),
                                  )
                                : const Icon(
                                    Icons.send_rounded,
                                    color: Colors.white,
                                  ),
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

class _StatusChip extends StatelessWidget {
  final String status;
  const _StatusChip({required this.status});

  Color get _color => switch (status) {
    'ESCALATED' => LGColors.danger,
    'CLOSED' => LGColors.textMuted,
    _ => LGColors.green,
  };

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: _color.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Text(
        status,
        style: LGText.inter(
          size: 11,
          weight: FontWeight.w700,
          color: _color,
        ).copyWith(letterSpacing: 0.5),
      ),
    );
  }
}

/// Shows who's currently talking to this visitor at a glance - the bot
/// persona's name, or whichever staff member has taken the conversation
/// over - at the top of the chat room, next to the status chip.
class _HandlerChip extends StatelessWidget {
  final ConversationDetail convo;
  const _HandlerChip({required this.convo});

  @override
  Widget build(BuildContext context) {
    final handledBy = convo.handledByUsername;
    final isHuman = handledBy != null;
    final color = isHuman ? LGColors.purple : LGColors.cyan;
    final label = isHuman ? handledBy : (convo.personaName ?? 'AI bot');
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            isHuman ? Icons.person_rounded : Icons.smart_toy_rounded,
            size: 12,
            color: color,
          ),
          const SizedBox(width: 4),
          Text(
            label,
            style: LGText.inter(
              size: 11,
              weight: FontWeight.w700,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  final ChatMessage message;
  final String? personaName;
  final String? handledByUsername;
  const _MessageBubble({
    required this.message,
    this.personaName,
    this.handledByUsername,
  });

  @override
  Widget build(BuildContext context) {
    final fromOwnerOrBot = message.role != 'VISITOR';
    final label = switch (message.role) {
      'STAFF' => handledByUsername ?? 'Staff',
      'ASSISTANT' => personaName ?? 'Bot',
      _ => 'Visitor',
    };
    return Align(
      alignment: fromOwnerOrBot ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 8),
        constraints: BoxConstraints(
          maxWidth: MediaQuery.sizeOf(context).width * .82,
        ),
        child: Column(
          crossAxisAlignment: fromOwnerOrBot
              ? CrossAxisAlignment.end
              : CrossAxisAlignment.start,
          children: [
            Material(
              color: fromOwnerOrBot ? null : LGColors.surfaceAlt,
              elevation: 2,
              borderRadius: BorderRadius.only(
                topLeft: const Radius.circular(14),
                topRight: const Radius.circular(14),
                bottomLeft: Radius.circular(fromOwnerOrBot ? 14 : 4),
                bottomRight: Radius.circular(fromOwnerOrBot ? 4 : 14),
              ),
              child: Ink(
                decoration: BoxDecoration(
                  color: fromOwnerOrBot
                      ? const Color(0xFF12323D)
                      : const Color(0xFF192334),
                  border: Border.all(
                    color: fromOwnerOrBot
                        ? LGColors.cyan.withValues(alpha: .3)
                        : LGColors.border,
                  ),
                  borderRadius: BorderRadius.only(
                    topLeft: const Radius.circular(14),
                    topRight: const Radius.circular(14),
                    bottomLeft: Radius.circular(fromOwnerOrBot ? 14 : 4),
                    bottomRight: Radius.circular(fromOwnerOrBot ? 4 : 14),
                  ),
                ),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 10,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        label,
                        style: LGText.inter(
                          size: 10,
                          weight: FontWeight.w700,
                          color: fromOwnerOrBot
                              ? LGColors.cyan
                              : LGColors.textMuted,
                        ).copyWith(letterSpacing: 0.5),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        message.text,
                        style: LGText.inter(
                          size: 14,
                          color: fromOwnerOrBot
                              ? Colors.white
                              : LGColors.textPrimary,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.only(top: 3, left: 4, right: 4),
              child: Text(
                _formatTimestamp(message.createdAt),
                style: LGText.inter(size: 10, color: LGColors.textMuted),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _formatTimestamp(DateTime when) {
  final local = when.toLocal();
  final now = DateTime.now();
  final sameDay =
      local.year == now.year &&
      local.month == now.month &&
      local.day == now.day;
  return sameDay
      ? DateFormat.jm().format(local)
      : DateFormat('MMM d, h:mm a').format(local);
}
