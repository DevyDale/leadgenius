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
        expect(find.text('3 bots'), findsOneWidget);
        await tester.scrollUntilVisible(find.text('Business performance'), 150, scrollable: find.byType(Scrollable).first);
        expect(find.text('Business performance'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.scrollUntilVisible(find.text('Knowledge base'), -150, scrollable: find.byType(Scrollable).first);
        await tester.ensureVisible(find.text('Knowledge base'));
        await tester.tap(find.text('Knowledge base'));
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
