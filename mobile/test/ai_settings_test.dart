import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/ai_settings_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> model(String provider, String id, String name, {String? input, String? output}) => {
  'id': '$provider:$id',
  'provider': provider,
  'model': id,
  'name': name,
  'tier': 'fast',
  'available': true,
  'note': '',
  'context_window': 131072,
  'max_output_tokens': 65536,
  'capabilities': {'chat': true},
  'pricing': input == null ? null : {'input_per_million': input, 'output_per_million': output, 'currency': 'USD', 'version': 'groq-docs'},
};

Map<String, dynamic> settingsJson({bool canManage = true, Map<String, dynamic>? preference}) => {
  'can_manage': canManage,
  'approved_providers': ['groq', 'gemini'],
  'providers': [
    {
      'id': 'groq', 'name': 'Groq', 'description': 'Fast open-weight models.', 'requires_explicit_approval': false,
      'approved': true, 'approval_source': 'default', 'configured': true, 'setup_settings': [],
      'status': 'available', 'status_label': 'Ready',
      'models': [model('groq', 'openai/gpt-oss-20b', 'GPT-OSS 20B', input: '0.17', output: '0.36')],
    },
    {
      'id': 'gemini', 'name': 'Google Gemini', 'description': 'Background work.', 'requires_explicit_approval': false,
      'approved': true, 'approval_source': 'default', 'configured': true, 'setup_settings': [],
      'status': 'available', 'status_label': 'Ready',
      'models': [model('gemini', 'gemini-2.5-flash', 'Gemini 2.5 Flash')],
    },
    {
      'id': 'anthropic', 'name': 'Anthropic', 'description': 'Only used after a business approves it.',
      'requires_explicit_approval': true, 'approved': false, 'approval_source': 'default', 'configured': false,
      'setup_settings': ['ANTHROPIC_API_KEY'], 'status': 'not_configured', 'status_label': 'Not connected',
      'models': [model('anthropic', 'claude-x', 'claude-x')],
    },
  ],
  'tasks': [
    {
      'id': 'simple_question', 'label': 'Simple customer questions', 'description': 'Opening hours and the like.',
      'realtime': true, 'preference': preference,
      'active': {'provider': 'groq', 'model': 'openai/gpt-oss-20b', 'name': 'GPT-OSS 20B'},
      'fallbacks': [{'provider': 'gemini', 'model': 'gemini-2.5-flash', 'name': 'Gemini 2.5 Flash'}],
    },
    {
      'id': 'extraction', 'label': 'Capturing customer details', 'description': 'Names and contact details.',
      'realtime': false, 'preference': null, 'active': null, 'fallbacks': [],
    },
  ],
  'recent_changes': [
    {'action': 'PROVIDER_BLOCKED', 'label': 'Provider blocked', 'detail': {'provider': 'gemini'}, 'user_name': 'Owner', 'created_at': '2026-12-03T10:00:00Z'},
  ],
  'pricing_sources': {},
};

final usageJson = {
  'days': 30, 'scope': 'business', 'requests': 12, 'answered_requests': 11, 'failed_requests': 1, 'attempts': 14,
  'failed_attempts': 3, 'fallback_answers': 2, 'input_tokens': 9000, 'output_tokens': 3000, 'total_tokens': 12000,
  'avg_latency_ms': 1450, 'estimated_cost': {'USD': '0.004210'}, 'unpriced_attempts': 3,
  'by_provider': [], 'by_model': [], 'daily': [],
  'by_task': [{'key': 'simple_question', 'label': 'Simple customer questions', 'requests': 12, 'failed': 1, 'tokens': 12000, 'avg_latency_ms': 1450, 'estimated_cost': {'USD': '0.004210'}}],
};

MockClient backend(List<http.Request> requests, {bool canManage = true}) => MockClient((req) async {
  requests.add(req);
  final path = req.url.path;
  if (req.method == 'GET' && path.endsWith('/ai/settings/')) return http.Response(jsonEncode(settingsJson(canManage: canManage)), 200);
  if (req.method == 'GET' && path.endsWith('/ai/usage/')) return http.Response(jsonEncode(usageJson), 200);
  if (req.method == 'POST' && path.contains('/ai/providers/')) return http.Response(jsonEncode(settingsJson()), 200);
  if (req.method == 'PUT' && path.contains('/ai/tasks/')) {
    return http.Response(jsonEncode(settingsJson(preference: {'provider': 'gemini', 'model': 'gemini-2.5-flash', 'name': 'Gemini 2.5 Flash', 'in_use': true, 'reason': ''})), 200);
  }
  return http.Response('{"error":"unexpected"}', 500);
});

/// The whole screen built at once (ListView only builds what is visible).
void tall(WidgetTester tester) {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget host() => MaterialApp(
  theme: buildLeadGeniusTheme(),
  home: const AiSettingsScreen(businessId: 5, businessName: 'Bakery'),
);

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('models parse the AI settings and usage API shapes', () {
    final settings = AiSettings.fromJson(settingsJson());
    expect(settings.providers.map((p) => p.id), ['groq', 'gemini', 'anthropic']);
    expect(settings.providers.last.requiresExplicitApproval, isTrue);
    expect(settings.selectableModels.map((m) => m.id), ['groq:openai/gpt-oss-20b', 'gemini:gemini-2.5-flash']);
    expect(settings.tasks.first.active!.name, 'GPT-OSS 20B');
    expect(settings.tasks.last.active, isNull);
    expect(settings.recentChanges.single.provider, 'gemini');
    final usage = AiUsageReport.fromJson(usageJson);
    expect(formatAiCost(usage.estimatedCost), '<\$0.01');
    expect(formatAiCost({'USD': '12.5'}), '\$12.50');
    expect(formatAiCost({}), '—');
  });

  testWidgets('owner sees services, jobs and activity', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
    }, () => backend(requests));
    expect(find.text('Groq'), findsOneWidget);
    expect(find.text('Not connected'), findsOneWidget);
    expect(find.text('Needs your approval'), findsOneWidget);
    expect(find.text('Uses GPT-OSS 20B (Groq), with 1 backup'), findsOneWidget);
    expect(find.textContaining('No allowed service can do this right now'), findsOneWidget);
    expect(find.text('12'), findsOneWidget);
    expect(find.text('1 couldn’t be answered by AI'), findsOneWidget);
    expect(find.textContaining('Provider blocked: Google Gemini'), findsOneWidget);
    expect(find.byType(PopupMenuButton<String>), findsNWidgets(3));
    for (final r in requests) {
      expect(r.headers['Authorization'], 'Token test-token');
    }
  });

  testWidgets('blocking a provider asks first and sends the choice to the server', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Change Google Gemini'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Block').last);
      await tester.pumpAndSettle();
      expect(find.text('Stop using Google Gemini?'), findsOneWidget);
      await tester.tap(find.widgetWithText(TextButton, 'Block'));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    final post = requests.lastWhere((r) => r.method == 'POST');
    expect(post.url.path, '/api/receptionist/businesses/5/ai/providers/gemini/');
    expect(jsonDecode(post.body), {'approved': false});
    expect(find.text('Google Gemini blocked.'), findsOneWidget);
  });

  testWidgets('choosing a model for a job sends provider and model', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
      await tester.tap(find.text('Simple customer questions').last);
      await tester.pumpAndSettle();
      expect(find.text('\$0.17 in / \$0.36 out per million tokens'), findsOneWidget);
      await tester.tap(find.text('Gemini 2.5 Flash (Google Gemini)'));
      await tester.pumpAndSettle();
    }, () => backend(requests));
    final put = requests.lastWhere((r) => r.method == 'PUT');
    expect(put.url.path, '/api/receptionist/businesses/5/ai/tasks/simple_question/');
    expect(jsonDecode(put.body), {'provider': 'gemini', 'model': 'gemini-2.5-flash'});
  });

  testWidgets('a member can look but not change anything', (tester) async {
    tall(tester);
    await http.runWithClient(() async {
      await tester.pumpWidget(host());
      await tester.pumpAndSettle();
    }, () => backend([], canManage: false));
    expect(find.text('Only the business owner or an admin can change these settings.'), findsOneWidget);
    expect(find.byType(PopupMenuButton<String>), findsNothing);
    expect(find.byIcon(Icons.chevron_right_rounded), findsNothing);
  });

  for (final width in [320.0, 390.0]) {
    testWidgets('AI settings fit a $width px phone', (tester) async {
      tester.view.physicalSize = Size(width, 2400);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await http.runWithClient(() async {
        await tester.pumpWidget(host());
        await tester.pumpAndSettle();
      }, () => backend([]));
      expect(tester.takeException(), isNull);
    });
  }
}
