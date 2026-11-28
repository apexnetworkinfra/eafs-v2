import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import '../auth/session.dart';

/// Phone push notifications (Firebase Cloud Messaging). Android only.
/// If this build has no Firebase settings, everything else keeps working without push.
class GwPush {
  GwPush._();
  static String? _token;
  static bool _listening = false;

  /// Increases when a push arrives while the app is open, so screens can refresh.
  static final received = ValueNotifier<int>(0);

  /// Call after sign-in. [app] is EMPLOYEE or ADMIN.
  static Future<void> start(EafsSession session, {required String app}) async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return;
    try {
      if (Firebase.apps.isEmpty) await Firebase.initializeApp();
      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission();
      final token = await messaging.getToken();
      if (token == null) return;
      _token = token;
      await session.api.post('/api/v1/push/devices', {'token': token, 'app': app});
      session.beforeLogout = () async {
        final t = _token;
        if (t != null) await session.api.post('/api/v1/push/devices/remove', {'token': t});
      };
      if (!_listening) {
        _listening = true;
        messaging.onTokenRefresh.listen((t) {
          _token = t;
          if (session.user != null) session.api.post('/api/v1/push/devices', {'token': t, 'app': app}).catchError((_) => null);
        });
        FirebaseMessaging.onMessage.listen((_) => received.value++);
      }
    } catch (_) {
      // No Firebase settings in this build, no Google Play services, or offline: no push.
    }
  }
}
