// Phase 5 customer mode: the public page and portal through /api/public/,
// with the customer's own access token and never a LeadGenius account token.
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/auth/auth_screen.dart';
import 'package:leadgenius_mobile/screens/customer/customer_screens.dart';
import 'package:leadgenius_mobile/services/api_client.dart';
import 'package:leadgenius_mobile/services/customer_api.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response json(Object body, [int status = 200]) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json; charset=utf-8'});

final expires = DateTime.now().add(const Duration(days: 30)).toUtc().toIso8601String();

Map<String, dynamic> pageBody({bool signIn = true, List<Map<String, dynamic>>? forms}) => {
  'slug': 'bakery',
  'published': true,
  'name': 'Kampala Bakery',
  'tagline': 'Baked fresh',
  'about': 'Fresh bread daily.',
  'welcome_message': '',
  'branding': {'primary_color': '#9a3412', 'secondary_color': '#f59e0b', 'button_style': 'rounded', 'logo': null, 'cover': null},
  'contact': {'phone': '+256700111222', 'email': 'hello@bakery.test', 'website': '', 'social': {}},
  'hours': null,
  'locations': [],
  'info': [
    {'id': 3, 'kind': 'FAQ', 'title': 'Do you deliver?', 'body': 'Yes, within Kampala.'},
  ],
  'catalogue': {
    'products': 1,
    'services': 0,
    'categories': ['Bread'],
  },
  'offers': {'enquiries': true, 'requests': true, 'chat': false, 'portal': true, 'portal_sign_in': signIn},
  'forms':
      forms ??
      [
        {
          'id': 'general',
          'name': 'General enquiry',
          'kind': 'ENQUIRY',
          'description': 'Ask a question.',
          'uses_item': true,
          'uses_date': false,
          'uses_party': false,
          'fields': [],
        },
        {
          'id': 'table',
          'name': 'Table request',
          'kind': 'BOOKING',
          'description': 'Ask for a table.',
          'uses_item': false,
          'uses_date': true,
          'uses_party': true,
          'fields': [
            {
              'id': 'seating',
              'label': 'Seating preference',
              'type': 'choice',
              'required': false,
              'choices': [
                {'value': '', 'label': 'No preference'},
                {'value': 'inside', 'label': 'Inside'},
              ],
              'max_length': null,
              'min': null,
              'max': null,
              'help': '',
            },
          ],
        },
      ],
  'enquiry_categories': [],
  'acknowledgement_note': '',
  'quick_replies': [],
  'business_id': null,
};

Map<String, dynamic> requestBody(String status, {String kind = 'ENQUIRY'}) => {
  'reference': 'AB12CD34',
  'kind': kind,
  'kind_label': kind == 'ENQUIRY' ? 'Enquiry' : 'Booking request',
  'status': status,
  'status_label': status == 'REQUESTED' ? 'Received - waiting for the business' : 'Cancelled',
  'item': '',
  'category': '',
  'name': 'Amina',
  'email': 'amina@example.com',
  'phone': '',
  'message': 'Gluten-free?',
  'fields': {},
  'template': 'general',
  'preferred_date': null,
  'preferred_time': '',
  'party_size': null,
  'response_note': '',
  'created_at': '2026-12-05T08:00:00Z',
  'updated_at': '2026-12-05T08:00:00Z',
  'conversation': 7,
  'can_cancel': status == 'REQUESTED',
  'history': [
    {'status': 'REQUESTED', 'status_label': 'Received', 'kind': 'STATUS', 'note': '', 'by': 'You', 'at': '2026-12-05T08:00:00Z'},
  ],
};

void sized(WidgetTester tester, double width, {double height = 1400}) {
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

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('page addresses are read from what customers type or paste', () {
    expect(parseBusinessSlug('Bakery'), 'bakery');
    expect(parseBusinessSlug(' https://app.example.com/b/my-bakery/portal?x=1 '), 'my-bakery');
    expect(parseBusinessSlug('/b/cafe-2/'), 'cafe-2');
    expect(parseBusinessSlug(''), isNull);
    expect(parseBusinessSlug('not a page!'), isNull);
    expect(parseBusinessSlug('-bad-'), isNull);
  });

  test('submitting stores the request token; the account token is never sent', () async {
    final seen = <http.Request>[];
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        seen.add(req);
        if (req.url.path == '/api/public/b/bakery/requests/') {
          return json({
            'request': requestBody('REQUESTED'),
            'created': true,
            'message': 'Your enquiry was received.',
            'access': {'token': 'req-token', 'scope': 'REQUEST', 'expires_at': expires},
          }, 201);
        }
        if (req.url.path == '/api/public/b/bakery/portal/') {
          expect(req.headers['X-Customer-Token'], 'req-token');
          return json({
            'scope': 'REQUEST',
            'expires_at': expires,
            'requests': [requestBody('REQUESTED')],
            'conversations': [],
            'updates': [],
            'customer': null,
          });
        }
        return json({'error': 'no'}, 404);
      }),
    );
    final res = await api.submit('bakery', {'template': 'general', 'agree': true});
    expect(res['message'], 'Your enquiry was received.');
    expect(seen.first.headers.containsKey('Authorization'), isFalse);
    expect(seen.first.headers.containsKey('X-Customer-Token'), isFalse);
    expect((await api.store.tokens('bakery')).single.token, 'req-token');
    final portal = await api.portal('bakery');
    expect(portal!['scope'], 'REQUEST');
    expect((portal['requests'] as List).single['_token'], 'req-token');
    for (final r in seen) {
      expect(r.headers.containsKey('Authorization'), isFalse);
    }
  });

  test('a token the business no longer accepts is dropped; a portal token replaces request tokens', () async {
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        if (req.url.path.endsWith('/sign-in/confirm/')) {
          return json({
            'access': {'token': 'portal-token', 'scope': 'PORTAL', 'expires_at': expires},
          });
        }
        if (req.url.path.endsWith('/portal/')) {
          return req.headers['X-Customer-Token'] == 'portal-token'
              ? json({
                  'scope': 'PORTAL',
                  'expires_at': expires,
                  'requests': [],
                  'conversations': [],
                  'updates': [],
                  'customer': {'name': 'Amina', 'contacts': [], 'preferences': {}},
                })
              : json({'error': 'Your access has ended.', 'code': 'no_access'}, 401);
        }
        return json({}, 404);
      }),
    );
    await api.store.add(
      'bakery',
      CustomerAccessToken(token: 'old', scope: 'REQUEST', expiresAt: DateTime.now().add(const Duration(days: 1))),
    );
    expect(await api.portal('bakery'), isNull);
    expect(await api.store.tokens('bakery'), isEmpty);
    await api.store.add(
      'bakery',
      CustomerAccessToken(token: 'r2', scope: 'REQUEST', expiresAt: DateTime.now().add(const Duration(days: 1))),
    );
    await api.confirmSignIn('bakery', 'ticket', '123456');
    final tokens = await api.store.tokens('bakery');
    expect(tokens.map((t) => t.token), ['portal-token']);
    expect((await api.portal('bakery'))!['scope'], 'PORTAL');
  });

  test('errors carry the field messages and a friendly rate-limit message', () async {
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient(
        (req) async => req.url.path.endsWith('/requests/')
            ? json({
                'error': 'Please check the highlighted fields.',
                'fields': {'agree': 'Please confirm.'},
              }, 400)
            : json({'detail': 'Request was throttled.'}, 429),
      ),
    );
    try {
      await api.submit('bakery', {});
      fail('expected an error');
    } on CustomerApiException catch (e) {
      expect(e.fields['agree'], 'Please confirm.');
    }
    expect(() => api.startSignIn('bakery', 'a@b.c'), throwsA(predicate((e) => '$e'.contains('Too many attempts'))));
  });

  testWidgets('sign-in screen offers customer mode, which opens without an account', (tester) async {
    sized(tester, 390, height: 1100);
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData.dark(),
        home: AuthScreen(api: ApiClient(client: MockClient((_) async => json({})))),
      ),
    );
    await settle(tester);
    final button = find.byKey(const Key('customer-mode'));
    await tester.ensureVisible(button);
    await tester.tap(button);
    await settle(tester);
    expect(find.byType(CustomerEntryScreen), findsOneWidget);
    await tester.enterText(find.byKey(const Key('cx-address')), 'not a page!');
    await tester.tap(find.text('OPEN PAGE'));
    await settle(tester);
    expect(find.textContaining('Enter the page address'), findsOneWidget);
  });

  for (final width in [320.0, 390.0, 768.0]) {
    testWidgets('business page, catalogue and booking form at ${width.toInt()} px', (tester) async {
      sized(tester, width);
      final posted = <Map<String, dynamic>>[];
      final api = CustomerApi(
        baseUrl: 'http://x',
        client: MockClient((req) async {
          final path = req.url.path;
          if (path == '/api/public/b/bakery/') return json(pageBody());
          if (path == '/api/public/b/bakery/catalogue/') {
            return json({
              'results': [
                {
                  'id': 1,
                  'kind': 'PRODUCT',
                  'title': 'Sourdough loaf',
                  'description': 'Slow-fermented.',
                  'category': 'Bread',
                  'availability': 'In stock',
                  'duration': '',
                  'specs': [
                    {'name': 'Weight', 'value': '800 g'},
                  ],
                  'variants': [],
                  'images': [],
                  'price': '15000',
                  'price_max': '',
                  'currency': 'UGX',
                  'price_note': '',
                },
              ],
              'count': 1,
              'next_offset': null,
            });
          }
          if (path == '/api/public/b/bakery/requests/') {
            final body = jsonDecode(req.body) as Map<String, dynamic>;
            posted.add(body);
            if (body['agree'] != true) {
              return json({
                'error': 'Please check the highlighted fields.',
                'fields': {'agree': 'Please confirm the business may reply.'},
              }, 400);
            }
            return json({
              'request': requestBody('REQUESTED', kind: 'BOOKING'),
              'created': true,
              'message': 'Your booking request was received (reference AB12CD34) and passed to the team. It is not confirmed yet.',
              'access': {'token': 't1', 'scope': 'REQUEST', 'expires_at': expires},
            }, 201);
          }
          if (path == '/api/public/b/bakery/portal/') {
            return json({
              'scope': 'REQUEST',
              'expires_at': expires,
              'requests': [requestBody('REQUESTED', kind: 'BOOKING')],
              'conversations': [],
              'updates': [],
              'customer': null,
            });
          }
          return json({'error': 'not found'}, 404);
        }),
      );
      await tester.pumpWidget(
        MaterialApp(
          home: BusinessPageScreen(slug: 'bakery', api: api),
        ),
      );
      await settle(tester);
      expect(find.text('Kampala Bakery'), findsWidgets);
      expect(find.text('Do you deliver?'), findsOneWidget);
      expect(tester.takeException(), isNull);

      await tester.tap(find.text('Catalogue'));
      await settle(tester);
      expect(find.text('Sourdough loaf'), findsOneWidget);
      expect(find.text('UGX 15000'), findsOneWidget);

      await tester.tap(find.text('Contact'));
      await settle(tester);
      await tester.tap(find.text('Table request'));
      await settle(tester);
      expect(find.textContaining('it is not confirmed until they do'), findsOneWidget);
      await tester.enterText(find.byKey(const Key('cx-name')), 'Amina');
      await tester.enterText(find.byKey(const Key('cx-email')), 'amina@example.com');
      await tester.ensureVisible(find.byKey(const Key('cx-send')));
      await tester.tap(find.byKey(const Key('cx-send')));
      await settle(tester);
      expect(find.text('Please confirm the business may reply.'), findsOneWidget);

      await tester.ensureVisible(find.byKey(const Key('cx-agree')));
      await tester.tap(find.byKey(const Key('cx-agree')));
      await tester.pump();
      await tester.ensureVisible(find.byKey(const Key('cx-send')));
      await tester.tap(find.byKey(const Key('cx-send')));
      await settle(tester);
      expect(find.textContaining('It is not confirmed yet'), findsOneWidget);
      expect(posted.length, 2);
      expect(posted[0]['idempotency_key'], posted[1]['idempotency_key']); // a retry is the same submission
      expect(posted[1]['template'], 'table');
      await tester.tap(find.text('OK'));
      await settle(tester);
      expect(find.text('Booking request · AB12CD34'), findsOneWidget);
      expect(find.text('Sign in with a code'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('request detail shows history and lets the customer cancel', (tester) async {
    sized(tester, 390);
    var cancelled = false;
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        expect(req.headers['X-Customer-Token'], 't1');
        if (req.url.path.endsWith('/cancel/')) {
          cancelled = true;
          return json(requestBody('CANCELLED'));
        }
        return json(requestBody('REQUESTED'));
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: CustomerRequestScreen(slug: 'bakery', api: api, token: 't1', reference: 'AB12CD34'),
      ),
    );
    await settle(tester);
    expect(find.text('Received - waiting for the business'), findsOneWidget);
    await tester.tap(find.text('Cancel this request'));
    await settle(tester);
    await tester.tap(find.text('Cancel request'));
    await settle(tester);
    expect(cancelled, isTrue);
    expect(find.text('Cancelled'), findsOneWidget);
    expect(find.text('Cancel this request'), findsNothing);
  });

  testWidgets('conversation shows who wrote what and sends a reply', (tester) async {
    sized(tester, 390);
    final messages = [
      {'id': 1, 'from': 'customer', 'label': 'You', 'text': 'Gluten-free?', 'at': '2026-12-05T08:00:00Z', 'attachments': []},
      {
        'id': 2,
        'from': 'assistant',
        'label': 'Kampala Bakery (automated assistant)',
        'text': 'Yes, on Fridays.',
        'at': '2026-12-05T08:01:00Z',
        'attachments': [],
      },
    ];
    Map<String, dynamic> conv() => {
      'id': 7,
      'channel': 'Website',
      'subject': 'Your request',
      'status': 'open',
      'last_message': '',
      'last_at': '',
      'can_reply': true,
      'messages': messages,
      'note': '',
      'reply_elsewhere': '',
    };
    final api = CustomerApi(
      baseUrl: 'http://x',
      client: MockClient((req) async {
        if (req.method == 'POST') {
          messages.add({
            'id': 3,
            'from': 'customer',
            'label': 'You',
            'text': jsonDecode(req.body)['message'],
            'at': '2026-12-05T08:02:00Z',
            'attachments': [],
          });
          return json(conv(), 201);
        }
        return json(conv());
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: CustomerConversationScreen(slug: 'bakery', api: api, token: 't1', id: 7),
      ),
    );
    await settle(tester);
    expect(find.text('Kampala Bakery (automated assistant)'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('cx-reply')), 'Great, thanks');
    await tester.tap(find.byTooltip('Send'));
    await settle(tester);
    expect(find.text('Great, thanks'), findsOneWidget);
  });
}
