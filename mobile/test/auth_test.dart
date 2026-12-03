import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/auth/auth_screen.dart';
import 'package:leadgenius_mobile/screens/auth/terms_screen.dart';
import 'package:leadgenius_mobile/services/api_client.dart';
import 'package:leadgenius_mobile/services/social_auth.dart';

class FakeSocial extends SocialAuth {
  int calls = 0;
  @override
  Future<SocialCredential?> google(String clientId) async {
    calls++;
    return const SocialCredential('test-identity');
  }
}

Future<void> settle(WidgetTester tester) async {
  // The logo loops, so pumpAndSettle would never complete.
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

Future<void> open(
  WidgetTester tester,
  ApiClient api, {
  FakeSocial? social,
  Uri? link,
}) async {
  tester.view.physicalSize = const Size(390, 1100);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData.dark(),
      home: AuthScreen(api: api, socialAuth: social, initialLink: link),
    ),
  );
  await tester.runAsync(
    () => Future<void>.delayed(const Duration(milliseconds: 100)),
  );
  await settle(tester);
}

Future<void> tapText(WidgetTester tester, String text) async {
  final target = find.text(text).last;
  await tester.ensureVisible(target);
  await tester.tap(target);
  await settle(tester);
}

void main() {
  test(
    'API preserves 2FA challenge and submits social OTP and consent',
    () async {
      final api = ApiClient(
        client: MockClient((req) async {
          final body = jsonDecode(req.body) as Map;
          expect(body['otp'], '123456');
          expect(body['terms_accepted'], true);
          return http.Response(
            '{"error":"Enter your code","requires_2fa":true}',
            400,
          );
        }),
      );
      await expectLater(
        api.google(idToken: 'token', termsAccepted: true, otp: '123456'),
        throwsA(
          isA<ApiException>().having(
            (e) => e.requires2fa,
            '2FA challenge',
            true,
          ),
        ),
      );
    },
  );

  testWidgets('signup gates all methods on consent and rejects invalid email', (
    tester,
  ) async {
    var registrations = 0;
    final social = FakeSocial();
    final api = ApiClient(
      client: MockClient((req) async {
        if (req.url.path.endsWith('social-config/')) {
          return http.Response('{"google_client_id":"test"}', 200);
        }
        registrations++;
        return http.Response('{}', 400);
      }),
    );
    await open(tester, api, social: social);
    await tapText(tester, 'New here? Create an account');
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNull,
    );
    expect(
      tester.widget<OutlinedButton>(find.byType(OutlinedButton)).onPressed,
      isNull,
    );
    await tester.enterText(
      find.byKey(const ValueKey('signUp-Username')),
      'new-user',
    );
    await tester.enterText(
      find.byKey(const ValueKey('signUp-Email')),
      'invalid-email',
    );
    await tester.enterText(
      find.byKey(const ValueKey('signUp-Create password')),
      'long-password',
    );
    await tester.tap(find.byType(Checkbox));
    await settle(tester);
    await tapText(tester, 'Create account');
    expect(find.text('Enter a valid email address.'), findsOneWidget);
    expect(registrations, 0);
    expect(social.calls, 0);
  });

  testWidgets('social 2FA retries the same credential with the code', (
    tester,
  ) async {
    final social = FakeSocial();
    final bodies = <Map<String, dynamic>>[];
    final api = ApiClient(
      client: MockClient((req) async {
        if (req.url.path.endsWith('social-config/')) {
          return http.Response('{"google_client_id":"test"}', 200);
        }
        bodies.add(jsonDecode(req.body) as Map<String, dynamic>);
        return http.Response(
          '{"error":"Enter your code","requires_2fa":true}',
          400,
        );
      }),
    );
    await open(tester, api, social: social);
    expect(
      find.byKey(const ValueKey('signIn-Authenticator code')),
      findsNothing,
    );
    await tapText(tester, 'Continue with Google');
    await tester.enterText(
      find.byKey(const ValueKey('signIn-Authenticator code')),
      '123456',
    );
    await tapText(tester, 'Verify & sign in');
    expect(social.calls, 1);
    expect(bodies.last['credential'], 'test-identity');
    expect(bodies.last['otp'], '123456');
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'password reset uses neutral confirmation and supports an email link',
    (tester) async {
      final requests = <http.Request>[];
      final api = ApiClient(
        client: MockClient((req) async {
          requests.add(req);
          return http.Response('{}', 200);
        }),
      );
      await open(tester, api);
      await tapText(tester, 'Forgot password?');
      await tester.enterText(
        find.byKey(const ValueKey('forgot-Email')),
        'person@example.com',
      );
      await tapText(tester, 'Send reset link');
      expect(
        find.textContaining('If an account exists for person@example.com'),
        findsOneWidget,
      );
      expect(requests.last.url.path, '/api/auth/password/reset/request/');
      await tapText(tester, 'Have an email link?');
      await tester.enterText(
        find.byKey(const ValueKey('emailLink-Email link')),
        'https://example.com/auth1.html?reset_token=reset-example',
      );
      await tapText(tester, 'Open email link');
      await tester.enterText(
        find.byKey(const ValueKey('reset-New password')),
        'new-password',
      );
      await tapText(tester, 'Reset password');
      expect(requests.last.url.path, '/api/auth/password/reset/confirm/');
      expect(jsonDecode(requests.last.body), {
        'token': 'reset-example',
        'new_password': 'new-password',
      });
      expect(
        find.text('Password reset. Sign in with your new password.'),
        findsOneWidget,
      );
    },
  );

  testWidgets('verification links call the website verification endpoint', (
    tester,
  ) async {
    String? token;
    final api = ApiClient(
      client: MockClient((req) async {
        if (req.url.path.endsWith('email/verify/')) {
          token = jsonDecode(req.body)['token'] as String;
        }
        return http.Response('{}', 200);
      }),
    );
    await open(
      tester,
      api,
      link: Uri.parse('leadgenius://auth?verify_token=verify-example'),
    );
    expect(token, 'verify-example');
    expect(
      find.text('Email verified. You’re ready to sign in.'),
      findsOneWidget,
    );
  });

  testWidgets(
    'successful registration with failed auto-login returns to sign in',
    (tester) async {
      Map? registration;
      final api = ApiClient(
        client: MockClient((req) async {
          if (req.url.path.endsWith('register/')) {
            registration = jsonDecode(req.body) as Map;
            return http.Response('{}', 201);
          }
          if (req.url.path.endsWith('login/')) {
            return http.Response('{"error":"Try again"}', 503);
          }
          return http.Response('{}', 200);
        }),
      );
      await open(tester, api);
      await tapText(tester, 'New here? Create an account');
      await tester.enterText(
        find.byKey(const ValueKey('signUp-Username')),
        'new-user',
      );
      await tester.enterText(
        find.byKey(const ValueKey('signUp-Email')),
        'user@example.com',
      );
      await tester.enterText(
        find.byKey(const ValueKey('signUp-Create password')),
        'new-password',
      );
      await tester.tap(find.byType(Checkbox));
      await settle(tester);
      await tapText(tester, 'Create account');
      expect(registration?['terms_accepted'], true);
      expect(registration?['tenant_name'], "new-user's Workspace");
      expect(
        find.text('Account created. Sign in to continue.'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'small screens and enlarged text remain scrollable; privacy opens directly',
    (tester) async {
      final api = ApiClient(
        client: MockClient((_) async => http.Response('{}', 200)),
      );
      await open(tester, api);
      tester.view.physicalSize = const Size(320, 640);
      tester.platformDispatcher.textScaleFactorTestValue = 1.6;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await settle(tester);
      await tapText(tester, 'New here? Create an account');
      await tapText(tester, 'Privacy Policy');
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 100)),
      );
      await settle(tester);
      expect(find.byType(TermsScreen), findsOneWidget);
      expect(find.text('2. Privacy Policy'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
}
