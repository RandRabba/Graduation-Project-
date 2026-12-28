import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/gmp_meal_plan.dart';
import 'package:patient_interface/gmp_meal_plan_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

// SYNTHETIC test data only: a fake GMP Backend answering through MockClient. No real backend or patient data.

http.Response jsonResponse(int status, Object body) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

Map<String, Object?> nutrient(double v) => {'lower': v, 'upper': v, 'exact': true};

Map<String, Object?> planJson(String id, int days, {String origin = 'new'}) => {
  'plan_id': id,
  'duration_days': days,
  'start_date': '2027-01-04',
  'end_date': DateTime(2027, 1, 4).add(Duration(days: days - 1)).toIso8601String().substring(0, 10),
  'foods': {
    'synthetic_test:EGG': {'name_en': 'Test egg', 'name_ar': 'بيض تجريبي'},
  },
  'days': [
    for (var i = 1; i <= days; i++)
      {
        'day_index': i,
        'date': DateTime(2027, 1, 3 + i).toIso8601String().substring(0, 10),
        'totals': {'energy_kcal': nutrient(1500), 'carbohydrate_g': nutrient(160)},
        'slots': [
          for (final s in ['breakfast', 'lunch', 'dinner'])
            {
              'slot_id': s,
              'meal_type': s,
              'meal': {
                'origin': s == 'breakfast' ? origin : 'new',
                'change': null,
                'totals': {
                  'energy_kcal': nutrient(500),
                  'carbohydrate_g': {'lower': 50.0, 'upper': null, 'exact': false},
                },
                'items': [
                  {'food_ref': 'synthetic_test:EGG', 'amount': 100.0, 'unit': 'g', 'portion_origin': 'template'},
                ],
              },
            },
        ],
      },
  ],
  'disclaimers': ['SYNTHETIC TEST PLAN.'],
  'missing_information': [],
  'validation': {'passed': true},
};

Map<String, Object?> version(String id, int n, String status, {String trigger = 'patient_request'}) => {
  'plan_id': id,
  'version_number': n,
  'status': status,
  'trigger': trigger,
  'start_date': '2027-01-04',
  'end_date': '2027-01-10',
};

/// A tiny fake GMP Backend.
class FakeGmp {
  Map<String, Object?>? active;
  List<Map<String, Object?>>? mealNames; // the optional "meal_names" of plan responses
  List<Map<String, Object?>> versions = [];
  bool hold = false;
  http.Response Function(Map body)? onRequest;
  http.Response Function(Map<String, String> query)? onAssess;
  final requests = <Map>[];
  final assessQueries = <Map<String, String>>[];

  MockClient get client => MockClient((req) async {
    expect(req.headers['Authorization'], 'Bearer test-token');
    final path = req.url.path;
    if (req.method == 'GET' && path == '/gmp/meal-plans/status') {
      return jsonResponse(200, {
        'active_plan_id': active?['plan_id'],
        'hold': hold ? {'reason': 'critical_after_regeneration', 'set_at': '2027-01-03T08:00:00Z'} : null,
        'doctor_evaluation_required': hold,
      });
    }
    if (req.method == 'GET' && path == '/gmp/meal-plans/active') {
      return active == null ? jsonResponse(404, {'detail': 'No active meal plan'}) : jsonResponse(200, {'plan': active, 'meal_names': ?mealNames});
    }
    if (req.method == 'GET' && path == '/gmp/meal-plans/history') {
      return jsonResponse(200, {'versions': versions});
    }
    if (req.method == 'GET' && path == '/gmp/meal-plans/assessment' && onAssess != null) {
      assessQueries.add(req.url.queryParameters);
      return onAssess!(req.url.queryParameters);
    }
    if (req.method == 'POST' && path == '/gmp/meal-plans') {
      final body = jsonDecode(req.body) as Map;
      requests.add(body);
      return onRequest!(body);
    }
    return jsonResponse(404, {});
  });
}

GmpMealPlanService service(FakeGmp gmp) =>
    GmpMealPlanService(idToken: () async => 'test-token', client: gmp.client, baseUrl: 'http://gmp.test');

Widget app(FakeGmp gmp, {Locale locale = const Locale('en')}) => MaterialApp(
  theme: buildTheme(Brightness.light),
  locale: locale,
  supportedLocales: L10n.supported,
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: GmpMealPlanScreen(
    service: service(gmp),
    timeZone: () async => 'Asia/Bahrain',
    today: () => DateTime(2027, 1, 4),
  ),
);

Map<String, Object?> assessItem(String field, String requirement, String status) =>
    {'field': field, 'requirement': requirement, 'status': status, 'detail': 'TECHNICAL DETAIL $field'};

/// A synthetic assessment in the GMP Backend's JSON shape (the ML NutritionalAssessment).
Map<String, Object?> assessmentJson({
  required bool proceed,
  List<Map<String, Object?>> items = const [],
  List<String> blocking = const [],
  List<Map<String, Object?>> warnings = const [],
}) => {
  'assessment_version': '1.0.0',
  'patient_id': 'synthetic-patient',
  'proceed': proceed,
  'items': items,
  'requirements': [],
  'targeted_nutrients': [],
  'refusal_reasons': [for (final c in blocking) {'code': c, 'detail': 'TECHNICAL DETAIL $c', 'field': null}],
  'blocking_issues': [for (final c in blocking) {'code': c, 'detail': 'TECHNICAL DETAIL $c', 'field': null}],
  'warnings': warnings,
};

Matcher failsWith(String key) => throwsA(isA<AppException>().having((e) => e.key, 'key', key));

void main() {
  group('GmpMealPlanService', () {
    test('parses a generated plan, keeping unknown values unknown', () async {
      final gmp = FakeGmp()..onRequest = (_) => jsonResponse(201, {'status': 'generated', 'plan': planJson('p1', 7)});
      final r = await service(gmp).requestPlan(
        requestId: 'app-0123456789abcdef',
        durationDays: 7,
        startDate: DateTime(2027, 1, 4),
        timeZone: 'Asia/Bahrain',
      );
      expect(r, isA<GmpGenerated>());
      final plan = (r as GmpGenerated).plan;
      expect(plan.days, hasLength(7));
      expect(plan.days.first.meals.first.items.first.nameAr, 'بيض تجريبي');
      expect(plan.days.first.meals.first.totals['carbohydrate_g']!.upper, isNull);
      expect(gmp.requests.single, {
        'request_id': 'app-0123456789abcdef',
        'duration_days': 7,
        'start_date': '2027-01-04',
        'time_zone': 'Asia/Bahrain',
      });
    });

    test('maps refusals, holds, retryable failures and errors', () async {
      final gmp = FakeGmp();
      Future<GmpRequestResult> call() => service(gmp).requestPlan(
        requestId: 'app-0000000000000000',
        durationDays: 14,
        startDate: DateTime(2027, 1, 4),
        timeZone: 'Asia/Bahrain',
      );
      gmp.onRequest = (_) => jsonResponse(200, {
        'status': 'refused',
        'refusal': {
          'stage': 'eligibility',
          'reasons': [
            {'code': 'allergy_information_missing', 'detail': 'allergy information is not_collected'},
          ],
          'missing_information': [],
        },
      });
      expect(await call(), isA<GmpRefused>());
      gmp.onRequest = (_) => jsonResponse(409, {'status': 'on_hold', 'refusal': null, 'hold': null});
      expect(await call(), isA<GmpOnHold>());
      gmp.onRequest = (_) => jsonResponse(503, {'status': 'retry_later'});
      expect(await call(), isA<GmpRetryLater>());
      gmp.onRequest = (_) => jsonResponse(401, {});
      expect(call(), failsWith('session_expired'));
    });

    test('no token means the session ended; no connection is a network error', () async {
      final noToken = GmpMealPlanService(idToken: () async => null, client: FakeGmp().client, baseUrl: 'http://x');
      expect(noToken.activePlan(), failsWith('session_expired'));
      final offline = GmpMealPlanService(
        idToken: () async => 'test-token',
        client: MockClient((_) async => throw Exception('offline')),
        baseUrl: 'http://x',
      );
      expect(offline.activePlan(), failsWith('error_network'));
    });

    test('parses the assessment endpoint and a refusal that carries an assessment', () async {
      final gmp = FakeGmp()
        ..onAssess = (_) => jsonResponse(200, {
          'status': 'assessed',
          'assessment': assessmentJson(
            proceed: false,
            items: [assessItem('allergies', 'required', 'missing'), assessItem('height', 'optional', 'missing')],
            blocking: ['allergy_information_missing'],
            warnings: [assessItem('height', 'optional', 'missing')],
          ),
        });
      final a = await service(gmp).assessment(durationDays: 30, startDate: DateTime(2027, 1, 4), timeZone: 'Asia/Bahrain');
      expect(a.proceed, isFalse);
      expect(a.blockingCodes, ['allergy_information_missing']);
      expect(a.items.first.field, 'allergies');
      expect(a.warnings.single.field, 'height');
      expect(gmp.assessQueries.single['duration_days'], '30');

      gmp.onAssess = (_) => jsonResponse(503, {'status': 'retry_later', 'kind': 'source_unavailable'});
      expect(service(gmp).assessment(durationDays: 7, startDate: DateTime(2027, 1, 4), timeZone: 'UTC'),
          throwsA(isA<AppException>()));
      gmp.onAssess = (_) => jsonResponse(401, {});
      expect(service(gmp).assessment(durationDays: 7, startDate: DateTime(2027, 1, 4), timeZone: 'UTC'),
          failsWith('session_expired'));

      gmp.onRequest = (_) => jsonResponse(200, {
        'status': 'refused',
        'refusal': {
          'stage': 'eligibility',
          'reasons': [{'code': 'allergy_information_missing', 'detail': 'x'}],
          'missing_information': [{'field': 'height', 'effect': 'not used'}],
        },
        'assessment': assessmentJson(proceed: false, blocking: ['allergy_information_missing']),
      });
      final r = await service(gmp).requestPlan(
        requestId: 'app-0000000000000001', durationDays: 7, startDate: DateTime(2027, 1, 4), timeZone: 'UTC');
      expect((r as GmpRefused).assessment!.proceed, isFalse);
      expect(r.refusal.missingFields, ['height']);
    });

    test('request ids are idempotency keys of the right shape', () {
      expect(newGmpRequestId(), matches(RegExp(r'^app-[0-9a-f]{16}$')));
    });
  });

  group('GmpMealPlanScreen', () {
    testWidgets('choose a duration, generate, and see the plan day by day', (tester) async {
      final gmp = FakeGmp();
      gmp.onRequest = (body) {
        final id = 'mp-${body['request_id']}';
        gmp.active = planJson(id, body['duration_days'] as int, origin: 'preserved');
        gmp.versions = [version(id, 1, 'active')];
        return jsonResponse(201, {'status': 'generated', 'plan': gmp.active});
      };
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      expect(find.text('No meal plan yet'), findsOneWidget);
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(gmp.requests, isEmpty); // disabled until a duration is chosen

      await tester.tap(find.byKey(const Key('gmp_duration_14')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(gmp.requests.single['duration_days'], 14);
      expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
      expect(find.text('Your meal'), findsOneWidget); // preserved breakfast
      expect(find.text('Checked'), findsOneWidget);
      expect(find.byKey(const Key('gmp_meal_lunch')), findsOneWidget);
      expect(find.textContaining('≥ 50 g'), findsWidgets); // unknown upper bound, never shown as exact
      await tester.tap(find.byKey(const Key('gmp_day_1')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_day_total')), findsOneWidget);
    });

    testWidgets('a refusal is shown with its reasons and never as a plan', (tester) async {
      final gmp = FakeGmp()
        ..onRequest = (_) => jsonResponse(200, {
          'status': 'refused',
          'refusal': {
            'stage': 'targets',
            'reasons': [
              {'code': 'targets_missing', 'detail': 'nutritional targets are not_collected; never defaulted'},
            ],
            'missing_information': [
              {'field': 'height', 'effect': 'not used'},
            ],
          },
        });
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_refusal')), findsOneWidget);
      // a friendly, code-mapped message; the backend's technical detail is never shown
      expect(find.text('• Some required information is missing.'), findsOneWidget);
      expect(find.textContaining('never defaulted'), findsNothing);
      expect(find.textContaining('not_collected'), findsNothing);
      expect(find.text('• Also not provided (this does not block your plan): height.'), findsOneWidget);
      expect(find.byKey(const Key('gmp_plan')), findsNothing);
    });

    testWidgets('sufficient information: the assessment says so and generation is allowed', (tester) async {
      final gmp = FakeGmp()
        ..onAssess = (_) => jsonResponse(200, {
          'status': 'assessed',
          'assessment': assessmentJson(
            proceed: true,
            items: [assessItem('allergies', 'required', 'available'), assessItem('height', 'optional', 'missing')],
            warnings: [assessItem('height', 'optional', 'missing')],
          ),
        });
      gmp.onRequest = (_) => jsonResponse(201, {'status': 'generated', 'plan': planJson('p1', 7)});
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pumpAndSettle();
      expect(gmp.assessQueries.single, {'duration_days': '7', 'start_date': '2027-01-04', 'time_zone': 'Asia/Bahrain'});
      expect(find.byKey(const Key('gmp_assessment_ok')), findsOneWidget);
      expect(find.text('Your information is sufficient to generate this meal plan.'), findsOneWidget);
      expect(find.text('Also not provided (this does not block your plan): height.'), findsOneWidget);
      expect(find.textContaining('TECHNICAL DETAIL'), findsNothing);
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(gmp.requests, hasLength(1));
      expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
    });

    testWidgets('missing required information blocks generation and names what is missing', (tester) async {
      final gmp = FakeGmp()
        ..onAssess = (_) => jsonResponse(200, {
          'status': 'assessed',
          'assessment': assessmentJson(
            proceed: false,
            items: [
              assessItem('allergies', 'required', 'missing'),
              assessItem('diabetes_type', 'required', 'available'),
              assessItem('nutrition_targets', 'required', 'missing'),
            ],
            blocking: ['allergy_information_missing', 'targets_missing'],
          ),
        });
      gmp.onRequest = (_) => jsonResponse(201, {'status': 'generated', 'plan': planJson('p1', 7)});
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_14')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_assessment_blocked')), findsOneWidget);
      expect(find.text('• Required information is missing: allergies, nutrition targets.'), findsOneWidget);
      expect(find.text('• Some required information is missing.'), findsNothing); // no duplicate generic line
      expect(find.textContaining('TECHNICAL DETAIL'), findsNothing);
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(gmp.requests, isEmpty); // the backend said proceed=false
    });

    testWidgets('targets and rules awaiting approval are never shown as approved', (tester) async {
      final gmp = FakeGmp()
        ..onAssess = (_) => jsonResponse(200, {
          'status': 'assessed',
          'assessment': assessmentJson(
            proceed: false,
            items: [
              assessItem('nutrition_targets', 'required', 'not_approved'),
              assessItem('date_of_birth', 'undetermined', 'invalid'),
            ],
            blocking: ['policy_not_approved', 'targets_not_approved'],
            warnings: [assessItem('date_of_birth', 'undetermined', 'invalid')],
          ),
        });
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_30')));
      await tester.pumpAndSettle();
      expect(find.text('• The meal-planning rules are still waiting for clinical approval.'), findsOneWidget);
      expect(find.text('• Your nutrition targets are waiting for approval by your care team.'), findsOneWidget);
      expect(find.text('Also not provided (this does not block your plan): date of birth.'), findsOneWidget);
      expect(find.byKey(const Key('gmp_assessment_ok')), findsNothing);
      expect(find.textContaining('TECHNICAL DETAIL'), findsNothing);
    });

    testWidgets('contradictory targets ask for a review; an unavailable check does not block', (tester) async {
      var fail = false;
      final gmp = FakeGmp()
        ..onAssess = (_) => fail
            ? jsonResponse(503, {'status': 'retry_later', 'kind': 'source_unavailable'})
            : jsonResponse(200, {
                'status': 'assessed',
                'assessment': assessmentJson(
                  proceed: false,
                  items: [assessItem('nutrition_targets', 'required', 'contradictory')],
                  blocking: ['targets_invalid'],
                ),
              });
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pumpAndSettle();
      expect(find.text('• Your nutrition targets need to be reviewed by your care team.'), findsOneWidget);
      fail = true;
      await tester.tap(find.byKey(const Key('gmp_duration_90')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_assessment_unavailable')), findsOneWidget);
      expect(find.byKey(const Key('gmp_assessment_blocked')), findsNothing);
    });

    testWidgets('a refusal carrying the assessment explains it in friendly terms', (tester) async {
      final gmp = FakeGmp()
        ..onRequest = (_) => jsonResponse(200, {
          'status': 'refused',
          'refusal': {
            'stage': 'eligibility',
            'reasons': [
              {'code': 'patient_data_invalid', 'detail': 'TECHNICAL DETAIL weight measured in the future'},
            ],
            'missing_information': [],
          },
          'assessment': assessmentJson(
            proceed: false,
            items: [assessItem('weight', 'required', 'invalid')],
            blocking: ['patient_data_invalid'],
          ),
        });
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_refusal')), findsOneWidget);
      expect(find.text('• Some information needs to be corrected: weight.'), findsOneWidget);
      expect(find.textContaining('TECHNICAL DETAIL'), findsNothing);
      expect(find.byKey(const Key('gmp_plan')), findsNothing);
    });

    testWidgets('the assessment is shown in Arabic', (tester) async {
      final gmp = FakeGmp()
        ..onAssess = (_) => jsonResponse(200, {
          'status': 'assessed',
          'assessment': assessmentJson(
            proceed: false,
            items: [assessItem('allergies', 'required', 'missing'), assessItem('weight', 'required', 'missing')],
            blocking: ['allergy_information_missing', 'required_patient_data_missing'],
          ),
        });
      await tester.pumpWidget(app(gmp, locale: const Locale('ar')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pumpAndSettle();
      expect(find.text('لا يمكن إنشاء خطة وجبات بعد:'), findsOneWidget);
      expect(find.text('• معلومات مطلوبة غير متوفرة: الحساسية، الوزن.'), findsOneWidget);
    });

    testWidgets('a generation hold explains that the doctor must review and blocks requests', (tester) async {
      final gmp = FakeGmp()
        ..hold = true
        ..active = planJson('p-old', 7)
        ..versions = [version('p-old', 1, 'active')];
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_hold')), findsOneWidget);
      expect(find.text('New meal plans are paused'), findsOneWidget);
      expect(find.byKey(const Key('gmp_plan')), findsOneWidget); // the current plan stays available
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(gmp.requests, isEmpty);
    });

    testWidgets('retry after a temporary failure reuses the same request id', (tester) async {
      var n = 0;
      final gmp = FakeGmp();
      gmp.onRequest = (body) {
        n++;
        if (n == 1) return jsonResponse(503, {'status': 'retry_later'});
        gmp.active = planJson('mp-x', 7);
        return jsonResponse(201, {'status': 'generated', 'plan': gmp.active});
      };
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_7')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_retry_later')), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(gmp.requests, hasLength(2));
      expect(gmp.requests[0]['request_id'], gmp.requests[1]['request_id']);
      expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
    });

    testWidgets('a replaced plan is reported and kept in the history', (tester) async {
      final gmp = FakeGmp()
        ..active = planJson('p-old', 7)
        ..versions = [version('p-old', 1, 'active')];
      gmp.onRequest = (_) {
        gmp.active = planJson('p-new', 30);
        gmp.versions = [
          version('p-new', 2, 'active', trigger: 'critical_glucose_regeneration'),
          version('p-old', 1, 'superseded'),
        ];
        return jsonResponse(201, {'status': 'generated', 'plan': gmp.active});
      };
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('gmp_duration_30')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('gmp_generate')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_replaced')), findsOneWidget);
      // the screen has two scrollables (the page and the horizontal day chips): scroll the page
      final page = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down);
      await tester.scrollUntilVisible(find.byKey(const Key('gmp_history')), 300, scrollable: page);
      expect(find.text('Replaced'), findsOneWidget);
      expect(find.text('Updated after a glucose alert'), findsOneWidget);
    });

    testWidgets('Arabic texts are used in Arabic', (tester) async {
      final gmp = FakeGmp()..hold = true;
      await tester.pumpWidget(app(gmp, locale: const Locale('ar')));
      await tester.pumpAndSettle();
      expect(find.text('إنشاء خطط جديدة متوقف مؤقتًا'), findsOneWidget);
    });

    Map<String, Object?> namedPlan() {
      final plan = planJson('mp-names', 7);
      for (final d in plan['days'] as List) {
        for (final s in (d as Map)['slots'] as List) {
          final slot = (s as Map)['slot_id'];
          if (slot != 'breakfast') { // breakfast = a meal without a template (e.g. the patient's own)
            (s['meal'] as Map)['template'] = {'template_id': 'MT-T-$slot', 'version': '1.0.0'};
          }
        }
      }
      return plan;
    }
    final names = [
      {'template_id': 'MT-T-lunch', 'version': '1.0.0', 'name_en': 'Test lunch dish', 'name_ar': 'طبق غداء تجريبي'},
      {'template_id': 'MT-T-dinner', 'version': '1.0.0', 'name_en': 'Test dinner dish', 'name_ar': null},
      {'template_id': 'MT-T-lunch', 'version': '9.9.9', 'name_en': 'Other version', 'name_ar': null},
    ];

    testWidgets('meal names from the backend are shown above the ingredients, which stay visible', (tester) async {
      final gmp = FakeGmp()
        ..active = namedPlan()
        ..mealNames = names
        ..versions = [version('mp-names', 1, 'active')];
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      expect(find.text('Test lunch dish'), findsOneWidget);
      expect(find.text('Other version'), findsNothing); // the template version must match
      expect(find.byKey(const Key('gmp_meal_name_breakfast')), findsNothing);
      expect(find.textContaining('Test egg — 100 g'), findsNWidgets(3)); // ingredients and amounts unchanged
      await tester.scrollUntilVisible(find.text('Test dinner dish'), 200, scrollable: find.byType(Scrollable).first);
      expect(find.text('Test dinner dish'), findsOneWidget);
    });

    testWidgets('Arabic shows a name only when an Arabic name was sent; otherwise the English name', (tester) async {
      final gmp = FakeGmp()
        ..active = namedPlan()
        ..mealNames = names
        ..versions = [version('mp-names', 1, 'active')];
      await tester.pumpWidget(app(gmp, locale: const Locale('ar')));
      await tester.pumpAndSettle();
      expect(find.text('طبق غداء تجريبي'), findsOneWidget);
      expect(find.text('Test lunch dish'), findsNothing);
      await tester.scrollUntilVisible(find.text('Test dinner dish'), 200, scrollable: find.byType(Scrollable).first);
      final dinner = tester.widget<Text>(find.text('Test dinner dish'));
      expect(dinner.textDirection, TextDirection.ltr);
      expect(dinner.textAlign, TextAlign.right); // aligned with the RTL layout like the ingredient lines
    });

    for (final size in const [Size(360, 640), Size(390, 844)]) {
      for (final locale in const [Locale('en'), Locale('ar')]) {
        testWidgets('phone ${size.width.toInt()}x${size.height.toInt()} ${locale.languageCode}: no overflow, the bottom '
            'of the plan is reachable', (tester) async {
          tester.view.physicalSize = size;
          tester.view.devicePixelRatio = 1;
          addTearDown(tester.view.reset);
          final gmp = FakeGmp()
            ..active = namedPlan()
            ..mealNames = names
            ..versions = [version('mp-names', 1, 'active')];
          await tester.pumpWidget(app(gmp, locale: locale));
          await tester.pumpAndSettle();
          await tester.scrollUntilVisible(find.text('SYNTHETIC TEST PLAN.'), 300,
              scrollable: find.byType(Scrollable).first);
          expect(find.text('SYNTHETIC TEST PLAN.'), findsOneWidget);
          expect(tester.takeException(), isNull); // a RenderFlex overflow would be reported here
        });
      }
    }

    testWidgets('a response without meal names (older backend) still shows the plan', (tester) async {
      final gmp = FakeGmp()
        ..active = namedPlan()
        ..versions = [version('mp-names', 1, 'active')];
      await tester.pumpWidget(app(gmp));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
      expect(find.byKey(const Key('gmp_meal_name_lunch')), findsNothing);
      expect(find.textContaining('Test egg — 100 g'), findsNWidgets(3));
    });

    testWidgets('an English server disclaimer keeps left-to-right direction in the Arabic layout', (tester) async {
      final gmp = FakeGmp()
        ..active = planJson('mp-ar', 7)
        ..versions = [version('mp-ar', 1, 'active')];
      await tester.pumpWidget(app(gmp, locale: const Locale('ar')));
      await tester.pumpAndSettle();
      final disclaimer = tester.widget<Text>(find.text('SYNTHETIC TEST PLAN.'));
      expect(disclaimer.textDirection, TextDirection.ltr);
      expect(disclaimer.textAlign, TextAlign.right);
    });
  });
}
