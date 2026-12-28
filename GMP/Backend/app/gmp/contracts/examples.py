"""Synthetic, illustrative examples of every contract. Used by the tests and by scripts/export_plan_contracts.py.

Everything here is invented demo data for ONE fictional patient. Values shown as expected outcomes are
placeholders that demonstrate the STRUCTURE; real values will come from documented rules (Phase 2-3) and the
clinical configuration. No clinical target is asserted here.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .common import (DURATION_STRUCTURE, METRIC_UNITS, DataStatus, DiabetesType, GlucoseMetric, GlucoseSource,
                     MealType, PlanDuration, ReadingContext, plan_end_date, review_dates)
from .cycle import CareTeam, new_cycle_state
from .meal_contract import MealAnalysisInfo, MealItem, MealRecord, MealSource, Nutrients
from .plan import (Baseline, Direction, ExpectedOutcome, FocusArea, Frequency, GenerationInfo, MetricValue, Plan,
                   PlanKind, PlanPhase, Review, ReviewKind, TargetBasis, TargetKind,
                   Task, TaskCategory, TaskSchedule, Uncertainty, VerificationMethod)
from .snapshot import (ActivityRecord, DataDomain, DomainSufficiency, GlucoseReading, HbA1cRecord, HbA1cSource,
                       Lifestyle, MissingItem, MonitoringMethod, PatientProfile, PatientSnapshot, TreatmentType)

UTC = timezone.utc
PATIENT = "pat_demo_001"
NOW = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)
START = date(2026, 11, 18)
CARE = CareTeam(doctor_id="doc_demo_01", caregiver_id="cg_demo_01", caregiver_link_active=True)
DISCLAIMER = ("This plan supports self-management. It does not replace your doctor and never changes "
              "medication or insulin. Contact your care team for medical decisions.")


def _item(item_id, name, food_id, grams, carbs, protein, fat, fiber, sugar, kcal, gi, conf):
    return MealItem(item_id=item_id, name=name, food_id=food_id, quantity_g=grams, glycemic_index=gi, confidence=conf,
                    nutrients=Nutrients(carbohydrates_g=carbs, protein_g=protein, fat_g=fat, fiber_g=fiber,
                                        sugar_g=sugar, calories_kcal=kcal))


def example_meals() -> list[MealRecord]:
    items1 = [_item("i1", "White pita bread", "ING019", 120, 66.8, 10.9, 1.4, 2.6, 1.6, 335.8, 68, .91),
              _item("i2", "Hummus", "ING030", 80, 11.4, 6.3, 7.7, 4.8, 0.3, 140.6, 6, .86),
              _item("i3", "Tea with sugar", None, 250, 5.0, 0.0, 0.0, 0.0, 5.0, 20.0, 65, .80)]
    items2 = [_item("j1", "Grilled chicken breast", "ING080", 140, 0.0, 43.4, 5.0, 0.0, 0.0, 218.6, None, .93),
              _item("j2", "Brown rice (cooked)", "ING002", 160, 36.8, 4.2, 1.4, 2.9, 0.6, 171.0, 68, .88)]

    def meal(mid, at, mtype, items):
        tot = {k: round(sum(getattr(i.nutrients, k) for i in items), 1)
               for k in ["carbohydrates_g", "protein_g", "fat_g", "fiber_g", "sugar_g", "calories_kcal"]}
        return MealRecord(meal_id=mid, patient_id=PATIENT, eaten_at=at, logged_at=at + timedelta(minutes=3),
                          meal_type=mtype, source=MealSource.PHOTO_ANALYSIS, items=items, totals=Nutrients(**tot),
                          total_weight_g=sum(i.quantity_g for i in items), glycemic_load=None, user_confirmed=True,
                          analysis=MealAnalysisInfo(analysis_id=f"an_{mid}", model_name="meal-analyzer",
                                                    model_version="0.1.0", analyzed_at=at + timedelta(minutes=1),
                                                    overall_confidence=.87, is_demo=False))
    return [meal("meal_0001", datetime(2026, 11, 16, 7, 40, tzinfo=UTC), MealType.BREAKFAST, items1),
            meal("meal_0002", datetime(2026, 11, 16, 13, 30, tzinfo=UTC), MealType.LUNCH, items2)]


def example_snapshot() -> PatientSnapshot:
    readings = [
        GlucoseReading(reading_id="r1", timestamp=datetime(2026, 11, 16, 7, 25, tzinfo=UTC), value_mg_dl=162, source=GlucoseSource.METER, context=ReadingContext.FASTING),
        GlucoseReading(reading_id="r2", timestamp=datetime(2026, 11, 16, 9, 45, tzinfo=UTC), value_mg_dl=231, source=GlucoseSource.METER, context=ReadingContext.POST_MEAL, linked_meal_id="meal_0001"),
        GlucoseReading(reading_id="r3", timestamp=datetime(2026, 11, 16, 13, 20, tzinfo=UTC), value_mg_dl=148, source=GlucoseSource.MANUAL, context=ReadingContext.PRE_MEAL, linked_meal_id="meal_0002"),
        GlucoseReading(reading_id="r4", timestamp=datetime(2026, 11, 16, 22, 10, tzinfo=UTC), value_mg_dl=171, source=GlucoseSource.METER, context=ReadingContext.BEDTIME),
    ]
    unassessed = "sufficiency rule not configured yet (clinical_safety_config.json data_sufficiency)"
    suff = [
        DomainSufficiency(domain=DataDomain.GLUCOSE, status=DataStatus.UNASSESSED,
                          observed={"days_with_readings": 1, "readings_per_day": 4},
                          required={"min_days_with_glucose_readings": None}, reasons=[unassessed]),
        DomainSufficiency(domain=DataDomain.MEALS, status=DataStatus.UNASSESSED, observed={"days_with_logged_meals": 1},
                          required={"min_days_with_logged_meals": None}, reasons=[unassessed]),
        DomainSufficiency(domain=DataDomain.HBA1C, status=DataStatus.UNASSESSED, observed={"results": 2, "days_since_last": 33},
                          required={"result_overdue_after_days": None}, reasons=[unassessed]),
        DomainSufficiency(domain=DataDomain.PROFILE, status=DataStatus.LIMITED, observed={"fields_present": 5},
                          reasons=["height_cm and sex missing"]),
        DomainSufficiency(domain=DataDomain.LIFESTYLE, status=DataStatus.LIMITED, observed={"activity_records": 1},
                          reasons=["only one activity record; no weight record"]),
        DomainSufficiency(domain=DataDomain.ADHERENCE, status=DataStatus.NOT_AVAILABLE, reasons=["no active plan yet"]),
    ]
    return PatientSnapshot(
        snapshot_id="snap_demo_0001", patient_id=PATIENT, generated_at=NOW,
        window_start=date(2026, 8, 19), window_end=date(2026, 11, 16),
        profile=PatientProfile(patient_id=PATIENT, diabetes_type=DiabetesType.TYPE2, date_of_birth=date(1969, 4, 2),
                               treatment_type=TreatmentType.ORAL_MEDICATION, uses_insulin=False,
                               monitoring_method=MonitoringMethod.METER, care_team=CARE),
        glucose_readings=readings, meals=example_meals(),
        hba1c_records=[HbA1cRecord(record_id="h1", measured_on=date(2026, 7, 20), value_percent=8.4, source=HbA1cSource.LAB, entered_by_role="doctor"),
                       HbA1cRecord(record_id="h2", measured_on=date(2026, 10, 15), value_percent=8.0, source=HbA1cSource.LAB, entered_by_role="patient")],
        lifestyle=Lifestyle(activity_records=[ActivityRecord(record_id="a1", day=date(2026, 11, 15), activity_type="walking",
                                                             duration_minutes=20, source="patient_reported")]),
        cycle_state=new_cycle_state(PATIENT, NOW).model_copy(update={"cycle_id": "cyc_demo_0001"}),
        data_sufficiency=suff,
        missing_information=[
            MissingItem(field="profile.height_cm", domain=DataDomain.PROFILE, why_needed="body-size context for activity tasks", blocks=[]),
            MissingItem(field="profile.sex", domain=DataDomain.PROFILE, why_needed="optional context", blocks=[]),
            MissingItem(field="clinical_safety_config.data_sufficiency.*", domain=DataDomain.GLUCOSE,
                        why_needed="decide whether there is enough glucose data to evaluate a plan",
                        blocks=["outcome evaluation", "expected-trend targets"]),
        ])


# ------------------------------------------------------------------------------------------ plans
_PHASE_GOALS = {
    PlanDuration.SEVEN_DAYS: ["Build the habit: check glucose after breakfast and log meals"],
    PlanDuration.ONE_MONTH: ["Week 1 - observe: log meals and post-breakfast readings",
                             "Week 2 - first change: whole-wheat bread at breakfast",
                             "Week 3 - add: one vegetable or legume serving daily",
                             "Week 4 - consolidate and review"],
    PlanDuration.THREE_MONTHS: ["Month 1 - foundation: monitoring and meal logging routine",
                                "Month 2 - build: breakfast swap and daily fibre",
                                "Month 3 - consolidate; review HbA1c when a new result is available"],
}


def _metric(m: GlucoseMetric, value, n, status=DataStatus.UNASSESSED):
    return MetricValue(metric=m, value=value, unit=METRIC_UNITS[m], n_observations=n, data_status=status)


def example_plan(duration: PlanDuration, *, kind: PlanKind = PlanKind.INITIAL, previous_plan_id: str | None = None) -> Plan:
    st = DURATION_STRUCTURE[duration]
    end = plan_end_date(START, duration)
    phases = [PlanPhase(index=i + 1, unit=st["phase_unit"],
                        start_date=START + timedelta(days=i * st["phase_days"]),
                        end_date=START + timedelta(days=(i + 1) * st["phase_days"] - 1), goal=g)
              for i, g in enumerate(_PHASE_GOALS[duration])]
    focus = [FocusArea(focus_area_id="fa_post_breakfast", category=TaskCategory.CARBOHYDRATE_AWARENESS,
                       title="Glucose after breakfast", priority=1, data_status=DataStatus.UNASSESSED,
                       evidence=["Post-breakfast reading 231 mg/dL on 16 Nov (1 reading)",
                                 "Breakfast contained 66.8 g carbohydrate from white pita"]),
             FocusArea(focus_area_id="fa_monitoring", category=TaskCategory.GLUCOSE_MONITORING,
                       title="More complete glucose records", priority=2, data_status=DataStatus.UNASSESSED,
                       evidence=["Readings on 1 day in the last 90 days"])]
    tasks = []
    for p in phases:
        tasks.append(Task(task_id=f"t_{p.index}_check", focus_area_id="fa_monitoring", phase_index=p.index,
                          category=TaskCategory.GLUCOSE_MONITORING, title="Check glucose 2 hours after breakfast",
                          schedule=TaskSchedule(frequency=Frequency.DAYS_OF_WEEK, start_date=p.start_date,
                                                end_date=p.end_date, days_of_week=[1, 3, 5], time_hint="2 h after breakfast"),
                          verification=[VerificationMethod.GLUCOSE_RECORDS], difficulty_level=1))
        tasks.append(Task(task_id=f"t_{p.index}_log", focus_area_id="fa_post_breakfast", phase_index=p.index,
                          category=TaskCategory.MEAL_LOGGING, title="Log breakfast with Meal Analysis",
                          schedule=TaskSchedule(frequency=Frequency.DAILY, start_date=p.start_date, end_date=p.end_date,
                                                time_hint="breakfast"),
                          verification=[VerificationMethod.MEAL_RECORDS], difficulty_level=1))
    window = min(7, (end - START).days + 1) if duration == PlanDuration.SEVEN_DAYS else 14
    outcomes = [
        ExpectedOutcome(outcome_id="o_post_meal", metric=GlucoseMetric.MEAN_POST_MEAL_RISE, kind=TargetKind.EXPECTED_TREND,
                        direction=Direction.DECREASE, baseline_value=None, target_value=None, unit="mg/dL",
                        measurement_window_days=window, evaluate_on=end, used_for_success_evaluation=True,
                        basis=TargetBasis(rule_id="trend.post_meal_rise.v0-not-configured",
                                          derived_from="patient's own post-breakfast readings; magnitude comes from "
                                                       "expected_outcome_rules once configured")),
        ExpectedOutcome(outcome_id="o_pred_breakfast", metric=GlucoseMetric.MEAN_POST_MEAL_RISE, kind=TargetKind.MODEL_PREDICTION,
                        direction=Direction.DECREASE, baseline_value=None, target_value=None, unit="mg/dL",
                        measurement_window_days=1, evaluate_on=None, used_for_success_evaluation=False,
                        basis=TargetBasis(model_id="glucose_2h@phase6", derived_from="2-hour meal-response model, usual breakfast vs swapped breakfast",
                                          model_validation_status="synthetic data only - not clinically validated"),
                        uncertainty=Uncertainty(low=-25, high=5, level_pct=80, note="illustrative interval; method defined in a later phase")),
    ]
    if duration == PlanDuration.THREE_MONTHS:
        outcomes.append(ExpectedOutcome(
            outcome_id="o_hba1c_review", metric=GlucoseMetric.HBA1C, kind=TargetKind.EXPECTED_TREND,
            direction=Direction.NOT_APPLICABLE, baseline_value=8.0, unit="%", measurement_window_days=84, evaluate_on=None,
            used_for_success_evaluation=False, review_only=True,
            basis=TargetBasis(rule_id="review.hba1c_on_new_result.v0",
                              derived_from="last lab result 8.0 % (15 Oct). Reviewed with the patient when a new result "
                                           "is entered; no HbA1c value is promised")))
    rkind = {PlanDuration.SEVEN_DAYS: ReviewKind.END_OF_WEEK, PlanDuration.ONE_MONTH: ReviewKind.WEEKLY,
             PlanDuration.THREE_MONTHS: ReviewKind.MONTHLY}[duration]
    reviews = [Review(review_id=f"rv_{i + 1}", kind=ReviewKind.END_OF_PLAN if d == end else rkind, scheduled_for=d)
               for i, d in enumerate(review_dates(START, duration))]
    if duration == PlanDuration.THREE_MONTHS:
        reviews.append(Review(review_id="rv_hba1c", kind=ReviewKind.HBA1C_REVIEW, trigger="new_hba1c_result"))
    plan_id = f"plan_demo_{duration.value}" + ("_adapted" if kind == PlanKind.ADAPTED_SECOND else "")
    return Plan(
        plan_id=plan_id, patient_id=PATIENT, cycle_id="cyc_demo_0001", kind=kind,
        sequence_in_cycle=2 if kind == PlanKind.ADAPTED_SECOND else 1, previous_plan_id=previous_plan_id,
        duration=duration, start_date=START, end_date=end, created_at=NOW,
        generation=GenerationInfo(engine_version="0.0.0-contract-example", snapshot_id="snap_demo_0001",
                                  request_id=f"req_demo_{duration.value}", narration="template",
                                  config_version="0.1.0-unvalidated"),
        baseline=Baseline(computed_at=NOW, window_start=date(2026, 8, 19), window_end=date(2026, 11, 16), snapshot_id="snap_demo_0001",
                          metrics=[_metric(GlucoseMetric.MEAN_GLUCOSE, 178.0, 4), _metric(GlucoseMetric.READINGS_PER_DAY, 4.0, 4),
                                   _metric(GlucoseMetric.DAYS_WITH_READINGS, 1.0, 1),
                                   _metric(GlucoseMetric.MEAN_POST_MEAL_RISE, None, 0, DataStatus.INSUFFICIENT),
                                   _metric(GlucoseMetric.HBA1C, 8.0, 1)]),
        phases=phases, focus_areas=focus, tasks=tasks, expected_outcomes=outcomes, reviews=reviews,
        adaptation_notes=["Tasks simplified: fewer check days than plan 1 (adherence evidence was partial)"]
        if kind == PlanKind.ADAPTED_SECOND else [],
        missing_information=["Expected-improvement magnitudes are not configured (expected_outcome_rules)",
                             "Not enough post-meal readings to compute a baseline post-meal rise"],
        disclaimers=[DISCLAIMER])
