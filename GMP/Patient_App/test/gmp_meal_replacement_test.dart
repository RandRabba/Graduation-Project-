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

// SYNTHETIC test data only: a fake GMP Backend answering through MockClient. The app never decides suitability - these
// tests check that it shows what the backend calculated and sends only ids.

http.Response jsonResponse(int status, Object body) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> n(double v) => {'lower': v, 'upper': v, 'exact': true};
const unknown = {'lower': 0.0, 'upper': null, 'exact': false};

Map<String, Object?> planJson(String id, {String breakfast = 'MT-T-B1', bool replaced = false}) => {
  'plan_id': id,
  'duration_days': 7,
  'start_date': '2027-01-04',
  'end_date': '2027-01-10',
  'foods': {'synthetic_test:EGG': {'name_en': 'Test egg'}},
  'days': [
    for (var i = 1; i <= 7; i++)
      {
        'day_index': i,
        'date': DateTime(2027, 1, 3 + i).toIso8601String().substring(0, 10),
        'totals': {'energy_kcal': n(1500), 'carbohydrate_g': n(160)},
        'slots': [
          for (final s in ['breakfast', 'lunch', 'dinner'])
            {
              'slot_id': s,
              'meal_type': s,
              'meal': {
                'origin': 'new',
                'template': {'template_id': s == 'breakfast' ? breakfast : 'MT-T-X$s', 'version': '1.0.0'},
                if (replaced && s == 'breakfast' && i == 2) 'replacement': {'previous_plan_id': 'mp-1'},
                'totals': {'energy_kcal': n(500), 'carbohydrate_g': n(50)},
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

Map<String, Object?> check(String k, double v, {double? min, double? max, String result = 'within'}) =>
    {'nutrient': k, 'value': n(v), 'minimum': min, 'maximum': max, 'result': result};

Map<String, Object?> assessmentJson(String tid, {bool suitable = true, List<Map<String, Object?>> reasons = const [],
    List<String> notes = const [], String kind = 'chosen_meal'}) => {
  'status': suitable ? 'suitable' : 'unsuitable',
  'requested_kind': kind,
  'day_index': 2,
  'slot_id': 'breakfast',
  'template': {'template_id': tid, 'version': '1.0.0'},
  'template_name_en': 'Test meal $tid',
  'category': 'same_category',
  'items': [
    {'food_ref': 'synthetic_test:EGG', 'food_name': 'Test egg', 'amount': 120.0, 'unit': 'g',
     'portion_origin': 'scaled',
     'nutrients': {'energy_kcal': n(186), 'carbohydrate_g': n(1.2), 'protein_g': unknown, 'fat_g': unknown,
                   'fiber_g': n(0)},
     'sources': {'energy_kcal': {'source_nutrient': '208', 'basis': 'calculated'}}},
  ],
  'meal_totals': {'energy_kcal': n(suitable ? 330 : 590), 'carbohydrate_g': n(40), 'protein_g': unknown,
                  'fat_g': unknown, 'fiber_g': unknown},
  'meal_check': [check('energy_kcal', suitable ? 330 : 590, min: 200, max: 450, result: suitable ? 'within' : 'above'),
                 check('carbohydrate_g', 40, min: 20, max: 60)],
  'day_totals': {'energy_kcal': n(1330), 'carbohydrate_g': n(150), 'protein_g': unknown, 'fat_g': unknown,
                 'fiber_g': unknown},
  'day_check': [check('energy_kcal', 1330, min: 700, max: 1700)],
  'reasons': reasons,
  'notes': notes,
};

Map<String, Object?> entry(Map<String, Object?> a, [String? id]) =>
    {'assessment': a, 'assessment_id': id, 'expires_at': id == null ? null : '2027-01-04T09:05:00+00:00'};

class FakeGmp {
  Map<String, Object?> active = planJson('mp-1');
  bool hold = false;
  final posts = <String, List<Map>>{};
  http.Response Function(Map body)? onAssess, onConfirm;
  List<Map<String, Object?>> options = [entry(assessmentJson('MT-T-B2', kind: 'suggested_alternative'), 'ra-${'a' * 32}')];

  MockClient get client => MockClient((req) async {
    final p = req.url.path;
    if (req.method == 'POST') posts.putIfAbsent(p, () => []).add(jsonDecode(req.body) as Map);
    if (p == '/gmp/meal-plans/status') {
      return jsonResponse(200, {'active_plan_id': active['plan_id'], 'hold': hold ? {'reason': 'x'} : null,
                                'doctor_evaluation_required': hold});
    }
    if (p == '/gmp/meal-plans/active') {
      return jsonResponse(200, {'plan': active, 'meal_names': [
        {'template_id': 'MT-T-B1', 'version': '1.0.0', 'name_en': 'Egg breakfast', 'name_ar': null},
        {'template_id': 'MT-T-B2', 'version': '1.0.0', 'name_en': 'Yogurt breakfast', 'name_ar': null},
      ]});
    }
    if (p == '/gmp/meal-plans/history') {
      return jsonResponse(200, {'versions': [
        {'plan_id': active['plan_id'], 'version_number': 1, 'status': 'active',
         'trigger': active['plan_id'] == 'mp-2' ? 'patient_meal_replacement' : 'patient_request',
         'start_date': '2027-01-04', 'end_date': '2027-01-10'},
      ]});
    }
    if (p.endsWith('/replacements/meals')) {
      return jsonResponse(200, {'status': 'listed', 'meals': [
        {'template_id': 'MT-T-B1', 'name_en': 'Egg breakfast', 'same_category': true, 'current': true},
        {'template_id': 'MT-T-B2', 'name_en': 'Yogurt breakfast', 'same_category': true, 'current': false},
        {'template_id': 'MT-T-BBIG', 'name_en': 'Big breakfast', 'same_category': true, 'current': false},
        {'template_id': 'MT-T-L1', 'name_en': 'Chicken lunch', 'same_category': false, 'current': false},
      ]});
    }
    if (p.endsWith('/replacements/options')) {
      return jsonResponse(200, {'status': 'assessed', 'chosen': null, 'alternatives': options, 'meal_names': []});
    }
    if (p.endsWith('/replacements/assess')) return onAssess!(jsonDecode(req.body) as Map);
    if (p.endsWith('/replacements')) return onConfirm!(jsonDecode(req.body) as Map);
    return jsonResponse(404, {'detail': 'not found'});
  });
}

Widget app(FakeGmp gmp, {Locale locale = const Locale('en'), DateTime? today}) => MaterialApp(
  theme: buildTheme(Brightness.light),
  locale: locale,
  supportedLocales: L10n.supported,
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: GmpMealPlanScreen(
    service: GmpMealPlanService(idToken: () async => 'test-token', client: gmp.client, baseUrl: 'http://gmp.test'),
    timeZone: () async => 'Asia/Bahrain',
    today: () => today ?? DateTime(2027, 1, 3),
  ),
);

final highEnergy = [
  {'code': 'meal_target_exceeded', 'nutrient': 'energy_kcal', 'value': 590.0, 'limit': 450.0, 'allergens': [],
   'detail': 'IGNORED backend detail'},
];

void tallSurface(WidgetTester tester) {
  tester.view.physicalSize = const Size(1200, 6000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

Future<void> openReplace(WidgetTester tester, FakeGmp gmp, {Locale locale = const Locale('en')}) async {
  tallSurface(tester);
  await tester.pumpWidget(app(gmp, locale: locale));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('gmp_day_1')));
  await tester.pumpAndSettle();
  final btn = find.byKey(const Key('gmp_replace_breakfast'));
  await tester.ensureVisible(btn);
  await tester.tap(btn);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('every meal of today / future days offers Replace; past days do not', (tester) async {
    tallSurface(tester);
    final gmp = FakeGmp();
    await tester.pumpWidget(app(gmp, today: DateTime(2027, 1, 5)));    // day 1 (Jan 4) is in the past
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_replace_breakfast')), findsNothing);
    await tester.tap(find.byKey(const Key('gmp_day_1')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_replace_breakfast')), findsOneWidget);
  });

  testWidgets('while plan changes are paused by a hold no meal offers Replace', (tester) async {
    tallSurface(tester);
    final held = FakeGmp()..hold = true;
    await tester.pumpWidget(app(held));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_replace_breakfast')), findsNothing);
  });

  testWidgets('an unsuitable chosen meal is explained with the calculated numbers and is never confirmable',
      (tester) async {
    final gmp = FakeGmp()
      ..onAssess = (b) => jsonResponse(200, {
        'status': 'assessed',
        'chosen': entry(assessmentJson('MT-T-BBIG', suitable: false, reasons: highEnergy)),
        'alternatives': [entry(assessmentJson('MT-T-B2', kind: 'suggested_alternative'), 'ra-${'b' * 32}')],
        'meal_names': [{'template_id': 'MT-T-BBIG', 'version': '1.0.0', 'name_en': 'Big breakfast', 'name_ar': null}],
      });
    await openReplace(tester, gmp);
    expect(find.byKey(const Key('gmp_rep_suggested_MT-T-B2')), findsOneWidget);
    expect(find.byKey(const Key('gmp_rep_meal_MT-T-B1')), findsNothing);        // the current meal is not offered
    expect(find.text('Usually for another meal time'), findsOneWidget);           // cross-category meal is listed
    await tester.tap(find.byKey(const Key('gmp_rep_meal_MT-T-BBIG')));
    await tester.pumpAndSettle();
    expect(gmp.posts['/gmp/meal-plans/mp-1/replacements/assess']!.single,
        {'day_index': 2, 'slot_id': 'breakfast', 'template_id': 'MT-T-BBIG'});      // ids only
    expect(find.byKey(const Key('gmp_rep_not_fits')), findsOneWidget);
    expect(find.textContaining('590 kcal'), findsWidgets);
    expect(find.textContaining('Your approved maximum for this meal: 450 kcal'), findsOneWidget);
    expect(find.textContaining('IGNORED'), findsNothing);                        // backend text is never shown
    expect(find.byKey(const Key('gmp_rep_confirm')), findsNothing);
    expect(find.byKey(const Key('gmp_rep_alt_MT-T-B2')), findsOneWidget);
    expect(find.byKey(const Key('gmp_rep_try_another')), findsOneWidget);
  });

  testWidgets('a suitable meal shows portion and full nutrition, and confirming sends only ids', (tester) async {
    final gmp = FakeGmp()
      ..onAssess = (b) => jsonResponse(200, {
        'status': 'assessed',
        'chosen': entry(assessmentJson('MT-T-B2', notes: ['fiber_not_available_not_targeted',
                                                           'contains_estimated_values']), 'ra-${'c' * 32}'),
        'alternatives': [], 'meal_names': [],
      });
    gmp.onConfirm = (b) {
        return jsonResponse(201, {'status': 'replaced', 'plan': planJson('mp-2', breakfast: 'MT-T-B2', replaced: true),
                                  'meal_names': []});
      };
    await openReplace(tester, gmp);
    await tester.tap(find.byKey(const Key('gmp_rep_meal_MT-T-B2')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_rep_fits')), findsOneWidget);
    expect(find.text('Test egg — 120 g'), findsOneWidget);
    for (final k in ['energy_kcal', 'carbohydrate_g', 'protein_g', 'fat_g', 'fiber_g']) {
      expect(find.byKey(Key('gmp_rep_row_$k')), findsNWidgets(2));              // meal table + day table
    }
    expect(find.text('Not available'), findsWidgets);                           // missing values are never 0
    expect(find.textContaining('Fibre has no target'), findsOneWidget);
    expect(find.byKey(const Key('gmp_rep_estimated')), findsOneWidget);
    final confirmBtn = find.byKey(const Key('gmp_rep_confirm'));
    await tester.ensureVisible(confirmBtn);
    await tester.tap(confirmBtn);
    await tester.pumpAndSettle();
    final sent = gmp.posts['/gmp/meal-plans/mp-1/replacements']!.single;
    expect(sent.keys.toSet(), {'request_id', 'assessment_id'});
    expect(sent['assessment_id'], 'ra-${'c' * 32}');
    gmp.active = planJson('mp-2', breakfast: 'MT-T-B2', replaced: true);
    expect(find.byKey(const Key('gmp_meal_replaced')), findsOneWidget);
    await tester.tap(find.byKey(const Key('gmp_day_1')));
    await tester.pumpAndSettle();
    expect(find.text('Replaced at your request'), findsOneWidget);
  });

  testWidgets('if information changed, the meal is shown again as re-checked instead of being saved', (tester) async {
    final gmp = FakeGmp()
      ..onAssess = (b) => jsonResponse(200, {'status': 'assessed',
          'chosen': entry(assessmentJson('MT-T-B2'), 'ra-${'d' * 32}'), 'alternatives': [], 'meal_names': []});
    gmp.onConfirm = (b) => jsonResponse(200, {
        'status': 'refused',
        'refusal': {'stage': 'lifecycle', 'reasons': [{'code': 'assessment_invalid', 'detail': 'x'}]},
        'assessment': entry(assessmentJson('MT-T-B2', suitable: false, reasons: [
          {'code': 'contains_patient_allergen', 'allergens': ['milk'], 'detail': 'x'},
        ])),
      });
    await openReplace(tester, gmp);
    await tester.tap(find.byKey(const Key('gmp_rep_meal_MT-T-B2')));
    await tester.pumpAndSettle();
    final confirmBtn = find.byKey(const Key('gmp_rep_confirm'));
    await tester.ensureVisible(confirmBtn);
    await tester.tap(confirmBtn);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_rep_message')), findsOneWidget);
    expect(find.text('Your information changed, so the meal was checked again.'), findsOneWidget);
    expect(find.byKey(const Key('gmp_rep_not_fits')), findsOneWidget);
    expect(find.textContaining('allergy list (Milk)'), findsOneWidget);
    expect(find.byKey(const Key('gmp_rep_confirm')), findsNothing);
  });

  testWidgets('an expired assessment asks the patient to check the meal again', (tester) async {
    final gmp = FakeGmp()
      ..onAssess = (b) => jsonResponse(200, {'status': 'assessed',
          'chosen': entry(assessmentJson('MT-T-B2'), 'ra-${'e' * 32}'), 'alternatives': [], 'meal_names': []});
    gmp.onConfirm = (b) => jsonResponse(200, {'status': 'refused', 'refusal': {'stage': 'lifecycle',
          'reasons': [{'code': 'assessment_expired', 'detail': 'x'}]}});
    await openReplace(tester, gmp);
    await tester.tap(find.byKey(const Key('gmp_rep_meal_MT-T-B2')));
    await tester.pumpAndSettle();
    final confirmBtn = find.byKey(const Key('gmp_rep_confirm'));
    await tester.ensureVisible(confirmBtn);
    await tester.tap(confirmBtn);
    await tester.pumpAndSettle();
    expect(find.textContaining('older than 5 minutes'), findsOneWidget);
  });

  testWidgets('no checked alternative -> the patient is told none is available', (tester) async {
    final gmp = FakeGmp()..options = [];
    await openReplace(tester, gmp);
    expect(find.byKey(const Key('gmp_rep_none')), findsOneWidget);
  });

  testWidgets('reasons are shown in Arabic in the Arabic layout', (tester) async {
    final gmp = FakeGmp()
      ..onAssess = (b) => jsonResponse(200, {'status': 'assessed',
          'chosen': entry(assessmentJson('MT-T-BBIG', suitable: false, reasons: highEnergy)), 'alternatives': [],
          'meal_names': []});
    await openReplace(tester, gmp, locale: const Locale('ar'));
    await tester.tap(find.byKey(const Key('gmp_rep_meal_MT-T-BBIG')));
    await tester.pumpAndSettle();
    expect(find.textContaining('الحد الأعلى المعتمد لهذه الوجبة: 450 kcal'), findsOneWidget);
    expect(find.text('لا تناسب خطتك'), findsOneWidget);
  });

  test('a 409 from the assess endpoint is a blocked change, not a crash', () async {
    final svc = GmpMealPlanService(idToken: () async => 't', baseUrl: 'http://gmp.test',
        client: MockClient((_) async => jsonResponse(409, {'status': 'on_hold'})));
    expect(() => svc.assessReplacement('mp-1', 2, 'breakfast', 'MT-T-B2'),
        throwsA(isA<AppException>().having((e) => e.key, 'key', 'gmp_rep_blocked')));
    final out = await svc.confirmReplacement('mp-1', 'app-0000000000000000', 'ra-${'f' * 32}');
    expect(out, isA<GmpReplacementBlocked>().having((b) => b.onHold, 'onHold', true));
  });
}
