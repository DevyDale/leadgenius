import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:provider/provider.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/state/app_state.dart';
import 'package:leadgenius_mobile/screens/workspace_screen.dart';
import 'package:leadgenius_mobile/screens/knowledge_screen.dart';
import 'package:leadgenius_mobile/theme.dart';

void main() {
  setUp(() => GoogleFonts.config.allowRuntimeFetching = false);
  AppState fixture() => AppState()
    ..businesses = [
      Business(
        id: 1,
        name: 'Plumbing & heating',
        websiteUrl: 'https://example.com',
        status: 'READY',
        pushMinUrgency: 'HIGH',
        knowledgeChunkCount: 238,
        knowledgePageCount: 5,
        botCount: 3,
      ),
    ]
    ..selectedBusinessId = 1;

  for (final width in [320.0, 390.0, 800.0]) {
    testWidgets(
      'Workspace fits width $width and opens dedicated knowledge screen',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final app = fixture();
        addTearDown(app.dispose);
        await tester.pumpWidget(
          ChangeNotifierProvider.value(
            value: app,
            child: MaterialApp(
              theme: buildLeadGeniusTheme(),
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(context).copyWith(
                  textScaler: TextScaler.linear(width == 390 ? 1.4 : 1),
                ),
                child: child!,
              ),
              home: const Scaffold(body: WorkspaceScreen()),
            ),
          ),
        );
        await tester.pumpAndSettle();
        final list = find.byType(Scrollable).first;
        // The Business tab holds the AI and setup tools only; customers,
        // deals and performance live on the Leads and Home tabs.
        expect(find.text('AI ASSISTANT'), findsOneWidget);
        expect(find.text('Performance'), findsNothing);
        expect(find.text('Customers'), findsNothing);
        await tester.scrollUntilVisible(find.text('3 receptionists'), 150, scrollable: list);
        expect(find.text('AI team'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.scrollUntilVisible(find.text('Business information'), 150, scrollable: list);
        expect(find.text('Website chat'), findsOneWidget);
        await tester.scrollUntilVisible(find.text('Business profile'), 150, scrollable: list);
        expect(find.text('SETUP'), findsOneWidget);
        await tester.ensureVisible(find.text('Business information'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Business information'));
        await tester.pumpAndSettle();
        expect(find.byType(KnowledgeScreen), findsOneWidget);
        expect(find.text('https://example.com'), findsOneWidget);
        expect(find.text('Chatbots'), findsNothing);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }
}
