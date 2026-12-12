import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/inbox_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response jsonResponse(Object body, int status) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Widget host(Widget child) => MaterialApp(theme: buildLeadGeniusTheme(), home: child);

void sized(WidgetTester tester, double width, {double height = 2600}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Map<String, dynamic> row(int id, String channel, String name, {bool waiting = false, bool unread = false, String priority = 'NORMAL'}) => {
  'id': id,
  'channel_type': channel,
  'channel': null,
  'subject': channel == 'EMAIL' ? 'Birthday cake' : '',
  'contact_name': name,
  'contact_address': channel == 'EMAIL' ? 'grace@example.com' : '',
  'customer': null,
  'display_name': name,
  'last_message': {'text': 'How much is a cake?', 'role': 'VISITOR', 'at': '2026-12-05T08:00:00Z'},
  'last_activity': '2026-12-05T08:00:00Z',
  'assigned_to': null,
  'handled_by': null,
  'location': null,
  'department': null,
  'status': waiting ? 'ESCALATED' : 'ACTIVE',
  'waiting': waiting,
  'priority': priority,
  'urgency': 'LOW',
  'unread': unread,
  'active_agent': 'receptionist',
};

Map<String, dynamic> detail({bool canReply = true, String code = '', String message = '', List<String> templates = const [],
    Map<String, dynamic>? handledBy, String status = 'ESCALATED'}) => {
  'id': 9,
  'channel_type': 'EMAIL',
  'channel': {'id': 1, 'name': 'Email', 'status': 'CONNECTED'},
  'subject': 'Birthday cake',
  'contact_name': 'Grace Namu',
  'contact_address': 'grace@example.com',
  'status': status,
  'priority': 'HIGH',
  'assigned_to': null,
  'handled_by': handledBy,
  'taken_over_at': null,
  'location': null,
  'department': null,
  'active_agent': 'receptionist',
  'created_at': '2026-12-05T08:00:00Z',
  'messages': [
    {'id': 1, 'role': 'VISITOR', 'text': 'How much is a cake?', 'created_at': '2026-12-05T08:00:00Z', 'urgency': '',
     'channel_type': 'EMAIL', 'channel_id': 1, 'sender': '', 'agent': '', 'delivery_status': '', 'delivery_error': '',
     'subject': 'Birthday cake', 'auto': '', 'template': '', 'sender_authenticated': false,
     'attachments': [{'id': 3, 'filename': 'design.png', 'content_type': 'image/png', 'size': 2048, 'status': 'STORED', 'reject_reason': '', 'scan_status': 'NOT_SCANNED'}]},
    {'id': 2, 'role': 'STAFF', 'text': 'We will check.', 'created_at': '2026-12-05T08:05:00Z', 'urgency': '',
     'channel_type': 'EMAIL', 'channel_id': 1, 'sender': 'Olga', 'agent': '', 'delivery_status': 'FAILED',
     'delivery_error': 'Mailbox full.', 'subject': '', 'auto': '', 'template': '', 'sender_authenticated': null, 'attachments': []},
  ],
  'notes': [
    {'id': 1, 'text': 'Wants it by Saturday.', 'author': {'id': 1, 'name': 'Olga'}, 'created_at': '2026-12-05T08:01:00Z'},
  ],
  'history': <Object>[],
  'customer': {
    'id': 4, 'name': 'Grace Namu', 'status': 'ACTIVE',
    'contacts': [{'id': 1, 'kind': 'EMAIL', 'value': 'grace@example.com', 'verified': false}],
    'consent': [{'channel': 'SMS', 'purpose': 'MARKETING', 'status': 'OPTED_OUT'}],
    'facts': [{'id': 1, 'fact': 'Prefers chocolate', 'is_fact': true}],
    'identities': <Object>[],
  },
  'leads': <Object>[],
  'deals': [{'id': 5, 'title': 'Birthday order', 'stage': 'New enquiry', 'status': 'OPEN', 'estimated_value': null, 'currency': 'UGX'}],
  'follow_ups': <Object>[],
  'reply': {'channel_type': 'EMAIL', 'channel_id': 1, 'channel_name': 'Email', 'to': 'grace@example.com',
            'can_reply': canReply, 'code': code, 'message': message, 'attachments': true, 'templates': templates,
            'max_length': 4000, 'window_closes_at': null},
  'ai': null,
};

class FakeInbox {
  final sent = <http.Request>[];
  Map<String, dynamic> conversation;
  int replyStatus;
  FakeInbox({Map<String, dynamic>? conversation, this.replyStatus = 201}) : conversation = conversation ?? detail();

  Map<String, dynamic> bodyOf(String method, String suffix) =>
      jsonDecode(sent.lastWhere((r) => r.method == method && r.url.path.endsWith(suffix)).body) as Map<String, dynamic>;

  MockClient client() => MockClient((req) async {
    sent.add(req);
    final p = req.url.path;
    if (p.endsWith('/inbox/') && req.method == 'GET') {
      return jsonResponse({
        'results': [row(9, 'EMAIL', 'Grace Namu', waiting: true, unread: true, priority: 'HIGH'), row(10, 'WHATSAPP', 'Peter')],
        'next_offset': null, 'channels': ['EMAIL', 'WHATSAPP'], 'waiting': 1, 'mine': 0,
      }, 200);
    }
    if (p.endsWith('/inbox/assignees/')) return jsonResponse([{'id': 1, 'name': 'Olga', 'role': 'OWNER'}, {'id': 2, 'name': 'Moses', 'role': 'MEMBER'}], 200);
    if (p.endsWith('/inbox/9/') && req.method == 'GET') return jsonResponse(conversation, 200);
    if (p.endsWith('/inbox/9/') && req.method == 'PATCH') {
      final changes = jsonDecode(req.body) as Map<String, dynamic>;
      conversation = {...conversation, if (changes['priority'] != null) 'priority': changes['priority']};
      return jsonResponse(conversation, 200);
    }
    if (p.endsWith('/inbox/9/takeover/')) {
      conversation = {...conversation, 'handled_by': {'id': 1, 'name': 'Olga'}};
      return jsonResponse(conversation, 200);
    }
    if (p.endsWith('/inbox/9/release/')) {
      conversation = {...conversation, 'handled_by': null, 'status': 'ACTIVE'};
      return jsonResponse(conversation, 200);
    }
    if (p.endsWith('/inbox/9/reply/')) {
      return replyStatus == 201
          ? jsonResponse({'id': 3, 'role': 'STAFF', 'delivery_status': 'QUEUED'}, 201)
          : jsonResponse({'error': 'The customer asked not to be contacted on this channel.', 'code': 'opted_out'}, replyStatus);
    }
    if (p.endsWith('/inbox/9/notes/')) return jsonResponse({'id': 2, 'text': 'x'}, 201);
    if (p.endsWith('/inbox/messages/2/retry/')) return jsonResponse({'queued': true}, 200);
    if (p.endsWith('/channels/')) {
      return jsonResponse({
        'website': {'id': null, 'channel_type': 'WEBSITE', 'provider': 'website', 'name': 'Website chat', 'status': 'CONNECTED',
                    'status_detail': 'Live on your website.', 'integration': 'live'},
        'channels': [
          {'id': 1, 'channel_type': 'EMAIL', 'provider': 'mailgun', 'provider_label': 'Email (Mailgun)', 'name': 'Email',
           'status': 'CONNECTED', 'integration': 'messages_verified', 'health': {'ok': true, 'checked_at': null},
           'ai_enabled': true, 'last_inbound_at': '2026-12-05T08:00:00Z', 'last_outbound_at': '2026-12-05T08:01:00Z'},
          {'id': 2, 'channel_type': 'WHATSAPP', 'provider': 'meta_whatsapp', 'provider_label': 'WhatsApp Business (Cloud API)',
           'name': 'WhatsApp', 'status': 'AWAITING_CREDENTIALS', 'integration': 'awaiting_credentials', 'health': {'ok': null},
           'ai_enabled': true, 'last_inbound_at': null, 'last_outbound_at': null},
        ],
        'providers': <Object>[], 'can_manage': false,
      }, 200);
    }
    return jsonResponse({'error': 'unexpected ${req.method} $p'}, 500);
  });
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  test('delivery labels never call an accepted message delivered', () {
    expect(deliveryLabel('SENT'), 'Sent (provider accepted it)');
    expect(deliveryLabel('DELIVERED'), 'Delivered');
    expect(deliveryLabel('UNKNOWN'), 'Delivery unknown');
    expect(ChannelStatus.fromJson({'integration': 'connected_untested'}).stateLabel, 'Connected: no messages yet');
    expect(ChannelStatus.fromJson({'integration': 'messages_verified'}).stateLabel, 'Working: messages received and sent');
  });

  test('follow-up channels are shown exactly as the server resolved them', () {
    final overview = ChannelOverview.fromJson({
      'website': {'integration': 'live'},
      'channels': [],
      'can_manage': false,
      'communication': {
        'voice_calls_supported': false,
        'voice_calls_note': 'LeadGenius cannot place phone calls.',
        'channels': [
          {'channel': 'EMAIL', 'label': 'email', 'state': 'verified', 'level': 'ok', 'operational': true,
           'state_label': 'Working: messages received and sent'},
          {'channel': 'SMS', 'label': 'text message (SMS)', 'state': 'connected', 'level': 'info',
           'state_label': 'Connected, not yet verified with a real message'},
          {'channel': 'PHONE_CALL', 'label': 'phone call', 'state': 'unsupported', 'level': 'neutral',
           'state_label': 'Not supported by LeadGenius'},
        ],
      },
    });
    expect(overview.communication.map((c) => c.stateLabel), [
      'Working: messages received and sent',
      'Connected, not yet verified with a real message',
      'Not supported by LeadGenius',
    ]);
    expect(overview.communication.map((c) => c.level), ['ok', 'info', 'neutral']);
    expect(overview.voiceCallsSupported, isFalse);
    expect(overview.voiceCallsNote, 'LeadGenius cannot place phone calls.');
    // An older server without the block: nothing is invented on the device.
    expect(ChannelOverview.fromJson({'website': {}, 'channels': []}).communication, isEmpty);
  });

  testWidgets('inbox lists conversations from every channel and filters on the server', (tester) async {
    sized(tester, 400);
    final fake = FakeInbox();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const InboxScreen(businessId: 7, userId: 1)));
      await tester.pumpAndSettle();
      expect(find.text('Grace Namu'), findsOneWidget);
      expect(find.text('Peter'), findsOneWidget);
      expect(find.text('Waiting'), findsOneWidget);
      expect(find.text('Waiting 1'), findsOneWidget);
      expect(find.text('High'), findsOneWidget);
      await tester.tap(find.text('Waiting 1'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Unread'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox());
    }, fake.client);
    final last = fake.sent.lastWhere((r) => r.url.path.endsWith('/inbox/'));
    expect(last.url.queryParameters['status'], 'WAITING');
    expect(last.url.queryParameters['unread'], '1');
  });

  testWidgets('a conversation shows delivery, context and notes, and takes over and replies', (tester) async {
    sized(tester, 400);
    final fake = FakeInbox();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const InboxConversationScreen(businessId: 7, conversationId: 9, userId: 1)));
      await tester.pumpAndSettle();
      expect(find.text('Waiting for your team · AI replies paused'), findsOneWidget);
      expect(find.text('Not delivered · Mailbox full.'), findsOneWidget);
      expect(find.text('Send again'), findsOneWidget);
      expect(find.textContaining('design.png'), findsOneWidget);
      expect(find.textContaining('could not be authenticated'), findsOneWidget);
      expect(find.text('grace@example.com · not verified'), findsOneWidget);
      expect(find.textContaining('Opted out: SMS marketing'), findsOneWidget);
      expect(find.textContaining('Prefers chocolate'), findsOneWidget);
      expect(find.textContaining('Deal: Birthday order'), findsOneWidget);
      expect(find.textContaining('Wants it by Saturday.'), findsOneWidget);

      await tester.tap(find.text('Take over'));
      await tester.pumpAndSettle();
      expect(find.text('You are handling this · AI replies paused'), findsOneWidget);
      expect(find.text('Hand back to AI'), findsOneWidget);

      await tester.enterText(find.widgetWithText(TextField, 'Write a reply…'), 'It is UGX 80,000.');
      await tester.tap(find.text('Send'));
      await tester.pumpAndSettle();
      expect(find.text('Reply queued. Its delivery status shows under the message.'), findsOneWidget);

      await tester.tap(find.text('Send again'));
      await tester.pumpAndSettle();
      expect(find.text('Queued to send again.'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }, fake.client);
    expect(fake.bodyOf('POST', '/inbox/9/reply/'), {'message': 'It is UGX 80,000.', 'resolve': false});
    expect(fake.sent.any((r) => r.url.path.endsWith('/inbox/9/takeover/')), isTrue);
  });

  testWidgets('when the channel cannot be used the reason is shown and only templates are offered', (tester) async {
    sized(tester, 400);
    final fake = FakeInbox(conversation: detail(canReply: false, code: 'outside_window',
        message: 'The 24-hour window has closed. Send an approved template instead.', templates: ['order_update']));
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const InboxConversationScreen(businessId: 7, conversationId: 9, userId: 1)));
      await tester.pumpAndSettle();
      expect(find.textContaining('The 24-hour window has closed.'), findsOneWidget);
      expect(find.widgetWithText(TextField, 'Write a reply…'), findsNothing);
      await tester.tap(find.text('order_update'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, 'Grace | Saturday');
      await tester.tap(find.text('Send template'));
      await tester.pumpAndSettle();
      expect(find.text('Template queued.'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }, fake.client);
    expect(fake.bodyOf('POST', '/inbox/9/reply/'), {
      'template': {'name': 'order_update', 'parameters': ['Grace', 'Saturday']},
    });
  });

  testWidgets('a refused reply shows the server reason and keeps the text', (tester) async {
    sized(tester, 400);
    final fake = FakeInbox(replyStatus: 409);
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const InboxConversationScreen(businessId: 7, conversationId: 9, userId: 1)));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Write a reply…'), 'Hello');
      await tester.tap(find.text('Send'));
      await tester.pumpAndSettle();
      expect(find.textContaining('asked not to be contacted'), findsOneWidget);
      expect(find.text('Hello'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    }, fake.client);
  });

  testWidgets('channel status is read-only and honest about what works', (tester) async {
    sized(tester, 400);
    final fake = FakeInbox();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const ChannelStatusScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(find.text('Live'), findsOneWidget);
      expect(find.text('Working: messages received and sent'), findsOneWidget);
      expect(find.text('Awaiting credentials'), findsOneWidget);
      expect(find.textContaining('Last received never'), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
    }, fake.client);
    expect(fake.sent.every((r) => r.method == 'GET'), isTrue);
  });

  testWidgets('the conversation fits a 320 px phone', (tester) async {
    sized(tester, 320);
    final fake = FakeInbox();
    await http.runWithClient(() async {
      await tester.pumpWidget(host(const InboxConversationScreen(businessId: 7, conversationId: 9, userId: 1)));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(host(const InboxScreen(businessId: 7)));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }, fake.client);
  });
}
