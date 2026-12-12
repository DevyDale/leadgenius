import 'package:flutter_test/flutter_test.dart';
import 'package:leadgenius_mobile/services/dale_guide.dart';

void main() {
  group('DaleGuide content', () {
    test('known screens have a non-empty welcome message', () {
      for (final screen in [
        'overview',
        'inbox',
        'leads',
        'workspace',
        'chatbots',
        'knowledge',
        'performance',
        'account',
      ]) {
        expect(DaleGuide.welcomeFor(screen), isNotEmpty, reason: screen);
      }
    });

    test('an unknown screen falls back honestly rather than guessing', () {
      final welcome = DaleGuide.welcomeFor('not_a_real_screen');
      expect(welcome, contains("Hi, I'm Dale"));
    });

    test('FAQ matching is case-insensitive and keyword-based', () {
      final reply = DaleGuide.replyFor(
        'What does NO CONTACT INFO mean?',
        'leads',
      );
      expect(reply, contains('escalated to a human'));
    });

    test('Dale greets naturally when Hi is sent as a message', () {
      final reply = DaleGuide.replyFor('Hi', 'overview');
      expect(reply, contains("Hi, I'm Dale"));
      expect(reply, contains('LeadGenius'));
    });

    test(
      'an unmatched question falls back to the current screen\'s welcome, not a guess',
      () {
        final reply = DaleGuide.replyFor(
          'do you know my revenue this month',
          'overview',
        );
        expect(
          reply,
          startsWith("I don't have a specific answer for that yet"),
        );
        expect(reply, contains(DaleGuide.welcomeFor('overview')));
      },
    );

    test('never claims to have analyzed the business\'s own data', () {
      // The whole point of this guide vs. the hidden Dale AI insights
      // feature: it must never sound like it inspected real business data.
      for (final screen in ['overview', 'leads', 'knowledge']) {
        final text = DaleGuide.welcomeFor(screen).toLowerCase();
        expect(text, isNot(contains("i've identified")));
        expect(text, isNot(contains('i found')));
        expect(text, isNot(contains('your data shows')));
      }
    });
  });

  group('DaleController', () {
    test('greets once per screen, not on every visit', () {
      final controller = DaleController();
      controller.visitScreen('overview');
      expect(controller.messages.length, 1);
      controller.visitScreen('overview');
      expect(controller.messages.length, 1); // still 1 - already seen

      controller.visitScreen('leads');
      expect(controller.messages.length, 2); // new screen -> new greeting
    });

    test('quickReplies reflects the current screen', () {
      final controller = DaleController();
      controller.visitScreen('leads');
      expect(controller.quickReplies, DaleGuide.quickRepliesFor('leads'));
      controller.visitScreen('account');
      expect(controller.quickReplies, DaleGuide.quickRepliesFor('account'));
    });

    test('send() appends a user message and a reply, in order', () async {
      // AI unavailable: the scripted answer is used.
      final controller = DaleController(ask: (_, _, _, _) async => null, store: _MemoryStore());
      controller.visitScreen('knowledge');
      final before = controller.messages.length;
      await controller.send('how long does learning take?');
      expect(controller.messages.length, before + 2);
      expect(controller.messages[before].fromUser, isTrue);
      expect(controller.messages[before].text, 'how long does learning take?');
      expect(controller.messages[before + 1].fromUser, isFalse);
      expect(controller.messages[before + 1].text, contains('under a minute'));
    });

    test('send() ignores a blank message', () async {
      final controller = DaleController(
        ask: (_, _, _, _) async => fail('no AI call'),
        store: _MemoryStore(),
      );
      controller.visitScreen('overview');
      final before = controller.messages.length;
      await controller.send('   ');
      expect(controller.messages.length, before);
    });

    test(
      'a typed question uses the AI guide reply, with screen and history',
      () async {
        String? askedScreen;
        List<DaleMessage>? askedHistory;
        final controller = DaleController(
          ask: (message, screen, history, thread) async {
            askedScreen = screen;
            askedHistory = history;
            return const DaleReply(
              text: 'Open Install and paste your website address.',
              links: [DaleLink('install', 'Website chat')],
              lookups: ['get_business_summary'],
              threadId: 7,
            );
          },
          store: _MemoryStore(),
        );
        controller.visitScreen('workspace');
        final sending = controller.send('how do I add the chat to my site?');
        expect(controller.thinking, isTrue);
        await sending;
        expect(controller.thinking, isFalse);
        expect(
          controller.messages.last.text,
          'Open Install and paste your website address.',
        );
        expect(askedScreen, 'workspace');
        expect(askedHistory!.length, 1); // the welcome, not the new question
        expect(controller.messages.last.links.single.page, 'install');
        expect(daleLookupText(controller.messages.last.lookups), 'your business summary');
        expect(controller.threadId, 7);
      },
    );

    test('the chat continues on the server and survives a deleted thread', () async {
      final threads = <int?>[];
      var gone = true;
      final store = _MemoryStore();
      final controller = DaleController(
        ask: (message, screen, history, thread) async {
          threads.add(thread);
          if (thread == 3 && gone) {
            gone = false;
            throw DaleThreadGone();
          }
          return DaleReply(text: 'ok', threadId: thread ?? 4);
        },
        store: store,
      );
      controller.threadId = 3;
      await controller.send('hello again');
      expect(threads, [3, null]); // deleted elsewhere: a new chat starts
      expect(controller.threadId, 4);
      expect(store.remembered, 4);
      await controller.send('and more');
      expect(threads.last, 4);
    });

    test('opening Dale picks up the last chat, and new chat starts fresh', () async {
      final store = _MemoryStore()
        ..remembered = 9
        ..saved = {
          9: const [
            DaleMessage(fromUser: true, text: 'Which leads need me?'),
            DaleMessage(fromUser: false, text: ''),
          ],
        };
      final controller = DaleController(ask: (_, _, _, _) async => null, store: store);
      controller.visitScreen('overview');
      await controller.restoreLastChat();
      expect(controller.threadId, 9);
      expect(controller.messages.map((m) => m.text), ['Which leads need me?', '']);
      controller.newChat();
      expect(controller.threadId, isNull);
      expect(store.remembered, isNull);
      expect(controller.messages.single.fromUser, isFalse);
    });

    test('history lists, opens and deletes chats', () async {
      final store = _MemoryStore()
        ..saved = {
          1: const [DaleMessage(fromUser: true, text: 'first')],
          2: const [DaleMessage(fromUser: true, text: 'second')],
        };
      final controller = DaleController(ask: (_, _, _, _) async => null, store: store);
      await controller.loadThreads();
      expect(controller.threads!.map((t) => t.id), [1, 2]);
      expect(await controller.openThread(2), isTrue);
      expect(controller.messages.single.text, 'second');
      await controller.deleteThread(2);
      expect(controller.threads!.map((t) => t.id), [1]);
      expect(controller.threadId, isNull); // the open chat was deleted
      await controller.deleteAll();
      expect(controller.threads, isEmpty);
      expect(store.saved, isEmpty);
    });
  });
}


class _MemoryStore extends DaleHistoryStore {
  int? remembered;
  Map<int, List<DaleMessage>> saved = {};

  @override
  Future<int?> lastThread() async => remembered;

  @override
  Future<void> rememberThread(int? id) async => remembered = id;

  @override
  Future<List<DaleThreadSummary>?> threads() async => [
    for (final e in saved.entries) DaleThreadSummary(id: e.key, title: e.value.first.text),
  ];

  @override
  Future<List<DaleMessage>?> messages(int id) async => saved[id];

  @override
  Future<bool> delete([int? id]) async {
    id == null ? saved.clear() : saved.remove(id);
    return true;
  }
}
