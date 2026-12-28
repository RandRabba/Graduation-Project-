import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:http/http.dart' as http;

import 'app_error.dart';
import 'doctor_link.dart' show kBackendUrl;

/// The shape of an IANA time zone name (`Asia/Hebron`, `America/Argentina/Buenos_Aires`, `UTC`).
/// Only a first check so junk is never sent; the backend decides with the IANA database itself.
final kTimeZonePattern = RegExp(r'^[A-Za-z0-9_+\-]+(?:/[A-Za-z0-9_+\-]+)*$');
const kMaxTimeZoneLength = 64;

bool looksLikeTimeZone(String name) =>
    name.isNotEmpty &&
    name.length <= kMaxTimeZoneLength &&
    kTimeZonePattern.hasMatch(name);

/// Reads the phone's IANA time zone name.
typedef DeviceTimeZone = Future<String> Function();

/// The phone's zone through `flutter_timezone` (Android, iOS, web, desktop).
Future<String> deviceTimeZone() async =>
    (await FlutterTimezone.getLocalTimezone()).identifier;

/// Saves the signed-in patient's own time zone through the DMS backend.
///
/// `PUT {baseUrl}/me/time-zone` with the patient's Firebase ID token, like [EmailChangeService]:
/// the backend checks the name against the IANA database and writes `users/{uid}.timeZone` of the
/// token's own account only. Failures are thrown as [AppException]s.
class TimeZoneService {
  TimeZoneService({
    required this.idToken,
    http.Client? client,
    String? baseUrl,
    this.timeout = const Duration(seconds: 15),
  }) : _client = client ?? http.Client(),
       baseUrl = baseUrl ?? kBackendUrl;

  final Future<String?> Function() idToken;
  final String baseUrl;
  final Duration timeout;
  final http.Client _client;

  void close() => _client.close();

  /// Saves [name]; answers the zone the backend stored.
  Future<String> save(String name) async {
    final String? token;
    try {
      token = await idToken();
    } catch (e) {
      throw AppException.of(e);
    }
    if (token == null) throw const AppException('session_expired');

    final http.Response res;
    try {
      res = await _client
          .put(
            Uri.parse('$baseUrl/me/time-zone'),
            headers: {
              'Authorization': 'Bearer $token',
              'Content-Type': 'application/json',
            },
            body: jsonEncode({'timeZone': name}),
          )
          .timeout(timeout);
    } catch (_) {
      throw const AppException('error_network');
    }

    switch (res.statusCode) {
      case 200:
        final data = _json(res);
        if (data is! Map) throw const AppException('error_generic');
        final saved = data['timeZone'];
        if (saved is! String || data['source'] != 'saved') {
          throw const AppException('error_generic');
        }
        return saved;
      case 401:
        throw const AppException('session_expired');
      default:
        throw AppException(
          res.statusCode >= 500 ? 'error_server' : 'error_generic',
        );
    }
  }

  static Object? _json(http.Response res) {
    try {
      return jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      return null;
    }
  }
}

/// Keeps `users/{uid}.timeZone` equal to the phone's zone. Runs after sign-in, in the background.
///
/// Never blocks or fails the sign-in: when the zone cannot be read, does not look like an IANA
/// name, or the backend cannot be reached or refuses it, nothing changes and the backend keeps
/// using what it had (the saved zone, or its explicit `Asia/Hebron` fallback). It is tried
/// again at the next sign-in.
class TimeZoneSync {
  TimeZoneSync({required this.detect, required this.service});

  /// The real one: the phone's zone, saved with the patient's token.
  factory TimeZoneSync.device(Future<String?> Function() idToken) =>
      TimeZoneSync(
        detect: deviceTimeZone,
        service: () => TimeZoneService(idToken: idToken),
      );

  final DeviceTimeZone detect;
  final TimeZoneService Function() service;

  /// Answers the zone now saved: the phone's when it was saved, otherwise [saved] unchanged.
  Future<String?> sync(String? saved) async {
    final String device;
    try {
      device = await detect();
    } catch (e) {
      debugPrint('Could not read the time zone of this device: $e');
      return saved;
    }
    if (!looksLikeTimeZone(device)) {
      debugPrint('Not an IANA time zone name, not saved: $device');
      return saved;
    }
    if (device == saved) return saved;
    final s = service();
    try {
      return await s.save(device);
    } catch (e) {
      debugPrint('Could not save the time zone: $e');
      return saved;
    } finally {
      s.close();
    }
  }
}
