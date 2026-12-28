// OPT-IN end-to-end: the REAL debug demo launcher and the REAL GMP meal-plan screen against the LOCAL isolated GMP
// demo backend (patient_interface/backend/demo/gmp_demo.py, real HTTP). Skipped unless GMP_DEMO_E2E_URL is set:
//   GMP_DEMO_E2E_URL=http://127.0.0.1:8200 flutter test test/gmp_demo_e2e_test.dart
// SYNTHETIC demo patients and test targets; never point this at a real deployment.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:patient_interface/gmp_demo.dart';
import 'package:patient_interface/gmp_meal_plan.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

final String? base = Platform.environment['GMP_DEMO_E2E_URL'];

Future<void> waitFor(WidgetTester tester, Finder f, {int seconds = 60}) async {
  for (var i = 0; i < seconds * 10; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pump();
    if (f.evaluate().isNotEmpty) return;
  }
  fail('timed out waiting for $f');
}

Future<Map> activePlan(String uid) async {
  final r = await http.get(Uri.parse('$base/gmp/meal-plans/active'),
      headers: {'Authorization': 'Bearer demo-token-$uid'});
  expect(r.statusCode, 200, reason: r.body);
  return (jsonDecode(utf8.decode(r.bodyBytes)) as Map)['plan'] as Map;
}

void main() {
  if (base == null) {
    test('GMP demo end-to-end (set GMP_DEMO_E2E_URL to run)', () {}, skip: 'GMP_DEMO_E2E_URL is not set');
    return;
  }
  setUpAll(() => HttpOverrides.global = null); // the real network, to the LOCAL demo backend only

  testWidgets('select a synthetic patient, generate a 7-day plan through the real backend, see it; switch patient',
      (tester) async {
    tester.view.physicalSize = const Size(1200, 2600);
    addTearDown(tester.view.resetPhysicalSize);
    await tester.pumpWidget(MaterialApp(
      theme: buildTheme(Brightness.light),
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: GmpDemoScreen(
        timeZone: () async => 'Asia/Bahrain',
        baseUrl: base,
        clientFactory: (p, url) => GmpMealPlanService(idToken: () async => p.token, client: http.Client(), baseUrl: url),
      ),
    ));
    final shown = <String, Map>{};
    for (final uid in ['demo-a-standard', 'demo-b-lower-carb']) {
      await tester.tap(find.byKey(Key('gmp_demo_$uid')));
      await waitFor(tester, find.byKey(const Key('gmp_generate')));
      expect(find.text('Demo patient: $uid - ${kGmpDemoPatients.firstWhere((p) => p.uid == uid).profile}'),
          findsOneWidget);
      if (find.byKey(const Key('gmp_plan')).evaluate().isEmpty) {        // no plan yet for this demo patient
        await tester.tap(find.byKey(const Key('gmp_duration_7')));
        await waitFor(tester, find.byKey(const Key('gmp_assessment_ok')));
        await tester.tap(find.byKey(const Key('gmp_generate')));
      }
      await waitFor(tester, find.byKey(const Key('gmp_plan')));
      final plan = await tester.runAsync(() => activePlan(uid)) as Map;
      expect(plan['duration_days'], 7);
      expect((plan['validation'] as Map)['passed'], isTrue);
      // the screen shows the returned plan: 7 day chips, the slots of day 1 and their real ingredients
      expect(find.textContaining('7 days'), findsWidgets);                  // "Active plan · 7 days"
      expect(find.byKey(const Key('gmp_day_0')), findsOneWidget);
      final dayRow = find.byWidgetPredicate((w) => w is Scrollable && w.axisDirection == AxisDirection.right);
      await tester.scrollUntilVisible(find.byKey(const Key('gmp_day_6')), 150, scrollable: dayRow);
      expect(find.byKey(const Key('gmp_day_6')), findsOneWidget);           // the 7th day exists
      await tester.scrollUntilVisible(find.byKey(const Key('gmp_day_0')), -150, scrollable: dayRow);
      final day1 = (plan['days'] as List).first as Map;
      for (final s in (day1['slots'] as List)) {
        expect(find.byKey(Key('gmp_meal_${(s as Map)['slot_id']}')), findsOneWidget);
        final item = ((s['meal'] as Map)['items'] as List).first as Map;
        final name = ((plan['foods'] as Map)[item['food_ref']] as Map)['name_en'] as String;
        expect(find.textContaining(name), findsWidgets, reason: name);
      }
      expect(find.text('Checked'), findsOneWidget);
      shown[uid] = plan;
      await tester.pageBack();
      await tester.pumpAndSettle();
    }
    String meals(Map p) => [for (final d in p['days'] as List) for (final s in (d as Map)['slots'] as List)
        (((s as Map)['meal'] as Map)['template'] as Map)['template_id']].join(',');
    expect(meals(shown['demo-a-standard']!), isNot(meals(shown['demo-b-lower-carb']!)));
    // the client's request-timeout timers (60 s) live in the test's fake clock: unmount and let them expire
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(minutes: 2));
  });
}
