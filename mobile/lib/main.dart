import 'dart:async';
import 'package:app_links/app_links.dart';
import 'package:flutter/material.dart';

import 'screens/auth/auth_screen.dart';
import 'screens/splash_screen.dart';
import 'services/navigation.dart';
import 'theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const LeadGeniusApp());
}

class LeadGeniusApp extends StatefulWidget {
  const LeadGeniusApp({super.key});

  @override
  State<LeadGeniusApp> createState() => _LeadGeniusAppState();
}

class _LeadGeniusAppState extends State<LeadGeniusApp> {
  final _navigator = AppNavigator.key;
  StreamSubscription<Uri>? _links;

  @override
  void initState() {
    super.initState();
    AppNavigator.signInScreenBuilder = () => const AuthScreen();
    // The stream includes the launch link as well as links opened while running.
    _links = AppLinks().uriLinkStream.listen(
      (uri) {
        if (uri.scheme != 'leadgenius' || uri.host != 'auth') return;
        if (!uri.queryParameters.containsKey('reset_token') &&
            !uri.queryParameters.containsKey('verify_token')) {
          return;
        }
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (!mounted) return;
          _navigator.currentState?.pushAndRemoveUntil(
            MaterialPageRoute(builder: (_) => AuthScreen(initialLink: uri)),
            (_) => false,
          );
        });
        WidgetsBinding.instance.ensureVisualUpdate();
      },
      onError: (Object _) {
        /* Regular sign-in remains available. */
      },
    );
  }

  @override
  void dispose() {
    _links?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    navigatorKey: _navigator,
    title: 'LeadGenius',
    debugShowCheckedModeBanner: false,
    theme: buildLeadGeniusTheme(),
    home: const SplashScreen(),
  );
}
