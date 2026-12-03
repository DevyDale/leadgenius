import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:leadgenius_mobile/screens/notifications_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:leadgenius_mobile/widgets/dashboard_widgets.dart';

void main() {
  setUp(() {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({
      'lg_username': 'Matthew',
      'lg_tenant_name': 'Dale Electronics',
    });
  });
  testWidgets('Notifications identity and tabs fit a small screen', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildLeadGeniusTheme(),
        home: NotificationsScreen(
          loadActions: () async =>
              QuickActions(escalated: [], newLeads: [], overdue: []),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Notifications'), findsOneWidget);
    expect(find.text('Matthew'), findsOneWidget);
    expect(find.text('Dale Electronics'), findsOneWidget);
    expect(find.byType(AppBar), findsNothing);
    expect(find.text('No replies waiting'), findsOneWidget);
    await tester.tap(find.text('New leads · 0'));
    await tester.pumpAndSettle();
    expect(find.text('No new leads'), findsOneWidget);
    await tester.tap(find.text('Follow-ups · 0'));
    await tester.pumpAndSettle();
    expect(find.text('Follow-ups are clear'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Home metrics stay in one scrollable row', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: buildLeadGeniusTheme(),
        home: Scaffold(
          body: Center(
            child: SizedBox(
              width: 320,
              child: DashboardMetrics(
                singleRow: true,
                items: [
                  for (var i = 0; i < 4; i++)
                    (label: 'Metric $i', value: '$i', detail: 'Summary'),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    expect(
      tester.getTopLeft(find.text('Metric 0')).dy,
      tester.getTopLeft(find.text('Metric 3')).dy,
    );
    await tester.drag(
      find.byType(SingleChildScrollView),
      const Offset(-500, 0),
    );
    await tester.pumpAndSettle();
    expect(find.text('Metric 3').hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
