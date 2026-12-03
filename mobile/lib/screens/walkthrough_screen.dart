import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/session.dart';
import '../theme.dart';
import '../widgets/brand_logo.dart';
import 'auth/auth_screen.dart';

const _ink = Color(0xFF090C10);
const _accent = Color(0xFF63E8F5);
const _muted = Color(0xFF939BA5);

class _Step {
  final String title, emphasis, description;
  final IconData icon;
  const _Step(this.title, this.emphasis, this.description, this.icon);
}

const _steps = [
  _Step(
    'Your business.\n',
    'Understood.',
    'One website link. An AI that knows what you do.',
    Icons.language_rounded,
  ),
  _Step(
    'Every visitor.\n',
    'A conversation.',
    'Answer questions and capture enquiries, around the clock.',
    Icons.chat_bubble_outline_rounded,
  ),
  _Step(
    'Good leads.\n',
    'Your move.',
    'Get the alert. Jump into the chat. Make it happen.',
    Icons.north_east_rounded,
  ),
];

class WalkthroughScreen extends StatefulWidget {
  const WalkthroughScreen({super.key});

  @override
  State<WalkthroughScreen> createState() => _WalkthroughScreenState();
}

class _WalkthroughScreenState extends State<WalkthroughScreen> {
  final _controller = PageController();
  int _index = 0;
  bool _finishing = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _finish() async {
    if (_finishing) return;
    setState(() => _finishing = true);
    try {
      await Session.instance.markWalkthroughSeen();
      if (!mounted) return;
      Navigator.of(
        context,
      ).pushReplacement(MaterialPageRoute(builder: (_) => const AuthScreen()));
    } catch (_) {
      if (!mounted) return;
      setState(() => _finishing = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Couldn’t save your progress. Try again.'),
        ),
      );
    }
  }

  void _next() {
    if (_index == _steps.length - 1) {
      _finish();
    } else {
      _controller.nextPage(
        duration: MediaQuery.disableAnimationsOf(context)
            ? Duration.zero
            : const Duration(milliseconds: 350),
        curve: Curves.easeOutCubic,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light.copyWith(
        statusBarColor: Colors.transparent,
        systemNavigationBarColor: _ink,
      ),
      child: Scaffold(
        backgroundColor: _ink,
        body: SafeArea(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(28, 12, 16, 0),
                child: Row(
                  children: [
                    const BrandLogo(size: 36),
                    const SizedBox(width: 7),
                    Text(
                      'leadgenius',
                      style: LGText.inter(
                        size: 18,
                        weight: FontWeight.w700,
                        color: Colors.white,
                      ).copyWith(letterSpacing: -0.7),
                    ),
                    const Spacer(),
                    TextButton(
                      onPressed: _finishing ? null : _finish,
                      style: TextButton.styleFrom(foregroundColor: _muted),
                      child: const Text('Skip'),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: PageView.builder(
                  controller: _controller,
                  itemCount: _steps.length,
                  onPageChanged: (index) => setState(() => _index = index),
                  itemBuilder: (_, index) =>
                      _StepPage(step: _steps[index], index: index),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(28, 16, 28, 24),
                child: Column(
                  children: [
                    Semantics(
                      label: 'Step ${_index + 1} of ${_steps.length}',
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: List.generate(
                          _steps.length,
                          (index) => AnimatedContainer(
                            duration: const Duration(milliseconds: 200),
                            margin: const EdgeInsets.symmetric(horizontal: 4),
                            width: index == _index ? 28 : 6,
                            height: 6,
                            decoration: BoxDecoration(
                              color: index == _index
                                  ? _accent
                                  : const Color(0xFF343A42),
                              borderRadius: BorderRadius.circular(10),
                            ),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(height: 28),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: _finishing ? null : _next,
                        style: FilledButton.styleFrom(
                          backgroundColor: _accent,
                          foregroundColor: _ink,
                          minimumSize: const Size.fromHeight(58),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 22,
                            vertical: 17,
                          ),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                          ),
                          textStyle: LGText.inter(
                            size: 16,
                            weight: FontWeight.w700,
                          ),
                        ),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              _index == _steps.length - 1
                                  ? 'Let’s get started'
                                  : 'Continue',
                            ),
                            const Icon(Icons.arrow_forward_rounded, size: 21),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StepPage extends StatelessWidget {
  const _StepPage({required this.step, required this.index});
  final _Step step;
  final int index;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final compact = constraints.maxHeight < 540;
      return SingleChildScrollView(
        child: ConstrainedBox(
          constraints: BoxConstraints(minHeight: constraints.maxHeight),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 28),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Center(
                  child: ExcludeSemantics(
                    child: SizedBox(
                      height: compact ? 190 : 290,
                      width: 290,
                      child: CustomPaint(
                        painter: _OrbitPainter(index),
                        child: Center(
                          child: Icon(
                            step.icon,
                            size: compact ? 52 : 64,
                            color: _accent,
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
                SizedBox(height: compact ? 24 : 40),
                Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(text: step.title),
                      TextSpan(
                        text: step.emphasis,
                        style: const TextStyle(color: _accent),
                      ),
                    ],
                  ),
                  style: LGText.inter(
                    size: constraints.maxWidth < 370 ? 37 : 43,
                    weight: FontWeight.w800,
                    height: 1.12,
                    color: const Color(0xFFF5F7FA),
                  ).copyWith(letterSpacing: -1.8),
                ),
                const SizedBox(height: 20),
                Text(
                  step.description,
                  style: LGText.inter(size: 16, height: 1.6, color: _muted),
                ),
                const SizedBox(height: 20),
              ],
            ),
          ),
        ),
      );
    },
  );
}

/// Restrained orbital lines give each step a distinctive silhouette.
class _OrbitPainter extends CustomPainter {
  const _OrbitPainter(this.index);
  final int index;

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final radius = math.min(size.width, size.height) * .4;
    final line = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1
      ..color = const Color(0xFF252F38);
    canvas.drawCircle(center, radius, line);
    canvas.drawCircle(center, radius * .72, line);
    final angle = -math.pi / 2 + index * math.pi * 2 / 3;
    canvas.drawArc(
      Rect.fromCircle(center: center, radius: radius),
      angle,
      math.pi * .48,
      false,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..strokeCap = StrokeCap.round
        ..color = _accent,
    );
    final point = center + Offset(math.cos(angle), math.sin(angle)) * radius;
    canvas.drawCircle(point, 5, Paint()..color = _accent);
    canvas.drawCircle(
      center,
      radius * .47,
      Paint()..color = const Color(0xFF101C22),
    );
  }

  @override
  bool shouldRepaint(_OrbitPainter oldDelegate) => oldDelegate.index != index;
}
