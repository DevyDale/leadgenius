import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:leadgenius_mobile/screens/billing_screen.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/theme.dart';

// The server's catalogue shape (accounts/pricing.py catalog_payload).
Map<String, dynamic> _plan(String id, String label, int dollars, int? max,
        {bool popular = false, bool sales = false, String? includes, required List<String> features}) =>
    {
      'id': id, 'label': label, 'icon': 'fas fa-bolt', 'popular': popular, 'tagline': '$label tagline',
      'price': sales ? 'Custom' : 'A\$$dollars/mo', 'price_prefix': null,
      'price_amount': sales ? 'Custom' : 'A\$$dollars/mo',
      'price_month_display': sales ? 'Custom' : 'A\$$dollars/mo',
      'price_year_display': sales ? 'Custom' : 'A\$${dollars * 10}/yr',
      'price_year_monthly_display': sales ? null : 'A\$${(dollars * 10 / 12).toStringAsFixed(2)}/mo',
      'extra_location_display': max != null && max > 1 ? r'A$20/mo' : null,
      'min_locations': sales ? 21 : 1, 'max_locations': max,
      'ai_conversations_max': sales ? null : 750, 'team_seats_min': 1, 'team_seats_max': sales ? null : 2,
      'features': features, 'includes_label': includes, 'contact_sales': sales,
    };

final _plans = [
  _plan('starter', 'Starter', 49, 1, features: ['AI receptionist', 'Leads']),
  _plan('growth', 'Growth', 149, 7, popular: true, includes: 'Everything in Starter, plus',
      features: ['AI Sales Agent', 'Sales pipeline']),
  _plan('scale', 'Scale', 349, 20, includes: 'Everything in Growth, plus', features: ['Departments']),
  _plan('enterprise', 'Enterprise', 0, null, sales: true, includes: 'Everything in Scale, plus',
      features: ['Custom AI usage']),
];

Future<void> _render(WidgetTester tester, Map<String, dynamic> status, {double width = 390, double scale = 1}) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(MaterialApp(
    theme: buildLeadGeniusTheme(),
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(scale), disableAnimations: true),
      child: child!,
    ),
    home: BillingScreen(loadStatus: () async => BillingStatus.fromJson({...status, 'plans': _plans})),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => GoogleFonts.config.allowRuntimeFetching = false);

  for (final (width, scale) in [(320.0, 1.4), (390.0, 1.0)]) {
    testWidgets('Trial billing shows status, plans and the comparison at $width', (tester) async {
      await _render(tester, {
        'plan_display': 'Free Trial', 'is_trial': true, 'trial_days_left': 6,
        'trial_ends_at': '2026-12-17T15:09:19Z', 'trial_max_locations': 1, 'trial_max_bots': 1,
      }, width: width, scale: scale);
      expect(tester.takeException(), isNull);
      expect(find.text('Free trial'), findsOneWidget);
      expect(find.textContaining('6 days left'), findsOneWidget);
      expect(find.text('Choose a plan'), findsOneWidget);
      final list = find.descendant(of: find.byKey(const ValueKey('billing-list')), matching: find.byType(Scrollable)).first;
      await tester.scrollUntilVisible(find.text('Most popular'), 200, scrollable: list);
      expect(find.text('Most popular'), findsOneWidget);
      await tester.scrollUntilVisible(find.text('Contact sales'), 200, scrollable: list);
      await tester.scrollUntilVisible(find.text('Compare all features'), 80, scrollable: list);
      await tester.ensureVisible(find.text('Compare all features'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Compare all features'));
      await tester.pumpAndSettle();
      // A later plan includes every earlier plan's features.
      expect(find.text('Sales pipeline', skipOffstage: false), findsWidgets);
      expect(find.byIcon(Icons.check_rounded, skipOffstage: false), findsWidgets);
      expect(find.text('Your subscription'), findsNothing, reason: 'nothing to cancel on a trial');
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('Monthly or yearly: the cards show that period\'s price', (tester) async {
    await _render(tester, {'plan_display': 'Free Trial', 'is_trial': true, 'trial_days_left': 6});
    final list = find.descendant(of: find.byKey(const ValueKey('billing-list')), matching: find.byType(Scrollable)).first;
    await tester.scrollUntilVisible(find.byKey(const ValueKey('price-growth')), 200, scrollable: list);
    expect(find.text(r'A$149/mo'), findsOneWidget);
    await tester.ensureVisible(find.text('Yearly'));
    await tester.tap(find.text('Yearly'));
    await tester.pumpAndSettle();
    expect(find.text(r'A$124.17/mo'), findsOneWidget);
    expect(find.text(r'A$1490/yr billed yearly'), findsOneWidget);
    expect(find.text('CHOOSE GROWTH'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('A paying customer can upgrade, switch and open payment details', (tester) async {
    await _render(tester, {
      'plan': 'growth', 'plan_display': 'Growth', 'status': 'past_due', 'is_active_subscription': true,
      'location_count': 1, 'billing_interval': 'month', 'has_payment_details': true,
      'current_period_end': '2027-01-10T00:00:00Z',
    });
    expect(find.textContaining('last payment didn’t go through'), findsOneWidget);
    final list = find.descendant(of: find.byKey(const ValueKey('billing-list')), matching: find.byType(Scrollable)).first;
    await tester.scrollUntilVisible(find.text('Switch to Starter'), 200, scrollable: list);
    await tester.scrollUntilVisible(find.text('UPGRADE TO SCALE'), 200, scrollable: list);
    await tester.scrollUntilVisible(find.byKey(const Key('payment-details')), 200, scrollable: list);
    expect(tester.takeException(), isNull);
  });

  testWidgets('A paying customer sees renewal and can cancel', (tester) async {
    await _render(tester, {
      'plan': 'growth', 'plan_display': 'Growth', 'is_active_subscription': true, 'location_count': 3,
      'current_period_end': '2027-01-10T00:00:00Z',
    });
    expect(find.text('Growth plan'), findsOneWidget);
    expect(find.textContaining('Renews Jan 10, 2027'), findsOneWidget);
    expect(find.text('Current plan'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('Cancel subscription'), 200, scrollable: find.byType(Scrollable).first);
    await tester.ensureVisible(find.text('Cancel subscription'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel subscription'));
    await tester.pumpAndSettle();
    expect(find.text('Cancel subscription?'), findsOneWidget);
    await tester.tap(find.text('Keep plan'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  test('Account summary line says where the subscription stands', () {
    BillingStatus s(Map<String, dynamic> j) => BillingStatus.fromJson({...j, 'plans': []});
    expect(billingSummary(s({'is_trial': true, 'trial_days_left': 1, 'plan_display': 'Free Trial'})), 'Free trial · 1 day left');
    expect(billingSummary(s({'trial_expired': true})), 'Trial ended · choose a plan');
    expect(
      billingSummary(s({'is_active_subscription': true, 'cancel_at_period_end': true, 'plan_display': 'Scale',
          'current_period_end': '2027-02-01T12:00:00Z'})),
      'Scale · ends Feb 1, 2027',
    );
  });
}
