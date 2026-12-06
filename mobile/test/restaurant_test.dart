// Phase 6 restaurant operations on mobile: customer booking/ordering and the
// workspace orders/kitchen screens. The backend decides every rule; these
// tests check the screens show its answers and send only the user's choices.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/customer/restaurant_customer.dart';
import 'package:leadgenius_mobile/screens/restaurant_screens.dart';
import 'package:leadgenius_mobile/services/customer_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json; charset=utf-8'});

final expires = DateTime.now().add(const Duration(days: 30)).toUtc().toIso8601String();

void sized(WidgetTester tester, double width, {double height = 2400}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> settle(WidgetTester tester) async {
  await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

final info = {
  'currency': 'UGX',
  'reservations': {
    'enabled': true,
    'max_party_size': 8,
    'max_advance_days': 60,
    'confirmation': 'AUTO',
    'policy': 'Tables are held for 15 minutes.',
    'cancellation_policy': 'Cancel up to 2 hours before.',
    'cancellation_cutoff_minutes': 120,
  },
  'waitlist': {'enabled': true},
  'orders': {'enabled': true, 'types': ['TAKEAWAY'], 'payment': 'Pay at the restaurant.', 'ready_in_minutes': 20},
  'areas': [],
  'today': '2027-01-10',
  'location': {'id': 1, 'name': 'Kololo'},
};

final menuBody = {
  'currency': 'UGX',
  'allergen_notice': 'Allergen information is as stated by the restaurant.',
  'menus': [
    {
      'id': 1,
      'name': 'All day',
      'description': '',
      'service_periods': [],
      'categories': [
        {
          'id': 1,
          'name': 'Mains',
          'items': [
            {
              'id': 5,
              'name': 'Burger',
              'description': '',
              'price': '25000',
              'dietary': [],
              'allergens': {'known': true, 'contains': ['gluten'], 'text': 'Contains: gluten'},
              'available': true,
              'availability': 'Available',
              'images': [],
              'modifier_groups': [
                {
                  'id': 9,
                  'name': 'Size',
                  'min_select': 1,
                  'max_select': 1,
                  'required': true,
                  'options': [
                    {'id': 91, 'name': 'Regular', 'price_delta': '0', 'available': true},
                    {'id': 92, 'name': 'Double', 'price_delta': '8000', 'available': true},
                  ],
                },
              ],
            },
            {
              'id': 6,
              'name': 'Salad',
              'description': '',
              'price': '18000',
              'dietary': [],
              'allergens': {'known': false, 'contains': [], 'text': 'Allergens not stated. Please check with the restaurant before ordering.'},
              'available': false,
              'availability': 'Sold out',
              'images': [],
              'modifier_groups': [],
            },
          ],
        },
      ],
    },
  ],
};

Map<String, dynamic> reservation(String status) => {
  'reference': 'TBL12345',
  'status': status,
  'status_label': status == 'CONFIRMED' ? 'Confirmed' : 'Cancelled',
  'confirmed': status == 'CONFIRMED',
  'date': '2027-01-10',
  'time': '19:00',
  'party_size': 2,
  'name': 'Grace',
  'can_cancel': status == 'CONFIRMED',
  'can_change': status == 'CONFIRMED',
  'cancellation_policy': 'Cancel up to 2 hours before.',
  'history': [],
};

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('money is shown as the server sent it, with thousands separators', () {
    expect(money('25000', 'UGX'), 'UGX 25,000');
    expect(money('1234567.50', 'USD'), 'USD 1,234,567.50');
    expect(money('12.00', 'USD'), 'USD 12');
    expect(money('', 'UGX'), '');
  });

  test('booking keeps the access token, never sends the account token, and carries alternatives on refusal', () async {
    final seen = <http.Request>[];
    var full = false;
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        seen.add(req);
        final p = req.url.path;
        if (p.endsWith('/reservations/')) {
          if (full) {
            return json({
              'error': 'No table is free for that party at that time. Free times that day: 20:00.',
              'code': 'no_table',
              'alternatives': [
                {'time': '20:00', 'start': '2027-01-10T17:00:00Z'},
              ],
            }, 409);
          }
          return json({
            'reservation': reservation('CONFIRMED'),
            'created': true,
            'message': 'Your table is confirmed.',
            'access': {'token': 'res-token', 'scope': 'REQUEST', 'expires_at': expires},
          }, 201);
        }
        if (p.endsWith('/portal/')) {
          return json({
            'scope': 'REQUEST',
            'requests': [],
            'conversations': [],
            'updates': [],
            'customer': null,
            'reservations': [reservation('CONFIRMED')],
            'orders': [],
            'waitlist': [],
          });
        }
        return json({'error': 'no'}, 404);
      }),
    );
    final body = await api.reserve('bistro', {'date': '2027-01-10', 'time': '19:00', 'party_size': 2});
    expect(body['created'], isTrue);
    expect((await api.store.tokens('bistro')).single.token, 'res-token');
    final portal = await api.portal('bistro');
    expect((portal!['reservations'] as List).single['_token'], 'res-token');
    full = true;
    try {
      await api.reserve('bistro', {'date': '2027-01-10', 'time': '19:00', 'party_size': 2});
      fail('expected a refusal');
    } on CustomerApiException catch (e) {
      expect(e.code, 'no_table');
      expect((e.data['alternatives'] as List).single['time'], '20:00');
    }
    for (final r in seen) {
      expect(r.headers.containsKey('Authorization'), isFalse);
    }
  });

  testWidgets('booking offers only the times the server returns and shows its answer', (tester) async {
    sized(tester, 390);
    Map<String, dynamic>? sent;
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        final p = req.url.path;
        if (p.endsWith('/availability/')) {
          expect(req.url.queryParameters['party_size'], '2');
          return json({
            'date': '2027-01-10',
            'party_size': 2,
            'times': [
              {'time': '19:00', 'start': '2027-01-10T16:00:00Z', 'end': '2027-01-10T17:30:00Z', 'period': 'Dinner'},
              {'time': '19:15', 'start': '2027-01-10T16:15:00Z', 'end': '2027-01-10T17:45:00Z', 'period': 'Dinner'},
            ],
          });
        }
        if (p.endsWith('/reservations/')) {
          sent = jsonDecode(req.body) as Map<String, dynamic>;
          return json({
            'reservation': reservation('CONFIRMED'),
            'created': true,
            'message': 'Your table is confirmed.',
            'access': {'token': 'res-token', 'scope': 'REQUEST', 'expires_at': expires},
          }, 201);
        }
        return json({'error': 'no'}, 404);
      }),
    );
    await tester.pumpWidget(MaterialApp(home: ReserveScreen(slug: 'bistro', api: api, info: info)));
    await settle(tester);
    expect(find.text('19:00'), findsOneWidget);
    expect(find.text('19:15'), findsOneWidget);
    expect(find.text('Tables are held for 15 minutes.'), findsOneWidget);
    final book = find.byKey(const Key('rs-book'));
    expect(tester.widget<FilledButton>(book).onPressed, isNull, reason: 'no time chosen yet');
    await tester.tap(find.byKey(const Key('rs-time-19:15')));
    await tester.enterText(find.byKey(const Key('rs-name')), 'Grace');
    await tester.enterText(find.byKey(const Key('rs-phone')), '+256700000001');
    await tester.pump();
    await tester.tap(book);
    await settle(tester);
    expect(sent!['time'], '19:15');
    expect(sent!['party_size'], 2);
    expect(sent!['idempotency_key'], isNotEmpty);
    expect(sent!.containsKey('tables'), isFalse);
    expect(find.text('Your table is booked'), findsOneWidget);
    expect(find.text('Confirmed'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('when no table is free the server alternatives and the waitlist are offered', (tester) async {
    sized(tester, 390);
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        final p = req.url.path;
        if (p.endsWith('/availability/')) {
          return json({
            'date': '2027-01-10',
            'party_size': 2,
            'times': [
              {'time': '19:00', 'start': '2027-01-10T16:00:00Z', 'end': '2027-01-10T17:30:00Z', 'period': 'Dinner'},
            ],
          });
        }
        if (p.endsWith('/reservations/')) {
          return json({
            'error': 'No table is free for that party at that time. Free times that day: 20:30.',
            'code': 'no_table',
            'alternatives': [
              {'time': '20:30', 'start': '2027-01-10T17:30:00Z'},
            ],
          }, 409);
        }
        if (p.endsWith('/waitlist/')) {
          return json({
            'waitlist': {'id': 3, 'status': 'WAITING', 'ahead': 1, 'note': 'Being on the waitlist is not a reservation.'},
          }, 201);
        }
        return json({'error': 'no'}, 404);
      }),
    );
    await tester.pumpWidget(MaterialApp(home: ReserveScreen(slug: 'bistro', api: api, info: info)));
    await settle(tester);
    await tester.tap(find.byKey(const Key('rs-time-19:00')));
    await tester.enterText(find.byKey(const Key('rs-name')), 'Grace');
    await tester.pump();
    await tester.tap(find.byKey(const Key('rs-book')));
    await settle(tester);
    expect(find.textContaining('No table is free'), findsOneWidget);
    expect(find.text('20:30'), findsOneWidget);
    expect(find.text('Your table is booked'), findsNothing);
    await tester.tap(find.byKey(const Key('rs-waitlist')));
    await settle(tester);
    expect(find.textContaining('You are on the waitlist (1 ahead of you)'), findsOneWidget);
    expect(find.textContaining('not a reservation'), findsWidgets);
  });

  testWidgets('ordering shows the total the server calculated, not one worked out on the phone', (tester) async {
    sized(tester, 390, height: 3200);
    final quotes = <Map<String, dynamic>>[];
    Map<String, dynamic>? placed;
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        final p = req.url.path;
        if (p.endsWith('/orders/quote/')) {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          quotes.add(body);
          if ((body['lines'] as List).first['options'].isEmpty) {
            return json({'error': 'Burger: choose at least 1 for "Size".', 'code': 'options_required'}, 400);
          }
          // Deliberately not 25000 + 8000: the screen must show the server's figure.
          return json({
            'currency': 'UGX',
            'order_type': 'TAKEAWAY',
            'lines': [],
            'subtotal': '33000',
            'discount_total': '0',
            'service_charge': '3300',
            'tax_total': '0',
            'total': '36300',
            'pricing': {},
          });
        }
        if (p.endsWith('/orders/')) {
          placed = jsonDecode(req.body) as Map<String, dynamic>;
          return json({
            'order': {
              'reference': 'ORD12345',
              'status': 'SUBMITTED',
              'status_label': 'Submitted',
              'payment_status': 'UNPAID',
              'payment_label': 'Unpaid',
              'currency': 'UGX',
              'total': '36300',
              'lines': [],
            },
            'created': true,
            'message': 'Your order was sent to the restaurant. It is not accepted until they accept it. Pay at the restaurant.',
            'access': {'token': 'ord-token', 'scope': 'REQUEST', 'expires_at': expires},
          }, 201);
        }
        return json({'error': 'no'}, 404);
      }),
    );
    await tester.pumpWidget(MaterialApp(home: OrderScreen(slug: 'bistro', api: api, info: info, menu: menuBody)));
    await settle(tester);
    expect(find.text('Contains: gluten'), findsOneWidget);
    expect(find.textContaining('Allergens not stated'), findsOneWidget);
    expect(find.text('Sold out'), findsOneWidget);
    expect(find.byKey(const Key('rs-add-6')), findsNothing, reason: 'a sold-out dish cannot be added');
    // Add without choosing a size: the server refuses, the phone does not decide.
    await tester.tap(find.byKey(const Key('rs-add-5')));
    await settle(tester);
    await tester.tap(find.byKey(const Key('rs-add-confirm')));
    await settle(tester);
    expect(find.textContaining('choose at least 1 for "Size"'), findsOneWidget);
    await tester.tap(find.byTooltip('Remove'));
    await settle(tester);
    await tester.tap(find.byKey(const Key('rs-add-5')));
    await settle(tester);
    await tester.tap(find.byKey(const Key('rs-opt-92')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('rs-add-confirm')));
    await settle(tester);
    expect(quotes.last['lines'], [
      {'item': 5, 'quantity': 1, 'options': [92]},
    ]);
    expect(find.text('Total: UGX 36,300'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('rs-order-name')), 'Grace');
    await tester.enterText(find.byKey(const Key('rs-order-phone')), '+256700000001');
    await tester.tap(find.byKey(const Key('rs-place')));
    await settle(tester);
    expect(placed!.containsKey('total'), isFalse);
    expect(placed!.containsKey('discount'), isFalse);
    expect(placed!['idempotency_key'], isNotEmpty);
    expect(find.text('Submitted · Unpaid'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a kitchen-only role sees just the kitchen, and bumping a line posts to the server', (tester) async {
    sized(tester, 400);
    final posted = <String, Object?>{};
    final client = MockClient((req) async {
      final p = req.url.path;
      if (p.endsWith('/restaurant/me/')) {
        return json({
          'duties': ['kitchen'],
          'capabilities': {'restaurant_orders': true},
        });
      }
      if (p.endsWith('/restaurant/kitchen/')) {
        if (req.url.queryParameters['version'] == 'v1') return json({'unchanged': true, 'version': 'v1'});
        return json({
          'version': 'v1',
          'stations': [],
          'orders': [
            {
              'id': 4,
              'number': '12',
              'type_label': 'Dine-in',
              'status': 'ACCEPTED',
              'tables': ['5'],
              'notes': '',
              'minutes': 25,
              'late': true,
              'lines': [
                {
                  'id': 40,
                  'name': 'Burger',
                  'quantity': 2,
                  'modifiers': [
                    {'name': 'Double'},
                  ],
                  'note': 'No onions',
                  'kitchen_status': 'PENDING',
                  'kitchen_label': 'Pending',
                  'allowed': ['PREPARING', 'READY', 'CANCELLED'],
                },
              ],
            },
          ],
        });
      }
      if (p.endsWith('/restaurant/kitchen/lines/40/')) {
        posted.addAll(jsonDecode(req.body) as Map<String, dynamic>);
        return json({'id': 40, 'kitchen_status': 'PREPARING'});
      }
      return json({'error': 'unexpected ${req.method} $p'}, 500);
    });
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(theme: buildLeadGeniusTheme(), home: const OrdersKitchenScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('Kitchen'), findsOneWidget);
      expect(find.text('Orders'), findsNothing);
      expect(find.text('2 × Burger'), findsOneWidget);
      expect(find.text('No onions'), findsOneWidget);
      expect(find.text('25 min'), findsOneWidget);
      expect(find.byKey(const Key('rs-line-40-CANCELLED')), findsNothing);
      await tester.tap(find.byKey(const Key('rs-line-40-PREPARING')));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox());
    }, () => client);
    expect(posted['status'], 'PREPARING');
  });

  testWidgets('an order shows only the server-allowed steps, and payment recording needs the payments duty', (tester) async {
    sized(tester, 400);
    final client = MockClient((req) async {
      final p = req.url.path;
      if (p.endsWith('/restaurant/orders/4/')) {
        return json({
          'id': 4,
          'number': '12',
          'reference': 'ORD12345',
          'type_label': 'Takeaway',
          'status': 'SUBMITTED',
          'status_label': 'Submitted',
          'payment_status': 'UNPAID',
          'payment_label': 'Unpaid',
          'currency': 'UGX',
          'subtotal': '33000',
          'discount_total': '0',
          'service_charge': '0',
          'tax_total': '0',
          'total': '33000',
          'amount_paid': '0',
          'name': 'Grace',
          'notes': '',
          'allowed': ['ACCEPTED', 'REJECTED'],
          'lines': [
            {'id': 1, 'name': 'Burger', 'quantity': 1, 'modifiers': [], 'kitchen_label': 'Pending', 'line_total': '33000'},
          ],
          'payments': [],
        });
      }
      return json({'error': 'unexpected ${req.method} $p'}, 500);
    });
    await http.runWithClient(() async {
      await tester.pumpWidget(
        MaterialApp(theme: buildLeadGeniusTheme(), home: const OrderDetailScreen(businessId: 7, orderId: 4, canTakePayments: false)),
      );
      await tester.pumpAndSettle();
      expect(find.text('Accept'), findsOneWidget);
      expect(find.text('Reject'), findsOneWidget);
      expect(find.text('Ready'), findsNothing);
      expect(find.text('Record payment'), findsNothing);
      expect(find.text('Total UGX 33,000'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }, () => client);
  });
}
