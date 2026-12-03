import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/knowledge_centre.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> centreJson({bool canCurate = true}) => {
  'trust': {'VERIFIED': 2, 'AWAITING_VERIFICATION': 1, 'WEBSITE': 5, 'DOCUMENT': 0, 'OUTDATED': 1, 'CONFLICTING': 2},
  'entries_by_kind': {'FAQ': 1, 'PRODUCT': 1},
  'entry_count': 2,
  'source_count': 11,
  'open_conflicts': 1,
  'unanswered_questions': 1,
  'unanswered_question_asks': 4,
  'needs_attention': 4,
  'policy': {'review_days': 180, 'prefer_verified': true},
  'can_curate': canCurate,
};

final gapJson = {
  'id': 7,
  'representative_question': 'Do you deliver to Entebbe?',
  'occurrence_count': 4,
  'last_seen_at': '2026-12-01T10:00:00Z',
  'created_at': '2026-11-20T10:00:00Z',
  'resolved_at': null,
  'answer_entry_id': null,
};

final conflictJson = {
  'id': 3,
  'kind': 'PRICE',
  'kind_label': 'Price',
  'subject': 'Classic sourdough loaf',
  'status': 'OPEN',
  'resolution': '',
  'source_a': {'id': 10, 'kind': 'WEBSITE', 'title': 'Menu', 'url': 'https://bakery.example/menu', 'file_name': '', 'verified_at': null},
  'source_b': {'id': 11, 'kind': 'ENTRY', 'title': 'Classic sourdough loaf', 'url': '', 'file_name': '', 'verified_at': null},
  'values_a': ['6'],
  'values_b': ['8'],
  'excerpt_a': 'Classic sourdough loaf | \$6.00',
  'excerpt_b': 'Classic sourdough loaf price: \$8',
};

Map<String, dynamic> entryJson({int id = 1, String kind = 'PRODUCT', String trust = 'AWAITING_VERIFICATION'}) => {
  'id': id,
  'kind': kind,
  'kind_label': kind == 'PRODUCT' ? 'Product' : 'Question & answer',
  'title': kind == 'PRODUCT' ? 'Classic sourdough loaf' : 'Is there parking?',
  'body': 'Our bread.',
  'data': kind == 'PRODUCT' ? {'price': '15000', 'currency': 'UGX'} : <String, dynamic>{},
  'source': 11,
  'status': 'INDEXED',
  'error': '',
  'trust': trust,
  'trust_label': '',
  'verified_at': null,
  'verified_by_name': '',
  'created_from_gap': null,
  'updated_by_name': 'Owner',
  'created_at': '2026-12-01T10:00:00Z',
  'updated_at': '2026-12-01T10:00:00Z',
};

/// A fake Knowledge Centre backend recording every request.
MockClient fakeBackend(List<http.Request> requests, {bool canCurate = true}) => MockClient((req) async {
  requests.add(req);
  final path = req.url.path;
  if (req.method == 'GET' && path.endsWith('/knowledge/centre/')) {
    return http.Response(jsonEncode(centreJson(canCurate: canCurate)), 200);
  }
  if (req.method == 'GET' && path.endsWith('/knowledge-gaps/')) return http.Response(jsonEncode([gapJson]), 200);
  if (req.method == 'GET' && path.endsWith('/knowledge/conflicts/')) {
    return http.Response(jsonEncode([conflictJson]), 200);
  }
  if (req.method == 'GET' && path.endsWith('/knowledge/entries/')) {
    return http.Response(jsonEncode([entryJson(), entryJson(id: 2, kind: 'FAQ', trust: 'VERIFIED')]), 200);
  }
  if (req.method == 'POST' && path.endsWith('/answer/')) {
    return http.Response(jsonEncode({'gap': gapJson, 'entry': entryJson(kind: 'FAQ'), 'job': {'id': 1}}), 202);
  }
  if (req.method == 'POST' && path.endsWith('/resolve/')) return http.Response(jsonEncode({'conflict': conflictJson, 'job': null}), 200);
  return http.Response('{"error":"unexpected"}', 500);
});

Widget host(Widget child) => MaterialApp(
  theme: buildLeadGeniusTheme(),
  home: Scaffold(body: ListView(children: [child])),
);

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  group('models', () {
    test('centre summary, entry and conflict parse the API shapes', () {
      final summary = KnowledgeCentreSummary.fromJson(centreJson());
      expect(summary.trustCount('VERIFIED'), 2);
      expect(summary.unansweredQuestionAsks, 4);
      expect(summary.canCurate, isTrue);
      final entry = KnowledgeEntry.fromJson(entryJson());
      expect(entry.sourceId, 11);
      expect(entrySummary(entry), 'UGX 15000');
      final conflict = KnowledgeConflict.fromJson(conflictJson);
      expect(conflict.headline, 'Price of Classic sourdough loaf');
      expect(conflict.a.displayName, 'Website: /menu');
      expect(conflict.b.displayName, 'Business information: Classic sourdough loaf');
      expect(knowledgeTrustLabel('OUTDATED'), 'Possibly outdated');
    });

    test('field errors from the server are kept per field', () async {
      await http.runWithClient(() async {
        await expectLater(
          DashboardApi.instance.saveKnowledgeEntry(1, kind: 'PRODUCT', title: 'x', body: '', data: {'price': 'abc'}),
          throwsA(isA<FieldErrorsException>().having((e) => e.fields['price'], 'price error', 'Must be a number.')),
        );
      }, () => MockClient((req) async => http.Response(
        '{"error":"Please check the highlighted fields.","fields":{"price":"Must be a number."}}', 400)));
    });
  });

  testWidgets('owner sees what needs attention and can answer an unanswered question', (tester) async {
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(KnowledgeCentrePanel(businessId: 5, onChanged: () {})));
      await tester.pumpAndSettle();
    }, () => fakeBackend(requests));

    expect(find.textContaining('2 things need your attention'), findsOneWidget);
    expect(find.text('Questions your AI couldn’t answer'), findsOneWidget);
    expect(find.text('“Do you deliver to Entebbe?”'), findsOneWidget);
    expect(find.text('Price of Classic sourdough loaf'), findsOneWidget);
    expect(find.text('This is correct'), findsNWidgets(2));
    expect(find.text('Awaiting verification'), findsWidgets);
    expect(find.text('Verified'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await http.runWithClient(() async {
      await tester.tap(find.text('Answer'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, 'Yes, on Tuesdays and Fridays.');
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save answer'));
      await tester.pumpAndSettle();
    }, () => fakeBackend(requests));

    final answer = requests.lastWhere((r) => r.url.path.endsWith('/answer/'));
    expect(answer.url.path, '/api/receptionist/businesses/5/knowledge-gaps/7/answer/');
    expect(jsonDecode(answer.body), {'answer': 'Yes, on Tuesdays and Fridays.', 'verify': true});
    expect(answer.headers['Authorization'], 'Token test-token');
  });

  testWidgets('a member cannot resolve conflicts and is told who can', (tester) async {
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(KnowledgeCentrePanel(businessId: 5, onChanged: () {})));
      await tester.pumpAndSettle();
    }, () => fakeBackend(requests, canCurate: false));
    expect(find.text('This is correct'), findsNothing);
    expect(find.text('Ask the business owner or an admin to choose the correct information.'), findsOneWidget);
    expect(find.byTooltip('Trust settings'), findsNothing);
  });

  testWidgets('owner keeps one side of a conflict', (tester) async {
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(KnowledgeCentrePanel(businessId: 5, onChanged: () {})));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('This is correct').last);
      await tester.tap(find.text('This is correct').last);
      await tester.pumpAndSettle();
    }, () => fakeBackend(requests));
    final resolve = requests.lastWhere((r) => r.url.path.endsWith('/resolve/'));
    expect(jsonDecode(resolve.body), {'resolution': 'KEEP_B', 'answer': ''});
  });

  testWidgets('entry form sends structured opening hours and shows server field errors', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final bodies = <Map<String, dynamic>>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(
        theme: buildLeadGeniusTheme(),
        home: const KnowledgeEntryFormScreen(businessId: 5, canVerify: true),
      ));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Question & answer'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Opening hours').last);
      await tester.pumpAndSettle();
      // Saturday: Not stated -> Closed
      final saturday = find.ancestor(of: find.text('Saturday'), matching: find.byType(Row)).first;
      await tester.tap(find.descendant(of: saturday, matching: find.text('Not stated')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Closed').last);
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(GradientButton, 'Add information'));
      await tester.pumpAndSettle();
    }, () => MockClient((req) async {
      bodies.add(jsonDecode(req.body) as Map<String, dynamic>);
      return http.Response('{"error":"Please check the highlighted fields.","fields":{"days":"Add hours for at least one day."}}', 400);
    }));
    expect(bodies.single['kind'], 'HOURS');
    expect(bodies.single['data'], {'days': {'sat': <dynamic>[]}});
    expect(bodies.single['verify'], true);
    expect(find.text('Add hours for at least one day.'), findsOneWidget);
    expect(find.text('Please check the highlighted fields.'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  for (final width in [320.0, 390.0]) {
    testWidgets('Knowledge Centre fits a $width px phone', (tester) async {
      tester.view.physicalSize = Size(width, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await http.runWithClient(() async {
        await tester.pumpWidget(host(KnowledgeCentrePanel(businessId: 5, onChanged: () {})));
        await tester.pumpAndSettle();
      }, () => fakeBackend([]));
      expect(tester.takeException(), isNull);
    });
  }
}
