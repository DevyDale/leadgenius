// Website chat: the owner sees their chat link, the site being watched, and
// hands the install to their web person; nobody pastes code unless they
// choose "Do it myself".
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/install_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/state/app_state.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

const site = 'https://www.katobakery.example/';

Map<String, dynamic> business({String? seen}) => {
      'id': 5, 'name': 'Kato Bakery', 'website_url': site, 'status': 'LIVE', 'push_min_urgency': 'HIGH',
      'knowledge_chunk_count': 12, 'knowledge_page_count': 3, 'bot_count': 1, 'chat_seen_at': seen,
    };

Map<String, dynamic> info({String? seen}) => {
      'snippet': '<script src="https://lg.example/static/js/leadgenius-widget.js" data-business-id="5"></script>',
      'chat_url': 'https://lg.example/chat/5-kato-bakery/',
      'guide': {'platform': 'wix', 'label': 'Wix', 'steps': ['Open Settings → Custom code.', 'Paste the code.'], 'fallback': ''},
      'chat_seen_at': seen, 'chat_seen_url': seen == null ? '' : 'https://katobakery.example/menu',
    };

http.Response ok(Object body, [int status = 200]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

MockClient backend(List<http.Request> requests, {String? seen, List<Map<String, dynamic>> invites = const []}) =>
    MockClient((req) async {
      requests.add(req);
      final p = req.url.path;
      if (p.endsWith('/website-connection/')) {
        return http.Response(jsonEncode({'state': 'NOT_CONNECTED', 'status': 'NOT_CONNECTED', 'next_action': null}), 200);
      }
      if (p.endsWith('/connect-website/')) {
        return http.Response(jsonEncode({'learning': false, 'connection_id': null, 'status': 'NOT_CONNECTED',
          'next_action': {'type': 'manual_snippet', 'platform': 'wix'}}), 200);
      }
      if (p.endsWith('/install-snippet/')) return ok(info(seen: seen));
      if (p.endsWith('/install-invites/') && req.method == 'GET') return http.Response(jsonEncode({'invites': invites}), 200);
      if (p.endsWith('/install-invites/') && req.method == 'POST') {
        final body = jsonDecode(req.body) as Map;
        return http.Response(jsonEncode({'id': 7, 'email': body['email'], 'name': body['name'], 'state': 'sent',
          'url': 'https://lg.example/install/abc/'}), 201);
      }
      if (p.endsWith('/bots/')) {
        return ok([{'id': 9, 'name': 'Ava', 'tone': 'FRIENDLY', 'languages': ['en'], 'greeting': 'Hi! I’m Ava. Ask me anything.', 'is_default': true}]);
      }
      if (p.endsWith('/sandbox/')) {
        final body = jsonDecode(req.body) as Map;
        return ok({'reply': 'Fresh bread, cakes and coffee. Which would you like?', 'tier_used': 'TIER1_FAST',
          'handoff': false, 'reason': 'answered', 'preview_only': true, 'elapsed_ms': 5, 'echo': body});
      }
      if (p.endsWith('/businesses/')) return http.Response(jsonEncode({'results': [business(seen: seen)]}), 200);
      return http.Response('{"error":"unexpected ${req.method} $p"}', 500);
    });

Widget host(AppState app) => ChangeNotifierProvider.value(
      value: app,
      child: MaterialApp(theme: buildLeadGeniusTheme(), home: const InstallScreen(businessId: 5)),
    );

AppState appWith({String? seen}) => AppState()
  ..businesses = [Business.fromJson(business(seen: seen))]
  ..selectedBusinessId = 5;

Finder progress(String value) =>
    find.byWidgetPredicate((w) => w is Semantics && w.properties.label == 'Setup progress' && w.properties.value == value);

void tall(WidgetTester tester) {
  tester.view.physicalSize = const Size(390, 2600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('install info and invites parse the API shapes', () {
    final i = InstallInfo.fromJson(info(seen: '2026-12-12T10:00:00Z'));
    expect(i.chatUrl, endsWith('/chat/5-kato-bakery/'));
    expect(i.platformLabel, 'Wix');
    expect(i.steps, hasLength(2));
    expect(i.chatSeenAt, isNotNull);
    final inv = InstallInvite.fromJson({'id': 1, 'email': 'a@b.co', 'name': '', 'state': 'opened', 'url': 'u'});
    expect(inv.who, 'a@b.co');
    expect(inv.stateLabel, 'Opened');
    expect(NextAction.fromJson({'type': 'manual_snippet', 'platform': 'wix'}).platform, 'wix');
  });

  testWidgets('owner sees the link, the watched site, and sends the steps to their web person', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(appWith()));
      await tester.pumpAndSettle();
      expect(find.text('Customers can chat with you now'), findsOneWidget);
      expect(find.text('Put the chat on your website'), findsOneWidget);
      expect(progress('2 of 3 done'), findsOneWidget);
      expect(find.text('steps done'), findsOneWidget);
      expect(find.text('Next step'.toUpperCase()), findsOneWidget);
      expect(find.text('lg.example/chat/5-kato-bakery/'), findsOneWidget);
      expect(find.text('Not on your website yet'), findsOneWidget);
      expect(find.text('Someone else runs it'), findsOneWidget);
      expect(find.text('Open Settings → Custom code.'), findsNothing); // shown only after choosing 'I’ll do it myself'
      await tester.enterText(find.byKey(const Key('invite-email')), 'moses@example.com');
      await tester.tap(find.widgetWithText(FilledButton, 'Send'));
      await tester.pumpAndSettle();
      expect(find.text('Emailed'), findsOneWidget);
      expect(find.textContaining('Sent to moses@example.com'), findsOneWidget);
      await tester.tap(find.text('I’ll do it myself'));
      await tester.pumpAndSettle();
      expect(find.text('Open Settings → Custom code.'), findsOneWidget);
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    final post = requests.firstWhere((r) => r.method == 'POST' && r.url.path.endsWith('/install-invites/'));
    expect(jsonDecode(post.body), {'email': 'moses@example.com', 'name': '', 'platform': 'wix'});
    expect(tester.takeException(), isNull);
  });

  testWidgets('once the chat is seen on the site the owner just sees it is there', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(appWith(seen: '2026-12-12T10:00:00Z')));
      await tester.pumpAndSettle();
    }, () => backend(requests, seen: '2026-12-12T10:00:00Z'));
    expect(find.text('It’s on your website'), findsOneWidget);
    expect(find.textContaining('katobakery.example · nothing else'), findsOneWidget);
    expect(find.text('Someone else runs it'), findsNothing);
    expect(find.textContaining('On your chat link and on your website'), findsOneWidget);
    expect(progress('3 of 3 done'), findsOneWidget);
    expect(find.text('Add to website'), findsNothing); // already there
    expect(find.text('All set'), findsOneWidget);
    await tester.tap(find.text('Chat settings'));
    await tester.pumpAndSettle();
    expect(find.text('Chat code'), findsOneWidget);
    expect(find.text('Pause the chat'), findsOneWidget);
  });

  testWidgets('the owner tries their real chat right on the page, and nothing is saved', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(appWith()));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('chat-preview')), findsOneWidget);
      expect(find.text('Hi! I’m Ava. Ask me anything.'), findsOneWidget);
      expect(find.text('Ava · replies instantly'), findsOneWidget);
      await tester.tap(find.text('What do you offer?'));
      await tester.pumpAndSettle();
      expect(find.text('Fresh bread, cakes and coffee. Which would you like?'), findsOneWidget);
      expect(find.text('What do you offer?'), findsOneWidget); // the chip is gone; this is the sent message
    }, () => backend(requests));
    final sent = requests.where((r) => r.url.path.endsWith('/sandbox/')).single;
    final body = jsonDecode(sent.body) as Map;
    expect(body['bot_id'], 9);
    expect(body['include_unapproved'], false); // what customers get: approved information only
    expect(requests.where((r) => r.url.path.endsWith('/chat/')), isEmpty);
  });

  testWidgets('fits a small phone with large text', (tester) async {
    tester.view.physicalSize = const Size(320, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await http.runWithClient(() async {
      await tester.pumpWidget(ChangeNotifierProvider.value(
        value: appWith(),
        child: MaterialApp(
          theme: buildLeadGeniusTheme(),
          builder: (c, child) => MediaQuery(data: MediaQuery.of(c).copyWith(textScaler: const TextScaler.linear(1.3)), child: child!),
          home: const InstallScreen(businessId: 5),
        ),
      ));
      await tester.pumpAndSettle();
    }, () => backend([]));
    expect(tester.takeException(), isNull);
    expect(find.byKey(const Key('chat-link-card')), findsOneWidget);
    expect(find.byKey(const Key('setup-progress')), findsOneWidget);
  });
}
