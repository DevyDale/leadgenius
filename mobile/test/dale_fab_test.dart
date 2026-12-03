import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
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
}
