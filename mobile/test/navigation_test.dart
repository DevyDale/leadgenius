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
      destinations: const [(label: 'Overview', icon: Icons.home_outlined), (label: 'Inbox', icon: Icons.chat_outlined), (label: 'Leads', icon: Icons.bar_chart), (label: 'Workspace', icon: Icons.grid_view), (label: 'Account', icon: Icons.person_outline)],
    )))));
    for (final label in ['Overview', 'Inbox', 'Leads', 'Workspace', 'Account']) {
      await tester.tap(find.byTooltip(label));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    }
    expect(selected, 4);
  });
}
