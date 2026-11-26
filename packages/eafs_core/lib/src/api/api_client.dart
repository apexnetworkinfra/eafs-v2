import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

/// Thin HTTP client for the EA&FS API.
///
/// The base URL comes from a build flag so no server address is hard-coded:
///   flutter run --dart-define=EAFS_API_URL=https://workforce.anstaacademy.online
class EafsApiClient {
  EafsApiClient({http.Client? httpClient, FlutterSecureStorage? storage})
      : _http = httpClient ?? http.Client(),
        _storage = storage ?? const FlutterSecureStorage();

  static const baseUrl = String.fromEnvironment(
    'EAFS_API_URL',
    defaultValue: 'http://10.0.2.2:8000', // Android emulator → local backend
  );
  static const _tokenKey = 'eafs_access_token';

  final http.Client _http;
  final FlutterSecureStorage _storage;

  Future<void> saveToken(String token) =>
      _storage.write(key: _tokenKey, value: token);

  Future<void> clearToken() => _storage.delete(key: _tokenKey);

  Future<Map<String, String>> _headers() async {
    final token = await _storage.read(key: _tokenKey);
    return {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      if (token != null) 'Authorization': 'Bearer $token',
    };
  }

  Future<dynamic> get(String path) async {
    final res = await _http.get(Uri.parse('$baseUrl$path'), headers: await _headers());
    return _decode(res);
  }

  Future<dynamic> post(String path, Object body) async {
    final res = await _http.post(
      Uri.parse('$baseUrl$path'),
      headers: await _headers(),
      body: jsonEncode(body),
    );
    return _decode(res);
  }

  dynamic _decode(http.Response res) {
    final body = res.body.isEmpty ? null : jsonDecode(res.body);
    if (res.statusCode >= 200 && res.statusCode < 300) return body;
    throw EafsApiException(res.statusCode, body);
  }
}

class EafsApiException implements Exception {
  EafsApiException(this.statusCode, this.body);
  final int statusCode;
  final dynamic body;

  /// FastAPI puts the reason in `detail`.
  String get message =>
      body is Map && body['detail'] != null ? '${body['detail']}' : 'Request failed ($statusCode)';

  @override
  String toString() => 'EafsApiException($statusCode): $message';
}
