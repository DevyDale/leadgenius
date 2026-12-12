// The product guide in the app: cards drawn from the server's structured
// answers, the Dale panel's home view and badge from the real setup
// progress, "show me" switching to the right tab, and the spotlight
// pointing at a real widget (or saying honestly that it can't see it).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:leadgenius_mobile/services/dale_guide.dart';
import 'package:leadgenius_mobile/services/guide.dart';
import 'package:leadgenius_mobile/services/navigation.dart';
import 'package:leadgenius_mobile/theme.dart';
import 'package:leadgenius_mobile/widgets/dale_fab.dart';
import 'package:leadgenius_mobile/widgets/guide_cards.dart';
import 'package:leadgenius_mobile/widgets/page_help.dart';

GuideJson _progress({int done = 4}) => {
  'business_id': 66,
  'done': done,
  'total': 7,
  'complete': done == 7,
  'steps': [
    for (final (i, id) in [
      'business_profile',
      'business_info',
      'opening_hours',
      'personality',
      'go_live',
      'website',
      'first_conversation',
    ].indexed)
      {
        'id': id,
        'label': 'Step $id',
        'feature': 'knowledge',
        'page': 'knowledge',
        'section': '',
        'anchor': 'knowledge.add',
        'done': i < done,
        'detail': 'Detail for $id',
        'can_do': true,
      },
  ],
};

GuideJson _context() => {
  'business': {'id': 66, 'name': 'Sheena Dentals', 'status': 'DRAFT', 'industry': 'dental'},
  'role': 'OWNER',
  'can_manage': true,
  'progress': _progress(),
  'recommendations': [
    {
      'id': 'setup:go_live',
      'kind': 'setup',
      'priority': 10,
      'title': 'Next setup step: Turn it on',
      'detail': 'Customers get answers once it is on.',
      'why': '4 of 7 setup steps are done.',
      'action': {'type': 'walkthrough', 'id': 'setup_assistant', 'label': 'Guide me'},
    },
  ],
  'page': {
    'type': 'feature',
    'id': 'home',
    'title': 'Home',
    'what': 'Today at a glance.',
    'why': '',
    'how': [],
    'notes': [],
    'show': {'type': 'navigate', 'page': 'home', 'anchor': 'home.attention', 'label': 'Show me'},
  },
  'walkthroughs': [],
  'actions': [],
  'state': {'proactive': true, 'active_walkthrough': {}, 'dismissed': {}},
};

GuideCardHost _host({void Function(String)? ask}) => GuideCardHost(
  businessId: 66,
  close: () {},
  say: (_, {cards = const []}) {},
  ask: ask ?? (_) {},
);

Widget _app(Widget child) => MaterialApp(
  navigatorKey: AppNavigator.key,
  theme: buildLeadGeniusTheme(),
  home: Scaffold(body: SingleChildScrollView(child: child)),
);

void main() {
  setUp(() => GoogleFonts.config.allowRuntimeFetching = false);
  tearDown(() {
    GuideContext.instance
      ..loader = GuideApi.context
      ..data = null;
    GuideSpotlight.instance.close();
  });

  testWidgets('the progress card shows real steps and what is left', (tester) async {
    await tester.pumpWidget(_app(GuideCard({'type': 'progress', ..._progress()}, host: _host())));
    expect(find.text('4 of 7'), findsOneWidget);
    expect(find.text('Step go_live'), findsOneWidget);
    expect(find.text('Detail for go_live'), findsOneWidget); // detail only for steps not done
    expect(find.text('Detail for business_profile'), findsNothing);
    expect(find.byIcon(Icons.check_circle_rounded), findsNWidgets(4));
  });

  testWidgets('a diagnosis lists each check with its fix', (tester) async {
    await tester.pumpWidget(_app(GuideCard({
      'type': 'diagnosis',
      'verdict': 'fail',
      'summary': 'Your receptionist is not turned on yet.',
      'checks': [
        {
          'id': 'status',
          'label': 'Turned on',
          'status': 'fail',
          'detail': 'Not turned on yet.',
          'fix': {'type': 'navigate', 'page': 'install', 'label': 'Open Website chat'},
          'action': {'type': 'action', 'id': 'go_live', 'label': 'Turn it on', 'confirm': 'Sure?', 'path': '/x'},
        },
        {'id': 'limit', 'label': 'Plan allowance', 'status': 'ok', 'detail': 'Room left.', 'fix': null, 'action': null},
      ],
    }, host: _host())));
    expect(find.text('Health check'), findsOneWidget);
    expect(find.text('Turned on'), findsOneWidget);
    expect(find.text('Turn it on'), findsOneWidget);
    expect(find.text('Open Website chat'), findsOneWidget);
    expect(find.byIcon(Icons.cancel_rounded), findsOneWidget);
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
  });

  testWidgets('a walkthrough a member cannot start shows no start button', (tester) async {
    final card = {
      'type': 'walkthrough',
      'id': 'setup_assistant',
      'title': 'Set up your AI receptionist',
      'summary': 'Five steps.',
      'steps': [
        {'title': 'Tell it about your business', 'done': true},
        {'title': 'Turn it on', 'done': false},
      ],
    };
    await tester.pumpWidget(_app(GuideCard({...card, 'startable': false}, host: _host())));
    expect(find.text('Turn it on'), findsOneWidget);
    expect(find.text('Start walkthrough'), findsNothing);
    await tester.pumpWidget(_app(GuideCard({...card, 'startable': true}, host: _host())));
    expect(find.text('Start walkthrough'), findsOneWidget);
  });

  testWidgets('a compact feature card can ask Dale to explain it', (tester) async {
    String? asked;
    await tester.pumpWidget(_app(GuideCard({
      'type': 'compare',
      'items': [
        {'type': 'feature', 'id': 'inbox', 'title': 'Inbox', 'what': 'Chats.', 'how': [], 'notes': []},
        {'type': 'feature', 'id': 'customers', 'title': 'Customers', 'what': 'People.', 'how': [], 'notes': []},
      ],
    }, host: _host(ask: (q) => asked = q))));
    expect(find.text('Inbox'), findsOneWidget);
    await tester.tap(find.widgetWithText(ActionChip, 'Explain').first);
    expect(asked, 'What is Inbox?');
  });

  testWidgets('Dale shows setup progress, suggestions and a badge from the context', (tester) async {
    GuideContext.instance.loader = (_, _) async => _context();
    final controller = DaleController(ask: (_, _, _, _) async => null, store: _Store());
    addTearDown(controller.dispose);
    await tester.pumpWidget(MaterialApp(
      theme: buildLeadGeniusTheme(),
      home: Scaffold(floatingActionButton: DaleFab(currentScreen: 'home', controller: controller)),
    ));
    await tester.pump(const Duration(milliseconds: 2600)); // the first, delayed load
    expect(find.byKey(const ValueKey('dale-setup-badge')), findsOneWidget);
    expect(find.text('2'), findsOneWidget); // go_live and website; the first chat is the customer's doing
    await tester.tap(find.byType(DaleFab));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byKey(const ValueKey('dale-guide-home')), findsOneWidget);
    expect(find.text('4 of 7'), findsOneWidget);
    expect(find.text('Next setup step: Turn it on'), findsOneWidget);
    expect(find.text('You’re on Home'.toUpperCase()), findsOneWidget);
    expect(find.text('What should I do next?'), findsOneWidget);
    // "Ask me": a 2-column grid of even tiles (4 questions, like the web).
    final tiles = find.byWidgetPredicate((w) => w is InkWell && '${w.key}'.contains('dale-ask-'));
    expect(tiles, findsNWidgets(4));
    final a = tester.getRect(tiles.at(0)), b = tester.getRect(tiles.at(1)), c = tester.getRect(tiles.at(2));
    expect(a.top, b.top);
    expect(a.width, closeTo(b.width, .5));
    expect(c.top, greaterThan(a.top));
    expect(c.left, a.left);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('no badge when suggestions are switched off', (tester) async {
    GuideContext.instance.loader = (_, _) async => {
      ..._context(),
      'state': {'proactive': false},
    };
    await GuideContext.instance.load(66, 'home');
    expect(GuideContext.instance.badge, 0);
    GuideContext.instance.loader = (_, _) async => {..._context(), 'progress': _progress(done: 7)};
    await GuideContext.instance.load(66, 'home');
    expect(GuideContext.instance.badge, 0);
  });

  testWidgets('a "show me" answer takes the user to the right tab', (tester) async {
    final controller = DaleController(
      ask: (_, _, _, _) async => const DaleReply(
        text: 'It’s on Customer opportunities. I’ll take you there.',
        cards: [
          {'type': 'navigate', 'feature': 'pipeline', 'page': 'pipeline', 'section': '', 'anchor': '', 'label': 'Show me', 'auto': true},
        ],
        source: 'facts',
      ),
      store: _Store(),
    );
    addTearDown(controller.dispose);
    int? openedTab;
    await tester.pumpWidget(MaterialApp(
      navigatorKey: AppNavigator.key,
      theme: buildLeadGeniusTheme(),
      home: Scaffold(
        floatingActionButton: DaleFab(currentScreen: 'home', controller: controller, onOpenTab: (t) => openedTab = t),
      ),
    ));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byType(DaleFab));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    await tester.enterText(find.byType(TextField), 'Where do I see my leads?');
    await tester.tap(find.byIcon(Icons.send_rounded));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    expect(openedTab, 2); // Leads
    expect(find.text('Helpful?'), findsNothing); // the panel closed to show the screen
    GuideSpotlight.instance.close();
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('the spotlight points at a real widget, or says it cannot see it', (tester) async {
    await tester.pumpWidget(MaterialApp(
      navigatorKey: AppNavigator.key,
      theme: buildLeadGeniusTheme(),
      home: Scaffold(
        body: Center(
          child: GuideTarget('knowledge.add', child: FilledButton(onPressed: () {}, child: const Text('Add information'))),
        ),
      ),
    ));
    final shown = GuideSpotlight.instance.showMe(
      {'page': 'nowhere', 'anchor': 'knowledge.add'},
      title: 'Add information',
      body: 'Press this.',
    );
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    await shown;
    expect(find.byKey(const ValueKey('guide-spot-card')), findsOneWidget);
    expect(find.text('Press this.'), findsOneWidget);
    expect(GuideSpotlight.instance.missing, isFalse);
    expect(find.textContaining('can’t see this'), findsNothing);
    await tester.tap(find.text('Got it'));
    await tester.pump();
    expect(find.byKey(const ValueKey('guide-spot-card')), findsNothing);

    final missing = GuideSpotlight.instance.showMe({'page': 'nowhere', 'anchor': 'billing.plans'}, title: 'Plans');
    for (var i = 0; i < 45; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    await missing;
    await tester.pump();
    expect(GuideSpotlight.instance.missing, isTrue);
    expect(find.textContaining('can’t see this'), findsOneWidget);
    GuideSpotlight.instance.close();
    await tester.pump();
  });
  _moreTests();
}


void _moreTests() {
  testWidgets('"Show me" switches tab, then the screen that owns the page opens it', (tester) async {
    int? tab;
    String? opened;
    void opener(String section) => opened = 'customers:$section';
    GuideRouter.instance
      ..openTab = ((t) => tab = t)
      ..register('customers', opener);
    addTearDown(() => GuideRouter.instance.unregister('customers', opener));
    await tester.runAsync(() => GuideRouter.instance.go({'page': 'customers', 'section': ''}));
    expect(tab, 2); // Leads
    expect(opened, 'customers:');
  });

  testWidgets('the ? sheet points at the page\'s real element and offers the tour only when startable', (tester) async {
    GuideContext.instance.data = {
      'walkthroughs': [
        {'id': 'inbox_tour', 'startable': true},
      ],
    };
    await tester.pumpWidget(MaterialApp(
      navigatorKey: AppNavigator.key,
      theme: buildLeadGeniusTheme(),
      home: Scaffold(
        appBar: AppBar(actions: const [PageHelpButton('inbox')]),
        body: const GuideTarget('inbox.list', child: SizedBox(width: 200, height: 80)),
      ),
    ));
    await tester.tap(find.byTooltip('How this page works'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('page-help-walk')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('page-help-point')));
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 150));
    }
    expect(find.byKey(const ValueKey('guide-spot-card')), findsOneWidget);
    expect(GuideSpotlight.instance.missing, isFalse);
    GuideSpotlight.instance.close();
    await tester.pump();

    // A member (not startable): no tour button.
    GuideContext.instance.data = {
      'walkthroughs': [
        {'id': 'setup_assistant', 'startable': false},
      ],
    };
    await tester.pumpWidget(MaterialApp(
      theme: buildLeadGeniusTheme(),
      home: Scaffold(appBar: AppBar(actions: const [PageHelpButton('business')])),
    ));
    await tester.tap(find.byTooltip('How this page works'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('page-help-walk')), findsNothing);
    expect(find.byKey(const ValueKey('page-help-point')), findsNothing);
  });
}

class _Store extends DaleHistoryStore {
  @override
  Future<int?> lastThread() async => null;
  @override
  Future<void> rememberThread(int? id) async {}
}
