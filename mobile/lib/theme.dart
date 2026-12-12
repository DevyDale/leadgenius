import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Design tokens mirrored from the existing web frontend
// (backend/project/frontend/static/html/dashboard.html) so the mobile app
// and website read as one product.
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

class LGColors {
  static const background = Color(0xFF0A0E1A);
  static const surface = Color(0xFF0F172A);
  static const surfaceAlt = Color(0xFF1E293B);
  static const cyan = Color(0xFF06B6D4);
  static const purple = Color(0xFF8B5CF6);
  static const pink = Color(0xFFEC4899);
  static const green = Color(0xFF10B981);
  static const warning = Color(0xFFF59E0B);
  static const danger = Color(0xFFEF4444);
  static const textPrimary = Color(0xFFE2E8F0);
  static const textMuted = Color(0xFF94A3B8);
  static const border = Color(0x333B82F6); // rgba(59,130,246,0.2)

  static const accentGradient = LinearGradient(
    colors: [cyan, purple, pink],
    begin: Alignment.centerLeft,
    end: Alignment.centerRight,
  );
}

/// Headings use Orbitron (see design-system.css .lg-h1/.lg-h2); body copy
/// uses Inter. Both are pulled in exactly like the web app's Google Fonts
/// <link>, just via the google_fonts package instead of a CDN <link>.
class LGText {
  static TextStyle orbitron({
    required double size,
    FontWeight weight = FontWeight.w800,
    Color color = LGColors.textPrimary,
    double? letterSpacing,
    double? height,
  }) => GoogleFonts.orbitron(
    fontSize: size,
    fontWeight: weight,
    color: color,
    letterSpacing: letterSpacing,
    height: height,
  );

  static TextStyle inter({
    required double size,
    FontWeight weight = FontWeight.w400,
    Color color = LGColors.textPrimary,
    double? height,
  }) => GoogleFonts.inter(
    fontSize: size,
    fontWeight: weight,
    color: color,
    height: height,
  );
}

/// A ShaderMask + gradient wrapper is the Flutter equivalent of the web's
/// `background: linear-gradient(...); -webkit-background-clip: text;`
/// gradient-text trick, used for the LeadGenius wordmark and step titles.
class GradientText extends StatelessWidget {
  final String text;
  final TextStyle style;
  final Gradient gradient;
  final TextAlign? textAlign;

  const GradientText(
    this.text, {
    super.key,
    required this.style,
    this.gradient = LGColors.accentGradient,
    this.textAlign,
  });

  @override
  Widget build(BuildContext context) {
    return ShaderMask(
      shaderCallback: (bounds) => gradient.createShader(bounds),
      child: Text(
        text,
        textAlign: textAlign,
        style: style.copyWith(color: Colors.white),
      ),
    );
  }
}

/// The cyan->purple pill button used for every primary call-to-action across
/// the web app (.lg-btn-primary / .onboarding-btn / .cta-button) - full
/// width, gradient fill, Orbitron label, a disabled/loading state.
class GradientButton extends StatelessWidget {
  final String label;
  final VoidCallback? onPressed;
  final bool loading;
  final double height;
  final EdgeInsetsGeometry padding;

  const GradientButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.loading = false,
    this.height = 52,
    this.padding = EdgeInsets.zero,
  });

  @override
  Widget build(BuildContext context) {
    final disabled = onPressed == null || loading;
    // IntrinsicWidth so this is safe to drop straight into a Row without a
    // wrapping SizedBox(width:) - a plain SizedBox(height:) here would ask
    // Center for an unbounded width and crash ("BoxConstraints forces an
    // infinite width") the moment a caller forgets that wrapper.
    return Opacity(
      opacity: disabled && !loading ? 0.5 : 1,
      child: IntrinsicWidth(
        child: SizedBox(
          height: height,
          child: Padding(
            padding: padding,
            child: Material(
              color: Colors.transparent,
              elevation: 4,
              shadowColor: Colors.black.withValues(alpha: 0.4),
              borderRadius: BorderRadius.circular(999),
              child: Ink(
                decoration: BoxDecoration(
                  gradient: disabled
                      ? null
                      : const LinearGradient(
                          colors: [LGColors.cyan, LGColors.purple],
                        ),
                  color: disabled ? LGColors.surfaceAlt : null,
                  borderRadius: BorderRadius.circular(999),
                ),
                child: InkWell(
                  borderRadius: BorderRadius.circular(999),
                  onTap: loading ? null : onPressed,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 20),
                    child: Center(
                      child: loading
                          ? const SizedBox(
                              width: 22,
                              height: 22,
                              child: AppLoader(
                                compact: true,
                                color: Colors.white,
                              ),
                            )
                          : Text(
                              label,
                              style: LGText.orbitron(
                                size: 14,
                                weight: FontWeight.w700,
                                color: Colors.white,
                                letterSpacing: 1,
                              ),
                            ),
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

ThemeData buildLeadGeniusTheme() {
  final base = ThemeData.dark(useMaterial3: true);
  return base.copyWith(
    scaffoldBackgroundColor: LGColors.background,
    colorScheme: base.colorScheme.copyWith(
      surface: LGColors.surface,
      primary: LGColors.cyan,
      secondary: LGColors.purple,
      tertiary: LGColors.pink,
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: LGColors.background,
      surfaceTintColor: Colors.transparent,
      foregroundColor: LGColors.textPrimary,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: GoogleFonts.orbitron(fontSize: 16, fontWeight: FontWeight.w800, color: LGColors.textPrimary),
    ),
    cardColor: LGColors.surfaceAlt,
    cardTheme: CardThemeData(
      color: LGColors.surfaceAlt,
      elevation: 0,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    bottomNavigationBarTheme: const BottomNavigationBarThemeData(
      backgroundColor: LGColors.surface,
      selectedItemColor: LGColors.cyan,
      unselectedItemColor: LGColors.textMuted,
      type: BottomNavigationBarType.fixed,
    ),
    textTheme: GoogleFonts.interTextTheme(base.textTheme).apply(
      bodyColor: LGColors.textPrimary,
      displayColor: LGColors.textPrimary,
    ),
    // ── Components: one look for every screen (design-system.css) ──
    dividerTheme: const DividerThemeData(color: LGColors.border, thickness: 1, space: 1),
    iconTheme: const IconThemeData(color: LGColors.textPrimary, size: 22),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: LGColors.cyan,
        foregroundColor: LGColors.background,
        disabledBackgroundColor: LGColors.surfaceAlt,
        disabledForegroundColor: LGColors.textMuted,
        minimumSize: const Size(0, 44),
        padding: const EdgeInsets.symmetric(horizontal: 18),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: GoogleFonts.inter(fontSize: 14, fontWeight: FontWeight.w700),
      ),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: LGColors.cyan,
        foregroundColor: LGColors.background,
        minimumSize: const Size(0, 44),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: GoogleFonts.inter(fontSize: 14, fontWeight: FontWeight.w700),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: LGColors.textPrimary,
        side: const BorderSide(color: Color(0x553B82F6)),
        minimumSize: const Size(0, 42),
        padding: const EdgeInsets.symmetric(horizontal: 16),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        textStyle: GoogleFonts.inter(fontSize: 13.5, fontWeight: FontWeight.w600),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: LGColors.cyan,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: GoogleFonts.inter(fontSize: 13.5, fontWeight: FontWeight.w600),
      ),
    ),
    iconButtonTheme: IconButtonThemeData(
      style: IconButton.styleFrom(foregroundColor: LGColors.textPrimary),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: LGColors.surface,
      selectedColor: LGColors.cyan.withValues(alpha: .18),
      disabledColor: LGColors.surface,
      side: const BorderSide(color: LGColors.border),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(999)),
      labelStyle: GoogleFonts.inter(fontSize: 12.5, fontWeight: FontWeight.w600, color: LGColors.textPrimary),
      secondaryLabelStyle: GoogleFonts.inter(fontSize: 12.5, fontWeight: FontWeight.w700, color: LGColors.cyan),
      checkmarkColor: LGColors.cyan,
      showCheckmark: false,
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected) ? Colors.white : LGColors.textMuted,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected) ? LGColors.cyan : LGColors.surfaceAlt,
      ),
      trackOutlineColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected) ? Colors.transparent : LGColors.border,
      ),
    ),
    checkboxTheme: CheckboxThemeData(
      fillColor: WidgetStateProperty.resolveWith(
        (s) => s.contains(WidgetState.selected) ? LGColors.cyan : Colors.transparent,
      ),
      checkColor: const WidgetStatePropertyAll(LGColors.background),
      side: const BorderSide(color: LGColors.textMuted, width: 1.5),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(5)),
    ),
    radioTheme: const RadioThemeData(fillColor: WidgetStatePropertyAll(LGColors.cyan)),
    tabBarTheme: TabBarThemeData(
      labelColor: LGColors.textPrimary,
      unselectedLabelColor: LGColors.textMuted,
      indicatorColor: LGColors.cyan,
      indicatorSize: TabBarIndicatorSize.label,
      dividerColor: LGColors.border,
      labelStyle: GoogleFonts.inter(fontSize: 13.5, fontWeight: FontWeight.w700),
      unselectedLabelStyle: GoogleFonts.inter(fontSize: 13.5, fontWeight: FontWeight.w500),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: LGColors.surface,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(20),
        side: const BorderSide(color: LGColors.border),
      ),
      titleTextStyle: GoogleFonts.inter(fontSize: 17, fontWeight: FontWeight.w700, color: LGColors.textPrimary),
      contentTextStyle: GoogleFonts.inter(fontSize: 14, height: 1.45, color: LGColors.textMuted),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: LGColors.surface,
      modalBackgroundColor: LGColors.surface,
      showDragHandle: false,
      dragHandleColor: LGColors.textMuted,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: LGColors.surfaceAlt,
      contentTextStyle: GoogleFonts.inter(fontSize: 13.5, color: LGColors.textPrimary),
      actionTextColor: LGColors.cyan,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: const BorderSide(color: LGColors.border),
      ),
    ),
    popupMenuTheme: PopupMenuThemeData(
      color: LGColors.surfaceAlt,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      textStyle: GoogleFonts.inter(fontSize: 14, color: LGColors.textPrimary),
    ),
    menuTheme: const MenuThemeData(
      style: MenuStyle(backgroundColor: WidgetStatePropertyAll(LGColors.surfaceAlt)),
    ),
    dropdownMenuTheme: const DropdownMenuThemeData(
      menuStyle: MenuStyle(backgroundColor: WidgetStatePropertyAll(LGColors.surfaceAlt)),
    ),
    listTileTheme: ListTileThemeData(
      iconColor: LGColors.textMuted,
      textColor: LGColors.textPrimary,
      titleTextStyle: GoogleFonts.inter(fontSize: 14.5, fontWeight: FontWeight.w600, color: LGColors.textPrimary),
      subtitleTextStyle: GoogleFonts.inter(fontSize: 12.5, height: 1.35, color: LGColors.textMuted),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
    ),
    expansionTileTheme: const ExpansionTileThemeData(
      shape: Border(),
      collapsedShape: Border(),
      iconColor: LGColors.cyan,
      collapsedIconColor: LGColors.textMuted,
    ),
    progressIndicatorTheme: const ProgressIndicatorThemeData(
      color: LGColors.cyan,
      linearTrackColor: LGColors.surfaceAlt,
      circularTrackColor: Colors.transparent,
    ),
    floatingActionButtonTheme: const FloatingActionButtonThemeData(
      backgroundColor: LGColors.cyan,
      foregroundColor: LGColors.background,
    ),
    badgeTheme: const BadgeThemeData(backgroundColor: LGColors.pink),
    tooltipTheme: TooltipThemeData(
      decoration: BoxDecoration(color: LGColors.surfaceAlt, borderRadius: BorderRadius.circular(8)),
      textStyle: GoogleFonts.inter(fontSize: 12, color: LGColors.textPrimary),
    ),
    datePickerTheme: const DatePickerThemeData(backgroundColor: LGColors.surface),
    timePickerTheme: const TimePickerThemeData(backgroundColor: LGColors.surface),
    pageTransitionsTheme: const PageTransitionsTheme(builders: {
      TargetPlatform.android: FadeForwardsPageTransitionsBuilder(),
      TargetPlatform.iOS: CupertinoPageTransitionsBuilder(),
    }),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white.withValues(alpha: 0.03),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: LGColors.border),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: LGColors.border),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: LGColors.cyan, width: 1.5),
      ),
      hintStyle: const TextStyle(color: LGColors.textMuted),
      labelStyle: const TextStyle(color: LGColors.textMuted),
      floatingLabelStyle: const TextStyle(color: LGColors.cyan),
      prefixIconColor: LGColors.textMuted,
      suffixIconColor: LGColors.textMuted,
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: LGColors.danger),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: LGColors.danger, width: 1.5),
      ),
      disabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: BorderSide(color: LGColors.border.withValues(alpha: .1)),
      ),
    ),
  );
}

/// A gradient-filled icon circle - the same visual language the Splash/
/// Walkthrough/Auth screens use for the brand mark, applied to dashboard
/// list items (stat cards, bot avatars, settings rows) so the two halves
/// of the app read as one product instead of a plain Material list bolted
/// onto a glossy onboarding flow.
class LGIconBadge extends StatelessWidget {
  final IconData icon;
  final double size;
  final Gradient gradient;
  const LGIconBadge({
    super.key,
    required this.icon,
    this.size = 40,
    this.gradient = LGColors.accentGradient,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        gradient: gradient,
        borderRadius: BorderRadius.circular(size * 0.28),
        boxShadow: [
          BoxShadow(
            color: LGColors.cyan.withValues(alpha: 0.25),
            blurRadius: 12,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Icon(icon, color: Colors.white, size: size * 0.5),
    );
  }
}

/// The empty-state pattern already used for "no businesses yet" (icon in a
/// soft glow + Orbitron heading + muted subtext), generalized so every list
/// screen in the dashboard (Feed, Takeover, Chatbot, Leads) uses the same
/// visual treatment instead of a bare line of muted text.
class LGEmptyState extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;
  final Widget? action;

  const LGEmptyState({
    super.key,
    required this.icon,
    required this.title,
    required this.subtitle,
    this.action,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 48),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 76,
            height: 76,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              gradient: RadialGradient(
                colors: [
                  LGColors.cyan.withValues(alpha: 0.16),
                  Colors.transparent,
                ],
              ),
            ),
            child: Center(
              child: ShaderMask(
                shaderCallback: (bounds) =>
                    LGColors.accentGradient.createShader(bounds),
                child: Icon(icon, size: 36, color: Colors.white),
              ),
            ),
          ),
          const SizedBox(height: 16),
          Text(
            title,
            textAlign: TextAlign.center,
            style: LGText.orbitron(size: 15, height: 1.3),
          ),
          const SizedBox(height: 6),
          Text(
            subtitle,
            textAlign: TextAlign.center,
            style: LGText.inter(
              size: 13,
              color: LGColors.textMuted,
              height: 1.5,
            ),
          ),
          if (action != null) ...[const SizedBox(height: 20), action!],
        ],
      ),
    );
  }
}

/// A soft radial glow anchored to the top of a page - the same background
/// treatment splash.html/auth1.html use, brought into the dashboard so
/// every screen shares the same "lit from above" brand feel rather than a
/// flat solid background.
class LGHeaderGlow extends StatelessWidget {
  final Color color;
  const LGHeaderGlow({super.key, this.color = LGColors.cyan});

  @override
  Widget build(BuildContext context) {
    return Positioned.fill(
      child: IgnorePointer(
        child: DecoratedBox(
          decoration: BoxDecoration(
            gradient: RadialGradient(
              center: const Alignment(0, -1.1),
              radius: 1.0,
              colors: [color.withValues(alpha: 0.12), Colors.transparent],
            ),
          ),
        ),
      ),
    );
  }
}

/// Shared mobile hierarchy: calm surfaces and restrained brand accents.
class LGPanel extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  const LGPanel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(22),
  });
  @override
  Widget build(BuildContext context) => Container(
    padding: padding,
    decoration: BoxDecoration(
      gradient: const LinearGradient(
        colors: [LGColors.surface, Color(0xFF171F30)],
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
      ),
      border: Border.all(color: LGColors.border),
      borderRadius: BorderRadius.circular(22),
    ),
    child: child,
  );
}

class LGPageHeading extends StatelessWidget {
  final String title, subtitle;
  const LGPageHeading({super.key, required this.title, required this.subtitle});
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      GradientText(title, style: LGText.orbitron(size: 24)),
      const SizedBox(height: 8),
      Text(
        subtitle,
        style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.5),
      ),
    ],
  );
}

class LGSectionLabel extends StatelessWidget {
  final String text;
  const LGSectionLabel(this.text, {super.key});
  @override
  Widget build(BuildContext context) => Text(
    text,
    style: LGText.inter(
      size: 11,
      weight: FontWeight.w700,
      color: LGColors.textMuted,
    ).copyWith(letterSpacing: 1.3),
  );
}

class LGStatusPill extends StatelessWidget {
  final String label;
  final Color color;
  final EdgeInsetsGeometry padding;
  final double fontSize;
  const LGStatusPill({
    super.key,
    required this.label,
    this.color = LGColors.cyan,
    this.padding = const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
    this.fontSize = 11,
  });
  @override
  Widget build(BuildContext context) => Container(
    padding: padding,
    decoration: BoxDecoration(
      color: color.withValues(alpha: .12),
      borderRadius: BorderRadius.circular(8),
    ),
    child: Text(
      label,
      style: LGText.inter(
        size: fontSize,
        weight: FontWeight.w700,
        color: color,
      ),
    ),
  );
}

/// The one header every main tab uses (Home, Inbox, Leads, Workspace,
/// Account): gradient icon, Orbitron title, the business it is showing, and
/// up to a few actions on the right. Keeps the tabs reading as one app.
class LGTabHeader extends StatelessWidget {
  final IconData icon;
  final String title;
  final String? subtitle;
  final List<Widget> actions;
  const LGTabHeader({super.key, required this.icon, required this.title, this.subtitle, this.actions = const []});

  @override
  Widget build(BuildContext context) => Row(
    children: [
      LGIconBadge(icon: icon, size: 34),
      const SizedBox(width: 11),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.orbitron(size: 18)),
            if (subtitle != null && subtitle!.isNotEmpty)
              Text(
                subtitle!,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: LGText.inter(size: 11.5, color: LGColors.textMuted),
              ),
          ],
        ),
      ),
      ...actions,
    ],
  );
}
