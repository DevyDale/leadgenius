// A global navigator key so non-widget code (DashboardApi's 401 handler)
// can force navigation back to sign-in without every screen threading a
// BuildContext through its call stack - mirrors receptionist.html's axios
// response interceptor, which force-redirects to auth1.html on any 401
// instead of leaving the user stuck on a page that can never load again.
import 'package:flutter/material.dart';

class AppNavigator {
  AppNavigator._();
  static final key = GlobalKey<NavigatorState>();

  /// On tablets and wider screens the side rail stays on screen and a tab's
  /// screens open in this navigator beside it. Null on phones.
  static final contentKey = GlobalKey<NavigatorState>();

  /// Where a screen for the current tab should open: beside the rail when
  /// there is one, otherwise over the whole app.
  static NavigatorState? get content => contentKey.currentState ?? key.currentState;

  /// Set once by main.dart at startup. Kept as an indirection (rather than
  /// dashboard_api.dart importing AuthScreen directly) to avoid an import
  /// cycle: auth_screen.dart -> home_shell.dart -> dashboard_api.dart.
  static Widget Function()? signInScreenBuilder;

  static bool _redirecting = false;

  static void forceSignOut() {
    if (_redirecting) return;
    final nav = key.currentState;
    final builder = signInScreenBuilder;
    if (nav == null || builder == null) return;
    _redirecting = true;
    nav.pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => builder()),
      (route) => false,
    );
    // Clears once the new route has had a frame to settle, so a second,
    // unrelated 401 later in the session can still trigger this again.
    WidgetsBinding.instance.addPostFrameCallback((_) => _redirecting = false);
  }
}
