// Talks to the same Django backend the web dashboard uses
// (backend/project/accounts/{urls,views,serializers}.py) - same endpoints,
// same request/response shapes, so an account created on the web works in
// the app and vice versa.
import 'dart:convert';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart' show kIsWeb, kReleaseMode;
import 'package:http/http.dart' as http;

class ApiException implements Exception {
  final String message;
  final bool requires2fa;
  ApiException(this.message, {this.requires2fa = false});
  @override
  String toString() => message;
}

class AuthResult {
  final String token;
  final int tenantId;
  final String tenantName;
  final String username;

  AuthResult({
    required this.token,
    required this.tenantId,
    required this.tenantName,
    required this.username,
  });

  factory AuthResult.fromJson(Map<String, dynamic> json) => AuthResult(
    token: json['token'] as String,
    tenantId: json['tenant_id'] as int,
    tenantName: json['tenant_name'] as String? ?? '',
    username: json['username'] as String? ?? '',
  );
}

class ApiClient {
  ApiClient({http.Client? client, String? baseUrl})
    : _client = client ?? http.Client(),
      _baseUrl = baseUrl;
  static final ApiClient instance = ApiClient();
  final http.Client _client;
  final String? _baseUrl;

  /// The Django dev server is bound to the host machine, not the emulator/
  /// simulator itself, so each platform needs its own way to reach it:
  /// Android's emulator maps the special address 10.0.2.2 to the host's
  /// localhost; iOS Simulator/macOS/web share the host's network namespace
  /// directly, so localhost works as-is. A physical device would need the
  /// Mac's real LAN IP instead - see README note near main().
  static const String _configuredBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
  );

  /// A release build must be told its server (production readiness audit
  /// MOB-02): `--dart-define=API_BASE_URL=https://...`. Without it a phone
  /// would talk to the emulator or localhost address below. Flutter web
  /// served from the API's own origin uses that origin.
  static bool get releaseMisconfigured =>
      kReleaseMode && _configuredBaseUrl.isEmpty && !kIsWeb;

  static String get baseUrl {
    if (_configuredBaseUrl.isNotEmpty) return _configuredBaseUrl;
    if (kIsWeb) return kReleaseMode ? Uri.base.origin : 'http://localhost:8000';
    if (Platform.isAndroid) return 'http://10.0.2.2:8000';
    return 'http://localhost:8000';
  }

  Uri _u(String path) => Uri.parse('${_baseUrl ?? baseUrl}$path');

  Map<String, String> _headers([String? token]) => {
    'Content-Type': 'application/json',
    if (token != null) 'Authorization': 'Token $token',
  };

  /// Every error path funnels through here so callers get one consistent,
  /// human-readable message regardless of whether DRF returned {"error":..},
  /// {"detail":..}, or a field-error dict like {"username": ["already taken"]}.
  String _extractError(http.Response res, String fallback) {
    try {
      final data = jsonDecode(res.body);
      if (data is Map) {
        if (data['error'] is String) return data['error'] as String;
        if (data['detail'] is String) return data['detail'] as String;
        final firstField = data.values.isNotEmpty ? data.values.first : null;
        if (firstField is List && firstField.isNotEmpty) {
          return firstField.first.toString();
        }
      }
    } catch (_) {
      // fall through to fallback
    }
    return fallback;
  }

  ApiException _authError(http.Response res, String fallback) {
    bool requires2fa = false;
    try {
      final data = jsonDecode(res.body);
      requires2fa = data is Map && data['requires_2fa'] == true;
    } catch (_) {}
    return ApiException(_extractError(res, fallback), requires2fa: requires2fa);
  }

  Future<Map<String, dynamic>> socialConfig() async {
    final res = await _client
        .get(_u('/api/auth/social-config/'))
        .timeout(const Duration(seconds: 15));
    if (res.statusCode != 200) {
      throw ApiException('Could not load sign-in options.');
    }
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<AuthResult> apple({
    required String idToken,
    required bool termsAccepted,
    String? name,
    String? otp,
  }) async {
    final res = await _client
        .post(
          _u('/api/auth/apple/'),
          headers: _headers(),
          body: jsonEncode({
            'id_token': idToken,
            'terms_accepted': termsAccepted,
            'name': ?name,
            'otp': ?otp,
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode != 200) throw _authError(res, 'Apple sign-in failed.');
    return AuthResult.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  Future<void> _publicPost(
    String path,
    Map<String, dynamic> body,
    String fallback,
  ) async {
    final res = await _client
        .post(_u(path), headers: _headers(), body: jsonEncode(body))
        .timeout(const Duration(seconds: 20));
    if (res.statusCode != 200) throw ApiException(_extractError(res, fallback));
  }

  Future<void> requestPasswordReset(String email) => _publicPost(
    '/api/auth/password/reset/request/',
    {'email': email},
    'Could not send a reset link. Try again.',
  );

  Future<void> confirmPasswordReset(String token, String password) =>
      _publicPost(
        '/api/auth/password/reset/confirm/',
        {'token': token, 'new_password': password},
        'This reset link is invalid or has expired.',
      );

  Future<void> verifyEmail(String token) => _publicPost(
    '/api/auth/email/verify/',
    {'token': token},
    'This verification link is invalid.',
  );

  Future<void> logout(String token) async {
    final response = await _client
        .post(
          _u('/api/auth/logout/'),
          headers: {..._headers(), 'Authorization': 'Token $token'},
        )
        .timeout(const Duration(seconds: 10));
    if (response.statusCode != 200 && response.statusCode != 401) {
      throw ApiException('Could not sign out this device.');
    }
  }

  Future<AuthResult> login({
    required String username,
    required String password,
    String? otp,
  }) async {
    final res = await _client
        .post(
          _u('/api/auth/login/'),
          headers: _headers(),
          body: jsonEncode({
            'username': username,
            'password': password,
            'otp': ?otp,
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode != 200) {
      throw _authError(res, 'Invalid username or password.');
    }
    return AuthResult.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// Mirrors auth1.html's Google button handler: posts the ID token Google
  /// Identity Services (web) or the native google_sign_in SDK (mobile)
  /// produced, plus the same terms_accepted rule the web app uses -
  /// `true` outside the signup tab, since GoogleAuthView only checks it
  /// when creating a brand new account.
  Future<AuthResult> google({
    required String idToken,
    required bool termsAccepted,
    String? otp,
  }) async {
    final res = await _client
        .post(
          _u('/api/auth/google/'),
          headers: _headers(),
          body: jsonEncode({
            'credential': idToken,
            'otp': ?otp,
            'terms_accepted': termsAccepted,
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode != 200) {
      throw _authError(res, 'Google sign-in failed.');
    }
    return AuthResult.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }

  /// Mirrors auth1.html's register(): the signup form only collects
  /// username/email/password/terms - the backend's Tenant still needs a
  /// name, so one is derived from the username exactly like the web app
  /// does, rather than asking for a separate "business name" field here.
  Future<void> register({
    required String username,
    required String email,
    required String password,
    required bool termsAccepted,
  }) async {
    final res = await _client
        .post(
          _u('/api/auth/register/'),
          headers: _headers(),
          body: jsonEncode({
            'username': username,
            'email': email,
            'password': password,
            'tenant_name': "$username's Workspace",
            'terms_accepted': termsAccepted,
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode != 201 && res.statusCode != 200) {
      throw ApiException(_extractError(res, 'Could not create your account.'));
    }
  }
}
