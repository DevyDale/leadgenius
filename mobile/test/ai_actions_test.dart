import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/ai_actions_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> tool(String id, String name, String risk, {bool approval = false, bool forReceptionist = true, bool enabled = true}) => {
  'id': id, 'name': name, 'description': '$name description.', 'category': 'Leads', 'risk': risk,
  'for_receptionist': forReceptionist, 'enabled': enabled, 'approval': 'DEFAULT', 'requires_approval': approval,
  'default_requires_approval': approval, 'available': true, 'unavailable_reason': '', 'parameters': [], 'output': '',
  'timeout_seconds': 5,
};

Map<String, dynamic> toolsJson({bool canManage = true, bool enabled = true}) => {
  'actions_enabled': enabled,
  'can_manage': canManage,
  'pending_approvals': 1,
  'tools': [
    tool('create_lead', 'Save customer details', 'LOW'),
    tool('create_appointment_request', 'Request an appointment', 'MEDIUM', approval: true),
    tool('get_interaction_history', 'Read conversation history', 'LOW', forReceptionist: false),
  ],
};

Map<String, dynamic> execution({String id = '11111111-2222-3333-4444-555555555555', String status = 'AWAITING_APPROVAL',
    String error = '', Map<String, dynamic>? result}) => {
  'id': id, 'tool': 'create_appointment_request', 'tool_name': 'Request an appointment', 'category': 'Appointments',
  'risk': 'MEDIUM', 'status': status, 'status_label': status, 'actor': 'RECEPTIONIST', 'actor_label': 'AI receptionist',
  'requested_by_name': '', 'arguments': {'requested_time': 'Friday 3pm', 'service': 'Cake tasting', 'lead_id': 9},
  'result': result ?? {}, 'error_code': '', 'error_message': error, 'provider': 'groq', 'model': 'x',
  'approval_required': true, 'decided_by_name': status == 'AWAITING_APPROVAL' ? '' : 'Olive', 'decided_at': null,
  'decision_note': '', 'conversation_id': 3, 'lead': {'id': 9, 'name': 'Priya', 'email': '', 'phone': ''},
  'created_at': DateTime.now().toUtc().toIso8601String(), 'finished_at': null,
};

MockClient backend(List<http.Request> requests, {bool canManage = true}) => MockClient((req) async {
  requests.add(req);
  final path = req.url.path;
  if (path.endsWith('/tools/') && req.method == 'GET') return http.Response(jsonEncode(toolsJson(canManage: canManage)), 200);
  if (path.endsWith('/tools/') && req.method == 'PUT') {
    return http.Response(jsonEncode(toolsJson(enabled: (jsonDecode(req.body) as Map)['actions_enabled'] as bool)), 200);
  }
  if (path.contains('/tools/') && req.method == 'PATCH') return http.Response(jsonEncode(toolsJson()), 200);
  if (path.endsWith('/tool-approvals/')) return http.Response(jsonEncode([execution()]), 200);
  if (path.endsWith('/tool-executions/')) {
    return http.Response(jsonEncode([
      execution(id: '99999999-2222-3333-4444-555555555555', status: 'FAILED', error: 'Sam has not turned on notifications.'),
    ]), 200);
  }
  if (path.endsWith('/approve/')) {
    return http.Response(jsonEncode(execution(status: 'COMPLETED', result: {'summary': 'Passed to the team.', 'data': {}})), 200);
  }
  if (path.endsWith('/reject/')) return http.Response(jsonEncode(execution(status: 'REJECTED')), 200);
  return http.Response('{"error":"unexpected"}', 500);
});

void tall(WidgetTester tester, {double width = 800}) {
  tester.view.physicalSize = Size(width, 3000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget host() => MaterialApp(
  theme: buildLeadGeniusTheme(),
  home: const AiActionsScreen(businessId: 5, businessName: 'Bakery'),
);

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('models parse the tools and execution API shapes', () {
    final settings = AiToolSettings.fromJson(toolsJson());
    expect(settings.actionsEnabled, isTrue);
    expect(settings.receptionistTools.map((t) => t.id), ['create_lead', 'create_appointment_request']);
    expect(settings.tools[1].riskLabel, 'Medium impact');
    final e = AiToolExecution.fromJson(execution());
    expect(e.pending, isTrue);
    expect(e.leadName, 'Priya');
    expect(e.details, [('Requested time', 'Friday 3pm'), ('For', 'Cake tasting')]); // ids hidden
  });

  testWidgets('owner sees the switch, approvals, tools and history', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
    }, () => backend(requests));
    expect(find.text('AI actions are on'), findsOneWidget);
    expect(find.text('Waiting for your approval'), findsOneWidget);
    expect(find.textContaining('Friday 3pm', findRichText: true), findsOneWidget);
    expect(find.text('Save customer details'), findsOneWidget);
    expect(find.text('Read conversation history'), findsNothing); // staff-only tool
    expect(find.text('Waits for your approval each time.'), findsOneWidget);
    expect(find.text('Didn’t work'), findsOneWidget);
    for (final r in requests) {
      expect(r.headers['Authorization'], 'Token test-token');
    }
  });

  testWidgets('approving asks first and sends the decision to the server', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Approve'));
      await tester.pumpAndSettle();
      expect(find.text('Approve “Request an appointment”?'), findsOneWidget);
      await tester.enterText(find.byType(TextField), 'Fine by me');
      await tester.tap(find.widgetWithText(TextButton, 'Approve'));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    final post = requests.lastWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/receptionist/businesses/5/tool-executions/11111111-2222-3333-4444-555555555555/approve/');
    expect(jsonDecode(post.body), {'note': 'Fine by me'});
    expect(find.text('Request an appointment: done. Passed to the team.'), findsOneWidget);
  });

  testWidgets('rejecting sends reject', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(OutlinedButton, 'Reject'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(TextButton, 'Reject'));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    expect(requests.lastWhere((r) => r.method == 'POST').url.path, endsWith('/reject/'));
  });

  testWidgets('turning actions off and a tool off goes to the server', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
      await tester.tap(find.byType(Switch).first);
      await tester.pumpAndSettle();
      await tester.tap(find.byType(Switch).at(1));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    final put = requests.firstWhere((r) => r.method == 'PUT');
    expect(jsonDecode(put.body), {'actions_enabled': false});
    final patch = requests.firstWhere((r) => r.method == 'PATCH');
    expect(patch.url.path, '/api/receptionist/businesses/5/tools/create_lead/');
    expect(jsonDecode(patch.body), {'enabled': false});
  });

  testWidgets('a member can look but not change or approve', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
    }, () => backend(requests, canManage: false));
    expect(find.textContaining('Only the business owner or an admin'), findsOneWidget);
    expect(find.text('Waiting for your approval'), findsNothing);
    expect(find.text('History'), findsNothing);
    expect(tester.widgetList<Switch>(find.byType(Switch)).every((s) => s.onChanged == null), isTrue);
    expect(requests.where((r) => r.url.path.contains('tool-')), isEmpty);
  });

  for (final width in [320.0, 390.0]) {
    testWidgets('AI actions fit a $width px phone', (tester) async {
      tall(tester, width: width);
      await http.runWithClient(() async {
        await tester.pumpWidget(host());
        await tester.pumpAndSettle();
      }, () => backend([]));
      expect(tester.takeException(), isNull);
    });
  }
}
