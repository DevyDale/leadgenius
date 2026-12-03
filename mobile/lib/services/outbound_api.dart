// The web dashboard's "Leads" (outbound), "Campaigns" and "Meetings" pages -
// a separate, older cold-outreach surface (lead/campaign/interaction Django
// apps) that coexists with the core AI-receptionist product. Distinct from
// receptionist's chatbot-captured Lead Pipeline (dashboard_api.dart's
// CapturedLead) - these are manually-added or API-sourced contacts the
// owner runs outbound sequences against. Scoped to what receptionist.html
// actually surfaces (name/company/contact/status/score, campaign
// name/channel/limits/stats, a message+delay sequence builder, meeting
// booking/cancel) rather than every field the backend's fuller serializers
// expose, since the web product itself doesn't use most of those either.
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'session.dart';

class OutboundLead {
  final int id;
  final String fullName;
  final String firstName;
  final String lastName;
  final String email;
  final String phone;
  final String company;
  final String jobTitle;
  final String status;
  final int score;
  final int campaignCount;
  final DateTime createdAt;

  OutboundLead({
    required this.id,
    required this.fullName,
    required this.firstName,
    required this.lastName,
    required this.email,
    required this.phone,
    required this.company,
    required this.jobTitle,
    required this.status,
    required this.score,
    required this.campaignCount,
    required this.createdAt,
  });

  factory OutboundLead.fromJson(Map<String, dynamic> j) => OutboundLead(
    id: j['id'] as int,
    fullName: j['full_name'] as String? ?? '',
    firstName: j['first_name'] as String? ?? '',
    lastName: j['last_name'] as String? ?? '',
    email: j['email'] as String? ?? '',
    phone: j['phone'] as String? ?? '',
    company: j['company'] as String? ?? '',
    jobTitle: j['job_title'] as String? ?? '',
    status: j['status'] as String? ?? 'NEW',
    score: j['score'] as int? ?? 0,
    campaignCount: j['campaign_count'] as int? ?? 0,
    createdAt: DateTime.parse(j['created_at'] as String),
  );
}

class CampaignStep {
  final int id;
  final String stepType;
  final int order;
  final String channel;
  final String subject;
  final String messageTemplate;
  final int delayDays;
  final int delayHours;

  CampaignStep({
    required this.id,
    required this.stepType,
    required this.order,
    required this.channel,
    required this.subject,
    required this.messageTemplate,
    required this.delayDays,
    required this.delayHours,
  });

  factory CampaignStep.fromJson(Map<String, dynamic> j) => CampaignStep(
    id: j['id'] as int? ?? 0,
    stepType: j['step_type'] as String? ?? 'MESSAGE',
    order: j['order'] as int? ?? 0,
    channel: j['channel'] as String? ?? 'EMAIL',
    subject: j['subject'] as String? ?? '',
    messageTemplate: j['message_template'] as String? ?? '',
    delayDays: j['delay_days'] as int? ?? 0,
    delayHours: j['delay_hours'] as int? ?? 0,
  );

  Map<String, dynamic> toJson() => {
    'step_type': stepType,
    'order': order,
    'channel': channel,
    'subject': subject,
    'message_template': messageTemplate,
    'delay_days': delayDays,
    'delay_hours': delayHours,
  };
}

class Campaign {
  final int id;
  final String name;
  final String description;
  final String primaryChannel;
  final String status;
  final int dailyLimit;
  final int totalLeads;
  final int totalSent;
  final int leadCount;
  final double openRate;
  final double replyRate;
  final double meetingRate;
  final List<CampaignStep> steps;

  Campaign({
    required this.id,
    required this.name,
    required this.description,
    required this.primaryChannel,
    required this.status,
    required this.dailyLimit,
    required this.totalLeads,
    required this.totalSent,
    required this.leadCount,
    required this.openRate,
    required this.replyRate,
    required this.meetingRate,
    this.steps = const [],
  });

  factory Campaign.fromJson(Map<String, dynamic> j) {
    final sequences = j['sequences'] as List? ?? const [];
    final steps = <CampaignStep>[];
    for (final seq in sequences) {
      final seqMap = seq as Map<String, dynamic>;
      for (final step in (seqMap['steps'] as List? ?? const [])) {
        steps.add(CampaignStep.fromJson(step as Map<String, dynamic>));
      }
    }
    steps.sort((a, b) => a.order.compareTo(b.order));
    return Campaign(
      id: j['id'] as int,
      name: j['name'] as String? ?? '',
      description: j['description'] as String? ?? '',
      primaryChannel: j['primary_channel'] as String? ?? 'EMAIL',
      status: j['status'] as String? ?? 'DRAFT',
      dailyLimit: j['daily_limit'] as int? ?? 50,
      totalLeads: j['total_leads'] as int? ?? 0,
      totalSent: j['total_sent'] as int? ?? 0,
      leadCount: j['lead_count'] as int? ?? 0,
      openRate: (j['open_rate'] as num?)?.toDouble() ?? 0,
      replyRate: (j['reply_rate'] as num?)?.toDouble() ?? 0,
      meetingRate: (j['meeting_rate'] as num?)?.toDouble() ?? 0,
      steps: steps,
    );
  }

  static const channelChoices = ['EMAIL', 'SMS', 'WHATSAPP', 'LINKEDIN', 'VOICE'];
  // Only Email actually sends anything today - mirrors receptionist.html's
  // campaign-channel picker, which marks every other channel "(not
  // connected yet)" rather than pretending they're live.
  static const connectedChannels = {'EMAIL'};
}

class CampaignLead {
  final int id;
  final int leadId;
  final String leadName;
  final String leadEmail;
  final String status;
  final int totalSent;
  final bool hasReplied;
  final DateTime? nextScheduledAt;

  CampaignLead({
    required this.id,
    required this.leadId,
    required this.leadName,
    required this.leadEmail,
    required this.status,
    required this.totalSent,
    required this.hasReplied,
    this.nextScheduledAt,
  });

  factory CampaignLead.fromJson(Map<String, dynamic> j) => CampaignLead(
    id: j['id'] as int,
    leadId: j['lead'] as int,
    leadName: j['lead_name'] as String? ?? '',
    leadEmail: j['lead_email'] as String? ?? '',
    status: j['status'] as String? ?? 'ACTIVE',
    totalSent: j['total_sent'] as int? ?? 0,
    hasReplied: j['has_replied'] as bool? ?? false,
    nextScheduledAt: j['next_scheduled_at'] != null
        ? DateTime.tryParse(j['next_scheduled_at'] as String)
        : null,
  );
}

class Meeting {
  final int id;
  final int leadId;
  final String leadName;
  final String title;
  final DateTime meetingDatetime;
  final int durationMinutes;
  final String attendeeEmail;
  final String attendeeName;
  final String status;

  Meeting({
    required this.id,
    required this.leadId,
    required this.leadName,
    required this.title,
    required this.meetingDatetime,
    required this.durationMinutes,
    required this.attendeeEmail,
    required this.attendeeName,
    required this.status,
  });

  factory Meeting.fromJson(Map<String, dynamic> j) => Meeting(
    id: j['id'] as int,
    leadId: j['lead'] as int,
    leadName: j['lead_name'] as String? ?? '',
    title: j['title'] as String? ?? '',
    meetingDatetime: DateTime.parse(j['meeting_datetime'] as String),
    durationMinutes: j['duration_minutes'] as int? ?? 30,
    attendeeEmail: j['attendee_email'] as String? ?? '',
    attendeeName: j['attendee_name'] as String? ?? '',
    status: j['status'] as String? ?? 'SCHEDULED',
  );

  static const statusChoices = [
    'SCHEDULED',
    'CONFIRMED',
    'COMPLETED',
    'CANCELLED',
    'NO_SHOW',
  ];
}

class OutboundApi {
  OutboundApi._();
  static final OutboundApi instance = OutboundApi._();

  Uri _u(String path) => Uri.parse('${ApiClient.baseUrl}$path');

  Future<Map<String, String>> _headers() async {
    final token = await Session.instance.currentToken();
    return {
      'Content-Type': 'application/json',
      if (token != null) 'Authorization': 'Token $token',
    };
  }

  Never _throwFor(http.Response res, String fallback) {
    try {
      final data = jsonDecode(res.body);
      if (data is Map) {
        if (data['error'] is String) throw ApiException(data['error'] as String);
        if (data['detail'] is String) throw ApiException(data['detail'] as String);
        final first = data.values.isNotEmpty ? data.values.first : null;
        if (first is List && first.isNotEmpty) {
          throw ApiException(first.first.toString());
        }
      }
    } on ApiException {
      rethrow;
    } catch (_) {}
    throw ApiException(fallback);
  }

  // ── Outbound Leads ───────────────────────────────────────────────────

  Future<List<OutboundLead>> listLeads() async {
    final res = await http.get(
      _u('/api/leads/?limit=500'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load leads.');
    final decoded = jsonDecode(res.body);
    final list = decoded is Map ? decoded['results'] as List : decoded as List;
    return list.map((e) => OutboundLead.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<OutboundLead> createLead({
    required String firstName,
    required String lastName,
    String? email,
    String? phone,
    String? company,
    String? jobTitle,
  }) async {
    final res = await http.post(
      _u('/api/leads/'),
      headers: await _headers(),
      body: jsonEncode({
        'first_name': firstName,
        'last_name': lastName,
        'email': ?email,
        'phone': ?phone,
        'company': ?company,
        'job_title': ?jobTitle,
        'source': 'Manual',
      }),
    );
    if (res.statusCode != 201) _throwFor(res, 'Could not create lead.');
    return OutboundLead.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<void> deleteLead(int leadId) async {
    final res = await http.delete(_u('/api/leads/$leadId/'), headers: await _headers());
    if (res.statusCode != 204 && res.statusCode != 200) {
      _throwFor(res, 'Could not delete lead.');
    }
  }

  // ── Campaigns ────────────────────────────────────────────────────────

  Future<List<Campaign>> listCampaigns() async {
    final res = await http.get(
      _u('/api/campaigns/?limit=200'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load campaigns.');
    final decoded = jsonDecode(res.body);
    final list = decoded is Map ? decoded['results'] as List : decoded as List;
    return list.map((e) => Campaign.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Campaign> getCampaign(int campaignId) async {
    final res = await http.get(
      _u('/api/campaigns/$campaignId/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load campaign.');
    return Campaign.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<List<CampaignLead>> campaignLeads(int campaignId) async {
    final res = await http.get(
      _u('/api/campaigns/$campaignId/leads/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load campaign leads.');
    final decoded = jsonDecode(res.body);
    final list = decoded is Map ? decoded['results'] as List : decoded as List;
    return list.map((e) => CampaignLead.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Campaign> createCampaign({
    required String name,
    String description = '',
    String primaryChannel = 'EMAIL',
    int dailyLimit = 50,
  }) async {
    final res = await http.post(
      _u('/api/campaigns/'),
      headers: await _headers(),
      body: jsonEncode({
        'name': name,
        'description': description,
        'primary_channel': primaryChannel,
        'daily_limit': dailyLimit,
      }),
    );
    if (res.statusCode != 201) _throwFor(res, 'Could not create campaign.');
    return Campaign.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<void> startCampaign(int campaignId) async {
    final res = await http.post(
      _u('/api/campaigns/$campaignId/start/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not start campaign.');
  }

  Future<void> pauseCampaign(int campaignId) async {
    final res = await http.post(
      _u('/api/campaigns/$campaignId/pause/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not pause campaign.');
  }

  Future<int> processDueCampaignSends() async {
    final res = await http.post(
      _u('/api/campaigns/process-due/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not check for sends.');
    final data = jsonDecode(res.body);
    if (data is Map && data['processed'] is int) return data['processed'] as int;
    return 0;
  }

  Future<void> saveSequence(int campaignId, List<CampaignStep> steps) async {
    final res = await http.put(
      _u('/api/campaigns/$campaignId/sequence/'),
      headers: await _headers(),
      body: jsonEncode({'steps': steps.map((s) => s.toJson()).toList()}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save sequence.');
  }

  Future<void> addLeadsToCampaign(int campaignId, List<int> leadIds) async {
    final res = await http.post(
      _u('/api/campaigns/$campaignId/add-leads/'),
      headers: await _headers(),
      body: jsonEncode({'lead_ids': leadIds}),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      _throwFor(res, 'Could not add leads to campaign.');
    }
  }

  // ── Meetings ─────────────────────────────────────────────────────────

  Future<List<Meeting>> listMeetings() async {
    final res = await http.get(
      _u('/api/interactions/meetings/?limit=200'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load meetings.');
    final decoded = jsonDecode(res.body);
    final list = decoded is Map ? decoded['results'] as List : decoded as List;
    return list.map((e) => Meeting.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<Meeting> bookMeeting({
    required int leadId,
    required String title,
    required DateTime meetingDatetime,
    int durationMinutes = 30,
    String? attendeeEmail,
    String? attendeeName,
  }) async {
    final res = await http.post(
      _u('/api/interactions/meetings/'),
      headers: await _headers(),
      body: jsonEncode({
        'lead': leadId,
        'title': title,
        'meeting_datetime': meetingDatetime.toIso8601String(),
        'duration_minutes': durationMinutes,
        'attendee_email': ?attendeeEmail,
        'attendee_name': ?attendeeName,
      }),
    );
    if (res.statusCode != 201) _throwFor(res, 'Could not book meeting.');
    return Meeting.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<void> cancelMeeting(int meetingId) async {
    final res = await http.patch(
      _u('/api/interactions/meetings/$meetingId/'),
      headers: await _headers(),
      body: jsonEncode({'status': 'CANCELLED'}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not cancel meeting.');
  }
}
