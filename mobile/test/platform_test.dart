import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/platform_screens.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, dynamic> cap(
  String id,
  String name, {
  bool entitled = true,
  String status = 'available',
  String reason = '',
  Map<String, dynamic>? upgrade,
}) => {
  'id': id,
  'name': name,
  'description': '$name description',
  'category': 'x',
  'status': status,
  'note': '',
  'industries': <String>[],
  'depends_on': <String>[],
  'capability': id,
  'entitled': entitled,
  'reason': reason,
  'message': entitled ? '' : 'Your plan does not include this.',
  'upgrade': upgrade,
  'active': entitled,
  'can_switch_off': false,
};

Map<String, dynamic> workspaceJson({List<String>? items}) => {
  'business': {
    'id': 5,
    'name': 'Bistro',
    'industry': 'restaurant',
    'status': 'LIVE',
  },
  'role': 'OWNER',
  'can_manage': true,
  'plan': {'id': 'growth', 'label': 'Growth'},
  'scope': {'restricted': false, 'location_ids': null, 'department_ids': null},
  'capabilities': [
    cap('inbox', 'Inbox'),
    cap(
      'restaurant_reservations',
      'Reservation requests',
      status: 'request_only',
    ),
    cap(
      'department_management',
      'Departments',
      entitled: false,
      reason: 'not_in_plan',
      upgrade: {
        'plans': ['scale', 'enterprise'],
        'message': 'Included in the Scale and Enterprise plans.',
      },
    ),
    cap(
      'restaurant_orders',
      'Online orders',
      entitled: false,
      status: 'planned',
      reason: 'not_available_yet',
    ),
  ],
  'navigation': {
    'sections': [
      {
        'id': 'operations',
        'label': 'Operations',
        'items': [
          {
            'id': 'requests',
            'section': 'operations',
            'label': 'Reservations',
            'status': 'request_only',
            'note': '',
          },
        ],
      },
    ],
    'items': items ?? ['overview', 'inbox', 'requests', 'plan'],
    'coming_later': [
      {'id': 'orders', 'name': 'Orders', 'note': ''},
    ],
  },
  'dashboard_widgets': ['reservation_requests'],
  'onboarding': {'steps': [], 'done': 2, 'total': 5, 'completed': false},
  'locations': [
    {
      'id': 1,
      'name': 'Kampala Road',
      'kind': 'BRANCH',
      'city': 'Kampala',
      'status': 'ACTIVE',
      'is_primary': true,
    },
    {
      'id': 2,
      'name': 'Entebbe',
      'kind': 'BRANCH',
      'city': 'Entebbe',
      'status': 'ACTIVE',
      'is_primary': false,
    },
  ],
  'departments': [],
  'limits': {
    'locations': {'used': 2, 'max': 2, 'billed': true},
  },
};

Map<String, dynamic> requestJson(String status) => {
  'id': 9,
  'kind': 'reservation',
  'name': 'Grace',
  'phone': '0700',
  'email': '',
  'date': '2030-01-04',
  'time': '19:00',
  'party_size': 4,
  'requested_for': '',
  'special_requests': 'Window seat',
  'occasion': '',
  'status': status,
  'confirmed': status == 'CONFIRMED',
  'decided_by': status == 'REQUESTED' ? null : 'Olive',
};

Map<String, dynamic> onboardingJson({String teamSize = ''}) => {
  'steps': [],
  'done': teamSize.isEmpty ? 1 : 2,
  'total': 5,
  'completed': teamSize.isNotEmpty,
  'can_manage': true,
  'answers': {if (teamSize.isNotEmpty) 'team_size': teamSize},
  'team_sizes': [
    {'id': 'just_me', 'label': 'Just me'},
    {'id': '2_5', 'label': '2–5 people'},
  ],
  'operations': [
    {
      'id': 'answer_questions',
      'label': 'Answer customer questions',
      'help': 'h',
      'capabilities': [],
      'recommended': true,
      'available': true,
      'unavailable_reason': '',
      'selected': true,
    },
    {
      'id': 'reservations',
      'label': 'Take table requests',
      'help': 'h',
      'capabilities': [],
      'recommended': true,
      'available': true,
      'unavailable_reason': '',
      'selected': false,
    },
    {
      'id': 'sales',
      'label': 'Help customers who want to buy',
      'help': 'h',
      'capabilities': [],
      'recommended': false,
      'available': false,
      'unavailable_reason': 'Your plan does not include this.',
      'selected': false,
    },
  ],
  'primary_location': null,
};

void sized(WidgetTester tester, double width, {double height = 2400}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

/// Django answers in UTF-8; http.Response(String) would assume Latin-1.
http.Response jsonResponse(Object body, int status) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Widget host(Widget child) =>
    MaterialApp(theme: buildLeadGeniusTheme(), home: child);

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test(
    'workspace model reads navigation, plan and capabilities from the server',
    () {
      final ws = Workspace.fromJson(workspaceJson());
      expect(ws.shows('requests'), isTrue);
      expect(ws.shows('departments'), isFalse);
      expect(ws.label('requests', 'Requests'), 'Reservations');
      expect(ws.planLabel, 'Growth');
      expect(ws.locked.map((c) => c.id), ['department_management']);
      expect(ws.locked.single.upgradeMessage, contains('Scale'));
      expect(
        ws.included.map((c) => c.id),
        isNot(contains('restaurant_orders')),
      );
      expect(ws.billedLocationsUsed, 2);
    },
  );

  test(
    'the standard entitlement refusal becomes a readable exception with the upgrade path',
    () {
      final e = CapabilityUnavailable.fromBody({
        'error': 'Departments: Your plan does not include this.',
        'code': 'capability_unavailable',
        'capability': 'department_management',
        'reason': 'not_in_plan',
        'upgrade': {
          'plans': ['scale'],
          'message': 'Included in the Scale plan.',
        },
      })!;
      expect(e.capability, 'department_management');
      expect(e.message, contains('Included in the Scale plan.'));
      expect(CapabilityUnavailable.fromBody({'error': 'x'}), isNull);
    },
  );

  test(
    'a location status change carries the billing note, and none otherwise',
    () {
      final changed = LocationInfo.fromJson({
        'id': 3,
        'name': 'East',
        'status': 'INACTIVE',
        'billing': {
          'billed_locations': 3,
          'active_locations': 2,
          'note': 'Your plan still covers 3 locations and 2 are in use.',
        },
      });
      expect(changed.active, isFalse);
      expect(changed.billingNote, contains('still covers 3 locations'));
      expect(
        LocationInfo.fromJson({'id': 3, 'status': 'ACTIVE'}).billingNote,
        isEmpty,
      );
    },
  );

  testWidgets('a 403 from the server is shown with its upgrade message', (
    tester,
  ) async {
    sized(tester, 800);
    await http.runWithClient(
      () async {
        await tester.pumpWidget(
          host(const DepartmentsScreen(businessId: 5, businessName: 'Bistro')),
        );
        await tester.pumpAndSettle();
      },
      () => MockClient(
        (req) async => jsonResponse(({
          'error': 'Departments: Your plan does not include this.',
          'code': 'capability_unavailable',
          'capability': 'department_management',
          'reason': 'not_in_plan',
          'upgrade': {
            'plans': ['scale'],
            'message': 'Included in the Scale plan.',
          },
        }), 403),
      ),
    );
    expect(find.textContaining('Included in the Scale plan.'), findsOneWidget);
  });

  testWidgets(
    'requests are shown as unconfirmed and the team can mark one confirmed',
    (tester) async {
      sized(tester, 800);
      final sent = <http.Request>[];
      var status = 'REQUESTED';
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            host(
              RequestsScreen(
                businessId: 5,
                title: 'Reservations',
                locations: Workspace.fromJson(workspaceJson()).locations,
              ),
            ),
          );
          await tester.pumpAndSettle();
          expect(find.text('Not confirmed yet'), findsOneWidget);
          expect(find.textContaining('4 guests'), findsOneWidget);
          expect(find.text('All locations'), findsOneWidget);
          expect(
            find.textContaining('LeadGenius does not message them'),
            findsOneWidget,
          );
          await tester.tap(find.text('I’ve confirmed it'));
          await tester.pumpAndSettle();
        },
        () => MockClient((req) async {
          sent.add(req);
          if (req.method == 'PATCH') {
            status = (jsonDecode(req.body) as Map)['status'] as String;
            return jsonResponse((requestJson(status)), 200);
          }
          return jsonResponse(({
            'kind': 'reservation',
            'note': 'Nothing is confirmed until your team confirms it.',
            'requests': [requestJson(status)],
          }), 200);
        }),
      );
      final patch = sent.firstWhere((r) => r.method == 'PATCH');
      expect(patch.url.path, '/api/receptionist/businesses/5/requests/9/');
      expect(jsonDecode(patch.body), {'status': 'CONFIRMED'});
      expect(find.text('Confirmed by your team'), findsOneWidget);
      expect(
        find.textContaining('Remember to tell the customer'),
        findsOneWidget,
      );
    },
  );

  testWidgets('plan screen lists included, locked and coming-later features', (
    tester,
  ) async {
    sized(tester, 800);
    await tester.pumpWidget(
      host(PlanScreen(workspace: Workspace.fromJson(workspaceJson()))),
    );
    await tester.pumpAndSettle();
    expect(find.text('Inbox'), findsOneWidget);
    expect(find.text('Departments'), findsOneWidget);
    expect(
      find.textContaining('Included in the Scale and Enterprise plans.'),
      findsOneWidget,
    );
    expect(find.textContaining('Coming later'), findsOneWidget);
  });

  testWidgets(
    'onboarding sends answers; features outside the plan cannot be ticked',
    (tester) async {
      sized(tester, 800);
      final sent = <http.Request>[];
      await http.runWithClient(
        () async {
          await tester.pumpWidget(host(const OnboardingScreen(businessId: 5)));
          await tester.pumpAndSettle();
          final sales = tester.widget<CheckboxListTile>(
            find.widgetWithText(
              CheckboxListTile,
              'Help customers who want to buy',
            ),
          );
          expect(sales.onChanged, isNull);
          await tester.tap(find.text('Take table requests'));
          await tester.pumpAndSettle();
          await tester.tap(find.text('Save answers'));
          await tester.pumpAndSettle();
        },
        () => MockClient((req) async {
          sent.add(req);
          return jsonResponse(
            (onboardingJson(teamSize: req.method == 'PUT' ? '2_5' : '')),
            200,
          );
        }),
      );
      final put = sent.firstWhere((r) => r.method == 'PUT');
      final body = jsonDecode(put.body) as Map;
      expect(
        body['operations'],
        unorderedEquals(['answer_questions', 'reservations']),
      );
      expect(body['completed'], isTrue);
      expect(
        find.textContaining('We switched on what you chose'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'adding a location past the billed count asks for price confirmation',
    (tester) async {
      sized(tester, 800);
      final posts = <Map>[];
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            host(const LocationsScreen(businessId: 5, businessName: 'Bistro')),
          );
          await tester.pumpAndSettle();
          await tester.enterText(
            find.widgetWithText(TextField, 'Name'),
            'Jinja',
          );
          await tester.enterText(
            find.widgetWithText(TextField, 'Town or city'),
            'Jinja',
          );
          await tester.tap(find.text('Add location'));
          await tester.pumpAndSettle();
          expect(
            find.textContaining('3 locations on the Growth plan'),
            findsOneWidget,
          );
          await tester.tap(find.text('Confirm'));
          await tester.pumpAndSettle();
        },
        () => MockClient((req) async {
          if (req.method == 'POST') {
            final body = jsonDecode(req.body) as Map;
            posts.add(body);
            if (body['confirm_price_change'] != true) {
              return jsonResponse(({
                'price_change_required': true,
                'tier_label': 'Growth',
                'location_count': 3,
                'price_display': '\$129/mo',
              }), 409);
            }
            return jsonResponse(({
              'id': 3,
              'name': 'Jinja',
              'status': 'ACTIVE',
              'is_primary': false,
            }), 201);
          }
          return jsonResponse(({
            'locations': [],
            'can_manage': true,
            'multiple_locations': {'entitled': true},
            'kinds': [],
          }), 200);
        }),
      );
      expect(posts.length, 2);
      expect(posts.last['confirm_price_change'], isTrue);
      expect(find.textContaining('Location added'), findsOneWidget);
    },
  );

  for (final width in [320.0, 390.0]) {
    testWidgets('platform screens fit a ${width.toInt()}px phone', (
      tester,
    ) async {
      sized(tester, width, height: 1600);
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            host(
              RequestsScreen(
                businessId: 5,
                title: 'Reservations',
                locations: Workspace.fromJson(workspaceJson()).locations,
              ),
            ),
          );
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(
            host(PlanScreen(workspace: Workspace.fromJson(workspaceJson()))),
          );
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(host(const OnboardingScreen(businessId: 5)));
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(
            host(
              Scaffold(
                body: SingleChildScrollView(
                  child: WorkspaceWidgets(
                    widgets: [
                      DashboardWidgetData.fromJson({
                        'id': 'reservation_requests',
                        'title': 'Table requests to confirm',
                        'value': 3,
                        'detail':
                            'Upcoming requests nobody has confirmed with the customer yet.',
                        'link': 'requests',
                        'items': [
                          {
                            'label':
                                'A very long customer name that keeps going and going',
                            'sub': '2030-01-04 19:00 · 4 guests',
                          },
                        ],
                      }),
                    ],
                  ),
                ),
              ),
            ),
          );
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        },
        () => MockClient((req) async {
          if (req.url.path.endsWith('/onboarding/')) {
            return jsonResponse((onboardingJson()), 200);
          }
          return jsonResponse(({
            'kind': 'reservation',
            'note': 'Requests only.',
            'requests': [requestJson('REQUESTED')],
          }), 200);
        }),
      );
    });
  }
}
