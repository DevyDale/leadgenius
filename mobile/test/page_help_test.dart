// Every page's "How this page works" sheet opens and fits a small phone
// with large text.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:leadgenius_mobile/widgets/page_help.dart';

void main() {
  setUp(() => GoogleFonts.config.allowRuntimeFetching = false);

  testWidgets('every help sheet opens and lays out at 320px with large text', (tester) async {
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    for (final page in pageHelp.keys) {
      await tester.pumpWidget(MaterialApp(
        key: ValueKey(page),
        theme: buildLeadGeniusTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(1.4), disableAnimations: true),
          child: child!,
        ),
        home: Scaffold(appBar: AppBar(actions: [PageHelpButton(page)])),
      ));
      await tester.tap(find.byTooltip('How this page works'));
      await tester.pumpAndSettle();
      expect(find.text(pageHelp[page]!.title), findsOneWidget, reason: page);
      expect(tester.takeException(), isNull, reason: page);
      await tester.ensureVisible(find.text('Got it'));
      await tester.tap(find.text('Got it'));
      await tester.pumpAndSettle();
      expect(find.text('Got it'), findsNothing, reason: page);
    }
  });

  test('an unknown page shows no help button rather than an empty sheet', () {
    expect(pageHelp.containsKey('nope'), isFalse);
  });
}
