import 'dart:convert';

import 'package:http/http.dart' as http;

import 'app_error.dart';

/// Where the DMS backend (`backend/`, FastAPI) answers. Set it per run, for example for the
/// Android emulator: `flutter run --dart-define=BACKEND_URL=http://10.0.2.2:8000/api/v1`.
/// On Chrome the default works when the backend runs on the same computer.
const kBackendUrl = String.fromEnvironment(
  'BACKEND_URL',
  defaultValue: 'http://127.0.0.1:8000/api/v1',
);

/// The backend's 409 `detail` when a valid code belongs to another doctor than the patient's
/// (`ALREADY_LINKED_TO_ANOTHER_DOCTOR` in backend/app/services/patient_links.py).
const kAlreadyLinkedToAnotherDoctor = 'already_linked_to_another_doctor';

/// The characters of a link code (no 0, O, 1, I or L: they look alike).
const _codeChars = '23456789ABCDEFGHJKMNPQRSTUVWXYZ';

/// A link code as the backend stores it (`DMS-2345-6789-AB`), from whatever was typed:
/// capital letters, spaces and dashes do not matter. Null when it cannot be a code.
///
/// Checking here means a typo costs no attempt: the backend stops an account after a few
/// wrong codes.
String? normalizeLinkCode(String text) {
  final letters = text.toUpperCase().replaceAll(RegExp(r'[^A-Z0-9]'), '');
  if (letters.length != 13 || !letters.startsWith('DMS')) return null;
  final body = letters.substring(3);
  for (var i = 0; i < body.length; i++) {
    if (!_codeChars.contains(body[i])) return null;
  }
  return 'DMS-${body.substring(0, 4)}-${body.substring(4, 8)}-${body.substring(8)}';
}

/// What the backend answers when a code is accepted.
class LinkResult {
  const LinkResult({required this.doctorName, required this.alreadyLinked});

  /// The doctor's name; empty when the doctor has none on file.
  final String doctorName;

  /// True when the patient was already this doctor's patient.
  final bool alreadyLinked;
}

/// Links this patient to a doctor with the one-time code the doctor made in the dashboard.
///
/// `POST {baseUrl}/link-codes/redeem` with the patient's Firebase ID token. The patient app
/// otherwise talks to Firestore directly; this is the one call that needs the backend,
/// because the doctor's list of patients is not readable by apps (see `firebase/README.md`).
/// Failures are thrown as [AppException]s with a key of l10n.dart.
class DoctorLinkService {
  DoctorLinkService({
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

  Future<LinkResult> redeem(String typed) async {
    final code = normalizeLinkCode(typed);
    if (code == null) throw const AppException('err_code_format');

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
          .post(
            Uri.parse('$baseUrl/link-codes/redeem'),
            headers: {
              'Authorization': 'Bearer $token',
              'Content-Type': 'application/json',
            },
            body: jsonEncode({'code': code}),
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
      case 404: // wrong, used or cancelled: the server does not say which
      case 422:
        throw const AppException('err_code_invalid');
      case 429:
        throw const AppException('err_code_many');
      case 409 when _detail(res) == kAlreadyLinkedToAnotherDoctor:
        // a valid code, but the patient has another doctor: one doctor per patient
        throw const AppException('err_link_other_doctor');
      default:
        throw AppException(
          res.statusCode >= 500 ? 'error_server' : 'error_generic',
        );
    }
  }

  /// Ends the link with the doctor: `POST {baseUrl}/me/doctor/unlink` with the patient's Firebase ID token.
  ///
  /// The backend deletes the link and marks the conversation `unlinkedAt`; the conversation, its messages and its
  /// prescriptions stay readable as history. Calling it again, or without a doctor, also succeeds. Returns how many
  /// links were removed. Failures are thrown as [AppException]s, mapped like [redeem].
  Future<int> unlink() async {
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
          .post(
            Uri.parse('$baseUrl/me/doctor/unlink'),
            headers: {'Authorization': 'Bearer $token'},
          )
          .timeout(timeout);
    } catch (_) {
      throw const AppException('error_network');
    }

    switch (res.statusCode) {
      case 200:
        final data = _json(res);
        final n = data is Map ? data['unlinked'] : null;
        return n is int ? n : 0;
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

  /// The `detail` code of an error answer, or null.
  static String? _detail(http.Response res) {
    final data = _json(res);
    final detail = data is Map ? data['detail'] : null;
    return detail is String ? detail : null;
  }

  static LinkResult _parse(http.Response res) {
    Object? data;
    try {
      // bodyBytes: the JSON has no charset, and an Arabic name must be read as UTF-8
      data = jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      data = null;
    }
    if (data is! Map) throw const AppException('error_generic');
    final name = data['doctorName'];
    return LinkResult(
      doctorName: name is String ? name.trim() : '',
      alreadyLinked: data['alreadyLinked'] == true,
    );
  }
}
