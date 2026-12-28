// The DEBUG-ONLY GMP demo launcher (lib/gmp_demo.dart): its compile-time guard, the per-platform backend address,
// and that it opens the EXISTING meal-plan screen with the chosen synthetic patient's demo token. SYNTHETIC data and a
// fake backend (MockClient); the real backend is exercised by the opt-in test/gmp_demo_e2e_test.dart.
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:patient_interface/gmp_demo.dart';
import 'package:patient_interface/gmp_meal_plan.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

http.Response _json(int status, Object body) =>
    http.Response.bytes(utf8.encode(jsonEncode(body)), status, headers: {'content-type': 'application/json'});

Map<String, Object?> _n(double v) => {'lower': v, 'upper': v, 'exact': true};

Map<String, Object?> _plan(String uid) => {
  'plan_id': 'mp-demo-$uid', 'duration_days': 7, 'start_date': '2027-01-04', 'end_date': '2027-01-10',
  'foods': {'usda_fdc:173424': {'name_en': 'Egg, whole, cooked, hard-boiled', 'name_ar': null}},
  'days': [
    for (var i = 1; i <= 7; i++)
      {
        'day_index': i, 'date': '2027-01-${(3 + i).toString().padLeft(2, '0')}', 'totals': {'energy_kcal': _n(1100), 'carbohydrate_g': _n(140)},
        'slots': [
          for (final s in ['breakfast', 'lunch', 'dinner'])
            {'slot_id': s, 'meal_type': s, 'meal': {'origin': 'new', 'change': null,
              'totals': {'energy_kcal': _n(300), 'carbohydrate_g': _n(30)},
              'items': [{'food_ref': 'usda_fdc:173424', 'amount': 100.0, 'unit': 'g', 'portion_origin': 'template'}]}},
        ],
      },
  ],
  'disclaimers': ['SYNTHETIC TEST PLAN.'],
  'missing_information': [{'field': 'sex', 'status': 'not_collected', 'effect': 'x'},
                          {'field': 'height', 'status': 'not_collected', 'effect': 'x'}],
  'validation': {'passed': true},
};

void main() {
  test('demo mode is compiled out unless a debug build is started with GMP_DEMO=true', () {
    expect(kGmpDemoEnabled, isFalse); // flutter test runs without --dart-define=GMP_DEMO=true
    expect(kGmpDemoEnabled, kDebugMode && const bool.fromEnvironment('GMP_DEMO'));
  });

  test('the backend address follows the platform (127.0.0.1 is not the computer on an Android emulator)', () {
    expect(gmpDemoBaseUrl(web: false, platform: TargetPlatform.android), 'http://10.0.2.2:8200');
    expect(gmpDemoBaseUrl(web: true, platform: TargetPlatform.android), 'http://127.0.0.1:8200');
    expect(gmpDemoBaseUrl(web: false, platform: TargetPlatform.windows), 'http://127.0.0.1:8200');
    expect(gmpDemoBaseUrl(web: false, platform: TargetPlatform.iOS), 'http://127.0.0.1:8200');
  });

  testWidgets('picking a synthetic patient opens the existing GMP screen with that patient\'s demo token',
      (tester) async {
    tester.view.physicalSize = const Size(1200, 2600);
    addTearDown(tester.view.resetPhysicalSize);
    final seen = <String>[];
    var plan = <String, Object?>{};
    MockClient backend(String uid) => MockClient((req) async {
      seen.add('${req.method} ${req.url} ${req.headers['Authorization']}');
      final path = req.url.path;
      if (path.endsWith('/status')) return _json(200, {'active_plan_id': null, 'hold': null, 'doctor_evaluation_required': false});
      if (path.endsWith('/active')) return plan.isEmpty ? _json(404, {}) : _json(200, {'plan': plan});
      if (path.endsWith('/history')) return _json(200, {'versions': []});
      if (req.method == 'POST' && path == '/gmp/meal-plans') {
        plan = _plan(uid);
        return _json(201, {'status': 'generated', 'plan': plan});
      }
      return _json(404, {});
    });
    await tester.pumpWidget(MaterialApp(
      theme: buildTheme(Brightness.light),
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: GmpDemoScreen(
        timeZone: () async => 'Asia/Bahrain',
        baseUrl: 'http://demo.test',
        clientFactory: (p, url) => GmpMealPlanService(idToken: () async => p.token, client: backend(p.uid), baseUrl: url),
      ),
    ));
    for (final p in kGmpDemoPatients) {
      expect(find.byKey(Key('gmp_demo_${p.uid}')), findsOneWidget);
    }
    await tester.tap(find.byKey(const Key('gmp_demo_demo-b-lower-carb')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_demo_banner')), findsOneWidget);
    await tester.tap(find.byKey(const Key('gmp_duration_7')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('gmp_generate')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
    expect(find.textContaining('Egg, whole, cooked, hard-boiled'), findsWidgets);
    expect(find.text('Checked'), findsOneWidget); // validation status
    final page = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.down);
    await tester.scrollUntilVisible(find.byKey(const Key('gmp_plan_notes')), 300, scrollable: page);
    expect(find.text('Not used for this plan: sex, height.'), findsOneWidget);
    expect(seen.every((s) => s.contains('http://demo.test/gmp/meal-plans') && s.endsWith('Bearer demo-token-demo-b-lower-carb')),
        isTrue, reason: seen.join('\n'));
  });
}
