import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:leadgenius_mobile/main.dart';
import 'package:leadgenius_mobile/screens/splash_screen.dart';

void main() {
  testWidgets('App starts at welcome and disposes its transition timer', (
    tester,
  ) async {
    await tester.pumpWidget(const LeadGeniusApp());
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(SplashScreen), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 3));
    expect(tester.takeException(), isNull);
  });
}
