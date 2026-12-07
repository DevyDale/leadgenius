// Dale: the in-app LeadGenius guide, the same as the web dashboard's.
// Typed questions go to the AI guide (POST /api/receptionist/guide/,
// backend receptionist/dale_guide.py), which answers only from a curated
// product guide and cannot see the account's data. Quick replies, and any
// question the AI can't answer (offline, every provider down), use the
// fixed, reviewed script below (receptionist.html's DALE_GUIDES/DALE_FAQ/
// daleReplyFor), matched by screen + keywords, so Dale always replies. It never claims to have looked at the
// business's own data (that's what the hidden Dale AI insights feature was
// pulled from exposure over - canned "I've analysed..." responses are
// dangerous when nothing was actually analysed). If nothing matches, Dale
// says so honestly instead of guessing.
//
// This file is UI-framework-agnostic on purpose (only
// package:flutter/foundation.dart for ChangeNotifier, same as
// state/app_state.dart) - it owns the content and the conversation state,
// not how it's drawn. Wire DaleController up to whatever widget (FAB, chat
// sheet, etc.) the UI layer builds; nothing here assumes a particular
// screen design.
//
// Screen keys match this app's actual tabs/screens (home_shell.dart's
// _tabs, and workspace_screen.dart's sub-screens) - NOT the web
// dashboard's page names, which don't map 1:1 onto this app's more
// consolidated mobile navigation:
//   overview    - FeedScreen (Overview tab)
//   inbox       - TakeoverScreen (Inbox tab)
//   leads       - LeadsScreen (Leads tab)
//   workspace   - WorkspaceScreen (Workspace tab, the hub)
//   chatbots    - ChatbotScreen (inside Workspace)
//   knowledge   - KnowledgeScreen (inside Workspace)
//   performance - PerformanceScreen (inside Workspace)
//   account     - SettingsScreen (Account tab)
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'session.dart';

/// Asks the AI guide. Returns null when it can't answer, so the caller
/// uses the scripted reply.
typedef DaleAsk =
    Future<String?> Function(
      String message,
      String screen,
      List<DaleMessage> history,
    );

// This app's screen keys mapped to the web dashboard's page ids, which the
// backend guide uses to know where the user is.
const Map<String, String> _webPage = {
  'overview': 'home',
  'inbox': 'inbox',
  'leads': 'pipeline',
  'workspace': 'home',
  'chatbots': 'chatbot',
  'knowledge': 'knowledge',
  'performance': 'performance',
  'account': 'settings',
};

Future<String?> askDaleGuide(
  String message,
  String screen,
  List<DaleMessage> history,
) async {
  try {
    final token = await Session.instance.currentToken();
    if (token == null) return null;
    final res = await http
        .post(
          Uri.parse('${ApiClient.baseUrl}/api/receptionist/guide/'),
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Token $token',
          },
          body: jsonEncode({
            'message': message,
            'page': _webPage[screen] ?? 'home',
            'history': [
              for (final m in history)
                {'role': m.fromUser ? 'user' : 'dale', 'text': m.text},
            ],
          }),
        )
        .timeout(const Duration(seconds: 15));
    if (res.statusCode != 200) return null;
    final data = jsonDecode(res.body);
    final reply = data is Map ? data['reply'] : null;
    return reply is String && reply.trim().isNotEmpty ? reply.trim() : null;
  } catch (_) {
    return null;
  }
}

class DaleMessage {
  final bool fromUser;
  final String text;
  const DaleMessage({required this.fromUser, required this.text});
}

class _DaleScreenGuide {
  final String welcome;
  final List<String> quickReplies;
  const _DaleScreenGuide({required this.welcome, this.quickReplies = const []});
}

class _DaleFaqEntry {
  final List<String> keywords;
  final String answer;
  const _DaleFaqEntry(this.keywords, this.answer);
}

class DaleGuide {
  DaleGuide._();

  static const Map<String, _DaleScreenGuide> _screens = {
    'overview': _DaleScreenGuide(
      welcome:
          "This is Overview - your stats across every business you manage, plus a feed of conversations ranked by urgency so you can see what needs attention first.",
      quickReplies: [
        'What counts as a conversation?',
        'How is conversion rate calculated?',
      ],
    ),
    'inbox': _DaleScreenGuide(
      welcome:
          "Inbox is every conversation that's still open - active or escalated to a human. Tap one to take it over and reply yourself, any time.",
      quickReplies: ['What does "escalated" mean?'],
    ),
    'leads': _DaleScreenGuide(
      welcome:
          "Leads is your pipeline - every lead your chatbot has captured, with its stage (New, Qualified, Booked, Won, Lost) and urgency. Tap one to update its stage or deal value.",
      quickReplies: [
        'What does "No contact info" mean?',
        'How do I change a lead\'s stage?',
      ],
    ),
    'workspace': _DaleScreenGuide(
      welcome:
          "Workspace is where you build and tune your receptionists - Chatbots for personas and tone, Knowledge base for what they actually know, and Business performance for the numbers.",
      quickReplies: ['How does crawling work?', "What's a knowledge gap?"],
    ),
    'chatbots': _DaleScreenGuide(
      welcome:
          "Chatbots is where you name your bot and set its tone - Friendly, Professional, Casual, or Formal - plus a custom greeting if you want one.",
      quickReplies: ['How do I change the bot\'s tone?'],
    ),
    'knowledge': _DaleScreenGuide(
      welcome:
          "Knowledge base is what your chatbot actually knows. Learning a website can take up to a minute - you'll see it update live. Knowledge gaps are real questions visitors asked that your site doesn't answer yet.",
      quickReplies: [
        'How long does learning take?',
        "What's a knowledge gap?",
        'Why did my crawl fail?',
      ],
    ),
    'performance': _DaleScreenGuide(
      welcome:
          "Business performance shows this business's own stats - conversations, leads, and how they're converting - separate from the combined Overview numbers.",
      quickReplies: ['How is conversion rate calculated?'],
    ),
    'account': _DaleScreenGuide(
      welcome:
          "Account covers your password, active sessions, team, push-notification thresholds, and billing. Invite teammates here - they get access to every business in this workspace.",
      quickReplies: [
        'How do I invite a teammate?',
        'What happens when my trial ends?',
      ],
    ),
  };

  static const _DaleScreenGuide _fallback = _DaleScreenGuide(
    welcome:
        "Hi, I'm Dale - ask me how anything in LeadGenius works, or pick a quick question below.",
    quickReplies: ['What does LeadGenius do?'],
  );

  // Keyword-matched, not AI-generated - every answer here is a fixed,
  // reviewed fact about the product, so Dale can never confidently state
  // something false about how LeadGenius works. First match wins.
  static const List<_DaleFaqEntry> _faq = [
    _DaleFaqEntry(
      ['crawl', 'learn', 'learning', 'how long'],
      "Crawling fetches up to 8 pages from the business's website, usually finishing in under a minute. The button shows \"Learning…\" the whole time, and you'll see a success or error message the moment it's done - no need to refresh.",
    ),
    _DaleFaqEntry(
      ['knowledge gap'],
      "A knowledge gap is a real question a visitor asked that your knowledge base couldn't confidently answer. They're grouped by topic, so if 10 people ask about weekend hours in different words, that's one gap, not ten. Mark one resolved once you've updated your site or knowledge.",
    ),
    _DaleFaqEntry(
      ['no contact info', 'contact info'],
      "That badge means the conversation escalated to a human before the visitor gave their name, email, or phone. The conversation itself is still there - open it to see what they actually asked, in case you want to follow up another way.",
    ),
    _DaleFaqEntry(
      ['crawl fail', 'crawl error', 'failed'],
      "A crawl fails if the site couldn't be reached, doesn't return normal HTML, or times out. The exact reason shows next to the crawl button - it's safe to just try again once you've fixed whatever it reported.",
    ),
    _DaleFaqEntry(
      ['tone', 'personality', 'greeting'],
      "Open a bot in Chatbots, pick a tone (Friendly, Professional, Casual, or Formal), and write a custom greeting if you want one. Nothing goes live until you save it.",
    ),
    _DaleFaqEntry(
      ['escalated', 'escalation'],
      "A conversation is handed to your team when the customer asks for a person. The AI stops replying until someone takes over from Inbox. Questions the AI can't answer don't stop the chat: it tells the customer it has passed the question on, and it shows up as a knowledge gap.",
    ),
    _DaleFaqEntry(
      ['invite', 'teammate', 'team member', 'member'],
      "Account → Team → Invite. Once they accept, what they can see and change depends on the role and access you give them.",
    ),
    _DaleFaqEntry(
      ['trial', 'plan', 'upgrade', 'pricing'],
      "Check Account → Billing for your current plan and what each tier includes. I can't tell you what happens to your specific account without you checking there - I don't have access to your billing details from here.",
    ),
    _DaleFaqEntry(
      ['conversion rate', 'convert'],
      "Conversion rate is captured leads divided by total conversations, as a percentage - it's a simple count, not an estimate of revenue or deal value.",
    ),
    _DaleFaqEntry(
      ['change', 'stage', 'update lead'],
      "Open a lead from the Leads tab and update its stage or deal value - name, email, phone, and notes are extracted automatically from the conversation and stay read-only.",
    ),
    _DaleFaqEntry(
      ['what does leadgenius do', 'what is leadgenius', 'what can you do'],
      "LeadGenius crawls a business's website to learn about it, gives them an AI chatbot that answers visitor questions from that real content, captures leads when someone wants to be contacted, and tracks them through to follow-up. I'm just the guide to the product, not the chatbot itself.",
    ),
  ];

  static String welcomeFor(String screen) =>
      (_screens[screen] ?? _fallback).welcome;

  static List<String> quickRepliesFor(String screen) =>
      (_screens[screen] ?? _fallback).quickReplies;

  static String replyFor(String userText, String screen) {
    final lower = userText.toLowerCase();
    final greetingWords = lower
        .replaceAll(RegExp(r'[^\w\s]'), ' ')
        .trim()
        .split(RegExp(r'\s+'))
        .toSet();
    const greetingVocabulary = {
      'hi',
      'hii',
      'hey',
      'heya',
      'hello',
      'hiya',
      'howdy',
      'yo',
      'there',
      'dale',
      'good',
      'morning',
      'afternoon',
      'evening',
      'day',
    };
    if (greetingWords.isNotEmpty &&
        greetingWords.every(greetingVocabulary.contains)) {
      return "Hi, I'm Dale. I can explain how to use LeadGenius, or help you find the right part of this screen.";
    }
    for (final entry in _faq) {
      if (entry.keywords.any(lower.contains)) return entry.answer;
    }
    return "I don't have a specific answer for that yet - here's what this screen does: ${welcomeFor(screen)}";
  }
}

/// Optional conversation-state wrapper around [DaleGuide]'s pure content
/// functions - same role as state/app_state.dart's AppState: plain
/// ChangeNotifier, no widget code, wire it into Provider (or just
/// instantiate it directly) from whatever UI consumes it.
class DaleController extends ChangeNotifier {
  DaleController({DaleAsk? ask}) : _ask = ask ?? askDaleGuide;

  final DaleAsk _ask;
  final List<DaleMessage> messages = [];

  /// True while waiting for the AI guide; the UI shows a typing indicator.
  bool thinking = false;
  final Set<String> _seenScreens = {};
  String currentScreen = 'overview';

  List<String> get quickReplies => DaleGuide.quickRepliesFor(currentScreen);

  /// Call when the guide is opened, or whenever the active screen changes
  /// while it's open - greets once per screen per session, same as the web
  /// dashboard's Dale.
  void visitScreen(String screen) {
    currentScreen = screen;
    if (_seenScreens.add(screen)) {
      messages.add(
        DaleMessage(fromUser: false, text: DaleGuide.welcomeFor(screen)),
      );
    }
    notifyListeners();
  }

  /// Quick replies have reviewed answers and stay instant; typed questions
  /// go to the AI guide, falling back to the scripted reply.
  Future<void> send(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty || thinking) return;
    final history = messages.length > 6
        ? messages.sublist(messages.length - 6)
        : List<DaleMessage>.of(messages);
    final screen = currentScreen;
    messages.add(DaleMessage(fromUser: true, text: trimmed));
    String? reply;
    if (quickReplies.contains(trimmed)) {
      reply = DaleGuide.replyFor(trimmed, screen);
    } else {
      thinking = true;
      notifyListeners();
      reply = await _ask(trimmed, screen, history);
      thinking = false;
    }
    messages.add(
      DaleMessage(
        fromUser: false,
        text: reply ?? DaleGuide.replyFor(trimmed, screen),
      ),
    );
    notifyListeners();
  }
}
