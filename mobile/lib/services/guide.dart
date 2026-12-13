// The product guide's structured side in the app (backend receptionist/guide/,
// docs/AI_GUIDE.md): setup progress, suggestions, explanations, diagnosis,
// "show me" navigation with a spotlight on the real widget, walkthroughs
// that notice when a step is really done, and usefulness events.
//
// Navigation is the app's own: GuideRouter switches the bottom tab and asks
// the screen that owns a page (registered by WorkspaceScreen and
// SettingsScreen) to open it. The spotlight only highlights a widget that is
// really on screen (GuideTarget); when it is not, the card says so instead
// of pointing at a guessed position.
import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:http/http.dart' as http;

import '../theme.dart';
import 'api_client.dart';
import 'navigation.dart';
import 'session.dart';

typedef GuideJson = Map<String, dynamic>;

Future<Map<String, String>?> _headers() async {
  final token = await Session.instance.currentToken();
  if (token == null) return null;
  return {'Content-Type': 'application/json', 'Authorization': 'Token $token'};
}

Uri _guide(String path, [Map<String, String>? query]) => Uri.parse(
  '${ApiClient.baseUrl}/api/receptionist/guide/$path',
).replace(queryParameters: query);

/// The guide's API. Every call returns null (or false) on failure, so the
/// guide degrades to plain chat instead of breaking a screen.
class GuideApi {
  GuideApi._();

  static Future<GuideJson?> _get(String path, Map<String, String> query) async {
    try {
      final headers = await _headers();
      if (headers == null) return null;
      final res = await http
          .get(_guide(path, query), headers: headers)
          .timeout(const Duration(seconds: 15));
      if (res.statusCode != 200) return null;
      final data = jsonDecode(res.body);
      return data is Map ? Map<String, dynamic>.from(data) : null;
    } catch (_) {
      return null;
    }
  }

  static Future<http.Response?> _post(
    String url,
    Map<String, Object?> body,
  ) async {
    try {
      final headers = await _headers();
      if (headers == null) return null;
      return await http
          .post(Uri.parse(url), headers: headers, body: jsonEncode(body))
          .timeout(const Duration(seconds: 20));
    } catch (_) {
      return null;
    }
  }

  static Map<String, String> _q(int? businessId, [Map<String, String>? more]) =>
      {
        if (businessId != null) 'business_id': '$businessId',
        'platform': 'app',
        ...?more,
      };

  static Future<GuideJson?> context(int? businessId, String page) =>
      _get('context/', _q(businessId, {'page': page}));
  static Future<GuideJson?> catalog(int? businessId) =>
      _get('catalog/', _q(businessId));
  static Future<GuideJson?> explain(
    String featureId,
    int? businessId,
    String page,
  ) => _get('explain/$featureId/', _q(businessId, {'page': page}));
  static Future<GuideJson?> diagnose(int? businessId) =>
      _get('diagnose/', _q(businessId));

  static Future<GuideJson?> setState(
    int? businessId,
    Map<String, Object?> change,
  ) async {
    if (businessId == null) return null;
    final res = await _post(_guide('state/').toString(), {
      'business_id': businessId,
      ...change,
    });
    if (res == null || res.statusCode != 200) return null;
    final data = jsonDecode(res.body);
    return data is Map ? Map<String, dynamic>.from(data) : null;
  }

  /// Measurement only: never message text. Fire and forget.
  static void event(
    String name, {
    int? businessId,
    String subject = '',
    String page = '',
    String outcome = '',
    int? durationMs,
  }) {
    _post(_guide('events/').toString(), {
      'business_id': ?businessId,
      'event': name,
      'subject': subject,
      'page': page,
      'platform': 'app',
      'outcome': outcome,
      'duration_ms': ?durationMs,
    });
  }

  /// Runs an action the guide offered (one of the app's existing,
  /// permission-checked endpoints), then asks the server whether the result
  /// is really there. Returns the message to show.
  static Future<({bool verified, String message})> runAction(
    GuideJson action,
    int? businessId,
  ) async {
    final path = '${action['path'] ?? ''}';
    String refused = '';
    final res = await _post('${ApiClient.baseUrl}$path', const {});
    if (res != null && res.statusCode >= 400) {
      try {
        final data = jsonDecode(res.body);
        if (data is Map) refused = '${data['error'] ?? data['detail'] ?? ''}';
      } catch (_) {}
    }
    final check = await _post(_guide('verify/').toString(), {
      'business_id': businessId,
      'action': action['id'],
      'platform': 'app',
    });
    if (check == null || check.statusCode != 200) {
      return (
        verified: false,
        message:
            'I couldn’t confirm whether that worked. Please check the screen itself.',
      );
    }
    final data = jsonDecode(check.body) as Map;
    final ok = data['verified'] == true;
    final msg = '${data['message'] ?? ''}';
    return (
      verified: ok,
      message: ok ? '✓ $msg' : (refused.isEmpty ? msg : '$refused $msg'),
    );
  }
}

/// Web page ids (the server's) for each feature, mapped to the app tab that
/// holds them (home_shell.dart: Home, Inbox, Leads, Business, Account).
const Map<String, int> guideTabFor = {
  'home': 0,
  'performance': 0,
  'inbox': 1,
  'customer_requests': 1,
  'requests': 1,
  'restaurant': 1,
  'orders': 1,
  'pipeline': 2,
  'customers': 2,
  'sales': 2,
  'follow_ups': 2,
  'meetings': 2,
  'leads': 2,
  'campaigns': 2,
  'knowledge': 3,
  'chatbot': 3,
  'agents': 3,
  'setup': 3,
  'install': 3,
  'channels': 3,
  'customer_page': 3,
  'settings': 4,
  'billing': 4,
};

const _subPages = {
  'knowledge',
  'chatbot',
  'agents',
  'setup',
  'install',
  'channels',
  'customer_page',
  'billing',
  'performance',
  'customers',
  'sales',
  'follow_ups',
  'campaigns',
};

/// Real navigation for the guide: switch tab, then let the screen that owns
/// the page open it.
class GuideRouter {
  GuideRouter._();
  static final instance = GuideRouter._();

  ValueChanged<int>? openTab;
  final Map<String, void Function(String section)> _openers = {};

  /// A screen that can open [page] (optionally a section of it) registers
  /// here while it is mounted.
  void register(String page, void Function(String section) open) =>
      _openers[page] = open;
  void unregister(String page, void Function(String section) open) {
    if (identical(_openers[page], open)) _openers.remove(page);
  }

  bool canOpen(String page) => guideTabFor.containsKey(page);

  Future<void> go(GuideJson target) async {
    final page = '${target['page'] ?? ''}';
    final section = '${target['section'] ?? ''}';
    // AI approvals live under Business > AI actions in the app.
    final tab = page == 'settings' && section == 'approvals' ? 3 : guideTabFor[page];
    AppNavigator.key.currentState?.popUntil((route) => route.isFirst);
    AppNavigator.contentKey.currentState?.popUntil((route) => route.isFirst);
    if (tab != null) openTab?.call(tab);
    // The tab's screen registers its openers once built.
    // Pages that live inside a tab open as a screen of their own; wait
    // briefly for the tab to build and register its opener.
    if (_subPages.contains(page) || section.isNotEmpty) {
      for (
        var i = 0;
        i < 20 &&
            !_openers.containsKey('$page:$section') &&
            !_openers.containsKey(page);
        i++
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 50));
      }
    }
    final opener = _openers['$page:$section'] ?? _openers[page];
    opener?.call(section);
  }
}

/// Marks a real widget the guide can point at, by the same anchor id the
/// web uses for `data-guide`.
class GuideTarget extends StatefulWidget {
  const GuideTarget(this.id, {super.key, required this.child});
  final String id;
  final Widget child;

  static final Map<String, GlobalKey> _keys = {};

  /// The on-screen rectangle of [id], or null when it is not showing.
  static Rect? rectOf(String id) {
    final context = _keys[id]?.currentContext;
    final box = context?.findRenderObject();
    if (box is! RenderBox || !box.hasSize || !box.attached) return null;
    return box.localToGlobal(Offset.zero) & box.size;
  }

  static BuildContext? contextOf(String id) => _keys[id]?.currentContext;

  @override
  State<GuideTarget> createState() => _GuideTargetState();
}

class _GuideTargetState extends State<GuideTarget> {
  final _key = GlobalKey();

  @override
  void initState() {
    super.initState();
    GuideTarget._keys[widget.id] = _key;
  }

  @override
  void dispose() {
    if (identical(GuideTarget._keys[widget.id], _key)) {
      GuideTarget._keys.remove(widget.id);
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      KeyedSubtree(key: _key, child: widget.child);
}

/// The spotlight and walkthroughs: one overlay over the whole app.
class GuideSpotlight extends ChangeNotifier {
  GuideSpotlight._();
  static final instance = GuideSpotlight._();

  /// Supplies the selected business and refreshes the guide context;
  /// set by the Dale controller.
  int? Function()? businessId;
  Future<GuideJson?> Function()? refreshContext;
  void Function(String text, {List<GuideJson> cards})? say;

  OverlayEntry? _entry;
  String? anchor;
  String title = '';
  String body = '';
  bool missing = false;

  // walkthrough
  GuideJson? tour;
  int index = 0;
  final Set<String> done = {};
  DateTime? _started;
  Timer? _poll;

  List<GuideJson> get steps => [
    for (final s in (tour?['steps'] as List? ?? const []))
      Map<String, dynamic>.from(s as Map),
  ];
  GuideJson? get step => tour == null || steps.isEmpty ? null : steps[index];

  Future<void> showMe(GuideJson target, {String? title, String? body}) async {
    tour = null;
    _poll?.cancel();
    await GuideRouter.instance.go(target);
    await _spot(
      '${target['anchor'] ?? ''}',
      title ?? '${target['title'] ?? 'Here it is'}',
      body ?? '${target['what'] ?? ''}',
    );
    GuideApi.event(
      missing ? 'spotlight_missing' : 'navigate',
      businessId: businessId?.call(),
      subject: '${target['feature'] ?? target['page'] ?? ''}',
      outcome: missing ? 'missing' : 'ok',
    );
  }

  /// Points at [anchor] on the screen as it is now (no navigation): the
  /// "?" sheet's "Point it out".
  Future<void> point(String anchor, {required String title, String body = ''}) async {
    tour = null;
    _poll?.cancel();
    await _spot(anchor, title, body);
    GuideApi.event(missing ? 'spotlight_missing' : 'navigate',
        businessId: businessId?.call(), subject: anchor, outcome: missing ? 'missing' : 'ok');
  }

  Future<void> _spot(String id, String t, String b) async {
    anchor = id.isEmpty ? null : id;
    title = t;
    body = b;
    missing = false;
    if (anchor != null) {
      Rect? rect;
      for (var i = 0; i < 40 && rect == null; i++) {
        await Future<void>.delayed(const Duration(milliseconds: 100));
        rect = GuideTarget.rectOf(anchor!);
      }
      final ctx = GuideTarget.contextOf(anchor!);
      if (ctx != null && ctx.mounted) {
        await Scrollable.ensureVisible(
          ctx,
          alignment: .3,
          duration: const Duration(milliseconds: 250),
        );
      }
      missing = GuideTarget.rectOf(anchor!) == null;
    }
    _show();
    notifyListeners();
  }

  void _show() {
    if (_entry != null) return;
    final overlay = AppNavigator.key.currentState?.overlay;
    if (overlay == null) return;
    _entry = OverlayEntry(builder: (_) => _SpotlightLayer(spotlight: this));
    overlay.insert(_entry!);
  }

  void close() {
    _poll?.cancel();
    _entry?.remove();
    _entry = null;
    anchor = null;
    tour = null;
    notifyListeners();
  }

  // ── walkthroughs ────────────────────────────────────────────────────
  Future<void> startTour(String id, {int? startAt}) async {
    final cat = await GuideApi.catalog(businessId?.call());
    final walk = (cat?['walkthroughs'] as List? ?? const [])
        .map((w) => Map<String, dynamic>.from(w as Map))
        .where((w) => w['id'] == id)
        .firstOrNull;
    if (walk == null) return;
    final ctx = await refreshContext?.call();
    done
      ..clear()
      ..addAll([
        for (final s in (ctx?['progress']?['steps'] as List? ?? const []))
          if (s is Map && s['done'] == true) '${s['id']}',
      ]);
    tour = walk;
    final first = steps.indexWhere(
      (s) => '${s['check']}'.isEmpty || !done.contains(s['check']),
    );
    index = startAt ?? (first < 0 ? 0 : first);
    _started = DateTime.now();
    GuideApi.event(
      'walkthrough_started',
      businessId: businessId?.call(),
      subject: id,
    );
    await _showStep();
  }

  Future<void> _showStep() async {
    final s = step;
    if (s == null) return;
    GuideApi.setState(businessId?.call(), {
      'active_walkthrough': {'id': tour!['id'], 'step': index},
    });
    await GuideRouter.instance.go(s);
    await _spot('${s['anchor'] ?? ''}', '${s['title']}', '${s['body']}');
    _poll?.cancel();
    final check = '${s['check'] ?? ''}';
    if (check.isNotEmpty && !done.contains(check)) {
      _poll = Timer.periodic(const Duration(seconds: 4), (_) => checkStep());
    }
  }

  Future<void> checkStep() async {
    final s = step;
    final check = '${s?['check'] ?? ''}';
    if (check.isEmpty) return;
    final ctx = await refreshContext?.call();
    final st = (ctx?['progress']?['steps'] as List? ?? const [])
        .whereType<Map>()
        .where((x) => x['id'] == check)
        .firstOrNull;
    if (st != null && st['done'] == true && step == s) {
      done.add(check);
      _poll?.cancel();
      GuideApi.event(
        'walkthrough_step',
        businessId: businessId?.call(),
        subject: '${tour?['id']}',
        outcome: 'ok',
      );
      notifyListeners();
    }
  }

  Future<void> move(int delta) async {
    if (tour == null) return;
    index = (index + delta).clamp(0, steps.length - 1);
    await _showStep();
  }

  Future<void> skip() async {
    GuideApi.event(
      'walkthrough_skipped',
      businessId: businessId?.call(),
      subject: '${tour?['id']}',
      outcome: 'skipped',
    );
    await move(1);
  }

  void exitTour() {
    if (tour != null) {
      GuideApi.event(
        'walkthrough_exited',
        businessId: businessId?.call(),
        subject: '${tour!['id']}',
        durationMs: DateTime.now()
            .difference(_started ?? DateTime.now())
            .inMilliseconds,
      );
    }
    close();
  }

  Future<void> finish() async {
    final t = tour;
    if (t == null) return;
    GuideApi.event(
      'walkthrough_completed',
      businessId: businessId?.call(),
      subject: '${t['id']}',
      outcome: 'ok',
      durationMs: DateTime.now()
          .difference(_started ?? DateTime.now())
          .inMilliseconds,
    );
    await GuideApi.setState(businessId?.call(), {
      'complete_walkthrough': t['id'],
    });
    close();
    final ctx = await refreshContext?.call();
    final checks = {
      for (final s in (t['steps'] as List)) '${(s as Map)['check'] ?? ''}',
    };
    final left = [
      for (final s in (ctx?['progress']?['steps'] as List? ?? const []))
        if (s is Map &&
            s['done'] != true &&
            s['can_do'] == true &&
            checks.contains(s['id']))
          '${s['label']}',
    ];
    say?.call(
      left.isEmpty
          ? 'All done: “${t['title']}” is complete.'
          : 'That’s the tour of “${t['title']}”. Still to finish: ${left.join(', ')}.',
      cards: [
        if (ctx?['progress'] is Map)
          {
            'type': 'progress',
            ...Map<String, dynamic>.from(ctx!['progress'] as Map),
          },
      ],
    );
  }
}

class _SpotlightLayer extends StatefulWidget {
  const _SpotlightLayer({required this.spotlight});
  final GuideSpotlight spotlight;
  @override
  State<_SpotlightLayer> createState() => _SpotlightLayerState();
}

class _SpotlightLayerState extends State<_SpotlightLayer>
    with SingleTickerProviderStateMixin {
  late final Ticker _ticker;
  Rect? _rect;

  @override
  void initState() {
    super.initState();
    widget.spotlight.addListener(_changed);
    _ticker = createTicker((_) {
      final a = widget.spotlight.anchor;
      final r = a == null ? null : GuideTarget.rectOf(a);
      if (r != _rect) setState(() => _rect = r);
    })..start();
  }

  void _changed() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    widget.spotlight.removeListener(_changed);
    _ticker.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.spotlight;
    final tour = s.tour != null;
    final step = s.step;
    final check = '${step?['check'] ?? ''}';
    final isDone = check.isNotEmpty && s.done.contains(check);
    final last = tour && s.index >= s.steps.length - 1;
    final media = MediaQuery.of(context);
    return Material(
      type: MaterialType.transparency,
      child: Stack(
        children: [
          Positioned.fill(
            child: IgnorePointer(
              child: CustomPaint(painter: _HolePainter(_rect)),
            ),
          ),
          Positioned(
            left: 12,
            right: 12,
            bottom: media.padding.bottom + 12,
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Container(
                  key: const ValueKey('guide-spot-card'),
                  padding: const EdgeInsets.fromLTRB(16, 12, 10, 12),
                  decoration: BoxDecoration(
                    color: LGColors.surface,
                    borderRadius: BorderRadius.circular(18),
                    border: Border.all(
                      color: LGColors.cyan.withValues(alpha: .45),
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: Colors.black.withValues(alpha: .5),
                        blurRadius: 30,
                      ),
                    ],
                  ),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              tour
                                  ? 'STEP ${s.index + 1} OF ${s.steps.length}'
                                  : 'HERE IT IS',
                              style: LGText.inter(
                                size: 10.5,
                                weight: FontWeight.w800,
                                color: LGColors.cyan,
                              ),
                            ),
                          ),
                          IconButton(
                            tooltip: tour ? 'Exit walkthrough' : 'Close',
                            visualDensity: VisualDensity.compact,
                            onPressed: tour ? s.exitTour : s.close,
                            icon: const Icon(Icons.close_rounded, size: 18),
                          ),
                        ],
                      ),
                      if (tour)
                        Padding(
                          padding: const EdgeInsets.only(right: 6, bottom: 8),
                          child: Row(
                            children: [
                              for (var i = 0; i < s.steps.length; i++)
                                Expanded(
                                  child: Container(
                                    height: 4,
                                    margin: const EdgeInsets.symmetric(
                                      horizontal: 2,
                                    ),
                                    decoration: BoxDecoration(
                                      borderRadius: BorderRadius.circular(4),
                                      gradient: i == s.index
                                          ? LGColors.accentGradient
                                          : null,
                                      color: i == s.index
                                          ? null
                                          : (i < s.index ||
                                                s.done.contains(
                                                  '${s.steps[i]['check']}',
                                                ))
                                          ? LGColors.cyan.withValues(alpha: .5)
                                          : Colors.white12,
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ),
                      Text(
                        s.title,
                        style: LGText.inter(size: 15, weight: FontWeight.w700),
                      ),
                      if (s.body.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          s.body,
                          style: LGText.inter(
                            size: 13,
                            height: 1.45,
                            color: LGColors.textMuted,
                          ),
                        ),
                      ],
                      if (s.missing) ...[
                        const SizedBox(height: 6),
                        Text(
                          'I can’t see this on your screen right now. It may not apply to your business, plan or role yet.',
                          style: LGText.inter(
                            size: 12,
                            color: LGColors.warning,
                          ),
                        ),
                      ],
                      if (tour && check.isNotEmpty) ...[
                        const SizedBox(height: 6),
                        isDone
                            ? Text(
                                '✓ Done. Nice work!',
                                style: LGText.inter(
                                  size: 12.5,
                                  weight: FontWeight.w700,
                                  color: LGColors.green,
                                ),
                              )
                            : Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      'I’ll notice when this is done.',
                                      style: LGText.inter(
                                        size: 12,
                                        color: LGColors.textMuted,
                                      ),
                                    ),
                                  ),
                                  TextButton(
                                    onPressed: s.checkStep,
                                    child: const Text('Check now'),
                                  ),
                                ],
                              ),
                      ],
                      const SizedBox(height: 6),
                      Wrap(
                        alignment: WrapAlignment.end,
                        spacing: 6,
                        children: tour
                            ? [
                                if (s.index > 0)
                                  TextButton(
                                    onPressed: () => s.move(-1),
                                    child: const Text('Back'),
                                  ),
                                if (check.isNotEmpty && !isDone && !last)
                                  TextButton(
                                    onPressed: s.skip,
                                    child: const Text('Skip'),
                                  ),
                                FilledButton(
                                  key: const ValueKey('guide-next'),
                                  onPressed: last ? s.finish : () => s.move(1),
                                  child: Text(last ? 'Finish' : 'Next'),
                                ),
                              ]
                            : [
                                FilledButton(
                                  onPressed: s.close,
                                  child: const Text('Got it'),
                                ),
                              ],
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _HolePainter extends CustomPainter {
  _HolePainter(this.rect);
  final Rect? rect;

  @override
  void paint(Canvas canvas, Size size) {
    final dim = Paint()
      ..color = const Color(
        0xFF03060F,
      ).withValues(alpha: rect == null ? .4 : .58);
    final all = Path()..addRect(Offset.zero & size);
    if (rect == null) {
      canvas.drawPath(all, dim);
      return;
    }
    final hole = RRect.fromRectAndRadius(
      rect!.inflate(6),
      const Radius.circular(14),
    );
    canvas.drawPath(
      Path.combine(PathOperation.difference, all, Path()..addRRect(hole)),
      dim,
    );
    canvas.drawRRect(
      hole,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2
        ..color = LGColors.cyan,
    );
    canvas.drawRRect(
      hole.inflate(3),
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 6
        ..color = LGColors.cyan.withValues(alpha: .18),
    );
  }

  @override
  bool shouldRepaint(covariant _HolePainter old) => old.rect != rect;
}

/// The guide's view of the selected business, for the Dale panel's home
/// view and the button's badge: setup progress, suggestions, this screen's
/// feature, walkthroughs and the user's guide settings. Loaded when Dale
/// opens, when the business or screen changes, and during walkthroughs.
class GuideContext extends ChangeNotifier {
  GuideContext._();
  static final instance = GuideContext._();

  /// Replaceable in tests.
  Future<GuideJson?> Function(int? businessId, String page) loader =
      GuideApi.context;

  GuideJson? data;
  bool loading = false;
  int? _business;
  String _page = '';

  GuideJson? get progress => data?['progress'] is Map
      ? Map<String, dynamic>.from(data!['progress'] as Map)
      : null;
  List<GuideJson> get recommendations => [
    for (final r in (data?['recommendations'] as List? ?? const []))
      Map<String, dynamic>.from(r as Map),
  ];
  GuideJson? get page => data?['page'] is Map
      ? Map<String, dynamic>.from(data!['page'] as Map)
      : null;
  bool get canManage => data?['can_manage'] == true;
  bool get proactive => data?['state'] is Map
      ? (data!['state'] as Map)['proactive'] != false
      : true;
  GuideJson? get activeWalkthrough {
    final s = data?['state'];
    return s is Map &&
            s['active_walkthrough'] is Map &&
            (s['active_walkthrough'] as Map).isNotEmpty
        ? Map<String, dynamic>.from(s['active_walkthrough'] as Map)
        : null;
  }

  /// Setup steps this user can still do, for the button's badge; 0 when
  /// suggestions are switched off or setup is complete.
  int get badge {
    final p = progress;
    if (p == null || !proactive || p['complete'] == true) return 0;
    return [
      for (final s in (p['steps'] as List? ?? const []))
        if (s is Map &&
            s['done'] != true &&
            s['can_do'] == true &&
            s['id'] != 'first_conversation')
          s,
    ].length;
  }

  Future<GuideJson?> load(int? businessId, String page) async {
    if (businessId != _business) data = null;
    _business = businessId;
    _page = page;
    loading = true;
    notifyListeners();
    final found = await loader(businessId, page);
    // A newer request (another business) wins.
    if (businessId == _business && page == _page) {
      data = found ?? data;
      loading = false;
      notifyListeners();
    }
    return found;
  }

  Future<GuideJson?> refresh() => load(_business, _page);

  /// The user picked another business: its progress replaces this one's.
  void switchBusiness(int? businessId) {
    if (businessId == _business) return;
    if (data == null) {
      _business = businessId;
      return;
    }
    load(businessId, _page);
  }

  Future<void> dismiss(String id) async {
    final recs = data?['recommendations'];
    if (recs is List) {
      recs.removeWhere((r) => r is Map && r['id'] == id);
      notifyListeners();
    }
    await GuideApi.setState(_business, {'dismiss': id});
    GuideApi.event(
      'recommendation_dismissed',
      businessId: _business,
      subject: id,
      page: _page,
    );
  }

  Future<void> setProactive(bool on) async {
    final s = data?['state'];
    if (s is Map) s['proactive'] = on;
    notifyListeners();
    await GuideApi.setState(_business, {'proactive': on});
    await refresh();
  }
}
