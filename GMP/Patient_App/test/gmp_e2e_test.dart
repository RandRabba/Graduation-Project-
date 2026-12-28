// OPT-IN end-to-end tests: the REAL GMP Dart client (lib/gmp_meal_plan.dart, real HTTP) against a LOCAL test-mode GMP
// Backend. Skipped unless GMP_E2E_URL is set, e.g.  GMP_E2E_URL=http://127.0.0.1:8100 flutter test test/gmp_e2e_test.dart
// The backend must be a local TEST instance: test doubles for Firebase ("tok-<uid>" tokens) and the System Backend,
// SYNTHETIC data, and the test-only /__e2e__/ control routes. Never point this at a real deployment.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:patient_interface/app_error.dart';
import 'package:patient_interface/gmp_meal_plan.dart';
import 'package:patient_interface/gmp_meal_plan_screen.dart';
import 'package:patient_interface/l10n.dart';
import 'package:patient_interface/theme.dart';

final String? base = Platform.environment['GMP_E2E_URL'];
final String run = DateTime.now().microsecondsSinceEpoch.toString();
const zone = 'Asia/Bahrain';

GmpMealPlanService client(String uid) =>
    GmpMealPlanService(idToken: () async => 'tok-$uid', client: http.Client(), baseUrl: base);

Future<void> control({bool sourceUnavailable = false, bool brokenEngine = false, bool failCommit = false}) async {
  final r = await http.post(Uri.parse('$base/__e2e__/control?source_unavailable=$sourceUnavailable'
      '&broken_engine=$brokenEngine&fail_commit=$failCommit'));
  expect(r.statusCode, 200);
}

Future<Map> critical(String uid, String eventId) async {
  final r = await http.post(Uri.parse('$base/__e2e__/critical/$uid?event_id=$eventId-$run'));
  expect(r.statusCode, 200);
  return jsonDecode(r.body) as Map;
}

Future<GmpRequestResult> request(String uid, String rid, int days) =>
    client(uid).requestPlan(requestId: 'e2e-$rid-$run', durationDays: days, startDate: DateTime.now(), timeZone: zone);

void main() {
  if (base == null) {
    test('GMP end-to-end tests (set GMP_E2E_URL to run them)', () {}, skip: 'GMP_E2E_URL is not set');
    return;
  }
  // flutter_test replaces dart:io HTTP with a mock that answers 400 for every request; this opt-in file needs the
  // real network (to the LOCAL test backend only).
  setUpAll(() => HttpOverrides.global = null);
  late String firstPlanId;

  test('1 - a patient with no plan gets the empty state (404 -> null, empty history)', () async {
    expect(await client('e2eEmpty').activePlan(), isNull);
    expect(await client('e2eEmpty').history(), isEmpty);
    final st = await client('e2eEmpty').status();
    expect(st.activePlanId, isNull);
    expect(st.doctorEvaluationRequired, isFalse);
  });

  test('2 - an unauthenticated / invalid session gets "session_expired"', () async {
    final bad = GmpMealPlanService(idToken: () async => 'not-a-valid-token', client: http.Client(), baseUrl: base);
    expect(bad.activePlan(), throwsA(isA<AppException>().having((e) => e.key, 'key', 'session_expired')));
  });

  test('3 - requesting a plan generates, activates and returns it; retrieval sees the same plan', () async {
    final r = await request('e2eA', 'a1', 7);
    expect(r, isA<GmpGenerated>());
    final plan = (r as GmpGenerated).plan;
    firstPlanId = plan.planId;
    expect(plan.validated, isTrue);
    expect(plan.days, hasLength(7));
    expect(plan.days.map((d) => d.index).toList(), [1, 2, 3, 4, 5, 6, 7]);
    for (var i = 1; i < plan.days.length; i++) {
      expect(plan.days[i].date.difference(plan.days[i - 1].date).inDays, 1);
    }
    expect(plan.days.first.meals.map((m) => m.mealType).toList(), ['breakfast', 'lunch', 'dinner']);
    expect(plan.days.first.meals.first.items.first.nameEn, isNotEmpty);
    expect(plan.days.first.meals.first.totals['energy_kcal']!.exact, isTrue);
    expect(plan.disclaimers, isNotEmpty);
    final active = await client('e2eA').activePlan();
    expect(active!.planId, firstPlanId);
  });

  test('4 - every supported duration (14 / 30 / 90) replaces the active plan; one active version only', () async {
    for (final d in [14, 30, 90]) {
      final r = await request('e2eA', 'd$d', d);
      expect(r, isA<GmpGenerated>(), reason: '$d days');
      expect((r as GmpGenerated).plan.days, hasLength(d));
      final active = await client('e2eA').activePlan();                // refresh sees the newest plan
      expect(active!.planId, r.plan.planId);
    }
    final hist = await client('e2eA').history();
    expect(hist.where((v) => v.status == 'active'), hasLength(1));
    expect(hist.where((v) => v.status == 'superseded').map((v) => v.planId), contains(firstPlanId));
  });

  test('5 - a refused (failed) generation leaves the active plan unchanged', () async {
    final before = (await client('e2eA').activePlan())!.planId;
    await control(brokenEngine: true);
    try {
      final r = await request('e2eA', 'bad1', 7);
      expect(r, isA<GmpRefused>());
      expect((r as GmpRefused).refusal.reasons.first.code, 'policy_not_approved');
    } finally {
      await control();
    }
    expect((await client('e2eA').activePlan())!.planId, before);
  });

  test('6 - a storage failure (503) keeps the old plan; the SAME request id then succeeds exactly once', () async {
    final before = (await client('e2eA').activePlan())!.planId;
    final versionsBefore = (await client('e2eA').history()).length;
    await control(failCommit: true);
    final r1 = await request('e2eA', 'retry1', 14);
    expect(r1, isA<GmpRetryLater>());
    expect((await client('e2eA').activePlan())!.planId, before);
    await control();
    final r2 = await request('e2eA', 'retry1', 14);                   // same request id
    expect(r2, isA<GmpGenerated>());
    final r3 = await request('e2eA', 'retry1', 14);                   // and again: replayed, not regenerated
    expect((r3 as GmpGenerated).plan.planId, (r2 as GmpGenerated).plan.planId);
    expect((await client('e2eA').history()).length, versionsBefore + 1);
  });

  test('7 - a System Backend outage (503) is retried safely with the same request id', () async {
    final versionsBefore = (await client('e2eB').history()).length;
    await control(sourceUnavailable: true);
    expect(await request('e2eB', 'src1', 7), isA<GmpRetryLater>());
    await control();
    expect(await request('e2eB', 'src1', 7), isA<GmpGenerated>());
    expect((await client('e2eB').history()).length, versionsBefore + 1);
  });

  test('8 - a patient cannot retrieve another patient\'s plan', () async {
    final aPlan = (await client('e2eA').activePlan())!.planId;
    final r = await http.get(Uri.parse('$base/gmp/meal-plans/$aPlan'), headers: {'Authorization': 'Bearer tok-e2eB'});
    expect(r.statusCode, 404);
    expect((await client('e2eB').activePlan())!.planId, isNot(aPlan));
    expect(await client('e2eEmpty').activePlan(), isNull);
  });

  test('9 - after a critical event and a persisting critical reading the hold is reported; old plan stays', () async {
    final before = (await client('e2eB').activePlan())!.planId;
    expect((await critical('e2eB', 'c1'))['action'], 'regenerated');   // the ONE regeneration replaces the plan
    final regenerated = (await client('e2eB').activePlan())!.planId;
    expect(regenerated, isNot(before));
    // the second reading must be MEASURED after the attempt completed (the control route measures 1 s before now)
    await Future<void>.delayed(const Duration(milliseconds: 1500));
    expect((await critical('e2eB', 'c2'))['action'], 'hold_set');      // still critical -> hold
    final st = await client('e2eB').status();
    expect(st.doctorEvaluationRequired, isTrue);
    expect(st.hold, isNotNull);
    final r = await request('e2eB', 'held1', 7);
    expect(r, isA<GmpOnHold>());
    expect((await client('e2eB').activePlan())!.planId, regenerated);  // plan stays visible during the hold
    final hist = await client('e2eB').history();
    expect(hist.first.trigger, 'critical_glucose_regeneration');
  });

  testWidgets('10 - the real screen renders the live active plan from the backend', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: buildTheme(Brightness.light),
      supportedLocales: L10n.supported,
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: GmpMealPlanScreen(service: client('e2eA'), timeZone: () async => zone),
    ));
    for (var i = 0; i < 50 && find.byKey(const Key('gmp_plan')).evaluate().isEmpty; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
      await tester.pump();
    }
    expect(find.byKey(const Key('gmp_plan')), findsOneWidget);
    expect(find.byKey(const Key('gmp_meal_breakfast')), findsOneWidget);
    expect(find.text('Checked'), findsOneWidget);
  });
}
