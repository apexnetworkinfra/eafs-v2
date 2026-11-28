import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:eafs_core/eafs_core.dart';
import 'package:path_provider/path_provider.dart';
import 'package:uuid/uuid.dart';

/// One punch saved on the phone while there was no internet.
class PendingPunch {
  PendingPunch({
    required this.id,
    required this.kind,
    required this.capturedAt,
    required this.punchKey,
    this.uploadKey,
    this.location,
    this.place,
    this.selfiePath,
    this.attendanceId,
    this.dependsOn,
    this.error,
  });

  final String id; // local id
  final String kind; // IN or OUT
  final DateTime capturedAt; // phone time when the employee punched
  final String punchKey; // idempotency key: retries never create a second punch
  final String? uploadKey;
  final Map<String, dynamic>? location;
  final String? place;
  final String? selfiePath;
  String? attendanceId; // OUT: server id of the punch-in
  final String? dependsOn; // OUT: local id of a punch-in that is also waiting
  String? error; // set when the server refused it (needs HR)

  Map<String, dynamic> toJson() => {
        'id': id,
        'kind': kind,
        'captured_at': capturedAt.toUtc().toIso8601String(),
        'punch_key': punchKey,
        'upload_key': uploadKey,
        'location': location,
        'place': place,
        'selfie_path': selfiePath,
        'attendance_id': attendanceId,
        'depends_on': dependsOn,
        'error': error,
      };

  static PendingPunch fromJson(Map<String, dynamic> j) => PendingPunch(
        id: '${j['id']}',
        kind: '${j['kind']}',
        capturedAt: DateTime.parse('${j['captured_at']}'),
        punchKey: '${j['punch_key']}',
        uploadKey: j['upload_key'] as String?,
        location: j['location'] == null ? null : Map<String, dynamic>.from(j['location'] as Map),
        place: j['place'] as String?,
        selfiePath: j['selfie_path'] as String?,
        attendanceId: j['attendance_id'] as String?,
        dependsOn: j['depends_on'] as String?,
        error: j['error'] as String?,
      );
}

/// Offline punch queue (stored in the app's private folder). Punches are sent in order,
/// automatically, as soon as the internet is back. The server keeps the phone's punch time
/// and records when it arrived; punches held over 24 hours are flagged for HR review.
class OfflinePunchQueue {
  OfflinePunchQueue(this.api);
  final EafsApiClient api;
  static const _uuid = Uuid();
  bool _syncing = false;

  Future<Directory> _dir() async {
    final base = await getApplicationSupportDirectory();
    final d = Directory('${base.path}/offline_punches');
    if (!await d.exists()) await d.create(recursive: true);
    return d;
  }

  Future<File> _file() async => File('${(await _dir()).path}/queue.json');

  Future<List<PendingPunch>> items() async {
    try {
      final f = await _file();
      if (!await f.exists()) return [];
      final list = jsonDecode(await f.readAsString()) as List;
      return list.map((e) => PendingPunch.fromJson(Map<String, dynamic>.from(e as Map))).toList();
    } catch (_) {
      return [];
    }
  }

  Future<void> _save(List<PendingPunch> list) async {
    final f = await _file();
    final tmp = File('${f.path}.tmp');
    await tmp.writeAsString(jsonEncode(list.map((e) => e.toJson()).toList()), flush: true);
    await tmp.rename(f.path);
  }

  Future<PendingPunch> addPunchIn(Uint8List selfie, Map<String, dynamic>? location, String? place, DateTime at) async {
    final id = _uuid.v4();
    final photo = File('${(await _dir()).path}/$id.jpg');
    await photo.writeAsBytes(selfie, flush: true);
    final p = PendingPunch(
      id: id,
      kind: 'IN',
      capturedAt: at,
      punchKey: _uuid.v4(),
      uploadKey: _uuid.v4(),
      location: location,
      place: place,
      selfiePath: photo.path,
    );
    final list = await items()..add(p);
    await _save(list);
    return p;
  }

  Future<PendingPunch> addPunchOut(String? attendanceId, Map<String, dynamic>? location, String? place, DateTime at) async {
    final list = await items();
    final waitingIn = list.where((e) => e.kind == 'IN' && e.error == null).toList();
    final p = PendingPunch(
      id: _uuid.v4(),
      kind: 'OUT',
      capturedAt: at,
      punchKey: _uuid.v4(),
      location: location,
      place: place,
      attendanceId: attendanceId,
      dependsOn: attendanceId == null && waitingIn.isNotEmpty ? waitingIn.last.id : null,
    );
    list.add(p);
    await _save(list);
    return p;
  }

  Future<void> discard(String id) async {
    final list = await items();
    for (final p in list.where((e) => e.id == id)) {
      if (p.selfiePath != null) {
        try {
          await File(p.selfiePath!).delete();
        } catch (_) {}
      }
    }
    await _save(list.where((e) => e.id != id).toList());
  }

  /// Sends waiting punches in order. Returns how many were sent. Stops quietly when offline.
  Future<int> sync() async {
    if (_syncing) return 0;
    _syncing = true;
    var sent = 0;
    try {
      final list = await items();
      final serverIds = <String, String>{};
      for (final p in List<PendingPunch>.from(list)) {
        if (p.error != null) continue;
        try {
          if (p.kind == 'IN') {
            final bytes = await File(p.selfiePath!).readAsBytes();
            final upload = await api.postBytes('/api/v1/attendance/selfies', bytes, 'image/jpeg', p.uploadKey);
            final result = await api.post('/api/v1/attendance/punch-in', {
              'selfie_upload_id': upload['upload_id'],
              'captured_at': p.capturedAt.toUtc().toIso8601String(),
              if (p.location != null) 'location': p.location,
              if (p.place != null) 'place': p.place,
            }, p.punchKey);
            serverIds[p.id] = '${(result as Map)['id']}';
          } else {
            final target = p.attendanceId ?? (p.dependsOn == null ? null : serverIds[p.dependsOn]);
            if (target == null) {
              p.error = 'The matching punch-in could not be sent. Ask HR to correct this day.';
              continue;
            }
            await api.post('/api/v1/attendance/$target/punch-out', {
              'captured_at': p.capturedAt.toUtc().toIso8601String(),
              if (p.location != null) 'location': p.location,
              if (p.place != null) 'place': p.place,
            }, p.punchKey);
          }
          list.removeWhere((e) => e.id == p.id);
          if (p.selfiePath != null) {
            try {
              await File(p.selfiePath!).delete();
            } catch (_) {}
          }
          sent++;
          await _save(list);
        } on EafsApiException catch (e) {
          if (e.statusCode == 0 || e.statusCode >= 500 || e.statusCode == 401) break; // offline / server busy / signed out: retry later
          p.error = e.message;
          await _save(list);
        }
      }
    } finally {
      _syncing = false;
    }
    return sent;
  }
}
