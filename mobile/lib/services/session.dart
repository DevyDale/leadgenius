// Small persisted-state wrapper: whether the walkthrough has been seen
// (shown once, on first launch only) and the signed-in session, if any.
import 'package:shared_preferences/shared_preferences.dart';

import 'api_client.dart';

class Session {
  Session._();
  static final Session instance = Session._();

  static const _kWalkthroughSeen = 'lg_walkthrough_seen';
  static const _kToken = 'lg_token';
  static const _kTenantId = 'lg_tenant_id';
  static const _kTenantName = 'lg_tenant_name';
  static const _kUsername = 'lg_username';

  Future<bool> hasSeenWalkthrough() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getBool(_kWalkthroughSeen) ?? false;
  }

  Future<void> markWalkthroughSeen() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(_kWalkthroughSeen, true);
  }

  Future<String?> currentToken() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_kToken);
  }

  Future<int?> currentTenantId() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getInt(_kTenantId);
  }

  Future<String?> currentTenantName() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_kTenantName);
  }

  Future<String?> currentUsername() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_kUsername);
  }

  Future<void> save(AuthResult auth) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kToken, auth.token);
    await prefs.setInt(_kTenantId, auth.tenantId);
    await prefs.setString(_kTenantName, auth.tenantName);
    await prefs.setString(_kUsername, auth.username);
  }

  Future<void> signOut() async {
    final token = await currentToken();
    if (token != null) await ApiClient.instance.logout(token);
    await clearToken();
  }

  /// Drops the locally stored session without calling the server - for
  /// when the server has already told us the token is invalid (401), where
  /// calling /api/auth/logout/ with that same dead token would just 401
  /// again. See DashboardApi._throwFor.
  Future<void> clearToken() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kToken);
    await prefs.remove(_kTenantId);
    await prefs.remove(_kTenantName);
    await prefs.remove(_kUsername);
  }
}
