// Everything the dashboard tabs need, hitting the exact same endpoints as
// the web dashboard (backend/project/receptionist/{urls,views,serializers}.py
// and backend/project/accounts/{urls,views}.py) - same fields, same shapes,
// so an account/business/lead created here shows up on the web and vice
// versa.
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'api_client.dart';
import 'navigation.dart';
import 'crm_models.dart';
import 'customer_models.dart';
import 'platform_models.dart';
import 'inbox_models.dart';

export 'crm_models.dart';
export 'inbox_models.dart';
export 'customer_models.dart';
export 'platform_models.dart';
import 'session.dart';

class Business {
  final int id;
  final String name;
  final String websiteUrl;
  final String status;
  final String pushMinUrgency;
  final int knowledgeChunkCount;
  final int knowledgePageCount;
  final int botCount;
  final bool crawlInProgress;
  final String crawlError;
  final String knowledgeStatus;
  final DateTime? knowledgeIndexedAt;

  /// IANA zone; '' when the business has none, null from a server that
  /// does not send it.
  final String? timezone;

  Business({
    required this.id,
    required this.name,
    required this.websiteUrl,
    required this.status,
    required this.pushMinUrgency,
    required this.knowledgeChunkCount,
    required this.knowledgePageCount,
    required this.botCount,
    this.crawlInProgress = false,
    this.crawlError = '',
    this.knowledgeStatus = 'EMPTY',
    this.knowledgeIndexedAt,
    this.timezone,
  });

  factory Business.fromJson(Map<String, dynamic> j) => Business(
    id: j['id'] as int,
    name: j['name'] as String? ?? '',
    websiteUrl: j['website_url'] as String? ?? '',
    status: j['status'] as String? ?? 'DRAFT',
    pushMinUrgency: j['push_min_urgency'] as String? ?? 'HIGH',
    knowledgeChunkCount: j['knowledge_chunk_count'] as int? ?? 0,
    knowledgePageCount: j['knowledge_page_count'] as int? ?? 0,
    botCount: j['bot_count'] as int? ?? 0,
    crawlInProgress: j['crawl_in_progress'] as bool? ?? false,
    crawlError: j['crawl_error'] as String? ?? '',
    knowledgeStatus: j['knowledge_status'] as String? ?? 'EMPTY',
    knowledgeIndexedAt: DateTime.tryParse(j['knowledge_indexed_at'] as String? ?? ''),
    timezone: j['timezone'] as String?,
  );
}

class BusinessSummary {
  final String businessStatus;
  final int totalConversations;
  final int escalatedConversations;
  final int capturedLeads;
  final int knowledgeChunks;
  final int pushSubscriptions;

  BusinessSummary({
    required this.businessStatus,
    required this.totalConversations,
    required this.escalatedConversations,
    required this.capturedLeads,
    required this.knowledgeChunks,
    required this.pushSubscriptions,
  });

  factory BusinessSummary.fromJson(Map<String, dynamic> j) => BusinessSummary(
    businessStatus: j['business_status'] as String? ?? '',
    totalConversations: j['total_conversations'] as int? ?? 0,
    escalatedConversations: j['escalated_conversations'] as int? ?? 0,
    capturedLeads: j['captured_leads'] as int? ?? 0,
    knowledgeChunks: j['knowledge_chunks'] as int? ?? 0,
    pushSubscriptions: j['push_subscriptions'] as int? ?? 0,
  );
}

class PriorityConversation {
  final int conversationId;
  final String visitorId;
  final String status;
  final String urgency;
  final String lastMessage;
  final DateTime updatedAt;
  // Who's actually talking to this visitor: the AI bot persona by name, or
  // (once a staff member has taken over) that staff member's username -
  // never both, since handing a conversation over drops it out of the
  // bot's hands. Both null only if the bot never got a persona assigned.
  final String? personaName;
  final String? handledByUsername;

  PriorityConversation({
    required this.conversationId,
    required this.visitorId,
    required this.status,
    required this.urgency,
    required this.lastMessage,
    required this.updatedAt,
    this.personaName,
    this.handledByUsername,
  });

  factory PriorityConversation.fromJson(Map<String, dynamic> j) =>
      PriorityConversation(
        conversationId: j['conversation_id'] as int,
        visitorId: j['visitor_id'] as String? ?? '',
        status: j['status'] as String? ?? 'ACTIVE',
        urgency: j['urgency'] as String? ?? 'LOW',
        lastMessage: j['last_message'] as String? ?? '',
        updatedAt: DateTime.parse(j['updated_at'] as String),
        personaName: j['persona_name'] as String?,
        handledByUsername: j['handled_by_username'] as String?,
      );
}

/// Mirrors receptionist.html's Home page data: combined stats across every
/// business the tenant owns (businesses/overview/), not any one selected
/// business - see BusinessViewSet.overview on the backend.
class BusinessOverview {
  final int totalConversations;
  final int escalatedConversations;
  final int capturedLeads;
  final int newLeads;
  final int overdueFollowUps;
  final Map<String, int> leadStages;
  final int liveBusinesses;
  final int businessCount;
  final List<BusinessOverviewRow> businesses;

  BusinessOverview({
    required this.totalConversations,
    required this.escalatedConversations,
    required this.capturedLeads,
    required this.newLeads,
    required this.overdueFollowUps,
    required this.leadStages,
    required this.liveBusinesses,
    required this.businessCount,
    required this.businesses,
  });

  factory BusinessOverview.fromJson(Map<String, dynamic> j) {
    final rows = (j['businesses'] as List? ?? const [])
        .map((e) => BusinessOverviewRow.fromJson(e as Map<String, dynamic>))
        .toList();
    return BusinessOverview(
      totalConversations: j['total_conversations'] as int? ?? 0,
      escalatedConversations: j['escalated_conversations'] as int? ?? 0,
      capturedLeads: j['captured_leads'] as int? ?? 0,
      newLeads: j['new_leads'] as int? ?? 0,
      overdueFollowUps: j['overdue_follow_ups'] as int? ?? 0,
      leadStages: (j['lead_stages'] as Map? ?? {}).map(
        (k, v) => MapEntry(k as String, v as int),
      ),
      liveBusinesses: j['live_businesses'] as int? ?? 0,
      businessCount: rows.length,
      businesses: rows,
    );
  }
}

/// One row of receptionist.html's Home/"Business performance" table -
/// per-business stats, used by the mobile business switcher so picking a
/// business shows which ones actually need attention, not just a bare
/// name list.
class BusinessOverviewRow {
  final int id;
  final String name;
  final String status;
  final int totalConversations;
  final int escalatedConversations;
  final int capturedLeads;
  final int newLeads;
  final int overdueFollowUps;

  BusinessOverviewRow({
    required this.id,
    required this.name,
    required this.status,
    required this.totalConversations,
    required this.escalatedConversations,
    required this.capturedLeads,
    required this.newLeads,
    required this.overdueFollowUps,
  });

  factory BusinessOverviewRow.fromJson(Map<String, dynamic> j) =>
      BusinessOverviewRow(
        id: j['id'] as int,
        name: j['name'] as String? ?? '',
        status: j['status'] as String? ?? 'DRAFT',
        totalConversations: j['total_conversations'] as int? ?? 0,
        escalatedConversations: j['escalated_conversations'] as int? ?? 0,
        capturedLeads: j['captured_leads'] as int? ?? 0,
        newLeads: j['new_leads'] as int? ?? 0,
        overdueFollowUps: j['overdue_follow_ups'] as int? ?? 0,
      );
}

class EscalatedItem {
  final int businessId;
  final String businessName;
  final int conversationId;
  final String urgency;
  final String lastMessage;
  final DateTime waitingSince;

  EscalatedItem({
    required this.businessId,
    required this.businessName,
    required this.conversationId,
    required this.urgency,
    required this.lastMessage,
    required this.waitingSince,
  });

  factory EscalatedItem.fromJson(Map<String, dynamic> j) => EscalatedItem(
    businessId: j['business_id'] as int,
    businessName: j['business_name'] as String? ?? '',
    conversationId: j['conversation_id'] as int,
    urgency: j['urgency'] as String? ?? 'LOW',
    lastMessage: j['last_message'] as String? ?? '',
    waitingSince: DateTime.parse(j['waiting_since'] as String),
  );
}

class NewLeadItem {
  final int businessId;
  final String businessName;
  final int leadId;
  final String name;
  final String contact;
  final String urgency;
  final DateTime createdAt;

  NewLeadItem({
    required this.businessId,
    required this.businessName,
    required this.leadId,
    required this.name,
    required this.contact,
    required this.urgency,
    required this.createdAt,
  });

  factory NewLeadItem.fromJson(Map<String, dynamic> j) => NewLeadItem(
    businessId: j['business_id'] as int,
    businessName: j['business_name'] as String? ?? '',
    leadId: j['lead_id'] as int,
    name: j['name'] as String? ?? 'New lead',
    contact: j['contact'] as String? ?? '',
    urgency: j['urgency'] as String? ?? 'LOW',
    createdAt: DateTime.parse(j['created_at'] as String),
  );
}

class OverdueLeadItem {
  final int businessId;
  final String businessName;
  final int leadId;
  final String name;
  final String contact;
  final DateTime followUpAt;

  OverdueLeadItem({
    required this.businessId,
    required this.businessName,
    required this.leadId,
    required this.name,
    required this.contact,
    required this.followUpAt,
  });

  factory OverdueLeadItem.fromJson(Map<String, dynamic> j) => OverdueLeadItem(
    businessId: j['business_id'] as int,
    businessName: j['business_name'] as String? ?? '',
    leadId: j['lead_id'] as int,
    name: j['name'] as String? ?? 'Lead',
    contact: j['contact'] as String? ?? '',
    followUpAt: DateTime.parse(j['follow_up_at'] as String),
  );
}

/// The real items behind Home's "Across your businesses" counts - see
/// BusinessViewSet.quick_actions on the backend.
class QuickActions {
  final List<EscalatedItem> escalated;
  final List<NewLeadItem> newLeads;
  final List<OverdueLeadItem> overdue;

  QuickActions({
    required this.escalated,
    required this.newLeads,
    required this.overdue,
  });

  factory QuickActions.fromJson(Map<String, dynamic> j) => QuickActions(
    escalated: (j['escalated'] as List? ?? const [])
        .map((e) => EscalatedItem.fromJson(e as Map<String, dynamic>))
        .toList(),
    newLeads: (j['new_leads'] as List? ?? const [])
        .map((e) => NewLeadItem.fromJson(e as Map<String, dynamic>))
        .toList(),
    overdue: (j['overdue'] as List? ?? const [])
        .map((e) => OverdueLeadItem.fromJson(e as Map<String, dynamic>))
        .toList(),
  );
}

class ChatMessage {
  final int id;
  final String role;
  final String text;
  final String urgency;
  final DateTime createdAt;

  ChatMessage({
    required this.id,
    required this.role,
    required this.text,
    required this.urgency,
    required this.createdAt,
  });

  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
    id: j['id'] as int,
    role: j['role'] as String,
    text: j['text'] as String? ?? '',
    urgency: j['urgency'] as String? ?? '',
    createdAt: DateTime.parse(j['created_at'] as String),
  );
}

class ConversationDetail {
  final int id;
  final String visitorId;
  final String status;
  final String? personaName;
  final String? handledByUsername;
  final List<ChatMessage> messages;

  ConversationDetail({
    required this.id,
    required this.visitorId,
    required this.status,
    this.personaName,
    this.handledByUsername,
    required this.messages,
  });

  factory ConversationDetail.fromJson(Map<String, dynamic> j) =>
      ConversationDetail(
        id: j['id'] as int,
        visitorId: j['visitor_id'] as String? ?? '',
        status: j['status'] as String? ?? 'ACTIVE',
        personaName: j['persona_name'] as String?,
        handledByUsername: j['handled_by_username'] as String?,
        messages: (j['messages'] as List)
            .map((m) => ChatMessage.fromJson(m as Map<String, dynamic>))
            .toList(),
      );
}

class SandboxReply {
  final String reply;
  final String tierUsed;
  final bool handoff;
  final String reason;
  final bool previewOnly;
  final int elapsedMs;
  SandboxReply({
    required this.reply,
    required this.tierUsed,
    required this.handoff,
    required this.reason,
    required this.previewOnly,
    required this.elapsedMs,
  });
  factory SandboxReply.fromJson(Map<String, dynamic> j) => SandboxReply(
    reply: j['reply'] as String? ?? '',
    tierUsed: j['tier_used'] as String? ?? '',
    handoff: j['handoff'] as bool? ?? false,
    reason: j['reason'] as String? ?? '',
    previewOnly: j['preview_only'] as bool? ?? true,
    elapsedMs: j['elapsed_ms'] as int? ?? 0,
  );
}

class AiConnectionStatus {
  final bool connected;
  final String status;
  final String? model;
  final int elapsedMs;
  AiConnectionStatus({
    required this.connected,
    required this.status,
    this.model,
    required this.elapsedMs,
  });
  factory AiConnectionStatus.fromJson(Map<String, dynamic> j) =>
      AiConnectionStatus(
        connected: j['connected'] as bool? ?? false,
        status: j['status'] as String? ?? 'not_used',
        model: j['model'] as String?,
        elapsedMs: j['elapsed_ms'] as int? ?? 0,
      );
}

class SandboxInfo {
  final int learnedPassages;
  final int approvedPassages;
  final bool aiConfigured;
  final String defaultGreeting;
  SandboxInfo({
    required this.learnedPassages,
    required this.approvedPassages,
    required this.aiConfigured,
    required this.defaultGreeting,
  });
  factory SandboxInfo.fromJson(Map<String, dynamic> j) => SandboxInfo(
    learnedPassages: j['learned_passages'] as int? ?? 0,
    approvedPassages: j['approved_passages'] as int? ?? 0,
    aiConfigured: j['ai_configured'] as bool? ?? false,
    defaultGreeting: j['default_greeting'] as String? ?? '',
  );
}

/// What the Install screen should do next after connect-website - one of
/// 'redirect' (open `url` in the system browser, e.g. Webflow OAuth),
/// 'manual_install' (show download/admin links, e.g. WordPress plugin), or
/// 'manual_snippet' (show the raw embed snippet - no connector exists for
/// this platform yet). Mirrors installations/service.py's start_connection
/// docstring exactly.
class NextAction {
  final String type;
  final String? url;
  final String? downloadUrl;
  final String? adminUrl;
  /// manual_snippet only: the platform the site is built on (picks the steps).
  final String? platform;
  NextAction({required this.type, this.url, this.downloadUrl, this.adminUrl, this.platform});
  factory NextAction.fromJson(Map<String, dynamic> j) => NextAction(
    type: j['type'] as String,
    url: j['url'] as String?,
    downloadUrl: j['download_url'] as String?,
    adminUrl: j['admin_url'] as String?,
    platform: j['platform'] as String?,
  );
}

/// Everything the Website chat page needs to put the chat in front of
/// customers without the owner doing technical work: the business's own chat
/// link, the code and the steps for its platform, and when (if ever) the chat
/// was seen on the website.
class InstallInfo {
  final String snippet;
  final String chatUrl;
  final String platform;
  final String platformLabel;
  final List<String> steps;
  final DateTime? chatSeenAt;
  final String chatSeenUrl;
  const InstallInfo({this.snippet = '', this.chatUrl = '', this.platform = 'unknown', this.platformLabel = 'Your website',
      this.steps = const [], this.chatSeenAt, this.chatSeenUrl = ''});
  factory InstallInfo.fromJson(Map<String, dynamic> j) {
    final guide = (j['guide'] as Map?)?.cast<String, dynamic>() ?? const {};
    return InstallInfo(
      snippet: j['snippet'] as String? ?? '',
      chatUrl: j['chat_url'] as String? ?? '',
      platform: guide['platform'] as String? ?? 'unknown',
      platformLabel: guide['label'] as String? ?? 'Your website',
      steps: [for (final s in (guide['steps'] as List? ?? const [])) s.toString()],
      chatSeenAt: DateTime.tryParse(j['chat_seen_at'] as String? ?? ''),
      chatSeenUrl: j['chat_seen_url'] as String? ?? '',
    );
  }
}

/// The steps emailed to the person who runs the website.
class InstallInvite {
  final int id;
  final String email;
  final String name;
  final String state; // not_sent | sent | opened | done
  final String url;
  const InstallInvite({required this.id, required this.email, this.name = '', this.state = 'not_sent', this.url = ''});
  factory InstallInvite.fromJson(Map<String, dynamic> j) => InstallInvite(
        id: j['id'] as int,
        email: j['email'] as String? ?? '',
        name: j['name'] as String? ?? '',
        state: j['state'] as String? ?? 'not_sent',
        url: j['url'] as String? ?? '',
      );
  String get who => name.isNotEmpty ? name : email;
  String get stateLabel => const {'done': 'Done', 'opened': 'Opened', 'sent': 'Emailed'}[state] ?? 'Not emailed';
}

class WebsiteConnection {
  final String state;
  final String status;
  final String? platform;
  final String? siteUrl;
  final String? brandColor;
  final DateTime? verifiedAt;
  final DateTime? lastSeenAt;
  final String? businessStatus;
  final bool readyToActivate;
  final NextAction? nextAction;
  WebsiteConnection({
    required this.state,
    required this.status,
    this.platform,
    this.siteUrl,
    this.brandColor,
    this.verifiedAt,
    this.lastSeenAt,
    this.businessStatus,
    this.readyToActivate = false,
    this.nextAction,
  });
  factory WebsiteConnection.fromJson(Map<String, dynamic> j) =>
      WebsiteConnection(
        state: j['state'] as String? ?? 'NOT_CONNECTED',
        status: j['status'] as String? ?? 'NOT_CONNECTED',
        platform: j['platform'] as String?,
        siteUrl: j['site_url'] as String?,
        brandColor: j['brand_color'] as String?,
        verifiedAt: j['verified_at'] != null
            ? DateTime.tryParse(j['verified_at'] as String)
            : null,
        lastSeenAt: j['last_seen_at'] != null
            ? DateTime.tryParse(j['last_seen_at'] as String)
            : null,
        businessStatus: j['business_status'] as String?,
        readyToActivate: j['ready_to_activate'] as bool? ?? false,
        nextAction: j['next_action'] != null
            ? NextAction.fromJson(j['next_action'] as Map<String, dynamic>)
            : null,
      );
}

class ChatbotPersona {
  final int id;
  final String name;
  final String tone;
  final List<String> languages;
  final String greeting;
  final bool isDefault;

  ChatbotPersona({
    required this.id,
    required this.name,
    required this.tone,
    required this.languages,
    required this.greeting,
    required this.isDefault,
  });

  // The first entry is the bot's primary/fallback language - used for
  // canned replies (which never see a visitor message to detect a
  // language from) and when a visitor's message doesn't clearly match
  // any configured language. Matches backend ChatbotPersona.primary_language.
  String get primaryLanguage => languages.isNotEmpty ? languages.first : 'en';

  factory ChatbotPersona.fromJson(Map<String, dynamic> j) => ChatbotPersona(
    id: j['id'] as int,
    name: j['name'] as String? ?? '',
    tone: j['tone'] as String? ?? 'FRIENDLY',
    languages: (j['languages'] as List?)?.map((e) => e as String).toList() ?? ['en'],
    greeting: j['greeting'] as String? ?? '',
    isDefault: j['is_default'] as bool? ?? false,
  );

  static const toneChoices = {
    'FRIENDLY': 'Friendly & Warm',
    'PROFESSIONAL': 'Professional',
    'CASUAL': 'Casual',
    'FORMAL': 'Formal',
  };

  // Keys match backend receptionist/models.py's
  // ChatbotPersona.LANGUAGE_CHOICES exactly - a bot detects and replies
  // in whichever of its configured languages the visitor is writing in,
  // regardless of what language its knowledge base or this dashboard's
  // own UI is in.
  static const languageChoices = {
    'en': 'English',
    'es': 'Spanish',
    'fr': 'French',
    'de': 'German',
    'pt': 'Portuguese',
    'it': 'Italian',
    'nl': 'Dutch',
    'ar': 'Arabic',
    'zh': 'Chinese (Simplified)',
    'hi': 'Hindi',
  };
}

class CapturedLead {
  final int id;
  final String name;
  final String email;
  final String phone;
  final String notes;
  final String urgency;
  final String status;
  final double? estimatedValue;
  final DateTime? followUpAt;
  final int? assignedTo;
  final DateTime createdAt;

  CapturedLead({
    required this.id,
    required this.name,
    required this.email,
    required this.phone,
    required this.notes,
    required this.urgency,
    required this.status,
    required this.estimatedValue,
    this.followUpAt,
    this.assignedTo,
    required this.createdAt,
  });

  factory CapturedLead.fromJson(Map<String, dynamic> j) => CapturedLead(
    id: j['id'] as int,
    name: j['name'] as String? ?? '',
    email: j['email'] as String? ?? '',
    phone: j['phone'] as String? ?? '',
    notes: j['notes'] as String? ?? '',
    urgency: j['urgency'] as String? ?? 'LOW',
    status: j['status'] as String? ?? 'NEW',
    estimatedValue: j['estimated_value'] != null
        ? double.tryParse(j['estimated_value'].toString())
        : null,
    followUpAt: j['follow_up_at'] != null
        ? DateTime.tryParse(j['follow_up_at'] as String)
        : null,
    assignedTo: j['assigned_to'] as int?,
    createdAt: DateTime.parse(j['created_at'] as String),
  );

  static const stageChoices = ['NEW', 'CONTACTED', 'QUALIFIED', 'BOOKED', 'WON', 'LOST'];
}

class TeamMember {
  final int userId;
  final String username;
  final String email;
  final String role;
  TeamMember({
    required this.userId,
    required this.username,
    required this.email,
    required this.role,
  });
  factory TeamMember.fromJson(Map<String, dynamic> j) => TeamMember(
    userId: j['user_id'] as int,
    username: j['username'] as String? ?? '',
    email: j['email'] as String? ?? '',
    role: j['role'] as String? ?? 'MEMBER',
  );
}

class UserSession {
  final String sessionKey;
  final String userAgent;
  final String ip;
  final DateTime lastActivity;
  UserSession({
    required this.sessionKey,
    required this.userAgent,
    required this.ip,
    required this.lastActivity,
  });
  factory UserSession.fromJson(Map<String, dynamic> j) => UserSession(
    sessionKey: j['session_key'] as String,
    userAgent: j['user_agent'] as String? ?? '',
    ip: j['ip'] as String? ?? '',
    lastActivity: DateTime.parse(j['last_activity'] as String),
  );
}

class BillingPlan {
  final String id;
  final String label;
  final String price;
  /// Font Awesome name from the server (e.g. "fas fa-bolt").
  final String icon;
  final bool popular, contactSales;
  final String pricePrefix, priceAmount;
  final int minLocations;
  final int? maxLocations, aiConversationsMax, teamSeatsMax;
  /// This plan's own feature lines; it also has every line of the plans before it.
  final List<String> features;
  /// "Everything in Starter, plus" - null for the first plan.
  final String? includesLabel;
  final String tagline;
  /// "A$149/mo", "A$1,490/yr" and the yearly price per month ("A$124.17/mo").
  final String priceMonthDisplay, priceYearDisplay, priceYearMonthlyDisplay;
  /// "A$20/mo" per location after the first; null when the plan is one location.
  final String? extraLocationDisplay;
  BillingPlan({
    required this.id,
    required this.label,
    required this.price,
    this.icon = '',
    this.popular = false,
    this.contactSales = false,
    this.pricePrefix = '',
    this.priceAmount = '',
    this.minLocations = 1,
    this.maxLocations,
    this.aiConversationsMax,
    this.teamSeatsMax,
    this.features = const [],
    this.includesLabel,
    this.tagline = '',
    this.priceMonthDisplay = '',
    this.priceYearDisplay = '',
    this.priceYearMonthlyDisplay = '',
    this.extraLocationDisplay,
  });

  /// The headline price for a billing period ('month' or 'year').
  String priceFor(String interval) {
    if (contactSales) return 'Custom';
    if (interval == 'year' && priceYearMonthlyDisplay.isNotEmpty) return priceYearMonthlyDisplay;
    return priceMonthDisplay.isNotEmpty ? priceMonthDisplay : priceAmount;
  }

  factory BillingPlan.fromJson(Map<String, dynamic> j) => BillingPlan(
    id: j['id'] as String,
    label: j['label'] as String,
    price: j['price'] as String,
    icon: j['icon'] as String? ?? '',
    popular: j['popular'] == true,
    contactSales: j['contact_sales'] == true,
    pricePrefix: j['price_prefix'] as String? ?? '',
    priceAmount: j['price_amount'] as String? ?? (j['price'] as String),
    minLocations: j['min_locations'] as int? ?? 1,
    maxLocations: j['max_locations'] as int?,
    aiConversationsMax: j['ai_conversations_max'] as int?,
    teamSeatsMax: j['team_seats_max'] as int?,
    features: [for (final f in (j['features'] as List? ?? const [])) '$f'],
    includesLabel: j['includes_label'] as String?,
    tagline: j['tagline'] as String? ?? '',
    priceMonthDisplay: j['price_month_display'] as String? ?? '',
    priceYearDisplay: j['price_year_display'] as String? ?? '',
    priceYearMonthlyDisplay: j['price_year_monthly_display'] as String? ?? '',
    extraLocationDisplay: j['extra_location_display'] as String?,
  );
}

class BillingStatus {
  final String? plan;
  final String planDisplay;
  final String status;
  final bool isActiveSubscription;
  final bool cancelAtPeriodEnd;
  final int locationCount;
  final DateTime? currentPeriodEnd;
  final bool isTrial;
  final bool trialExpired;
  final DateTime? trialEndsAt;
  final int trialDaysLeft;
  final int trialMaxLocations;
  final int trialMaxBots;
  final List<BillingPlan> plans;
  /// 'month' or 'year' for a subscription; null without one.
  final String? billingInterval;
  /// A Stripe customer exists, so the card and invoices page can open.
  final bool hasPaymentDetails;

  BillingStatus({
    required this.plan,
    required this.planDisplay,
    required this.status,
    required this.isActiveSubscription,
    required this.cancelAtPeriodEnd,
    required this.locationCount,
    required this.currentPeriodEnd,
    required this.isTrial,
    required this.trialExpired,
    required this.trialEndsAt,
    required this.trialDaysLeft,
    required this.trialMaxLocations,
    required this.trialMaxBots,
    required this.plans,
    this.billingInterval,
    this.hasPaymentDetails = false,
  });

  bool get pastDue => status == 'past_due';

  factory BillingStatus.fromJson(Map<String, dynamic> j) => BillingStatus(
    plan: j['plan'] as String?,
    planDisplay: j['plan_display'] as String? ?? '—',
    status: j['status'] as String? ?? '',
    isActiveSubscription: j['is_active_subscription'] as bool? ?? false,
    cancelAtPeriodEnd: j['cancel_at_period_end'] as bool? ?? false,
    locationCount: j['location_count'] as int? ?? 1,
    currentPeriodEnd: j['current_period_end'] != null
        ? DateTime.tryParse(j['current_period_end'] as String)
        : null,
    isTrial: j['is_trial'] as bool? ?? false,
    trialExpired: j['trial_expired'] as bool? ?? false,
    trialEndsAt: j['trial_ends_at'] != null
        ? DateTime.tryParse(j['trial_ends_at'] as String)
        : null,
    trialDaysLeft: j['trial_days_left'] as int? ?? 0,
    trialMaxLocations: j['trial_max_locations'] as int? ?? 1,
    trialMaxBots: j['trial_max_bots'] as int? ?? 1,
    plans: (j['plans'] as List)
        .map((p) => BillingPlan.fromJson(p as Map<String, dynamic>))
        .toList(),
    billingInterval: j['billing_interval'] as String?,
    hasPaymentDetails: j['has_payment_details'] == true,
  );
}

/// businesses/overview/ or.../leads/ 409 LocationPriceChangeRequired payload
/// - a paying tenant adding a business past their currently-billed location
/// count must see this and explicitly confirm before the price actually
/// changes (never silently auto-charge). Thrown instead of a plain
/// ApiException so callers can branch on it specifically.
class PriceChangeRequiredException implements Exception {
  final String tierId;
  final String tierLabel;
  final int locationCount;
  final int priceCents;
  final String priceDisplay;
  PriceChangeRequiredException({
    required this.tierId,
    required this.tierLabel,
    required this.locationCount,
    required this.priceCents,
    required this.priceDisplay,
  });
  factory PriceChangeRequiredException.fromJson(Map<String, dynamic> j) =>
      PriceChangeRequiredException(
        tierId: j['tier_id'] as String? ?? '',
        tierLabel: j['tier_label'] as String? ?? '',
        locationCount: j['location_count'] as int? ?? 0,
        priceCents: j['price_cents'] as int? ?? 0,
        priceDisplay: j['price_display'] as String? ?? '',
      );
}

class BillingQuote {
  final String tierId;
  final String tierLabel;
  final int locationCount;
  final int priceCents;
  final String priceDisplay;
  final int? aiConversationsMax;
  final int? teamSeatsMax;
  final bool contactSalesRequired;
  final String interval;
  final String? monthlyEquivalentDisplay, yearlySavingDisplay;
  BillingQuote({
    required this.tierId,
    required this.tierLabel,
    required this.locationCount,
    required this.priceCents,
    required this.priceDisplay,
    this.aiConversationsMax,
    this.teamSeatsMax,
    this.contactSalesRequired = false,
    this.interval = 'month',
    this.monthlyEquivalentDisplay,
    this.yearlySavingDisplay,
  });
  factory BillingQuote.fromJson(Map<String, dynamic> j) => BillingQuote(
    tierId: j['tier_id'] as String? ?? '',
    tierLabel: j['tier_label'] as String? ?? '',
    locationCount: j['location_count'] as int? ?? 1,
    priceCents: j['price_cents'] as int? ?? 0,
    priceDisplay: j['price_display'] as String? ?? '',
    aiConversationsMax: j['ai_conversations_max'] as int?,
    teamSeatsMax: j['team_seats_max'] as int?,
    interval: j['interval'] as String? ?? 'month',
    monthlyEquivalentDisplay: j['monthly_equivalent_display'] as String?,
    yearlySavingDisplay: j['yearly_saving_display'] as String?,
  );
}

/// The plan a refused choice points to ("Starter covers 1 location ...
/// choose Growth"), alongside the server's message.
class BillingChoiceException extends ApiException {
  final String? suggestedPlan;
  BillingChoiceException(super.message, {this.suggestedPlan});
}

class KnowledgeChunk {
  final int id;
  final String text;
  final String sourceUrl;
  final bool isApproved;
  final String heading;
  final int? sourceId;
  final int? pageNumber;
  KnowledgeChunk({
    required this.id,
    required this.text,
    required this.sourceUrl,
    required this.isApproved,
    this.heading = '',
    this.sourceId,
    this.pageNumber,
  });
  factory KnowledgeChunk.fromJson(Map<String, dynamic> j) => KnowledgeChunk(
    id: j['id'] as int,
    text: j['text'] as String? ?? '',
    sourceUrl: j['source_url'] as String? ?? '',
    isApproved: j['is_approved'] as bool? ?? true,
    heading: j['heading'] as String? ?? '',
    sourceId: j['source_id'] as int?,
    pageNumber: j['page_number'] as int?,
  );
}

/// One origin of knowledge: a crawled website page, an uploaded document or
/// pasted text (GET .../knowledge/sources/, docs/API_KNOWLEDGE.md).
class KnowledgeSource {
  final int id;
  final String kind; // WEBSITE | DOCUMENT | TEXT | ENTRY
  final String url;
  final String title;
  final String fileName;
  final String status; // PENDING | PROCESSING | INDEXED | FAILED
  final String error;
  final int chunkCount;
  final int? pageCount;
  final DateTime? lastIndexedAt;
  // VERIFIED | AWAITING_VERIFICATION | WEBSITE | DOCUMENT | OUTDATED | CONFLICTING
  final String trust;
  final String trustLabel;
  final DateTime? verifiedAt;
  KnowledgeSource({
    required this.id,
    required this.kind,
    required this.url,
    required this.title,
    required this.fileName,
    required this.status,
    required this.error,
    required this.chunkCount,
    this.pageCount,
    this.lastIndexedAt,
    this.trust = '',
    this.trustLabel = '',
    this.verifiedAt,
  });
  String get displayName =>
      title.isNotEmpty ? title : (fileName.isNotEmpty ? fileName : url);
  bool get busy => status == 'PENDING' || status == 'PROCESSING';
  factory KnowledgeSource.fromJson(Map<String, dynamic> j) => KnowledgeSource(
    id: j['id'] as int,
    kind: j['kind'] as String? ?? 'WEBSITE',
    url: j['url'] as String? ?? '',
    title: j['title'] as String? ?? '',
    fileName: j['file_name'] as String? ?? '',
    status: j['status'] as String? ?? 'PENDING',
    error: j['error'] as String? ?? '',
    chunkCount: j['chunk_count'] as int? ?? 0,
    pageCount: j['page_count'] as int?,
    lastIndexedAt: DateTime.tryParse(j['last_indexed_at'] as String? ?? ''),
    trust: j['trust'] as String? ?? '',
    trustLabel: j['trust_label'] as String? ?? '',
    verifiedAt: DateTime.tryParse(j['verified_at'] as String? ?? ''),
  );
}

class KnowledgeJob {
  final int id;
  final String kind; // CRAWL | DOCUMENT | REINDEX
  final String status; // PENDING | PROCESSING | SUCCEEDED | PARTIAL | FAILED
  final Map<String, dynamic> stats;
  final List<Map<String, dynamic>> failures;
  final String error;
  final DateTime? finishedAt;
  KnowledgeJob({
    required this.id,
    required this.kind,
    required this.status,
    required this.stats,
    required this.failures,
    required this.error,
    this.finishedAt,
  });
  factory KnowledgeJob.fromJson(Map<String, dynamic> j) => KnowledgeJob(
    id: j['id'] as int,
    kind: j['kind'] as String? ?? '',
    status: j['status'] as String? ?? '',
    stats: (j['stats'] as Map?)?.cast<String, dynamic>() ?? const {},
    failures: ((j['failures'] as List?) ?? const [])
        .whereType<Map>()
        .map((e) => e.cast<String, dynamic>())
        .toList(),
    error: j['error'] as String? ?? '',
    finishedAt: DateTime.tryParse(j['finished_at'] as String? ?? ''),
  );
}

/// GET .../knowledge/status/ - the same summary the web dashboard shows.
class KnowledgeStatus {
  final String status; // EMPTY | PENDING | PROCESSING | INDEXED | PARTIAL | FAILED
  final DateTime? lastIndexedAt;
  final bool jobInProgress;
  final int chunkCount;
  final int sourceCount;
  final int openKnowledgeGaps;
  final KnowledgeJob? latestJob;
  final List<KnowledgeSource> failedSources;
  KnowledgeStatus({
    required this.status,
    required this.jobInProgress,
    required this.chunkCount,
    required this.sourceCount,
    required this.openKnowledgeGaps,
    required this.failedSources,
    this.lastIndexedAt,
    this.latestJob,
  });
  factory KnowledgeStatus.fromJson(Map<String, dynamic> j) => KnowledgeStatus(
    status: j['status'] as String? ?? 'EMPTY',
    lastIndexedAt: DateTime.tryParse(j['last_indexed_at'] as String? ?? ''),
    jobInProgress: j['job_in_progress'] as bool? ?? false,
    chunkCount: j['chunk_count'] as int? ?? 0,
    sourceCount: j['source_count'] as int? ?? 0,
    openKnowledgeGaps: j['open_knowledge_gaps'] as int? ?? 0,
    latestJob: j['latest_job'] is Map
        ? KnowledgeJob.fromJson((j['latest_job'] as Map).cast<String, dynamic>())
        : null,
    failedSources: ((j['failed_sources'] as List?) ?? const [])
        .map((e) => KnowledgeSource.fromJson((e as Map).cast<String, dynamic>()))
        .toList(),
  );
}

class KnowledgeGap {
  final int id;
  final String question;
  final int occurrenceCount;
  final DateTime lastSeenAt;
  final bool resolved;
  final int? answerEntryId;
  KnowledgeGap({
    required this.id,
    required this.question,
    required this.occurrenceCount,
    required this.lastSeenAt,
    required this.resolved,
    this.answerEntryId,
  });
  factory KnowledgeGap.fromJson(Map<String, dynamic> j) => KnowledgeGap(
    id: j['id'] as int,
    question: j['representative_question'] as String? ?? '',
    occurrenceCount: j['occurrence_count'] as int? ?? 1,
    lastSeenAt: DateTime.parse(j['last_seen_at'] as String),
    resolved: j['resolved_at'] != null,
    answerEntryId: j['answer_entry_id'] as int?,
  );
}

/// Kinds of business information an owner can enter (Knowledge Centre).
const knowledgeEntryKinds = <String, String>{
  'FAQ': 'Question & answer',
  'PRODUCT': 'Product',
  'SERVICE': 'Service',
  'PRICING': 'Price list',
  'HOURS': 'Opening hours',
  'DELIVERY': 'Delivery',
  'LOCATION': 'Location',
  'POLICY': 'Policy',
  'GENERAL': 'Other information',
};

/// Plain-language trust labels shared by every knowledge list.
String knowledgeTrustLabel(String trust) => const {
  'VERIFIED': 'Verified',
  'AWAITING_VERIFICATION': 'Awaiting verification',
  'WEBSITE': 'From your website',
  'DOCUMENT': 'From a document',
  'OUTDATED': 'Possibly outdated',
  'CONFLICTING': 'Disagrees with other information',
}[trust] ?? trust;

/// A save rejected with per-field messages (HTTP 400 {error, fields}).
class FieldErrorsException extends ApiException {
  final Map<String, String> fields;
  FieldErrorsException(super.message, this.fields);
}

/// GET .../knowledge/centre/ - what needs the owner's attention.
class KnowledgeCentreSummary {
  final Map<String, int> trust;
  final Map<String, int> entriesByKind;
  final int entryCount;
  final int openConflicts;
  final int unansweredQuestions;
  final int unansweredQuestionAsks;
  final int needsAttention;
  final int reviewDays;
  final bool preferVerified;
  final bool canCurate;
  KnowledgeCentreSummary({
    required this.trust,
    required this.entriesByKind,
    required this.entryCount,
    required this.openConflicts,
    required this.unansweredQuestions,
    required this.unansweredQuestionAsks,
    required this.needsAttention,
    required this.reviewDays,
    required this.preferVerified,
    required this.canCurate,
  });
  int trustCount(String key) => trust[key] ?? 0;
  factory KnowledgeCentreSummary.fromJson(Map<String, dynamic> j) {
    Map<String, int> counts(dynamic v) => ((v as Map?) ?? const {})
        .map((k, n) => MapEntry(k.toString(), (n as num).toInt()));
    final policy = (j['policy'] as Map?)?.cast<String, dynamic>() ?? const {};
    return KnowledgeCentreSummary(
      trust: counts(j['trust']),
      entriesByKind: counts(j['entries_by_kind']),
      entryCount: j['entry_count'] as int? ?? 0,
      openConflicts: j['open_conflicts'] as int? ?? 0,
      unansweredQuestions: j['unanswered_questions'] as int? ?? 0,
      unansweredQuestionAsks: j['unanswered_question_asks'] as int? ?? 0,
      needsAttention: j['needs_attention'] as int? ?? 0,
      reviewDays: policy['review_days'] as int? ?? 180,
      preferVerified: policy['prefer_verified'] as bool? ?? true,
      canCurate: j['can_curate'] as bool? ?? false,
    );
  }
}

/// One piece of business information (FAQ, product, hours, ...).
class KnowledgeEntry {
  final int id;
  final String kind;
  final String kindLabel;
  final String title;
  final String body;
  final Map<String, dynamic> data;
  final int sourceId;
  final String status; // indexing status of its source
  final String error;
  final String trust;
  final String updatedByName;
  final DateTime? updatedAt;
  KnowledgeEntry({
    required this.id,
    required this.kind,
    required this.kindLabel,
    required this.title,
    required this.body,
    required this.data,
    required this.sourceId,
    required this.status,
    required this.error,
    required this.trust,
    required this.updatedByName,
    this.updatedAt,
  });
  bool get busy => status == 'PENDING' || status == 'PROCESSING';
  factory KnowledgeEntry.fromJson(Map<String, dynamic> j) => KnowledgeEntry(
    id: j['id'] as int,
    kind: j['kind'] as String? ?? 'GENERAL',
    kindLabel: j['kind_label'] as String? ?? '',
    title: j['title'] as String? ?? '',
    body: j['body'] as String? ?? '',
    data: (j['data'] as Map?)?.cast<String, dynamic>() ?? <String, dynamic>{},
    sourceId: j['source'] as int,
    status: j['status'] as String? ?? 'PENDING',
    error: j['error'] as String? ?? '',
    trust: j['trust'] as String? ?? '',
    updatedByName: j['updated_by_name'] as String? ?? '',
    updatedAt: DateTime.tryParse(j['updated_at'] as String? ?? ''),
  );
}

class KnowledgeConflictSide {
  final int sourceId;
  final String kind;
  final String title;
  final String url;
  final String excerpt;
  final List<String> values;
  KnowledgeConflictSide({
    required this.sourceId,
    required this.kind,
    required this.title,
    required this.url,
    required this.excerpt,
    required this.values,
  });
  String get displayName {
    if (kind == 'WEBSITE') {
      final path = Uri.tryParse(url)?.path ?? url;
      return 'Website: ${path.isEmpty || path == '/' ? 'Home page' : path}';
    }
    if (kind == 'ENTRY') return 'Business information: $title';
    return '${kind == 'DOCUMENT' ? 'Document' : 'Pasted text'}: $title';
  }
}

/// Two sources stating different prices or hours for the same thing.
class KnowledgeConflict {
  final int id;
  final String kind; // PRICE | HOURS
  final String subject;
  final String status;
  final KnowledgeConflictSide a;
  final KnowledgeConflictSide b;
  KnowledgeConflict({
    required this.id,
    required this.kind,
    required this.subject,
    required this.status,
    required this.a,
    required this.b,
  });
  String get headline =>
      kind == 'HOURS' ? 'Opening hours on $subject' : 'Price of $subject';
  factory KnowledgeConflict.fromJson(Map<String, dynamic> j) {
    KnowledgeConflictSide side(String key) {
      final src = (j['source_$key'] as Map).cast<String, dynamic>();
      return KnowledgeConflictSide(
        sourceId: src['id'] as int,
        kind: src['kind'] as String? ?? '',
        title: (src['title'] as String?)?.isNotEmpty == true
            ? src['title'] as String
            : (src['file_name'] as String? ?? ''),
        url: src['url'] as String? ?? '',
        excerpt: j['excerpt_$key'] as String? ?? '',
        values: ((j['values_$key'] as List?) ?? const []).map((e) => '$e').toList(),
      );
    }

    return KnowledgeConflict(
      id: j['id'] as int,
      kind: j['kind'] as String? ?? 'PRICE',
      subject: j['subject'] as String? ?? '',
      status: j['status'] as String? ?? 'OPEN',
      a: side('a'),
      b: side('b'),
    );
  }
}

// ── AI providers (Milestone 3) ─────────────────────────────────────────────
// Display models only: provider choice, model selection and fallback all run
// in Django. No credential is ever sent to the app.

class AiModelInfo {
  final String id;
  final String provider;
  final String model;
  final String name;
  final bool available;
  final String note;
  final int? contextWindow;
  final String? inputPrice;
  final String? outputPrice;
  final String currency;
  AiModelInfo({
    required this.id,
    required this.provider,
    required this.model,
    required this.name,
    required this.available,
    required this.note,
    this.contextWindow,
    this.inputPrice,
    this.outputPrice,
    this.currency = '',
  });
  bool get priced => inputPrice != null && outputPrice != null;
  factory AiModelInfo.fromJson(Map<String, dynamic> j) {
    final pricing = (j['pricing'] as Map?)?.cast<String, dynamic>();
    return AiModelInfo(
      id: j['id'] as String? ?? '',
      provider: j['provider'] as String? ?? '',
      model: j['model'] as String? ?? '',
      name: j['name'] as String? ?? '',
      available: j['available'] as bool? ?? true,
      note: j['note'] as String? ?? '',
      contextWindow: (j['context_window'] as num?)?.toInt(),
      inputPrice: pricing?['input_per_million'] as String?,
      outputPrice: pricing?['output_per_million'] as String?,
      currency: pricing?['currency'] as String? ?? '',
    );
  }
}

class AiProviderInfo {
  final String id;
  final String name;
  final String description;
  final bool requiresExplicitApproval;
  final bool approved;
  final String approvalSource;
  final bool configured;
  final String status;
  final String statusLabel;
  final List<AiModelInfo> models;
  AiProviderInfo({
    required this.id,
    required this.name,
    required this.description,
    required this.requiresExplicitApproval,
    required this.approved,
    required this.approvalSource,
    required this.configured,
    required this.status,
    required this.statusLabel,
    required this.models,
  });
  bool get approvedByBusiness => approvalSource == 'business';
  factory AiProviderInfo.fromJson(Map<String, dynamic> j) => AiProviderInfo(
        id: j['id'] as String? ?? '',
        name: j['name'] as String? ?? '',
        description: j['description'] as String? ?? '',
        requiresExplicitApproval: j['requires_explicit_approval'] as bool? ?? false,
        approved: j['approved'] as bool? ?? false,
        approvalSource: j['approval_source'] as String? ?? 'default',
        configured: j['configured'] as bool? ?? false,
        status: j['status'] as String? ?? 'not_configured',
        statusLabel: j['status_label'] as String? ?? '',
        models: ((j['models'] as List?) ?? const [])
            .map((m) => AiModelInfo.fromJson((m as Map).cast<String, dynamic>()))
            .toList(),
      );
}

class AiModelRef {
  final String provider;
  final String model;
  final String name;
  AiModelRef({required this.provider, required this.model, required this.name});
  String get id => '$provider:$model';
  static AiModelRef? fromJson(dynamic j) {
    if (j is! Map) return null;
    return AiModelRef(
      provider: j['provider'] as String? ?? '',
      model: j['model'] as String? ?? '',
      name: j['name'] as String? ?? '',
    );
  }
}

class AiTaskSetting {
  final String id;
  final String label;
  final String description;
  final AiModelRef? active;
  final List<AiModelRef> fallbacks;
  final AiModelRef? preference;
  final bool preferenceInUse;
  AiTaskSetting({
    required this.id,
    required this.label,
    required this.description,
    this.active,
    required this.fallbacks,
    this.preference,
    this.preferenceInUse = true,
  });
  factory AiTaskSetting.fromJson(Map<String, dynamic> j) => AiTaskSetting(
        id: j['id'] as String? ?? '',
        label: j['label'] as String? ?? '',
        description: j['description'] as String? ?? '',
        active: AiModelRef.fromJson(j['active']),
        fallbacks: ((j['fallbacks'] as List?) ?? const [])
            .map(AiModelRef.fromJson)
            .whereType<AiModelRef>()
            .toList(),
        preference: AiModelRef.fromJson(j['preference']),
        preferenceInUse: (j['preference'] as Map?)?['in_use'] as bool? ?? true,
      );
}

class AiSettings {
  final bool canManage;
  final List<AiProviderInfo> providers;
  final List<AiTaskSetting> tasks;
  final List<({String label, String? provider, String? task, String userName, DateTime? at})> recentChanges;
  AiSettings({
    required this.canManage,
    required this.providers,
    required this.tasks,
    required this.recentChanges,
  });
  String providerName(String id) =>
      providers.where((p) => p.id == id).map((p) => p.name).firstOrNull ?? id;
  String taskLabel(String id) => tasks.where((t) => t.id == id).map((t) => t.label).firstOrNull ?? id;

  /// Models a manager may pick for a task: approved, connected and available.
  List<AiModelInfo> get selectableModels => [
        for (final p in providers)
          if (p.approved && p.configured)
            for (final m in p.models)
              if (m.available) m,
      ];
  factory AiSettings.fromJson(Map<String, dynamic> j) => AiSettings(
        canManage: j['can_manage'] as bool? ?? false,
        providers: ((j['providers'] as List?) ?? const [])
            .map((p) => AiProviderInfo.fromJson((p as Map).cast<String, dynamic>()))
            .toList(),
        tasks: ((j['tasks'] as List?) ?? const [])
            .map((t) => AiTaskSetting.fromJson((t as Map).cast<String, dynamic>()))
            .toList(),
        recentChanges: ((j['recent_changes'] as List?) ?? const []).map((c) {
          final m = (c as Map).cast<String, dynamic>();
          final detail = (m['detail'] as Map?)?.cast<String, dynamic>() ?? const {};
          return (
            label: m['label'] as String? ?? '',
            provider: detail['provider'] as String?,
            task: detail['task'] as String?,
            userName: m['user_name'] as String? ?? '',
            at: DateTime.tryParse(m['created_at'] as String? ?? ''),
          );
        }).toList(),
      );
}

class AiUsageRow {
  final String label;
  final int requests;
  final int failed;
  final Map<String, String> cost;
  AiUsageRow({required this.label, required this.requests, required this.failed, required this.cost});
  factory AiUsageRow.fromJson(Map<String, dynamic> j) => AiUsageRow(
        label: (j['label'] ?? j['key'] ?? '').toString(),
        requests: (j['requests'] as num?)?.toInt() ?? 0,
        failed: (j['failed'] as num?)?.toInt() ?? 0,
        cost: ((j['estimated_cost'] as Map?) ?? const {})
            .map((k, v) => MapEntry(k.toString(), v.toString())),
      );
}

class AiUsageReport {
  final int days;
  final int requests;
  final int failedRequests;
  final int fallbackAnswers;
  final int totalTokens;
  final int? avgLatencyMs;
  final Map<String, String> estimatedCost;
  final int unpricedAttempts;
  final List<AiUsageRow> byTask;
  final List<AiUsageRow> byProvider;
  AiUsageReport({
    required this.days,
    required this.requests,
    required this.failedRequests,
    required this.fallbackAnswers,
    required this.totalTokens,
    this.avgLatencyMs,
    required this.estimatedCost,
    required this.unpricedAttempts,
    required this.byTask,
    required this.byProvider,
  });
  factory AiUsageReport.fromJson(Map<String, dynamic> j) {
    List<AiUsageRow> rows(dynamic v) => ((v as List?) ?? const [])
        .map((r) => AiUsageRow.fromJson((r as Map).cast<String, dynamic>()))
        .toList();
    return AiUsageReport(
      days: (j['days'] as num?)?.toInt() ?? 30,
      requests: (j['requests'] as num?)?.toInt() ?? 0,
      failedRequests: (j['failed_requests'] as num?)?.toInt() ?? 0,
      fallbackAnswers: (j['fallback_answers'] as num?)?.toInt() ?? 0,
      totalTokens: (j['total_tokens'] as num?)?.toInt() ?? 0,
      avgLatencyMs: (j['avg_latency_ms'] as num?)?.toInt(),
      estimatedCost: ((j['estimated_cost'] as Map?) ?? const {})
          .map((k, v) => MapEntry(k.toString(), v.toString())),
      unpricedAttempts: (j['unpriced_attempts'] as num?)?.toInt() ?? 0,
      byTask: rows(j['by_task']),
      byProvider: rows(j['by_provider']),
    );
  }
}

/// "$0.42", "<$0.01", "—" - only ever from costs the server calculated.
String formatAiCost(Map<String, String> cost) {
  if (cost.isEmpty) return '—';
  return cost.entries.map((e) {
    final amount = double.tryParse(e.value) ?? 0;
    final text = amount > 0 && amount < 0.01 ? '<0.01' : amount.toStringAsFixed(2);
    return e.key == 'USD' ? (text.startsWith('<') ? '<\$0.01' : '\$$text') : '$text ${e.key}';
  }).join(' + ');
}

// ── AI actions (Milestone 4) ────────────────────────────────────────────────

class AiTool {
  final String id;
  final String name;
  final String description;
  final String category;
  final String risk; // LOW | MEDIUM | HIGH
  final bool forReceptionist;
  final bool enabled;
  final String approval; // DEFAULT | ALWAYS | AUTO
  final bool requiresApproval;
  final bool defaultRequiresApproval;
  AiTool({
    required this.id,
    required this.name,
    required this.description,
    required this.category,
    required this.risk,
    required this.forReceptionist,
    required this.enabled,
    required this.approval,
    required this.requiresApproval,
    required this.defaultRequiresApproval,
  });
  String get riskLabel => switch (risk) { 'LOW' => 'Low impact', 'MEDIUM' => 'Medium impact', _ => 'High impact' };
  factory AiTool.fromJson(Map<String, dynamic> j) => AiTool(
        id: j['id'] as String,
        name: j['name'] as String? ?? j['id'] as String,
        description: j['description'] as String? ?? '',
        category: j['category'] as String? ?? '',
        risk: j['risk'] as String? ?? 'LOW',
        forReceptionist: j['for_receptionist'] as bool? ?? false,
        enabled: j['enabled'] as bool? ?? true,
        approval: j['approval'] as String? ?? 'DEFAULT',
        requiresApproval: j['requires_approval'] as bool? ?? false,
        defaultRequiresApproval: j['default_requires_approval'] as bool? ?? false,
      );
}

class AiToolSettings {
  final bool actionsEnabled;
  final bool canManage;
  final int pendingApprovals;
  final List<AiTool> tools;
  AiToolSettings({required this.actionsEnabled, required this.canManage, required this.pendingApprovals, required this.tools});
  List<AiTool> get receptionistTools => tools.where((t) => t.forReceptionist).toList();
  factory AiToolSettings.fromJson(Map<String, dynamic> j) => AiToolSettings(
        actionsEnabled: j['actions_enabled'] as bool? ?? false,
        canManage: j['can_manage'] as bool? ?? false,
        pendingApprovals: (j['pending_approvals'] as num?)?.toInt() ?? 0,
        tools: ((j['tools'] as List?) ?? const [])
            .map((t) => AiTool.fromJson((t as Map).cast<String, dynamic>()))
            .toList(),
      );
}

class AiToolExecution {
  final String id;
  final String tool;
  final String toolName;
  final String status;
  final String actor;
  final String requestedByName;
  final Map<String, dynamic> arguments;
  final String resultSummary;
  final String errorMessage;
  final String decidedByName;
  final String decisionNote;
  final int? conversationId;
  final String? leadName;
  final DateTime? createdAt;
  AiToolExecution({
    required this.id,
    required this.tool,
    required this.toolName,
    required this.status,
    required this.actor,
    required this.requestedByName,
    required this.arguments,
    required this.resultSummary,
    required this.errorMessage,
    required this.decidedByName,
    required this.decisionNote,
    required this.conversationId,
    required this.leadName,
    required this.createdAt,
  });

  bool get pending => status == 'AWAITING_APPROVAL';
  String get statusLabel => switch (status) {
        'COMPLETED' => 'Done',
        'AWAITING_APPROVAL' => 'Waiting for approval',
        'FAILED' => 'Didn’t work',
        'REJECTED' => 'Rejected',
        'CANCELLED' => 'Expired',
        'APPROVED' => 'Approved',
        'RUNNING' => 'Running',
        _ => status,
      };

  static const _labels = {
    'requested_time': 'Requested time', 'service': 'For', 'notes': 'Notes', 'text': 'Note',
    'team_member': 'Team member', 'message': 'Message', 'status': 'New stage', 'reason': 'Reason',
    'task': 'Task', 'due_at': 'Due', 'due_in_hours': 'Due in (hours)', 'assign_to': 'Assign to',
    'name': 'Name', 'email': 'Email', 'phone': 'Phone', 'interest': 'Interested in', 'location': 'Location',
    'preferred_contact_method': 'Contact by', 'preferred_time': 'Best time', 'urgency': 'Urgency',
  };

  /// Readable (label, value) rows for the request details.
  List<(String, String)> get details => [
        for (final e in arguments.entries)
          if (e.key != 'lead_id' && e.key != 'conversation_id')
            (_labels[e.key] ?? e.key.replaceAll('_', ' '), e.value is Map || e.value is List ? jsonEncode(e.value) : '${e.value}'),
      ];

  factory AiToolExecution.fromJson(Map<String, dynamic> j) {
    final lead = (j['lead'] as Map?)?.cast<String, dynamic>();
    final leadLabel = lead == null
        ? null
        : [lead['name'], lead['email'], lead['phone']].whereType<String>().where((v) => v.isNotEmpty).firstOrNull ?? 'Customer';
    return AiToolExecution(
      id: j['id'] as String,
      tool: j['tool'] as String? ?? '',
      toolName: j['tool_name'] as String? ?? j['tool'] as String? ?? '',
      status: j['status'] as String? ?? '',
      actor: j['actor'] as String? ?? '',
      requestedByName: j['requested_by_name'] as String? ?? '',
      arguments: (j['arguments'] as Map?)?.cast<String, dynamic>() ?? const {},
      resultSummary: ((j['result'] as Map?)?['summary'] as String?) ?? '',
      errorMessage: j['error_message'] as String? ?? '',
      decidedByName: j['decided_by_name'] as String? ?? '',
      decisionNote: j['decision_note'] as String? ?? '',
      conversationId: (j['conversation_id'] as num?)?.toInt(),
      leadName: leadLabel,
      createdAt: DateTime.tryParse(j['created_at'] as String? ?? ''),
    );
  }
}

class DashboardApi {
  DashboardApi._();
  static final DashboardApi instance = DashboardApi._();

  Uri _u(String path) => Uri.parse('${ApiClient.baseUrl}$path');

  Future<Map<String, String>> _headers() async {
    final token = await Session.instance.currentToken();
    return {
      'Content-Type': 'application/json',
      if (token != null) 'Authorization': 'Token $token',
    };
  }

  Never _throwFor(http.Response res, String fallback) {
    // Mirrors receptionist.html's axios response interceptor: on any 401,
    // drop the dead token and force the user back to sign-in immediately,
    // via the global navigator key (see services/navigation.dart), instead
    // of leaving them stuck on a screen that will 401 forever.
    if (res.statusCode == 401) {
      // Fire-and-forget: this function must stay synchronous (Never return
      // type), and callers already surface the resulting ApiException.
      Session.instance.clearToken();
      AppNavigator.forceSignOut();
    }
    try {
      final data = jsonDecode(res.body);
      final refusal = CapabilityUnavailable.fromBody(data);
      if (refusal != null) throw refusal;
      if (data is Map) {
        if (data['error'] is String) {
          throw ApiException(data['error'] as String);
        }
        if (data['detail'] is String) {
          throw ApiException(data['detail'] as String);
        }
        final first = data.values.isNotEmpty ? data.values.first : null;
        if (first is List && first.isNotEmpty) {
          throw ApiException(first.first.toString());
        }
      }
    } on ApiException {
      rethrow;
    } catch (_) {
      // fall through
    }
    throw ApiException(fallback);
  }

  // ── Businesses ────────────────────────────────────────────────────────

  Future<List<Business>> listBusinesses() async {
    final res = await http.get(
      // page_size=100 so a tenant's full business list always fits on one
      // page - this ViewSet's list() action is paginated (DRF's global
      // LimitOffsetPagination default) unlike the custom @action endpoints
      // below, which return plain arrays.
      _u('/api/receptionist/businesses/?limit=100'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load businesses.');
    final decoded = jsonDecode(res.body);
    final list = decoded is Map ? decoded['results'] as List : decoded as List;
    return list
        .map((e) => Business.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<Business> createBusiness({
    required String name,
    required String websiteUrl,
    bool confirmPriceChange = false,
    String? timezone,
  }) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/'),
      headers: await _headers(),
      body: jsonEncode({
        'name': name,
        'website_url': websiteUrl,
        'timezone': ?timezone,
        if (confirmPriceChange) 'confirm_price_change': true,
      }),
    );
    if (res.statusCode == 409) {
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      if (data['price_change_required'] == true) {
        throw PriceChangeRequiredException.fromJson(data);
      }
    }
    if (res.statusCode != 201) _throwFor(res, 'Could not create business.');
    return Business.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// Sets the business's time zone (owners and admins only; the server
  /// refuses anyone else). Returns false when it was not saved.
  Future<bool> setBusinessTimezone(int businessId, String zone) async {
    try {
      final res = await http.patch(
        _u('/api/receptionist/businesses/$businessId/'),
        headers: await _headers(),
        body: jsonEncode({'timezone': zone}),
      );
      return res.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  Future<void> deleteBusiness(int businessId) async {
    final res = await http.delete(
      _u('/api/receptionist/businesses/$businessId/'),
      headers: await _headers(),
    );
    if (res.statusCode != 204 && res.statusCode != 200) {
      _throwFor(res, 'Could not delete business.');
    }
  }

  Future<Business> goLive(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/go-live/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not go live.');
    return Business.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<Business> archiveBusiness(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/archive/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not pause this receptionist.');
    return Business.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<Business> reactivateBusiness(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/reactivate/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not resume this receptionist.');
    }
    return Business.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<BusinessSummary> summary(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/summary/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load stats.');
    return BusinessSummary.fromJson(
      jsonDecode(res.body) as Map<String, dynamic>,
    );
  }

  Future<Business> getBusiness(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load business.');
    return Business.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // Crawling runs on a background worker now (see BusinessViewSet.crawl on
  // the backend), so this just queues the job - it returns as soon as the
  // job is accepted (202), well before any pages are actually fetched.
  // Callers must poll getBusiness() for crawl_in_progress/crawl_error
  // instead of expecting a chunk count back here.
  Future<void> crawl(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/crawl/'),
      headers: await _headers(),
    );
    if (res.statusCode != 202) _throwFor(res, 'Crawl failed.');
  }

  Future<void> updatePushMinUrgency(int businessId, String value) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/'),
      headers: await _headers(),
      body: jsonEncode({'push_min_urgency': value}),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not update notification setting.');
    }
  }

  // ── Priority feed / conversations ───────────────────────────────────────

  Future<List<PriorityConversation>> priorityQueue(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/priority-queue/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load conversations.');
    return (jsonDecode(res.body) as List)
        .map((e) => PriorityConversation.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<ConversationDetail> conversationDetail(
    int businessId,
    int conversationId,
  ) async {
    final res = await http.get(
      _u(
        '/api/receptionist/businesses/$businessId/conversations/$conversationId/',
      ),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load conversation.');
    return ConversationDetail.fromJson(
      jsonDecode(res.body) as Map<String, dynamic>,
    );
  }

  Future<void> replyToConversation(
    int businessId,
    int conversationId,
    String message, {
    bool resolve = false,
  }) async {
    final res = await http.post(
      _u(
        '/api/receptionist/businesses/$businessId/conversations/$conversationId/reply/',
      ),
      headers: await _headers(),
      body: jsonEncode({'message': message, if (resolve) 'resolve': true}),
    );
    if (res.statusCode != 201) _throwFor(res, 'Could not send reply.');
  }

  // ── Chatbots ─────────────────────────────────────────────────────────

  Future<List<ChatbotPersona>> listBots(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/bots/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load chatbots.');
    return (jsonDecode(res.body) as List)
        .map((e) => ChatbotPersona.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<ChatbotPersona> createBot(int businessId, String name) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/bots/'),
      headers: await _headers(),
      body: jsonEncode({'name': name}),
    );
    if (res.statusCode != 201) _throwFor(res, 'Could not create bot.');
    return ChatbotPersona.fromJson(
      jsonDecode(res.body) as Map<String, dynamic>,
    );
  }

  Future<ChatbotPersona> updateBot(
    int businessId,
    int botId, {
    String? name,
    String? tone,
    List<String>? languages,
    String? greeting,
    bool? isDefault,
  }) async {
    final res = await http.put(
      _u('/api/receptionist/businesses/$businessId/bots/$botId/'),
      headers: await _headers(),
      body: jsonEncode({
        'name': ?name,
        'tone': ?tone,
        'languages': ?languages,
        'greeting': ?greeting,
        'is_default': ?isDefault,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not update chatbot.');
    return ChatbotPersona.fromJson(
      jsonDecode(res.body) as Map<String, dynamic>,
    );
  }

  Future<void> deleteBot(int businessId, int botId) async {
    final res = await http.delete(
      _u('/api/receptionist/businesses/$businessId/bots/$botId/'),
      headers: await _headers(),
    );
    if (res.statusCode != 204 && res.statusCode != 200) {
      _throwFor(res, 'Could not delete chatbot.');
    }
  }

  /// Owner testing their own bot from the dashboard - the dedicated
  /// side-effect-free /sandbox/ endpoint (not the public /chat/ endpoint:
  /// sandbox never persists a conversation, never counts against trial/plan
  /// conversation caps, and lets unsaved persona edits be previewed before
  /// saving). Returns the full result so the UI can show urgency/handoff
  /// state, not just the reply text.
  Future<SandboxReply> sandboxChat(
    int businessId, {
    required int botId,
    required String message,
    List<Map<String, String>> history = const [],
    bool includeUnapproved = true,
  }) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/sandbox/'),
      headers: await _headers(),
      body: jsonEncode({
        'bot_id': botId,
        'message': message,
        'history': history,
        'include_unapproved': includeUnapproved,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Sandbox message failed.');
    return SandboxReply.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<AiConnectionStatus> checkAi(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/check-ai/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not check AI connection.');
    return AiConnectionStatus.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<SandboxInfo> sandboxInfo(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/sandbox-info/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load sandbox info.');
    return SandboxInfo.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── Leads ────────────────────────────────────────────────────────────

  Future<List<CapturedLead>> listLeads(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/leads/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load leads.');
    return (jsonDecode(res.body) as List)
        .map((e) => CapturedLead.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<CapturedLead> updateLead(
    int businessId,
    int leadId, {
    String? status,
    double? estimatedValue,
    DateTime? followUpAt,
    String? notes,
    int? assignedTo,
    bool clearAssignedTo = false,
  }) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/leads/$leadId/'),
      headers: await _headers(),
      body: jsonEncode({
        'status': ?status,
        'estimated_value': ?estimatedValue,
        if (followUpAt != null) 'follow_up_at': followUpAt.toIso8601String(),
        'notes': ?notes,
        'assigned_to': ?assignedTo,
        if (clearAssignedTo) 'assigned_to': null,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not update lead.');
    return CapturedLead.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// Raw CSV bytes (text/csv response, not JSON) - callers save to a file
  /// and open the platform share sheet rather than parsing a body.
  Future<List<int>> exportLeadsCsv(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/leads/export/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not export leads.');
    return res.bodyBytes;
  }

  Future<List<int>> exportConversationsCsv(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/conversations/export/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not export conversations.');
    return res.bodyBytes;
  }

  // ── Knowledge ────────────────────────────────────────────────────────

  Future<List<KnowledgeChunk>> knowledgeChunks(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/knowledge/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load knowledge base.');
    return (jsonDecode(res.body) as List)
        .map((e) => KnowledgeChunk.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<KnowledgeChunk> updateKnowledgeChunk(
    int businessId,
    int chunkId,
    String text,
  ) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/knowledge/$chunkId/'),
      headers: await _headers(),
      body: jsonEncode({'text': text}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save correction.');
    return KnowledgeChunk.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<KnowledgeStatus> knowledgeStatus(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/knowledge/status/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load knowledge status.');
    return KnowledgeStatus.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<List<KnowledgeSource>> knowledgeSources(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/knowledge/sources/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load knowledge sources.');
    return (jsonDecode(res.body) as List)
        .map((e) => KnowledgeSource.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Pasted text (FAQ, price list, policy) as its own source. Indexed in
  /// the background: poll [knowledgeStatus] until jobInProgress is false.
  Future<KnowledgeSource> addKnowledgeText(
    int businessId,
    String title,
    String text,
  ) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/knowledge/sources/'),
      headers: await _headers(),
      body: jsonEncode({'title': title, 'text': text}),
    );
    if (res.statusCode != 202) _throwFor(res, 'Could not add that information.');
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    return KnowledgeSource.fromJson(data['source'] as Map<String, dynamic>);
  }

  /// PDF / TXT / MD / CSV / HTML upload (10 MB max), same endpoint as above.
  Future<KnowledgeSource> uploadKnowledgeFile(
    int businessId,
    String fileName,
    List<int> bytes,
  ) async {
    final token = await Session.instance.currentToken();
    final request = http.MultipartRequest(
      'POST',
      _u('/api/receptionist/businesses/$businessId/knowledge/sources/'),
    );
    if (token != null) request.headers['Authorization'] = 'Token $token';
    request.files.add(http.MultipartFile.fromBytes('file', bytes, filename: fileName));
    final res = await http.Response.fromStream(await request.send());
    if (res.statusCode != 202) _throwFor(res, 'Could not upload that file.');
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    return KnowledgeSource.fromJson(data['source'] as Map<String, dynamic>);
  }

  Future<void> reindexKnowledgeSource(int businessId, int sourceId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/knowledge/sources/$sourceId/reindex/'),
      headers: await _headers(),
    );
    if (res.statusCode != 202) _throwFor(res, 'Could not re-index that source.');
  }

  Future<void> deleteKnowledgeSource(int businessId, int sourceId) async {
    final res = await http.delete(
      _u('/api/receptionist/businesses/$businessId/knowledge/sources/$sourceId/'),
      headers: await _headers(),
    );
    if (res.statusCode != 204) _throwFor(res, 'Could not remove that source.');
  }

  /// Rebuild every source's search data from stored content (no re-crawl).
  Future<void> reindexKnowledge(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/knowledge/reindex/'),
      headers: await _headers(),
    );
    if (res.statusCode != 202) _throwFor(res, 'Could not start re-indexing.');
  }

  Future<List<KnowledgeGap>> knowledgeGaps(
    int businessId, {
    bool includeResolved = false,
  }) async {
    final res = await http.get(
      _u(
        '/api/receptionist/businesses/$businessId/knowledge-gaps/'
        '${includeResolved ? '?include_resolved=true' : ''}',
      ),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load knowledge gaps.');
    return (jsonDecode(res.body) as List)
        .map((e) => KnowledgeGap.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<KnowledgeGap> resolveKnowledgeGap(
    int businessId,
    int gapId, {
    bool resolved = true,
  }) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/knowledge-gaps/$gapId/'),
      headers: await _headers(),
      body: jsonEncode({'resolved': resolved}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not update knowledge gap.');
    return KnowledgeGap.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── Knowledge Centre (same endpoints as receptionist.html) ────────────

  String _kb(int businessId) => '/api/receptionist/businesses/$businessId/knowledge';

  /// Throws FieldErrorsException for a 400 that names fields.
  Never _throwWithFields(http.Response res, String fallback) {
    if (res.statusCode == 400) {
      try {
        final data = jsonDecode(res.body);
        if (data is Map && data['fields'] is Map) {
          throw FieldErrorsException(
            data['error'] as String? ?? fallback,
            (data['fields'] as Map).map((k, v) => MapEntry('$k', '$v')),
          );
        }
      } on FieldErrorsException {
        rethrow;
      } catch (_) {
        // not a field error - fall through
      }
    }
    _throwFor(res, fallback);
  }

  Future<KnowledgeCentreSummary> knowledgeCentre(int businessId) async {
    final res = await http.get(_u('${_kb(businessId)}/centre/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load the Knowledge Centre.');
    return KnowledgeCentreSummary.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<List<KnowledgeEntry>> knowledgeEntries(int businessId) async {
    final res = await http.get(_u('${_kb(businessId)}/entries/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load your business information.');
    return (jsonDecode(res.body) as List)
        .map((e) => KnowledgeEntry.fromJson((e as Map).cast<String, dynamic>()))
        .toList();
  }

  /// Create (entryId == null) or update an entry. Returns the saved entry;
  /// `queued` is true when it is being (re)indexed for the receptionist.
  Future<({KnowledgeEntry entry, bool queued})> saveKnowledgeEntry(
    int businessId, {
    int? entryId,
    required String kind,
    required String title,
    required String body,
    required Map<String, dynamic> data,
    bool? verify,
  }) async {
    final payload = jsonEncode({
      'kind': kind,
      'title': title,
      'body': body,
      'data': data,
      'verify': ?verify,
    });
    final res = entryId == null
        ? await http.post(_u('${_kb(businessId)}/entries/'), headers: await _headers(), body: payload)
        : await http.patch(_u('${_kb(businessId)}/entries/$entryId/'), headers: await _headers(), body: payload);
    if (res.statusCode != 200 && res.statusCode != 202) {
      _throwWithFields(res, 'Could not save that information.');
    }
    final body0 = jsonDecode(res.body) as Map<String, dynamic>;
    return (
      entry: KnowledgeEntry.fromJson((body0['entry'] as Map).cast<String, dynamic>()),
      queued: body0['job'] != null,
    );
  }

  Future<void> deleteKnowledgeEntry(int businessId, int entryId) async {
    final res = await http.delete(_u('${_kb(businessId)}/entries/$entryId/'), headers: await _headers());
    if (res.statusCode != 204) _throwFor(res, 'Could not remove that information.');
  }

  Future<void> verifyKnowledgeSource(int businessId, int sourceId, {bool verified = true}) async {
    final res = await http.post(
      _u('${_kb(businessId)}/sources/$sourceId/verify/'),
      headers: await _headers(),
      body: jsonEncode({'verified': verified}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not update that information.');
  }

  Future<void> markKnowledgeSourceOutdated(int businessId, int sourceId, {bool outdated = true}) async {
    final res = await http.post(
      _u('${_kb(businessId)}/sources/$sourceId/outdated/'),
      headers: await _headers(),
      body: jsonEncode({'outdated': outdated}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not update that information.');
  }

  Future<List<KnowledgeConflict>> knowledgeConflicts(int businessId) async {
    final res = await http.get(_u('${_kb(businessId)}/conflicts/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load conflicting information.');
    return (jsonDecode(res.body) as List)
        .map((e) => KnowledgeConflict.fromJson((e as Map).cast<String, dynamic>()))
        .toList();
  }

  /// resolution: KEEP_A | KEEP_B | NEW_ANSWER (with answer) | DISMISSED
  Future<void> resolveKnowledgeConflict(
    int businessId,
    int conflictId,
    String resolution, {
    String answer = '',
  }) async {
    final res = await http.post(
      _u('${_kb(businessId)}/conflicts/$conflictId/resolve/'),
      headers: await _headers(),
      body: jsonEncode({'resolution': resolution, 'answer': answer}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save your choice.');
  }

  /// Answer a question the receptionist could not; becomes an FAQ entry.
  Future<void> answerKnowledgeGap(int businessId, int gapId, String answer, {bool? verify}) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/knowledge-gaps/$gapId/answer/'),
      headers: await _headers(),
      body: jsonEncode({'answer': answer, 'verify': ?verify}),
    );
    if (res.statusCode != 200 && res.statusCode != 202) _throwFor(res, 'Could not save that answer.');
  }

  Future<void> updateKnowledgePolicy(int businessId, {required int reviewDays, required bool preferVerified}) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/'),
      headers: await _headers(),
      body: jsonEncode({
        'knowledge_review_days': reviewDays,
        'prefer_verified_knowledge': preferVerified,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save settings.');
  }

  // ── AI providers (Milestone 3) ──────────────────────────────────────────

  String _ai(int businessId) => '/api/receptionist/businesses/$businessId/ai';

  Future<AiSettings> aiSettings(int businessId) async {
    final res = await http.get(_u('${_ai(businessId)}/settings/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load AI settings.');
    return AiSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// approved: true (allow), false (block) or null (back to the default).
  Future<AiSettings> setAiProviderApproval(int businessId, String provider, bool? approved) async {
    final res = await http.post(
      _u('${_ai(businessId)}/providers/$provider/'),
      headers: await _headers(),
      body: jsonEncode({'approved': approved}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save the AI settings.');
    return AiSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// modelId "provider:model", or null to return the task to the default.
  Future<AiSettings> setAiTaskModel(int businessId, String task, String? modelId) async {
    final url = _u('${_ai(businessId)}/tasks/$task/');
    final http.Response res;
    if (modelId == null) {
      res = await http.delete(url, headers: await _headers());
    } else {
      final split = modelId.indexOf(':');
      res = await http.put(
        url,
        headers: await _headers(),
        body: jsonEncode({'provider': modelId.substring(0, split), 'model': modelId.substring(split + 1)}),
      );
    }
    if (res.statusCode != 200) _throwFor(res, 'Could not save the AI settings.');
    return AiSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<AiUsageReport> aiUsage(int businessId, {int days = 30}) async {
    final res = await http.get(_u('${_ai(businessId)}/usage/?days=$days'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load AI activity.');
    return AiUsageReport.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── AI actions (Milestone 4) ────────────────────────────────────────────
  // Only settings and human decisions go through here: tools themselves run
  // on the server (the receptionist, or an approval). There is no endpoint
  // to run a tool directly.

  String _biz(int businessId) => '/api/receptionist/businesses/$businessId';

  Future<AiToolSettings> aiTools(int businessId) async {
    final res = await http.get(_u('${_biz(businessId)}/tools/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load AI actions.');
    return AiToolSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<AiToolSettings> setAiActionsEnabled(int businessId, bool enabled) async {
    final res = await http.put(_u('${_biz(businessId)}/tools/'),
        headers: await _headers(), body: jsonEncode({'actions_enabled': enabled}));
    if (res.statusCode != 200) _throwFor(res, 'Could not save.');
    return AiToolSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<AiToolSettings> updateAiTool(int businessId, String toolId, {bool? enabled, String? approval}) async {
    final res = await http.patch(_u('${_biz(businessId)}/tools/$toolId/'),
        headers: await _headers(),
        body: jsonEncode({'enabled': ?enabled, 'approval': ?approval}));
    if (res.statusCode != 200) _throwFor(res, 'Could not save.');
    return AiToolSettings.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<List<AiToolExecution>> aiToolApprovals(int businessId) async {
    final res = await http.get(_u('${_biz(businessId)}/tool-approvals/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load approvals.');
    return (jsonDecode(res.body) as List).map((e) => AiToolExecution.fromJson((e as Map).cast<String, dynamic>())).toList();
  }

  Future<List<AiToolExecution>> aiToolHistory(int businessId, {String? status}) async {
    final query = status == null || status.isEmpty ? '' : '?status=$status';
    final res = await http.get(_u('${_biz(businessId)}/tool-executions/$query'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load the action history.');
    return (jsonDecode(res.body) as List).map((e) => AiToolExecution.fromJson((e as Map).cast<String, dynamic>())).toList();
  }

  /// approve: true to approve (it runs straight away), false to reject.
  Future<AiToolExecution> decideAiTool(int businessId, String executionId, {required bool approve, String note = ''}) async {
    final res = await http.post(_u('${_biz(businessId)}/tool-executions/$executionId/${approve ? 'approve' : 'reject'}/'),
        headers: await _headers(), body: jsonEncode({'note': note}));
    if (res.statusCode != 200) _throwFor(res, 'Could not record your decision.');
    return AiToolExecution.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── Specialised AI agents and business setup (Milestone 5) ──────────────
  // The app only shows and edits configuration; which agent answers a
  // customer is decided on the server (receptionist/agents/orchestrator.py).

  Map<String, dynamic> _json(http.Response res) => jsonDecode(res.body) as Map<String, dynamic>;

  Future<AgentTeam> agents(int businessId) async {
    final res = await http.get(_u('${_biz(businessId)}/agents/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load your AI team.');
    return AgentTeam.fromJson(_json(res));
  }

  Future<AgentTeam> updateAgent(int businessId, String agentId,
      {bool? enabled, String? instructions, List<String>? tools, Map<String, bool>? escalation}) async {
    final res = await http.patch(_u('${_biz(businessId)}/agents/$agentId/'),
        headers: await _headers(),
        body: jsonEncode({'enabled': ?enabled, 'instructions': ?instructions, 'tools': ?tools, 'escalation': ?escalation}));
    if (res.statusCode != 200) _throwFor(res, 'Could not save.');
    return AgentTeam.fromJson(_json(res));
  }

  Future<AgentPerformance> agentPerformance(int businessId, {int days = 30}) async {
    final res = await http.get(_u('${_biz(businessId)}/agents/performance/?days=$days'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load agent performance.');
    return AgentPerformance.fromJson(_json(res));
  }

  /// Phase 3 filters shared by the activity and observability endpoints.
  String _agentFilterQuery({String agent = '', String kind = '', int? location, int days = 7}) {
    final q = <String, String>{'days': '$days', if (agent.isNotEmpty) 'agent': agent, if (kind.isNotEmpty) 'kind': kind,
      if (location != null) 'location': '$location'};
    return Uri(queryParameters: q).query;
  }

  Future<AgentActivity> agentActivity(int businessId, {String agent = '', String kind = '', int? location,
      int days = 7}) async {
    final query = _agentFilterQuery(agent: agent, kind: kind, location: location, days: days);
    final res = await http.get(_u('${_biz(businessId)}/agents/activity/?$query'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load agent activity.');
    return AgentActivity.fromJson(_json(res));
  }

  /// Phase 3: owners and admins - outcomes, intents, why agents answered,
  /// tool outcomes, handovers and AI usage (estimated cost only).
  Future<AgentObservability> agentObservability(int businessId, {String agent = '', String kind = '', int? location,
      int days = 7}) async {
    final query = _agentFilterQuery(agent: agent, kind: kind, location: location, days: days);
    final res = await http.get(_u('${_biz(businessId)}/agents/observability/?$query'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load agent activity.');
    return AgentObservability.fromJson(_json(res));
  }

  /// Phase 3: may customer-facing agents use what a returning customer told
  /// the business before? 'PREFERENCES' or 'OFF'. Owners and admins only.
  Future<AgentTeam> setCustomerContext(int businessId, String value) async {
    final res = await http.put(_u('${_biz(businessId)}/agents/customer-context/'),
        headers: await _headers(), body: jsonEncode({'customer_context': value}));
    if (res.statusCode != 200) _throwFor(res, 'Could not save.');
    return AgentTeam.fromJson(_json(res));
  }

  Future<AgentAnswer> askAgent(int businessId, String agentId, String message,
      {List<Map<String, String>> history = const []}) async {
    final res = await http.post(_u('${_biz(businessId)}/agents/$agentId/ask/'),
        headers: await _headers(), body: jsonEncode({'message': message, 'history': history}));
    if (res.statusCode != 200) _throwFor(res, 'The assistant could not answer right now.');
    return AgentAnswer.fromJson(_json(res));
  }

  Future<BusinessSetup> businessSetup(int businessId) async {
    final res = await http.get(_u('${_biz(businessId)}/industry/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load your business setup.');
    return BusinessSetup.fromJson(_json(res));
  }

  /// Saves the industry and profile (and optionally hours/location). A 400
  /// with per-field errors is raised as [FieldErrors].
  Future<BusinessSetup> saveBusinessSetup(int businessId, Map<String, dynamic> body) async {
    final res = await http.put(_u('${_biz(businessId)}/industry/'), headers: await _headers(), body: jsonEncode(body));
    if (res.statusCode == 400) {
      final data = jsonDecode(res.body);
      if (data is Map && data['fields'] is Map) {
        throw FieldErrors('${data['error'] ?? 'Please check the highlighted fields.'}',
            (data['fields'] as Map).map((k, v) => MapEntry('$k', '$v')));
      }
    }
    if (res.statusCode != 200) _throwFor(res, 'Could not save.');
    return BusinessSetup.fromJson(_json(res));
  }

  // ── Shared doors for the web-parity screens (lib/services/parity_api.dart) ──
  /// A JSON request to any staff endpoint, with the same sign-in, error and
  /// 401 handling as every other call here.
  Future<Map<String, dynamic>> request(String method, String path, String fallback,
          {Object? body, Set<int> ok = const {200, 201, 204}}) =>
      _send(method, path, fallback, body: body, ok: ok);

  /// A JSON list endpoint (some staff endpoints return a bare list).
  Future<List<dynamic>> requestList(String path, String fallback) async {
    final res = await http.get(_u(path), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, fallback);
    final data = jsonDecode(res.body);
    return data is List ? data : (data is Map && data['results'] is List ? data['results'] as List : const []);
  }

  /// Multipart upload of one file (images, attachments) plus plain fields.
  Future<Map<String, dynamic>> upload(String path, String field, List<int> bytes, String fileName, String fallback,
      {Map<String, String> fields = const {}, Set<int> ok = const {200, 201}}) async {
    final token = await Session.instance.currentToken();
    final req = http.MultipartRequest('POST', _u(path));
    if (token != null) req.headers['Authorization'] = 'Token $token';
    req.fields.addAll(fields);
    req.files.add(http.MultipartFile.fromBytes(field, bytes, filename: fileName));
    final res = await http.Response.fromStream(await req.send());
    if (!ok.contains(res.statusCode)) _throwFor(res, fallback);
    return res.body.isEmpty ? const {} : _json(res);
  }

  /// Multipart POST with several files under one field (inbox attachments).
  Future<Map<String, dynamic>> uploadMany(String path, String field, List<(String, List<int>)> files, String fallback,
      {Map<String, String> fields = const {}, Set<int> ok = const {200, 201}}) async {
    final token = await Session.instance.currentToken();
    final req = http.MultipartRequest('POST', _u(path));
    if (token != null) req.headers['Authorization'] = 'Token $token';
    req.fields.addAll(fields);
    for (final f in files) {
      req.files.add(http.MultipartFile.fromBytes(field, f.$2, filename: f.$1));
    }
    final res = await http.Response.fromStream(await req.send());
    if (!ok.contains(res.statusCode)) _throwFor(res, fallback);
    return res.body.isEmpty ? const {} : _json(res);
  }

  String bizPath(int businessId) => _biz(businessId);

  /// Raw bytes of a signed-in resource (draft images that need the token).
  Future<List<int>> bytes(String path, String fallback) async {
    final res = await http.get(_u(path), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, fallback);
    return res.bodyBytes;
  }

  // ── Business platform (Milestone 6) ─────────────────────────────────────
  // Navigation, plan and access are decided by the server; the app renders them.

  Future<Map<String, dynamic>> _send(String method, String path, String fallback,
      {Object? body, Set<int> ok = const {200}}) async {
    final headers = await _headers();
    final uri = _u(path);
    final encoded = body == null ? null : jsonEncode(body);
    final res = switch (method) {
      'POST' => await http.post(uri, headers: headers, body: encoded),
      'PATCH' => await http.patch(uri, headers: headers, body: encoded),
      'PUT' => await http.put(uri, headers: headers, body: encoded),
      'DELETE' => await http.delete(uri, headers: headers),
      _ => await http.get(uri, headers: headers),
    };
    if (!ok.contains(res.statusCode)) {
      Object? data;
      try {
        data = jsonDecode(res.body);
      } catch (_) {}
      if (res.statusCode == 409 && data is Map && data['price_change_required'] == true) {
        throw PriceChangeRequired(data['location_count'] as int? ?? 0, '${data['tier_label'] ?? ''}', '${data['price_display'] ?? ''}');
      }
      if (res.statusCode == 400 && data is Map && data['fields'] is Map) {
        throw FieldErrors('${data['error'] ?? 'Please check the highlighted fields.'}',
            (data['fields'] as Map).map((k, v) => MapEntry('$k', '$v')));
      }
      _throwFor(res, fallback);
    }
    return res.body.isEmpty ? const {} : _json(res);
  }

  // ── Restaurant operations (Phase 6, docs/RESTAURANT_OPERATIONS.md) ──
  // One door to /restaurant/...: availability, allocation, prices, totals,
  // kitchen transitions, payment states and permissions are all decided by
  // Django; the screens only send the staff member's choices.
  Future<Map<String, dynamic>> restaurant(int businessId, String method, String path,
          {Object? body, Map<String, String>? query}) =>
      _send(
        method,
        '${_biz(businessId)}/restaurant/$path${query == null || query.isEmpty ? '' : '?${Uri(queryParameters: query).query}'}',
        'Something went wrong. Please try again.',
        body: body,
        ok: const {200, 201, 204},
      );

  // ── Unified inbox (LeadGenius 3.0 Phase 4) ──
  Future<InboxPage> inbox(int businessId,
          {String status = 'OPEN', String channel = '', String assignee = '', bool unread = false, String q = '', int offset = 0}) async =>
      InboxPage.fromJson(await _send('GET', '${_biz(businessId)}/inbox/${_qs({
        'status': status, 'channel': channel, 'assignee': assignee, 'unread': unread ? '1' : '', 'q': q,
        'offset': offset > 0 ? '$offset' : '',
      })}', 'Could not load the inbox.'));

  Future<InboxConversation> inboxConversation(int businessId, int conversationId) async =>
      InboxConversation.fromJson(await _send('GET', '${_biz(businessId)}/inbox/$conversationId/?mark_read=1', 'Could not load the conversation.'));

  Future<InboxConversation> updateInboxConversation(int businessId, int conversationId, Map<String, Object?> changes) async =>
      InboxConversation.fromJson(await _send('PATCH', '${_biz(businessId)}/inbox/$conversationId/', 'Could not save that change.', body: changes));

  Future<InboxConversation> takeOverConversation(int businessId, int conversationId) async =>
      InboxConversation.fromJson(await _send('POST', '${_biz(businessId)}/inbox/$conversationId/takeover/', 'Could not take over.', body: const {}));

  Future<InboxConversation> releaseConversation(int businessId, int conversationId) async =>
      InboxConversation.fromJson(await _send('POST', '${_biz(businessId)}/inbox/$conversationId/release/', 'Could not hand it back.', body: const {}));

  Future<void> inboxReply(int businessId, int conversationId, String message, {bool close = false}) =>
      _send('POST', '${_biz(businessId)}/inbox/$conversationId/reply/', 'Your reply was not sent.',
          body: {'message': message, 'resolve': close}, ok: {201});

  Future<void> inboxTemplateReply(int businessId, int conversationId, String name, List<String> parameters) =>
      _send('POST', '${_biz(businessId)}/inbox/$conversationId/reply/', 'The template was not sent.',
          body: {'template': {'name': name, 'parameters': parameters}}, ok: {201});

  Future<void> addConversationNote(int businessId, int conversationId, String text) =>
      _send('POST', '${_biz(businessId)}/inbox/$conversationId/notes/', 'Could not add the note.', body: {'text': text}, ok: {201});

  Future<void> retryMessage(int businessId, int messageId) =>
      _send('POST', '${_biz(businessId)}/inbox/messages/$messageId/retry/', 'Could not send it again.', body: const {});

  Future<List<Assignee>> inboxAssignees(int businessId) async {
    final res = await http.get(_u('${_biz(businessId)}/inbox/assignees/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load the team.');
    return (jsonDecode(res.body) as List).whereType<Map>().map((e) => Assignee.fromJson(e.cast<String, dynamic>())).toList();
  }

  Future<ChannelOverview> channelOverview(int businessId) async =>
      ChannelOverview.fromJson(await _send('GET', '${_biz(businessId)}/channels/', 'Could not load channels.'));

  Future<Workspace> workspace(int businessId) async =>
      Workspace.fromJson(await _send('GET', '${_biz(businessId)}/workspace/', 'Could not load your workspace.'));

  // ── Customers (LeadGenius 3.0 Phase 1) ──────────────────────────────────

  String _cu(int businessId, [String path = '']) => '${_biz(businessId)}/customers/$path';

  Future<CustomerPage> customers(int businessId, {String query = '', String status = 'ACTIVE', int page = 1}) async {
    final params = <String, String>{'status': status, 'page': '$page', 'page_size': '25', if (query.trim().isNotEmpty) 'q': query.trim()};
    final qs = params.entries.map((e) => '${e.key}=${Uri.encodeQueryComponent(e.value)}').join('&');
    return CustomerPage.fromJson(await _send('GET', '${_cu(businessId)}?$qs', 'Could not load customers.'));
  }

  Future<CustomerDetail> customer(int businessId, int id) async =>
      CustomerDetail.fromJson(await _send('GET', _cu(businessId, '$id/'), 'Could not open that customer.'));

  Future<List<CustomerTimelineItem>> customerTimeline(int businessId, int id) async {
    final data = await _send('GET', _cu(businessId, '$id/timeline/'), 'Could not load the history.');
    return (data['items'] as List? ?? const [])
        .whereType<Map>()
        .map((e) => CustomerTimelineItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
  }

  Future<CustomerDetail> createCustomer(int businessId, {String name = '', String email = '', String phone = ''}) async =>
      CustomerDetail.fromJson(await _send('POST', _cu(businessId), 'Could not add that customer.',
          body: {'name': name, 'email': email, 'phone': phone}, ok: {201}));

  Future<void> updateCustomer(int businessId, int id, Map<String, dynamic> fields) =>
      _send('PATCH', _cu(businessId, '$id/'), 'Could not save.', body: fields);

  Future<void> addCustomerNote(int businessId, int id, String text) =>
      _send('POST', _cu(businessId, '$id/notes/'), 'Could not add that note.', body: {'text': text}, ok: {201});

  Future<void> addCustomerContact(int businessId, int id, String kind, String value) =>
      _send('POST', _cu(businessId, '$id/contacts/'), 'Could not add that contact.',
          body: {'kind': kind, 'value': value}, ok: {200, 201});

  Future<void> verifyCustomerContact(int businessId, int id, int contactId, String method) =>
      _send('PATCH', _cu(businessId, '$id/contacts/$contactId/'), 'Could not verify that contact.',
          body: {'verified': true, 'method': method});

  Future<void> addCustomerMemory(int businessId, int id, String key, String fact, {String kind = 'STATED'}) =>
      _send('POST', _cu(businessId, '$id/memories/'), 'Could not add that.',
          body: {'key': key, 'fact': fact, 'kind': kind}, ok: {201});

  Future<void> setCustomerMemoryStatus(int businessId, int id, int memoryId, String status) =>
      _send('PATCH', _cu(businessId, '$id/memories/$memoryId/'), 'Could not update that.', body: {'status': status});

  Future<void> recordCustomerConsent(int businessId, int id,
          {required String purpose, required String status, String channel = 'ANY', String evidence = ''}) =>
      _send('POST', _cu(businessId, '$id/consents/'), 'Could not record consent.',
          body: {'purpose': purpose, 'status': status, 'channel': channel, 'evidence': evidence}, ok: {201});

  // ── Sales and follow-ups (LeadGenius 3.0 Phase 2, docs/CRM.md) ────────────

  String _qs(Map<String, String> params) {
    final kept = params.entries.where((e) => e.value.isNotEmpty);
    return kept.isEmpty ? '' : '?${kept.map((e) => '${e.key}=${Uri.encodeQueryComponent(e.value)}').join('&')}';
  }

  Future<CrmOverview> crmOverview(int businessId) async =>
      CrmOverview.fromJson(await _send('GET', '${_biz(businessId)}/crm/overview/', 'Could not load sales.'));

  Future<DealBoard> dealBoard(int businessId, int pipelineId, {String assigned = ''}) async =>
      DealBoard.fromJson(await _send('GET',
          '${_biz(businessId)}/deals/${_qs({'view': 'board', 'pipeline': '$pipelineId', 'assigned': assigned})}',
          'Could not load deals.'));

  Future<Deal> deal(int businessId, int dealId) async =>
      Deal.fromJson(await _send('GET', '${_biz(businessId)}/deals/$dealId/', 'Could not open that deal.'));

  Future<Deal> createDeal(int businessId, Map<String, dynamic> fields) async =>
      Deal.fromJson(await _send('POST', '${_biz(businessId)}/deals/', 'Could not create the deal.',
          body: fields, ok: {201}));

  /// [version] is the deal's version when it was opened: the server refuses
  /// the save if someone else changed the deal since (409, "stale").
  Future<Deal> updateDeal(int businessId, int dealId, int version, Map<String, dynamic> fields) async =>
      Deal.fromJson(await _send('PATCH', '${_biz(businessId)}/deals/$dealId/', 'Could not save the deal.',
          body: {...fields, 'version': version}));

  Future<void> moveDeal(int businessId, int dealId, int stageId, {required int fromStage}) =>
      _send('POST', '${_biz(businessId)}/deals/$dealId/move/', 'Could not move the deal.',
          body: {'stage': stageId, 'from_stage': fromStage});

  Future<void> winDeal(int businessId, int dealId, {String wonValue = '', String note = ''}) =>
      _send('POST', '${_biz(businessId)}/deals/$dealId/win/', 'Could not mark the deal won.',
          body: {if (wonValue.trim().isNotEmpty) 'won_value': wonValue.trim(), 'note': note});

  Future<void> loseDeal(int businessId, int dealId, {required int reasonId, String note = ''}) =>
      _send('POST', '${_biz(businessId)}/deals/$dealId/lose/', 'Could not mark the deal lost.',
          body: {'reason': reasonId, 'note': note});

  Future<void> reopenDeal(int businessId, int dealId) =>
      _send('POST', '${_biz(businessId)}/deals/$dealId/reopen/', 'Could not reopen the deal.', body: const {});

  Future<void> addDealNote(int businessId, int dealId, String text, {String kind = 'NOTE'}) =>
      _send('POST', '${_biz(businessId)}/deals/$dealId/notes/', 'Could not add that.',
          body: {'text': text, 'kind': kind}, ok: {201});

  Future<LeadConversion> convertLead(int businessId, int leadId) async {
    final data = await _send('POST', '${_biz(businessId)}/leads/$leadId/convert/',
        'Could not turn this lead into a deal.', body: const {}, ok: {201, 409});
    if (data['code'] == 'already_converted' && data['deal_id'] is int) {
      return LeadConversion(data['deal_id'] as int, alreadyConverted: true);
    }
    if (data['id'] is int) return LeadConversion(data['id'] as int);
    throw ApiException('${data['error'] ?? 'Could not turn this lead into a deal.'}');
  }

  Future<FollowUpPage> followUps(int businessId, {String view = 'overdue', String assigned = '', int page = 1}) async =>
      FollowUpPage.fromJson(await _send('GET',
          '${_biz(businessId)}/follow-ups/${_qs({'view': view, 'assigned': assigned, 'page': '$page', 'page_size': '25'})}',
          'Could not load follow-ups.'));

  Future<FollowUpItem> createFollowUp(int businessId,
          {required String title, required DateTime dueAt, int? dealId, String kind = 'TASK'}) async =>
      FollowUpItem.fromJson(await _send('POST', '${_biz(businessId)}/follow-ups/', 'Could not add the follow-up.',
          body: {'title': title, 'due_at': dueAt.toUtc().toIso8601String(), 'kind': kind, 'deal': ?dealId},
          ok: {201}));

  Future<void> completeFollowUp(int businessId, int followUpId,
      {String notes = '', String nextTitle = '', DateTime? nextDue}) =>
      _send('POST', '${_biz(businessId)}/follow-ups/$followUpId/complete/', 'Could not complete it.', body: {
        'notes': notes,
        if (nextDue != null) 'next': {'title': nextTitle, 'due_at': nextDue.toUtc().toIso8601String()},
      });

  Future<void> rescheduleFollowUp(int businessId, int followUpId, DateTime dueAt) =>
      _send('PATCH', '${_biz(businessId)}/follow-ups/$followUpId/', 'Could not reschedule it.',
          body: {'due_at': dueAt.toUtc().toIso8601String()});

  Future<void> cancelFollowUp(int businessId, int followUpId) =>
      _send('POST', '${_biz(businessId)}/follow-ups/$followUpId/cancel/', 'Could not cancel it.', body: const {});

  Future<CrmAlerts> crmAlerts(int businessId) async =>
      CrmAlerts.fromJson(await _send('GET', '${_biz(businessId)}/crm/alerts/', 'Could not load alerts.'));

  Future<void> markCrmAlertsRead(int businessId) =>
      _send('POST', '${_biz(businessId)}/crm/alerts/', 'Could not update alerts.', body: {'all': true});

  Future<SalesReport> salesReport(int businessId, {String start = '', String end = ''}) async =>
      SalesReport.fromJson(await _send('GET', '${_biz(businessId)}/reports/sales/${_qs({'start': start, 'end': end})}',
          'Could not calculate the report.'));

  Future<List<DashboardWidgetData>> dashboardWidgets(int businessId) async {
    final data = await _send('GET', '${_biz(businessId)}/dashboard/', 'Could not load your dashboard.');
    return [for (final w in (data['widgets'] as List? ?? const [])) DashboardWidgetData.fromJson((w as Map).cast<String, dynamic>())];
  }

  Future<BookingRequests> bookingRequests(int businessId, {String status = '', int? locationId}) async {
    final query = [if (status.isNotEmpty) 'status=$status', if (locationId != null) 'location=$locationId'].join('&');
    return BookingRequests.fromJson(await _send(
        'GET', '${_biz(businessId)}/requests/${query.isEmpty ? '' : '?$query'}', 'Could not load requests.'));
  }

  Future<BookingRequest> setRequestStatus(int businessId, int leadId, String status, {String note = ''}) async =>
      BookingRequest.fromJson(await _send('PATCH', '${_biz(businessId)}/requests/$leadId/', 'Could not update that request.',
          body: {'status': status, if (note.isNotEmpty) 'note': note}));

  Future<LocationList> locations(int businessId) async =>
      LocationList.fromJson(await _send('GET', '${_biz(businessId)}/locations/', 'Could not load locations.'));

  Future<LocationInfo> saveLocation(int businessId, Map<String, dynamic> fields, {int? id, bool confirmPrice = false}) async {
    final body = {...fields, if (confirmPrice) 'confirm_price_change': true};
    final data = id == null
        ? await _send('POST', '${_biz(businessId)}/locations/', 'Could not save that location.', body: body, ok: {201})
        : await _send('PATCH', '${_biz(businessId)}/locations/$id/', 'Could not save that location.', body: body);
    return LocationInfo.fromJson(data);
  }

  Future<DepartmentList> departments(int businessId) async =>
      DepartmentList.fromJson(await _send('GET', '${_biz(businessId)}/departments/', 'Could not load departments.'));

  Future<DepartmentInfo> createDepartment(int businessId, String name, {int? locationId}) async =>
      DepartmentInfo.fromJson(await _send('POST', '${_biz(businessId)}/departments/', 'Could not add that department.',
          body: {'name': name, 'location': locationId}, ok: {201}));

  Future<DepartmentInfo> addDepartmentMember(int businessId, int departmentId, int userId, {bool manager = false}) async =>
      DepartmentInfo.fromJson(await _send('POST', '${_biz(businessId)}/departments/$departmentId/members/',
          'Could not add that person.', body: {'user_id': userId, 'role': manager ? 'MANAGER' : 'MEMBER'}, ok: {200, 201}));

  Future<DepartmentInfo> removeDepartmentMember(int businessId, int departmentId, int userId) async =>
      DepartmentInfo.fromJson(await _send('DELETE', '${_biz(businessId)}/departments/$departmentId/members/$userId/',
          'Could not remove that person.'));

  Future<List<MemberAccessInfo>> memberAccess(int businessId) async {
    final data = await _send('GET', '${_biz(businessId)}/team/access/', 'Could not load team access.');
    return [for (final m in (data['members'] as List? ?? const [])) MemberAccessInfo.fromJson((m as Map).cast<String, dynamic>())];
  }

  Future<MemberAccessInfo> saveMemberAccess(int businessId, MemberAccessInfo m) async =>
      MemberAccessInfo.fromJson(await _send('PATCH', '${_biz(businessId)}/team/access/${m.membershipId}/',
          'Could not save access.', body: {
            'location_scope': m.locationScope, 'department_scope': m.departmentScope, 'location_ids': m.locationIds.toList(),
          }));

  Future<OnboardingState> onboarding(int businessId) async =>
      OnboardingState.fromJson(await _send('GET', '${_biz(businessId)}/onboarding/', 'Could not load your setup.'));

  Future<OnboardingState> saveOnboarding(int businessId, Map<String, dynamic> answers) async =>
      OnboardingState.fromJson(await _send('PUT', '${_biz(businessId)}/onboarding/', 'Could not save your answers.',
          body: answers));

  // ── Home: cross-business overview ───────────────────────────────────────

  Future<BusinessOverview> overview() async {
    final res = await http.get(
      _u('/api/receptionist/businesses/overview/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load your overview.');
    return BusinessOverview.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<QuickActions> quickActions() async {
    final res = await http.get(
      _u('/api/receptionist/businesses/quick-actions/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not load your action feed.');
    }
    return QuickActions.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── Install ──────────────────────────────────────────────────────────

  Future<String> installSnippet(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/install-snippet/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not load install snippet.');
    }
    return (jsonDecode(res.body) as Map<String, dynamic>)['snippet'] as String;
  }

  Future<InstallInfo> installInfo(int businessId, {String? platform}) async {
    final q = (platform ?? '').isEmpty ? '' : '?platform=${Uri.encodeQueryComponent(platform!)}';
    final res = await http.get(_u('/api/receptionist/businesses/$businessId/install-snippet/$q'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not load the chat code.');
    // Steps contain arrows (→); decode as UTF-8 whatever the headers say.
    return InstallInfo.fromJson(jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>);
  }

  Future<List<InstallInvite>> installInvites(int businessId) async {
    final r = await _send('GET', '/api/receptionist/businesses/$businessId/install-invites/', 'Could not load invites.');
    return [for (final i in (r['invites'] as List? ?? const [])) InstallInvite.fromJson((i as Map).cast<String, dynamic>())];
  }

  Future<InstallInvite> sendInstallInvite(int businessId,
      {required String email, String name = '', String platform = ''}) async {
    final r = await _send('POST', '/api/receptionist/businesses/$businessId/install-invites/',
        'Could not send that. Check the email address.',
        body: {'email': email, 'name': name, 'platform': platform}, ok: const {201});
    return InstallInvite.fromJson(r);
  }

  Future<void> cancelInstallInvite(int businessId, int inviteId) async {
    await _send('DELETE', '/api/receptionist/businesses/$businessId/install-invites/$inviteId/',
        'Could not cancel that link.', ok: const {204});
  }

  Future<WebsiteConnection> websiteConnection(int businessId) async {
    final res = await http.get(
      _u('/api/receptionist/businesses/$businessId/website-connection/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not load connection status.');
    }
    return WebsiteConnection.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// The one entry point for "Connect Website" - backend auto-detects the
  /// platform and returns what to do next (redirect/manual_install/
  /// manual_snippet). See NextAction's doc comment.
  Future<WebsiteConnection> connectWebsite(
    int businessId, {
    required String websiteUrl,
    String brandColor = '#06b6d4',
  }) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/connect-website/'),
      headers: await _headers(),
      body: jsonEncode({'website_url': websiteUrl, 'brand_color': brandColor}),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      // Falls through to this fallback only when the server's response
      // body isn't the usual {error:...}/{detail:...} JSON shape (e.g. an
      // unhandled server error renders an HTML page instead) - include the
      // status so the user sees *something* diagnostic rather than a bare
      // "could not connect" with no reason.
      _throwFor(res, 'Could not connect this website (server returned HTTP ${res.statusCode}).');
    }
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    // connect-website's own response is the thin
    // {connection_id, status, next_action} shape, not the fuller
    // connection_data() one GET website-connection/ returns - build
    // directly from it rather than re-fetching. Re-fetching loses
    // next_action entirely for platforms where start_connection()
    // deliberately creates no WebsiteConnection row yet (WordPress's
    // manual_install and the unknown-platform manual_snippet case both
    // return next_action without a connection - see installations/
    // service.py's start_connection docstring), since connection_data()
    // with connection=None always returns next_action: null.
    return WebsiteConnection(
      state: data['status'] as String? ?? 'NOT_CONNECTED',
      status: data['status'] as String? ?? 'NOT_CONNECTED',
      siteUrl: websiteUrl,
      brandColor: brandColor,
      nextAction: data['next_action'] != null
          ? NextAction.fromJson(data['next_action'] as Map<String, dynamic>)
          : null,
    );
  }

  Future<String> wordpressConnectStart(int businessId, {String? siteUrl}) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/wordpress-connect-start/'),
      headers: await _headers(),
      body: jsonEncode({'site_url': ?siteUrl}),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      _throwFor(res, 'Could not start WordPress setup.');
    }
    return (jsonDecode(res.body) as Map<String, dynamic>)['bootstrap'] as String;
  }

  Future<String> webflowConnectStart(int businessId, {String? siteUrl}) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/webflow-connect-start/'),
      headers: await _headers(),
      body: jsonEncode({'site_url': ?siteUrl}),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      _throwFor(res, 'Could not start Webflow authorization.');
    }
    return (jsonDecode(res.body) as Map<String, dynamic>)['authorize_url']
        as String;
  }

  Future<WebsiteConnection> verifyWebsite(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/verify-website/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not verify the installation yet.');
    }
    return WebsiteConnection.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<WebsiteConnection> activateWebsite(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/activate-website/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not activate this receptionist.');
    }
    return WebsiteConnection.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<WebsiteConnection> updateWebsiteAppearance(
    int businessId,
    String brandColor,
  ) async {
    final res = await http.patch(
      _u('/api/receptionist/businesses/$businessId/website-appearance/'),
      headers: await _headers(),
      body: jsonEncode({'brand_color': brandColor}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not save that color.');
    return WebsiteConnection.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<WebsiteConnection> disconnectWebsite(int businessId) async {
    final res = await http.post(
      _u('/api/receptionist/businesses/$businessId/disconnect-website/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not disconnect this website.');
    }
    return WebsiteConnection.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  // ── Account settings ─────────────────────────────────────────────────

  Future<void> changePassword(String oldPassword, String newPassword) async {
    final res = await http.post(
      _u('/api/auth/change-password/'),
      headers: await _headers(),
      body: jsonEncode({
        'old_password': oldPassword,
        'new_password': newPassword,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not change password.');
  }

  Future<List<UserSession>> listSessions() async {
    final res = await http.get(
      _u('/api/auth/sessions/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load sessions.');
    return (jsonDecode(res.body) as List)
        .map((e) => UserSession.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> revokeSession(String sessionKey) async {
    final res = await http.post(
      _u('/api/auth/sessions/revoke/'),
      headers: await _headers(),
      body: jsonEncode({'session_key': sessionKey}),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not revoke session.');
  }

  Future<List<TeamMember>> listTeam(int tenantId) async {
    final res = await http.get(
      _u('/api/auth/tenants/$tenantId/team/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load team.');
    return (jsonDecode(res.body) as List)
        .map((e) => TeamMember.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Mirrors receptionist.html's inviteTeammate(): the backend only
  /// returns a bare token, so the shareable link is built the same way the
  /// web dashboard builds one - its own URL with `?invite=<token>` appended,
  /// since opening that page (any device, any browser) is what starts the
  /// accept flow (acceptTeamInvite() there reads the same query param).
  Future<String> inviteTeammate(int tenantId, String email) async {
    final res = await http.post(
      _u('/api/auth/tenants/$tenantId/team/invite/'),
      headers: await _headers(),
      body: jsonEncode({'email': email}),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      _throwFor(res, 'Could not send invite.');
    }
    final token =
        (jsonDecode(res.body) as Map<String, dynamic>)['token'] as String;
    return '${ApiClient.baseUrl}/receptionist.html?invite=$token';
  }

  Future<BillingStatus> billingStatus() async {
    final res = await http.get(
      _u('/api/auth/billing/status/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load billing status.');
    return BillingStatus.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<BillingQuote> billingQuote(int locationCount, {String? plan, String interval = 'month'}) async {
    final query = {
      'location_count': '$locationCount',
      'interval': interval,
      'plan': ?plan,
    };
    final res = await http.get(
      _u('/api/auth/billing/quote/').replace(queryParameters: query),
      headers: await _headers(),
    );
    if (res.statusCode == 400) {
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      if (data['contact_sales_required'] == true) {
        return BillingQuote(
          tierId: 'enterprise',
          tierLabel: 'Enterprise',
          locationCount: locationCount,
          priceCents: 0,
          priceDisplay: 'Contact sales',
          contactSalesRequired: true,
        );
      }
      throw BillingChoiceException('${data['error'] ?? data['detail'] ?? 'Could not quote a price.'}',
          suggestedPlan: data['upgrade_plan'] as String?);
    }
    if (res.statusCode != 200) _throwFor(res, 'Could not quote a price.');
    return BillingQuote.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// Returns the Stripe Checkout URL to open in the system browser. The
  /// backend re-quotes the price itself from (plan, locations, interval);
  /// it never trusts a client-sent amount.
  Future<String> createCheckout(
    String planId, {
    required int locationCount,
    required bool termsAccepted,
    String interval = 'month',
  }) async {
    final res = await http.post(
      _u('/api/auth/create-checkout/'),
      headers: await _headers(),
      body: jsonEncode({
        'plan': planId,
        'location_count': locationCount,
        'interval': interval,
        'terms_accepted': termsAccepted,
      }),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not start checkout.');
    return (jsonDecode(res.body) as Map<String, dynamic>)['url'] as String;
  }

  /// Upgrade, downgrade or switch monthly/yearly on the current
  /// subscription. Unconfirmed: returns the server's quote for the change
  /// (nothing charged). Confirmed: applies it and returns the new quote.
  Future<BillingQuote> changePlan(String planId, {required String interval, bool confirmed = false}) async {
    final res = await http.post(
      _u('/api/auth/subscription/change/'),
      headers: await _headers(),
      body: jsonEncode({'plan': planId, 'interval': interval, 'confirmed': confirmed}),
    );
    final data = res.body.isEmpty ? <String, dynamic>{} : jsonDecode(res.body) as Map<String, dynamic>;
    if ((res.statusCode == 409 && data['confirm_required'] == true) || res.statusCode == 200) {
      return BillingQuote.fromJson(data);
    }
    if (res.statusCode == 400) {
      throw BillingChoiceException('${data['error'] ?? data['detail'] ?? 'Could not change your plan.'}',
          suggestedPlan: data['upgrade_plan'] as String?);
    }
    _throwFor(res, 'Could not change your plan.');
  }

  /// Stripe's page for the card, invoices and receipts (owner only).
  Future<String> billingPortalUrl() async {
    final res = await http.post(_u('/api/auth/billing/portal/'), headers: await _headers());
    if (res.statusCode != 200) _throwFor(res, 'Could not open your payment details.');
    return (jsonDecode(res.body) as Map<String, dynamic>)['url'] as String;
  }

  Future<void> cancelSubscription() async {
    final res = await http.post(
      _u('/api/auth/subscription/cancel/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not cancel subscription.');
  }

  Future<void> resumeSubscription() async {
    final res = await http.post(
      _u('/api/auth/subscription/resume/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not resume subscription.');
  }

  // ── Two-factor authentication ────────────────────────────────────────

  Future<bool> twoFactorStatus() async {
    final res = await http.get(
      _u('/api/auth/2fa/status/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not load 2FA status.');
    return (jsonDecode(res.body) as Map<String, dynamic>)['enabled'] as bool? ??
        false;
  }

  /// Returns the raw TOTP secret and its otpauth:// provisioning URI - the
  /// caller renders the URI as a QR code and shows the secret as a manual
  /// fallback, same as receptionist.html's Settings > Security.
  Future<(String secret, String uri)> setupTwoFactor() async {
    final res = await http.post(
      _u('/api/auth/2fa/setup/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not start 2FA setup.');
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    return (data['secret'] as String, data['uri'] as String);
  }

  Future<void> verifyTwoFactor(String code) async {
    final res = await http.post(
      _u('/api/auth/2fa/verify/'),
      headers: await _headers(),
      body: jsonEncode({'token': code}),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'That code is incorrect. Try again.');
    }
  }

  Future<void> disableTwoFactor() async {
    final res = await http.post(
      _u('/api/auth/2fa/disable/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) _throwFor(res, 'Could not disable 2FA.');
  }

  // ── Email verification ───────────────────────────────────────────────

  Future<(String email, bool verified)> emailVerificationStatus() async {
    final res = await http.get(
      _u('/api/auth/email/status/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not load verification status.');
    }
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    return (data['email'] as String? ?? '', data['verified'] as bool? ?? false);
  }

  Future<void> resendVerificationEmail() async {
    final res = await http.post(
      _u('/api/auth/email/resend-verification/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not resend the verification email.');
    }
  }

  // ── Account deletion ─────────────────────────────────────────────────

  Future<void> requestAccountDeletion() async {
    final res = await http.post(
      _u('/api/auth/account/delete/request/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200 && res.statusCode != 201) {
      _throwFor(res, 'Could not start account deletion.');
    }
  }

  Future<void> confirmAccountDeletion() async {
    final res = await http.post(
      _u('/api/auth/account/delete/confirm/'),
      headers: await _headers(),
    );
    if (res.statusCode != 200) {
      _throwFor(res, 'Could not delete your account.');
    }
  }
}


// ── Milestone 5 models ────────────────────────────────────────────────────

List<Map<String, dynamic>> _maps(Object? list) =>
    ((list as List?) ?? const []).map((e) => (e as Map).cast<String, dynamic>()).toList();

DateTime? _date(Object? v) => v is String ? DateTime.tryParse(v) : null;

class FieldErrors extends ApiException {
  final Map<String, String> fields;
  FieldErrors(super.message, this.fields);
}

class AgentToolGrant {
  final String id;
  final String name;
  final String risk;
  final bool needsApproval;
  final bool granted;
  AgentToolGrant({required this.id, required this.name, required this.risk, required this.needsApproval, required this.granted});
  factory AgentToolGrant.fromJson(Map<String, dynamic> j) => AgentToolGrant(
        id: j['id'] as String,
        name: j['name'] as String? ?? j['id'] as String,
        risk: j['risk'] as String? ?? 'LOW',
        needsApproval: j['needs_approval'] as bool? ?? false,
        granted: j['granted'] as bool? ?? false,
      );
}

class AgentEscalationRule {
  final String id;
  final String label;
  final String description;
  final bool enabled;
  final bool locked;
  AgentEscalationRule({required this.id, required this.label, required this.description, required this.enabled, required this.locked});
  factory AgentEscalationRule.fromJson(Map<String, dynamic> j) => AgentEscalationRule(
        id: j['id'] as String,
        label: j['label'] as String? ?? j['id'] as String,
        description: j['description'] as String? ?? '',
        enabled: j['enabled'] as bool? ?? false,
        locked: j['locked'] as bool? ?? false,
      );
}

class AiAgent {
  final String id;
  final String name;
  final String description;
  final String audience; // CUSTOMER | STAFF
  final List<String> objectives;
  final String industryGuidance;
  final bool enabled;
  final bool canDisable;
  final bool recommended;
  final String instructions;
  final int maxInstructions;
  final List<AgentToolGrant> tools;
  final List<AgentEscalationRule> escalation;
  AiAgent({
    required this.id, required this.name, required this.description, required this.audience,
    required this.objectives, required this.industryGuidance, required this.enabled, required this.canDisable,
    required this.recommended, required this.instructions, required this.maxInstructions, required this.tools,
    required this.escalation,
  });
  bool get forCustomers => audience == 'CUSTOMER';
  factory AiAgent.fromJson(Map<String, dynamic> j) => AiAgent(
        id: j['id'] as String,
        name: j['name'] as String? ?? j['id'] as String,
        description: j['description'] as String? ?? '',
        audience: j['audience'] as String? ?? 'CUSTOMER',
        objectives: ((j['objectives'] as List?) ?? const []).map((e) => '$e').toList(),
        industryGuidance: j['industry_guidance'] as String? ?? '',
        enabled: j['enabled'] as bool? ?? false,
        canDisable: j['can_disable'] as bool? ?? true,
        recommended: j['recommended'] as bool? ?? false,
        instructions: j['instructions'] as String? ?? '',
        maxInstructions: (j['max_instructions'] as num?)?.toInt() ?? 1500,
        tools: _maps(j['tools']).map(AgentToolGrant.fromJson).toList(),
        escalation: _maps(j['escalation']).map(AgentEscalationRule.fromJson).toList(),
      );
}

class AgentTeam {
  final String industry;
  final bool canManage;
  final bool actionsEnabled;
  final List<AiAgent> agents;
  final String customerContext; // PREFERENCES | OFF (Phase 3)
  AgentTeam({required this.industry, required this.canManage, required this.actionsEnabled, required this.agents,
      this.customerContext = 'PREFERENCES'});
  List<AiAgent> get staffAgents => agents.where((a) => !a.forCustomers && a.enabled).toList();
  String nameOf(String id) =>
      id == 'human' ? 'Your team' : agents.where((a) => a.id == id).map((a) => a.name).firstOrNull ?? (id.isEmpty ? 'AI Receptionist' : id);
  factory AgentTeam.fromJson(Map<String, dynamic> j) => AgentTeam(
        industry: j['industry'] as String? ?? 'general',
        canManage: j['can_manage'] as bool? ?? false,
        actionsEnabled: j['actions_enabled'] as bool? ?? false,
        agents: _maps(j['agents']).map(AiAgent.fromJson).toList(),
        customerContext: j['customer_context'] as String? ?? 'PREFERENCES',
      );
}

class AgentPerformanceRow {
  final String agent;
  final bool forCustomers;
  final int conversations;
  final int answered;
  final int resolved;
  final int escalations;
  final int leadsCaptured;
  final int actionsCompleted;
  final int actionsAwaiting;
  final int? aiRequests; // null when the API does not share AI usage (members)
  AgentPerformanceRow({
    required this.agent, required this.forCustomers, required this.conversations, required this.answered,
    required this.resolved, required this.escalations, required this.leadsCaptured, required this.actionsCompleted,
    required this.actionsAwaiting, this.aiRequests,
  });
  factory AgentPerformanceRow.fromJson(Map<String, dynamic> j) {
    int n(Object? v) => (v as num?)?.toInt() ?? 0;
    final tools = (j['tool_executions'] as Map?)?.cast<String, dynamic>() ?? const {};
    final usage = (j['ai_usage'] as Map?)?.cast<String, dynamic>();
    return AgentPerformanceRow(
      agent: j['agent'] as String,
      forCustomers: j['audience'] == 'CUSTOMER',
      conversations: n(j['conversations']),
      answered: n(j['answered']),
      resolved: n(j['resolved']),
      escalations: n(j['escalations']),
      leadsCaptured: n(j['leads_captured']),
      actionsCompleted: n(tools['completed']),
      actionsAwaiting: n(tools['awaiting_approval']),
      aiRequests: usage == null ? null : n(usage['requests']),
    );
  }
}

class AgentPerformance {
  final int days;
  final Map<String, AgentPerformanceRow> byAgent;
  final Map<String, String> definitions;
  AgentPerformance({required this.days, required this.byAgent, required this.definitions});
  factory AgentPerformance.fromJson(Map<String, dynamic> j) => AgentPerformance(
        days: (j['days'] as num?)?.toInt() ?? 30,
        byAgent: {for (final r in _maps(j['agents']).map(AgentPerformanceRow.fromJson)) r.agent: r},
        definitions: ((j['definitions'] as Map?) ?? const {}).map((k, v) => MapEntry('$k', '$v')),
      );
}

class AgentHandoverEvent {
  final String fromAgent;
  final String toAgent;
  final String reason;
  final int? conversationId;
  final DateTime? createdAt;
  AgentHandoverEvent({required this.fromAgent, required this.toAgent, required this.reason, this.conversationId, this.createdAt});
}

class AgentActionEvent {
  final String agent;
  final String toolName;
  final String status;
  final DateTime? createdAt;
  AgentActionEvent({required this.agent, required this.toolName, required this.status, this.createdAt});
}

/// One recorded agent turn (Phase 3): decisions and outcomes, never the
/// messages or the AI's reasoning.
class AgentTurn {
  final int id;
  final String kind; // CUSTOMER | STAFF
  final String agent;
  final String agentName;
  final int? conversationId;
  final String askedBy;
  final String location;
  final String intent;
  final double? intentConfidence;
  final String selection;
  final String outcome;
  final List<({String tool, String status, bool byRules})> tools;
  final bool customerContextUsed;
  final List<String> flags;
  final int durationMs;
  final DateTime? createdAt;
  AgentTurn({required this.id, required this.kind, required this.agent, required this.agentName, this.conversationId,
      required this.askedBy, required this.location, required this.intent, this.intentConfidence,
      required this.selection, required this.outcome, required this.tools, required this.customerContextUsed,
      required this.flags, required this.durationMs, this.createdAt});
  factory AgentTurn.fromJson(Map<String, dynamic> j) => AgentTurn(
        id: (j['id'] as num).toInt(),
        kind: j['kind'] as String? ?? 'CUSTOMER',
        agent: j['agent'] as String? ?? '',
        agentName: j['agent_name'] as String? ?? '',
        conversationId: (j['conversation_id'] as num?)?.toInt(),
        askedBy: j['asked_by'] as String? ?? '',
        location: j['location'] as String? ?? '',
        intent: j['intent'] as String? ?? '',
        intentConfidence: (j['intent_confidence'] as num?)?.toDouble(),
        selection: j['selection'] as String? ?? '',
        outcome: j['outcome'] as String? ?? '',
        tools: _maps(j['tools'])
            .map((t) => (tool: t['tool'] as String? ?? '', status: t['status'] as String? ?? '', byRules: t['by'] == 'rules'))
            .toList(),
        customerContextUsed: j['customer_context_used'] as bool? ?? false,
        flags: ((j['flags'] as List?) ?? const []).map((f) => '$f').toList(),
        durationMs: (j['duration_ms'] as num?)?.toInt() ?? 0,
        createdAt: _date(j['created_at']),
      );
}

class AgentActivity {
  final List<AgentHandoverEvent> handovers;
  final List<AgentActionEvent> actions;
  final List<AgentTurn> turns;
  AgentActivity({required this.handovers, required this.actions, this.turns = const []});
  bool get isEmpty => handovers.isEmpty && actions.isEmpty && turns.isEmpty;
  factory AgentActivity.fromJson(Map<String, dynamic> j) => AgentActivity(
        turns: _maps(j['turns']).map(AgentTurn.fromJson).toList(),
        handovers: _maps(j['handovers'])
            .map((h) => AgentHandoverEvent(
                  fromAgent: h['from_agent'] as String? ?? '',
                  toAgent: h['to_agent'] as String? ?? '',
                  reason: h['reason'] as String? ?? '',
                  conversationId: (h['conversation_id'] as num?)?.toInt(),
                  createdAt: _date(h['created_at']),
                ))
            .toList(),
        actions: _maps(j['actions'])
            .map((a) => AgentActionEvent(
                  agent: a['agent'] as String? ?? '',
                  toolName: a['tool_name'] as String? ?? a['tool'] as String? ?? '',
                  status: a['status'] as String? ?? '',
                  createdAt: _date(a['created_at']),
                ))
            .toList(),
      );
}

/// Why a conversation moved between agents, in an owner's words.
String agentHandoverReason(String reason) => switch (reason) {
  'purchase_intent' => 'customer ready to buy',
  'problem_reported' => 'customer reported a problem',
  'escalation_rule' => 'your hand-over rule',
  'customer_requested' => 'customer asked for a person',
  'no_matching_knowledge' || 'insufficient_knowledge' => 'no verified answer',
  'contact_info_received' => 'customer left contact details',
  'handoff' => 'needed a person',
  'answered' => 'answered',
  'human_requested' => 'customer asked for a person',
  'ai_handoff' => 'agent handed over',
  'request_refused' => 'request refused',
  'smalltalk' => 'small talk',
  'api_error' || 'unavailable' => 'AI unavailable',
  'knowledge_error' => 'knowledge unavailable',
  _ when reason.startsWith('escalation:') => _escalationLabel(reason.substring(11)),
  _ => reason.replaceAll('_', ' '),
};

/// Phase 3 observability summary. Cost is only ever an estimate from the
/// price list; `verifiedCharges` is always unavailable (provider bills are
/// not connected), and calls with no known price are counted, not guessed.
class AgentUsageSummary {
  final int requests;
  final int failedAttempts;
  final int totalTokens;
  final List<({String currency, String amount})> estimatedCost;
  final int unpricedCalls;
  final String note;
  AgentUsageSummary({required this.requests, required this.failedAttempts, required this.totalTokens,
      required this.estimatedCost, required this.unpricedCalls, required this.note});
  factory AgentUsageSummary.fromJson(Map<String, dynamic> j) => AgentUsageSummary(
        requests: (j['requests'] as num?)?.toInt() ?? 0,
        failedAttempts: (j['failed_attempts'] as num?)?.toInt() ?? 0,
        totalTokens: (j['total_tokens'] as num?)?.toInt() ?? 0,
        estimatedCost: _maps(j['estimated_cost'])
            .map((c) => (currency: c['currency'] as String? ?? '', amount: '${c['amount'] ?? ''}'))
            .toList(),
        unpricedCalls: ((j['unpriced_calls'] as num?)?.toInt() ?? 0) + ((j['calls_without_usage_data'] as num?)?.toInt() ?? 0),
        note: j['note'] as String? ?? '',
      );
}

class AgentObservability {
  final String periodLabel;
  final int turns;
  final List<({String agent, String name, int turns, int? avgMs})> agents;
  final List<({String key, int count})> intents;
  final List<({String key, int count})> reasons;
  final List<({String key, int count})> flags;
  final List<({String fromAgent, String toAgent, String reason, int count})> handovers;
  final int customerContextTurns;
  final AgentUsageSummary? usage;
  final List<String> limitations;
  AgentObservability({required this.periodLabel, required this.turns, required this.agents, required this.intents,
      required this.reasons, required this.flags, required this.handovers, required this.customerContextTurns,
      this.usage, required this.limitations});
  factory AgentObservability.fromJson(Map<String, dynamic> j) {
    List<({String key, int count})> counts(Object? v, String key) =>
        _maps(v).map((m) => (key: '${m[key] ?? ''}', count: (m['count'] as num?)?.toInt() ?? 0)).toList();
    return AgentObservability(
      periodLabel: ((j['period'] as Map?)?['label'] as String?) ?? '',
      turns: (j['turns'] as num?)?.toInt() ?? 0,
      agents: _maps(j['agents'])
          .map((a) => (agent: a['agent'] as String? ?? '', name: a['name'] as String? ?? '',
              turns: (a['turns'] as num?)?.toInt() ?? 0, avgMs: (a['avg_duration_ms'] as num?)?.toInt()))
          .toList(),
      intents: counts(j['intents'], 'intent'),
      reasons: counts(j['selection_reasons'], 'reason'),
      flags: counts(j['flags'], 'flag'),
      handovers: _maps(j['handovers'])
          .map((h) => (fromAgent: h['from_agent'] as String? ?? '', toAgent: h['to_agent'] as String? ?? '',
              reason: h['reason'] as String? ?? '', count: (h['count'] as num?)?.toInt() ?? 0))
          .toList(),
      customerContextTurns: (j['customer_context_turns'] as num?)?.toInt() ?? 0,
      usage: j['usage'] is Map ? AgentUsageSummary.fromJson((j['usage'] as Map).cast<String, dynamic>()) : null,
      limitations: ((j['limitations'] as List?) ?? const []).map((l) => '$l').toList(),
    );
  }
}

/// What the customer wanted, in an owner's words (agents/intents.py labels).
String agentIntentLabel(String label) => switch (label) {
  'human_request' => 'asked for a person',
  'complaint' => 'complaint',
  'support_request' => 'needs help',
  'cancellation' => 'cancellation',
  'reservation_change' => 'change a booking',
  'quote_request' => 'wants a quote',
  'purchase_intent' => 'wants to buy',
  'reservation_request' => 'wants to book',
  'follow_up_request' => 'asked to be contacted',
  'service_request' => 'needs a service',
  'comparison' => 'comparing options',
  'pricing_question' => 'asked about prices',
  'product_question' => 'asked about products',
  'contact_details' => 'left contact details',
  'information' => 'question',
  'affirmation' => 'said yes',
  'negation' => 'said no',
  'greeting' => 'greeting',
  'thanks' => 'thanks',
  _ => label.replaceAll('_', ' '),
};

String _escalationLabel(String code) => switch (code) {
  'safety' => 'safety concern',
  'financial' => 'money dispute',
  'repeated_dissatisfaction' => 'repeated complaint',
  'unresolved' => 'not resolved',
  'complaint' => 'your complaints rule',
  _ => code.replaceAll('_', ' '),
};

/// Why an agent answered a turn (orchestrator Selection.reason).
String agentSelectionLabel(String reason) {
  if (reason == 'asked') return 'asked directly';
  if (reason == 'kept') return 'stayed with the same agent';
  if (reason == 'low_confidence') return 'unsure, so no change';
  if (reason == 'agent_disabled') return 'better agent is off';
  if (reason == 'blocked:limit') return 'handover limit reached';
  if (reason == 'blocked:no_reversal') return 'no hand-back';
  if (reason.startsWith('handover:')) return 'handed over: ${agentHandoverReason(reason.substring(9))}';
  if (reason.startsWith('to_human:')) return 'to your team: ${_escalationLabel(reason.substring(9))}';
  return reason.replaceAll('_', ' ');
}

String agentFlagLabel(String flag) {
  if (flag == 'recorded_by_rules') return 'details recorded by rules';
  if (flag == 'unverified_numbers') return 'number not found in records';
  if (flag.startsWith('handover_blocked:')) return 'handover blocked';
  return flag.replaceAll('_', ' ');
}

class AgentFact {
  final String tool;
  final String status;
  final String summary;
  final String scope; // whose view the figures cover (Phase 3 meta)
  AgentFact({required this.tool, required this.status, required this.summary, this.scope = ''});
}

class AgentAnswer {
  final String reply;
  final List<AgentFact> facts;
  final int waitingForApproval;
  final List<String> unverifiedNumbers; // numbers in the reply found in none of the records used
  AgentAnswer({required this.reply, required this.facts, required this.waitingForApproval,
      this.unverifiedNumbers = const []});
  factory AgentAnswer.fromJson(Map<String, dynamic> j) => AgentAnswer(
        reply: j['reply'] as String? ?? '',
        facts: _maps(j['facts'])
            .map((f) => AgentFact(tool: f['tool'] as String? ?? '', status: f['status'] as String? ?? '',
                summary: f['summary'] as String? ?? '', scope: ((f['meta'] as Map?)?['scope'] as String?) ?? ''))
            .toList(),
        waitingForApproval: (j['actions_waiting_for_approval'] as num?)?.toInt() ?? 0,
        unverifiedNumbers: ((j['unverified_numbers'] as List?) ?? const []).map((n) => '$n').toList(),
      );
}

/// Answers are shown as plain text: drop markdown emphasis the model may add.
String agentPlainText(String text) => text
    .replaceAllMapped(RegExp(r'\*\*(.+?)\*\*'), (m) => m[1]!)
    .replaceAllMapped(RegExp(r'__(.+?)__'), (m) => m[1]!)
    .replaceAll(RegExp(r'^#{1,6}\s+', multiLine: true), '');

class ProfileFieldSpec {
  final String id;
  final String label;
  final String type; // text longtext bool choice multichoice int email phone timezone
  final String help;
  final List<(String, String)> choices;
  final int? min;
  final int? max;
  final int? maxLength;
  ProfileFieldSpec({required this.id, required this.label, required this.type, required this.help,
      required this.choices, this.min, this.max, this.maxLength});
  factory ProfileFieldSpec.fromJson(Map<String, dynamic> j) => ProfileFieldSpec(
        id: j['id'] as String,
        label: j['label'] as String? ?? j['id'] as String,
        type: j['type'] as String? ?? 'text',
        help: j['help'] as String? ?? '',
        choices: _maps(j['choices']).map((c) => ('${c['value']}', '${c['label']}')).toList(),
        min: (j['min'] as num?)?.toInt(),
        max: (j['max'] as num?)?.toInt(),
        maxLength: (j['max_length'] as num?)?.toInt(),
      );
}

class KnowledgeCategoryStatus {
  final String id;
  final String label;
  final String kind;
  final String suggestedTitle;
  final String help;
  final bool essential;
  final int saved;
  final bool done;
  KnowledgeCategoryStatus({required this.id, required this.label, required this.kind, required this.suggestedTitle,
      required this.help, required this.essential, required this.saved, required this.done});
  factory KnowledgeCategoryStatus.fromJson(Map<String, dynamic> j) => KnowledgeCategoryStatus(
        id: j['id'] as String,
        label: j['label'] as String? ?? '',
        kind: j['kind'] as String? ?? 'FAQ',
        suggestedTitle: j['suggested_title'] as String? ?? '',
        help: j['help'] as String? ?? '',
        essential: j['essential'] as bool? ?? false,
        saved: (j['entries_of_kind'] as num?)?.toInt() ?? 0,
        done: j['done'] as bool? ?? false,
      );
}

class ModuleStatus {
  final String id;
  final String name;
  final String description;
  final String status; // available | partial | request_only | planned
  final String note;
  ModuleStatus({required this.id, required this.name, required this.description, required this.status, required this.note});
  String get statusLabel => switch (status) {
    'available' => 'Ready',
    'partial' => 'Partly ready',
    'request_only' => 'Requests only',
    'planned' => 'Coming later',
    _ => status,
  };
}

class SetupStep {
  final String id;
  final String label;
  final bool done;
  SetupStep({required this.id, required this.label, required this.done});
}

class BusinessSetup {
  final String industry;
  final bool canManage;
  final List<(String, String, String)> templates; // id, name, description
  final List<String> plannedIndustries;
  final String templateName;
  final List<ProfileFieldSpec> profileFields;
  final List<KnowledgeCategoryStatus> categories;
  final List<ModuleStatus> modules;
  final Map<String, dynamic> profile;
  final Map<String, dynamic>? hours; // day -> [{open, close}]
  final Map<String, dynamic>? location;
  final List<SetupStep> steps;
  final String indexing; // '' | queued | not_queued | unchanged (after a save)
  BusinessSetup({
    required this.industry, required this.canManage, required this.templates, required this.plannedIndustries,
    required this.templateName, required this.profileFields, required this.categories, required this.modules,
    required this.profile, required this.hours, required this.location, required this.steps, required this.indexing,
  });
  int get stepsDone => steps.where((s) => s.done).length;
  String get description => templates.where((t) => t.$1 == industry).map((t) => t.$3).firstOrNull ?? '';
  factory BusinessSetup.fromJson(Map<String, dynamic> j) {
    final template = (j['template'] as Map?)?.cast<String, dynamic>() ?? const {};
    final setup = (j['setup'] as Map?)?.cast<String, dynamic>() ?? const {};
    return BusinessSetup(
      industry: j['industry'] as String? ?? 'general',
      canManage: j['can_manage'] as bool? ?? false,
      templates: _maps(j['templates']).map((t) => ('${t['id']}', '${t['name']}', '${t['description'] ?? ''}')).toList(),
      plannedIndustries: _maps(j['planned_industries']).map((t) => '${t['name']}').toList(),
      templateName: template['name'] as String? ?? '',
      profileFields: _maps(template['profile_fields']).map(ProfileFieldSpec.fromJson).toList(),
      categories: _maps(template['knowledge_categories']).map(KnowledgeCategoryStatus.fromJson).toList(),
      modules: _maps(template['modules'])
          .map((m) => ModuleStatus(id: '${m['id']}', name: '${m['name']}', description: '${m['description'] ?? ''}',
              status: '${m['status']}', note: '${m['note'] ?? ''}'))
          .toList(),
      profile: (j['profile'] as Map?)?.cast<String, dynamic>() ?? const {},
      hours: (j['hours'] as Map?)?.cast<String, dynamic>(),
      location: (j['location'] as Map?)?.cast<String, dynamic>(),
      steps: _maps(setup['steps']).map((s) => SetupStep(id: '${s['id']}', label: '${s['label']}', done: s['done'] == true)).toList(),
      indexing: j['indexing'] as String? ?? '',
    );
  }
}
