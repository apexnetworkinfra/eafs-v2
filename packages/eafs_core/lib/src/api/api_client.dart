import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

/// HTTP client for the EA&FS API.
///
/// Mobile/desktop builds call the API host given at build time:
///   flutter build apk --dart-define=EAFS_API_URL=https://api-attendance.grazetech.in
/// The admin web app is served from the same site as the API (Caddy forwards /api/*),
/// so on the web an empty value means "same origin" and no CORS is needed.
class EafsApiClient {
  EafsApiClient({http.Client? httpClient, FlutterSecureStorage? storage})
      : _http = httpClient ?? http.Client(),
        _storage = storage ?? const FlutterSecureStorage();

  static const configuredUrl = String.fromEnvironment('EAFS_API_URL');
  static const defaultMobileUrl = 'https://api-attendance.grazetech.in';
  static const _tokenKey = 'eafs_access_token';

  final http.Client _http;
  final FlutterSecureStorage _storage;
  String? _token;

  static Uri uri(String path, [Map<String, String>? query]) {
    final Map<String, String>? clean =
        query == null ? null : (Map<String, String>.of(query)..removeWhere((_, v) => v.isEmpty));
    final Map<String, String>? params = (clean == null || clean.isEmpty) ? null : clean;
    if (configuredUrl.isNotEmpty) {
      return Uri.parse('$configuredUrl$path').replace(queryParameters: params);
    }
    if (kIsWeb) {
      return Uri.base.resolve(path).replace(queryParameters: params);
    }
    return Uri.parse('$defaultMobileUrl$path').replace(queryParameters: params);
  }

  Future<String?> loadToken() async {
    try {
      _token = await _storage.read(key: _tokenKey);
    } catch (_) {
      _token = null;
    }
    return _token;
  }

  Future<void> saveToken(String token) async {
    _token = token;
    try {
      await _storage.write(key: _tokenKey, value: token);
    } catch (_) {
      // The session still works in memory.
    }
  }

  Future<void> clearToken() async {
    _token = null;
    try {
      await _storage.delete(key: _tokenKey);
    } catch (_) {
      // Nothing stored.
    }
  }

  Map<String, String> _headers({String? contentType = 'application/json', String? idempotencyKey}) {
    final headers = <String, String>{'Accept': 'application/json'};
    if (contentType != null) headers['Content-Type'] = contentType;
    if (_token != null) headers['Authorization'] = 'Bearer $_token';
    if (idempotencyKey != null) headers['Idempotency-Key'] = idempotencyKey;
    return headers;
  }

  Future<dynamic> get(String path, {Map<String, String>? query}) async =>
      _decode(await _send(() => _http.get(uri(path, query), headers: _headers(contentType: null))));

  Future<dynamic> post(String path, [Object? body, String? idempotencyKey]) async => _decode(await _send(() =>
      _http.post(uri(path), headers: _headers(idempotencyKey: idempotencyKey), body: jsonEncode(body ?? {}))));

  Future<dynamic> put(String path, Object body) async =>
      _decode(await _send(() => _http.put(uri(path), headers: _headers(), body: jsonEncode(body))));

  Future<dynamic> delete(String path) async =>
      _decode(await _send(() => _http.delete(uri(path), headers: _headers(contentType: null))));

  /// Raw upload (punch-in selfie, joining documents).
  Future<dynamic> postBytes(String path, Uint8List bytes, String contentType, [String? idempotencyKey]) async =>
      _decode(await _send(() => _http.post(uri(path),
          headers: _headers(contentType: contentType, idempotencyKey: idempotencyKey), body: bytes)));

  /// Authenticated download (PDFs, images).
  Future<Uint8List> getBytes(String path, {Map<String, String>? query}) async {
    final headers = <String, String>{};
    if (_token != null) headers['Authorization'] = 'Bearer $_token';
    final res = await _send(() => _http.get(uri(path, query), headers: headers));
    if (res.statusCode >= 200 && res.statusCode < 300) return res.bodyBytes;
    _decode(res);
    throw EafsApiException(res.statusCode, 'Download failed');
  }

  Future<http.Response> _send(Future<http.Response> Function() call) async {
    try {
      return await call().timeout(const Duration(seconds: 30));
    } catch (_) {
      throw EafsApiException(0, 'No connection to the server. Check the internet and try again.');
    }
  }

  dynamic _decode(http.Response res) {
    dynamic body;
    if (res.body.isNotEmpty) {
      try {
        body = jsonDecode(utf8.decode(res.bodyBytes));
      } catch (_) {
        body = null;
      }
    }
    if (res.statusCode >= 200 && res.statusCode < 300) return body;
    throw EafsApiException(res.statusCode, _message(body, res.statusCode), body);
  }

  /// FastAPI errors: {"detail": "text"} | {"detail": {"message": ...}} | {"detail": [{"msg": ...}]}.
  static String _message(dynamic body, int status) {
    final detail = body is Map ? body['detail'] : null;
    if (detail is String) return detail;
    if (detail is Map && detail['message'] != null) return '${detail['message']}';
    if (detail is List && detail.isNotEmpty && detail.first is Map && detail.first['msg'] != null) {
      return 'Please check the form: ${detail.first['msg']}';
    }
    if (status == 401) return 'Session expired. Please sign in again.';
    if (status == 403) return 'You do not have access to this.';
    if (status == 404) return 'Not found or not available to you.';
    return 'Something went wrong ($status). Please try again.';
  }
}

class EafsApiException implements Exception {
  EafsApiException(this.statusCode, this.message, [this.body]);
  final int statusCode;
  final String message;
  final dynamic body;

  @override
  String toString() => message;
}
