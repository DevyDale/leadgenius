// Dale, the LeadGenius guide: a floating button on every tab that opens a
// chat cloud. Dale answers from the product guide and the business's own
// records (looked up read-only on the server), suggests pages to open, and
// keeps every chat in a history shared with the web dashboard
// (services/dale_guide.dart). Mirrors receptionist.html's Dale panel.
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

import '../services/dale_guide.dart';
import '../services/guide.dart';
import '../theme.dart';
import 'guide_cards.dart';

/// Web page ids Dale may link to, mapped to the app tab that holds them
/// (home_shell.dart: Home, Inbox, Leads, Business, Account).
const Map<String, int> daleTabFor = guideTabFor;

/// Starts at bottom-right; retains the user's position while switching tabs.
class DraggableDale extends StatefulWidget {
  const DraggableDale({
    super.key,
    required this.child,
    required this.currentScreen,
    this.onOpenTab,
  });
  final Widget child;
  final String currentScreen;
  final ValueChanged<int>? onOpenTab;
  @override
  State<DraggableDale> createState() => _DraggableDaleState();
}

class _DraggableDaleState extends State<DraggableDale> {
  Offset? _position;
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, bounds) {
      final padding = MediaQuery.paddingOf(context);
      final left = padding.left + 12;
      final top = padding.top + 12;
      final right = math.max(left, bounds.maxWidth - padding.right - 66);
      final bottom = math.max(top, bounds.maxHeight - 70);
      Offset clamp(Offset p) =>
          Offset(p.dx.clamp(left, right), p.dy.clamp(top, bottom));
      final position = clamp(_position ?? Offset(right, bottom));
      return Stack(
        children: [
          Positioned.fill(child: widget.child),
          Positioned(
            left: position.dx,
            top: position.dy,
            child: GestureDetector(
              key: const ValueKey('dale-drag-handle'),
              onPanUpdate: (details) => setState(
                () => _position = clamp(
                  (_position == null ? position : clamp(_position!)) +
                      details.delta,
                ),
              ),
              child: DaleFab(
                currentScreen: widget.currentScreen,
                onOpenTab: widget.onOpenTab,
              ),
            ),
          ),
        ],
      );
    },
  );
}

class DaleFab extends StatefulWidget {
  final String currentScreen;
  final ValueChanged<int>? onOpenTab;
  final DaleController? controller;
  const DaleFab({
    super.key,
    required this.currentScreen,
    this.onOpenTab,
    this.controller,
  });

  @override
  State<DaleFab> createState() => _DaleFabState();
}

class _DaleFabState extends State<DaleFab> with TickerProviderStateMixin {
  late final DaleController _controller = widget.controller ?? DaleController();
  final _fabKey = GlobalKey();
  OverlayEntry? _entry;
  // Created up front: a lazy controller first touched in dispose() looks up
  // the (already deactivated) widget tree and throws on sign-out.
  late final AnimationController _pop;
  Timer? _firstLoad;
  final _guide = GuideContext.instance;

  @override
  void initState() {
    super.initState();
    _pop = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 360),
      reverseDuration: const Duration(milliseconds: 220),
    );
    _controller.visitScreen(widget.currentScreen);
    _wireGuide();
    _guide.addListener(_guideChanged);
    // The badge (setup steps left) needs the context; load it once the
    // app has settled, never in the way of the first screen.
    _firstLoad = Timer(const Duration(milliseconds: 2500), _loadGuide);
  }

  void _wireGuide() {
    GuideRouter.instance.openTab = widget.onOpenTab;
    GuideSpotlight.instance
      ..businessId = (() => daleBusinessId)
      ..refreshContext = _guide.refresh
      ..say = ((text, {cards = const []}) =>
          _controller.say(text, cards: cards));
  }

  void _guideChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _loadGuide() =>
      _guide.load(daleBusinessId, daleWebPage(widget.currentScreen));

  @override
  void didUpdateWidget(covariant DaleFab oldWidget) {
    super.didUpdateWidget(oldWidget);
    _wireGuide();
    if (oldWidget.currentScreen != widget.currentScreen) {
      _controller.visitScreen(widget.currentScreen);
      if (_entry != null || _guide.data != null) _loadGuide();
    }
  }

  @override
  void dispose() {
    _firstLoad?.cancel();
    _guide.removeListener(_guideChanged);
    _entry?.remove();
    _pop.dispose();
    if (widget.controller == null) _controller.dispose();
    super.dispose();
  }

  void _toggle() {
    if (_entry != null) {
      _close();
    } else {
      _openCloud();
    }
  }

  void _openCloud() {
    final box = _fabKey.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize) return;
    final fabTopLeft = box.localToGlobal(Offset.zero);
    final fabSize = box.size;
    final fabRight = fabTopLeft.dx + fabSize.width;
    final screen = MediaQuery.of(context).size;

    final bubbleWidth = math.min(340.0, screen.width - 32);
    final media = MediaQuery.of(context);
    final safeTop = media.padding.top + 12;
    final safeBottom = media.padding.bottom + media.viewInsets.bottom + 12;
    final bubbleHeight = math.min(
      520.0,
      math.min(screen.height * 0.68, screen.height - safeTop - safeBottom),
    );
    final rightInset = (screen.width - fabRight).clamp(
      12.0,
      math.max(12.0, screen.width - bubbleWidth - 12),
    );
    final preferredTop = fabTopLeft.dy - bubbleHeight - 14;
    final popupTop =
        (preferredTop >= safeTop
                ? preferredTop
                : fabTopLeft.dy + fabSize.height + 14)
            .clamp(
              safeTop,
              math.max(safeTop, screen.height - safeBottom - bubbleHeight),
            );
    final bottomInset = screen.height - popupTop - bubbleHeight;
    _firstLoad?.cancel();
    _loadGuide();
    GuideApi.event(
      'opened',
      businessId: daleBusinessId,
      page: daleWebPage(widget.currentScreen),
    );

    _entry = OverlayEntry(
      builder: (_) => _DaleCloudOverlay(
        controller: _controller,
        pop: _pop,
        width: bubbleWidth,
        height: bubbleHeight,
        right: rightInset.toDouble(),
        bottom: bottomInset,
        tailInset: fabSize.width / 2,
        onClose: _close,
        onOpenPage: widget.onOpenTab == null
            ? null
            : (page) {
                if (!daleTabFor.containsKey(page)) return;
                _close();
                GuideRouter.instance.go({'page': page});
              },
      ),
    );
    Overlay.of(context).insert(_entry!);
    _pop.forward(from: 0);
  }

  Future<void> _close() async {
    await _pop.reverse();
    _entry?.remove();
    _entry = null;
  }

  @override
  Widget build(BuildContext context) {
    final left = _guide.badge;
    return Tooltip(
      message: left > 0
          ? 'Dale, your LeadGenius guide: $left setup ${left == 1 ? 'step' : 'steps'} left'
          : 'Dale, your LeadGenius guide',
      child: Stack(
        clipBehavior: Clip.none,
        children: [_fab(), if (left > 0) _badge(left)],
      ),
    );
  }

  Widget _badge(int left) => Positioned(
    right: -2,
    top: -2,
    child: IgnorePointer(
      child: Container(
        key: const ValueKey('dale-setup-badge'),
        constraints: const BoxConstraints(minWidth: 20),
        height: 20,
        padding: const EdgeInsets.symmetric(horizontal: 5),
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: LGColors.pink,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: LGColors.background, width: 2),
        ),
        child: Text(
          '$left',
          style: LGText.inter(
            size: 10.5,
            weight: FontWeight.w800,
            color: Colors.white,
          ),
        ),
      ),
    ),
  );

  Widget _fab() {
    return SizedBox(
      key: _fabKey,
      width: 54,
      height: 54,
      child: DecoratedBox(
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          gradient: const LinearGradient(
            colors: [LGColors.cyan, LGColors.purple],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
          boxShadow: [
            BoxShadow(
              color: LGColors.cyan.withValues(alpha: .35),
              blurRadius: 16,
              offset: const Offset(0, 4),
            ),
          ],
        ),
        child: Material(
          color: Colors.transparent,
          shape: const CircleBorder(),
          child: InkWell(
            customBorder: const CircleBorder(),
            onTap: _toggle,
            child: ClipOval(
              child: Padding(
                padding: const EdgeInsets.all(3),
                child: Transform.scale(
                  scale: 1.2,
                  child: Align(
                    alignment: const Alignment(0, -0.28),
                    child: Lottie.asset(
                      'assets/dale_robot.json',
                      fit: BoxFit.contain,
                      repeat: true,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Full-screen overlay: a dismiss barrier behind an animated speech-bubble
/// ("chat cloud") anchored to the FAB's exact on-screen position, with a
/// rounded panel anchored above the button, stationary while open.
class _DaleCloudOverlay extends StatefulWidget {
  final DaleController controller;
  final AnimationController pop;
  final double width;
  final double height;
  final double right;
  final double bottom;
  final double tailInset;
  final VoidCallback onClose;
  final ValueChanged<String>? onOpenPage;

  const _DaleCloudOverlay({
    required this.controller,
    required this.pop,
    required this.width,
    required this.height,
    required this.right,
    required this.bottom,
    required this.tailInset,
    required this.onClose,
    this.onOpenPage,
  });

  @override
  State<_DaleCloudOverlay> createState() => _DaleCloudOverlayState();
}

class _DaleCloudOverlayState extends State<_DaleCloudOverlay> {
  @override
  Widget build(BuildContext context) {
    final scale = CurvedAnimation(
      parent: widget.pop,
      curve: Curves.easeOutBack,
    );
    final fade = CurvedAnimation(
      parent: widget.pop,
      curve: const Interval(0, 0.6, curve: Curves.easeOut),
    );
    return Stack(
      children: [
        Positioned.fill(
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: widget.onClose,
            child: AnimatedBuilder(
              animation: widget.pop,
              builder: (_, _) => Container(
                color: Colors.black.withValues(alpha: 0.28 * widget.pop.value),
              ),
            ),
          ),
        ),
        Positioned(
          right: widget.right,
          bottom: widget.bottom,
          child: GestureDetector(
            // swallow taps on the bubble itself so they don't hit the barrier
            onTap: () {},
            child: AnimatedBuilder(
              animation: widget.pop,
              builder: (_, child) {
                return Opacity(
                  opacity: fade.value,
                  child: ScaleTransition(
                    scale: scale,
                    alignment: Alignment.bottomRight,
                    child: child,
                  ),
                );
              },
              child: Material(
                type: MaterialType.transparency,
                child: _DaleCloudBubble(
                  controller: widget.controller,
                  width: widget.width,
                  height: widget.height,
                  tailInset: widget.tailInset,
                  onClose: widget.onClose,
                  onOpenPage: widget.onOpenPage,
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _DaleCloudBubble extends StatefulWidget {
  final DaleController controller;
  final double width;
  final double height;
  final double tailInset;
  final VoidCallback onClose;
  final ValueChanged<String>? onOpenPage;

  const _DaleCloudBubble({
    required this.controller,
    required this.width,
    required this.height,
    required this.tailInset,
    required this.onClose,
    this.onOpenPage,
  });

  @override
  State<_DaleCloudBubble> createState() => _DaleCloudBubbleState();
}

class _DaleCloudBubbleState extends State<_DaleCloudBubble> {
  final _inputCtrl = TextEditingController();
  final _scrollCtrl = ScrollController();
  bool _showHistory = false;
  final _guide = GuideContext.instance;
  final Set<DaleMessage> _rated = {};
  Timer? _autoShow;

  @override
  void initState() {
    super.initState();
    widget.controller.addListener(_onChanged);
    _guide.addListener(_guideChanged);
    widget.controller.restoreLastChat();
  }

  void _guideChanged() {
    if (mounted) setState(() {});
  }

  late final GuideCardHost _host = GuideCardHost(
    businessId: daleBusinessId,
    close: widget.onClose,
    say: (text, {cards = const []}) =>
        widget.controller.say(text, cards: cards),
    ask: _send,
    dismiss: _guide.dismiss,
  );

  /// The guide's home: setup progress, what needs the user, this screen,
  /// and the questions it answers best. Built only from the loaded context.
  Widget? _homeView() {
    final data = _guide.data;
    if (data == null) return null;
    final progress = _guide.progress;
    final recs = _guide.recommendations;
    final here = _guide.page;
    final active = _guide.activeWalkthrough;
    final walks = [
      for (final w in (data['walkthroughs'] as List? ?? const []))
        if (w is Map) w,
    ];
    final activeWalk = active == null
        ? null
        : walks.where((w) => w['id'] == active['id']).firstOrNull;
    // The same four as the web: three the guide answers from real state,
    // plus this screen's own most useful question.
    final asks = [
      'What should I do next?',
      'What does this page do?',
      'Is my assistant working?',
      ...widget.controller.quickReplies.take(1),
    ];
    Widget heading(String text) => Padding(
      padding: const EdgeInsets.only(top: 12, bottom: 0),
      child: Text(
        text.toUpperCase(),
        style: LGText.inter(
          size: 10.5,
          weight: FontWeight.w800,
          color: LGColors.textMuted,
        ),
      ),
    );
    return Column(
      key: const ValueKey('dale-guide-home'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (activeWalk != null &&
            activeWalk['completed'] != true &&
            activeWalk['startable'] == true)
          GuideRecommendation(
            {
              'id': 'continue',
              'kind': 'setup',
              'title': 'Carry on: ${activeWalk['title']}',
              'detail': 'Pick up where you left off.',
              'action': {
                'type': 'walkthrough',
                'id': activeWalk['id'],
                'label': 'Continue',
              },
            },
            host: GuideCardHost(
              businessId: daleBusinessId,
              close: widget.onClose,
              say: _host.say,
              ask: _send,
            ),
          ),
        if (progress != null && progress['complete'] != true)
          GuideProgressCard(progress, host: _host),
        if (recs.isNotEmpty) ...[
          heading('Worth a look'),
          for (final r in recs) GuideRecommendation(r, host: _host),
        ],
        if (here != null) ...[
          heading('You’re on ${here['title']}'),
          GuideFeatureCard(here, host: _host, compact: true),
        ],
        heading('Ask me'),
        const SizedBox(height: 6),
        _QuickAsks(asks: asks, onAsk: _send),
        const SizedBox(height: 4),
        Row(
          children: [
            Expanded(
              child: Text(
                'Suggestions and setup reminders',
                style: LGText.inter(size: 11.5, color: LGColors.textMuted),
              ),
            ),
            Switch(
              key: const ValueKey('dale-proactive'),
              value: _guide.proactive,
              onChanged: (on) => _guide.setProactive(on),
            ),
          ],
        ),
        const Divider(height: 18, color: LGColors.border),
      ],
    );
  }

  Widget _feedback(DaleMessage m) {
    if (_rated.contains(m)) {
      return Padding(
        padding: const EdgeInsets.only(top: 4, left: 4),
        child: Text(
          'Thanks for the feedback.',
          style: LGText.inter(size: 10.5, color: LGColors.textMuted),
        ),
      );
    }
    void rate(bool up) {
      setState(() => _rated.add(m));
      GuideApi.event(
        'feedback',
        businessId: daleBusinessId,
        subject: m.cards.isNotEmpty ? '${m.cards.first['type']}' : 'answer',
        page: daleWebPage(widget.controller.currentScreen),
        outcome: up ? 'up' : 'down',
      );
    }

    return Row(
      children: [
        Text(
          'Helpful?',
          style: LGText.inter(size: 10.5, color: LGColors.textMuted),
        ),
        IconButton(
          tooltip: 'Helpful',
          visualDensity: VisualDensity.compact,
          iconSize: 15,
          onPressed: () => rate(true),
          icon: const Icon(
            Icons.thumb_up_alt_outlined,
            color: LGColors.textMuted,
          ),
        ),
        IconButton(
          tooltip: 'Not helpful',
          visualDensity: VisualDensity.compact,
          iconSize: 15,
          onPressed: () => rate(false),
          icon: const Icon(
            Icons.thumb_down_alt_outlined,
            color: LGColors.textMuted,
          ),
        ),
      ],
    );
  }

  void _toggleHistory() {
    setState(() => _showHistory = !_showHistory);
    if (_showHistory) widget.controller.loadThreads();
  }

  Future<void> _openThread(int id) async {
    if (await widget.controller.openThread(id) && mounted) {
      setState(() => _showHistory = false);
    }
  }

  Future<bool> _confirm(String title, String body) async =>
      await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: Text(title),
          content: Text(body),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialog, false),
              child: const Text('Keep'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(dialog, true),
              child: const Text('Delete'),
            ),
          ],
        ),
      ) ==
      true;

  Widget _history() {
    final c = widget.controller;
    final threads = c.threads;
    Widget note(String text, {Color? color}) => Padding(
      padding: const EdgeInsets.all(18),
      child: Text(
        text,
        textAlign: TextAlign.center,
        style: LGText.inter(
          size: 12.5,
          color: color ?? LGColors.textMuted,
          height: 1.4,
        ),
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 10, 8, 2),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  'Past chats',
                  style: LGText.inter(size: 13, weight: FontWeight.w700),
                ),
              ),
              if (threads != null && threads.isNotEmpty)
                TextButton(
                  onPressed: () async {
                    if (await _confirm(
                      'Delete all chats?',
                      'Your chats with Dale will be deleted on the web and in the app.',
                    )) {
                      await c.deleteAll();
                      if (mounted) setState(() => _showHistory = false);
                    }
                  },
                  child: const Text('Delete all'),
                ),
            ],
          ),
        ),
        if (c.historyError != null)
          note(c.historyError!, color: LGColors.danger),
        Expanded(
          child: c.loadingThreads && threads == null
              ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
              : threads == null || threads.isEmpty
              ? (c.historyError == null
                    ? Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(
                            Icons.forum_outlined,
                            size: 30,
                            color: LGColors.cyan.withValues(alpha: .7),
                          ),
                          note(
                            'No past chats yet. What you ask Dale is saved here, in the app and on the web.',
                          ),
                        ],
                      )
                    : const SizedBox.shrink())
              : ListView.separated(
                  padding: const EdgeInsets.fromLTRB(10, 4, 10, 10),
                  itemCount: threads.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 6),
                  itemBuilder: (context, i) {
                    final t = threads[i];
                    final open = t.id == c.threadId;
                    return Material(
                      color: open
                          ? LGColors.cyan.withValues(alpha: .08)
                          : LGColors.surfaceAlt,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                        side: BorderSide(
                          color: open
                              ? LGColors.cyan.withValues(alpha: .5)
                              : LGColors.border,
                        ),
                      ),
                      child: InkWell(
                        key: ValueKey('dale-thread-${t.id}'),
                        borderRadius: BorderRadius.circular(12),
                        onTap: () => _openThread(t.id),
                        child: Padding(
                          padding: const EdgeInsets.fromLTRB(12, 9, 2, 9),
                          child: Row(
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      t.title,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: LGText.inter(
                                        size: 13,
                                        weight: FontWeight.w700,
                                      ),
                                    ),
                                    if (t.last.isNotEmpty)
                                      Text(
                                        t.last,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: LGText.inter(
                                          size: 11.5,
                                          color: LGColors.textMuted,
                                        ),
                                      ),
                                    if (t.updatedAt != null)
                                      Text(
                                        _when(t.updatedAt!),
                                        style: LGText.inter(
                                          size: 10.5,
                                          color: LGColors.textMuted,
                                        ),
                                      ),
                                  ],
                                ),
                              ),
                              IconButton(
                                tooltip: 'Delete chat',
                                visualDensity: VisualDensity.compact,
                                icon: const Icon(
                                  Icons.delete_outline_rounded,
                                  size: 19,
                                  color: LGColors.textMuted,
                                ),
                                onPressed: () async {
                                  if (await _confirm(
                                    'Delete this chat?',
                                    t.title,
                                  )) {
                                    await c.deleteThread(t.id);
                                  }
                                },
                              ),
                            ],
                          ),
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  static String _when(DateTime t) {
    final d = DateTime.now().difference(t.toLocal());
    if (d.inMinutes < 1) return 'just now';
    if (d.inMinutes < 60) return '${d.inMinutes} min ago';
    if (d.inHours < 24) return '${d.inHours} h ago';
    if (d.inDays < 7) return '${d.inDays} d ago';
    return '${t.toLocal().day}/${t.toLocal().month}/${t.toLocal().year}';
  }

  @override
  void dispose() {
    widget.controller.removeListener(_onChanged);
    _guide.removeListener(_guideChanged);
    _autoShow?.cancel();
    _inputCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _onChanged() {
    if (!mounted) return;
    setState(() {});
    // "Show me where…": take the user there once the answer is visible.
    final fresh = widget.controller.fresh;
    if (fresh != null && widget.onOpenPage != null) {
      widget.controller.fresh = null;
      final go = fresh.cards
          .where((c) => c['type'] == 'navigate' && c['auto'] == true)
          .firstOrNull;
      if (go != null) {
        _autoShow = Timer(
          const Duration(milliseconds: 900),
          () => _host.showMe(go),
        );
      }
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollCtrl.hasClients) return;
      _scrollCtrl.animateTo(
        _scrollCtrl.position.maxScrollExtent,
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOut,
      );
    });
  }

  void _send([String? text]) {
    final value = text ?? _inputCtrl.text;
    if (value.trim().isEmpty) return;
    widget.controller.send(value);
    _inputCtrl.clear();
  }

  @override
  Widget build(BuildContext context) {
    final messages = widget.controller.messages;
    final home = _homeView();
    return Material(
      clipBehavior: Clip.antiAlias,
      shape: const RoundedRectangleBorder(
        side: BorderSide(color: LGColors.border),
        borderRadius: BorderRadius.only(
          topLeft: Radius.circular(22),
          topRight: Radius.circular(22),
          bottomLeft: Radius.circular(22),
        ),
      ),
      color: LGColors.surface,
      elevation: 16,
      shadowColor: Colors.black54,
      child: Container(
        width: widget.width,
        height: widget.height,
        padding: const EdgeInsets.only(bottom: 12),
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 14, 8, 8),
              child: Row(
                children: [
                  const LGIconBadge(icon: Icons.explore_rounded, size: 30),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('Dale', style: LGText.orbitron(size: 15)),
                        Text(
                          'Your LeadGenius guide',
                          style: LGText.inter(
                            size: 10.5,
                            color: LGColors.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    tooltip: 'New chat',
                    onPressed: () {
                      widget.controller.newChat();
                      setState(() => _showHistory = false);
                    },
                    icon: const Icon(Icons.add_comment_outlined, size: 20),
                    visualDensity: VisualDensity.compact,
                  ),
                  IconButton(
                    tooltip: 'Past chats',
                    onPressed: _toggleHistory,
                    color: _showHistory ? LGColors.cyan : null,
                    icon: const Icon(Icons.history_rounded, size: 20),
                    visualDensity: VisualDensity.compact,
                  ),
                  IconButton(
                    tooltip: 'Close',
                    onPressed: widget.onClose,
                    icon: const Icon(Icons.close_rounded, size: 20),
                    visualDensity: VisualDensity.compact,
                  ),
                ],
              ),
            ),
            const Divider(height: 1, color: LGColors.border),
            Expanded(
              child: _showHistory
                  ? _history()
                  : ListView.builder(
                      controller: _scrollCtrl,
                      padding: const EdgeInsets.all(14),
                      itemCount:
                          messages.length +
                          (home == null ? 0 : 1) +
                          (widget.controller.thinking ? 1 : 0),
                      itemBuilder: (context, i) {
                        if (home != null) {
                          if (i == 0) return home;
                          i -= 1;
                        }
                        if (i >= messages.length) {
                          return Align(
                            alignment: Alignment.centerLeft,
                            child: Container(
                              margin: const EdgeInsets.symmetric(vertical: 4),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 13,
                                vertical: 9,
                              ),
                              decoration: BoxDecoration(
                                color: LGColors.surfaceAlt,
                                borderRadius: BorderRadius.circular(13),
                              ),
                              child: Semantics(
                                label: 'Dale is typing',
                                child: Text(
                                  '…',
                                  style: LGText.inter(
                                    size: 13,
                                    color: LGColors.textMuted,
                                  ),
                                ),
                              ),
                            ),
                          );
                        }
                        final m = messages[i];
                        final bubble = Align(
                          alignment: m.fromUser
                              ? Alignment.centerRight
                              : Alignment.centerLeft,
                          child: Container(
                            margin: const EdgeInsets.symmetric(vertical: 4),
                            constraints: BoxConstraints(
                              maxWidth: widget.width * 0.78,
                            ),
                            padding: const EdgeInsets.symmetric(
                              horizontal: 13,
                              vertical: 9,
                            ),
                            decoration: BoxDecoration(
                              gradient: m.fromUser
                                  ? LGColors.accentGradient
                                  : null,
                              color: m.fromUser ? null : LGColors.surfaceAlt,
                              borderRadius: BorderRadius.only(
                                topLeft: const Radius.circular(13),
                                topRight: const Radius.circular(13),
                                bottomLeft: Radius.circular(
                                  m.fromUser ? 13 : 4,
                                ),
                                bottomRight: Radius.circular(
                                  m.fromUser ? 4 : 13,
                                ),
                              ),
                            ),
                            child: Text(
                              m.missed
                                  ? 'Dale couldn’t answer this one then. Ask again?'
                                  : m.text,
                              style:
                                  LGText.inter(
                                    size: 13,
                                    height: 1.4,
                                    color: m.fromUser
                                        ? Colors.white
                                        : m.missed
                                        ? LGColors.textMuted
                                        : LGColors.textPrimary,
                                  ).copyWith(
                                    fontStyle: m.missed
                                        ? FontStyle.italic
                                        : null,
                                  ),
                            ),
                          ),
                        );
                        if (m.fromUser ||
                            (m.lookups.isEmpty &&
                                m.links.isEmpty &&
                                m.cards.isEmpty)) {
                          return bubble;
                        }
                        final links = [
                          for (final l in m.links)
                            if (widget.onOpenPage != null &&
                                daleTabFor.containsKey(l.page))
                              l,
                        ];
                        return Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            bubble,
                            if (m.lookups.isNotEmpty)
                              Padding(
                                padding: const EdgeInsets.only(
                                  left: 4,
                                  bottom: 4,
                                ),
                                child: Row(
                                  children: [
                                    const Icon(
                                      Icons.search_rounded,
                                      size: 12,
                                      color: LGColors.cyan,
                                    ),
                                    const SizedBox(width: 4),
                                    Flexible(
                                      child: Text(
                                        'Checked ${daleLookupText(m.lookups)}',
                                        style: LGText.inter(
                                          size: 10.5,
                                          color: LGColors.textMuted,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            if (links.isNotEmpty)
                              Wrap(
                                spacing: 6,
                                runSpacing: 6,
                                children: [
                                  for (final l in links)
                                    ActionChip(
                                      key: ValueKey('dale-link-${l.page}'),
                                      visualDensity: VisualDensity.compact,
                                      avatar: const Icon(
                                        Icons.arrow_forward_rounded,
                                        size: 14,
                                        color: LGColors.cyan,
                                      ),
                                      label: Text(
                                        l.label,
                                        style: LGText.inter(
                                          size: 11.5,
                                          weight: FontWeight.w600,
                                        ),
                                      ),
                                      onPressed: () =>
                                          widget.onOpenPage!(l.page),
                                    ),
                                ],
                              ),
                            for (final card in m.cards)
                              GuideCard(card, host: _host),
                            if (m.cards.isNotEmpty || m.lookups.isNotEmpty)
                              _feedback(m),
                            const SizedBox(height: 4),
                          ],
                        );
                      },
                    ),
            ),
            if (!_showHistory)
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 0, 14, 0),
                child: Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _inputCtrl,
                        style: LGText.inter(size: 13),
                        decoration: const InputDecoration(
                          hintText: 'Ask Dale…',
                          isDense: true,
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
                          onPressed: () => _send(),
                          visualDensity: VisualDensity.compact,
                          icon: const Icon(
                            Icons.send_rounded,
                            color: Colors.white,
                            size: 20,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}


/// The "Ask me" questions as a tidy two-column grid of small tiles, each
/// with an icon (the same as the web panel's).
class _QuickAsks extends StatelessWidget {
  const _QuickAsks({required this.asks, required this.onAsk});
  final List<String> asks;
  final ValueChanged<String> onAsk;

  static IconData iconFor(String q) {
    final t = q.toLowerCase();
    if (RegExp(r'next|start|setup|set up').hasMatch(t)) return Icons.checklist_rounded;
    if (RegExp(r'working|answering|wrong|broken').hasMatch(t)) return Icons.monitor_heart_outlined;
    if (RegExp(r'this page|this screen').hasMatch(t)) return Icons.info_outline_rounded;
    if (RegExp(r'website|install|link|crawl').hasMatch(t)) return Icons.language_rounded;
    if (RegExp(r'price|plan|bill').hasMatch(t)) return Icons.credit_card_rounded;
    if (RegExp(r'lead|customer').hasMatch(t)) return Icons.group_outlined;
    return Icons.chat_bubble_outline_rounded;
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      const gap = 6.0;
      final columns = box.maxWidth < 240 ? 1 : 2;
      final width = (box.maxWidth - gap * (columns - 1)) / columns;
      return Wrap(
        spacing: gap,
        runSpacing: gap,
        children: [
          for (final q in asks)
            SizedBox(
              width: width,
              child: Material(
                color: Colors.white.withValues(alpha: .03),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                  side: const BorderSide(color: LGColors.border),
                ),
                child: InkWell(
                  key: ValueKey('dale-ask-$q'),
                  borderRadius: BorderRadius.circular(12),
                  onTap: () => onAsk(q),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 46),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
                      child: Row(
                        children: [
                          Container(
                            width: 24,
                            height: 24,
                            decoration: BoxDecoration(
                              gradient: LGColors.accentGradient,
                              borderRadius: BorderRadius.circular(7),
                              boxShadow: [BoxShadow(color: LGColors.cyan.withValues(alpha: .25), blurRadius: 10)],
                            ),
                            child: Icon(iconFor(q), size: 14, color: Colors.white),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              q,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: LGText.inter(size: 11.5, weight: FontWeight.w600, height: 1.25),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      );
    },
  );
}
