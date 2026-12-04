// Customer intelligence (LeadGenius 3.0 Phase 1): the mobile side of
// /api/receptionist/businesses/{id}/customers/. Every rule (scope, roles,
// verification, consent) is decided by Django; these are plain views of it.

import 'crm_models.dart';

String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('${v ?? ''}') ?? 0;
List<Map<String, dynamic>> _list(Object? v) => v is List
    ? v.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
    : const [];
DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse('$v');

class CustomerSummary {
  final int id;
  final String name, status, email, phone, source, preferredChannel;
  final String locationName;
  final bool hasName, emailVerified, phoneVerified;
  final List<String> tags;
  final DateTime? firstSeen, lastSeen;
  final int leads;
  CustomerSummary.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      hasName = j['has_name'] == true,
      status = _s(j['status']),
      email = _s(j['email']),
      emailVerified = j['email_verified'] == true,
      phone = _s(j['phone']),
      phoneVerified = j['phone_verified'] == true,
      source = _s(j['source']),
      preferredChannel = _s(j['preferred_channel']),
      locationName = _s(j['primary_location_name']),
      tags = (j['tags'] as List? ?? const []).map((t) => '$t').toList(),
      firstSeen = _date(j['first_seen_at']),
      lastSeen = _date(j['last_seen_at']),
      leads = _i(j['leads']);

  String get contactLine =>
      [email, phone].where((v) => v.isNotEmpty).join(' · ');
}

class CustomerPage {
  final int count, page, pageSize;
  final List<CustomerSummary> results;
  final List<String> tags;
  CustomerPage.fromJson(Map<String, dynamic> j)
    : count = _i(j['count']),
      page = _i(j['page']),
      pageSize = _i(j['page_size']),
      results = _list(j['results']).map(CustomerSummary.fromJson).toList(),
      tags = (j['tags'] as List? ?? const []).map((t) => '$t').toList();
  bool get hasMore => page * pageSize < count;
}

class CustomerContactInfo {
  final int id;
  final String kind, value, source, method, verifiedBy;
  final bool verified;
  CustomerContactInfo.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      kind = _s(j['kind']),
      value = _s(j['value']),
      source = _s(j['source']),
      verified = j['verified'] == true,
      method = _s(j['verification_method']),
      verifiedBy = _s(j['verified_by']);
}

class CustomerMemoryInfo {
  final int id;
  final String key, fact, kind, source, status;
  final bool isFact;
  CustomerMemoryInfo.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      key = _s(j['key']),
      fact = _s(j['fact']),
      kind = _s(j['kind']),
      source = _s(j['source']),
      status = _s(j['status']),
      isFact = j['is_fact'] == true;

  /// How the app labels it: confirmed, inferred guess, or what was said.
  String get label => status == 'VERIFIED'
      ? 'Confirmed'
      : kind == 'INFERRED'
      ? 'Inferred'
      : source == 'CONVERSATION'
      ? 'Said in chat'
      : 'Stated';
}

class CustomerNoteInfo {
  final int id;
  final String text, by;
  final DateTime? at;
  CustomerNoteInfo.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      text = _s(j['text']),
      by = _s(j['by']),
      at = _date(j['at']);
}

class ConsentInfo {
  final String channel, purpose, status, evidence;
  final DateTime? at;
  ConsentInfo.fromJson(Map<String, dynamic> j)
    : channel = _s(j['channel']),
      purpose = _s(j['purpose']),
      status = _s(j['status']),
      evidence = _s(j['evidence']),
      at = _date(j['recorded_at']);
}

class CustomerDetail {
  final CustomerSummary summary;
  final List<CustomerContactInfo> contacts;
  final List<CustomerMemoryInfo> memories;
  final List<CustomerNoteInfo> notes;
  final List<ConsentInfo> consent;
  final bool marketingAllowed, serviceAllowed, canManage;
  final int conversations, leads, duplicates, openFollowUps;
  final List<CustomerDealSummary> deals;
  CustomerDetail.fromJson(Map<String, dynamic> j)
    : summary = CustomerSummary.fromJson(j),
      contacts = _list(
        j['contacts'],
      ).map(CustomerContactInfo.fromJson).toList(),
      memories = _list(j['memories']).map(CustomerMemoryInfo.fromJson).toList(),
      notes = _list(j['notes']).map(CustomerNoteInfo.fromJson).toList(),
      consent = _list(j['consent']).map(ConsentInfo.fromJson).toList(),
      marketingAllowed = (j['may_contact'] as Map?)?['MARKETING'] == true,
      serviceAllowed = (j['may_contact'] as Map?)?['SERVICE'] == true,
      canManage = j['can_manage'] == true,
      conversations = _i((j['counts'] as Map?)?['conversations']),
      leads = _i((j['counts'] as Map?)?['leads']),
      duplicates = (j['duplicates'] as List? ?? const []).length,
      deals = _list(j['deals']).map(CustomerDealSummary.fromJson).toList(),
      openFollowUps = _i(j['open_follow_ups']);
}

class CustomerTimelineItem {
  final String type, title, status, by, text;
  final DateTime? at;
  CustomerTimelineItem.fromJson(Map<String, dynamic> j)
    : type = _s(j['type']),
      title = _s(j['title']),
      status = _s(j['status']),
      by = _s(j['by']),
      text = _s(j['text']),
      at = _date(j['at']);
}
