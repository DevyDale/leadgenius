// "Dale" - the deterministic, honest product guide (not an AI chatbot):
// a floating button present on every tab that opens a chat-cloud panel
// answering "how do I use this" questions from the fixed script in
// services/dale_guide.dart. Mirrors receptionist.html's Dale FAB. The
// content/state layer (DaleGuide/DaleController) was already fully built
// but had no UI anywhere in the app - this file is that missing entry
// point.
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

import '../services/dale_guide.dart';
import '../theme.dart';

/// Starts at bottom-right; retains the user's position while switching tabs.
class DraggableDale extends StatefulWidget {
  const DraggableDale({
    super.key,
    required this.child,
    required this.currentScreen,
  });
  final Widget child;
  final String currentScreen;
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
      final right = math.max(left, bounds.maxWidth - padding.right - 76);
      final bottom = math.max(top, bounds.maxHeight - 80);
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
              child: DaleFab(currentScreen: widget.currentScreen),
            ),
          ),
        ],
      );
    },
  );
}

class DaleFab extends StatefulWidget {
  final String currentScreen;
  const DaleFab({super.key, required this.currentScreen});

  @override
  State<DaleFab> createState() => _DaleFabState();
}

class _DaleFabState extends State<DaleFab> with TickerProviderStateMixin {
  final _controller = DaleController();
  final _fabKey = GlobalKey();
  OverlayEntry? _entry;
  late final AnimationController _pop = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 360),
    reverseDuration: const Duration(milliseconds: 220),
  );

  @override
  void initState() {
    super.initState();
    _controller.visitScreen(widget.currentScreen);
  }

  @override
  void didUpdateWidget(covariant DaleFab oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.currentScreen != widget.currentScreen) {
      _controller.visitScreen(widget.currentScreen);
    }
  }

  @override
  void dispose() {
    _entry?.remove();
    _pop.dispose();
    _controller.dispose();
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
    return Tooltip(
      message: 'Dale, your LeadGenius guide',
      child: SizedBox(
        key: _fabKey,
        width: 64,
        height: 64,
        child: Material(
          color: LGColors.cyan,
          shape: const CircleBorder(),
          elevation: 6,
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

  const _DaleCloudOverlay({
    required this.controller,
    required this.pop,
    required this.width,
    required this.height,
    required this.right,
    required this.bottom,
    required this.tailInset,
    required this.onClose,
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

  const _DaleCloudBubble({
    required this.controller,
    required this.width,
    required this.height,
    required this.tailInset,
    required this.onClose,
  });

  @override
  State<_DaleCloudBubble> createState() => _DaleCloudBubbleState();
}

class _DaleCloudBubbleState extends State<_DaleCloudBubble> {
  final _inputCtrl = TextEditingController();
  final _scrollCtrl = ScrollController();

  @override
  void initState() {
    super.initState();
    widget.controller.addListener(_onChanged);
  }

  @override
  void dispose() {
    widget.controller.removeListener(_onChanged);
    _inputCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _onChanged() {
    if (!mounted) return;
    setState(() {});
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
                    onPressed: widget.onClose,
                    icon: const Icon(Icons.close_rounded, size: 20),
                    visualDensity: VisualDensity.compact,
                  ),
                ],
              ),
            ),
            const Divider(height: 1, color: LGColors.border),
            Expanded(
              child: ListView.builder(
                controller: _scrollCtrl,
                padding: const EdgeInsets.all(14),
                itemCount:
                    messages.length + (widget.controller.thinking ? 1 : 0),
                itemBuilder: (context, i) {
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
                  return Align(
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
                        gradient: m.fromUser ? LGColors.accentGradient : null,
                        color: m.fromUser ? null : LGColors.surfaceAlt,
                        borderRadius: BorderRadius.only(
                          topLeft: const Radius.circular(13),
                          topRight: const Radius.circular(13),
                          bottomLeft: Radius.circular(m.fromUser ? 13 : 4),
                          bottomRight: Radius.circular(m.fromUser ? 4 : 13),
                        ),
                      ),
                      child: Text(
                        m.text,
                        style: LGText.inter(
                          size: 13,
                          height: 1.4,
                          color: m.fromUser
                              ? Colors.white
                              : LGColors.textPrimary,
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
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
