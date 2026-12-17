/// The patient's automatic 14-day health reports, from the DMS backend
/// (`backend/app/api/v1/reports.py`). Reports go automatically to the doctors the patient is
/// linked to (the link code is the only authorization); the patient always keeps their own.
///
/// Every call carries the patient's Firebase ID token. PDFs come only through the backend
/// (`GET /me/reports/{id}/pdf`, checked on every request): there is no public or Firestore link
/// to a report, and the app keeps a PDF in memory only while it is open.
/// Failures are thrown as [AppException]s with a key of l10n.dart.
library;

import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import 'app_error.dart';
import 'doctor_link.dart' show kBackendUrl;

DateTime? _time(Object? seconds) => seconds is int && seconds > 0
    ? DateTime.fromMillisecondsSinceEpoch(seconds * 1000)
    : null;

DateTime _day(Object? iso) => DateTime.parse(iso as String);

/// One generated report.
class HealthReport {
  const HealthReport({
    required this.id,
    required this.firstDay,
    required this.lastDay,
    required this.generatedAt,
    this.sentToDoctor = false,
    this.test = false,
  });

  factory HealthReport.fromJson(Map<String, dynamic> j) => HealthReport(
    id: j['id'] as String,
    firstDay: _day(j['firstDay']),
    lastDay: _day(j['lastDay']),
    generatedAt: _time(j['generatedAt']),
    sentToDoctor: j['sentToDoctor'] == true,
    test: j['test'] == true,
  );

  final String id;

  /// First and last day of the 14-day period (both included).
  final DateTime firstDay, lastDay;
  final DateTime? generatedAt;

  /// A doctor linked to the patient now has it (reports go automatically to linked doctors).
  final bool sentToDoctor;

  /// A TEST REPORT made by the backend's testing mode, not a medical record.
  final bool test;

  /// The id of the in-app alert the backend writes for this report.
  String get alertId => 'report-$id';
}

/// The backend calls of the Health Reports screen (an interface, so tests use a fake).
abstract class HealthReportsApi {
  /// The patient's reports, newest first.
  Future<List<HealthReport>> reports();

  /// The PDF of one report in [lang] ("en" or "ar"), checked by the backend on every call.
  Future<Uint8List> pdf(String reportId, {String lang = 'en'});
}

class HealthReportsService implements HealthReportsApi {
  HealthReportsService({
    required this.idToken,
    http.Client? client,
    String? baseUrl,
    this.timeout = const Duration(seconds: 20),
  }) : _client = client ?? http.Client(),
       baseUrl = baseUrl ?? kBackendUrl;

  /// A valid Firebase ID token of the signed-in patient, or null when signed out.
  final Future<String?> Function() idToken;
  final String baseUrl;
  final Duration timeout;
  final http.Client _client;

  void close() => _client.close();

  Future<http.Response> _send(
    String method,
    String path, {
    Object? body,
  }) async {
    final String? token;
    try {
      token = await idToken();
    } catch (e) {
      throw AppException.of(e);
    }
    if (token == null) throw const AppException('session_expired');
    final request = http.Request(method, Uri.parse('$baseUrl$path'))
      ..headers['Authorization'] = 'Bearer $token';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    final http.Response res;
    try {
      res = await http.Response.fromStream(
        await _client.send(request).timeout(timeout),
      ).timeout(timeout);
    } catch (_) {
      throw const AppException('error_network');
    }
    switch (res.statusCode) {
      case 200:
        return res;
      case 401:
        throw const AppException('session_expired');
      case 404:
        throw const AppException('report_not_found');
      default:
        throw AppException(
          res.statusCode >= 500 ? 'error_server' : 'error_generic',
        );
    }
  }

  static Object? _json(http.Response res) {
    try {
      // bodyBytes: no charset in the answer, and Arabic names must be read as UTF-8
      return jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      throw const AppException('error_generic');
    }
  }

  @override
  Future<List<HealthReport>> reports() async {
    final data = _json(await _send('GET', '/me/reports'));
    if (data is! List) throw const AppException('error_generic');
    try {
      return [
        for (final r in data)
          if (r is Map<String, dynamic>) HealthReport.fromJson(r),
      ];
    } catch (_) {
      throw const AppException('error_generic');
    }
  }

  @override
  Future<Uint8List> pdf(String reportId, {String lang = 'en'}) async {
    final res = await _send(
      'GET',
      '/me/reports/${Uri.encodeComponent(reportId)}/pdf?lang=${lang == 'ar' ? 'ar' : 'en'}',
    );
    final bytes = res.bodyBytes;
    // never show something that is not a PDF as one
    if (bytes.length < 5 ||
        utf8.decode(bytes.sublist(0, 5), allowMalformed: true) != '%PDF-') {
      throw const AppException('error_generic');
    }
    return bytes;
  }
}
