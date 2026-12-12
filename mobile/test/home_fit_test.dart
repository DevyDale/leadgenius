// Home must show everything at first glance: no scrolling and no overflow,
// on small phones, large phones and tablets, and with large text.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:leadgenius_mobile/home_shell.dart';
import 'package:leadgenius_mobile/screens/feed_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/state/app_state.dart';
import 'package:leadgenius_mobile/theme.dart';

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({'lg_username': 'Amina'});
  });

  final overview = BusinessOverview.fromJson({
    'total_conversations': 40,
    'escalated_conversations': 2,
    'captured_leads': 12,
    'new_leads': 5,
    'overdue_follow_ups': 3,
    'live_businesses': 1,
    'business_count': 2,
    'lead_stages': {'NEW': 5, 'CONTACTED': 3, 'QUALIFIED': 1, 'BOOKED': 1, 'WON': 1, 'LOST': 1},
    'businesses': [],
  });
  final actions = QuickActions(escalated: [], overdue: [], newLeads: [
    for (var i = 0; i < 8; i++)
      NewLeadItem(
        businessId: 1,
        businessName: 'Bakery',
        leadId: i,
        name: i.isEven ? 'Lead number $i' : '',
        contact: '0700 000 00$i',
        urgency: 'HIGH',
        createdAt: DateTime.now().subtract(Duration(hours: i)),
      ),
  ]);

  // Body sizes (the space above the bottom bar) from a small phone to a tablet.
  const sizes = [Size(320, 470), Size(360, 600), Size(412, 760), Size(430, 860), Size(800, 1000), Size(1100, 700)];
  for (final size in sizes) {
    for (final scale in [1.0, 1.4]) {
      testWidgets('Home fits ${size.width.toInt()}x${size.height.toInt()} at text ${scale}x without scrolling',
          (tester) async {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final app = AppState();
        addTearDown(app.dispose);
        await tester.pumpWidget(ChangeNotifierProvider.value(
          value: app,
          child: MaterialApp(
            theme: buildLeadGeniusTheme(),
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(scale), disableAnimations: true),
              child: child!,
            ),
            home: TabNavigator(
              navigateTo: (_) {},
              child: Scaffold(body: FeedScreen(loadOverview: () async => (overview, actions))),
            ),
          ),
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        final scrollable = tester.state<ScrollableState>(find.descendant(
            of: find.byKey(const ValueKey('home-scroll')), matching: find.byType(Scrollable)).first);
        expect(scrollable.position.maxScrollExtent, 0, reason: 'Home must not scroll');
        expect(find.text('NEEDS YOU'), findsOneWidget);
        expect(find.text('Customers waiting for you'), findsOneWidget);
        expect(find.byKey(const ValueKey('home-active')), findsOneWidget);
      });
    }
  }
}
