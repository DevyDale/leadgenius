// Unified inbox (LeadGenius 3.0 Phase 4, docs/OMNICHANNEL.md): website chat,
// email, WhatsApp, Instagram, Messenger and SMS conversations in one list,
// with the same rules as the website - replies go out on the conversation's
// own channel, replying takes the conversation over from the AI, and when a
// channel cannot be used (closed 24-hour window, customer opted out, channel
// not connected) the server says why and nothing is sent. The app shows
// channel connection status only; connecting channels and their keys stay on
// the website for owners and admins.
import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import '../widgets/page_help.dart';

IconData channelIcon(String type) => switch (type) {
  'EMAIL' => Icons.email_outlined,
  'WHATSAPP' => Icons.chat_outlined,
  'INSTAGRAM' => Icons.camera_alt_outlined,
  'MESSENGER' => Icons.messenger_outline_rounded,
  'SMS' => Icons.sms_outlined,
  _ => Icons.language_rounded,
};

Color _deliveryColor(String status) => switch (status) {
  'FAILED' || 'UNKNOWN' => LGColors.danger,
  'DELIVERED' || 'READ' => LGColors.green,
  _ => LGColors.textMuted,
};

class InboxScreen extends StatefulWidget {
  final int businessId;
  final int userId;
  final bool canManage;
  /// embedded: shown as the Inbox tab (shared tab header, no app bar).
  final bool embedded;
  final String businessName;
  /// Requests that arrive outside a chat, shown under the header.
  final Widget? shortcuts;
  const InboxScreen({
    super.key,
    required this.businessId,
    this.userId = 0,
    this.canManage = false,
    this.embedded = false,
    this.businessName = '',
    this.shortcuts,
  });
  @override
  State<InboxScreen> createState() => _InboxScreenState();
}

class _InboxScreenState extends State<InboxScreen> {
  static const _views = {'OPEN': 'Open', 'WAITING': 'Waiting', 'MINE': 'Mine', 'CLOSED': 'Closed'};
  final _api = DashboardApi.instance;
  final _search = TextEditingController();
  final List<InboxRow> _rows = [];
  InboxPage? _page;
  String _view = 'OPEN';
  String _channel = '';
  bool _unread = false;
  bool _loading = true;
  String? _error;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _load();
    _poll = Timer.periodic(const Duration(seconds: 20), (_) => _load(quiet: true));
  }

  @override
  void dispose() {
    _poll?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _load({bool more = false, bool quiet = false}) async {
    if (!quiet) setState(() => _loading = true);
    try {
      final page = await _api.inbox(
        widget.businessId,
        status: _view == 'MINE' ? 'OPEN' : _view,
        assignee: _view == 'MINE' ? 'me' : '',
        channel: _channel,
        unread: _unread,
        q: _search.text.trim(),
        offset: more ? (_page?.nextOffset ?? 0) : 0,
      );
      if (!mounted) return;
      // A background refresh never shortens a list the person has paged through.
      if (quiet && _rows.length > page.results.length) return;
      setState(() {
        if (!more) _rows.clear();
        _rows.addAll(page.results);
        _page = page;
        _error = null;
      });
    } catch (e) {
      if (mounted && !quiet) setState(() => _error = crmError(e, 'Could not load the inbox.'));
    } finally {
      if (mounted && !quiet) setState(() => _loading = false);
    }
  }

  Future<void> _open(InboxRow row) async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => InboxConversationScreen(
        businessId: widget.businessId, conversationId: row.id, userId: widget.userId, canManage: widget.canManage),
    ));
    if (mounted) _load(quiet: true);
  }

  String _preview(InboxRow r) {
    final who = switch (r.lastRole) { 'STAFF' => 'You: ', 'ASSISTANT' => 'AI: ', _ => '' };
    return '$who${r.lastText}';
  }

  void _openChannels() => Navigator.of(context).push(
    MaterialPageRoute(builder: (_) => ChannelStatusScreen(businessId: widget.businessId)),
  );

  Future<void> _pickChannel() async {
    final picked = await showModalBottomSheet<String>(
      context: context,
      builder: (c) => SafeArea(
        child: ListView(shrinkWrap: true, padding: const EdgeInsets.symmetric(vertical: 12), children: [
          for (final e in {'': 'All channels', ...channelLabels}.entries)
            ListTile(
              leading: Icon(e.key.isEmpty ? Icons.all_inbox_rounded : channelIcon(e.key)),
              title: Text(e.value),
              trailing: _channel == e.key ? const Icon(Icons.check_rounded, color: LGColors.cyan) : null,
              onTap: () => Navigator.pop(c, e.key),
            ),
        ]),
      ),
    );
    if (picked == null) return;
    setState(() => _channel = picked);
    _load();
  }

  Widget _filters() {
    String label(String key, String text) => switch (key) {
      'WAITING' when (_page?.waiting ?? 0) > 0 => '$text ${_page!.waiting}',
      'MINE' when (_page?.mine ?? 0) > 0 => '$text ${_page!.mine}',
      _ => text,
    };
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(children: [
        for (final v in _views.entries)
          Padding(
            padding: const EdgeInsets.only(right: 6),
            child: ChoiceChip(
              label: Text(label(v.key, v.value)),
              selected: _view == v.key,
              onSelected: (_) {
                setState(() => _view = v.key);
                _load();
              },
            ),
          ),
        FilterChip(
          label: const Text('Unread'),
          selected: _unread,
          onSelected: (on) {
            setState(() => _unread = on);
            _load();
          },
        ),
      ]),
    );
  }

  Widget _searchRow() => Row(children: [
    Expanded(
      child: TextField(
        controller: _search,
        textInputAction: TextInputAction.search,
        onSubmitted: (_) => _load(),
        decoration: const InputDecoration(
          isDense: true,
          prefixIcon: Icon(Icons.search_rounded),
          hintText: 'Search people or messages',
        ),
      ),
    ),
    const SizedBox(width: 8),
    IconButton.filledTonal(
      tooltip: _channel.isEmpty ? 'All channels' : channelLabel(_channel),
      onPressed: _pickChannel,
      icon: Icon(_channel.isEmpty ? Icons.tune_rounded : channelIcon(_channel),
          color: _channel.isEmpty ? LGColors.textMuted : LGColors.cyan),
    ),
  ]);

  @override
  Widget build(BuildContext context) {
    final list = RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: EdgeInsets.fromLTRB(16, widget.embedded ? 20 : 8, 16, 110),
        physics: const AlwaysScrollableScrollPhysics(),
        children: [
          if (widget.embedded) ...[
            LGTabHeader(
              icon: Icons.inbox_rounded,
              title: 'Inbox',
              subtitle: widget.businessName,
              actions: [
                const PageHelpButton('inbox'),
                IconButton(tooltip: 'Channels', icon: const Icon(Icons.cable_rounded), onPressed: _openChannels),
              ],
            ),
            const SizedBox(height: 14),
            if (widget.shortcuts != null) ...[
              widget.shortcuts!,
              const SizedBox(height: 12),
            ],
          ],
          _searchRow(),
          const SizedBox(height: 10),
          _filters(),
          crmErrorText(_error),
          const SizedBox(height: 6),
          if (_loading && _rows.isEmpty)
            const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
          if (!_loading && _rows.isEmpty && _error == null)
            LGEmptyState(
              icon: Icons.mark_chat_read_rounded,
              title: _view == 'OPEN' && !_unread ? 'All caught up' : 'Nothing here',
              subtitle: 'Website chat, email, WhatsApp and SMS land here.',
            ),
          for (final r in _rows) _InboxTile(row: r, preview: _preview(r), onTap: () => _open(r)),
          if (_page?.nextOffset != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Center(
                child: OutlinedButton(onPressed: _loading ? null : () => _load(more: true), child: const Text('Load more')),
              ),
            ),
        ],
      ),
    );
    if (widget.embedded) return list;
    return Scaffold(
      appBar: AppBar(
        title: Text('Inbox', style: LGText.orbitron(size: 16)),
        actions: [
          const PageHelpButton('inbox'),
          IconButton(tooltip: 'Channels', icon: const Icon(Icons.cable_rounded), onPressed: _openChannels),
        ],
      ),
      body: list,
    );
  }
}

String _initials(String name) {
  final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
  if (parts.isEmpty) return '?';
  return (parts.length == 1 ? parts.first[0] : parts.first[0] + parts.last[0]).toUpperCase();
}

String _shortWhen(DateTime? d) {
  if (d == null) return '';
  final t = d.toLocal(), now = DateTime.now();
  String two(int n) => n.toString().padLeft(2, '0');
  if (t.year == now.year && t.month == now.month && t.day == now.day) return '${two(t.hour)}:${two(t.minute)}';
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${t.day} ${months[t.month - 1]}';
}

/// One conversation in the list: avatar with the channel, name, time,
/// one-line preview, and only the states that need attention.
class _InboxTile extends StatelessWidget {
  final InboxRow row;
  final String preview;
  final VoidCallback onTap;
  const _InboxTile({required this.row, required this.preview, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final r = row;
    final colors = const [LGColors.purple, LGColors.pink, LGColors.cyan, LGColors.green];
    final tint = colors[r.displayName.hashCode.abs() % colors.length];
    final pills = <Widget>[
      if (r.waiting) crmPill('Waiting', LGColors.danger)
      else if (r.status == 'ESCALATED') crmPill('With ${r.handledBy?.name ?? 'the team'}', LGColors.warning)
      else if (r.status == 'CLOSED') crmPill('Closed', LGColors.textMuted),
      if (r.priority == 'URGENT') crmPill('Urgent', LGColors.danger)
      else if (r.priority == 'HIGH') crmPill('High', LGColors.warning),
      if (r.assignedTo != null) crmPill(r.assignedTo!.name, LGColors.purple),
    ];
    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: Material(
        color: r.unread ? LGColors.surfaceAlt : LGColors.surface,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 11, 12, 11),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Stack(clipBehavior: Clip.none, children: [
                CircleAvatar(
                  radius: 21,
                  backgroundColor: tint.withValues(alpha: .85),
                  child: Text(_initials(r.displayName),
                      style: LGText.inter(size: 14, weight: FontWeight.w800, color: Colors.white)),
                ),
                Positioned(
                  right: -3,
                  bottom: -3,
                  child: Container(
                    padding: const EdgeInsets.all(2.5),
                    decoration: BoxDecoration(
                      color: LGColors.background,
                      shape: BoxShape.circle,
                      border: Border.all(color: LGColors.border),
                    ),
                    child: Icon(channelIcon(r.channelType), size: 11, color: LGColors.cyan,
                        semanticLabel: channelLabel(r.channelType)),
                  ),
                ),
              ]),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Expanded(
                      child: Text(r.displayName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: LGText.inter(size: 14.5, weight: r.unread ? FontWeight.w800 : FontWeight.w600)),
                    ),
                    Text(_shortWhen(r.lastAt),
                        style: LGText.inter(size: 11, color: r.unread ? LGColors.cyan : LGColors.textMuted)),
                  ]),
                  const SizedBox(height: 3),
                  Row(children: [
                    Expanded(
                      child: Text(
                        r.subject.isNotEmpty ? '${r.subject} · $preview' : preview,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: LGText.inter(
                            size: 12.5, height: 1.35, color: r.unread ? LGColors.textPrimary : LGColors.textMuted),
                      ),
                    ),
                    if (r.unread)
                      Container(
                        width: 8,
                        height: 8,
                        margin: const EdgeInsets.only(left: 8),
                        decoration: const BoxDecoration(color: LGColors.cyan, shape: BoxShape.circle),
                      ),
                  ]),
                  if (pills.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Wrap(spacing: 4, runSpacing: 4, children: pills),
                  ],
                ]),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

class InboxConversationScreen extends StatefulWidget {
  final int businessId, conversationId, userId;
  final bool canManage;
  const InboxConversationScreen({
    super.key,
    required this.businessId,
    required this.conversationId,
    this.userId = 0,
    this.canManage = false,
  });
  @override
  State<InboxConversationScreen> createState() => _InboxConversationScreenState();
}

class _InboxConversationScreenState extends State<InboxConversationScreen> {
  final _api = DashboardApi.instance;
  final _reply = TextEditingController();
  final List<(String, List<int>)> _files = [];
  final _note = TextEditingController();
  final _scroll = ScrollController();
  InboxConversation? _c;
  List<Assignee> _team = const [];
  String? _error, _message;
  bool _busy = false;
  Timer? _poll;

  @override
  void initState() {
    super.initState();
    _load();
    _api.inboxAssignees(widget.businessId).then((t) {
      if (mounted) setState(() => _team = t);
    }).catchError((_) {});
    _poll = Timer.periodic(const Duration(seconds: 8), (_) {
      if (!_busy) _load(quiet: true);
    });
  }

  @override
  void dispose() {
    _poll?.cancel();
    _reply.dispose();
    _note.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _load({bool quiet = false}) async {
    try {
      final c = await _api.inboxConversation(widget.businessId, widget.conversationId);
      if (!mounted) return;
      setState(() {
        _c = c;
        if (!quiet) _error = null;
      });
    } catch (e) {
      if (mounted && !quiet) setState(() => _error = crmError(e, 'Could not load the conversation.'));
    }
  }

  Future<void> _act(Future<Object?> Function() run, String ok, String fallback) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _message = null;
    });
    try {
      final result = await run();
      if (!mounted) return;
      if (result is InboxConversation) {
        setState(() => _c = result);
      } else {
        await _load();
      }
      if (mounted) setState(() => _message = ok);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, fallback));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _send({bool close = false}) async {
    final text = _reply.text.trim();
    if (text.isEmpty) return;
    final website = _c?.channelType == 'WEBSITE';
    final files = List.of(_files);
    await _act(() async {
      if (files.isEmpty) {
        await _api.inboxReply(widget.businessId, widget.conversationId, text, close: close);
      } else {
        await _api.uploadMany('${_api.bizPath(widget.businessId)}/inbox/${widget.conversationId}/reply/', 'attachments',
            files, 'Your reply was not sent.', fields: {'message': text, if (close) 'resolve': 'true'}, ok: const {201});
      }
      return null;
    }, website ? 'Reply sent.' : 'Reply queued. Its delivery status shows under the message.', 'Your reply was not sent.');
    if (_error == null) {
      _reply.clear();
      setState(() => _files.clear());
    }
  }

  Future<void> _attach() async {
    final picked = await FilePicker.pickFiles();
    if (picked.isEmpty) return;
    final added = <(String, List<int>)>[];
    for (final f in picked.take(5 - _files.length)) {
      final size = f.lengthSync() ?? await f.length() ?? 0;
      if (size > 10 * 1024 * 1024) {
        if (mounted) setState(() => _error = '${f.name} is larger than 10 MB.');
        continue;
      }
      added.add((f.name, await f.readAsBytes()));
    }
    if (mounted) setState(() => _files.addAll(added));
  }

  Future<void> _sendTemplate(String name) async {
    final params = await showDialog<List<String>>(context: context, builder: (_) => _TemplateDialog(name: name));
    if (params == null) return;
    await _act(() async {
      await _api.inboxTemplateReply(widget.businessId, widget.conversationId, name, params);
      return null;
    }, 'Template queued.', 'The template was not sent.');
  }

  Future<void> _addNote() async {
    final text = _note.text.trim();
    if (text.isEmpty) return;
    await _act(() async {
      await _api.addConversationNote(widget.businessId, widget.conversationId, text);
      return null;
    }, 'Note added.', 'Could not add the note.');
    if (_error == null) _note.clear();
  }

  String _sender(InboxMessage m, InboxConversation c) => switch (m.role) {
    'VISITOR' => c.contactName.isNotEmpty ? c.contactName : 'Customer',
    'STAFF' => m.sender.isNotEmpty ? m.sender : 'Team',
    _ => m.agent.isNotEmpty ? 'AI · ${m.agent}' : 'AI',
  };

  Widget _bubble(InboxMessage m, InboxConversation c) {
    final mine = m.role != 'VISITOR';
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.82),
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: m.role == 'STAFF' ? LGColors.cyan.withValues(alpha: 0.14) : LGColors.surfaceAlt,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: LGColors.border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${_sender(m, c)}${m.channelType.isNotEmpty && m.channelType != c.channelType ? ' · ${channelLabel(m.channelType)}' : ''} · ${crmWhen(m.createdAt)}',
              style: LGText.inter(size: 11, color: LGColors.textMuted),
            ),
            if (m.subject.isNotEmpty && m.role == 'VISITOR')
              Text(m.subject, style: LGText.inter(size: 13, weight: FontWeight.w700)),
            const SizedBox(height: 2),
            SelectableText(m.text, style: LGText.inter(size: 14)),
            for (final a in m.attachments)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  a.status == 'STORED'
                      ? '📎 ${a.filename} (open it on the website)'
                      : '⛔ ${a.filename}: ${a.rejectReason.isEmpty ? 'not kept' : a.rejectReason}',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
              ),
            if (m.role == 'VISITOR' && m.senderAuthenticated == false)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text('The sender\'s email could not be authenticated. Be careful with requests to change details.',
                    style: LGText.inter(size: 12, color: LGColors.warning)),
              ),
            if (m.auto.isNotEmpty)
              Text('Automatic message', style: LGText.inter(size: 11, color: LGColors.textMuted)),
            if (m.deliveryStatus.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Wrap(
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 6,
                  children: [
                    Text(
                      '${deliveryLabel(m.deliveryStatus)}${m.deliveryError.isNotEmpty ? ' · ${m.deliveryError}' : ''}',
                      style: LGText.inter(size: 12, color: _deliveryColor(m.deliveryStatus)),
                    ),
                    if (m.canRetry && (m.role == 'STAFF' || widget.canManage))
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () => _act(() async {
                                  await _api.retryMessage(widget.businessId, m.id);
                                  return null;
                                }, 'Queued to send again.', 'Could not send it again.'),
                        child: const Text('Send again'),
                      ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _replyBox(InboxConversation c) {
    final r = c.reply;
    if (r == null) return const SizedBox.shrink();
    if (!r.canReply) {
      return CrmSection(
        title: 'Reply',
        children: [
          crmNote(r.message.isEmpty ? 'You cannot reply on this channel right now.' : r.message),
          if (r.templates.isNotEmpty) ...[
            crmNote('You can still send one of your approved templates.'),
            Wrap(spacing: 8, children: [
              for (final t in r.templates)
                OutlinedButton(onPressed: _busy ? null : () => _sendTemplate(t), child: Text(t)),
            ]),
          ],
        ],
      );
    }
    return CrmSection(
      title: 'Reply',
      subtitle: 'As you on ${r.channelName.isEmpty ? channelLabel(r.channelType) : r.channelName}'
          '${r.to.isEmpty ? '' : ' to ${r.to}'}. Replying takes the conversation over from the AI.'
          '${r.windowClosesAt == null ? '' : ' You can reply freely until ${crmWhen(r.windowClosesAt)}.'}',
      children: [
        TextField(
          controller: _reply,
          minLines: 2,
          maxLines: 6,
          maxLength: r.maxLength,
          decoration: const InputDecoration(hintText: 'Write a reply…'),
        ),
        if (c.status == 'CLOSED') crmNote('Replying reopens this conversation.'),
        if (_files.isNotEmpty)
          Wrap(spacing: 6, runSpacing: 4, children: [
            for (final (i, f) in _files.indexed)
              InputChip(
                avatar: const Icon(Icons.attach_file_rounded, size: 16),
                label: Text(f.$1, overflow: TextOverflow.ellipsis),
                onDeleted: () => setState(() => _files.removeAt(i)),
              ),
          ]),
        Wrap(spacing: 8, children: [
          if (r.attachments && _files.length < 5)
            IconButton(
              tooltip: 'Attach files (up to 5)',
              onPressed: _busy ? null : _attach,
              icon: const Icon(Icons.attach_file_rounded),
            ),
          FilledButton.icon(
            onPressed: _busy ? null : () => _send(),
            icon: const Icon(Icons.send_rounded, size: 18),
            label: const Text('Send'),
          ),
          OutlinedButton(onPressed: _busy ? null : () => _send(close: true), child: const Text('Send and close')),
        ]),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = _c;
    if (c == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Conversation')),
        body: _error == null
            ? const Center(child: CircularProgressIndicator())
            : Padding(padding: const EdgeInsets.all(16), child: crmErrorText(_error)),
      );
    }
    final mineHandling = c.handledBy != null && c.handledBy!.id == widget.userId;
    final statusLine = c.status == 'CLOSED'
        ? ('Closed', LGColors.textMuted)
        : c.handledBy != null
        ? ('${mineHandling ? 'You are' : '${c.handledBy!.name} is'} handling this · AI replies paused', LGColors.warning)
        : c.status == 'ESCALATED'
        ? ('Waiting for your team · AI replies paused', LGColors.danger)
        : ('AI is answering', LGColors.green);
    return Scaffold(
      appBar: AppBar(
        title: Text(c.title, overflow: TextOverflow.ellipsis),
        actions: [
          PopupMenuButton<String>(
            tooltip: 'More',
            onSelected: (v) => switch (v) {
              'close' => _act(() => _api.updateInboxConversation(widget.businessId, c.id, {'status': 'CLOSED'}), 'Closed.', 'Could not close it.'),
              'reopen' => _act(() => _api.updateInboxConversation(widget.businessId, c.id, {'status': 'ESCALATED'}), 'Reopened.', 'Could not reopen it.'),
              _ => null,
            },
            itemBuilder: (_) => [
              if (c.status != 'CLOSED') const PopupMenuItem(value: 'close', child: Text('Close conversation'))
              else const PopupMenuItem(value: 'reopen', child: Text('Reopen')),
            ],
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          controller: _scroll,
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
          children: [
            Row(children: [
              Icon(channelIcon(c.channelType), size: 16, color: LGColors.textMuted),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  [channelLabel(c.channelType), if (c.contactAddress.isNotEmpty) c.contactAddress,
                    if (c.locationName.isNotEmpty) c.locationName, if (c.departmentName.isNotEmpty) c.departmentName].join(' · '),
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
              ),
            ]),
            if (c.subject.isNotEmpty)
              Padding(padding: const EdgeInsets.only(top: 4), child: Text(c.subject, style: LGText.inter(size: 14, weight: FontWeight.w700))),
            const SizedBox(height: 8),
            Align(alignment: Alignment.centerLeft, child: crmPill(statusLine.$1, statusLine.$2)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [
              if (!mineHandling)
                FilledButton.icon(
                  onPressed: _busy || c.status == 'CLOSED'
                      ? null
                      : () => _act(() => _api.takeOverConversation(widget.businessId, c.id),
                          'You are handling this conversation. The AI will not reply.', 'Could not take over.'),
                  icon: const Icon(Icons.pan_tool_alt_outlined, size: 18),
                  label: const Text('Take over'),
                ),
              if (c.handledBy != null && (mineHandling || widget.canManage))
                OutlinedButton.icon(
                  onPressed: _busy ? null : () => _act(() => _api.releaseConversation(widget.businessId, c.id), 'Handed back to the AI.', 'Could not hand it back.'),
                  icon: const Icon(Icons.smart_toy_outlined, size: 18),
                  label: const Text('Hand back to AI'),
                ),
            ]),
            const SizedBox(height: 8),
            Row(children: [
              Expanded(
                child: DropdownButtonFormField<int>(
                  initialValue: c.assignedTo?.id ?? 0,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Assigned to', isDense: true),
                  items: [
                    const DropdownMenuItem(value: 0, child: Text('Nobody')),
                    for (final m in _team) DropdownMenuItem(value: m.id, child: Text(m.name, overflow: TextOverflow.ellipsis)),
                    if (c.assignedTo != null && !_team.any((m) => m.id == c.assignedTo!.id))
                      DropdownMenuItem(value: c.assignedTo!.id, child: Text(c.assignedTo!.name)),
                  ],
                  onChanged: _busy
                      ? null
                      : (v) => _act(() => _api.updateInboxConversation(widget.businessId, c.id, {'assigned_to': v == 0 ? null : v}),
                          'Saved.', 'Could not assign it.'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: c.priority.isEmpty ? 'NORMAL' : c.priority,
                  decoration: const InputDecoration(labelText: 'Priority', isDense: true),
                  items: const [
                    DropdownMenuItem(value: 'LOW', child: Text('Low')),
                    DropdownMenuItem(value: 'NORMAL', child: Text('Normal')),
                    DropdownMenuItem(value: 'HIGH', child: Text('High')),
                    DropdownMenuItem(value: 'URGENT', child: Text('Urgent')),
                  ],
                  onChanged: _busy
                      ? null
                      : (v) => _act(() => _api.updateInboxConversation(widget.businessId, c.id, {'priority': v}), 'Saved.', 'Could not save the priority.'),
                ),
              ),
            ]),
            if (_message != null) crmNote(_message!, color: LGColors.green),
            crmErrorText(_error),
            const SizedBox(height: 8),
            for (final m in c.messages) _bubble(m, c),
            const SizedBox(height: 8),
            _replyBox(c),
            CrmSection(
              title: 'Customer',
              children: [
                if (c.customer == null)
                  crmNote('Not linked to a customer profile yet.')
                else ...[
                  Text(c.customer!.name, style: LGText.inter(size: 15, weight: FontWeight.w700)),
                  for (final ct in c.customer!.contacts)
                    Text('${ct.value} · ${ct.verified ? 'verified' : 'not verified'}',
                        style: LGText.inter(size: 13, color: ct.verified ? LGColors.green : LGColors.textMuted)),
                  for (final o in c.customer!.optedOut) crmNote('Opted out: $o', color: LGColors.danger),
                  for (final f in c.customer!.facts) crmNote('• $f'),
                ],
                for (final l in c.leads) crmNote('Lead: $l'),
                for (final d in c.deals) crmNote('Deal: $d'),
                for (final f in c.followUps) crmNote('Follow-up: $f'),
              ],
            ),
            CrmSection(
              title: 'Team notes',
              subtitle: 'Only your team sees these.',
              children: [
                for (final n in c.notes) crmNote('${n.author} · ${crmWhen(n.createdAt)}\n${n.text}'),
                Row(children: [
                  Expanded(child: TextField(controller: _note, maxLength: 2000, decoration: const InputDecoration(hintText: 'Add a note', isDense: true))),
                  IconButton(tooltip: 'Add note', onPressed: _busy ? null : _addNote, icon: const Icon(Icons.note_add_outlined)),
                ]),
              ],
            ),
            if (c.aiHandovers.isNotEmpty)
              CrmSection(title: 'AI handovers', children: [for (final h in c.aiHandovers) crmNote(h)]),
          ],
        ),
      ),
    );
  }
}

class _TemplateDialog extends StatefulWidget {
  final String name;
  const _TemplateDialog({required this.name});
  @override
  State<_TemplateDialog> createState() => _TemplateDialogState();
}

class _TemplateDialogState extends State<_TemplateDialog> {
  final _values = TextEditingController();

  @override
  void dispose() {
    _values.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('Send "${widget.name}"'),
    content: TextField(controller: _values, decoration: const InputDecoration(labelText: 'Values, separated by |')),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(
        onPressed: () => Navigator.of(context).pop(
          _values.text.split('|').map((s) => s.trim()).where((s) => s.isNotEmpty).toList(),
        ),
        child: const Text('Send template'),
      ),
    ],
  );
}

/// Read-only connection status for every channel. Connecting, keys and
/// webhooks are managed on the website by owners and admins.
class ChannelStatusScreen extends StatefulWidget {
  final int businessId;
  const ChannelStatusScreen({super.key, required this.businessId});
  @override
  State<ChannelStatusScreen> createState() => _ChannelStatusScreenState();
}

class _ChannelStatusScreenState extends State<ChannelStatusScreen> {
  late Future<ChannelOverview> _future = DashboardApi.instance.channelOverview(widget.businessId);

  Color _color(String integration) => switch (integration) {
    'messages_verified' || 'live' => LGColors.green,
    'connected_untested' => LGColors.cyan,
    'error' => LGColors.danger,
    'awaiting_credentials' => LGColors.warning,
    _ => LGColors.textMuted,
  };

  Widget _tile(ChannelStatus c) => Card(
    margin: const EdgeInsets.only(top: 8),
    child: ListTile(
      leading: Icon(channelIcon(c.channelType), color: LGColors.cyan),
      title: Text(c.name),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SizedBox(height: 4),
          crmPill(c.stateLabel, _color(c.integration)),
          if (c.providerLabel.isNotEmpty) Text(c.providerLabel),
          if (c.healthDetail.isNotEmpty) Text(c.healthDetail, style: LGText.inter(size: 12, color: LGColors.textMuted)),
          if (c.id != null)
            Text('Last received ${c.lastInboundAt == null ? 'never' : crmWhen(c.lastInboundAt)} · '
                'last sent ${c.lastOutboundAt == null ? 'never' : crmWhen(c.lastOutboundAt)}',
                style: LGText.inter(size: 12, color: LGColors.textMuted)),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Channels')),
    body: RefreshIndicator(
      onRefresh: () async {
        setState(() => _future = DashboardApi.instance.channelOverview(widget.businessId));
        await _future;
      },
      child: FutureBuilder<ChannelOverview>(
        future: _future,
        builder: (context, snap) {
          if (snap.hasError) {
            return ListView(padding: const EdgeInsets.all(16), children: [crmErrorText(crmError(snap.error!, 'Could not load channels.'))]);
          }
          final data = snap.data;
          if (data == null) return const Center(child: CircularProgressIndicator());
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
            children: [
              crmNote('A channel shows as working only after a real message has been received and sent on it.'
                  '${data.canManage ? ' Connect channels and manage their keys on the website.' : ''}'),
              _tile(data.website),
              for (final c in data.channels) _tile(c),
              if (data.channels.isEmpty) crmNote('No other channels are connected yet.'),
              if (data.communication.isNotEmpty) ...[
                const SizedBox(height: 16),
                Text('How the AI can offer to follow up', style: Theme.of(context).textTheme.titleSmall),
                crmNote('The AI only promises a follow-up by a working channel, and only when the customer gave an '
                    'address for it.'),
                for (final c in data.communication)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(_levelIcon(c.level), color: _levelColor(c.level), size: 20),
                    title: Text(c.label.isEmpty ? c.channel : '${c.label[0].toUpperCase()}${c.label.substring(1)}'),
                    // The server's own wording; the app only picks the colour.
                    subtitle: Text(c.stateLabel, style: TextStyle(color: _levelColor(c.level))),
                  ),
                if (!data.voiceCallsSupported && data.voiceCallsNote.isNotEmpty) crmNote(data.voiceCallsNote),
              ],
            ],
          );
        },
      ),
    ),
  );
}

Color _levelColor(String level) => switch (level) {
  'ok' => LGColors.green,
  'info' => LGColors.cyan,
  'warning' => LGColors.warning,
  'error' => LGColors.danger,
  _ => LGColors.textMuted,
};

IconData _levelIcon(String level) => switch (level) {
  'ok' => Icons.check_circle_outline,
  'info' => Icons.info_outline,
  'warning' => Icons.warning_amber_outlined,
  'error' => Icons.error_outline,
  _ => Icons.remove_circle_outline,
};
