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
      final controller = DaleController(ask: (_, _, _) async => null);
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
        ask: (_, _, _) async => fail('no AI call'),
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
          ask: (message, screen, history) async {
            askedScreen = screen;
            askedHistory = history;
            return 'Open Install and paste your website address.';
          },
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
      },
    );

    test(
      'quick replies answer instantly from the script without the AI',
      () async {
        final controller = DaleController(
          ask: (_, _, _) async => fail('no AI call'),
        );
        controller.visitScreen('knowledge');
        final quick = controller.quickReplies.first;
        await controller.send(quick);
        expect(
          controller.messages.last.text,
          DaleGuide.replyFor(quick, 'knowledge'),
        );
      },
    );
  });
}
