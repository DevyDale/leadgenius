import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/follow_ups_screen.dart';
import 'package:leadgenius_mobile/screens/sales_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response jsonResponse(Object body, int status) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Widget host(Widget child) => MaterialApp(theme: buildLeadGeniusTheme(), home: child);

void sized(WidgetTester tester, double width, {double height = 2400}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Map<String, dynamic> stage(int id, String name, String category, int position, {int? probability}) => {
  'id': id,
  'name': name,
  'description': '',
  'position': position,
  'color': '',
  'category': category,
  'probability': probability,
  'is_active': true,
  'is_won': category == 'WON',
  'is_lost': category == 'LOST',
};

Map<String, dynamic> overview({bool canManage = true}) => {
  'pipelines': [
    {
      'id': 1,
      'name': 'Events',
      'description': '',
      'industry': 'restaurant',
      'status': 'ACTIVE',
      'is_default': true,
      'stages': [
        stage(10, 'New enquiry', 'OPEN', 0, probability: 10),
        stage(11, 'Qualified', 'OPEN', 1, probability: 40),
        stage(12, 'Converted', 'WON', 2),
        stage(13, 'Lost', 'LOST', 3),
      ],
    },
  ],
  'lost_reasons': [
    {'id': 1, 'label': 'Price', 'is_active': true, 'requires_note': false},
    {'id': 2, 'label': 'Other', 'is_active': true, 'requires_note': true},
  ],
  'templates': <Object>[],
  'settings': {'currency': 'UGX', 'overdue_alerts': true},
  'team': [
    {'id': 1, 'name': 'Olga'},
  ],
  'can_manage': canManage,
  'capabilities': {'multiple_pipelines': true, 'follow_ups': true, 'sales_reports': true},
  'follow_up_counts': {'overdue': 1, 'today': 0, 'upcoming': 2, 'mine_open': 1, 'unassigned': 0},
};

Map<String, dynamic> deal({
  int id = 5,
  String title = 'Wedding catering',
  int stageId = 10,
  String stageName = 'New enquiry',
  String status = 'OPEN',
  bool canManage = true,
  String? value = '1500000.00',
}) => {
  'id': id,
  'title': title,
  'status': status,
  'priority': 'MEDIUM',
  'source': '',
  'pipeline': 1,
  'pipeline_name': 'Events',
  'stage': stageId,
  'stage_name': stageName,
  'stage_category': status == 'OPEN' ? 'OPEN' : status,
  'customer': 3,
  'customer_name': 'Grace Test',
  'lead': null,
  'location': null,
  'department': null,
  'assigned_to': 1,
  'assigned_to_name': 'Olga',
  'estimated_value': value,
  'currency': 'UGX',
  'probability': null,
  'effective_probability': 10,
  'expected_close_date': null,
  'closed_at': null,
  'won_value': status == 'WON' ? '1400000.00' : null,
  'lost_reason': status == 'LOST' ? 'Price' : '',
  'lost_note': '',
  'version': 3,
  'created_at': '2026-11-01T10:00:00Z',
  'updated_at': '2026-11-02T10:00:00Z',
  'description': '',
  'contacts': <Object>[],
  'activity': [
    {
      'id': 1,
      'kind': 'CREATED',
      'title': 'Deal created',
      'at': '2026-11-01T10:00:00Z',
      'by': 'Olga',
      'from_stage': '',
      'to_stage': 'New enquiry',
      'detail': <String, dynamic>{},
    },
  ],
  'closed_from_stage': status == 'OPEN' ? '' : 'Qualified',
  'closed_by': '',
  'follow_ups': [followUp(id: 40, title: 'Send menu options')],
  'can_manage': canManage,
};

Map<String, dynamic> followUp({int id = 40, String title = 'Call Henry', bool overdue = false, String status = 'OPEN'}) => {
  'id': id,
  'title': title,
  'description': '',
  'kind': 'CALL',
  'kind_label': 'Call',
  'priority': 'MEDIUM',
  'status': status,
  'source': 'STAFF',
  'due_at': '2030-01-15T10:00:00Z',
  'remind_at': null,
  'overdue': overdue,
  'customer': 3,
  'customer_name': 'Henry',
  'lead': null,
  'deal': 5,
  'deal_title': 'Wedding catering',
  'location': null,
  'department': null,
  'assigned_to': 1,
  'assigned_to_name': 'Olga',
  'completed_at': null,
  'completed_by': '',
  'completion_notes': '',
  'created_at': '2026-11-01T10:00:00Z',
};

Map<String, dynamic> report() => {
  'period': {'start': '2026-11-04', 'end': '2026-12-03'},
  'leads': {'new': 10, 'qualified': 4, 'converted_to_deals': 2, 'lead_to_deal_rate': 20.0},
  'deals': {
    'active': 3,
    'won': 1,
    'lost': 1,
    'win_rate': 50.0,
    'average_sales_cycle_days': 4.5,
    'by_stage': [
      {'stage': 10, 'name': 'New enquiry', 'deals': 3},
    ],
  },
  'values': {
    'estimated_pipeline': [
      {'currency': 'UGX', 'amount': '3000000.00'},
    ],
    'open_deals_without_value': 1,
    'weighted_pipeline': [
      {'currency': 'UGX', 'amount': '300000.00'},
    ],
    'open_deals_without_probability': 0,
    'won_value': [
      {'currency': 'UGX', 'amount': '1400000.00'},
    ],
    'average_won_value': [
      {'currency': 'UGX', 'amount': '1400000.00'},
    ],
    'verified_revenue': {'available': false, 'reason': 'Verified revenue needs a payment or point-of-sale integration.'},
  },
  'lost_reasons': [
    {'reason': 'Price', 'count': 1},
  ],
  'follow_ups': {
    'due_in_period': 4,
    'completed': 3,
    'completion_rate': 75.0,
    'completed_on_time': 2,
    'overdue_now': 1,
    'by_assignee': [
      {'user': 1, 'name': 'Olga', 'open': 2, 'overdue': 1},
    ],
  },
  'by_location': <Object>[],
  'definitions': {'estimated_pipeline': 'Sum of estimated values of open deals, per currency. An estimate.'},
};

/// A fake backend: answers by method + path and records what was sent.
class FakeCrm {
  final List<http.Request> sent = [];
  final bool canManage;
  String dealStatus;
  FakeCrm({this.canManage = true, this.dealStatus = 'OPEN'});

  MockClient client() => MockClient((req) async {
    sent.add(req);
    final path = req.url.path.replaceFirst('/api/receptionist/businesses/7/', '');
    final key = '${req.method} $path';
    if (key == 'GET crm/overview/') return jsonResponse(overview(canManage: canManage), 200);
    if (key == 'GET deals/') {
      return jsonResponse({
        'results': [
          deal(),
          deal(id: 6, title: 'Office party', stageId: 11, stageName: 'Qualified', value: null),
        ],
        'truncated': false,
      }, 200);
    }
    if (key == 'GET deals/5/') return jsonResponse(deal(status: dealStatus, canManage: canManage), 200);
    if (key == 'POST deals/5/move/') return jsonResponse(deal(stageId: 11, stageName: 'Qualified'), 200);
    if (key == 'POST deals/5/lose/') {
      final body = jsonDecode(req.body) as Map;
      if (body['reason'] == 2 && '${body['note']}'.isEmpty) {
        return jsonResponse({
          'error': 'Add a short explanation for "Other".',
          'code': 'note_required',
          'fields': {'note': 'Required.'},
        }, 400);
      }
      dealStatus = 'LOST';
      return jsonResponse(deal(status: 'LOST'), 200);
    }
    if (key == 'POST deals/5/win/') {
      dealStatus = 'WON';
      return jsonResponse(deal(status: 'WON'), 200);
    }
    if (key == 'GET follow-ups/') {
      return jsonResponse({
        'count': 1,
        'page': 1,
        'page_size': 25,
        'results': [followUp(overdue: true)],
        'counts': {'overdue': 1, 'today': 0, 'upcoming': 2, 'mine_open': 1, 'unassigned': 0},
      }, 200);
    }
    if (key == 'POST follow-ups/40/complete/') return jsonResponse(followUp(status: 'DONE'), 200);
    if (key == 'GET crm/alerts/') {
      return jsonResponse({
        'unread': 1,
        'results': [
          {
            'id': 1,
            'kind': 'OVERDUE',
            'title': 'Overdue: Call Henry',
            'body': '',
            'follow_up': 40,
            'created_at': '2026-12-01T09:00:00Z',
            'read': false,
            'devices_delivered': 0,
          },
        ],
      }, 200);
    }
    if (key == 'GET reports/sales/') return jsonResponse(report(), 200);
    return jsonResponse({'error': 'unexpected $key'}, 404);
  });

  Map<String, dynamic> bodyOf(String method, String pathEnd) =>
      jsonDecode(sent.lastWhere((r) => r.method == method && r.url.path.endsWith(pathEnd)).body) as Map<String, dynamic>;
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('money is formatted from the decimal string, never through a double', () {
    expect(formatMoney('1500000.00', 'UGX'), 'UGX 1,500,000');
    expect(formatMoney('1234.50', 'USD'), 'USD 1,234.50');
    // A value a double cannot hold exactly still prints as sent.
    expect(formatMoney('999999999999.99', ''), '999,999,999,999.99');
    expect(formatMoney(null, 'UGX'), '');
  });

  test('the report keeps estimated, weighted and won values apart and has no verified revenue', () {
    final r = SalesReport.fromJson(report());
    expect(moneyList(r.estimatedPipeline), 'UGX 3,000,000');
    expect(moneyList(r.weightedPipeline), 'UGX 300,000');
    expect(moneyList(r.wonValue), 'UGX 1,400,000');
    expect(r.verifiedRevenueAvailable, isFalse);
    expect(r.winRate, 50.0);
    expect(r.lostReasons.single.name, 'Price');
  });

  testWidgets('sales lists deals by stage and switches stage', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const SalesScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('New enquiry (1)'), findsOneWidget);
      expect(find.text('Wedding catering'), findsOneWidget);
      expect(find.text('Office party'), findsNothing);
      expect(find.textContaining('10% likely'), findsOneWidget);
      await tester.tap(find.text('Qualified (1)'));
      await tester.pumpAndSettle();
      expect(find.text('Office party'), findsOneWidget);
      expect(find.textContaining('No value'), findsOneWidget);
    }, fake.client);
    final board = fake.sent.firstWhere((r) => r.url.path.endsWith('/deals/'));
    expect(board.url.queryParameters['view'], 'board');
    expect(board.url.queryParameters['pipeline'], '1');
  });

  testWidgets('a deal moves stage with the stage it was seen at', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const DealDetailScreen(businessId: 7, dealId: 5)));
      await tester.pumpAndSettle();
      expect(find.textContaining('UGX 1,500,000 (estimate)'), findsOneWidget);
      await tester.tap(find.byType(DropdownButtonFormField<int>));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Qualified').last);
      await tester.pumpAndSettle();
      expect(find.text('Stage changed.'), findsOneWidget);
    }, fake.client);
    final body = fake.bodyOf('POST', '/deals/5/move/');
    expect(body['stage'], 11);
    expect(body['from_stage'], 10);
  });

  testWidgets('losing needs a reason, and "Other" needs a note (server decides)', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const DealDetailScreen(businessId: 7, dealId: 5)));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Mark lost'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm lost'));
      await tester.pumpAndSettle();
      expect(find.text('Choose why the deal was lost.'), findsOneWidget);
      expect(fake.sent.where((r) => r.url.path.endsWith('/lose/')), isEmpty);

      await tester.tap(find.text('Why was it lost?'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Other').last);
      await tester.pumpAndSettle();
      expect(find.text('Explain briefly (needed for this reason)'), findsOneWidget);
      await tester.tap(find.text('Confirm lost'));
      await tester.pumpAndSettle();
      expect(find.text('Required.'), findsOneWidget);

      await tester.enterText(find.widgetWithText(TextField, 'Explain briefly (needed for this reason)'), 'Booked elsewhere');
      await tester.tap(find.text('Confirm lost'));
      await tester.pumpAndSettle();
      expect(find.text('Marked as lost.'), findsOneWidget);
      expect(find.textContaining('Lost: Price'), findsOneWidget);
      // A manager may reopen.
      expect(find.text('Reopen'), findsOneWidget);
    }, fake.client);
    expect(fake.bodyOf('POST', '/deals/5/lose/'), {'reason': 2, 'note': 'Booked elsewhere'});
  });

  testWidgets('a won deal says its value is not a verified payment; members cannot reopen', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm(canManage: false, dealStatus: 'WON');
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const DealDetailScreen(businessId: 7, dealId: 5)));
      await tester.pumpAndSettle();
      expect(find.text('Won UGX 1,400,000'), findsOneWidget);
      expect(find.text('Recorded by your team, not a verified payment.'), findsOneWidget);
      expect(find.text('Reopen'), findsNothing);
      expect(find.text('Mark won'), findsNothing);
    }, fake.client);
  });

  testWidgets('follow-ups: overdue queue, complete with notes and the next one', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const FollowUpsScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('Overdue (1)'), findsOneWidget);
      expect(find.text('Upcoming (2)'), findsOneWidget);
      expect(find.textContaining('Overdue — was due'), findsOneWidget);
      expect(find.text('1'), findsOneWidget); // unread alert badge

      await tester.tap(find.byTooltip('Mark done'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened? (optional)'), 'Left a voicemail');
      await tester.tap(find.text('Schedule the next follow-up'));
      await tester.pumpAndSettle();
      // Without a due date the next one is refused locally.
      await tester.tap(find.text('Mark done').last);
      await tester.pumpAndSettle();
      expect(find.text('Choose when the next follow-up is due.'), findsOneWidget);
    }, fake.client);
    expect(fake.sent.where((r) => r.url.path.endsWith('/complete/')), isEmpty);
  });

  testWidgets('completing without a next follow-up sends only the notes', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const FollowUpsScreen(businessId: 7)));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Mark done'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'What happened? (optional)'), 'Left a voicemail');
      await tester.tap(find.text('Mark done').last);
      await tester.pumpAndSettle();
      expect(find.text('Marked as done.'), findsOneWidget);
    }, fake.client);
    expect(fake.bodyOf('POST', '/follow-ups/40/complete/'), {'notes': 'Left a voicemail'});
  });

  testWidgets('alerts screen lists the in-app alerts', (tester) async {
    sized(tester, 400);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const CrmAlertsScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('Overdue: Call Henry'), findsOneWidget);
      expect(find.text('Mark all read'), findsOneWidget);
    }, fake.client);
  });

  testWidgets('report shows verified revenue as not available, at phone width', (tester) async {
    sized(tester, 320);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const SalesReportScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('Estimated pipeline'), findsOneWidget);
      expect(find.text('UGX 3,000,000'), findsOneWidget);
      expect(find.text('Weighted pipeline'), findsOneWidget);
      expect(find.text('Verified revenue'), findsOneWidget);
      expect(find.text('Not available'), findsOneWidget);
      expect(find.text('50%'), findsOneWidget);
    }, fake.client);
    final req = fake.sent.firstWhere((r) => r.url.path.endsWith('/reports/sales/'));
    expect(req.url.queryParameters.keys, containsAll(['start', 'end']));
  });

  testWidgets('sales and deal screens fit a 320px phone', (tester) async {
    sized(tester, 320);
    final fake = FakeCrm();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const SalesScreen(businessId: 7)));
      await tester.pumpAndSettle();
      await tester.pumpWidget(host(const DealDetailScreen(businessId: 7, dealId: 5)));
      await tester.pumpAndSettle();
      await tester.pumpWidget(host(const FollowUpsScreen(businessId: 7)));
      await tester.pumpAndSettle();
    }, fake.client);
    expect(tester.takeException(), isNull);
  });
}
