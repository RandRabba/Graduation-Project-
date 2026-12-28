import 'dart:convert';
import 'dart:math';

import 'package:http/http.dart' as http;

import 'app_error.dart';

/// Where the GMP Backend (Generate My Plan, a SEPARATE backend from the System Backend) answers. Set per run, e.g.
/// `flutter run --dart-define=GMP_BACKEND_URL=http://10.0.2.2:8100`. The default suits a backend on this computer.
const kGmpBackendUrl = String.fromEnvironment(
  'GMP_BACKEND_URL',
  defaultValue: 'http://127.0.0.1:8100',
);

/// Durations the GMP Backend accepts.
const kGmpDurations = [7, 14, 30, 90];

/// One nutrient total: [lower] is certain; [upper] null means unknown (a missing value is never shown as 0).
class GmpNutrient {
  const GmpNutrient(this.lower, this.upper, this.exact);
  final double lower;
  final double? upper;
  final bool exact;

  static GmpNutrient? parse(Object? j) => j is Map
      ? GmpNutrient(
          (j['lower'] as num).toDouble(),
          (j['upper'] as num?)?.toDouble(),
          j['exact'] == true,
        )
      : null;
}

class GmpItem {
  const GmpItem({
    required this.foodRef,
    required this.nameEn,
    required this.nameAr,
    required this.amount,
    required this.unit,
    required this.portionOrigin,
  });
  final String foodRef, nameEn, unit, portionOrigin;
  final String? nameAr;
  final double amount;
}

class GmpMeal {
  const GmpMeal({
    required this.slotId,
    required this.mealType,
    required this.origin,
    required this.items,
    required this.totals,
    this.changeKind,
    this.nameEn,
    this.nameAr,
  });
  final String slotId, mealType, origin; // origin: preserved / modified / new
  final List<GmpItem> items;
  final Map<String, GmpNutrient> totals;
  final String? changeKind;
  // Display name of the meal's template, from the backend's pinned registry (null for the patient's own meals or
  // when the backend sends no names). nameAr is sent only for REVIEWED templates; otherwise the UI shows nameEn.
  final String? nameEn, nameAr;
}

class GmpDay {
  const GmpDay(this.index, this.date, this.meals, this.totals);
  final int index;
  final DateTime date;
  final List<GmpMeal> meals;
  final Map<String, GmpNutrient> totals;
}

class GmpPlan {
  const GmpPlan({
    required this.planId,
    required this.durationDays,
    required this.startDate,
    required this.endDate,
    required this.days,
    required this.disclaimers,
    required this.missing,
    required this.validated,
  });
  final String planId;
  final int durationDays;
  final DateTime startDate, endDate;
  final List<GmpDay> days;
  final List<String> disclaimers;
  final List<String> missing; // "field: effect"
  final bool validated;

  static Map<String, GmpNutrient> _totals(Object? j) => {
    if (j is Map)
      for (final e in j.entries)
        e.key as String: ?GmpNutrient.parse(e.value),
  };

  /// [mealNames] = the response's optional "meal_names" list (template_id + version -> name_en / name_ar).
  static GmpPlan parse(Map j, {Object? mealNames}) {
    final foods = (j['foods'] as Map?) ?? const {};
    final names = <String, Map>{
      if (mealNames is List)
        for (final n in mealNames)
          if (n is Map) '${n['template_id']}@${n['version']}': n,
    };
    final days = <GmpDay>[];
    for (final d in (j['days'] as List)) {
      final meals = <GmpMeal>[];
      for (final s in (d['slots'] as List)) {
        final m = s['meal'] as Map;
        final t = m['template'] as Map?;
        final name = t == null ? null : names['${t['template_id']}@${t['version']}'];
        meals.add(
          GmpMeal(
            slotId: s['slot_id'] as String,
            mealType: s['meal_type'] as String,
            origin: m['origin'] as String,
            changeKind: (m['change'] as Map?)?['kind'] as String?,
            nameEn: name?['name_en'] as String?,
            nameAr: name?['name_ar'] as String?,
            totals: _totals(m['totals']),
            items: [
              for (final it in (m['items'] as List))
                GmpItem(
                  foodRef: it['food_ref'] as String,
                  nameEn: (foods[it['food_ref']]?['name_en'] as String?) ?? it['food_ref'] as String,
                  nameAr: foods[it['food_ref']]?['name_ar'] as String?,
                  amount: (it['amount'] as num).toDouble(),
                  unit: it['unit'] as String,
                  portionOrigin: it['portion_origin'] as String,
                ),
            ],
          ),
        );
      }
      days.add(
        GmpDay(d['day_index'] as int, DateTime.parse(d['date'] as String), meals, _totals(d['totals'])),
      );
    }
    return GmpPlan(
      planId: j['plan_id'] as String,
      durationDays: j['duration_days'] as int,
      startDate: DateTime.parse(j['start_date'] as String),
      endDate: DateTime.parse(j['end_date'] as String),
      days: days,
      disclaimers: [for (final x in (j['disclaimers'] as List? ?? const [])) x as String],
      missing: [
        for (final x in (j['missing_information'] as List? ?? const []))
          '${x['field']}: ${x['effect']}',
      ],
      validated: (j['validation'] as Map?)?['passed'] == true,
    );
  }
}

class GmpRefusal {
  const GmpRefusal(this.stage, this.reasons, this.missing, [this.missingFields = const []]);
  final String stage;
  final List<({String code, String detail})> reasons;
  final List<String> missing;

  /// The field names of [missing] (for patient-facing labels; the raw texts are never shown).
  final List<String> missingFields;

  static GmpRefusal parse(Map j) => GmpRefusal(
    j['stage'] as String? ?? 'unknown',
    [
      for (final r in (j['reasons'] as List? ?? const []))
        (code: r['code'] as String, detail: r['detail'] as String? ?? ''),
    ],
    [
      for (final x in (j['missing_information'] as List? ?? const []))
        '${x['field']}: ${x['effect']}',
    ],
    [for (final x in (j['missing_information'] as List? ?? const [])) x['field'] as String],
  );
}

/// One input of the GMP patient assessment (the backend runs the ML assessment; the app only displays it).
class GmpAssessmentItem {
  const GmpAssessmentItem(this.field, this.requirement, this.status);
  final String field; // e.g. allergies, nutrition_targets, height
  final String requirement; // required / optional / not_used / undetermined
  final String status; // available / missing / invalid / contradictory / not_approved
}

/// The structured assessment of the patient's information for a plan request.
class GmpAssessment {
  const GmpAssessment({required this.proceed, required this.items, required this.blockingCodes,
      required this.warnings, required this.requirementApprovals});
  final bool proceed;
  final List<GmpAssessmentItem> items;
  final List<String> blockingCodes;
  final List<GmpAssessmentItem> warnings;

  /// Approval status of each listed requirement (approved / pending_approval / synthetic_test). Values are
  /// deliberately NOT exposed to the patient screen.
  final List<String> requirementApprovals;

  static GmpAssessmentItem _item(Object? x) {
    final m = x as Map;
    return GmpAssessmentItem(m['field'] as String, m['requirement'] as String, m['status'] as String);
  }

  static GmpAssessment parse(Map j) => GmpAssessment(
    proceed: j['proceed'] == true,
    items: [for (final x in (j['items'] as List? ?? const [])) _item(x)],
    blockingCodes: [
      for (final b in (j['blocking_issues'] as List? ?? const [])) (b as Map)['code'] as String,
    ],
    warnings: [for (final x in (j['warnings'] as List? ?? const [])) _item(x)],
    requirementApprovals: [
      for (final r in (j['requirements'] as List? ?? const [])) (r as Map)['approval_status'] as String,
    ],
  );
}

class GmpHold {
  const GmpHold(this.reason, this.setAt);
  final String reason;
  final DateTime? setAt;

  static GmpHold? parse(Object? j) => j is Map
      ? GmpHold(j['reason'] as String? ?? '', DateTime.tryParse(j['set_at'] as String? ?? ''))
      : null;
}

class GmpVersion {
  const GmpVersion(this.planId, this.number, this.status, this.trigger, this.start, this.end);
  final String planId, status, trigger;
  final int number;
  final DateTime start, end;

  static GmpVersion parse(Map j) => GmpVersion(
    j['plan_id'] as String,
    j['version_number'] as int,
    j['status'] as String,
    j['trigger'] as String,
    DateTime.parse(j['start_date'] as String),
    DateTime.parse(j['end_date'] as String),
  );
}

class GmpStatus {
  const GmpStatus(this.activePlanId, this.hold, this.doctorEvaluationRequired);
  final String? activePlanId;
  final GmpHold? hold;
  final bool doctorEvaluationRequired;
}

/// The result of a plan request. The backend owns every decision (validation, glucose classification, holds).
sealed class GmpRequestResult {
  const GmpRequestResult();
}

class GmpGenerated extends GmpRequestResult {
  const GmpGenerated(this.plan);
  final GmpPlan plan;
}

class GmpRefused extends GmpRequestResult {
  const GmpRefused(this.refusal, [this.assessment]);
  final GmpRefusal refusal;

  /// Present when the refusal was caused by the patient assessment.
  final GmpAssessment? assessment;
}

class GmpOnHold extends GmpRequestResult {
  const GmpOnHold(this.refusal, this.hold);
  final GmpRefusal? refusal;
  final GmpHold? hold;
}

class GmpRetryLater extends GmpRequestResult {
  const GmpRetryLater();
}

/// A new idempotency key for one plan request (reuse it when retrying the SAME request).
String newGmpRequestId([Random? random]) {
  final r = random ?? Random.secure();
  return 'app-${List.generate(16, (_) => r.nextInt(16).toRadixString(16)).join()}';
}

/// Client of the GMP Backend meal-plan API (Firebase ID token of the signed-in patient).
/// Failures are thrown as [AppException]s with a key of l10n.dart.
class GmpMealPlanService {
  GmpMealPlanService({
    required this.idToken,
    http.Client? client,
    String? baseUrl,
    this.timeout = const Duration(seconds: 60),
  }) : _client = client ?? http.Client(),
       baseUrl = baseUrl ?? kGmpBackendUrl;

  final Future<String?> Function() idToken;
  final String baseUrl;
  final Duration timeout;
  final http.Client _client;

  void close() => _client.close();

  Future<Map<String, String>> _headers() async {
    final String? token;
    try {
      token = await idToken();
    } catch (e) {
      throw AppException.of(e);
    }
    if (token == null) throw const AppException('session_expired');
    return {'Authorization': 'Bearer $token', 'Content-Type': 'application/json'};
  }

  Future<http.Response> _send(Future<http.Response> Function(Map<String, String>) call) async {
    final headers = await _headers();
    try {
      return await call(headers).timeout(timeout);
    } catch (_) {
      throw const AppException('error_network');
    }
  }

  static Map _json(http.Response res) {
    try {
      final d = jsonDecode(utf8.decode(res.bodyBytes));
      if (d is Map) return d;
    } catch (_) {}
    throw const AppException('error_generic');
  }

  static Never _fail(http.Response res) {
    if (res.statusCode == 401) throw const AppException('session_expired');
    throw AppException(res.statusCode >= 500 ? 'error_server' : 'error_generic');
  }

  Future<GmpRequestResult> requestPlan({
    required String requestId,
    required int durationDays,
    required DateTime startDate,
    required String timeZone,
  }) async {
    final res = await _send(
      (h) => _client.post(
        Uri.parse('$baseUrl/gmp/meal-plans'),
        headers: h,
        body: jsonEncode({
          'request_id': requestId,
          'duration_days': durationDays,
          'start_date': _date(startDate),
          'time_zone': timeZone,
        }),
      ),
    );
    switch (res.statusCode) {
      case 200:
      case 201:
        final j = _json(res);
        if (j['status'] == 'generated') return GmpGenerated(GmpPlan.parse(j['plan'] as Map, mealNames: j['meal_names']));
        if (j['status'] == 'refused') {
          final a = j['assessment'];
          return GmpRefused(GmpRefusal.parse(j['refusal'] as Map), a is Map ? GmpAssessment.parse(a) : null);
        }
        throw const AppException('error_generic');
      case 409:
        final j = _json(res);
        if (j['status'] == 'on_hold') {
          final r = j['refusal'];
          return GmpOnHold(r is Map ? GmpRefusal.parse(r) : null, GmpHold.parse(j['hold']));
        }
        throw const AppException('error_generic');
      case 422:
        final j = _json(res);
        final r = j['refusal'];
        if (r is Map) return GmpRefused(GmpRefusal.parse(r));
        throw const AppException('error_generic');
      case 503:
        return const GmpRetryLater();
      default:
        _fail(res);
    }
  }

  /// The active plan, or null when there is none.
  Future<GmpPlan?> activePlan() async {
    final res = await _send((h) => _client.get(Uri.parse('$baseUrl/gmp/meal-plans/active'), headers: h));
    if (res.statusCode == 404) return null;
    if (res.statusCode != 200) _fail(res);
    final j = _json(res);
    return GmpPlan.parse(j['plan'] as Map, mealNames: j['meal_names']);
  }

  Future<List<GmpVersion>> history() async {
    final res = await _send((h) => _client.get(Uri.parse('$baseUrl/gmp/meal-plans/history'), headers: h));
    if (res.statusCode != 200) _fail(res);
    return [for (final v in (_json(res)['versions'] as List? ?? const [])) GmpVersion.parse(v as Map)];
  }

  /// The ML assessment of the patient's current information for a plan of [durationDays] starting [startDate].
  Future<GmpAssessment> assessment({
    required int durationDays,
    required DateTime startDate,
    required String timeZone,
  }) async {
    final uri = Uri.parse('$baseUrl/gmp/meal-plans/assessment').replace(queryParameters: {
      'duration_days': '$durationDays',
      'start_date': _date(startDate),
      'time_zone': timeZone,
    });
    final res = await _send((h) => _client.get(uri, headers: h));
    if (res.statusCode != 200) _fail(res);
    final a = _json(res)['assessment'];
    if (a is! Map) throw const AppException('error_generic');
    return GmpAssessment.parse(a);
  }

  Future<GmpStatus> status() async {
    final res = await _send((h) => _client.get(Uri.parse('$baseUrl/gmp/meal-plans/status'), headers: h));
    if (res.statusCode != 200) _fail(res);
    final j = _json(res);
    return GmpStatus(
      j['active_plan_id'] as String?,
      GmpHold.parse(j['hold']),
      j['doctor_evaluation_required'] == true,
    );
  }

  static String _date(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
}
