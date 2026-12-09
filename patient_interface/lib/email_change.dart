import 'dart:convert';

import 'package:http/http.dart' as http;

import 'app_error.dart';
import 'doctor_link.dart' show kBackendUrl;

/// The email check of the profile form, like the backend's (no "/": an email is a
/// document id in `links/{email}`).
final kEmailPattern = RegExp(r'^[^@\s/]+@[^@\s/]+\.[^@\s/]+$');

/// What the backend answers when the email was changed.
typedef EmailChangeResult = ({String email, String token});

/// Changes the signed-in patient's email at once, through the DMS backend.
///
/// `PUT {baseUrl}/me/email` with the patient's Firebase ID token, like [DoctorLinkService].
/// The backend changes the sign-in email (Firebase Authentication) and the profile together
/// and answers with a custom token to sign in with, so the session goes on. Failures are
/// thrown as [AppException]s with a key of l10n.dart.
class EmailChangeService {
  EmailChangeService({
    required this.idToken,
    http.Client? client,
    String? baseUrl,
    this.timeout = const Duration(seconds: 15),
  }) : _client = client ?? http.Client(),
       baseUrl = baseUrl ?? kBackendUrl;

  /// A valid Firebase ID token of the signed-in patient, or null when signed out.
  final Future<String?> Function() idToken;
  final String baseUrl;
  final Duration timeout;
  final http.Client _client;

  void close() => _client.close();

  Future<EmailChangeResult> change(String email) async {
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
            Uri.parse('$baseUrl/me/email'),
            headers: {
              'Authorization': 'Bearer $token',
              'Content-Type': 'application/json',
            },
            body: jsonEncode({'email': email}),
          )
          .timeout(timeout);
    } catch (_) {
      // no connection, the server is off, or it took too long
      throw const AppException('error_network');
    }

    switch (res.statusCode) {
      case 200:
        return _parse(res);
      case 401:
        throw const AppException('session_expired');
      case 409:
        throw AppException(
          _detail(res) == 'email_caregiver'
              ? 'err_email_caregiver'
              : 'err_email_taken',
        );
      case 422:
        throw const AppException('v_email');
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

  static String? _detail(http.Response res) {
    final data = _json(res);
    return data is Map && data['detail'] is String ? data['detail'] : null;
  }

  static EmailChangeResult _parse(http.Response res) {
    final data = _json(res);
    if (data is! Map) throw const AppException('error_generic');
    final email = data['email'], token = data['token'];
    if (email is! String || token is! String || token.isEmpty) {
      throw const AppException('error_generic');
    }
    return (email: email, token: token);
  }
}
