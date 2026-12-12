import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:leadgenius_mobile/home_shell.dart';
import 'package:leadgenius_mobile/screens/feed_screen.dart';
import 'package:leadgenius_mobile/screens/leads_screen.dart';
import 'package:leadgenius_mobile/screens/takeover_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/state/app_state.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:leadgenius_mobile/widgets/dashboard_widgets.dart';

Future<void> render(
  WidgetTester tester,
  Widget child, {
  double width = 390,
  double scale = 1,
}) async {
  tester.view.physicalSize = Size(width, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final app = AppState()..selectedBusinessId = 1;
  addTearDown(app.dispose);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: app,
      child: MaterialApp(
        theme: buildLeadGeniusTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(scale),
            disableAnimations: true,
          ),
          child: child!,
        ),
        home: TabNavigator(
          navigateTo: (_) {},
          child: Scaffold(body: child),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
  });

  for (final total in [0, 6]) {
    testWidgets(
      'Website chart shows all six stages with total $total on small screens',
      (tester) async {
        await render(
          tester,
          SingleChildScrollView(
            child: DashboardPipeline(
              stages: {for (final s in dashboardStages) s: total == 0 ? 0 : 1},
              total: total,
            ),
          ),
          width: 320,
          scale: 1.5,
        );
        expect(find.text('Contacted'), findsOneWidget);
        expect(find.text('Lost'), findsOneWidget);
        expect(find.text('Total leads'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Home includes contacted leads in active opportunities and refreshes safely',
    (tester) async {
      var loads = 0;
      final data = BusinessOverview.fromJson({
        'total_conversations': 20,
        'captured_leads': 9,
        'lead_stages': {
          'NEW': 1,
          'CONTACTED': 2,
          'QUALIFIED': 1,
          'BOOKED': 1,
          'WON': 3,
          'LOST': 1,
        },
        'businesses': [],
      });
      await render(
        tester,
        FeedScreen(
          loadOverview: () async {
            loads++;
            return (
              data,
              QuickActions(escalated: [], newLeads: [], overdue: []),
            );
          },
        ),
        width: 320,
        scale: 1.4,
      );
      // Active = new + contacted + qualified + booked.
      expect(
        tester.widget<Text>(find.byKey(const ValueKey('home-active'))).data,
        '5',
      );
      // Nothing waiting: Home says so instead of showing empty boxes.
      expect(find.text('All clear'), findsOneWidget);
      await tester.drag(
        find.byKey(const ValueKey('home-scroll')),
        const Offset(0, 500),
      );
      await tester.pumpAndSettle();
      expect(loads, greaterThan(1));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Chat filters and searches real conversation fields', (
    tester,
  ) async {
    final conversations = [
      PriorityConversation(
        conversationId: 1,
        visitorId: 'alex',
        status: 'ESCALATED',
        urgency: 'HIGH',
        lastMessage: 'Need a quote',
        updatedAt: DateTime.now(),
        handledByUsername: 'A long staff member name',
      ),
      PriorityConversation(
        conversationId: 2,
        visitorId: 'sam',
        status: 'ACTIVE',
        urgency: 'LOW',
        lastMessage: 'Opening hours',
        updatedAt: DateTime.now(),
        personaName: 'Receptionist',
      ),
    ];
    await render(
      tester,
      TakeoverScreen(loadItems: (_) async => conversations),
      width: 320,
      scale: 1.4,
    );
    await tester.tap(find.text('Needs you'));
    await tester.pumpAndSettle();
    expect(find.text('Opening hours'), findsNothing);
    expect(find.text('Need a quote'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, 'no match');
    await tester.pumpAndSettle();
    expect(
      find.text('No conversations match your search or filter.'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Pipeline supports Contacted and urgency filters without changing lead data',
    (tester) async {
      final leads = [
        CapturedLead(
          id: 1,
          name: 'Alex',
          email: 'alex@example.com',
          phone: '',
          notes: '',
          urgency: 'HIGH',
          status: 'CONTACTED',
          estimatedValue: 500,
          createdAt: DateTime.now(),
        ),
        CapturedLead(
          id: 2,
          name: 'Sam',
          email: '',
          phone: '',
          notes: '',
          urgency: 'LOW',
          status: 'NEW',
          estimatedValue: null,
          createdAt: DateTime.now(),
        ),
      ];
      await render(
        tester,
        LeadsScreen(loadItems: (_) async => leads),
        width: 320,
        scale: 1.4,
      );
      await tester.ensureVisible(find.text('All stages'));
      await tester.tap(find.text('All stages'));
      await tester.pumpAndSettle();
      final stage = find.text('Contacted (1)').last;
      await tester.ensureVisible(stage);
      await tester.tap(stage);
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Alex'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Sam'), findsNothing);
      expect(find.text('Alex'), findsOneWidget);
      expect(CapturedLead.stageChoices, contains('CONTACTED'));
      expect(tester.takeException(), isNull);
    },
  );
}
