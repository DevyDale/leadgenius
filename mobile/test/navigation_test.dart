import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:leadgenius_mobile/widgets/floating_navigation.dart';

void main() {
  testWidgets('Floating navigation fits a small phone and selects every tab', (tester) async {
    tester.view.physicalSize = const Size(320, 700);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    var selected = 0;
    await tester.pumpWidget(MaterialApp(home: StatefulBuilder(builder: (context, update) => Scaffold(bottomNavigationBar: FloatingNavigation(
      selectedIndex: selected, onSelected: (i) => update(() => selected = i),
      destinations: const [(label: 'Home', icon: Icons.home_outlined), (label: 'Inbox', icon: Icons.chat_outlined), (label: 'Leads', icon: Icons.bar_chart), (label: 'Business', icon: Icons.grid_view), (label: 'Account', icon: Icons.person_outline)],
    )))));
    for (final label in ['Home', 'Inbox', 'Leads', 'Business', 'Account']) {
      await tester.tap(find.byTooltip(label));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
    expect(selected, 4);
    // A screen reader hears each tab's name once, as a button.
    final handle = tester.ensureSemantics();
    final node = tester.getSemantics(find.bySemanticsLabel('Inbox'));
    expect(node.label, 'Inbox');
    expect(node.flagsCollection.isButton, isTrue);
    handle.dispose();
  });
}
