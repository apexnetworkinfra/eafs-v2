import 'package:flutter/foundation.dart';

import '../api/api_client.dart';

/// Signed-in user as returned by /api/v1/auth/me.
class EafsUser {
  EafsUser(this.raw);
  final Map<String, dynamic> raw;

  String get id => '${raw['id']}';
  String get name => '${raw['name'] ?? ''}';
  String get email => '${raw['email'] ?? ''}';
  String get role => '${raw['role'] ?? ''}';
  String? get employeeCode => raw['employee_code'] as String?;
  String? get branchId => raw['branch_id'] as String?;
  String get branchName => '${raw['branch_name'] ?? ''}';
  bool get mustChangePassword => raw['must_change_password'] == true;

  bool get isManager => role == 'MANAGER';
  bool get isBranchAdmin => role == 'LOCATION_ADMIN';
  bool get isAdmin => isManager || isBranchAdmin;
  bool get isEmployee => role == 'EMPLOYEE';

  String get roleLabel => switch (role) {
        'MANAGER' => 'Manager · All branches',
        'LOCATION_ADMIN' => 'HR/Admin · $branchName',
        _ => branchName,
      };

  String get initials {
    final parts = name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    return (parts.first[0] + (parts.length > 1 ? parts.last[0] : '')).toUpperCase();
  }
}

/// Holds the API client and the signed-in user; widgets listen for changes.
class EafsSession extends ChangeNotifier {
  EafsSession([EafsApiClient? api]) : api = api ?? EafsApiClient();

  final EafsApiClient api;
  EafsUser? user;
  bool restoring = true;

  /// Runs before sign-out (for example to stop push notifications on this phone).
  Future<void> Function()? beforeLogout;

  /// Restore a saved session on app start.
  Future<void> restore() async {
    try {
      if (await api.loadToken() != null) {
        user = EafsUser(Map<String, dynamic>.from(await api.get('/api/v1/auth/me') as Map));
      }
    } catch (_) {
      await api.clearToken();
      user = null;
    }
    restoring = false;
    notifyListeners();
  }

  /// Employees sign in with their Employee ID; Manager and HR/Admin with their email.
  Future<void> login(String identifier, String password) async {
    final result = await api.post('/api/v1/auth/login', {'identifier': identifier.trim(), 'password': password});
    await api.saveToken('${result['access_token']}');
    user = EafsUser(Map<String, dynamic>.from(result['employee'] as Map));
    notifyListeners();
  }

  Future<void> changePassword(String current, String next, String confirmation) async {
    await api.post('/api/v1/auth/change-password',
        {'current_password': current, 'new_password': next, 'confirmation': confirmation});
    user = EafsUser(Map<String, dynamic>.from(await api.get('/api/v1/auth/me') as Map));
    notifyListeners();
  }

  Future<void> logout() async {
    try {
      await beforeLogout?.call();
    } catch (_) {
      // Best effort.
    }
    beforeLogout = null;
    try {
      await api.post('/api/v1/auth/logout');
    } catch (_) {
      // Signing out locally is enough if the server is unreachable.
    }
    await api.clearToken();
    user = null;
    notifyListeners();
  }

  /// Call when any request returns 401 so the app returns to the sign-in screen.
  Future<void> expired() async {
    await api.clearToken();
    user = null;
    notifyListeners();
  }
}
