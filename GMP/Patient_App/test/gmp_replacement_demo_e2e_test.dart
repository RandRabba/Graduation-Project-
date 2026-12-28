// OPT-IN end-to-end: the app's REAL GMP client (GmpMealPlanService) replaces one meal through the LOCAL isolated GMP
// demo backend (real HTTP, real orchestrator, real ML library). Skipped unless GMP_DEMO_E2E_URL is set:
//   GMP_DEMO_E2E_URL=http://127.0.0.1:8201 flutter test test/gmp_replacement_demo_e2e_test.dart
// SYNTHETIC demo patients and test targets; never point this at a real deployment.
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:patient_interface/gmp_meal_plan.dart';

final String? base = Platform.environment['GMP_DEMO_E2E_URL'];

void main() {
  if (base == null) {
    test('GMP replacement end-to-end (set GMP_DEMO_E2E_URL to run)', () {}, skip: 'GMP_DEMO_E2E_URL is not set');
    return;
  }
  setUpAll(() => HttpOverrides.global = null); // the real network, to the LOCAL demo backend only

  test('assess a chosen meal, confirm it, and only that meal changes', () async {
    final svc = GmpMealPlanService(idToken: () async => 'demo-token-demo-c-higher-energy', client: http.Client(),
        baseUrl: base);
    final today = DateTime.now();
    final made = await svc.requestPlan(requestId: newGmpRequestId(), durationDays: 7, startDate: today,
        timeZone: 'Asia/Bahrain');
    expect(made, isA<GmpGenerated>());
    final plan = (made as GmpGenerated).plan;
    const day = 3, slot = 'lunch';
    final meals = await svc.replacementMeals(plan.planId, day, slot);
    expect(meals.where((m) => m.current), hasLength(1));
    GmpAssessmentEntry? ok;
    var unsuitable = 0;
    for (final m in meals.where((m) => !m.current)) {
      final r = await svc.assessReplacement(plan.planId, day, slot, m.templateId);
      final e = r.chosen!;
      expect(e.assessment.items, isNotEmpty);
      expect(e.assessment.mealTotals.keys, containsAll(['energy_kcal', 'carbohydrate_g', 'fiber_g']));
      if (e.assessment.suitable) {
        expect(e.assessmentId, startsWith('ra-'));
        ok ??= e;
      } else {
        unsuitable++;
        expect(e.assessmentId, isNull);                    // an unsuitable meal can never be confirmed
        expect(e.assessment.reasons, isNotEmpty);
      }
    }
    expect(ok, isNotNull);
    expect(unsuitable, greaterThan(0));                    // e.g. other-category meals without an approved rule
    final out = await svc.confirmReplacement(plan.planId, newGmpRequestId(), ok!.assessmentId!);
    expect(out, isA<GmpReplaced>());
    final updated = (out as GmpReplaced).plan;
    expect(updated.validated, isTrue);
    var differences = 0;
    for (var d = 0; d < plan.days.length; d++) {
      for (var s = 0; s < plan.days[d].meals.length; s++) {
        final a = plan.days[d].meals[s], b = updated.days[d].meals[s];
        if (a.templateId != b.templateId || a.items.length != b.items.length) differences++;
      }
    }
    expect(differences, 1);
    final replaced = updated.days[day - 1].meals.firstWhere((m) => m.slotId == slot);
    expect(replaced.replacedByPatient, isTrue);
    expect(replaced.templateId, ok.assessment.templateId);
    final history = await svc.history();
    expect(history.first.trigger, 'patient_meal_replacement');
    // the same assessment cannot be used again on the new plan version
    final again = await svc.confirmReplacement(plan.planId, newGmpRequestId(), ok.assessmentId!);
    expect(again, isA<GmpReplacementRefused>());
    svc.close();
  }, timeout: const Timeout(Duration(minutes: 5)));
}
