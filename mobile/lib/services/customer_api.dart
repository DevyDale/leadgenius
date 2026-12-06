// The customer side of LeadGenius (docs/CUSTOMER_EXPERIENCE.md): a business's
// public page and the customer portal, through /api/public/.
//
// This client is deliberately separate from ApiClient/DashboardApi: it never
// sends a LeadGenius account token (Authorization header), only the customer
// access token the backend issued for ONE business (X-Customer-Token), so a
// customer can never reach workspace endpoints from these screens.
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'api_client.dart';

class CustomerApiException implements Exception {
  CustomerApiException(this.message, {this.status = 0, this.code = '', this.fields = const {}, this.data = const {}});
  final String message;
  final int status;
  final String code;
  final Map<String, String> fields;

  /// The whole error body (e.g. `alternatives` when no table is free).
  final Map<String, dynamic> data;
  bool get accessEnded => status == 401 || code == 'access_ended';
  @override
  String toString() => message;
}

/// What the customer holds for one business: the token and its scope
/// (REQUEST: one request; PORTAL: everything they have with the business).
class CustomerAccessToken {
  CustomerAccessToken({required this.token, required this.scope, required this.expiresAt});
  final String token;
  final String scope;
  final DateTime expiresAt;
  bool get expired => DateTime.now().isAfter(expiresAt);
  bool get portal => scope == 'PORTAL';

  Map<String, dynamic> toJson() => {'token': token, 'scope': scope, 'expires_at': expiresAt.toIso8601String()};
  static CustomerAccessToken? fromJson(Object? json) {
    if (json is! Map) return null;
    final expires = DateTime.tryParse('${json['expires_at']}');
    if (json['token'] is! String || expires == null) return null;
    return CustomerAccessToken(token: json['token'] as String, scope: '${json['scope']}', expiresAt: expires);
  }
}

/// Saved per business (by page address). Up to [maxTokens] REQUEST tokens are
/// kept so a customer who sent several requests without signing in still sees
/// them; a PORTAL token replaces them all.
class CustomerTokenStore {
  static const _key = 'lg_customer_access_v1';
  static const _recentKey = 'lg_customer_recent_v1';
  static const maxTokens = 10;

  Future<Map<String, dynamic>> _all() async {
    final prefs = await SharedPreferences.getInstance();
    try {
      final data = jsonDecode(prefs.getString(_key) ?? '{}');
      return data is Map<String, dynamic> ? data : {};
    } catch (_) {
      return {};
    }
  }

  Future<void> _save(Map<String, dynamic> data) async => (await SharedPreferences.getInstance()).setString(_key, jsonEncode(data));

  Future<List<CustomerAccessToken>> tokens(String slug) async {
    final list = (await _all())[slug];
    if (list is! List) return [];
    return list.map(CustomerAccessToken.fromJson).whereType<CustomerAccessToken>().where((t) => !t.expired).toList();
  }

  Future<void> add(String slug, CustomerAccessToken access) async {
    final data = await _all();
    var list = await tokens(slug);
    if (access.portal) {
      list = [access];
    } else {
      list = [access, ...list.where((t) => t.token != access.token && !t.portal)].take(maxTokens).toList();
      final portal = (await tokens(slug)).where((t) => t.portal);
      list = [...portal, ...list];
    }
    data[slug] = list.map((t) => t.toJson()).toList();
    await _save(data);
  }

  Future<void> remove(String slug, String token) async {
    final data = await _all();
    data[slug] = (await tokens(slug)).where((t) => t.token != token).map((t) => t.toJson()).toList();
    await _save(data);
  }

  Future<void> clear(String slug) async {
    final data = await _all();
    data.remove(slug);
    await _save(data);
  }

  Future<List<Map<String, String>>> recent() async {
    final prefs = await SharedPreferences.getInstance();
    try {
      final data = jsonDecode(prefs.getString(_recentKey) ?? '[]');
      return [
        for (final r in (data as List))
          if (r is Map) {'slug': '${r['slug']}', 'name': '${r['name']}'},
      ];
    } catch (_) {
      return [];
    }
  }

  Future<void> remember(String slug, String name) async {
    final list = [
      {'slug': slug, 'name': name},
      ...(await recent()).where((r) => r['slug'] != slug),
    ].take(8).toList();
    await (await SharedPreferences.getInstance()).setString(_recentKey, jsonEncode(list));
  }
}

/// Turns what a customer typed or pasted ("bakery", "/b/bakery/",
/// "https://host/b/bakery/portal?x") into a page address, or null.
String? parseBusinessSlug(String input) {
  var text = input.trim().toLowerCase();
  if (text.isEmpty) return null;
  final match = RegExp(r'/b/([a-z0-9-]+)').firstMatch(text);
  if (match != null) text = match.group(1)!;
  return RegExp(r'^[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?$').hasMatch(text) ? text : null;
}

class CustomerApi {
  CustomerApi({http.Client? client, String? baseUrl, CustomerTokenStore? store})
    : _client = client ?? http.Client(),
      _baseUrl = baseUrl,
      store = store ?? CustomerTokenStore();
  final http.Client _client;
  final String? _baseUrl;
  final CustomerTokenStore store;

  String get base => _baseUrl ?? ApiClient.baseUrl;
  Uri _u(String slug, String path, [Map<String, String>? query]) =>
      Uri.parse('$base/api/public/b/$slug/$path').replace(queryParameters: query?.isEmpty ?? true ? null : query);

  /// Public images are served by the backend only while the page is published.
  String imageUrl(Object? ref) => ref is Map && ref['url'] is String ? '$base${ref['url']}' : '';

  Map<String, String> _headers([String? token]) => {
    'Content-Type': 'application/json',
    'Accept': 'application/json',
    'X-Customer-Token': ?token,
  };

  Future<dynamic> _send(Future<http.Response> Function() call, String fallback) async {
    http.Response res;
    try {
      res = await call().timeout(const Duration(seconds: 20));
    } catch (_) {
      throw CustomerApiException('Could not reach the business page. Check your connection and try again.');
    }
    if (res.statusCode == 204) return null;
    dynamic body;
    try {
      body = jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      body = null;
    }
    if (res.statusCode >= 200 && res.statusCode < 300) return body;
    var message = fallback;
    var code = '';
    final fields = <String, String>{};
    if (body is Map) {
      if (body['error'] is String) message = body['error'] as String;
      if (body['detail'] is String) message = body['detail'] as String;
      if (body['code'] is String) code = body['code'] as String;
      if (body['fields'] is Map) {
        (body['fields'] as Map).forEach((k, v) => fields['$k'] = '$v');
      }
    }
    if (res.statusCode == 429) message = 'Too many attempts. Please wait a little and try again.';
    if (res.statusCode == 404 && message == fallback) message = 'This page is not available.';
    throw CustomerApiException(message, status: res.statusCode, code: code, fields: fields,
        data: body is Map ? Map<String, dynamic>.from(body) : const {});
  }

  // ── public page ──
  Future<Map<String, dynamic>> page(String slug) async =>
      Map<String, dynamic>.from(await _send(() => _client.get(_u(slug, ''), headers: _headers()), 'Could not load this page.'));

  Future<Map<String, dynamic>> catalogue(String slug, {String kind = '', String category = '', String q = '', int offset = 0}) async =>
      Map<String, dynamic>.from(
        await _send(
          () => _client.get(
            _u(slug, 'catalogue/', {
              if (kind.isNotEmpty) 'kind': kind,
              if (category.isNotEmpty) 'category': category,
              if (q.isNotEmpty) 'q': q,
              if (offset > 0) 'offset': '$offset',
            }),
            headers: _headers(),
          ),
          'Could not load the catalogue.',
        ),
      );

  Future<Map<String, dynamic>> item(String slug, int id) async => Map<String, dynamic>.from(
    await _send(() => _client.get(_u(slug, 'catalogue/$id/'), headers: _headers()), 'Could not load this item.'),
  );

  /// Sends an enquiry or request. Stores the access token the backend returns,
  /// so the customer can follow the request without signing in.
  Future<Map<String, dynamic>> submit(String slug, Map<String, dynamic> form) async {
    final tokens = await store.tokens(slug);
    final portal = tokens.where((t) => t.portal).firstOrNull;
    final body = Map<String, dynamic>.from(
      await _send(
        () => _client.post(_u(slug, 'requests/'), headers: _headers(portal?.token), body: jsonEncode(form)),
        'Could not send the form.',
      ),
    );
    final access = CustomerAccessToken.fromJson(body['access']);
    if (access != null) await store.add(slug, access);
    return body;
  }

  // ── sign-in ──
  Future<Map<String, dynamic>> startSignIn(String slug, String contact) async => Map<String, dynamic>.from(
    await _send(
      () => _client.post(_u(slug, 'sign-in/'), headers: _headers(), body: jsonEncode({'contact': contact})),
      'Could not start sign-in.',
    ),
  );

  Future<void> confirmSignIn(String slug, String ticket, String code) async {
    final body = await _send(
      () => _client.post(_u(slug, 'sign-in/confirm/'), headers: _headers(), body: jsonEncode({'ticket': ticket, 'code': code})),
      'That code did not work.',
    );
    final access = CustomerAccessToken.fromJson((body as Map)['access']);
    if (access != null) await store.add(slug, access);
  }

  Future<void> signOut(String slug) async {
    for (final t in await store.tokens(slug)) {
      try {
        await _send(() => _client.post(_u(slug, 'portal/sign-out/'), headers: _headers(t.token)), '');
      } catch (_) {
        /* signed out on this device regardless */
      }
    }
    await store.clear(slug);
  }

  // ── portal ──
  /// Everything the customer can see with every token they hold for this
  /// business, merged. Tokens the backend no longer accepts are dropped.
  Future<Map<String, dynamic>?> portal(String slug) async {
    final tokens = await store.tokens(slug);
    if (tokens.isEmpty) return null;
    final requests = <String, Map<String, dynamic>>{};
    final conversations = <int, Map<String, dynamic>>{};
    final updates = <Map<String, dynamic>>[];
    final reservations = <String, Map<String, dynamic>>{};
    final orders = <String, Map<String, dynamic>>{};
    final waitlist = <String, Map<String, dynamic>>{};
    Map<String, dynamic>? customer;
    String scope = 'REQUEST';
    for (final t in tokens) {
      try {
        final body = Map<String, dynamic>.from(
          await _send(() => _client.get(_u(slug, 'portal/'), headers: _headers(t.token)), 'Could not load your requests.'),
        );
        if (body['scope'] == 'PORTAL') {
          scope = 'PORTAL';
          customer = body['customer'] as Map<String, dynamic>?;
        }
        for (final r in (body['requests'] as List? ?? [])) {
          requests['${r['reference']}'] = {...Map<String, dynamic>.from(r), '_token': t.token};
        }
        for (final c in (body['conversations'] as List? ?? [])) {
          conversations[c['id'] as int] = {...Map<String, dynamic>.from(c), '_token': t.token};
        }
        updates.addAll([for (final u in (body['updates'] as List? ?? [])) Map<String, dynamic>.from(u)]);
        for (final r in (body['reservations'] as List? ?? [])) {
          reservations.putIfAbsent('${r['reference']}', () => {...Map<String, dynamic>.from(r), '_token': t.token});
        }
        for (final o in (body['orders'] as List? ?? [])) {
          orders.putIfAbsent('${o['reference']}', () => {...Map<String, dynamic>.from(o), '_token': t.token});
        }
        for (final w in (body['waitlist'] as List? ?? [])) {
          waitlist.putIfAbsent('${w['id']}', () => {...Map<String, dynamic>.from(w), '_token': t.token});
        }
      } on CustomerApiException catch (e) {
        if (e.accessEnded) {
          await store.remove(slug, t.token);
        } else {
          rethrow;
        }
      }
    }
    if (requests.isEmpty && conversations.isEmpty && reservations.isEmpty && orders.isEmpty && customer == null &&
        (await store.tokens(slug)).isEmpty) {
      return null;
    }
    final sortedRequests = requests.values.toList()..sort((a, b) => '${b['created_at']}'.compareTo('${a['created_at']}'));
    final sortedConvs = conversations.values.toList()..sort((a, b) => '${b['last_at']}'.compareTo('${a['last_at']}'));
    return {
      'scope': scope,
      'customer': customer,
      'requests': sortedRequests,
      'conversations': sortedConvs,
      'updates': updates,
      'reservations': reservations.values.toList(),
      'orders': orders.values.toList(),
      'waitlist': waitlist.values.toList(),
    };
  }

  Future<String?> _portalToken(String slug) async => (await store.tokens(slug)).where((t) => t.portal).firstOrNull?.token;

  Future<Map<String, dynamic>> request(String slug, String token, String reference) async => Map<String, dynamic>.from(
    await _send(() => _client.get(_u(slug, 'portal/requests/$reference/'), headers: _headers(token)), 'Could not load this request.'),
  );

  Future<Map<String, dynamic>> cancel(String slug, String token, String reference, String reason) async => Map<String, dynamic>.from(
    await _send(
      () => _client.post(_u(slug, 'portal/requests/$reference/cancel/'), headers: _headers(token), body: jsonEncode({'reason': reason})),
      'Could not cancel this request.',
    ),
  );

  Future<Map<String, dynamic>> conversation(String slug, String token, int id) async => Map<String, dynamic>.from(
    await _send(() => _client.get(_u(slug, 'portal/conversations/$id/'), headers: _headers(token)), 'Could not load this conversation.'),
  );

  Future<Map<String, dynamic>> reply(String slug, String token, int id, String message) async => Map<String, dynamic>.from(
    await _send(
      () => _client.post(_u(slug, 'portal/conversations/$id/'), headers: _headers(token), body: jsonEncode({'message': message})),
      'Could not send your message.',
    ),
  );

  Future<Map<String, dynamic>> preferences(String slug) async {
    final token = await _portalToken(slug);
    if (token == null) throw CustomerApiException('Sign in to change your preferences.', status: 401);
    return Map<String, dynamic>.from(
      await _send(() => _client.get(_u(slug, 'portal/preferences/'), headers: _headers(token)), 'Could not load your preferences.'),
    );
  }

  Future<Map<String, dynamic>> setPreferences(String slug, Map<String, dynamic> choices) async {
    final token = await _portalToken(slug);
    if (token == null) throw CustomerApiException('Sign in to change your preferences.', status: 401);
    return Map<String, dynamic>.from(
      await _send(
        () => _client.put(_u(slug, 'portal/preferences/'), headers: _headers(token), body: jsonEncode(choices)),
        'Could not save your preferences.',
      ),
    );
  }

  Future<String> privacyRequest(String slug, String kind, String note) async {
    final token = await _portalToken(slug);
    if (token == null) throw CustomerApiException('Sign in to send a privacy request.', status: 401);
    final body = await _send(
      () => _client.post(_u(slug, 'portal/privacy/'), headers: _headers(token), body: jsonEncode({'kind': kind, 'note': note})),
      'Could not send your request.',
    );
    return '${(body as Map)['message']}';
  }

  // ── restaurant (docs/RESTAURANT_OPERATIONS.md §20) ──
  // Free times, prices, totals and what may be cancelled all come from the
  // backend; these calls only carry the customer's choices to it.
  Future<Map<String, dynamic>> restaurant(String slug) async => Map<String, dynamic>.from(
    await _send(() => _client.get(_u(slug, 'restaurant/'), headers: _headers()), 'Could not load the restaurant.'),
  );

  Future<Map<String, dynamic>> menu(String slug) async => Map<String, dynamic>.from(
    await _send(() => _client.get(_u(slug, 'menu/'), headers: _headers()), 'Could not load the menu.'),
  );

  Future<List<Map<String, dynamic>>> availability(String slug, String date, int partySize, {int? area}) async {
    final body = await _send(
      () => _client.get(
        _u(slug, 'availability/', {'date': date, 'party_size': '$partySize', if (area != null) 'area': '$area'}),
        headers: _headers(),
      ),
      'Could not check free tables.',
    );
    return [for (final t in ((body as Map)['times'] as List? ?? [])) Map<String, dynamic>.from(t)];
  }

  Future<Map<String, dynamic>> _postKeeping(String slug, String path, Map<String, dynamic> data, String fallback) async {
    final portal = await _portalToken(slug);
    final body = Map<String, dynamic>.from(
      await _send(() => _client.post(_u(slug, path), headers: _headers(portal), body: jsonEncode(data)), fallback),
    );
    final access = CustomerAccessToken.fromJson(body['access']);
    if (access != null) await store.add(slug, access);
    return body;
  }

  /// Books a table. A 409 `no_table` error carries `alternatives` in [CustomerApiException.data].
  Future<Map<String, dynamic>> reserve(String slug, Map<String, dynamic> data) =>
      _postKeeping(slug, 'reservations/', data, 'Could not book the table.');

  Future<Map<String, dynamic>> joinWaitlist(String slug, Map<String, dynamic> data) =>
      _postKeeping(slug, 'waitlist/', data, 'Could not join the waitlist.');

  Future<Map<String, dynamic>> quote(String slug, Map<String, dynamic> data) async => Map<String, dynamic>.from(
    await _send(() => _client.post(_u(slug, 'orders/quote/'), headers: _headers(), body: jsonEncode(data)), 'Could not price the order.'),
  );

  Future<Map<String, dynamic>> placeOrder(String slug, Map<String, dynamic> data) =>
      _postKeeping(slug, 'orders/', data, 'Could not send the order.');

  Future<Map<String, dynamic>> cancelReservation(String slug, String token, String reference) async => Map<String, dynamic>.from(
    await _send(
      () => _client.post(_u(slug, 'portal/reservations/$reference/cancel/'), headers: _headers(token), body: '{}'),
      'Could not cancel the booking.',
    ),
  );

  Future<Map<String, dynamic>> changeReservation(String slug, String token, String reference, Map<String, dynamic> change) async =>
      Map<String, dynamic>.from(
        await _send(
          () => _client.post(_u(slug, 'portal/reservations/$reference/change/'), headers: _headers(token), body: jsonEncode(change)),
          'Could not change the booking.',
        ),
      );

  Future<Map<String, dynamic>> cancelOrder(String slug, String token, String reference) async => Map<String, dynamic>.from(
    await _send(
      () => _client.post(_u(slug, 'portal/orders/$reference/cancel/'), headers: _headers(token), body: '{}'),
      'Could not cancel the order.',
    ),
  );

  Future<void> leaveWaitlist(String slug, int id) async {
    final token = await _portalToken(slug);
    if (token == null) throw CustomerApiException('Sign in to leave the waitlist.', status: 401);
    await _send(() => _client.post(_u(slug, 'portal/waitlist/$id/cancel/'), headers: _headers(token), body: '{}'), 'Could not leave the waitlist.');
  }
}
