import 'dart:typed_data';

import 'package:eafs_core/eafs_core.dart';
import 'package:geocoding/geocoding.dart';
import 'package:geolocator/geolocator.dart';
import 'package:image_picker/image_picker.dart';
import 'package:uuid/uuid.dart';

/// Punch In = live selfie + fresh GPS; Punch Out = fresh GPS. Server time is the official time.
class PunchService {
  PunchService(this.api);
  final EafsApiClient api;
  static const _uuid = Uuid();

  /// Opens the front camera (no gallery). Returns null if the employee cancels.
  Future<Uint8List?> takeSelfie() async {
    final photo = await ImagePicker().pickImage(
      source: ImageSource.camera,
      preferredCameraDevice: CameraDevice.front,
      imageQuality: 80,
      maxWidth: 1600,
      maxHeight: 1600,
    );
    return photo?.readAsBytes();
  }

  /// A location reading in the shape the server expects (must be under 30 seconds old).
  Future<Map<String, dynamic>> currentLocation() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      throw EafsApiException(0, 'Turn on Location (GPS) on your phone, then try again.');
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
    if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
      throw EafsApiException(0, 'Allow location access for Grazetech Workforce in your phone settings to punch.');
    }
    var precision = 'PRECISE';
    try {
      final status = await Geolocator.getLocationAccuracy();
      if (status == LocationAccuracyStatus.reduced) precision = 'APPROXIMATE';
    } catch (_) {
      // Not available on every device; precise is the default.
    }
    for (var attempt = 0; attempt < 2; attempt++) {
      final position = await Geolocator.getCurrentPosition(
          locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 25)));
      if (position.isMocked) {
        throw EafsApiException(0, 'A fake-location app is active. Turn it off to punch.');
      }
      final age = DateTime.now().difference(position.timestamp).inMilliseconds;
      if (age <= 30000) {
        return {
          'latitude': position.latitude,
          'longitude': position.longitude,
          'accuracy_m': position.accuracy,
          'age_ms': age < 0 ? 0 : age,
          'precision': precision,
        };
      }
    }
    throw EafsApiException(0, 'Could not get a fresh location. Move to an open area and try again.');
  }

  /// Place name for a GPS position using the phone's built-in geocoder (free, no key).
  /// Returns null when offline or unavailable; the coordinates remain the evidence.
  Future<String?> placeName(Map<String, dynamic>? location) async {
    if (location == null) return null;
    try {
      final marks = await placemarkFromCoordinates(
              (location['latitude'] as num).toDouble(), (location['longitude'] as num).toDouble())
          .timeout(const Duration(seconds: 6));
      if (marks.isEmpty) return null;
      final m = marks.first;
      final parts = <String>[];
      for (final p in [m.name, m.subLocality, m.locality, m.administrativeArea]) {
        final v = (p ?? '').trim();
        if (v.isNotEmpty && !parts.contains(v) && !RegExp(r'^[0-9+\- ]+$').hasMatch(v)) parts.add(v);
      }
      final text = parts.take(3).join(', ');
      return text.isEmpty ? null : (text.length > 200 ? text.substring(0, 200) : text);
    } catch (_) {
      return null;
    }
  }

  /// [location] is null only for employees whose location rule is Off.
  Future<Map<String, dynamic>> punchIn(Uint8List selfie, Map<String, dynamic>? location, {String? place}) async {
    final png = selfie.length > 4 && selfie[0] == 0x89 && selfie[1] == 0x50 && selfie[2] == 0x4E && selfie[3] == 0x47;
    final upload = await api.postBytes('/api/v1/attendance/selfies', selfie, png ? 'image/png' : 'image/jpeg', _uuid.v4());
    final result = await api.post('/api/v1/attendance/punch-in', {
      'selfie_upload_id': upload['upload_id'],
      if (location != null) 'location': location,
      if (place != null) 'place': place,
    }, _uuid.v4());
    return Map<String, dynamic>.from(result as Map);
  }

  Future<Map<String, dynamic>> punchOut(String attendanceId, Map<String, dynamic>? location, {String? place}) async {
    final result = await api.post('/api/v1/attendance/$attendanceId/punch-out', {
      if (location != null) 'location': location,
      if (place != null) 'place': place,
    }, _uuid.v4());
    return Map<String, dynamic>.from(result as Map);
  }
}
