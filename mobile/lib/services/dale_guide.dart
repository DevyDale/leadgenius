// Dale: the in-app LeadGenius guide, the same as the web dashboard's.
// Every question goes to the guide (POST /api/receptionist/guide/, backend
// receptionist/dale_guide.py). Dale answers from a curated product guide
// plus the selected business's own records, which it can look up with
// read-only tools on the server (it never changes anything). Each chat is
// saved on the server for this user, so Dale's history is the same on the
// web and in the app (GET/DELETE /api/receptionist/guide/threads/). When the
// AI can't answer (offline, every provider down) the fixed, reviewed script
// below (receptionist.html's DALE_GUIDES/DALE_FAQ/daleReplyFor) answers,
// matched by screen + keywords, so Dale always replies. The script never
// claims to have looked at the business's data.
//
// This file is UI-framework-agnostic on purpose (only
// package:flutter/foundation.dart for ChangeNotifier) - it owns the content
// and the conversation state, not how it's drawn (widgets/dale_fab.dart).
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
import 'package:shared_preferences/shared_preferences.dart';

import 'api_client.dart';
import 'session.dart';

/// A page Dale suggests opening (web page id + its menu name).
class DaleLink {
  final String page;
  final String label;
  const DaleLink(this.page, this.label);
}

/// One answer from the guide.
class DaleReply {
  final String? text; // null: the AI could not answer; use the script
  final List<DaleLink> links;
  final List<String> lookups;
  final int? threadId;

  /// Structured guide cards (progress, diagnosis, walkthrough, ...), see
  /// widgets/guide_cards.dart.
  final List<Map<String, dynamic>> cards;

  /// 'facts' (answered from the account's real state), 'ai' or 'instant'.
  final String source;
  const DaleReply({
    this.text,
    this.links = const [],
    this.lookups = const [],
    this.threadId,
    this.cards = const [],
    this.source = '',
  });
}

/// A saved chat in the history list.
class DaleThreadSummary {
  final int id;
  final String title;
  final String last;
  final DateTime? updatedAt;
  const DaleThreadSummary({
    required this.id,
    required this.title,
    this.last = '',
    this.updatedAt,
  });
}

/// Thrown by [DaleApi.ask] when the saved chat no longer exists.
class DaleThreadGone implements Exception {}

/// Asks the guide. Returns a reply with null text when it can't answer, so
/// the caller uses the scripted reply.
typedef DaleAsk =
    Future<DaleReply?> Function(
      String message,
      String screen,
      List<DaleMessage> history,
      int? threadId,
    );

// This app's screen keys mapped to the web dashboard's page ids, which the
// backend guide uses to know where the user is.
const Map<String, String> _webPage = {
  'overview': 'home',
  'inbox': 'inbox',
  'leads': 'pipeline',
  'home': 'home',
  'workspace': 'home',
  'business': 'chatbot',
  'chatbots': 'chatbot',
  'knowledge': 'knowledge',
  'performance': 'performance',
  'account': 'settings',
};

/// The web page id the guide uses for one of this app's screens.
String daleWebPage(String screen) => _webPage[screen] ?? 'home';

/// The business the person is looking at, so Dale can see what is going on
/// in it (the server checks they can see it). Set by the Dale button.
int? daleBusinessId;

List<DaleLink> _links(Object? raw) => [
  if (raw is List)
    for (final l in raw)
      if (l is Map && l['page'] is String)
        DaleLink(l['page'] as String, '${l['label'] ?? l['page']}'),
];

List<String> _strings(Object? raw) => [
  if (raw is List)
    for (final x in raw)
      if (x is String) x,
];

List<Map<String, dynamic>> daleCards(Object? raw) => [
  if (raw is List)
    for (final c in raw)
      if (c is Map && c['type'] is String) Map<String, dynamic>.from(c),
];

Future<Map<String, String>?> _headers() async {
  final token = await Session.instance.currentToken();
  if (token == null) return null;
  return {'Content-Type': 'application/json', 'Authorization': 'Token $token'};
}

Uri _guide([String path = '']) =>
    Uri.parse('${ApiClient.baseUrl}/api/receptionist/guide/$path');

Future<DaleReply?> askDaleGuide(
  String message,
  String screen,
  List<DaleMessage> history,
  int? threadId,
) async {
  http.Response res;
  try {
    final headers = await _headers();
    if (headers == null) return null;
    res = await http
        .post(
          _guide(),
          headers: headers,
          body: jsonEncode({
            'message': message,
            'page': _webPage[screen] ?? 'home',
            'business_id': ?daleBusinessId,
            'platform': 'app',
            'thread_id': ?threadId,
            if (threadId == null)
              'history': [
                for (final m in history)
                  {'role': m.fromUser ? 'user' : 'dale', 'text': m.text},
              ],
          }),
        )
        .timeout(const Duration(seconds: 30));
  } catch (_) {
    return null;
  }
  if (res.statusCode == 404 && threadId != null) throw DaleThreadGone();
  if (res.statusCode != 200) return null;
  try {
    final data = jsonDecode(res.body);
    if (data is! Map) return null;
    final reply = data['reply'];
    return DaleReply(
      text: reply is String && reply.trim().isNotEmpty ? reply.trim() : null,
      links: _links(data['links']),
      lookups: _strings(data['lookups']),
      threadId: data['thread_id'] is int ? data['thread_id'] as int : null,
      cards: daleCards(data['cards']),
      source: '${data['source'] ?? ''}',
    );
  } catch (_) {
    return null;
  }
}

/// Saved chats on the server, and the last one open on this device.
class DaleHistoryStore {
  const DaleHistoryStore();

  static const _key = 'lg_dale_thread';

  Future<int?> lastThread() async {
    try {
      return (await SharedPreferences.getInstance()).getInt(_key);
    } catch (_) {
      return null;
    }
  }

  Future<void> rememberThread(int? id) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      id == null ? await prefs.remove(_key) : await prefs.setInt(_key, id);
    } catch (_) {}
  }

  /// Null when the list could not be loaded.
  Future<List<DaleThreadSummary>?> threads() async {
    try {
      final headers = await _headers();
      if (headers == null) return null;
      final res = await http
          .get(_guide('threads/'), headers: headers)
          .timeout(const Duration(seconds: 15));
      if (res.statusCode != 200) return null;
      final data = jsonDecode(res.body);
      return [
        for (final t
            in (data is Map && data['threads'] is List)
                ? data['threads'] as List
                : const [])
          if (t is Map && t['id'] is int)
            DaleThreadSummary(
              id: t['id'] as int,
              title: '${t['title'] ?? ''}',
              last: '${t['last'] ?? ''}',
              updatedAt: DateTime.tryParse('${t['updated_at'] ?? ''}'),
            ),
      ];
    } catch (_) {
      return null;
    }
  }

  /// The messages of one chat; null when it could not be opened.
  Future<List<DaleMessage>?> messages(int id) async {
    try {
      final headers = await _headers();
      if (headers == null) return null;
      final res = await http
          .get(_guide('threads/$id/'), headers: headers)
          .timeout(const Duration(seconds: 15));
      if (res.statusCode != 200) return null;
      final data = jsonDecode(res.body);
      return [
        for (final m
            in (data is Map && data['messages'] is List)
                ? data['messages'] as List
                : const [])
          if (m is Map)
            DaleMessage(
              fromUser: m['role'] == 'user',
              text: '${m['text'] ?? ''}',
              links: _links(m['links']),
              lookups: _strings(m['lookups']),
              cards: daleCards(m['cards']),
              missed: m['role'] == 'dale' && '${m['text'] ?? ''}'.isEmpty,
            ),
      ];
    } catch (_) {
      return null;
    }
  }

  /// Deletes one chat, or every chat when [id] is null.
  Future<bool> delete([int? id]) async {
    try {
      final headers = await _headers();
      if (headers == null) return false;
      final res = await http
          .delete(
            _guide(id == null ? 'threads/' : 'threads/$id/'),
            headers: headers,
          )
          .timeout(const Duration(seconds: 15));
      return res.statusCode == 204 || res.statusCode == 404;
    } catch (_) {
      return false;
    }
  }
}

class DaleMessage {
  final bool fromUser;
  final String text;
  final List<DaleLink> links;
  final List<String> lookups;
  final List<Map<String, dynamic>> cards;

  /// A saved question Dale could not answer at the time.
  final bool missed;
  const DaleMessage({
    required this.fromUser,
    required this.text,
    this.links = const [],
    this.lookups = const [],
    this.cards = const [],
    this.missed = false,
  });
}

/// What Dale looked up, in plain words (backend dale_guide.DALE_TOOLS).
const Map<String, String> daleLookupLabels = {
  'get_day_summary': 'the day’s activity',
  'get_business_summary': 'your business summary',
  'list_conversations_needing_attention': 'chats needing you',
  'list_leads_needing_attention': 'leads needing attention',
  'list_pending_approvals': 'pending approvals',
  'list_unanswered_questions': 'unanswered questions',
  'list_recent_requests': 'recent requests',
  'get_sales_summary': 'your sales',
  'list_deals': 'your deals',
  'get_deal': 'a deal',
  'list_follow_ups': 'your follow-ups',
  'find_customers': 'your customers',
  'get_customer_profile': 'a customer profile',
  'list_customers_needing_follow_up': 'customers to follow up',
  'get_lead': 'a lead',
  'get_qualification_gaps': 'what a lead is missing',
  'get_menu': 'your menu',
  'check_table_availability': 'table availability',
};

String daleLookupText(List<String> lookups) => lookups
    .take(3)
    .map((t) => daleLookupLabels[t] ?? t.replaceAll('_', ' '))
    .join(', ');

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
    'business': _DaleScreenGuide(
      welcome:
          "Business is where you set up your AI and the business itself: the AI team, what it knows, website chat, channels and your customer page.",
      quickReplies: ['How does crawling work?', 'How do I connect WhatsApp?'],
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
      (_screens[screen == 'home' ? 'overview' : screen] ?? _fallback).welcome;

  static List<String> quickRepliesFor(String screen) =>
      (_screens[screen == 'home' ? 'overview' : screen] ?? _fallback)
          .quickReplies;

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

/// Conversation state for the Dale UI (widgets/dale_fab.dart): the open
/// chat, saved on the server, and the list of past chats.
class DaleController extends ChangeNotifier {
  DaleController({DaleAsk? ask, DaleHistoryStore? store})
    : _ask = ask ?? askDaleGuide,
      _store = store ?? const DaleHistoryStore();

  final DaleAsk _ask;
  final DaleHistoryStore _store;
  final List<DaleMessage> messages = [];

  /// True while waiting for the AI guide; the UI shows a typing indicator.
  bool thinking = false;

  /// The reply to the question just asked (not one restored from history),
  /// so the UI can act on it once, e.g. "show me" taking the user there.
  DaleMessage? fresh;
  final Set<String> _seenScreens = {};
  String currentScreen = 'overview';

  /// The saved chat this conversation continues (null: a new chat).
  int? threadId;

  /// Past chats, once loaded; null while loading or when loading failed.
  List<DaleThreadSummary>? threads;
  bool loadingThreads = false;
  String? historyError;
  bool _restored = false;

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

  /// The first time Dale opens: carry on with the last chat (from this
  /// device), if it still exists and nothing has been asked yet.
  Future<void> restoreLastChat() async {
    if (_restored) return;
    _restored = true;
    if (messages.any((m) => m.fromUser)) return;
    final id = await _store.lastThread();
    if (id == null) return;
    final saved = await _store.messages(id);
    if (saved == null || saved.isEmpty) {
      await _store.rememberThread(null);
      return;
    }
    threadId = id;
    messages
      ..clear()
      ..addAll(saved);
    notifyListeners();
  }

  /// Every question goes to Dale, which saves it in the open chat; the
  /// scripted answer is used when the AI can't answer.
  Future<void> send(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty || thinking) return;
    final history = messages.length > 6
        ? messages.sublist(messages.length - 6)
        : List<DaleMessage>.of(messages);
    final screen = currentScreen;
    messages.add(DaleMessage(fromUser: true, text: trimmed));
    thinking = true;
    notifyListeners();
    DaleReply? reply;
    try {
      reply = await _ask(trimmed, screen, history, threadId);
    } on DaleThreadGone {
      // Deleted on another device: carry on in a new chat.
      _setThread(null);
      reply = await _ask(trimmed, screen, history, null);
    } catch (_) {
      reply = null;
    }
    thinking = false;
    if (reply?.threadId != null) _setThread(reply!.threadId);
    final answered = reply?.text;
    fresh = DaleMessage(
      fromUser: false,
      text: answered ?? DaleGuide.replyFor(trimmed, screen),
      links: answered == null ? const [] : reply!.links,
      lookups: answered == null ? const [] : reply!.lookups,
      cards: answered == null ? const [] : reply!.cards,
    );
    messages.add(fresh!);
    notifyListeners();
  }

  /// A message from the guide itself (a finished walkthrough, an action's
  /// verified result); not sent to the server.
  void say(String text, {List<Map<String, dynamic>> cards = const []}) {
    messages.add(DaleMessage(fromUser: false, text: text, cards: cards));
    notifyListeners();
  }

  void _setThread(int? id) {
    threadId = id;
    _store.rememberThread(id);
  }

  /// Starts a fresh chat; the old one stays in the history.
  void newChat() {
    _setThread(null);
    messages.clear();
    _seenScreens
      ..clear()
      ..add(currentScreen);
    messages.add(
      DaleMessage(fromUser: false, text: DaleGuide.welcomeFor(currentScreen)),
    );
    notifyListeners();
  }

  Future<void> loadThreads() async {
    loadingThreads = true;
    historyError = null;
    notifyListeners();
    final found = await _store.threads();
    loadingThreads = false;
    threads = found ?? threads;
    if (found == null) {
      historyError = 'Could not load your past chats. Try again in a moment.';
    }
    notifyListeners();
  }

  /// Opens a past chat; false when it could not be loaded.
  Future<bool> openThread(int id) async {
    final saved = await _store.messages(id);
    if (saved == null) {
      historyError = 'Could not open that chat.';
      notifyListeners();
      return false;
    }
    _setThread(id);
    messages
      ..clear()
      ..addAll(saved);
    _seenScreens
      ..clear()
      ..add(currentScreen);
    notifyListeners();
    return true;
  }

  Future<void> deleteThread(int id) async {
    if (!await _store.delete(id)) {
      historyError = 'Could not delete that chat.';
      notifyListeners();
      return;
    }
    threads = threads?.where((t) => t.id != id).toList();
    if (id == threadId) newChat();
    notifyListeners();
  }

  Future<void> deleteAll() async {
    if (!await _store.delete()) {
      historyError = 'Could not delete your chats.';
      notifyListeners();
      return;
    }
    threads = [];
    newChat();
  }
}
