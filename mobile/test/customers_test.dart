import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/customers_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response jsonResponse(Object body, int status) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Widget host(Widget child) =>
    MaterialApp(theme: buildLeadGeniusTheme(), home: child);

void sized(WidgetTester tester, double width, {double height = 2400}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Map<String, dynamic> summary(int id, String name, {bool verified = false}) => {
  'id': id,
  'name': name,
  'has_name': true,
  'status': 'ACTIVE',
  'email': '$id@example.com',
  'email_verified': verified,
  'phone': '',
  'phone_verified': false,
  'tags': <String>[],
  'source': 'WEBSITE_CHAT',
  'preferred_channel': '',
  'primary_location': null,
  'primary_location_name': '',
  'first_seen_at': '2026-11-01T10:00:00Z',
  'last_seen_at': '2026-11-20T10:00:00Z',
  'leads': 1,
};

Map<String, dynamic> detail({String memoryStatus = 'UNVERIFIED'}) => {
  ...summary(7, 'Ada Lovelace'),
  'contacts': [
    {
      'id': 11,
      'kind': 'EMAIL',
      'value': '7@example.com',
      'verified': false,
      'is_primary': true,
      'source': 'WEBSITE_CHAT',
      'verification_method': '',
      'verified_at': null,
      'verified_by': '',
    },
  ],
  'memories': [
    {
      'id': 21,
      'key': 'seating',
      'fact': 'Prefers a window table',
      'kind': 'INFERRED',
      'source': 'STAFF',
      'status': memoryStatus,
      'confidence': 0.5,
      'is_fact': memoryStatus == 'VERIFIED',
    },
  ],
  'notes': [
    {
      'id': 31,
      'text': 'Allergic to nuts — check with chef',
      'by': 'Sam',
      'at': '2026-11-02T10:00:00Z',
    },
  ],
  'consent': <Map<String, dynamic>>[],
  'may_contact': {'MARKETING': false, 'SERVICE': true},
  'counts': {'conversations': 2, 'leads': 1},
  'duplicates': <Map<String, dynamic>>[],
  'can_manage': false,
};

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('memory labels never present a guess as fact', () {
    final inferred = CustomerMemoryInfo.fromJson({
      'kind': 'INFERRED',
      'status': 'UNVERIFIED',
      'source': 'STAFF',
    });
    final said = CustomerMemoryInfo.fromJson({
      'kind': 'STATED',
      'status': 'UNVERIFIED',
      'source': 'CONVERSATION',
    });
    final confirmed = CustomerMemoryInfo.fromJson({
      'kind': 'INFERRED',
      'status': 'VERIFIED',
      'is_fact': true,
    });
    expect(inferred.label, 'Inferred');
    expect(inferred.isFact, isFalse);
    expect(said.label, 'Said in chat');
    expect(confirmed.label, 'Confirmed');
    expect(confirmed.isFact, isTrue);
  });

  test('a customer page knows whether more results exist', () {
    final page = CustomerPage.fromJson({
      'count': 30,
      'page': 1,
      'page_size': 25,
      'results': [summary(1, 'A')],
    });
    expect(page.hasMore, isTrue);
    expect(
      CustomerPage.fromJson({
        'count': 1,
        'page': 1,
        'page_size': 25,
        'results': [],
      }).hasMore,
      isFalse,
    );
  });

  testWidgets('directory lists customers, searches and loads more', (
    tester,
  ) async {
    sized(tester, 400);
    final urls = <Uri>[];
    await http.runWithClient(
      () async {
        await tester.pumpWidget(host(const CustomersScreen(businessId: 5)));
        await tester.pumpAndSettle();
        expect(find.text('Ada Lovelace'), findsOneWidget);
        expect(find.byIcon(Icons.verified_rounded), findsOneWidget);
        await tester.tap(find.text('Load more'));
        await tester.pumpAndSettle();
        expect(find.text('Grace Hopper'), findsOneWidget);
        expect(find.text('Load more'), findsNothing);
        await tester.enterText(find.byType(TextField), 'ada smith');
        await tester.testTextInput.receiveAction(TextInputAction.search);
        await tester.pumpAndSettle();
      },
      () => MockClient((req) async {
        urls.add(req.url);
        final page = req.url.queryParameters['page'] == '2' ? 2 : 1;
        return jsonResponse({
          'count': 2,
          'page': page,
          'page_size': 1,
          'results': [
            page == 1
                ? summary(7, 'Ada Lovelace', verified: true)
                : summary(8, 'Grace Hopper'),
          ],
        }, 200);
      }),
    );
    expect(urls.first.path, '/api/receptionist/businesses/5/customers/');
    expect(urls[1].queryParameters['page'], '2');
    expect(urls.last.queryParameters['q'], 'ada smith');
  });

  testWidgets(
    'profile separates inferred memory, verifies with a method and hides desk-only tools',
    (tester) async {
      sized(tester, 400);
      final sent = <http.Request>[];
      var memoryStatus = 'UNVERIFIED';
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            host(const CustomerDetailScreen(businessId: 5, customerId: 7)),
          );
          await tester.pumpAndSettle();
          expect(find.byKey(const Key('customer-hero')), findsOneWidget);
          expect(find.text('AL'), findsOneWidget); // initials
          expect(find.text('Email'), findsOneWidget); // quick action for the email on file
          expect(find.text('Inferred'), findsOneWidget);
          expect(find.textContaining('Allergic to nuts'), findsOneWidget);
          expect(find.text('Marketing'), findsOneWidget);
          expect(find.text('Not given'), findsOneWidget);
          // Add forms stay closed until their + is tapped.
          expect(find.text('What you know'), findsNothing);
          // A member (can_manage false) gets no merge/export/erase pointer.
          expect(
            find.textContaining('erasing it are on the website'),
            findsNothing,
          );

          await tester.tap(find.text('Verify'));
          await tester.pumpAndSettle();
          await tester.enterText(
            find.widgetWithText(TextField, 'How you checked it (e.g. called them)'),
            'Called the customer',
          );
          await tester.tap(find.text('Mark verified'));
          await tester.pumpAndSettle();

          await tester.tap(find.byTooltip('Confirm'));
          await tester.pumpAndSettle();
          expect(find.text('Confirmed'), findsWidgets);
        },
        () => MockClient((req) async {
          if (req.method != 'GET') {
            sent.add(req);
            if (req.url.path.contains('/memories/21/')) {
              memoryStatus = jsonDecode(req.body)['status'];
            }
            return jsonResponse({'ok': true}, 200);
          }
          if (req.url.path.endsWith('/timeline/')) {
            return jsonResponse({
              'items': [
                {
                  'type': 'lead',
                  'title': 'Lead captured: dinner',
                  'status': 'NEW',
                  'at': '2026-11-01T10:00:00Z',
                },
              ],
            }, 200);
          }
          return jsonResponse(detail(memoryStatus: memoryStatus), 200);
        }),
      );
      expect(sent.first.method, 'PATCH');
      expect(
        sent.first.url.path,
        '/api/receptionist/businesses/5/customers/7/contacts/11/',
      );
      expect(jsonDecode(sent.first.body), {
        'verified': true,
        'method': 'Called the customer',
      });
      expect(jsonDecode(sent[1].body), {'status': 'VERIFIED'});
    },
  );

  testWidgets('the + on a panel opens its form; adding a phone posts it', (tester) async {
    sized(tester, 400);
    final sent = <http.Request>[];
    await http.runWithClient(
      () async {
        await tester.pumpWidget(host(const CustomerDetailScreen(businessId: 5, customerId: 7)));
        await tester.pumpAndSettle();
        expect(find.text('Phone number'), findsNothing);
        await tester.tap(find.byTooltip('Add email or phone'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Phone'));
        await tester.pumpAndSettle();
        await tester.enterText(find.widgetWithText(TextField, 'Phone number'), '0701 222 333');
        await tester.tap(find.widgetWithText(FilledButton, 'Add').first);
        await tester.pumpAndSettle();
        expect(find.text('Phone number'), findsNothing); // closes after adding
        expect(find.text('Contact added (not verified).'), findsOneWidget);
      },
      () => MockClient((req) async {
        if (req.method != 'GET') {
          sent.add(req);
          return jsonResponse({'ok': true}, 201);
        }
        if (req.url.path.endsWith('/timeline/')) return jsonResponse({'items': []}, 200);
        return jsonResponse(detail(), 200);
      }),
    );
    expect(sent.single.url.path, '/api/receptionist/businesses/5/customers/7/contacts/');
    expect(jsonDecode(sent.single.body), {'kind': 'PHONE', 'value': '0701 222 333'});
  });

  testWidgets('a server refusal is shown, not hidden', (tester) async {
    sized(tester, 400);
    await http.runWithClient(
      () async {
        await tester.pumpWidget(host(const CustomersScreen(businessId: 5)));
        await tester.pumpAndSettle();
      },
      () => MockClient(
        (req) async => jsonResponse({
          'error': 'Customer management: Your plan does not include this.',
          'code': 'capability_unavailable',
        }, 403),
      ),
    );
    expect(
      find.textContaining('Your plan does not include this.'),
      findsOneWidget,
    );
  });

  for (final width in [320.0, 390.0]) {
    testWidgets('customer screens fit a ${width.toInt()}px phone', (
      tester,
    ) async {
      sized(tester, width);
      await http.runWithClient(
        () async {
          await tester.pumpWidget(
            host(const CustomerDetailScreen(businessId: 5, customerId: 7)),
          );
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(host(const CustomersScreen(businessId: 5)));
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        },
        () => MockClient((req) async {
          if (req.url.path.endsWith('/timeline/')) {
            return jsonResponse({'items': []}, 200);
          }
          if (req.url.path.endsWith('/customers/')) {
            return jsonResponse({
              'count': 1,
              'page': 1,
              'page_size': 25,
              'results': [summary(7, 'Ada Lovelace')],
            }, 200);
          }
          return jsonResponse(detail(), 200);
        }),
      );
    });
  }
}
