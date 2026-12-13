// Holds the signed-in user's business list and which one is currently
// selected - shared across every dashboard tab exactly like the web
// dashboard's top-bar business dropdown (receptionist.html's `businessId`)
// drives every page there.
import 'package:flutter/foundation.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../services/device_timezone.dart';

class AppState extends ChangeNotifier {
  List<Business> businesses = [];
  int? selectedBusinessId;
  bool loading = false;
  String? error;

  /// The server's workspace answer per business (role, the person's id,
  /// navigation). Unknown "can manage" counts as yes: the server still
  /// refuses a member's change, this only hides buttons they can't use.
  final Map<int, Workspace> _workspaces = {};
  Workspace? get selectedWorkspace => _workspaces[selectedBusinessId];
  bool get canManageSelected => selectedWorkspace?.canManage ?? true;

  Future<void> _loadRole(int? businessId) async {
    if (businessId == null || _workspaces.containsKey(businessId)) return;
    try {
      _workspaces[businessId] = await DashboardApi.instance.workspace(businessId);
      notifyListeners();
    } catch (_) {/* unknown: the server still decides */}
  }

  Business? get selectedBusiness {
    if (selectedBusinessId == null) return null;
    try {
      return businesses.firstWhere((b) => b.id == selectedBusinessId);
    } catch (_) {
      return null;
    }
  }

  Future<void> loadBusinesses() async {
    loading = true;
    error = null;
    notifyListeners();
    try {
      businesses = await DashboardApi.instance.listBusinesses();
      if (businesses.isNotEmpty &&
          (selectedBusinessId == null ||
              !businesses.any((b) => b.id == selectedBusinessId))) {
        selectedBusinessId = businesses.first.id;
      }
      if (businesses.isEmpty) selectedBusinessId = null;
      _loadRole(selectedBusinessId);
      _fillMissingTimezones();
    } on ApiException catch (e) {
      error = e.message;
    } catch (_) {
      error = 'Could not reach the server.';
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  void selectBusiness(int id) {
    if (selectedBusinessId == id) return;
    selectedBusinessId = id;
    notifyListeners();
    _loadRole(id);
  }

  final Set<int> _timezoneTried = {};

  /// A business without a time zone uses UTC for its dates; fill it once from
  /// this phone. Only owners and admins may set it, so the server quietly
  /// refuses anyone else. It can be changed later in Business profile.
  Future<void> _fillMissingTimezones() async {
    final missing = [for (final b in businesses) if (b.timezone == '' && _timezoneTried.add(b.id)) b.id];
    if (missing.isEmpty) return;
    final zone = await deviceTimezone();
    if (zone == null) return;
    for (final id in missing) {
      await DashboardApi.instance.setBusinessTimezone(id, zone);
    }
  }

  Future<void> createBusiness(
    String name,
    String websiteUrl, {
    bool confirmPriceChange = false,
  }) async {
    // Lets PriceChangeRequiredException propagate uncaught - the caller
    // (CreateBusinessSheet) shows the plan-change confirmation and retries
    // with confirmPriceChange:true, mirroring receptionist.html's 409
    // handling on business creation.
    final business = await DashboardApi.instance.createBusiness(
      name: name,
      websiteUrl: websiteUrl,
      confirmPriceChange: confirmPriceChange,
      timezone: await deviceTimezone(),
    );
    businesses = [...businesses, business];
    selectedBusinessId = business.id;
    notifyListeners();
  }

  Future<void> deleteBusiness(int businessId) async {
    await DashboardApi.instance.deleteBusiness(businessId);
    businesses = businesses.where((b) => b.id != businessId).toList();
    if (selectedBusinessId == businessId) {
      selectedBusinessId = businesses.isNotEmpty ? businesses.first.id : null;
    }
    notifyListeners();
  }

  /// Called after an action that changes the selected business's own fields
  /// (push_min_urgency, status, bot/knowledge counts) so the cached copy in
  /// [businesses] doesn't go stale without a full reload.
  Future<void> refreshSelectedBusiness() async {
    if (selectedBusinessId == null) return;
    final fresh = await DashboardApi.instance.listBusinesses();
    businesses = fresh;
    notifyListeners();
  }
}
