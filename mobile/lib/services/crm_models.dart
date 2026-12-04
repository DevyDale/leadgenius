// CRM and sales (LeadGenius 3.0 Phase 2): the mobile side of
// /api/receptionist/businesses/{id}/{crm,deals,follow-ups,reports/sales}/.
// Django decides every rule (scope, roles, stage transitions, lost reasons,
// entitlements); these classes are plain views of its answers.
//
// Money arrives as decimal strings and stays one: the app formats amounts
// for display but never does arithmetic on them in floating point.

String _s(Object? v) => v == null ? '' : '$v';
int _i(Object? v) => v is int ? v : int.tryParse('${v ?? ''}') ?? 0;
int? _iOrNull(Object? v) => v is int ? v : int.tryParse('${v ?? ''}');
double? _dOrNull(Object? v) => v is num ? v.toDouble() : double.tryParse('${v ?? ''}');
List<Map<String, dynamic>> _list(Object? v) => v is List
    ? v.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
    : const [];
DateTime? _date(Object? v) => v == null ? null : DateTime.tryParse('$v')?.toLocal();
Map<String, dynamic> _map(Object? v) => v is Map ? Map<String, dynamic>.from(v) : const {};

/// "1500000.00", "UGX" -> "UGX 1,500,000". Cents are kept when not zero.
String formatMoney(String? amount, String currency) {
  if (amount == null || amount.isEmpty) return '';
  final negative = amount.startsWith('-');
  final parts = (negative ? amount.substring(1) : amount).split('.');
  final whole = parts[0];
  final buf = StringBuffer();
  for (var i = 0; i < whole.length; i++) {
    if (i > 0 && (whole.length - i) % 3 == 0) buf.write(',');
    buf.write(whole[i]);
  }
  final cents = parts.length > 1 && parts[1].replaceAll('0', '').isNotEmpty ? '.${parts[1]}' : '';
  final number = '${negative ? '-' : ''}$buf$cents';
  return currency.isEmpty ? number : '$currency $number';
}

class MoneyAmount {
  final String currency, amount;
  MoneyAmount.fromJson(Map<String, dynamic> j)
    : currency = _s(j['currency']),
      amount = _s(j['amount']);
  String get display => formatMoney(amount, currency);
}

String moneyList(List<MoneyAmount> values) =>
    values.isEmpty ? 'None' : values.map((m) => m.display).join(' · ');

class PipelineStage {
  final int id, position, openDeals;
  final String name, description, color, category;
  final int? probability;
  final bool isActive;
  PipelineStage.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      description = _s(j['description']),
      position = _i(j['position']),
      color = _s(j['color']),
      category = _s(j['category']),
      probability = _iOrNull(j['probability']),
      isActive = j['is_active'] != false,
      openDeals = _i(j['open_deals']);
  bool get isOpen => category == 'OPEN';
  bool get isWon => category == 'WON';
  bool get isLost => category == 'LOST';
}

class SalesPipeline {
  final int id;
  final String name, status;
  final bool isDefault;
  final List<PipelineStage> stages;
  SalesPipeline.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']),
      status = _s(j['status']),
      isDefault = j['is_default'] == true,
      stages = _list(j['stages']).map(PipelineStage.fromJson).toList();
  bool get isActive => status == 'ACTIVE';
  List<PipelineStage> get openStages => stages.where((s) => s.isActive && s.isOpen).toList();
}

class LostReasonOption {
  final int id;
  final String label;
  final bool isActive, requiresNote;
  LostReasonOption.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      label = _s(j['label']),
      isActive = j['is_active'] != false,
      requiresNote = j['requires_note'] == true;
}

class CrmTeamMember {
  final int id;
  final String name;
  CrmTeamMember.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      name = _s(j['name']);
}

class FollowUpCounts {
  final int overdue, today, upcoming, mineOpen, unassigned;
  FollowUpCounts.fromJson(Map<String, dynamic> j)
    : overdue = _i(j['overdue']),
      today = _i(j['today']),
      upcoming = _i(j['upcoming']),
      mineOpen = _i(j['mine_open']),
      unassigned = _i(j['unassigned']);
}

class CrmOverview {
  final List<SalesPipeline> pipelines;
  final List<LostReasonOption> lostReasons;
  final List<CrmTeamMember> team;
  final bool canManage, followUpsEnabled, reportsEnabled;
  final String currency;
  final FollowUpCounts followUpCounts;
  CrmOverview.fromJson(Map<String, dynamic> j)
    : pipelines = _list(j['pipelines']).map(SalesPipeline.fromJson).toList(),
      lostReasons = _list(j['lost_reasons']).map(LostReasonOption.fromJson).toList(),
      team = _list(j['team']).map(CrmTeamMember.fromJson).toList(),
      canManage = j['can_manage'] == true,
      followUpsEnabled = _map(j['capabilities'])['follow_ups'] == true,
      reportsEnabled = _map(j['capabilities'])['sales_reports'] == true,
      currency = _s(_map(j['settings'])['currency']),
      followUpCounts = FollowUpCounts.fromJson(_map(j['follow_up_counts']));

  List<SalesPipeline> get activePipelines => pipelines.where((p) => p.isActive).toList();
  SalesPipeline? get defaultPipeline {
    final active = activePipelines;
    if (active.isEmpty) return null;
    return active.firstWhere((p) => p.isDefault, orElse: () => active.first);
  }

  List<LostReasonOption> get activeLostReasons => lostReasons.where((r) => r.isActive).toList();
}

class DealActivityItem {
  final int id;
  final String kind, title, by, fromStage, toStage;
  final Map<String, dynamic> detail;
  final DateTime? at;
  DealActivityItem.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      kind = _s(j['kind']),
      title = _s(j['title']),
      by = _s(j['by']),
      fromStage = _s(j['from_stage']),
      toStage = _s(j['to_stage']),
      detail = _map(j['detail']),
      at = _date(j['at']);

  /// The one line worth reading under the title, if any.
  String get text {
    if (kind == 'LOST') {
      final note = _s(detail['note']);
      return [_s(detail['reason']), note].where((v) => v.isNotEmpty).join(' — ');
    }
    return _s(detail['text']);
  }

  String get stageChange => fromStage.isEmpty && toStage.isEmpty ? '' : '$fromStage → $toStage'.trim();
}

class FollowUpItem {
  final int id;
  final String title, description, kind, kindLabel, priority, status, source;
  final String customerName, dealTitle, assignedToName, completedBy, completionNotes;
  final int? customer, lead, deal, assignedTo;
  final DateTime? dueAt, completedAt;
  final bool overdue;
  FollowUpItem.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      title = _s(j['title']),
      description = _s(j['description']),
      kind = _s(j['kind']),
      kindLabel = _s(j['kind_label']),
      priority = _s(j['priority']),
      status = _s(j['status']),
      source = _s(j['source']),
      customer = _iOrNull(j['customer']),
      customerName = _s(j['customer_name']),
      lead = _iOrNull(j['lead']),
      deal = _iOrNull(j['deal']),
      dealTitle = _s(j['deal_title']),
      assignedTo = _iOrNull(j['assigned_to']),
      assignedToName = _s(j['assigned_to_name']),
      dueAt = _date(j['due_at']),
      completedAt = _date(j['completed_at']),
      completedBy = _s(j['completed_by']),
      completionNotes = _s(j['completion_notes']),
      overdue = j['overdue'] == true;
  bool get isOpen => status == 'OPEN';
}

class FollowUpPage {
  final int count, page, pageSize;
  final List<FollowUpItem> results;
  final FollowUpCounts counts;
  FollowUpPage.fromJson(Map<String, dynamic> j)
    : count = _i(j['count']),
      page = _i(j['page']),
      pageSize = _i(j['page_size']),
      results = _list(j['results']).map(FollowUpItem.fromJson).toList(),
      counts = FollowUpCounts.fromJson(_map(j['counts']));
  bool get hasMore => page * pageSize < count;
}

class Deal {
  final int id, pipeline, stage, version;
  final String title, status, priority, source, pipelineName, stageName, stageCategory;
  final String customerName, assignedToName, currency, lostReason, lostNote;
  final String? estimatedValue, wonValue;
  final int? customer, lead, assignedTo, probability, effectiveProbability;
  final DateTime? expectedCloseDate, closedAt, updatedAt;
  // Only in the detail view.
  final String description, closedFromStage, closedBy;
  final List<DealActivityItem> activity;
  final List<FollowUpItem> followUps;
  final bool canManage;
  Deal.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      title = _s(j['title']),
      status = _s(j['status']),
      priority = _s(j['priority']),
      source = _s(j['source']),
      pipeline = _i(j['pipeline']),
      pipelineName = _s(j['pipeline_name']),
      stage = _i(j['stage']),
      stageName = _s(j['stage_name']),
      stageCategory = _s(j['stage_category']),
      customer = _iOrNull(j['customer']),
      customerName = _s(j['customer_name']),
      lead = _iOrNull(j['lead']),
      assignedTo = _iOrNull(j['assigned_to']),
      assignedToName = _s(j['assigned_to_name']),
      estimatedValue = j['estimated_value'] == null ? null : _s(j['estimated_value']),
      currency = _s(j['currency']),
      probability = _iOrNull(j['probability']),
      effectiveProbability = _iOrNull(j['effective_probability']),
      expectedCloseDate = j['expected_close_date'] == null ? null : DateTime.tryParse('${j['expected_close_date']}'),
      closedAt = _date(j['closed_at']),
      wonValue = j['won_value'] == null ? null : _s(j['won_value']),
      lostReason = _s(j['lost_reason']),
      lostNote = _s(j['lost_note']),
      version = _i(j['version']),
      updatedAt = _date(j['updated_at']),
      description = _s(j['description']),
      closedFromStage = _s(j['closed_from_stage']),
      closedBy = _s(j['closed_by']),
      activity = _list(j['activity']).map(DealActivityItem.fromJson).toList(),
      followUps = _list(j['follow_ups']).map(FollowUpItem.fromJson).toList(),
      canManage = j['can_manage'] == true;

  bool get isOpen => status == 'OPEN';
  String get valueDisplay => formatMoney(estimatedValue, currency);
  String get wonDisplay => formatMoney(wonValue, currency);
}

class DealBoard {
  final List<Deal> deals;
  final bool truncated;
  DealBoard.fromJson(Map<String, dynamic> j)
    : deals = _list(j['results']).map(Deal.fromJson).toList(),
      truncated = j['truncated'] == true;
}

class CustomerDealSummary {
  final int id;
  final String title, status, stage, currency;
  final String? estimatedValue;
  CustomerDealSummary.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      title = _s(j['title']),
      status = _s(j['status']),
      stage = _s(j['stage']),
      currency = _s(j['currency']),
      estimatedValue = j['estimated_value'] == null ? null : _s(j['estimated_value']);
}

class CrmAlertItem {
  final int id;
  final String kind, title, body;
  final int? followUp;
  final DateTime? createdAt;
  final bool read;
  CrmAlertItem.fromJson(Map<String, dynamic> j)
    : id = _i(j['id']),
      kind = _s(j['kind']),
      title = _s(j['title']),
      body = _s(j['body']),
      followUp = _iOrNull(j['follow_up']),
      createdAt = _date(j['created_at']),
      read = j['read'] == true;
}

class CrmAlerts {
  final int unread;
  final List<CrmAlertItem> results;
  CrmAlerts.fromJson(Map<String, dynamic> j)
    : unread = _i(j['unread']),
      results = _list(j['results']).map(CrmAlertItem.fromJson).toList();
}

class NamedCount {
  final String name;
  final int count, extra;
  const NamedCount(this.name, this.count, [this.extra = 0]);
}

/// Sales figures from the business's own records. Estimated, weighted and
/// won values are separate figures; verified revenue is reported as not
/// available until a payment or point-of-sale integration exists.
class SalesReport {
  final String start, end;
  final int newLeads, qualifiedLeads, convertedLeads, activeDeals, wonDeals, lostDeals;
  final double? leadToDealRate, winRate, averageCycleDays, followUpCompletionRate;
  final List<MoneyAmount> estimatedPipeline, weightedPipeline, wonValue, averageWonValue;
  final int withoutValue, withoutProbability, followUpsDue, followUpsCompleted, completedOnTime, overdueNow;
  final bool verifiedRevenueAvailable;
  final String verifiedRevenueReason;
  final List<NamedCount> byStage, lostReasons, byAssignee, byLocation;
  final Map<String, String> definitions;
  SalesReport.fromJson(Map<String, dynamic> j)
    : start = _s(_map(j['period'])['start']),
      end = _s(_map(j['period'])['end']),
      newLeads = _i(_map(j['leads'])['new']),
      qualifiedLeads = _i(_map(j['leads'])['qualified']),
      convertedLeads = _i(_map(j['leads'])['converted_to_deals']),
      leadToDealRate = _dOrNull(_map(j['leads'])['lead_to_deal_rate']),
      activeDeals = _i(_map(j['deals'])['active']),
      wonDeals = _i(_map(j['deals'])['won']),
      lostDeals = _i(_map(j['deals'])['lost']),
      winRate = _dOrNull(_map(j['deals'])['win_rate']),
      averageCycleDays = _dOrNull(_map(j['deals'])['average_sales_cycle_days']),
      byStage = _list(_map(j['deals'])['by_stage']).map((r) => NamedCount(_s(r['name']), _i(r['deals']))).toList(),
      estimatedPipeline = _list(_map(j['values'])['estimated_pipeline']).map(MoneyAmount.fromJson).toList(),
      weightedPipeline = _list(_map(j['values'])['weighted_pipeline']).map(MoneyAmount.fromJson).toList(),
      wonValue = _list(_map(j['values'])['won_value']).map(MoneyAmount.fromJson).toList(),
      averageWonValue = _list(_map(j['values'])['average_won_value']).map(MoneyAmount.fromJson).toList(),
      withoutValue = _i(_map(j['values'])['open_deals_without_value']),
      withoutProbability = _i(_map(j['values'])['open_deals_without_probability']),
      verifiedRevenueAvailable = _map(_map(j['values'])['verified_revenue'])['available'] == true,
      verifiedRevenueReason = _s(_map(_map(j['values'])['verified_revenue'])['reason']),
      lostReasons = _list(j['lost_reasons']).map((r) => NamedCount(_s(r['reason']), _i(r['count']))).toList(),
      followUpsDue = _i(_map(j['follow_ups'])['due_in_period']),
      followUpsCompleted = _i(_map(j['follow_ups'])['completed']),
      followUpCompletionRate = _dOrNull(_map(j['follow_ups'])['completion_rate']),
      completedOnTime = _i(_map(j['follow_ups'])['completed_on_time']),
      overdueNow = _i(_map(j['follow_ups'])['overdue_now']),
      byAssignee = _list(_map(j['follow_ups'])['by_assignee'])
          .map((r) => NamedCount(_s(r['name']), _i(r['open']), _i(r['overdue'])))
          .toList(),
      byLocation = _list(j['by_location'])
          .map((r) => NamedCount(_s(r['name']), _i(r['new_leads']), _i(r['qualified_leads'])))
          .toList(),
      definitions = _map(j['definitions']).map((k, v) => MapEntry(k, '$v'));
}

/// Result of turning a lead into a deal: the deal, and whether it already
/// existed (a lead converts once; the server returns the existing deal).
class LeadConversion {
  final int dealId;
  final bool alreadyConverted;
  const LeadConversion(this.dealId, {this.alreadyConverted = false});
}
