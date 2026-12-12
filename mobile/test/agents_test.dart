import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/agents_screen.dart';
import 'package:leadgenius_mobile/screens/business_setup_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> agent(String id, String name, {String audience = 'CUSTOMER', bool enabled = true,
    bool canDisable = true, List<Map<String, dynamic>> tools = const []}) => {
  'id': id, 'name': name, 'description': '$name description.', 'category': 'x', 'audience': audience,
  'objectives': ['Objective of $name'], 'responsibilities': '', 'industry_guidance': '', 'enabled': enabled,
  'can_disable': canDisable, 'recommended': id == 'receptionist', 'instructions': '', 'max_instructions': 1500,
  'task': 'action_answer', 'tools': tools,
  'escalation': [
    {'id': 'human_requested', 'label': 'Customer asks for a person', 'description': '', 'enabled': true, 'locked': true},
    if (id == 'support')
      {'id': 'complaints_to_human', 'label': 'Complaints go to a person', 'description': '', 'enabled': false, 'locked': false},
  ],
};

Map<String, dynamic> teamJson({bool canManage = true, bool salesOn = false}) => {
  'industry': 'restaurant', 'can_manage': canManage, 'actions_enabled': true,
  'agents': [
    agent('receptionist', 'AI Receptionist', canDisable: false, tools: [
      {'id': 'create_lead', 'name': 'Save customer details', 'risk': 'LOW', 'needs_approval': false, 'granted': true},
      {'id': 'create_reservation_request', 'name': 'Request a table', 'risk': 'LOW', 'needs_approval': false, 'granted': true},
    ]),
    agent('sales', 'AI Sales Agent', enabled: salesOn),
    agent('support', 'AI Customer Support Agent'),
    agent('assistant', 'AI Business Assistant', audience: 'STAFF'),
  ],
};

Map<String, dynamic> perfJson({bool memberView = false}) => {
  'days': 30,
  'agents': [
    {'agent': 'receptionist', 'audience': 'CUSTOMER', 'conversations': 4, 'answered': 3, 'resolved': 2, 'escalations': 1,
     'leads_captured': 2, 'handovers_in': 0,
     'tool_executions': {'completed': 5, 'failed': 0, 'awaiting_approval': 1, 'rejected': 0},
     'ai_usage': memberView ? null : {'requests': 9}},
  ],
  'definitions': {'resolved': 'Answered, never handed to a person, quiet for 24 hours.'},
};

Map<String, dynamic> activityJson() => {
  'handovers': [
    {'conversation_id': 3, 'from_agent': 'receptionist', 'to_agent': 'human', 'reason': 'customer_requested',
     'created_at': DateTime.now().toUtc().toIso8601String()},
  ],
  'actions': [
    {'id': 'a', 'agent': 'receptionist', 'tool': 'create_lead', 'tool_name': 'Save customer details',
     'status': 'COMPLETED', 'conversation_id': 3, 'created_at': DateTime.now().toUtc().toIso8601String()},
  ],
};

Map<String, dynamic> setupJson({Map<String, dynamic> profile = const {}}) => {
  'industry': 'restaurant', 'can_manage': true,
  'templates': [
    {'id': 'general', 'name': 'General business', 'description': 'Any business.'},
    {'id': 'restaurant', 'name': 'Restaurant & food service', 'description': 'Restaurants and cafés.'},
  ],
  'planned_industries': [{'id': 'retail', 'name': 'Retail'}],
  'template': {
    'id': 'restaurant', 'name': 'Restaurant & food service',
    'profile_fields': [
      {'id': 'cuisine', 'label': 'Cuisine', 'type': 'text', 'help': '', 'choices': [], 'min': null, 'max': null, 'max_length': 150},
      {'id': 'takes_reservations', 'label': 'Do you take table reservations?', 'type': 'bool', 'help': '', 'choices': [],
       'min': null, 'max': null, 'max_length': null},
      {'id': 'max_party_size', 'label': 'Largest group', 'type': 'int', 'help': '', 'choices': [], 'min': 1, 'max': 200,
       'max_length': null},
      {'id': 'payment_methods', 'label': 'Payment methods', 'type': 'multichoice', 'help': '',
       'choices': [{'value': 'cash', 'label': 'Cash'}, {'value': 'card', 'label': 'Card'}], 'min': null, 'max': null,
       'max_length': null},
    ],
    'knowledge_categories': [
      {'id': 'hours', 'label': 'Opening hours', 'kind': 'HOURS', 'suggested_title': 'Opening hours', 'help': 'When you open.',
       'essential': true, 'entries_of_kind': 1, 'done': true},
      {'id': 'menu', 'label': 'Menu & prices', 'kind': 'PRICING', 'suggested_title': 'Menu', 'help': 'Your menu.',
       'essential': true, 'entries_of_kind': 0, 'done': false},
    ],
    'modules': [
      {'id': 'reservations', 'name': 'Reservations', 'description': '', 'status': 'request_only', 'note': 'You confirm each one.'},
      {'id': 'orders', 'name': 'Orders', 'description': 'Not built yet.', 'status': 'planned', 'note': ''},
    ],
    'terminology': {}, 'dashboard_widgets': [], 'customer_experience': {}, 'workflows': [], 'recommended_agents': [],
  },
  'profile': profile,
  'hours': {'mon': [{'open': '11:00', 'close': '22:00'}], 'sun': []},
  'location': {'city': 'Kampala'},
  'setup': {'steps': [
    {'id': 'profile', 'label': 'Tell customers about your business', 'done': profile.isNotEmpty},
    {'id': 'actions', 'label': 'Let the receptionist take requests (AI actions)', 'done': true},
  ], 'done': 1, 'total': 2},
};

void tall(WidgetTester tester, {double width = 800}) {
  tester.view.physicalSize = Size(width, 4000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget host(Widget child) => MaterialApp(theme: buildLeadGeniusTheme(), home: child);

/// Opens one of the AI agents page's tabs (Team, Ask, Activity).
Future<void> openTab(WidgetTester tester, String name) async {
  await tester.tap(find.descendant(of: find.byType(TabBar), matching: find.text(name)));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('models parse the agents, performance, activity and setup shapes', () {
    final team = AgentTeam.fromJson(teamJson());
    expect(team.agents.map((a) => a.id), ['receptionist', 'sales', 'support', 'assistant']);
    expect(team.staffAgents.map((a) => a.id), ['assistant']);
    expect(team.nameOf('human'), 'Your team');
    expect(team.agents.first.tools.where((t) => t.granted).length, 2);
    final perf = AgentPerformance.fromJson(perfJson());
    expect(perf.byAgent['receptionist']!.resolved, 2);
    expect(perf.byAgent['receptionist']!.actionsAwaiting, 1);
    expect(AgentActivity.fromJson(activityJson()).handovers.single.toAgent, 'human');
    expect(agentHandoverReason('purchase_intent'), 'customer ready to buy');
    final setup = BusinessSetup.fromJson(setupJson());
    expect(setup.profileFields.map((f) => f.type), ['text', 'bool', 'int', 'multichoice']);
    expect(setup.modules.first.statusLabel, 'Requests only');
    expect(setup.description, 'Restaurants and cafés.');
    expect(agentPlainText('**Total:** 3\n## Leads'), 'Total: 3\nLeads');
  });

  testWidgets('owner sees agents, performance, activity and can turn an agent on', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      expect(find.text('AI Receptionist'), findsOneWidget);
      expect(find.text('AI Business Assistant'), findsWidgets);
      expect(find.text('TALK TO YOUR CUSTOMERS'), findsOneWidget);
      expect(find.text('WORK FOR YOUR TEAM'), findsOneWidget);
      // The receptionist has no switch; Sales is off.
      expect(find.descendant(of: find.byKey(const ValueKey('agent-receptionist')), matching: find.text('Always on')),
          findsOneWidget);
      final salesSwitch = find.descendant(of: find.byKey(const ValueKey('agent-sales')), matching: find.byType(Switch));
      expect(tester.widget<Switch>(salesSwitch).value, isFalse);
      await tester.tap(salesSwitch);
      await tester.pumpAndSettle();
      expect(find.text('AI Sales Agent is now on.'), findsOneWidget);
      // Tapping an agent opens its own page with results and settings.
      await tester.tap(find.byKey(const ValueKey('agent-receptionist')));
      await tester.pumpAndSettle();
      expect(find.text('Always on · pause it from Chat bots'), findsOneWidget);
      expect(find.text('resolved by AI'), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await openTab(tester, 'Activity');
      expect(find.text('AI Receptionist → Your team · customer asked for a person'), findsWidgets);
    }, () => MockClient((req) async {
      requests.add(req);
      final path = req.url.path;
      if (path.endsWith('/agents/') && req.method == 'GET') return http.Response(jsonEncode(teamJson()), 200);
      if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson()), 200);
      if (path.endsWith('/agents/activity/')) return http.Response(jsonEncode(activityJson()), 200);
      if (path.endsWith('/agents/sales/') && req.method == 'PATCH') {
        return http.Response(jsonEncode(teamJson(salesOn: true)), 200);
      }
      return http.Response('{"error":"unexpected"}', 500);
    }));
    final patch = requests.singleWhere((r) => r.method == 'PATCH');
    expect(jsonDecode(patch.body), {'enabled': true});
    for (final r in requests) {
      expect(r.headers['Authorization'], 'Token test-token');
    }
  });

  testWidgets('saving an agent sends instructions, granted tools and only unlocked rules', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('agent-receptionist')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'Mention the lunch special.');
      await tester.ensureVisible(find.text('Request a table'));
      await tester.tap(find.text('Request a table'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save AI Receptionist'));
      await tester.pumpAndSettle();
      // Saved: back on the team list.
      expect(find.text('TALK TO YOUR CUSTOMERS'), findsOneWidget);
    }, () => MockClient((req) async {
      requests.add(req);
      final path = req.url.path;
      if (path.endsWith('/agents/') && req.method == 'GET') return http.Response(jsonEncode(teamJson()), 200);
      if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson()), 200);
      if (path.endsWith('/agents/activity/')) return http.Response(jsonEncode(activityJson()), 200);
      if (req.method == 'PATCH') return http.Response(jsonEncode(teamJson()), 200);
      return http.Response('{"error":"unexpected"}', 500);
    }));
    final patch = requests.singleWhere((r) => r.method == 'PATCH');
    expect(patch.url.path, endsWith('/agents/receptionist/'));
    expect(jsonDecode(patch.body), {
      'instructions': 'Mention the lunch special.',
      'tools': ['create_lead'],
      'escalation': <String, dynamic>{}, // the locked rule is never sent
    });
  });

  testWidgets('a team member who cannot manage sees no switches but can ask the assistant', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      expect(tester.widgetList<Switch>(find.byType(Switch)).every((s) => s.onChanged == null), isTrue);
      expect(find.text('Agent activity'), findsNothing);
      expect(find.text('AI requests'), findsNothing);                // members are not shown AI usage
      expect(find.descendant(of: find.byType(TabBar), matching: find.text('Activity')), findsNothing);
      await openTab(tester, 'Ask');
      await tester.enterText(find.widgetWithText(TextField, 'e.g. Which leads need attention today?'), 'How many leads?');
      await tester.tap(find.byTooltip('Ask'));
      await tester.pumpAndSettle();
    }, () => MockClient((req) async {
      requests.add(req);
      final path = req.url.path;
      if (path.endsWith('/agents/') && req.method == 'GET') return http.Response(jsonEncode(teamJson(canManage: false)), 200);
      if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson(memberView: true)), 200);
      if (path.endsWith('/agents/assistant/ask/')) {
        return http.Response(jsonEncode({
          'agent': 'assistant', 'reply': '**Leads:** 3',
          'facts': [{'tool': 'get_business_summary', 'status': 'COMPLETED', 'summary': 'Activity for the last 7 days.'}],
          'actions_waiting_for_approval': 0,
        }), 200);
      }
      return http.Response('{"error":"unexpected"}', 500);
    }));
    expect(requests.any((r) => r.url.path.endsWith('/activity/')), isFalse);
    final ask = requests.singleWhere((r) => r.method == 'POST');
    expect(jsonDecode(ask.body), {'message': 'How many leads?', 'history': []});
    expect(find.text('Leads: 3'), findsOneWidget); // markdown removed
    expect(find.text('✓ Activity for the last 7 days.'), findsOneWidget);
  });

  testWidgets('business setup shows the template and saves profile, hours and location', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const BusinessSetupScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      expect(find.text('Bistro · Restaurant & food service'), findsOneWidget);
      expect(find.text('1 of 2 setup steps done'), findsOneWidget);
      expect(find.text('Requests only'), findsOneWidget);
      expect(find.text('Coming later'), findsOneWidget);
      expect(find.text('Coming later: Retail.'), findsOneWidget);
      expect(find.text('11:00'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, 'Cuisine'), 'Ugandan grill');
      await tester.enterText(find.widgetWithText(TextField, 'Largest group'), '12');
      await tester.tap(find.widgetWithText(FilterChip, 'Cash'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save business details'));
      await tester.pumpAndSettle();
    }, () => MockClient((req) async {
      requests.add(req);
      if (req.method == 'GET') return http.Response(jsonEncode(setupJson()), 200);
      if (req.method == 'PUT') {
        return http.Response(jsonEncode({...setupJson(profile: {'cuisine': 'Ugandan grill'}), 'indexing': 'queued'}), 200);
      }
      return http.Response('{"error":"unexpected"}', 500);
    }));
    final put = requests.singleWhere((r) => r.method == 'PUT');
    expect(jsonDecode(put.body), {
      'industry': 'restaurant',
      'profile': {'cuisine': 'Ugandan grill', 'max_party_size': 12, 'payment_methods': ['cash']},
      'hours': {'mon': [{'open': '11:00', 'close': '22:00'}], 'sun': []},
      'location': {'city': 'Kampala'},
    });
    expect(find.text('Saved. Your receptionist will use these details within a minute.'), findsOneWidget);
  });

  testWidgets('business setup shows the server’s field errors', (tester) async {
    tall(tester);
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const BusinessSetupScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save business details'));
      await tester.pumpAndSettle();
    }, () => MockClient((req) async {
      if (req.method == 'GET') return http.Response(jsonEncode(setupJson()), 200);
      return http.Response(jsonEncode({'error': 'Please check the highlighted fields.',
        'fields': {'max_party_size': 'Must be a whole number from 1 to 200.', 'hours.days': 'Monday: closing time is before opening.'}}), 400);
    }));
    expect(find.text('Must be a whole number from 1 to 200.'), findsOneWidget);
    expect(find.text('Monday: closing time is before opening.'), findsOneWidget);
    expect(find.text('Please check the highlighted fields.'), findsOneWidget);
  });

  testWidgets('both screens lay out on a 320px phone without overflow', (tester) async {
    tall(tester, width: 320);
    final client = MockClient((req) async {
      final path = req.url.path;
      if (path.endsWith('/industry/')) return http.Response(jsonEncode(setupJson()), 200);
      if (path.endsWith('/agents/')) return http.Response(jsonEncode(teamJson()), 200);
      if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson()), 200);
      if (path.endsWith('/agents/activity/')) return http.Response(jsonEncode(activityJson()), 200);
      return http.Response('{"error":"unexpected"}', 500);
    });
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.tap(find.byKey(const ValueKey('agent-receptionist')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pageBack();
      await tester.pumpAndSettle();
      for (final tab in ['Ask', 'Activity']) {
        await openTab(tester, tab);
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(host(const BusinessSetupScreen(businessId: 5, businessName: 'A restaurant with a long name')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }, () => client);
  });
}
