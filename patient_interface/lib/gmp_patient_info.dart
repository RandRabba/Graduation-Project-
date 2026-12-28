import 'dart:convert';

import 'package:http/http.dart' as http;

import 'app_error.dart';
import 'doctor_link.dart' show kBackendUrl;

/// Patient information that GMP (Generate My Plan) needs: allergies, dietary restrictions, sex, height and weight,
/// plus read-only views of the diabetes type and the nutrition targets.
///
/// Everything goes through the System Backend (`backend/app/api/v1/patient_info.py`, Phase 10B) with the patient's
/// Firebase ID token. The records live in `patients/{uid}/gmpPatientInfo`, `gmpMeasurements` and
/// `gmpNutritionTargets`, which Firestore rules deny to every client, so this app never reads or writes them
/// directly. The backend records who supplied each value and when; the app never sends that.

// ----------------------------------------------------------------------------------------------- supported codes
// Exactly the codes the backend accepts (backend/app/schemas/patient_info.py). test/gmp_patient_info_test.dart
// compares these lists with that file, so they cannot drift apart.

/// The 14 allergen groups (EU Regulation 1169/2011 Annex II) the backend accepts.
const kAllergenCodes = [
  'cereals_containing_gluten',
  'crustaceans',
  'eggs',
  'fish',
  'peanuts',
  'soybeans',
  'milk',
  'tree_nuts',
  'celery',
  'mustard',
  'sesame',
  'sulphites',
  'lupin',
  'molluscs',
];

/// The 4 dietary restrictions the backend accepts.
const kRestrictionCodes = ['vegetarian', 'vegan', 'gluten_free', 'lactose_free'];

/// Whether a restriction is a personal preference or medically required: the patient must choose (no default).
const kRestrictionKinds = ['preference', 'medical'];

/// Exactly the backend's values; 'declined' = the person chose not to say.
const kSexValues = ['female', 'male', 'declined'];

/// Units are fixed by the backend (it refuses others and never converts).
const kMeasurementUnits = {'height': 'cm', 'weight': 'kg'};

/// The backend's own value limits for a measurement (0 < value <= 500). No clinical range is applied here.
const kMeasurementMax = 500.0;

/// Free-text limits of the backend.
const kDetailsMaxLength = 300;
const kOtherMaxLength = 100;
const kOtherMaxCount = 20;

// ------------------------------------------------------------------------------------------------------ records

/// One stored section (allergies, dietary restrictions or sex) with the provenance the backend recorded.
class PiSection {
  const PiSection({
    required this.data,
    required this.suppliedByRole,
    required this.suppliedAt,
    required this.reviewStatus,
    required this.reviewedAt,
  });

  /// The content as stored (the same shape as the request).
  final Map<String, Object?> data;

  /// 'patient' or 'clinician'.
  final String suppliedByRole;
  final DateTime? suppliedAt;

  /// 'patient_reported' (not reviewed), 'clinician_entered' or 'clinician_reviewed'.
  final String reviewStatus;
  final DateTime? reviewedAt;

  static PiSection? parse(Object? j) {
    if (j is! Map) return null;
    final data = j['data'];
    final status = j['review_status'];
    if (data is! Map || status is! String) return null;
    return PiSection(
      data: data.cast<String, Object?>(),
      suppliedByRole: j['supplied_by_role'] is String ? j['supplied_by_role'] as String : '',
      suppliedAt: _dateTime(j['supplied_at']),
      reviewStatus: status,
      reviewedAt: _dateTime(j['reviewed_at']),
    );
  }

  bool get confirmedNone => data['confirmed_none'] == true;

  List<Map<String, Object?>> list(String key) => [
    for (final x in (data[key] as List? ?? const []))
      if (x is Map) x.cast<String, Object?>(),
  ];

  List<String> strings(String key) => [
    for (final x in (data[key] as List? ?? const []))
      if (x is String) x,
  ];
}

/// One height or weight measurement.
class PiMeasurement {
  const PiMeasurement({
    required this.kind,
    required this.value,
    required this.unit,
    required this.measuredOn,
    required this.recordedByRole,
    required this.recordedAt,
  });

  final String kind, unit;
  final double value;
  final DateTime measuredOn;

  /// 'patient' or 'clinician'.
  final String recordedByRole;
  final DateTime? recordedAt;

  static PiMeasurement? parse(Object? j) {
    if (j is! Map) return null;
    final kind = j['kind'], value = j['value'], unit = j['unit'], on = j['measured_on'];
    if (kind is! String || value is! num || unit is! String || on is! String) return null;
    final measuredOn = DateTime.tryParse(on);
    if (measuredOn == null) return null;
    return PiMeasurement(
      kind: kind,
      value: value.toDouble(),
      unit: unit,
      measuredOn: measuredOn,
      recordedByRole: j['recorded_by_role'] is String ? j['recorded_by_role'] as String : '',
      recordedAt: _dateTime(j['recorded_at']),
    );
  }
}

/// What GMP would receive for a field (`gmp_view` of the backend): status provided / unknown / not_collected and
/// its source (for example 'patient_reported_unreviewed' or 'conflict_patient_vs_doctor').
class PiGmpField {
  const PiGmpField(this.status, this.source);
  final String status;
  final String? source;

  static PiGmpField parse(Object? j) => j is Map
      ? PiGmpField(j['status'] is String ? j['status'] as String : 'unknown', j['source'] as String?)
      : const PiGmpField('unknown', null);
}

/// The two diabetes-type sources exactly as the backend reports them (raw values; nothing is chosen here).
class PiDiabetesType {
  const PiDiabetesType({required this.field, this.patientReported, this.doctorConfirmed});
  final PiGmpField field;

  /// The patient's own answer (Profile > Personal information), as stored.
  final String? patientReported;

  /// The type in the latest consultation of a linked doctor, as stored.
  final String? doctorConfirmed;
}

/// The nutrition-target set GMP would use (entered and approved by the care team; read only for the patient).
class PiTargets {
  const PiTargets({required this.status, this.approvedAt, this.submittedAt});

  /// 'approved' or 'pending_approval' (the backend never returns drafts or rejected sets here).
  final String status;
  final DateTime? approvedAt, submittedAt;

  static PiTargets? parse(Object? j) {
    if (j is! Map || j['status'] is! String) return null;
    return PiTargets(
      status: j['status'] as String,
      approvedAt: _dateTime(j['approved_at']),
      submittedAt: _dateTime(j['submitted_at']),
    );
  }
}

/// Everything the patient-information screen shows.
class PatientInfo {
  const PatientInfo({
    required this.allergies,
    required this.restrictions,
    required this.sex,
    required this.measurements,
    required this.gmp,
    required this.diabetesType,
    required this.targets,
  });

  /// Null = never answered (missing stays missing).
  final PiSection? allergies, restrictions, sex;
  final List<PiMeasurement> measurements;

  /// The backend's gmp_view: field name -> what GMP would receive.
  final Map<String, PiGmpField> gmp;
  final PiDiabetesType diabetesType;
  final PiTargets? targets;

  PiGmpField gmpField(String name) => gmp[name] ?? const PiGmpField('unknown', null);

  /// The measurement GMP uses: the latest measured_on, then the latest recorded_at (the backend's own rule).
  PiMeasurement? latest(String kind) {
    PiMeasurement? best;
    for (final m in measurements.where((m) => m.kind == kind)) {
      if (best == null) {
        best = m;
        continue;
      }
      final byDay = m.measuredOn.compareTo(best.measuredOn);
      final byRecorded = (m.recordedAt ?? DateTime(0)).compareTo(best.recordedAt ?? DateTime(0));
      if (byDay > 0 || (byDay == 0 && byRecorded > 0)) best = m;
    }
    return best;
  }

  static PatientInfo parse(Map info, Map? targets) {
    final sections = info['sections'] is Map ? info['sections'] as Map : const {};
    final view = info['gmp_view'] is Map ? info['gmp_view'] as Map : const {};
    final dt = view['diabetes_type'] is Map ? view['diabetes_type'] as Map : const {};
    final sources = dt['sources'] is Map ? dt['sources'] as Map : const {};
    String? text(Object? v) => v is String && v.trim().isNotEmpty ? v.trim() : null;
    return PatientInfo(
      allergies: PiSection.parse(sections['allergies']),
      restrictions: PiSection.parse(sections['dietary_restrictions']),
      sex: PiSection.parse(sections['sex']),
      measurements: [
        for (final m in (info['measurements'] as List? ?? const [])) ?PiMeasurement.parse(m),
      ],
      gmp: {for (final e in view.entries) e.key as String: PiGmpField.parse(e.value)},
      diabetesType: PiDiabetesType(
        field: PiGmpField.parse(dt),
        patientReported: text(sources['patient_reported']),
        doctorConfirmed: text(sources['doctor_confirmed']),
      ),
      targets: PiTargets.parse(targets?['current']),
    );
  }
}

DateTime? _dateTime(Object? v) => v is String ? DateTime.tryParse(v)?.toLocal() : null;

String _date(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

// ------------------------------------------------------------------------------------------------------ service

/// Talks to the System Backend for the signed-in patient. Failures are thrown as [AppException]s with a key of
/// l10n.dart: session_expired (401), pi_err_forbidden (403: not a patient account), pi_err_invalid (422: the backend
/// refused the values), error_server (5xx), error_network, error_generic.
class PatientInfoService {
  PatientInfoService({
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

  /// The patient's records, what GMP would receive, and the current nutrition-target set (if any).
  Future<PatientInfo> load() async {
    final results = await Future.wait([
      _send('GET', '/me/patient-info'),
      _send('GET', '/me/nutrition-targets'),
    ]);
    final info = results[0], targets = results[1];
    if (info is! Map) throw const AppException('error_generic');
    return PatientInfo.parse(info, targets is Map ? targets : null);
  }

  /// No known allergies (explicitly confirmed), or at least one allergy. An empty answer is refused here and by the
  /// backend: it never means "none".
  Future<void> saveAllergies({
    required bool confirmedNone,
    List<({String code, String details})> allergens = const [],
    List<String> other = const [],
  }) async {
    if (confirmedNone == (allergens.isNotEmpty || other.isNotEmpty)) throw const AppException('pi_err_choose');
    await _send('PUT', '/me/patient-info/allergies', {
      'confirmed_none': confirmedNone,
      'allergens': [
        for (final a in allergens) {'code': a.code, 'details': a.details},
      ],
      'other_allergies': other,
    });
  }

  Future<void> saveRestrictions({
    required bool confirmedNone,
    List<({String code, String kind, String details})> restrictions = const [],
    List<String> other = const [],
  }) async {
    if (confirmedNone == (restrictions.isNotEmpty || other.isNotEmpty)) throw const AppException('pi_err_choose');
    await _send('PUT', '/me/patient-info/dietary-restrictions', {
      'confirmed_none': confirmedNone,
      'restrictions': [
        for (final r in restrictions) {'code': r.code, 'kind': r.kind, 'details': r.details},
      ],
      'other_restrictions': other,
    });
  }

  Future<void> saveSex(String value) async {
    if (!kSexValues.contains(value)) throw const AppException('pi_err_choose');
    await _send('PUT', '/me/patient-info/sex', {'value': value});
  }

  /// Height in cm or weight in kg, with the day it was measured (never in the future).
  Future<void> addMeasurement({required String kind, required double value, required DateTime measuredOn}) async {
    final unit = kMeasurementUnits[kind];
    if (unit == null) throw const AppException('error_generic');
    await _send('POST', '/me/patient-info/measurements', {
      'kind': kind,
      'value': value,
      'unit': unit,
      'measured_on': _date(measuredOn),
    });
  }

  Future<Object?> _send(String method, String path, [Map<String, Object?>? body]) async {
    final String? token;
    try {
      token = await idToken();
    } catch (e) {
      throw AppException.of(e);
    }
    if (token == null) throw const AppException('session_expired');
    final headers = {'Authorization': 'Bearer $token', 'Content-Type': 'application/json'};
    final uri = Uri.parse('$baseUrl$path');
    final http.Response res;
    try {
      res = await switch (method) {
        'PUT' => _client.put(uri, headers: headers, body: jsonEncode(body)),
        'POST' => _client.post(uri, headers: headers, body: jsonEncode(body)),
        _ => _client.get(uri, headers: headers),
      }.timeout(timeout);
    } catch (_) {
      throw const AppException('error_network');
    }
    switch (res.statusCode) {
      case 200:
      case 201:
        try {
          // bodyBytes: the JSON has no charset; Arabic text must be read as UTF-8
          return jsonDecode(utf8.decode(res.bodyBytes));
        } catch (_) {
          throw const AppException('error_generic');
        }
      case 401:
        throw const AppException('session_expired');
      case 403:
        throw const AppException('pi_err_forbidden');
      case 422:
        throw const AppException('pi_err_invalid');
      default:
        throw AppException(res.statusCode >= 500 ? 'error_server' : 'error_generic');
    }
  }
}

/// A typed measurement: Latin or Arabic-Indic digits, '.', ',' or the Arabic decimal separator. Null when it is not
/// a number in the backend's range (0 < value <= 500); no clinical range is applied.
double? parseMeasurement(String text) {
  const arabic = '٠١٢٣٤٥٦٧٨٩';
  var t = text.trim();
  for (var i = 0; i < 10; i++) {
    t = t.replaceAll(arabic[i], '$i');
  }
  t = t.replaceAll('٫', '.').replaceAll(',', '.');
  if (!RegExp(r'^\d+(\.\d+)?$').hasMatch(t)) return null;
  final v = double.tryParse(t);
  if (v == null || v <= 0 || v > kMeasurementMax) return null;
  return v;
}

/// The diabetes-type code of a raw stored value (the backend's own mapping), or null when it is not recognised.
String? diabetesTypeCode(String? raw) {
  if (raw == null) return null;
  const map = {
    'type1': 'type1',
    'type 1': 'type1',
    'type2': 'type2',
    'type 2': 'type2',
    'gestational': 'gestational',
    'prediabetes': 'prediabetes',
    'other': 'other',
  };
  return map[raw.trim().toLowerCase()];
}
