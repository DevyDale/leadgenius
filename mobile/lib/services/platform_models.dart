// Business platform (Milestone 6): the shapes of GET workspace/, dashboard/,
// requests/, locations/, departments/, team/access/ and onboarding/. The app
// renders what the server decides - navigation, what the plan includes, who
// may see what - and keeps no rules of its own.
import 'api_client.dart';

String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('${v ?? ''}') ?? 0;
List<Map<String, dynamic>> _list(Object? v) => v is List
    ? v.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList()
    : const [];

/// The server's standard refusal when a business's plan (or a LeadGenius
/// restriction) does not include a feature. [message] already contains the
/// upgrade path, so screens can show it as-is.
class CapabilityUnavailable extends ApiException {
  final String capability;
  final String reason;
  final List<String> upgradePlans;
  CapabilityUnavailable(
    super.message, {
    required this.capability,
    required this.reason,
    this.upgradePlans = const [],
  });

  static CapabilityUnavailable? fromBody(Object? data) {
    if (data is! Map || data['code'] != 'capability_unavailable') return null;
    final upgrade = data['upgrade'];
    final upgradeText = upgrade is Map && upgrade['message'] != null
        ? ' ${upgrade['message']} See Billing on the web to change your plan.'
        : '';
    return CapabilityUnavailable(
      '${data['error'] ?? 'Your plan does not include this.'}$upgradeText',
      capability: _s(data['capability']),
      reason: _s(data['reason']),
      upgradePlans: upgrade is Map && upgrade['plans'] is List
          ? (upgrade['plans'] as List).map((e) => '$e').toList()
          : const [],
    );
  }
}

class NavItem {
  final String id, section, label, status, note;
  NavItem.fromJson(Map<String, dynamic> j)
    : id = _s(j['id']),
      section = _s(j['section']),
      label = _s(j['label']),
      status = _s(j['status']),
      note = _s(j['note']);
}

class CapabilityInfo {
  final String id, name, description, category, status, note, reason, message;
  final bool entitled, active, canSwitchOff;
  final String upgradeMessage;
  /// Plans that include this capability (first is the cheapest).
  final List<String> upgradePlans;
  final List<String> industries;
  CapabilityInfo.fromJson(Map<String, dynamic> j)
    : id = _s(j['id']),
      name = _s(j['name']),
      description = _s(j['description']),
      category = _s(j['category']),
      status = _s(j['status']),
      note = _s(j['note']),
      reason = _s(j['reason']),
      message = _s(j['message']),
      entitled = j['entitled'] == true,
      active = j['active'] == true,
      canSwitchOff = j['can_switch_off'] == true,
      upgradeMessage = j['upgrade'] is Map
          ? _s((j['upgrade'] as Map)['message'])
          : '',
      upgradePlans = j['upgrade'] is Map && (j['upgrade'] as Map)['plans'] is List
          ? ((j['upgrade'] as Map)['plans'] as List).map((e) => '$e').toList()
          : const [],
      industries = j['industries'] is List
          ? (j['industries'] as List).map((e) => '$e').toList()
          : const [];

  bool get planned => status == 'planned';
  bool get locked =>
      !entitled &&
      !planned &&
      (reason == 'not_in_plan' || reason == 'restricted');
}

class PlaceRef {
  final int id;
  final String name, status;
  final bool isPrimary;
  PlaceRef.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      status = _s(j['status']),
      isPrimary = j['is_primary'] == true;
}

class Workspace {
  final int businessId;
  final String businessName, industry, role, planId, planLabel;
  final bool canManage, restricted;
  final List<NavItem> navItems;
  final List<String> navIds;
  final List<Map<String, String>> comingLater;
  final List<CapabilityInfo> capabilities;
  final List<PlaceRef> locations, departments;
  final int onboardingDone, onboardingTotal;
  final bool onboardingCompleted;
  final int? billedLocationsUsed;
  final int userId;

  Workspace.fromJson(Map<String, dynamic> j)
    : businessId = _i((j['business'] as Map?)?['id']),
      businessName = _s((j['business'] as Map?)?['name']),
      industry = _s((j['business'] as Map?)?['industry']),
      role = _s(j['role']),
      userId = _i((j['user'] as Map?)?['id']),
      planId = _s((j['plan'] as Map?)?['id']),
      planLabel = _s((j['plan'] as Map?)?['label']),
      canManage = j['can_manage'] == true,
      restricted = (j['scope'] as Map?)?['restricted'] == true,
      navItems = [
        for (final s in _list((j['navigation'] as Map?)?['sections']))
          for (final i in _list(s['items'])) NavItem.fromJson(i),
      ],
      navIds = ((j['navigation'] as Map?)?['items'] as List? ?? const [])
          .map((e) => '$e')
          .toList(),
      comingLater = [
        for (final c in _list((j['navigation'] as Map?)?['coming_later']))
          {'name': _s(c['name']), 'note': _s(c['note'])},
      ],
      capabilities = _list(
        j['capabilities'],
      ).map(CapabilityInfo.fromJson).toList(),
      locations = _list(j['locations']).map(PlaceRef.fromJson).toList(),
      departments = _list(j['departments']).map(PlaceRef.fromJson).toList(),
      onboardingDone = _i((j['onboarding'] as Map?)?['done']),
      onboardingTotal = _i((j['onboarding'] as Map?)?['total']),
      onboardingCompleted = (j['onboarding'] as Map?)?['completed'] == true,
      billedLocationsUsed = (j['limits'] as Map?)?['locations'] is Map
          ? _i(((j['limits'] as Map)['locations'] as Map)['used'])
          : null;

  bool shows(String id) => navIds.contains(id);
  String label(String id, String fallback) =>
      navItems.where((i) => i.id == id).map((i) => i.label).firstOrNull ??
      fallback;
  List<CapabilityInfo> get included =>
      capabilities.where((c) => c.entitled).toList();
  List<CapabilityInfo> get locked =>
      capabilities.where((c) => c.locked).toList();
}

class DashboardWidgetData {
  final String id, title, detail, link, definition;
  final int value;
  final List<Map<String, String>> items;
  DashboardWidgetData.fromJson(Map<String, dynamic> j)
    : id = _s(j['id']),
      title = _s(j['title']),
      detail = _s(j['detail']),
      link = _s(j['link']),
      definition = _s(j['definition']),
      value = _i(j['value']),
      items = [
        for (final i in _list(j['items']))
          {'label': _s(i['label']), 'sub': _s(i['sub'])},
      ];
}

class BookingRequest {
  final int id;
  final String kind,
      name,
      phone,
      email,
      date,
      time,
      requestedFor,
      specialRequests,
      status,
      decidedBy;
  final int? partySize;
  BookingRequest.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      kind = _s(j['kind']),
      name = _s(j['name']),
      phone = _s(j['phone']),
      email = _s(j['email']),
      date = _s(j['date']),
      time = _s(j['time']),
      requestedFor = _s(j['requested_for']),
      specialRequests = _s(j['special_requests']),
      status = _s(j['status']),
      decidedBy = _s(j['decided_by']),
      partySize = j['party_size'] is int ? j['party_size'] as int : null;

  bool get confirmed => status == 'CONFIRMED';
  String get when => kind == 'reservation' && date.isNotEmpty
      ? '$date at $time${partySize != null ? ' · $partySize guests' : ''}'
      : (requestedFor.isEmpty ? 'No time given' : requestedFor);
  String get statusLabel => switch (status) {
    'CONFIRMED' => 'Confirmed by your team',
    'DECLINED' => 'Declined',
    _ => 'Not confirmed yet',
  };
}

class BookingRequests {
  final String kind, note;
  final List<BookingRequest> requests;
  BookingRequests.fromJson(Map<String, dynamic> j)
    : kind = _s(j['kind']),
      note = _s(j['note']),
      requests = _list(j['requests']).map(BookingRequest.fromJson).toList();
}

class LocationInfo {
  final int id;
  final String name, kind, address, city, country, phone, email, status;
  final bool isPrimary;

  /// Set after a status change on a paying account when fewer locations are
  /// active than are billed: billing never lowers itself automatically.
  final String billingNote;
  LocationInfo.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      kind = _s(j['kind']),
      address = _s(j['address']),
      city = _s(j['city']),
      country = _s(j['country']),
      phone = _s(j['phone']),
      email = _s(j['email']),
      status = _s(j['status']),
      isPrimary = j['is_primary'] == true,
      billingNote = _s((j['billing'] as Map?)?['note']);
  bool get active => status == 'ACTIVE';
  String get place =>
      [address, city, country].where((p) => p.isNotEmpty).join(', ');
}

class LocationList {
  final List<LocationInfo> locations;
  final bool canManage, multipleAllowed;
  final String multipleMessage;
  LocationList.fromJson(Map<String, dynamic> j)
    : locations = _list(j['locations']).map(LocationInfo.fromJson).toList(),
      canManage = j['can_manage'] == true,
      multipleAllowed = (j['multiple_locations'] as Map?)?['entitled'] == true,
      multipleMessage = _s((j['multiple_locations'] as Map?)?['message']);
}

/// 409 from adding a location past what the subscription is billed for.
class PriceChangeRequired extends ApiException {
  final int locationCount;
  final String tierLabel, priceDisplay;
  PriceChangeRequired(this.locationCount, this.tierLabel, this.priceDisplay)
    : super(
        'This brings you to $locationCount locations on the $tierLabel plan: $priceDisplay.',
      );
}

class DepartmentMember {
  final int userId;
  final String name, role;
  DepartmentMember.fromJson(Map<String, dynamic> j)
    : userId = _i((j['user'] as Map?)?['id']),
      name = _s((j['user'] as Map?)?['name']),
      role = _s(j['role']);
}

class DepartmentInfo {
  final int id, openLeads, waitingConversations;
  final String name, description, status;
  final bool canManage;
  final List<DepartmentMember> members;
  DepartmentInfo.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      description = _s(j['description']),
      status = _s(j['status']),
      openLeads = _i(j['open_leads']),
      waitingConversations = _i(j['waiting_conversations']),
      canManage = j['can_manage'] == true,
      members = _list(j['members']).map(DepartmentMember.fromJson).toList();
}

class DepartmentList {
  final List<DepartmentInfo> departments;
  final bool canManage;
  DepartmentList.fromJson(Map<String, dynamic> j)
    : departments = _list(
        j['departments'],
      ).map(DepartmentInfo.fromJson).toList(),
      canManage = j['can_manage'] == true;
}

class MemberAccessInfo {
  final int membershipId, userId;
  final String name, role;
  final bool restrictable;
  String locationScope, departmentScope;
  final Set<int> locationIds;
  MemberAccessInfo.fromJson(Map<String, dynamic> j)
    : membershipId = _i(j['membership_id']),
      userId = _i((j['user'] as Map?)?['id']),
      name = _s((j['user'] as Map?)?['name']),
      role = _s(j['role']),
      restrictable = j['restrictable'] == true,
      locationScope = _s(j['location_scope']),
      departmentScope = _s(j['department_scope']),
      locationIds = {
        for (final i in (j['location_ids'] as List? ?? const [])) _i(i),
      };
}

class OnboardingOperation {
  final String id, label, help, unavailableReason;
  final bool available, selected, recommended;
  OnboardingOperation.fromJson(Map<String, dynamic> j)
    : id = _s(j['id']),
      label = _s(j['label']),
      help = _s(j['help']),
      unavailableReason = _s(j['unavailable_reason']),
      available = j['available'] == true,
      selected = j['selected'] == true,
      recommended = j['recommended'] == true;
}

class OnboardingState {
  final int done, total;
  final bool completed, canManage, hasPrimaryLocation;
  final String teamSize;
  final bool? noPremises;
  final List<Map<String, String>> teamSizes;
  final List<OnboardingOperation> operations;
  final List<Map<String, dynamic>> steps;
  OnboardingState.fromJson(Map<String, dynamic> j)
    : done = _i(j['done']),
      total = _i(j['total']),
      completed = j['completed'] == true,
      canManage = j['can_manage'] == true,
      hasPrimaryLocation = j['primary_location'] is Map,
      teamSize = _s((j['answers'] as Map?)?['team_size']),
      noPremises = (j['answers'] as Map?)?['no_premises'] as bool?,
      teamSizes = [
        for (final t in _list(j['team_sizes']))
          {'id': _s(t['id']), 'label': _s(t['label'])},
      ],
      operations = _list(
        j['operations'],
      ).map(OnboardingOperation.fromJson).toList(),
      steps = _list(j['steps']);
}
