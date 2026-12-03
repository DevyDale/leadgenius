// Mirrors backend/project/frontend/static/html/splash.html: same background
// color (#0f172a - splash.html's own --bg, one shade lighter than the rest
// of the app's #0a0e1a), the same twinkling starfield, the same cyan->purple
// wordmark gradient, and now the same brand "sphere" Lottie the web version
// plays via dotlottie-wc. Structure differs from the web version by design
// (see prompt: mobile pages can restructure) - it auto-advances after a
// beat instead of waiting on a click, since that's the native splash-screen
// convention, with a tap-anywhere shortcut for anyone who doesn't want to
// wait.
import 'dart:async';
import 'dart:math';

import 'package:flutter/material.dart';

import '../services/session.dart';
import '../theme.dart';
import '../widgets/brand_logo.dart';
import 'auth/auth_screen.dart';
import 'walkthrough_screen.dart';
import '../home_shell.dart';

/// splash.html's own :root --bg - distinct from the rest of the app's
/// LGColors.background (#0a0e1a), matched exactly rather than reused.
const _splashBg = Color(0xFF0F172A);

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});

  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

const _splashHoldDuration = Duration(milliseconds: 2600);

class _SplashScreenState extends State<SplashScreen>
    with TickerProviderStateMixin {
  late final AnimationController _twinkle;
  late final AnimationController _progress;
  bool _advancing = false;
  Timer? _advanceTimer;

  @override
  void initState() {
    super.initState();
    _twinkle = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 3),
    )..repeat();
    // Drives the "loading" bar above "Powered by Lumora" so it visibly fills
    // over the same window the splash auto-advances on.
    _progress = AnimationController(vsync: this, duration: _splashHoldDuration)
      ..forward();
    _advanceTimer = Timer(_splashHoldDuration, _advance);
  }

  @override
  void dispose() {
    _advanceTimer?.cancel();
    _twinkle.dispose();
    _progress.dispose();
    super.dispose();
  }

  Future<void> _advance() async {
    if (_advancing || !mounted) return;
    _advancing = true;

    final token = await Session.instance.currentToken();
    if (!mounted) return;

    if (token != null) {
      Navigator.of(
        context,
      ).pushReplacement(MaterialPageRoute(builder: (_) => const HomeShell()));
      return;
    }

    final seenWalkthrough = await Session.instance.hasSeenWalkthrough();
    if (!mounted) return;

    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) =>
            seenWalkthrough ? const AuthScreen() : const WalkthroughScreen(),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: _splashBg,
      body: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: _advance,
        child: Stack(
          children: [
            Positioned.fill(
              child: AnimatedBuilder(
                animation: _twinkle,
                builder: (context, _) =>
                    CustomPaint(painter: _StarfieldPainter(_twinkle.value)),
              ),
            ),
            SafeArea(
              child: Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    GradientText(
                      'LEADGENIUS',
                      style: LGText.orbitron(size: 34, letterSpacing: 2),
                      // splash.html's .title is a 2-stop cyan->purple
                      // gradient specifically (no pink) - narrower than the
                      // 3-stop accentGradient used elsewhere in the app.
                      gradient: const LinearGradient(
                        colors: [LGColors.cyan, LGColors.purple],
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      'AI-POWERED SALES AUTOMATION',
                      style: LGText.inter(
                        size: 15,
                        weight: FontWeight.w600,
                        color: LGColors.purple,
                      ).copyWith(letterSpacing: 1),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      'Multi-Channel • Real-time • Zero Manual Work',
                      style: LGText.inter(
                        size: 12,
                        color: LGColors.textMuted,
                      ).copyWith(letterSpacing: 1),
                    ),
                    const SizedBox(height: 24),
                    const BrandLogo(size: 240),
                  ],
                ),
              ),
            ),
            Positioned(
              left: 0,
              right: 0,
              bottom: 28,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Center(
                    child: SizedBox(
                      width: 120,
                      height: 3,
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(999),
                        child: AnimatedBuilder(
                          animation: _progress,
                          builder: (context, _) => LinearProgressIndicator(
                            value: _progress.value,
                            backgroundColor: Colors.white.withValues(
                              alpha: 0.12,
                            ),
                            valueColor: const AlwaysStoppedAnimation(
                              LGColors.cyan,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 14),
                  Center(
                    child: Text.rich(
                      TextSpan(
                        style: LGText.inter(
                          size: 11,
                          weight: FontWeight.w600,
                          color: LGColors.textMuted,
                        ).copyWith(letterSpacing: 2),
                        children: [
                          const TextSpan(text: 'POWERED BY '),
                          TextSpan(
                            text: 'LUMORA',
                            style: TextStyle(
                              color: LGColors.cyan,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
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
    );
  }
}

class _Star {
  final double x; // 0-1 horizontal
  final double y; // 0-1 vertical
  final double size;
  final double phase;
  final double speed;
  _Star(this.x, this.y, this.size, this.phase, this.speed);
}

/// Same idea as splash.html's 120 randomly-placed twinkling <div>s, done as
/// one CustomPainter instead of 120 widgets. Weighted toward the bottom of
/// the screen per request, rather than spread evenly like the web version.
class _StarfieldPainter extends CustomPainter {
  final double t;
  static final List<_Star> _stars = _generate();
  _StarfieldPainter(this.t);

  static List<_Star> _generate() {
    final rnd = Random(42);
    return List.generate(90, (i) {
      // Bias y toward the bottom: sqrt of a uniform sample skews low values
      // (top) less likely than high values (bottom).
      final y = sqrt(rnd.nextDouble());
      return _Star(
        rnd.nextDouble(),
        y,
        rnd.nextDouble() * 2 + 1,
        rnd.nextDouble(),
        0.5 + rnd.nextDouble(),
      );
    });
  }

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = Colors.white;
    for (final star in _stars) {
      final twinkle = (sin((t * star.speed + star.phase) * 2 * pi) + 1) / 2;
      paint.color = Colors.white.withValues(alpha: twinkle * 0.85);
      canvas.drawCircle(
        Offset(star.x * size.width, star.y * size.height),
        star.size * (0.4 + twinkle * 0.6),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _StarfieldPainter oldDelegate) => true;
}
