import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/agents_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'agents_test.dart' show host, openTab, perfJson, tall, teamJson;

// Captured from the real API (GET agents/observability/ and agents/activity/
// on a development business), so the models are checked against what the
// backend actually sends.
const observabilityBody = r'''{"period": {"from": "2026-11-27T03:41:05.949284+00:00", "to": "2026-12-04T03:41:05.949284+00:00", "label": "last 7 days"}, "filters": {}, "as_of": "2026-12-04T03:41:05.959850+00:00", "turns": 4, "agents": [{"agent": "receptionist", "name": "AI Receptionist", "turns": 2, "outcomes": {"answered": 1, "escalation_rule": 1}, "avg_duration_ms": 745}, {"agent": "assistant", "name": "AI Business Assistant", "turns": 1, "outcomes": {"answered": 1}, "avg_duration_ms": 3200}, {"agent": "sales", "name": "AI Sales Agent", "turns": 1, "outcomes": {"answered": 1}, "avg_duration_ms": 2100}], "intents": [{"intent": "complaint", "count": 1}, {"intent": "information", "count": 1}, {"intent": "purchase_intent", "count": 1}], "selection_reasons": [{"reason": "asked", "count": 1}, {"reason": "handover:purchase_intent", "count": 1}, {"reason": "kept", "count": 1}, {"reason": "to_human:financial", "count": 1}], "flags": [{"flag": "unverified_numbers", "count": 1}, {"flag": "recorded_by_rules", "count": 1}], "customer_context_turns": 1, "tools": [], "handovers": [{"from_agent": "receptionist", "to_agent": "human", "reason": "escalation:financial", "count": 1}, {"from_agent": "receptionist", "to_agent": "sales", "reason": "purchase_intent", "count": 1}], "usage": {"requests": 2, "attempts": 2, "failed_attempts": 0, "total_tokens": 3000, "avg_latency_ms": 800, "estimated_cost": [{"currency": "USD", "amount": "0.0004"}], "cost_is": "estimated", "verified_charges": null, "priced_calls": 1, "unpriced_calls": 1, "calls_without_usage_data": 0, "by_agent": [{"agent": "sales", "requests": 2, "tokens": 3000}], "note": "Estimated from the providers' published per-token prices in LeadGenius' price list. It is not an invoice: check your provider accounts for what was actually charged."}, "limitations": ["Turns are recorded from Phase 3 onwards; earlier conversations have no turn record."]}''';
const activityBody = r'''{"period": {"from": "2026-11-27T03:41:05.985885+00:00", "to": "2026-12-04T03:41:05.985885+00:00", "label": "last 7 days"}, "turns": [{"id": 4, "kind": "STAFF", "agent": "assistant", "agent_name": "AI Business Assistant", "conversation_id": null, "customer_id": null, "asked_by": "Olga", "location": "", "department": "", "intent": "", "intent_confidence": null, "intents": [], "selection": "asked", "outcome": "answered", "tier": "", "tools": [{"by": "agent", "tool": "get_day_summary", "status": "COMPLETED"}], "customer_context_used": false, "customer_context": {}, "flags": ["unverified_numbers"], "duration_ms": 3200, "created_at": "2026-12-04T03:35:03.391659+00:00"}, {"id": 3, "kind": "CUSTOMER", "agent": "receptionist", "agent_name": "AI Receptionist", "conversation_id": 82, "customer_id": null, "asked_by": "", "location": "Ntinda", "department": "", "intent": "complaint", "intent_confidence": 0.85, "intents": [], "selection": "to_human:financial", "outcome": "escalation_rule", "tier": "TIER3_HUMAN", "tools": [{"by": "rules", "tool": "record_support_issue", "status": "COMPLETED"}], "customer_context_used": false, "customer_context": {}, "flags": [], "duration_ms": 90, "created_at": "2026-12-04T03:35:03.391321+00:00"}, {"id": 2, "kind": "CUSTOMER", "agent": "sales", "agent_name": "AI Sales Agent", "conversation_id": 81, "customer_id": null, "asked_by": "", "location": "Kampala Road", "department": "", "intent": "purchase_intent", "intent_confidence": 0.8, "intents": [], "selection": "handover:purchase_intent", "outcome": "answered", "tier": "TIER1_FAST", "tools": [{"by": "rules", "tool": "record_qualification", "status": "COMPLETED"}], "customer_context_used": false, "customer_context": {}, "flags": ["recorded_by_rules"], "duration_ms": 2100, "created_at": "2026-12-04T03:35:03.390980+00:00"}, {"id": 1, "kind": "CUSTOMER", "agent": "receptionist", "agent_name": "AI Receptionist", "conversation_id": 81, "customer_id": null, "asked_by": "", "location": "Kampala Road", "department": "", "intent": "information", "intent_confidence": 0.5, "intents": [], "selection": "kept", "outcome": "answered", "tier": "TIER1_FAST", "tools": [], "customer_context_used": true, "customer_context": {"basis": "same_browser", "memory_ids": [1], "customer_id": 1}, "flags": [], "duration_ms": 1400, "created_at": "2026-12-04T03:35:03.389558+00:00"}], "handovers": [{"conversation_id": 82, "from_agent": "receptionist", "to_agent": "human", "reason": "escalation:financial", "created_at": "2026-12-04T03:35:03.392486Z"}, {"conversation_id": 81, "from_agent": "receptionist", "to_agent": "sales", "reason": "purchase_intent", "created_at": "2026-12-04T03:35:03.392013Z"}], "actions": []}''';

Map<String, dynamic> team({String context = 'PREFERENCES', bool canManage = true}) =>
    {...teamJson(canManage: canManage), 'customer_context': context};

MockClient api(List<http.Request> requests) => MockClient((req) async {
  requests.add(req);
  final path = req.url.path;
  if (path.endsWith('/agents/') && req.method == 'GET') return http.Response(jsonEncode(team()), 200);
  if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson()), 200);
  if (path.endsWith('/agents/activity/')) return http.Response(activityBody, 200);
  if (path.endsWith('/agents/observability/')) return http.Response(observabilityBody, 200);
  if (path.endsWith('/agents/customer-context/') && req.method == 'PUT') {
    return http.Response(jsonEncode(team(context: jsonDecode(req.body)['customer_context'] as String)), 200);
  }
  if (path.endsWith('/agents/assistant/ask/')) {
    return http.Response(jsonEncode({
      'agent': 'assistant', 'reply': 'Yesterday: 37 enquiries.',
      'facts': [{'tool': 'get_day_summary', 'status': 'COMPLETED', 'summary': 'Activity on 2026-12-03.',
                 'meta': {'scope': 'only what you can see (locations: Ntinda, plus records without one)'}}],
      'actions_waiting_for_approval': 0, 'unverified_numbers': [37],
    }), 200);
  }
  return http.Response('{"error":"unexpected"}', 500);
});

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('Phase 3 models parse the real API responses', () {
    final obs = AgentObservability.fromJson(jsonDecode(observabilityBody) as Map<String, dynamic>);
    expect(obs.turns, 4);
    expect(obs.usage!.estimatedCost.single, (currency: 'USD', amount: '0.0004'));
    expect(obs.usage!.unpricedCalls, 1);
    expect(obs.usage!.note, contains('not an invoice'));
    expect(obs.customerContextTurns, 1);
    final activity = AgentActivity.fromJson(jsonDecode(activityBody) as Map<String, dynamic>);
    final staff = activity.turns.firstWhere((t) => t.kind == 'STAFF');
    expect(staff.askedBy, 'Olga');
    expect(staff.flags, ['unverified_numbers']);
    final sales = activity.turns.firstWhere((t) => t.agent == 'sales');
    expect(sales.tools.single.byRules, isTrue);
    expect(sales.intentConfidence, 0.8);
    final member = AgentPerformance.fromJson(perfJson(memberView: true));
    expect(member.byAgent['receptionist']!.aiRequests, isNull);
    expect(agentSelectionLabel('to_human:financial'), 'to your team: money dispute');
    expect(agentSelectionLabel('handover:purchase_intent'), 'handed over: customer ready to buy');
    expect(agentHandoverReason('escalation:safety'), 'safety concern');
    expect(agentIntentLabel('purchase_intent'), 'wants to buy');
    expect(agentFlagLabel('recorded_by_rules'), 'details recorded by rules');
  });

  testWidgets('owner sees outcomes, estimated usage and turns, and can switch customer context off', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await openTab(tester, 'Activity');
      expect(find.text('Agent activity'), findsOneWidget);
      await tester.tap(find.text('Why an agent answered'));
      await tester.pumpAndSettle();
      expect(find.text('to your team: money dispute'), findsOneWidget);
      await tester.ensureVisible(find.text('AI usage and cost'));
      await tester.tap(find.text('AI usage and cost'));
      await tester.pumpAndSettle();
      expect(find.text('USD 0.0004'), findsOneWidget);
      expect(find.text('1 call(s) with no known price or usage'), findsOneWidget);
      expect(find.textContaining('not an invoice'), findsOneWidget);
      expect(find.textContaining('AI Sales Agent: wants to buy (80% sure)'), findsOneWidget);
      expect(find.text('record qualification · rules'), findsOneWidget);
      expect(find.text('returning customer'), findsOneWidget);
      await openTab(tester, 'Team');
      await tester.tap(find.text('Returning customers'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Off: treat every conversation as new'));
      await tester.pumpAndSettle();
    }, () => api(requests));
    final put = requests.singleWhere((r) => r.method == 'PUT');
    expect(jsonDecode(put.body), {'customer_context': 'OFF'});
    expect(find.text('Agents will treat every conversation as new.'), findsOneWidget);
    expect(requests.where((r) => r.url.path.endsWith('/observability/')).single.url.queryParameters['days'], '7');
  });

  testWidgets('changing the agent filter reloads activity for that agent', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await openTab(tester, 'Activity');
      await tester.tap(find.text('All agents'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('AI Sales Agent').last);
      await tester.pumpAndSettle();
    }, () => api(requests));
    final last = requests.lastWhere((r) => r.url.path.endsWith('/observability/'));
    expect(last.url.queryParameters['agent'], 'sales');
  });

  testWidgets('an answer with a number not found in the records carries a warning and the scope', (tester) async {
    tall(tester);
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await openTab(tester, 'Ask');
      await tester.enterText(find.widgetWithText(TextField, 'e.g. Which leads need attention today?'), 'Yesterday?');
      await tester.tap(find.byTooltip('Ask'));
      await tester.pumpAndSettle();
    }, () => api([]));
    expect(find.textContaining('37 was not found in the records the agent looked at'), findsOneWidget);
    expect(find.textContaining('(only what you can see (locations: Ntinda'), findsOneWidget);
  });

  testWidgets('a member cannot change customer context and loads no activity', (tester) async {
    tall(tester);
    final requests = <http.Request>[];
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Returning customers'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Off: treat every conversation as new'));
      await tester.pumpAndSettle();
    }, () => MockClient((req) async {
      requests.add(req);
      final path = req.url.path;
      if (path.endsWith('/agents/')) return http.Response(jsonEncode(team(canManage: false)), 200);
      if (path.endsWith('/agents/performance/')) return http.Response(jsonEncode(perfJson(memberView: true)), 200);
      return http.Response('{"error":"unexpected"}', 500);
    }));
    expect(requests.any((r) => r.method == 'PUT'), isFalse);
    expect(requests.any((r) => r.url.path.contains('observability') || r.url.path.contains('activity')), isFalse);
    expect(find.text('Agent activity'), findsNothing);
  });

  testWidgets('the activity view lays out on a 320px phone', (tester) async {
    tall(tester, width: 320);
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const AgentsScreen(businessId: 5, businessName: 'Bistro')));
      await tester.pumpAndSettle();
      await openTab(tester, 'Activity');
      expect(tester.takeException(), isNull);
      expect(find.text('Turn by turn'), findsOneWidget);
    }, () => api([]));
  });
}
