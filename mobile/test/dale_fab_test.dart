import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:leadgenius_mobile/services/dale_guide.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:leadgenius_mobile/widgets/dale_fab.dart';

void main() {
  testWidgets(
    'Dale popup opens, sends a typed question and closes without Material errors',
    (tester) async {
      GoogleFonts.config.allowRuntimeFetching = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLeadGeniusTheme(),
          home: const Scaffold(
            floatingActionButton: DaleFab(currentScreen: 'home'),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 100));
      await tester.tap(find.byType(DaleFab));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(tester.takeException(), isNull);
      expect(find.text('Your LeadGenius guide'), findsOneWidget);
      expect(find.byType(ActionChip), findsNothing);
      await tester.enterText(find.byType(TextField), 'How does crawling work?');
      await tester.tap(find.byIcon(Icons.send_rounded));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(tester.takeException(), isNull);
      await tester.tap(find.byIcon(Icons.close_rounded));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Your LeadGenius guide'), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  testWidgets(
    'Workspace cloud hides the two suggestions and stays stationary',
    (tester) async {
      GoogleFonts.config.allowRuntimeFetching = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLeadGeniusTheme(),
          home: const Scaffold(
            floatingActionButton: DaleFab(currentScreen: 'workspace'),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 100));
      await tester.tap(find.byType(DaleFab));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(
        find.widgetWithText(ActionChip, 'How does crawling work?'),
        findsNothing,
      );
      expect(
        find.widgetWithText(ActionChip, "What's a knowledge gap?"),
        findsNothing,
      );
      final position = tester.getTopLeft(find.text('Your LeadGenius guide'));
      await tester.pump(const Duration(milliseconds: 1100));
      expect(tester.getTopLeft(find.text('Your LeadGenius guide')), position);
      final panel = tester
          .widgetList<Material>(find.byType(Material))
          .firstWhere((m) => m.elevation == 16);
      final shape = panel.shape! as RoundedRectangleBorder;
      expect(
        shape.borderRadius,
        const BorderRadius.only(
          topLeft: Radius.circular(22),
          topRight: Radius.circular(22),
          bottomLeft: Radius.circular(22),
        ),
      );
      expect(panel.clipBehavior, Clip.antiAlias);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  testWidgets(
    'FAB drags within screen and popup remains visible from top-left',
    (tester) async {
      GoogleFonts.config.allowRuntimeFetching = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: buildLeadGeniusTheme(),
          home: const Scaffold(
            body: DraggableDale(
              currentScreen: 'home',
              child: SizedBox.expand(),
            ),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 100));
      final initial = tester.getTopLeft(find.byType(DaleFab));
      expect(initial.dx, greaterThan(600));
      expect(initial.dy, greaterThan(400));
      await tester.drag(
        find.byKey(const ValueKey('dale-drag-handle')),
        const Offset(-1000, -1000),
      );
      await tester.pump();
      final moved = tester.getTopLeft(find.byType(DaleFab));
      expect(moved.dx, greaterThanOrEqualTo(0));
      expect(moved.dy, greaterThanOrEqualTo(0));
      expect(moved.dx, lessThan(initial.dx));
      expect(find.text('Your LeadGenius guide'), findsNothing);
      await tester.tap(find.byType(DaleFab));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      final panel = find.byWidgetPredicate(
        (w) => w is Material && w.elevation == 16,
      );
      final rect = tester.getRect(panel);
      expect(rect.left, greaterThanOrEqualTo(0));
      expect(rect.top, greaterThanOrEqualTo(0));
      expect(rect.right, lessThanOrEqualTo(800));
      expect(rect.bottom, lessThanOrEqualTo(600));
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  testWidgets('Dale shows what it checked, opens the suggested tab and lists past chats', (tester) async {
    GoogleFonts.config.allowRuntimeFetching = false;
    final store = _Store();
    final controller = DaleController(
      ask: (_, _, _, _) async => const DaleReply(
        text: '6 leads need you.',
        links: [DaleLink('pipeline', 'Customer opportunities')],
        lookups: ['list_leads_needing_attention'],
        threadId: 5,
      ),
      store: store,
    );
    addTearDown(controller.dispose);
    int? openedTab;
    await tester.pumpWidget(MaterialApp(
      theme: buildLeadGeniusTheme(),
      home: Scaffold(
        floatingActionButton: DaleFab(currentScreen: 'home', controller: controller, onOpenTab: (t) => openedTab = t),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byType(DaleFab));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.enterText(find.byType(TextField), 'Which leads need me?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    expect(find.text('6 leads need you.'), findsOneWidget);
    expect(find.text('Checked leads needing attention'), findsOneWidget);
    expect(store.remembered, 5);
    await tester.tap(find.byTooltip('Past chats'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Which leads need me?'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('dale-thread-5')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    await tester.tap(find.byKey(const ValueKey('dale-link-pipeline')));
    await tester.pump(const Duration(milliseconds: 400));
    expect(openedTab, 2); // the Leads tab
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}

class _Store extends DaleHistoryStore {
  int? remembered;
  @override
  Future<int?> lastThread() async => null;
  @override
  Future<void> rememberThread(int? id) async => remembered = id;
  @override
  Future<List<DaleThreadSummary>?> threads() async =>
      [const DaleThreadSummary(id: 5, title: 'Which leads need me?', last: '6 leads need you.')];
  @override
  Future<List<DaleMessage>?> messages(int id) async => const [
        DaleMessage(fromUser: true, text: 'Which leads need me?'),
        DaleMessage(
          fromUser: false,
          text: '6 leads need you.',
          links: [DaleLink('pipeline', 'Customer opportunities')],
        ),
      ];
}
