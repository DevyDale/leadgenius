import 'package:leadgenius_mobile/widgets/app_loader.dart';
// "Take over the chat yourself with one tap, anytime" (onboarding step 3):
// every conversation still open (ACTIVE or ESCALATED) so the owner can jump
// straight into replying, reusing the same priority-queue data as the Feed
// tab but filtered to what's actually actionable right now. Visually
// matches Home: a branded header, a wide status pill, and conversations
// grouped into clear sections instead of one flat list.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/dashboard_api.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/dashboard_widgets.dart';
import 'conversation_detail_screen.dart';
import 'feed_screen.dart' show formatTimeAgo;
import '../services/guide.dart';

class TakeoverScreen extends StatefulWidget {
  const TakeoverScreen({super.key, this.loadItems});
  final Future<List<PriorityConversation>> Function(int businessId)? loadItems;

  @override
  State<TakeoverScreen> createState() => _TakeoverScreenState();
}

class _TakeoverScreenState extends State<TakeoverScreen> {
  int? _loadedForBusinessId;
  Future<List<PriorityConversation>>? _future;
  String? _myUsername;
  String _search = '';
  String _filter = 'All';

  @override
  void initState() {
    super.initState();
    Session.instance.currentUsername().then((u) {
      if (mounted) setState(() => _myUsername = u);
    });
  }

  void _loadIfNeeded(int businessId) {
    if (_loadedForBusinessId == businessId) return;
    _loadedForBusinessId = businessId;
    _future = (widget.loadItems ?? DashboardApi.instance.priorityQueue)(
      businessId,
    );
  }

  Future<void> _refresh(int businessId) async {
    setState(() {
      _future = (widget.loadItems ?? DashboardApi.instance.priorityQueue)(
        businessId,
      );
    });
    await _future;
  }

  @override
  Widget build(BuildContext context) {
    final businessId = context.watch<AppState>().selectedBusinessId;
    if (businessId == null) return const SizedBox.shrink();
    _loadIfNeeded(businessId);

    return AppRefreshIndicator(
      color: LGColors.cyan,
      onRefresh: () => _refresh(businessId),
      child: FutureBuilder<List<PriorityConversation>>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: AppLoader(color: LGColors.cyan));
          }
          if (snapshot.hasError) {
            return ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              children: const [
                SizedBox(height: 80),
                LGEmptyState(
                  icon: Icons.wifi_off_rounded,
                  title: 'Could not load conversations',
                  subtitle: 'Check your connection and pull to retry.',
                ),
              ],
            );
          }
          final open = (snapshot.data ?? [])
              .where((c) => c.status != 'CLOSED')
              .toList();
          final filtered = open
              .where(
                (c) =>
                    ('${c.visitorId} ${c.lastMessage} ${c.personaName ?? ''} ${c.handledByUsername ?? ''}')
                        .toLowerCase()
                        .contains(_search.trim().toLowerCase()) &&
                    (_filter == 'All' ||
                        (_filter == 'Needs you'
                            ? c.status == 'ESCALATED'
                            : c.status != 'ESCALATED')),
              )
              .toList();
          final escalated = filtered
              .where((c) => c.status == 'ESCALATED')
              .toList();
          final active = filtered
              .where((c) => c.status != 'ESCALATED')
              .toList();
          return ListView(
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 28),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              const DashboardHeading(
                'Chat',
                'Manage live conversations and step in when customers need you.',
              ),
              const SizedBox(height: 20),
              GuideTarget('inbox.list', child: DashboardMetrics(
                items: [
                  (
                    label: 'Needs a person',
                    value:
                        '${open.where((c) => c.status == 'ESCALATED').length}',
                    detail: 'Waiting for your reply',
                  ),
                  (
                    label: 'Active chats',
                    value:
                        '${open.where((c) => c.status != 'ESCALATED').length}',
                    detail: 'Conversations in progress',
                  ),
                ],
              )),
              const SizedBox(height: 20),
              TextField(
                decoration: const InputDecoration(
                  hintText: 'Search conversations…',
                  prefixIcon: Icon(Icons.search_rounded),
                ),
                onChanged: (value) => setState(() => _search = value),
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final filter in ['All', 'Needs you', 'Active'])
                    ChoiceChip(
                      label: Text(filter),
                      selected: _filter == filter,
                      onSelected: (_) => setState(() => _filter = filter),
                      selectedColor: LGColors.cyan.withValues(alpha: .18),
                      showCheckmark: false,
                    ),
                ],
              ),
              const SizedBox(height: 24),
              if (filtered.isEmpty && open.isNotEmpty)
                const DashboardPanel(
                  child: Text('No conversations match your search or filter.'),
                ),
              if (open.isEmpty)
                const Padding(
                  padding: EdgeInsets.only(top: 40),
                  child: LGEmptyState(
                    icon: Icons.chat_bubble_outline_rounded,
                    title: "You're all caught up",
                    subtitle:
                        'Nothing needs a takeover right now - active '
                        'and escalated conversations show up here.',
                  ),
                )
              else ...[
                if (escalated.isNotEmpty) ...[
                  _SectionLabel(
                    icon: Icons.priority_high_rounded,
                    color: LGColors.danger,
                    title: 'Escalated — needs a human',
                  ),
                  for (final convo in escalated)
                    _TakeoverCard(
                      convo: convo,
                      businessId: businessId,
                      myUsername: _myUsername,
                    ),
                  const SizedBox(height: 14),
                ],
                if (active.isNotEmpty) ...[
                  _SectionLabel(
                    icon: Icons.chat_bubble_rounded,
                    color: LGColors.cyan,
                    title: 'Active conversations',
                  ),
                  for (final convo in active)
                    _TakeoverCard(
                      convo: convo,
                      businessId: businessId,
                      myUsername: _myUsername,
                    ),
                ],
              ],
            ],
          );
        },
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  final IconData icon;
  final Color color;
  final String title;
  const _SectionLabel({
    required this.icon,
    required this.color,
    required this.title,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(
        children: [
          Icon(icon, size: 16, color: color),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              title,
              style: LGText.inter(size: 12.5, weight: FontWeight.w700),
            ),
          ),
        ],
      ),
    );
  }
}

class _TakeoverCard extends StatelessWidget {
  final PriorityConversation convo;
  final int businessId;
  final String? myUsername;
  const _TakeoverCard({
    required this.convo,
    required this.businessId,
    this.myUsername,
  });

  Color get _urgencyColor => switch (convo.urgency) {
    'CRITICAL' => LGColors.danger,
    'HIGH' => LGColors.warning,
    'MEDIUM' => LGColors.cyan,
    _ => LGColors.textMuted,
  };

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Material(
        color: const Color(0xFF111B2C),
        elevation: 0,
        borderRadius: BorderRadius.circular(14),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: () => Navigator.of(context).push(
            MaterialPageRoute(
              builder: (_) => ConversationDetailScreen(
                businessId: businessId,
                conversationId: convo.conversationId,
              ),
            ),
          ),
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(
                    color: _urgencyColor.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(11),
                  ),
                  child: Icon(
                    convo.status == 'ESCALATED'
                        ? Icons.priority_high_rounded
                        : Icons.chat_bubble_rounded,
                    color: _urgencyColor,
                    size: 19,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _HandlerTag(convo: convo, myUsername: myUsername),
                      const SizedBox(height: 5),
                      Text(
                        formatTimeAgo(convo.updatedAt),
                        style: LGText.inter(
                          size: 10,
                          color: LGColors.textMuted,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'Conversation #${convo.conversationId}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: LGText.inter(size: 13, weight: FontWeight.w700),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        convo.lastMessage.isEmpty
                            ? '(no messages yet)'
                            : convo.lastMessage,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: LGText.inter(size: 12.5),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                _ReplyButton(
                  onTap: () => Navigator.of(context).push(
                    MaterialPageRoute(
                      builder: (_) => ConversationDetailScreen(
                        businessId: businessId,
                        conversationId: convo.conversationId,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// A compact circular reply action - replaces a wordy "REPLY" pill (which
/// wrapped awkwardly at tile width) with the same icon-button language as
/// Home's notification bell / add-business buttons, just gradient-filled to
/// read as the tile's primary action.
class _ReplyButton extends StatelessWidget {
  final VoidCallback onTap;
  const _ReplyButton({required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: 'Reply',
      child: Material(
        color: Colors.transparent,
        shape: const CircleBorder(),
        child: Ink(
          decoration: const BoxDecoration(
            gradient: LGColors.accentGradient,
            shape: BoxShape.circle,
          ),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: onTap,
            child: const Padding(
              padding: EdgeInsets.all(9),
              child: Icon(Icons.reply_rounded, color: Colors.white, size: 19),
            ),
          ),
        ),
      ),
    );
  }
}

/// Which bot persona is answering this visitor, or - once a staff member
/// has taken it over - who that is ("You" for the signed-in user). Shown on
/// every chat tile so it's never ambiguous whether the AI or a person is
/// currently talking to the client.
class _HandlerTag extends StatelessWidget {
  final PriorityConversation convo;
  final String? myUsername;
  const _HandlerTag({required this.convo, this.myUsername});
  @override
  Widget build(BuildContext context) {
    final human = convo.handledByUsername;
    final label = human == null
        ? 'AI · ${convo.personaName ?? 'Receptionist'}'
        : 'Staff · ${human == myUsername ? 'You' : human}';
    return Tooltip(
      message: label,
      child: Text(
        label,
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        style: LGText.inter(
          size: 11,
          weight: FontWeight.w600,
          color: human == null ? LGColors.cyan : LGColors.purple,
        ),
      ),
    );
  }
}
