// Website chat (web: AI Assistant > Website chat, page id `install`).
// Mirrors receptionist.html (v4, "the end product"): what's true now in a big
// headline, a "2/3 steps done" progress track over three steps (learned your
// business, chat is live, on your website), "Copy chat link" and "Add to
// website", then a live preview of the business's real chat that the owner can
// type into (the side-effect-free /sandbox/ endpoint, approved information
// only, so it is exactly what a customer gets and nothing is saved). Below:
// "Put the chat on your website" ("Not on your website yet" until LeadGenius
// notices it by itself; "Someone else runs it" emails that person the steps;
// "I'll do it myself" shows steps and code) and Chat settings.
// Members see everything but change nothing.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import 'knowledge_screen.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

class InstallScreen extends StatefulWidget {
  final int businessId;
  const InstallScreen({super.key, required this.businessId});

  @override
  State<InstallScreen> createState() => _InstallScreenState();
}

class _InstallScreenState extends State<InstallScreen> {
  final _api = DashboardApi.instance;
  WebsiteConnection? _c;
  NextAction? _next;
  Timer? _poll;
  final _urlCtrl = TextEditingController();
  InstallInfo? _info;
  List<InstallInvite> _invites = const [];
  final _inviteName = TextEditingController(), _inviteEmail = TextEditingController();
  // Live preview of the real chat.
  ChatbotPersona? _bot;
  final List<({bool me, String text})> _preview = [];
  final _previewCtrl = TextEditingController();
  final _previewScroll = ScrollController();
  final _siteKey = GlobalKey();
  bool _previewBusy = false;
  String? _previewError;
  bool _inviting = false, _iDoIt = false;
  String? _inviteError, _inviteNotice;
  String? _error;
  String? get _snippet => _info?.snippet;
  Map<String, dynamic>? _check;
  bool _busy = false, _checking = false, _editUrl = false, _autoTried = false, _loadFailed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    _urlCtrl.dispose();
    _inviteName.dispose();
    _inviteEmail.dispose();
    _previewCtrl.dispose();
    _previewScroll.dispose();
    super.dispose();
  }

  AppState get _app => context.read<AppState>();
  Business? get _business {
    for (final b in _app.businesses) {
      if (b.id == widget.businessId) return b;
    }
    return null;
  }

  bool get _canManage => _app.canManageSelected;

  Future<void> _load() async {
    try {
      final c = await _api.websiteConnection(widget.businessId);
      _info ??= await _api.installInfo(widget.businessId, platform: c.nextAction?.platform)
          .catchError((_) => const InstallInfo());
      final invites = await _api.installInvites(widget.businessId).catchError((_) => _invites);
      final bots = _bot == null ? await _api.listBots(widget.businessId).catchError((_) => <ChatbotPersona>[]) : null;
      if (!mounted) return;
      if (_urlCtrl.text.isEmpty) _urlCtrl.text = c.siteUrl ?? _business?.websiteUrl ?? '';
      setState(() {
        _c = c;
        _invites = invites;
        if (bots != null && bots.isNotEmpty) _bot = bots.firstWhere((x) => x.isDefault, orElse: () => bots.first);
        _loadFailed = false;
        _next ??= c.nextAction;
      });
      _schedulePoll();
      _autoConnect();
    } catch (_) {
      if (mounted) setState(() => _loadFailed = true);
    }
  }

  /// Keep checking while something is moving (learning, plugin pairing,
  /// OAuth), so the status changes without pulling to refresh.
  void _schedulePoll() {
    _poll?.cancel();
    final c = _c, b = _business;
    final moving = (b?.crawlInProgress ?? false) || c?.state == 'PENDING';
    if (moving) {
      _poll = Timer(const Duration(seconds: 5), () async {
        if (!mounted) return;
        await _app.refreshSelectedBusiness().catchError((_) {});
        await _load();
      });
    }
  }

  void _autoConnect() {
    final b = _business, c = _c;
    if (_autoTried || b == null || b.websiteUrl.isEmpty || _next != null) return;
    if (c != null && (c.state == 'CONNECTED' || c.state == 'PENDING')) return;
    _autoTried = true;
    if (!_canManage) {
      setState(() => _next = NextAction(type: 'manual_snippet'));
      return;
    }
    _urlCtrl.text = b.websiteUrl;
    _connect();
  }

  Future<void> _connect() async {
    final url = _urlCtrl.text.trim();
    if (url.isEmpty) {
      setState(() => _error = 'Enter your website address.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final c = await _api.connectWebsite(widget.businessId, websiteUrl: url, brandColor: '#06b6d4');
      final next = c.nextAction;
      if (next?.type == 'redirect' && next?.url != null) {
        await launchUrl(Uri.parse(next!.url!), mode: LaunchMode.externalApplication);
      }
      _info = await _api.installInfo(widget.businessId, platform: next?.platform).catchError((_) => _info ?? const InstallInfo());
      if (!mounted) return;
      await _app.refreshSelectedBusiness().catchError((_) {});
      setState(() {
        _next = next;
        _editUrl = false;
      });
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (_) {
      if (mounted) setState(() => _error = 'Could not connect this website. Check the address and try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _act(String action) async {
    if (action == 'info') {
      final app = _app;
      await Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider.value(
          value: app,
          child: Scaffold(
            appBar: AppBar(title: Text('Business information', style: LGText.orbitron(size: 16)), actions: const [PageHelpButton('knowledge')]),
            body: const SafeArea(child: KnowledgeScreen()),
          ),
        ),
      ));
      if (mounted) await _app.refreshSelectedBusiness().catchError((_) {});
      if (mounted) setState(() {});
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      switch (action) {
        case 'resume':
          await _api.reactivateBusiness(widget.businessId);
        case 'pause':
          await _api.archiveBusiness(widget.businessId);
        case 'live':
          await _api.goLive(widget.businessId);
        case 'learn':
          await _api.crawl(widget.businessId);
      }
      if (!mounted) return;
      await _app.refreshSelectedBusiness().catchError((_) {});
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (_) {
      if (mounted) setState(() => _error = 'That did not work. Please try again.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _checkSite() async {
    setState(() => _checking = true);
    try {
      final r = await _api.request('POST', '${_api.bizPath(widget.businessId)}/check-website-chat/',
          'Could not check your website.');
      if (mounted) setState(() => _check = r);
    } catch (_) {/* keep the last result */} finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _disconnect() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        backgroundColor: LGColors.surface,
        title: const Text('Disconnect this website?'),
        content: const Text(
            "Remove this installation's access. Your conversations and leads stay saved. "
            'Open pages may take up to 30 seconds to hide the widget.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Cancel')),
          TextButton(
            onPressed: () => Navigator.pop(d, true),
            child: const Text('Disconnect', style: TextStyle(color: LGColors.danger)),
          ),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await _api.disconnectWebsite(widget.businessId);
      _next = null;
      _autoTried = true;
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  bool get _seen => _info?.chatSeenAt != null || _check?['found'] == true || _c?.lastSeenAt != null;

  String get _host {
    final url = (_info?.chatSeenUrl ?? '').isNotEmpty ? _info!.chatSeenUrl : (_business?.websiteUrl ?? '');
    final host = Uri.tryParse(url)?.host ?? '';
    return host.isEmpty ? 'your website' : host.replaceFirst(RegExp(r'^www\.'), '');
  }

  void _copy(String text, String what) {
    Clipboard.setData(ClipboardData(text: text));
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$what copied')));
  }

  void _whatsApp(String text) =>
      launchUrl(Uri.parse('https://wa.me/?text=${Uri.encodeComponent(text)}'), mode: LaunchMode.externalApplication);

  Future<void> _sendInvite() async {
    final email = _inviteEmail.text.trim();
    if (email.isEmpty) {
      setState(() => _inviteError = 'Enter their email.');
      return;
    }
    setState(() {
      _inviting = true;
      _inviteError = null;
      _inviteNotice = null;
    });
    try {
      final invite = await _api.sendInstallInvite(widget.businessId,
          email: email, name: _inviteName.text.trim(), platform: _info?.platform ?? '');
      if (!mounted) return;
      _inviteName.clear();
      _inviteEmail.clear();
      setState(() {
        _invites = [invite, ..._invites.where((i) => i.id != invite.id)].take(5).toList();
        _inviteNotice = 'Sent to ${invite.who}. You’ll see here when they open it.';
      });
      Future.delayed(const Duration(seconds: 4), () async {
        final fresh = await _api.installInvites(widget.businessId).catchError((_) => _invites);
        if (mounted) setState(() => _invites = fresh);
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _inviteError = e.message);
    } catch (_) {
      if (mounted) setState(() => _inviteError = 'Could not send that. Check the email address.');
    } finally {
      if (mounted) setState(() => _inviting = false);
    }
  }

  Future<void> _cancelInvite(InstallInvite invite) async {
    try {
      await _api.cancelInstallInvite(widget.businessId, invite.id);
      if (mounted) setState(() => _invites = _invites.where((i) => i.id != invite.id).toList());
    } catch (_) {
      if (mounted) setState(() => _inviteError = 'Could not cancel that link.');
    }
  }

  // ── The headline: can customers chat with me now? (same rules as the web's wcHero) ──
  ({Color tone, String badge, String title, String text, String? action, String? label}) _hero() {
    final b = _business;
    final learned = (b?.knowledgeChunkCount ?? 0) > 0;
    final onSite = _c?.state == 'CONNECTED' || _seen;
    if (b?.crawlInProgress ?? false) {
      return (tone: LGColors.cyan, badge: 'Getting ready', title: 'Learning about your business…',
          text: 'Your chat turns on by itself in about a minute.', action: null, label: null);
    }
    if (b?.status == 'PAUSED') {
      return (tone: LGColors.warning, badge: 'Paused', title: 'Your chat is paused',
          text: 'Customers can’t chat with you right now.', action: 'resume', label: 'Turn back on');
    }
    if (b?.status == 'LIVE') {
      return (tone: LGColors.green, badge: 'Live', title: 'Customers can chat with you now',
          text: onSite ? 'On your chat link and on your website. Answers come in your Inbox.'
              : 'Share your link today. Your website is next.', action: null, label: null);
    }
    if (learned) {
      return (tone: LGColors.warning, badge: 'Ready', title: 'Your chat is ready',
          text: 'It knows your business. Turn it on when you are.', action: 'live', label: 'Turn it on');
    }
    if ((b?.crawlError ?? '').isNotEmpty) {
      final hasUrl = (b?.websiteUrl ?? '').isNotEmpty;
      return (tone: LGColors.danger, badge: 'Needs you', title: 'We couldn’t read your website',
          text: 'Check the address below, or type in your services and hours.',
          action: hasUrl ? 'learn' : 'info', label: hasUrl ? 'Try again' : 'Add details');
    }
    if ((b?.websiteUrl ?? '').isNotEmpty) {
      return (tone: LGColors.warning, badge: 'Not started', title: 'Let’s learn about your business',
          text: 'We read your website, then the chat turns on by itself.', action: 'learn', label: 'Start');
    }
    return (tone: LGColors.warning, badge: 'Not started', title: 'Tell us about your business',
        text: 'Add your website below, or type in your services, prices and hours.', action: 'info', label: 'Add details');
  }

  // Same three steps as the web's wcProgress.
  ({List<({String label, bool done})> steps, int done, int current, bool busy}) _progress() {
    final b = _business;
    final steps = [
      (label: 'Learned your business', done: (b?.knowledgeChunkCount ?? 0) > 0),
      (label: 'Chat is live', done: b?.status == 'LIVE'),
      (label: 'On your website', done: _seen || _c?.state == 'CONNECTED'),
    ];
    final done = steps.where((x) => x.done).length;
    return (steps: steps, done: done, current: steps.indexWhere((x) => !x.done), busy: b?.crawlInProgress ?? false);
  }

  Color get _brand {
    final hex = _c?.brandColor ?? '';
    final ok = RegExp(r'^#[0-9a-fA-F]{6}$').hasMatch(hex);
    return ok ? Color(int.parse('FF${hex.substring(1)}', radix: 16)) : LGColors.cyan;
  }

  Widget _progressBar() {
    final p = _progress();
    final value = p.done / 3;
    return Semantics(
      key: const Key('setup-progress'),
      label: 'Setup progress',
      value: '${p.done} of 3 done',
      child: Container(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
        decoration: BoxDecoration(
          color: const Color(0xFF020617).withValues(alpha: .45),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: Colors.white.withValues(alpha: .08)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text('${p.done}', style: LGText.orbitron(size: 24).copyWith(
                shadows: [Shadow(color: LGColors.cyan.withValues(alpha: .7), blurRadius: 16)])),
            Text('/3', style: LGText.orbitron(size: 14, color: LGColors.textMuted)),
            const SizedBox(width: 8),
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(p.done == 3 ? 'All set' : 'steps done', style: LGText.inter(size: 13, color: LGColors.textMuted)),
            ),
          ]),
          const SizedBox(height: 14),
          SizedBox(
            height: 24,
            child: LayoutBuilder(builder: (context, box) {
              final w = box.maxWidth;
              return Stack(clipBehavior: Clip.none, alignment: Alignment.centerLeft, children: [
                Container(height: 10, decoration: BoxDecoration(color: Colors.white.withValues(alpha: .1), borderRadius: BorderRadius.circular(99))),
                if (p.busy && p.done == 0)
                  ClipRRect(
                    borderRadius: BorderRadius.circular(99),
                    child: LinearProgressIndicator(minHeight: 10, color: LGColors.cyan, backgroundColor: Colors.transparent),
                  )
                else
                  TweenAnimationBuilder<double>(
                    tween: Tween(begin: 0, end: value),
                    duration: const Duration(milliseconds: 800),
                    curve: Curves.easeOutCubic,
                    builder: (_, v, _) => Container(
                      width: w * v,
                      height: 10,
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(99),
                        gradient: const LinearGradient(colors: [LGColors.cyan, LGColors.purple, Color(0xFFEC4899)]),
                        boxShadow: [BoxShadow(color: LGColors.cyan.withValues(alpha: .55), blurRadius: 14)],
                      ),
                    ),
                  ),
                for (var i = 0; i < 3; i++)
                  Positioned(
                    left: (w * (i + 1) / 3 - (i == 2 ? 22 : 11)).clamp(0, w - 22),
                    child: _node(p.steps[i].done, i == p.current),
                  ),
              ]);
            }),
          ),
          const SizedBox(height: 12),
          for (var i = 0; i < 3; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 5),
              child: Row(children: [
                Icon(p.steps[i].done ? Icons.check_rounded : i == p.current ? Icons.arrow_forward_rounded : Icons.remove_rounded,
                    size: 15, color: p.steps[i].done ? const Color(0xFF6EE7B7) : i == p.current ? LGColors.cyan : LGColors.textMuted),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(p.steps[i].label,
                      style: LGText.inter(
                          size: 13,
                          weight: i == p.current ? FontWeight.w700 : FontWeight.w500,
                          color: p.steps[i].done ? const Color(0xFF6EE7B7) : i == p.current ? Colors.white : LGColors.textMuted)),
                ),
              ]),
            ),
        ]),
      ),
    );
  }

  Widget _node(bool done, bool now) => Container(
        width: 22,
        height: 22,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: done ? LGColors.green : LGColors.background,
          border: Border.all(
              width: 2, color: done ? const Color(0xFF6EE7B7) : now ? LGColors.cyan : Colors.white.withValues(alpha: .3)),
          boxShadow: done
              ? [BoxShadow(color: LGColors.green.withValues(alpha: .7), blurRadius: 12)]
              : now
                  ? [BoxShadow(color: LGColors.cyan.withValues(alpha: .35), spreadRadius: 4)]
                  : null,
        ),
        child: done ? const Icon(Icons.check_rounded, size: 13, color: Colors.white) : null,
      );

  Widget _linkStrip() {
    final url = _info?.chatUrl ?? '';
    if (url.isEmpty) return const SizedBox.shrink();
    final onSite = _seen || _c?.state == 'CONNECTED';
    return Column(key: const Key('chat-link-card'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const SizedBox(height: 16),
      _gradientButton(
        icon: Icons.link_rounded,
        label: 'Copy chat link',
        onTap: () => _copy(url, 'Link'),
      ),
      if (!onSite) ...[
        const SizedBox(height: 10),
        OutlinedButton.icon(
          style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(50),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14))),
          onPressed: () {
            final ctx = _siteKey.currentContext;
            if (ctx != null) Scrollable.ensureVisible(ctx, duration: const Duration(milliseconds: 400), curve: Curves.easeOut);
          },
          icon: const Icon(Icons.language_rounded, size: 18),
          label: const Text('Add to website'),
        ),
      ],
      const SizedBox(height: 8),
      Row(children: [
        Expanded(
          child: Text(url.replaceFirst(RegExp(r'^https?://'), ''),
              maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 12, color: LGColors.textMuted)),
        ),
        IconButton(
          tooltip: 'Share on WhatsApp',
          visualDensity: VisualDensity.compact,
          onPressed: () => _whatsApp('Chat with ${_business?.name ?? 'us'} any time: $url'),
          icon: const Icon(Icons.share_rounded, size: 18, color: LGColors.textMuted),
        ),
        IconButton(
          tooltip: 'Open the chat page',
          visualDensity: VisualDensity.compact,
          onPressed: () => launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication),
          icon: const Icon(Icons.open_in_new_rounded, size: 18, color: LGColors.textMuted),
        ),
      ]),
    ]);
  }

  Widget _gradientButton({required IconData icon, required String label, required VoidCallback onTap}) => DecoratedBox(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(14),
          gradient: const LinearGradient(colors: [LGColors.cyan, LGColors.purple]),
          boxShadow: [BoxShadow(color: LGColors.cyan.withValues(alpha: .35), blurRadius: 18, offset: const Offset(0, 6))],
        ),
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            borderRadius: BorderRadius.circular(14),
            onTap: onTap,
            child: SizedBox(
              height: 50,
              child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                Icon(icon, size: 18, color: Colors.white),
                const SizedBox(width: 8),
                Text(label, style: LGText.inter(size: 15, weight: FontWeight.w700, color: Colors.white)),
              ]),
            ),
          ),
        ),
      );

  Widget _heroCard() {
    final h = _hero();
    return Container(
      key: const Key('install-hero'),
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: LGColors.cyan.withValues(alpha: .35)),
        gradient: RadialGradient(
          center: const Alignment(-1, -1),
          radius: 1.6,
          colors: [LGColors.cyan.withValues(alpha: .2), LGColors.surface, LGColors.purple.withValues(alpha: .22)],
          stops: const [0, .55, 1],
        ),
        boxShadow: [BoxShadow(color: LGColors.purple.withValues(alpha: .18), blurRadius: 30, offset: const Offset(0, 10))],
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Align(
          alignment: Alignment.centerLeft,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(color: h.tone.withValues(alpha: .16), borderRadius: BorderRadius.circular(99)),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Container(width: 7, height: 7, decoration: BoxDecoration(color: h.tone, shape: BoxShape.circle)),
              const SizedBox(width: 6),
              Text(h.badge, style: LGText.inter(size: 12, weight: FontWeight.w700, color: h.tone)),
            ]),
          ),
        ),
        const SizedBox(height: 12),
        GradientText(h.title,
            style: LGText.inter(size: 28, weight: FontWeight.w800, height: 1.12),
            gradient: const LinearGradient(colors: [Colors.white, Color(0xFFA5F3FC), Color(0xFFC4B5FD)])),
        const SizedBox(height: 6),
        Text(h.text, style: LGText.inter(size: 14, color: LGColors.textMuted)),
        if (h.action != null && _canManage) ...[
          const SizedBox(height: 14),
          _gradientButton(icon: Icons.bolt_rounded, label: h.label!, onTap: _busy ? () {} : () => _act(h.action!)),
        ],
        const SizedBox(height: 18),
        _progressBar(),
        _linkStrip(),
      ]),
    );
  }

  // ── The end product: the business's real chat, to try right here ──
  Future<void> _sendPreview([String? text]) async {
    final message = (text ?? _previewCtrl.text).trim();
    final bot = _bot;
    if (message.isEmpty || bot == null || _previewBusy) return;
    final history = _preview.reversed.take(8).toList().reversed
        .map((m) => {'role': m.me ? 'user' : 'assistant', 'content': m.text}).toList();
    setState(() {
      _preview.add((me: true, text: message));
      _previewCtrl.clear();
      _previewError = null;
      _previewBusy = true;
    });
    _scrollPreview();
    try {
      final r = await _api.sandboxChat(widget.businessId, botId: bot.id, message: message, history: history,
          includeUnapproved: false);
      if (!mounted) return;
      setState(() => _preview.add((me: false, text: r.reply.trim().isEmpty ? 'Sorry, I could not answer that.' : r.reply.trim())));
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _preview.removeLast();
        _previewCtrl.text = message;
        _previewError = 'The chat could not answer just now. Try again.';
      });
    } finally {
      if (mounted) setState(() => _previewBusy = false);
      _scrollPreview();
    }
  }

  void _scrollPreview() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_previewScroll.hasClients) {
          _previewScroll.animateTo(_previewScroll.position.maxScrollExtent,
              duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
        }
      });

  Widget _bubble(bool me, String text) => Align(
        alignment: me ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
          margin: const EdgeInsets.only(bottom: 8),
          constraints: const BoxConstraints(maxWidth: 260),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
          decoration: BoxDecoration(
            color: me ? _brand : const Color(0xFF1E293B),
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(14),
              topRight: const Radius.circular(14),
              bottomLeft: Radius.circular(me ? 14 : 4),
              bottomRight: Radius.circular(me ? 4 : 14),
            ),
          ),
          child: Text(text, style: LGText.inter(size: 13.5, color: me ? Colors.white : const Color(0xFFE2E8F0), height: 1.4)),
        ),
      );

  Widget _previewCard() {
    final b = _business;
    final bot = _bot;
    final greeting = (bot?.greeting.isNotEmpty ?? false) ? bot!.greeting : 'Hi! I\'m ${bot?.name ?? 'here'}. How can I help you today?';
    return Column(key: const Key('chat-preview'), crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        const Icon(Icons.auto_awesome_rounded, size: 16, color: LGColors.cyan),
        const SizedBox(width: 6),
        Expanded(child: Text('What your customers see. Try it.', style: LGText.inter(size: 13, weight: FontWeight.w700))),
      ]),
      const SizedBox(height: 10),
      Container(
        height: 440,
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(26),
          border: Border.all(color: const Color(0xFF050814), width: 6),
          gradient: const LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter,
              colors: [Color(0xFA0F172A), Color(0xFC0A0E1A)]),
          boxShadow: [BoxShadow(color: _brand.withValues(alpha: .3), blurRadius: 40)],
        ),
        child: Column(children: [
          Container(
            padding: const EdgeInsets.fromLTRB(14, 14, 14, 12),
            decoration: BoxDecoration(
              gradient: LinearGradient(colors: [_brand.withValues(alpha: .22), LGColors.purple.withValues(alpha: .16)]),
              border: Border(bottom: BorderSide(color: Colors.white.withValues(alpha: .06))),
            ),
            child: Row(children: [
              Container(
                width: 36,
                height: 36,
                alignment: Alignment.center,
                decoration: BoxDecoration(color: _brand, borderRadius: BorderRadius.circular(12)),
                child: Text((b?.name ?? '?').isEmpty ? '?' : b!.name[0].toUpperCase(),
                    style: LGText.inter(size: 15, weight: FontWeight.w800, color: Colors.white)),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(b?.name ?? '', maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: LGText.inter(size: 14.5, weight: FontWeight.w700, color: Colors.white)),
                  Row(children: [
                    Container(width: 7, height: 7, decoration: const BoxDecoration(color: LGColors.green, shape: BoxShape.circle)),
                    const SizedBox(width: 5),
                    Flexible(
                      child: Text('${bot?.name ?? 'Assistant'} · replies instantly', maxLines: 1, overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
                    ),
                  ]),
                ]),
              ),
            ]),
          ),
          Expanded(
            child: ListView(controller: _previewScroll, padding: const EdgeInsets.all(12), children: [
              _bubble(false, greeting),
              for (final m in _preview) _bubble(m.me, m.text),
              if (_previewBusy)
                Align(
                  alignment: Alignment.centerLeft,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(color: const Color(0xFF1E293B), borderRadius: BorderRadius.circular(14)),
                    child: const SizedBox(width: 28, height: 10, child: LinearProgressIndicator(color: LGColors.textMuted,
                        backgroundColor: Colors.transparent)),
                  ),
                ),
            ]),
          ),
          if (_preview.isEmpty && bot != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
              child: Wrap(spacing: 6, runSpacing: 6, children: [
                for (final q in const ['What do you offer?', 'How much is it?', 'When are you open?'])
                  ActionChip(
                    label: Text(q, style: LGText.inter(size: 12, color: const Color(0xFFE2E8F0))),
                    backgroundColor: _brand.withValues(alpha: .12),
                    side: BorderSide(color: _brand.withValues(alpha: .5)),
                    shape: const StadiumBorder(),
                    onPressed: _previewBusy ? null : () => _sendPreview(q),
                  ),
              ]),
            ),
          Container(
            padding: const EdgeInsets.fromLTRB(10, 8, 8, 10),
            decoration: BoxDecoration(border: Border(top: BorderSide(color: Colors.white.withValues(alpha: .06)))),
            child: Row(children: [
              Expanded(
                child: TextField(
                  key: const Key('preview-input'),
                  controller: _previewCtrl,
                  enabled: bot != null,
                  maxLength: 500,
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => _sendPreview(),
                  style: LGText.inter(size: 13.5),
                  decoration: InputDecoration(
                    counterText: '',
                    hintText: 'Ask like a customer…',
                    isDense: true,
                    filled: true,
                    fillColor: const Color(0xFF0B1222),
                    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(99), borderSide: const BorderSide(color: Color(0xFF1E293B))),
                    enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(99), borderSide: const BorderSide(color: Color(0xFF1E293B))),
                    focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(99), borderSide: BorderSide(color: _brand)),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(
                tooltip: 'Send',
                style: IconButton.styleFrom(backgroundColor: _brand, foregroundColor: Colors.white),
                onPressed: _previewBusy || bot == null ? null : () => _sendPreview(),
                icon: const Icon(Icons.send_rounded, size: 18),
              ),
            ]),
          ),
        ]),
      ),
      if (_previewError != null)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(_previewError!, style: LGText.inter(size: 12, color: LGColors.danger)),
        ),
    ]);
  }

  Widget _stepCard(String kicker, String title, String sub, List<Widget> children, {Key? key}) => Container(
        key: key,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: LGColors.surface,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: LGColors.purple.withValues(alpha: .3)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Container(
              width: 34,
              height: 34,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(10),
                gradient: const LinearGradient(colors: [LGColors.cyan, LGColors.purple]),
              ),
              child: const Icon(Icons.language_rounded, size: 19, color: Colors.white),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(kicker.toUpperCase(),
                    style: LGText.inter(size: 10.5, weight: FontWeight.w800, color: LGColors.cyan).copyWith(letterSpacing: .8)),
                Text(title, style: LGText.inter(size: 16, weight: FontWeight.w700)),
                Text(sub, style: LGText.inter(size: 12, color: LGColors.textMuted)),
              ]),
            ),
          ]),
          const SizedBox(height: 14),
          ...children,
        ]),
      );

  Widget _inviteRow(InstallInvite invite) {
    final color = switch (invite.state) {
      'done' => LGColors.green,
      'opened' => LGColors.cyan,
      'not_sent' => LGColors.warning,
      _ => LGColors.textMuted,
    };
    return Padding(
      key: Key('invite-${invite.id}'),
      padding: const EdgeInsets.only(top: 6),
      child: Row(children: [
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
          decoration: BoxDecoration(color: color.withValues(alpha: .16), borderRadius: BorderRadius.circular(99)),
          child: Text(invite.stateLabel, style: LGText.inter(size: 11, weight: FontWeight.w700, color: color)),
        ),
        const SizedBox(width: 8),
        Expanded(child: Text(invite.who, maxLines: 1, overflow: TextOverflow.ellipsis, style: LGText.inter(size: 13))),
        IconButton(
          tooltip: 'Send on WhatsApp',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.share_rounded, size: 18),
          onPressed: () => _whatsApp('Hi${invite.name.isEmpty ? '' : ' ${invite.name}'}, could you add our chat '
              'to the website? Everything is here: ${invite.url}'),
        ),
        IconButton(
          tooltip: 'Copy their link',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.copy_rounded, size: 18),
          onPressed: () => _copy(invite.url, 'Link'),
        ),
        if (_canManage && invite.state != 'done')
          IconButton(
            tooltip: 'Cancel this link',
            visualDensity: VisualDensity.compact,
            icon: const Icon(Icons.close_rounded, size: 18),
            onPressed: () => _cancelInvite(invite),
          ),
      ]),
    );
  }

  Widget _siteState() {
    final on = _seen || _c?.state == 'CONNECTED';
    final tone = on ? LGColors.green : LGColors.warning;
    return Container(
      key: const Key('watch-status'),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: tone.withValues(alpha: .08),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: tone.withValues(alpha: .3)),
      ),
      child: Row(children: [
        Container(width: 11, height: 11, decoration: BoxDecoration(shape: BoxShape.circle, color: tone)),
        const SizedBox(width: 10),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(on ? 'It’s on your website' : 'Not on your website yet',
                style: LGText.inter(size: 14, weight: FontWeight.w700)),
            Text(on ? '$_host · nothing else to do.' : 'We’ll tell you the moment it’s there.',
                style: LGText.inter(size: 12, color: LGColors.textMuted)),
          ]),
        ),
      ]),
    );
  }

  Widget _choice(bool me, IconData icon, String title, String sub) {
    final on = _iDoIt == me;
    return Expanded(
      child: InkWell(
        key: Key(me ? 'choice-me' : 'choice-someone'),
        borderRadius: BorderRadius.circular(12),
        onTap: () => setState(() => _iDoIt = me),
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            color: on ? LGColors.cyan.withValues(alpha: .10) : LGColors.surfaceAlt,
            border: Border.all(color: on ? LGColors.cyan.withValues(alpha: .6) : Colors.transparent),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Icon(icon, size: 18, color: on ? LGColors.cyan : LGColors.textMuted),
            const SizedBox(height: 6),
            Text(title, style: LGText.inter(size: 13, weight: FontWeight.w700)),
            Text(sub, style: LGText.inter(size: 11.5, color: LGColors.textMuted)),
          ]),
        ),
      ),
    );
  }

  List<Widget> _someoneElse() => [
        if (_canManage) ...[
          TextField(
            controller: _inviteName,
            textCapitalization: TextCapitalization.words,
            decoration: const InputDecoration(labelText: 'Their name (optional)'),
          ),
          const SizedBox(height: 8),
          TextField(
            key: const Key('invite-email'),
            controller: _inviteEmail,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(labelText: 'Their email'),
          ),
          const SizedBox(height: 10),
          FilledButton.icon(
            onPressed: _inviting ? null : _sendInvite,
            icon: _inviting
                ? const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.send_rounded, size: 16),
            label: Text(_inviting ? 'Sending…' : 'Send'),
          ),
        ],
        if (_inviteError != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(_inviteError!, style: LGText.inter(size: 12, color: LGColors.danger)),
          ),
        if (_inviteNotice != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(_inviteNotice!, style: LGText.inter(size: 12, color: LGColors.green)),
          ),
        ..._invites.map(_inviteRow),
      ];

  List<Widget> _myself() {
    final snippet = _snippet ?? '';
    final steps = ['Copy this code.', ...?_info?.steps];
    return [
      for (var i = 0; i < steps.length; i++)
        Padding(
          padding: const EdgeInsets.only(bottom: 4),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            SizedBox(width: 20, child: Text('${i + 1}.', style: LGText.inter(size: 12.5, color: LGColors.textMuted))),
            Expanded(child: Text(steps[i], style: LGText.inter(size: 12.5))),
          ]),
        ),
      const SizedBox(height: 6),
      Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(color: LGColors.background, borderRadius: BorderRadius.circular(10)),
        child: SelectableText(snippet, style: LGText.inter(size: 11.5).copyWith(fontFamily: 'monospace')),
      ),
      const SizedBox(height: 10),
      Wrap(spacing: 8, runSpacing: 8, children: [
        FilledButton.icon(
          onPressed: snippet.isEmpty ? null : () => _copy(snippet, 'Code'),
          icon: const Icon(Icons.copy_rounded, size: 16),
          label: const Text('Copy code'),
        ),
        OutlinedButton.icon(
          onPressed: _checking ? null : _checkSite,
          icon: _checking
              ? const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.refresh_rounded, size: 16),
          label: Text(_checking ? 'Looking…' : 'I’ve added it'),
        ),
      ]),
      if (_check != null && _check!['found'] != true)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(
            _check!['reason'] == 'unreachable'
                ? 'We couldn’t open your website just now. We’ll keep trying.'
                : 'Not there yet. It can take a minute after you publish; we’ll keep looking.',
            style: LGText.inter(size: 12, color: LGColors.textMuted),
          ),
        ),
    ];
  }

  List<Widget> _hint(String text) =>
      [Text(text, style: LGText.inter(size: 12.5, color: LGColors.textMuted))];

  /// What the website card shows below its status line.
  List<Widget> _websiteBody(WebsiteConnection c) {
    final next = _next;
    if (c.state == 'CONNECTED') {
      return [
        if (c.siteUrl != null)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => launchUrl(Uri.parse(c.siteUrl!), mode: LaunchMode.externalApplication),
              icon: const Icon(Icons.open_in_new_rounded, size: 16),
              label: const Text('Open my website'),
            ),
          ),
      ];
    }
    if (next?.type == 'manual_install') {
      return [
        ..._hint('1. Download the LeadGenius plugin.\n2. In WordPress, go to Plugins → Add New → Upload, and choose the file.\n'
            '3. Activate it and press Connect. You’ll come straight back here.'),
        const SizedBox(height: 10),
        FilledButton.icon(
          onPressed: () => launchUrl(Uri.parse('${ApiClient.baseUrl}${next!.downloadUrl}'), mode: LaunchMode.externalApplication),
          icon: const Icon(Icons.download_rounded, size: 16),
          label: const Text('Download plugin'),
        ),
        if (next?.adminUrl != null)
          OutlinedButton.icon(
            onPressed: () => launchUrl(Uri.parse(next!.adminUrl!), mode: LaunchMode.externalApplication),
            icon: const Icon(Icons.open_in_new_rounded, size: 16),
            label: const Text('Open WordPress'),
          ),
      ];
    }
    if (next?.type == 'redirect' && next?.url != null) {
      return [
        FilledButton.icon(
          onPressed: () => launchUrl(Uri.parse(next!.url!), mode: LaunchMode.externalApplication),
          icon: const Icon(Icons.open_in_new_rounded, size: 16),
          label: const Text('Continue connecting'),
        ),
      ];
    }
    if (next == null && c.state == 'PENDING') return _hint('Connecting your website… this page updates by itself.');
    if (_seen) return const [];
    return [
      Row(children: [
        _choice(false, Icons.person_outline_rounded, 'Someone else runs it', 'We email them the steps'),
        const SizedBox(width: 10),
        _choice(true, Icons.touch_app_outlined, 'I’ll do it myself', 'About two minutes'),
      ]),
      const SizedBox(height: 12),
      ...(_iDoIt ? _myself() : _someoneElse()),
    ];
  }

  Widget _settings(WebsiteConnection c) {
    final b = _business;
    Widget row(String title, String sub, Widget action) => Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: LGText.inter(size: 13.5, weight: FontWeight.w700)),
                Text(sub, style: LGText.inter(size: 12, color: LGColors.textMuted)),
              ]),
            ),
            const SizedBox(width: 10),
            action,
          ]),
        );
    return Container(
      decoration: BoxDecoration(color: LGColors.surface, borderRadius: BorderRadius.circular(18)),
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          key: const Key('chat-settings'),
          leading: const Icon(Icons.tune_rounded, size: 20),
          title: Text('Chat settings', style: LGText.inter(size: 14, weight: FontWeight.w600)),
          childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 4),
          children: [
            if (b?.status == 'LIVE')
              row('Pause the chat', 'Stop answering customers for a while.',
                  OutlinedButton(onPressed: _busy ? null : () => _act('pause'), child: const Text('Pause')))
            else if (b?.status == 'PAUSED')
              row('Chat is paused', 'Customers can’t chat right now.',
                  FilledButton(onPressed: _busy ? null : () => _act('resume'), child: const Text('Turn back on'))),
            if (c.state == 'CONNECTED' || c.state == 'PENDING')
              row('Disconnect website', 'Your conversations and leads stay saved.',
                  OutlinedButton(onPressed: _disconnect, child: const Text('Disconnect'))),
            if (_seen && (_snippet ?? '').isNotEmpty)
              row('Chat code', 'The line on your website.',
                  OutlinedButton(onPressed: () => _copy(_snippet!, 'Code'), child: const Text('Copy'))),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    context.watch<AppState>();
    final b = _business;
    final c = _c;
    final canManage = _canManage;
    final showForm = canManage && c?.state != 'CONNECTED' && _next == null && ((b?.websiteUrl ?? '').isEmpty || _editUrl);
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(title: Text('Website chat', style: LGText.orbitron(size: 16)), actions: const [PageHelpButton('install')]),
      body: c == null
          ? Center(
              child: _loadFailed
                  ? TextButton(onPressed: _load, child: const Text('Could not load. Tap to try again.'))
                  : const CircularProgressIndicator(color: LGColors.cyan),
            )
          : RefreshIndicator(
              onRefresh: () async {
                await _app.refreshSelectedBusiness().catchError((_) {});
                await _load();
              },
              child: ListView(padding: const EdgeInsets.all(16), children: [
                GuideTarget('install.status', child: _heroCard()),
                if (!canManage)
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text('Only the business owner or an admin can change the website chat.',
                        style: LGText.inter(size: 12, color: LGColors.textMuted)),
                  ),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
                  ),
                const SizedBox(height: 18),
                _previewCard(),
                const SizedBox(height: 18),
                GuideTarget('install.site', child: _stepCard(key: _siteKey, _seen || c.state == 'CONNECTED' ? 'Done' : 'Next step', 'Put the chat on your website',
                    'A chat button on every page of your site.', [
                  if (showForm) ...[
                    Text('What’s your website address?', style: LGText.inter(size: 13.5, weight: FontWeight.w600)),
                    const SizedBox(height: 8),
                    TextField(
                      controller: _urlCtrl,
                      keyboardType: TextInputType.url,
                      decoration: const InputDecoration(hintText: 'yourbusiness.com', prefixIcon: Icon(Icons.language_rounded)),
                    ),
                    const SizedBox(height: 10),
                    FilledButton(onPressed: _busy ? null : _connect, child: Text(_busy ? 'Looking…' : 'Continue')),
                  ] else ...[
                    _siteState(),
                    const SizedBox(height: 12),
                    ..._websiteBody(c),
                    if (canManage && c.state != 'CONNECTED')
                      Align(
                        alignment: Alignment.centerLeft,
                        child: TextButton(
                          onPressed: () => setState(() {
                            _editUrl = true;
                            _next = null;
                          }),
                          child: const Text('Change website address'),
                        ),
                      ),
                  ],
                ])),
                if (canManage) ...[
                  const SizedBox(height: 14),
                  _settings(c),
                ],
              ]),
            ),
    );
  }
}
