// The Channels screen's "How the AI can offer to follow up" section
// (docs/COMMUNICATION_CAPABILITIES.md): shown exactly as the Django API
// resolved it, at phone and tablet widths, for a full, an empty and a
// failing business. Layout overflow fails these tests.
//
// Set LG_SHOT_DIR to save a PNG of each case (visual review only).
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:leadgenius_mobile/screens/inbox_screen.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:shared_preferences/shared_preferences.dart';

http.Response _json(Object body, int status) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> _row(String channel, String label, String state, String level, String stateLabel) => {
  'channel': channel, 'label': label, 'state': state, 'level': level, 'state_label': stateLabel,
  'supported': state != 'unsupported', 'operational': state == 'verified',
  'reason': state == 'verified' ? '' : 'not available',
};

const _website = {'id': null, 'channel_type': 'WEBSITE', 'name': 'Website chat', 'status': 'CONNECTED', 'integration': 'live',
                  'status_detail': 'Live on your website.'};

final Map<String, dynamic> _full = {
  'website': _website,
  'channels': [
    {'id': 1, 'channel_type': 'EMAIL', 'provider_label': 'Email (Mailgun)', 'name': 'Email', 'status': 'CONNECTED',
     'integration': 'messages_verified', 'health': {'ok': true}, 'ai_enabled': true},
    {'id': 2, 'channel_type': 'SMS', 'provider_label': 'SMS (Twilio)', 'name': 'SMS', 'status': 'ERROR',
     'integration': 'error', 'health': {'ok': false}, 'ai_enabled': true},
  ],
  'can_manage': false,
  'communication': {
    'voice_calls_supported': false,
    'voice_calls_note': 'LeadGenius cannot place phone calls (no voice integration), even when a phone number is known.',
    'channels': [
      _row('EMAIL', 'email', 'verified', 'ok', 'Working: messages received and sent'),
      _row('SMS', 'text message (SMS)', 'provider_error', 'error', 'Provider error: the connection test failed'),
      _row('WHATSAPP', 'WhatsApp', 'connected', 'info', 'Connected, not yet verified with a real message'),
      _row('INSTAGRAM', 'Instagram message', 'awaiting_credentials', 'warning', 'Awaiting credentials'),
      _row('MESSENGER', 'Facebook Messenger', 'temporarily_unavailable', 'warning',
           'Temporarily unavailable: the last message failed to send'),
      _row('PHONE_CALL', 'phone call', 'unsupported', 'neutral', 'Not supported by LeadGenius'),
    ],
  },
};

final Map<String, dynamic> _empty = {
  'website': {..._website, 'status': 'AWAITING_CREDENTIALS', 'integration': 'not_live'},
  'channels': <Object>[],
  'can_manage': true,
  'communication': {
    'voice_calls_supported': false,
    'voice_calls_note': 'LeadGenius cannot place phone calls (no voice integration), even when a phone number is known.',
    'channels': [
      for (final c in ['EMAIL', 'SMS', 'WHATSAPP', 'INSTAGRAM', 'MESSENGER']) _row(c, c.toLowerCase(), 'not_set_up', 'neutral', 'Not set up'),
      _row('PHONE_CALL', 'phone call', 'unsupported', 'neutral', 'Not supported by LeadGenius'),
    ],
  },
};

Future<void> _shot(WidgetTester tester, GlobalKey key, String name) async {
  final dir = Platform.environment['LG_SHOT_DIR'];
  if (dir == null || dir.isEmpty) return;
  final boundary = key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  await tester.runAsync(() async {
    final image = await boundary.toImage();
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    File('$dir/$name.png').writeAsBytesSync(bytes!.buffer.asUint8List());
  });
}

Future<void> _pump(WidgetTester tester, double width, http.Client client, GlobalKey key) async {
  tester.view.physicalSize = Size(width, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await http.runWithClient(() async {
    await tester.pumpWidget(RepaintBoundary(
      key: key,
      child: MaterialApp(theme: buildLeadGeniusTheme(), home: const ChannelStatusScreen(businessId: 7)),
    ));
    await tester.pumpAndSettle();
  }, () => client);
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_token': 'test-token'});
  });

  for (final width in [320.0, 390.0, 820.0]) {
    testWidgets('every channel state shows the server wording at ${width.toInt()} px', (tester) async {
      final key = GlobalKey();
      await _pump(tester, width, MockClient((_) async => _json(_full, 200)), key);
      expect(find.text('How the AI can offer to follow up'), findsOneWidget);
      for (final label in [
        'Working: messages received and sent',
        'Provider error: the connection test failed',
        'Connected, not yet verified with a real message',
        'Awaiting credentials',
        'Temporarily unavailable: the last message failed to send',
        'Not supported by LeadGenius',
      ]) {
        expect(find.text(label), findsWidgets, reason: label);
      }
      expect(find.textContaining('cannot place phone calls'), findsOneWidget);
      // A member's view: no settings or credentials are shown.
      expect(find.textContaining('config'), findsNothing);
      expect(find.textContaining('secret'), findsNothing);
      expect(tester.takeException(), isNull);
      await _shot(tester, key, 'flutter_full_${width.toInt()}');
    });

    testWidgets('a business with no channels at ${width.toInt()} px', (tester) async {
      final key = GlobalKey();
      await _pump(tester, width, MockClient((_) async => _json(_empty, 200)), key);
      expect(find.text('No other channels are connected yet.'), findsOneWidget);
      expect(find.text('Not set up'), findsNWidgets(5));
      expect(find.text('Working: messages received and sent'), findsNothing);
      expect(tester.takeException(), isNull);
      await _shot(tester, key, 'flutter_empty_${width.toInt()}');
    });
  }

  testWidgets('an API failure shows an error, not invented channel states', (tester) async {
    final key = GlobalKey();
    await _pump(tester, 390, MockClient((_) async => _json({'error': 'Server error'}, 500)), key);
    expect(find.text('How the AI can offer to follow up'), findsNothing);
    expect(find.textContaining('Working'), findsNothing);
    expect(tester.takeException(), isNull);
    await _shot(tester, key, 'flutter_api_error_390');
  });

  testWidgets('an older server without the block shows the channel list only', (tester) async {
    final key = GlobalKey();
    final legacy = Map<String, dynamic>.from(_full)..remove('communication');
    await _pump(tester, 390, MockClient((_) async => _json(legacy, 200)), key);
    expect(find.text('How the AI can offer to follow up'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}
