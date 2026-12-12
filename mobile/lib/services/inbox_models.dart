// Unified inbox (LeadGenius 3.0 Phase 4, docs/OMNICHANNEL.md): the same
// conversations, channels and replies as the website inbox, from
// /api/receptionist/businesses/<id>/inbox/ and /channels/. Channel keys are
// never sent to the app; members get connection status only.
String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('${v ?? ''}') ?? 0;
int? _iOrNull(Object? v) => v == null ? null : (v is int ? v : int.tryParse('$v'));
List<Map<String, dynamic>> _list(Object? v) =>
    v is List ? v.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList() : const [];
Map<String, dynamic> _map(Object? v) => v is Map ? v.cast<String, dynamic>() : const {};
DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse('$v')?.toLocal();

const channelLabels = {
  'WEBSITE': 'Website chat',
  'EMAIL': 'Email',
  'WHATSAPP': 'WhatsApp',
  'INSTAGRAM': 'Instagram',
  'MESSENGER': 'Messenger',
  'SMS': 'SMS',
};

String channelLabel(String type) => channelLabels[type] ?? type;

/// A person reference ({id, name}) as the inbox API returns it.
class PersonRef {
  final int id;
  final String name;
  const PersonRef(this.id, this.name);
  static PersonRef? fromJson(Object? v) {
    final m = _map(v);
    return m.isEmpty ? null : PersonRef(_i(m['id']), _s(m['name']));
  }
}

class InboxRow {
  final int id;
  final String channelType, displayName, subject, contactAddress, status, priority, lastText, lastRole;
  final DateTime? lastAt;
  final bool waiting, unread;
  final PersonRef? assignedTo, handledBy;
  final String locationName;

  InboxRow.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      channelType = _s(j['channel_type']),
      displayName = _s(j['display_name']),
      subject = _s(j['subject']),
      contactAddress = _s(j['contact_address']),
      status = _s(j['status']),
      priority = _s(j['priority']),
      lastText = _s(_map(j['last_message'])['text']),
      lastRole = _s(_map(j['last_message'])['role']),
      lastAt = _date(_map(j['last_message'])['at']) ?? _date(j['last_activity']),
      waiting = j['waiting'] == true,
      unread = j['unread'] == true,
      assignedTo = PersonRef.fromJson(j['assigned_to']),
      handledBy = PersonRef.fromJson(j['handled_by']),
      locationName = _s(_map(j['location'])['name']);
}

class InboxPage {
  final List<InboxRow> results;
  final int? nextOffset;
  final int waiting, mine;

  InboxPage.fromJson(Map<String, dynamic> j)
    : results = _list(j['results']).map(InboxRow.fromJson).toList(),
      nextOffset = _iOrNull(j['next_offset']),
      waiting = _i(j['waiting']),
      mine = _i(j['mine']);
}

class InboxAttachment {
  final int id, size;
  final String filename, status, rejectReason;
  InboxAttachment.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      size = _i(j['size']),
      filename = _s(j['filename']),
      status = _s(j['status']),
      rejectReason = _s(j['reject_reason']);
}

class InboxMessage {
  final int id;
  final String role, text, channelType, sender, agent, deliveryStatus, deliveryError, subject, auto;
  final DateTime? createdAt;
  final bool? senderAuthenticated;
  final List<InboxAttachment> attachments;

  InboxMessage.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      role = _s(j['role']),
      text = _s(j['text']),
      channelType = _s(j['channel_type']),
      sender = _s(j['sender']),
      agent = _s(j['agent']),
      deliveryStatus = _s(j['delivery_status']),
      deliveryError = _s(j['delivery_error']),
      subject = _s(j['subject']),
      auto = _s(j['auto']),
      createdAt = _date(j['created_at']),
      senderAuthenticated = j['sender_authenticated'] is bool ? j['sender_authenticated'] as bool : null,
      attachments = _list(j['attachments']).map(InboxAttachment.fromJson).toList();

  bool get canRetry => deliveryStatus == 'FAILED' || deliveryStatus == 'UNKNOWN';
}

/// What a person sees under a sent message. "Sent" only means the provider
/// accepted it; "Delivered"/"Read" come from the provider's own reports.
String deliveryLabel(String status) => switch (status) {
  'QUEUED' => 'Waiting to send',
  'SENDING' => 'Sending',
  'SENT' => 'Sent (provider accepted it)',
  'DELIVERED' => 'Delivered',
  'READ' => 'Read',
  'FAILED' => 'Not delivered',
  'UNKNOWN' => 'Delivery unknown',
  'CANCELLED' => 'Not sent',
  _ => status,
};

class ReplyOptions {
  final String channelType, channelName, to, code, message;
  final bool canReply, attachments;
  final List<String> templates;
  final int maxLength;
  final DateTime? windowClosesAt;

  ReplyOptions.fromJson(Map<String, dynamic> j)
    : channelType = _s(j['channel_type']),
      channelName = _s(j['channel_name']),
      to = _s(j['to']),
      code = _s(j['code']),
      message = _s(j['message']),
      canReply = j['can_reply'] == true,
      attachments = j['attachments'] == true,
      templates = (j['templates'] as List? ?? const []).map((e) => e is Map ? _s(e['name']) : '$e').toList(),
      maxLength = _i(j['max_length']) == 0 ? 4000 : _i(j['max_length']),
      windowClosesAt = _date(j['window_closes_at']);
}

class InboxContact {
  final String kind, value;
  final bool verified;
  InboxContact.fromJson(Map<String, dynamic> j)
    : kind = _s(j['kind']),
      value = _s(j['value']),
      verified = j['verified'] == true;
}

class InboxCustomer {
  final int id;
  final String name;
  final List<InboxContact> contacts;
  final List<String> facts;
  final List<String> optedOut;
  InboxCustomer.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      contacts = _list(j['contacts']).map(InboxContact.fromJson).toList(),
      facts = _list(j['facts']).map((f) => _s(f['fact'])).where((f) => f.isNotEmpty).toList(),
      optedOut = [
        for (final c in _list(j['consent']))
          if (_s(c['status']) == 'OPTED_OUT') '${_s(c['channel'])} ${_s(c['purpose']).toLowerCase()}',
      ];
}

class InboxNote {
  final String text, author;
  final DateTime? createdAt;
  InboxNote.fromJson(Map<String, dynamic> j)
    : text = _s(j['text']),
      author = PersonRef.fromJson(j['author'])?.name ?? 'Someone',
      createdAt = _date(j['created_at']);
}

class InboxConversation {
  final int id;
  final String channelType, subject, contactName, contactAddress, status, priority, channelStatus;
  final PersonRef? assignedTo, handledBy;
  final String locationName, departmentName;
  final List<InboxMessage> messages;
  final List<InboxNote> notes;
  final InboxCustomer? customer;
  final List<String> leads, deals, followUps;
  final ReplyOptions? reply;
  final List<String> aiHandovers;

  InboxConversation.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      channelType = _s(j['channel_type']),
      subject = _s(j['subject']),
      contactName = _s(j['contact_name']),
      contactAddress = _s(j['contact_address']),
      status = _s(j['status']),
      priority = _s(j['priority']),
      channelStatus = _s(_map(j['channel'])['status']),
      assignedTo = PersonRef.fromJson(j['assigned_to']),
      handledBy = PersonRef.fromJson(j['handled_by']),
      locationName = _s(_map(j['location'])['name']),
      departmentName = _s(_map(j['department'])['name']),
      messages = _list(j['messages']).map(InboxMessage.fromJson).toList(),
      notes = _list(j['notes']).map(InboxNote.fromJson).toList(),
      customer = _map(j['customer']).isEmpty ? null : InboxCustomer.fromJson(_map(j['customer'])),
      leads = [for (final l in _list(j['leads'])) '${_s(l['name']).isEmpty ? 'Lead' : _s(l['name'])} · ${_s(l['status']).toLowerCase()}'],
      deals = [for (final d in _list(j['deals'])) '${_s(d['title'])} · ${_s(d['stage'])}'],
      followUps = [for (final f in _list(j['follow_ups'])) _s(f['title'])],
      reply = _map(j['reply']).isEmpty ? null : ReplyOptions.fromJson(_map(j['reply'])),
      aiHandovers = [
        for (final h in _list(_map(j['ai'])['handovers'])) '${_s(h['from_agent'])} → ${_s(h['to_agent'])} (${_s(h['reason'])})',
      ];

  String get title => customer?.name ?? (contactName.isNotEmpty ? contactName : (contactAddress.isNotEmpty ? contactAddress : 'Website visitor'));
}

class Assignee {
  final int id;
  final String name;
  Assignee.fromJson(Map<String, dynamic> j) : id = _i(j['id']), name = _s(j['name']);
}

/// Connection status only: the app never receives or sends channel keys.
class ChannelStatus {
  final int? id;
  final String channelType, name, providerLabel, status, integration, healthDetail;
  final bool aiEnabled;
  final DateTime? lastInboundAt, lastOutboundAt;

  ChannelStatus.fromJson(Map<String, dynamic> j)
    : id = _iOrNull(j['id']),
      channelType = _s(j['channel_type']),
      name = _s(j['name']),
      providerLabel = _s(j['provider_label']),
      status = _s(j['status']),
      integration = _s(j['integration']),
      healthDetail = _s(_map(j['health'])['detail'] ?? j['status_detail']),
      aiEnabled = j['ai_enabled'] == true,
      lastInboundAt = _date(j['last_inbound_at']),
      lastOutboundAt = _date(j['last_outbound_at']);

  String get stateLabel => switch (integration) {
    'messages_verified' => 'Working: messages received and sent',
    'connected_untested' => 'Connected: no messages yet',
    'awaiting_credentials' => 'Awaiting credentials',
    'error' => 'Problem',
    'disconnected' => 'Disconnected',
    'live' => 'Live',
    'not_live' => 'Not live',
    _ => integration,
  };
}

/// One row of the server's communication capabilities (docs/COMMUNICATION_CAPABILITIES.md).
/// Shown as the server sends it: the app never works out channel availability itself.
class CommunicationChannel {
  final String channel;
  final String label;
  final bool supported;
  final bool operational;
  final String reason;
  /// The server's wording for the state ("Connected, not yet verified with a real message").
  final String stateLabel;
  /// ok | info | warning | error | neutral - only picks the colour.
  final String level;
  CommunicationChannel.fromJson(Map<String, dynamic> j)
    : channel = _s(j['channel']),
      label = _s(j['label']),
      supported = j['supported'] == true,
      operational = j['operational'] == true,
      reason = _s(j['reason']),
      stateLabel = _s(j['state_label']).isNotEmpty ? _s(j['state_label']) : _s(j['state']),
      level = _s(j['level']);
}

class ChannelOverview {
  final ChannelStatus website;
  final List<ChannelStatus> channels;
  final bool canManage;
  final List<CommunicationChannel> communication;
  final bool voiceCallsSupported;
  final String voiceCallsNote;
  ChannelOverview.fromJson(Map<String, dynamic> j)
    : website = ChannelStatus.fromJson(_map(j['website'])),
      channels = _list(j['channels']).map(ChannelStatus.fromJson).toList(),
      canManage = j['can_manage'] == true,
      communication = _list(_map(j['communication'])['channels']).map(CommunicationChannel.fromJson).toList(),
      voiceCallsSupported = _map(j['communication'])['voice_calls_supported'] == true,
      voiceCallsNote = _s(_map(j['communication'])['voice_calls_note']);
}
