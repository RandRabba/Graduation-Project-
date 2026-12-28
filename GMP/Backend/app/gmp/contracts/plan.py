"""Plan contract (B): one generated plan with its targets, tasks, reviews and success criteria.

2.0.0 (GMP M1): a Plan document is IMMUTABLE content only. Everything that changes after generation - the plan's
status, task completions, progress, adherence and outcome evaluations - is NOT part of the plan any more: the plan
cycle state (cycle.PlanCycleState, see cycle.plan_status) is authoritative for the status, and completions /
evaluations are separate records (AdherenceEvidence check-ins; evaluation records in a later stage). The record types
below (StatusChange, TaskCompletion, ProgressMeasurement, AdherenceEvaluation, OutcomeEvaluation) stay defined for those
records. `migrated_from` marks a plan read from an older stored version (a legacy record): readable, never started.

Key separations enforced here
* Expected values have a KIND:
    clinical_target  - set by a clinician (documented source + approval status)
    expected_trend   - realistic, patient-specific direction derived from the patient's OWN history by a
                       documented rule (rule_id); may be used to judge the plan's outcome
    model_prediction - ML estimate with an uncertainty interval; informational only, NEVER a success criterion
* HbA1c is measured over months, not days: it may appear only in 3-month plans and only as a review item
  ("review when a new result is available"), never as a success criterion.
* Adherence (did tasks happen?) and outcome (did glucose improve as expected?) are evaluated separately and
  stored in separate objects. Insufficient data is its own result, never "unsuccessful".
* Tasks have no medication / insulin category, and their text is screened for dose-change language.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from enum import Enum

from pydantic import AwareDatetime, Field, model_validator

from .common import (DURATION_DAYS, DURATION_STRUCTURE, METRIC_UNITS, SCHEMA_VERSION, Contract, DataStatus,
                     GlucoseMetric, PlanDuration, TaskCompletionState, plan_end_date, review_dates)
from .text_safety import check_model_text, check_text

# Medication / insulin text screening lives in text_safety.py (a conservative software filter - see its docstring).
_check_text = check_text


# ------------------------------------------------------------------------------------------ enums
class PlanKind(str, Enum):
    INITIAL = "initial"                    # first plan of a cycle
    ADAPTED_SECOND = "adapted_second"      # the one adapted plan after an unsuccessful first plan


class PlanStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"                        # reached end_date (evaluation may follow)
    INTERRUPTED_CRITICAL = "interrupted_critical"  # stopped early by a critical safety event
    CANCELLED = "cancelled"                        # stopped by the patient


class TargetKind(str, Enum):
    CLINICAL_TARGET = "clinical_target"
    EXPECTED_TREND = "expected_trend"
    MODEL_PREDICTION = "model_prediction"


class Direction(str, Enum):
    INCREASE = "increase"
    DECREASE = "decrease"
    MAINTAIN = "maintain"
    NOT_APPLICABLE = "not_applicable"      # review-only items: no direction or value is implied


class TaskCategory(str, Enum):              # deliberately no "medication" / "insulin" category
    NUTRITION = "nutrition"
    CARBOHYDRATE_AWARENESS = "carbohydrate_awareness"
    FIBER = "fiber"
    PHYSICAL_ACTIVITY = "physical_activity"
    GLUCOSE_MONITORING = "glucose_monitoring"
    MEAL_LOGGING = "meal_logging"
    DATA_COLLECTION = "data_collection"
    SAFETY_AWARENESS = "safety_awareness"
    FOLLOW_UP = "follow_up"
    PROGRESS_REVIEW = "progress_review"


class Frequency(str, Enum):
    ONCE = "once"
    DAILY = "daily"
    DAYS_OF_WEEK = "days_of_week"
    TIMES_PER_WEEK = "times_per_week"


class VerificationMethod(str, Enum):
    PATIENT_CHECKIN = "patient_checkin"
    MEAL_RECORDS = "meal_records"
    GLUCOSE_RECORDS = "glucose_records"
    ACTIVITY_RECORDS = "activity_records"


class EvidenceSource(str, Enum):
    PATIENT_CHECKIN = "patient_checkin"
    DERIVED_FROM_MEAL_RECORDS = "derived_from_meal_records"
    DERIVED_FROM_GLUCOSE_RECORDS = "derived_from_glucose_records"
    DERIVED_FROM_ACTIVITY_RECORDS = "derived_from_activity_records"
    NONE = "none"


class ReviewKind(str, Enum):
    END_OF_WEEK = "end_of_week"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    END_OF_PLAN = "end_of_plan"
    HBA1C_REVIEW = "hba1c_review"          # triggered by a new HbA1c result, not by a date


class ReviewStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    INSUFFICIENT_DATA = "insufficient_data"
    CANCELLED = "cancelled"


class AdherenceLevel(str, Enum):
    CONFIRMED = "confirmed"               # evidence shows tasks were done
    PARTIAL = "partial"
    NO_EVIDENCE = "no_evidence"           # no evidence - NOT proof the patient did nothing
    UNKNOWN = "unknown"                   # too little evidence to say


class OutcomeResult(str, Enum):
    MET = "met"                           # glucose improved as expected
    NOT_MET = "not_met"                   # enough data, expected improvement not reached -> unsuccessful plan
    INSUFFICIENT_DATA = "insufficient_data"   # never counts as unsuccessful
    NOT_EVALUATED = "not_evaluated"       # interrupted / cancelled before evaluation


# ------------------------------------------------------------------------------------------ measurements
class MetricValue(Contract):
    metric: GlucoseMetric
    value: float | None
    unit: str
    n_observations: int = Field(ge=0)
    data_status: DataStatus

    @model_validator(mode="after")
    def _unit(self):
        if self.unit != METRIC_UNITS[self.metric]:
            raise ValueError(f"{self.metric.value} must be expressed in {METRIC_UNITS[self.metric]}")
        if self.value is None and self.data_status == DataStatus.SUFFICIENT:
            raise ValueError("a missing value cannot have data_status 'sufficient'")
        return self


class Baseline(Contract):
    computed_at: AwareDatetime
    window_start: date
    window_end: date
    metrics: list[MetricValue]
    snapshot_id: str


class TargetBasis(Contract):
    derived_from: str = Field(description="plain-language explanation of where the value comes from")
    rule_id: str | None = Field(None, description="documented rule that produced an expected_trend")
    clinical_source: str | None = Field(None, description="guideline / clinician order for a clinical_target")
    approval_status: str | None = Field(None, description="e.g. clinically_approved, existing_app_value_requires_clinical_validation")
    set_by: str | None = Field(None, description="clinician id for patient-specific clinical targets")
    model_id: str | None = None
    model_validation_status: str | None = Field(None, description="e.g. 'synthetic data only - not clinically validated'")


class Uncertainty(Contract):
    low: float
    high: float
    level_pct: float = Field(gt=0, lt=100, description="e.g. 80 for an 80 % interval")
    note: str | None = None

    @model_validator(mode="after")
    def _order(self):
        if self.low > self.high:
            raise ValueError("uncertainty low must be <= high")
        return self


class ExpectedOutcome(Contract):
    outcome_id: str
    metric: GlucoseMetric
    kind: TargetKind
    direction: Direction
    baseline_value: float | None
    target_value: float | None = None
    target_range: tuple[float, float] | None = None
    unit: str
    measurement_window_days: int = Field(ge=1, description="how many days of data the evaluation uses")
    evaluate_on: date | None = Field(None, description="null for result-triggered items such as HbA1c review")
    basis: TargetBasis
    uncertainty: Uncertainty | None = None
    used_for_success_evaluation: bool
    review_only: bool = Field(False, description="shown and discussed, never scored (e.g. HbA1c)")

    @model_validator(mode="after")
    def _rules(self):
        if self.unit != METRIC_UNITS[self.metric]:
            raise ValueError(f"{self.metric.value} must be expressed in {METRIC_UNITS[self.metric]}")
        if self.target_range and self.target_range[0] > self.target_range[1]:
            raise ValueError("target_range must be (low, high)")
        b = self.basis
        if self.kind == TargetKind.CLINICAL_TARGET and not (b.clinical_source and b.approval_status):
            raise ValueError("clinical_target needs basis.clinical_source and basis.approval_status")
        if self.kind == TargetKind.EXPECTED_TREND and not b.rule_id:
            raise ValueError("expected_trend needs basis.rule_id (the documented rule that produced it)")
        if self.kind == TargetKind.MODEL_PREDICTION:
            if not (b.model_id and b.model_validation_status and self.uncertainty):
                raise ValueError("model_prediction needs basis.model_id, basis.model_validation_status and uncertainty")
            if self.used_for_success_evaluation:
                raise ValueError("model predictions are informational and can never be success criteria")
        if self.used_for_success_evaluation and (b.model_id is not None or b.model_validation_status is not None):
            # indirect use of ML: a 'trend' or 'target' whose value was produced by a model is still a model prediction
            raise ValueError("a success criterion cannot be based on a model (basis.model_id / model_validation_status)")
        if self.metric == GlucoseMetric.HBA1C:
            if self.used_for_success_evaluation or not self.review_only:
                raise ValueError("HbA1c may only appear as a review item (review_only=true, not a success criterion)")
            if self.evaluate_on is not None:
                raise ValueError("HbA1c review is triggered by a new result, so evaluate_on must be null")
        if self.used_for_success_evaluation and self.review_only:
            raise ValueError("an item cannot be both review_only and a success criterion")
        if self.review_only and (self.direction != Direction.NOT_APPLICABLE or self.target_value is not None
                                 or self.target_range is not None):
            raise ValueError("review-only items imply no direction or value (direction='not_applicable', no target)")
        check_model_text(self)                          # basis.derived_from, uncertainty.note, ...
        return self


# ------------------------------------------------------------------------------------------ content
class PlanPhase(Contract):
    index: int = Field(ge=1)
    unit: str = Field(description="day_block (7 days), week (1 month) or month (3 months)")
    start_date: date
    end_date: date
    goal: str = Field(max_length=300)

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise ValueError("phase end_date before start_date")
        _check_text(self.goal)
        return self


class FocusArea(Contract):
    focus_area_id: str
    category: TaskCategory
    title: str = Field(max_length=120)
    evidence: list[str] = Field(description="patient-data facts that triggered this area")
    rule_id: str | None = Field(None, description="focus-area rule that fired (Phase 3)")
    priority: int = Field(ge=1, le=5, description="1 = highest")
    data_status: DataStatus

    @model_validator(mode="after")
    def _text(self):
        _check_text(self.title, *self.evidence)
        return self


class TaskSchedule(Contract):
    frequency: Frequency
    start_date: date
    end_date: date
    days_of_week: list[int] | None = Field(None, description="1 = Monday ... 7 = Sunday")
    times_per_week: int | None = Field(None, ge=1, le=7)
    time_hint: str | None = Field(None, max_length=60, description="e.g. 'before breakfast'")

    @model_validator(mode="after")
    def _consistent(self):
        if self.end_date < self.start_date:
            raise ValueError("task end_date before start_date")
        if self.frequency == Frequency.DAYS_OF_WEEK and not self.days_of_week:
            raise ValueError("days_of_week frequency needs days_of_week")
        if self.days_of_week and any(d < 1 or d > 7 for d in self.days_of_week):
            raise ValueError("days_of_week values must be 1..7")
        if self.frequency == Frequency.TIMES_PER_WEEK and not self.times_per_week:
            raise ValueError("times_per_week frequency needs times_per_week")
        if self.frequency == Frequency.ONCE and self.start_date != self.end_date:
            raise ValueError("a once task has start_date == end_date")
        _check_text(self.time_hint)
        return self

    def due_dates(self) -> list[date]:
        days = [self.start_date + timedelta(d) for d in range((self.end_date - self.start_date).days + 1)]
        if self.frequency in (Frequency.ONCE, Frequency.DAILY):
            return days
        if self.frequency == Frequency.DAYS_OF_WEEK:
            return [d for d in days if d.isoweekday() in (self.days_of_week or [])]
        return days      # times_per_week: any day counts; the target count is times_per_week per week


class Task(Contract):
    task_id: str
    focus_area_id: str
    phase_index: int = Field(ge=1)
    category: TaskCategory
    title: str = Field(max_length=120)
    details: str | None = Field(None, max_length=500)
    schedule: TaskSchedule
    verification: list[VerificationMethod] = Field(min_length=1)
    difficulty_level: int = Field(ge=1, le=3)
    action_library_id: str | None = Field(None, description="approved action this task came from (Phase 4)")
    safety_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _text(self):
        check_model_text(self)                          # title, details, safety_notes, schedule.time_hint ...
        return self


class TaskCompletion(Contract):
    task_id: str
    due_date: date
    state: TaskCompletionState
    source: EvidenceSource
    recorded_at: AwareDatetime
    evidence_ids: list[str] = Field(default_factory=list, description="meal / reading / activity / check-in ids")

    @model_validator(mode="after")
    def _evidence(self):
        if self.state in (TaskCompletionState.CONFIRMED, TaskCompletionState.PARTIAL) and self.source == EvidenceSource.NONE:
            raise ValueError("a confirmed / partial completion needs an evidence source")
        return self


class ProgressMeasurement(Contract):
    measured_at: AwareDatetime
    period_start: date
    period_end: date
    metrics: list[MetricValue]
    data_status: DataStatus


class Review(Contract):
    review_id: str
    kind: ReviewKind
    scheduled_for: date | None = Field(None, description="null for result-triggered reviews (HbA1c)")
    trigger: str = Field("date", description="'date' or 'new_hba1c_result'")
    status: ReviewStatus = ReviewStatus.PENDING
    completed_at: AwareDatetime | None = None
    summary: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def _trigger(self):
        if self.trigger == "date" and self.scheduled_for is None:
            raise ValueError("date-triggered reviews need scheduled_for")
        if self.kind == ReviewKind.HBA1C_REVIEW and (self.trigger != "new_hba1c_result" or self.scheduled_for is not None):
            raise ValueError("HbA1c reviews are triggered by a new result (trigger='new_hba1c_result', no date)")
        _check_text(self.summary)
        return self


# ------------------------------------------------------------------------------------------ evaluations
class AdherenceEvaluation(Contract):
    """How much EVIDENCE there is that the plan's tasks happened. Never inferred from glucose values."""
    evaluated_at: AwareDatetime
    level: AdherenceLevel
    tasks_due: int = Field(ge=0)
    confirmed: int = Field(ge=0)
    partial: int = Field(ge=0)
    no_evidence: int = Field(ge=0)
    unknown: int = Field(ge=0)
    note: str | None = None

    @model_validator(mode="after")
    def _counts(self):
        if self.confirmed + self.partial + self.no_evidence + self.unknown != self.tasks_due:
            raise ValueError("adherence counts must add up to tasks_due")
        return self


class OutcomeCheck(Contract):
    outcome_id: str
    observed_value: float | None
    expected_met: bool | None = Field(description="null when data was insufficient")
    data_status: DataStatus

    @model_validator(mode="after")
    def _evidence(self):
        if self.observed_value is not None and not math.isfinite(self.observed_value):
            raise ValueError("observed_value must be a finite number")
        if self.expected_met is not None:          # a verdict (met / not met) needs sufficient data and a value
            if self.data_status != DataStatus.SUFFICIENT:
                raise ValueError(f"check {self.outcome_id}: a met / not-met verdict requires data_status 'sufficient' "
                                 f"(got '{self.data_status.value}'); use expected_met=null")
            if self.observed_value is None:
                raise ValueError(f"check {self.outcome_id}: a met / not-met verdict requires an observed_value")
        return self


class OutcomeEvaluation(Contract):
    """Did glucose change as expected? Uses only glucose data and the plan's success criteria - never adherence."""
    # (The docstring above is part of the frozen JSON schema - keep it unchanged.)
    # Consistency between the result and its checks (each verdict already requires sufficient data, see OutcomeCheck):
    #   met               at least one check, and every check met
    #   not_met           at least one check not met
    #   insufficient_data no check not met, and not every check met (no checks at all = no usable data)
    #   not_evaluated     no check carries a verdict
    # Which outcome ids may be checked is verified against the plan (Plan / check_outcome_against_plan).
    evaluated_at: AwareDatetime
    result: OutcomeResult
    checks: list[OutcomeCheck] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [c.outcome_id for c in self.checks]
        if len(ids) != len(set(ids)):
            raise ValueError("each outcome can be checked only once per evaluation")
        verdicts = [c.expected_met for c in self.checks]
        if self.result == OutcomeResult.NOT_MET and False not in verdicts:
            raise ValueError("'not_met' requires at least one success check with sufficient data that was not met")
        if self.result == OutcomeResult.MET:
            if False in verdicts:
                raise ValueError("'met' cannot contain a failed success check")
            if not verdicts or None in verdicts:
                raise ValueError("'met' requires every success check to be met with sufficient data")
        if self.result == OutcomeResult.INSUFFICIENT_DATA:
            if False in verdicts:
                raise ValueError("'insufficient_data' cannot contain a failed check with sufficient data (that is 'not_met')")
            if verdicts and None not in verdicts:
                raise ValueError("'insufficient_data' requires at least one check without sufficient data")
        if self.result == OutcomeResult.NOT_EVALUATED and any(v is not None for v in verdicts):
            raise ValueError("'not_evaluated' cannot contain met / not-met verdicts")
        return self

    @property
    def counts_as_unsuccessful(self) -> bool:
        return self.result == OutcomeResult.NOT_MET


class StatusChange(Contract):
    status: PlanStatus
    at: AwareDatetime
    reason: str


class GenerationInfo(Contract):
    engine_version: str
    snapshot_id: str
    request_id: str = Field(description="idempotency key from the client; same key -> same plan, never a duplicate")
    narration: str = Field("template", description="template | groq (Phase 8)")
    config_version: str


# ------------------------------------------------------------------------------------------ the plan
class Plan(Contract):
    schema_version: str = SCHEMA_VERSION
    plan_id: str
    patient_id: str
    cycle_id: str
    kind: PlanKind
    sequence_in_cycle: int = Field(ge=1, le=2)
    previous_plan_id: str | None = None
    duration: PlanDuration
    start_date: date
    end_date: date
    created_at: AwareDatetime
    generation: GenerationInfo
    baseline: Baseline
    phases: list[PlanPhase]
    focus_areas: list[FocusArea]
    tasks: list[Task]
    expected_outcomes: list[ExpectedOutcome]
    reviews: list[Review]
    adaptation_notes: list[str] = Field(default_factory=list, description="what changed vs the previous plan and why")
    missing_information: list[str] = Field(default_factory=list)
    disclaimers: list[str] = Field(min_length=1)
    migrated_from: str | None = Field(None, description=(
        "set only when an older stored plan was upgraded on read (e.g. '1.0.0'): a legacy record that stays readable "
        "but never starts or replaces a plan; null for every plan created under the current version"))

    @model_validator(mode="after")
    def _structure(self):
        days = DURATION_DAYS[self.duration]
        if self.end_date != plan_end_date(self.start_date, self.duration):
            raise ValueError(f"a {self.duration.value} plan lasts {days} days: end_date must be {plan_end_date(self.start_date, self.duration)}")
        # cycle position
        if self.kind == PlanKind.INITIAL and (self.sequence_in_cycle != 1 or self.previous_plan_id):
            raise ValueError("an initial plan is sequence 1 with no previous_plan_id")
        if self.kind == PlanKind.ADAPTED_SECOND and (self.sequence_in_cycle != 2 or not self.previous_plan_id):
            raise ValueError("an adapted second plan is sequence 2 and must reference previous_plan_id")
        if self.kind == PlanKind.ADAPTED_SECOND and not self.adaptation_notes:
            raise ValueError("an adapted plan must explain what was adapted (adaptation_notes)")
        # phases: count, contiguity, coverage
        st = DURATION_STRUCTURE[self.duration]
        if len(self.phases) != st["phases"] or any(p.unit != st["phase_unit"] for p in self.phases):
            raise ValueError(f"a {self.duration.value} plan has {st['phases']} phase(s) of unit '{st['phase_unit']}'")
        cur = self.start_date
        for i, p in enumerate(sorted(self.phases, key=lambda p: p.index), start=1):
            if p.index != i or p.start_date != cur or (p.end_date - p.start_date).days + 1 != st["phase_days"]:
                raise ValueError("phases must be numbered 1..n, contiguous and of equal length")
            cur = p.end_date + timedelta(days=1)
        # reviews: every scheduled review date present, all inside the plan
        dated = sorted(r.scheduled_for for r in self.reviews if r.scheduled_for)
        if dated != review_dates(self.start_date, self.duration):
            raise ValueError(f"review dates must be {review_dates(self.start_date, self.duration)}")
        # tasks inside the plan, linked to existing phases / focus areas, unique ids
        fa = {f.focus_area_id for f in self.focus_areas}
        phase_by_idx = {p.index: p for p in self.phases}
        ids = [t.task_id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("task_id values must be unique")
        for t in self.tasks:
            if t.focus_area_id not in fa:
                raise ValueError(f"task {t.task_id} refers to unknown focus area {t.focus_area_id}")
            ph = phase_by_idx.get(t.phase_index)
            if not ph or t.schedule.start_date < ph.start_date or t.schedule.end_date > ph.end_date:
                raise ValueError(f"task {t.task_id} must be scheduled inside phase {t.phase_index}")
        # expected outcomes: HbA1c only as a 3-month review item
        for o in self.expected_outcomes:
            if o.metric == GlucoseMetric.HBA1C and self.duration != PlanDuration.THREE_MONTHS:
                raise ValueError("HbA1c can only be reviewed in 3-month plans (it reflects months, not days)")
            if o.evaluate_on and not (self.start_date <= o.evaluate_on <= self.end_date):
                raise ValueError(f"expected outcome {o.outcome_id} is evaluated outside the plan")
            if o.measurement_window_days > days:
                raise ValueError(f"expected outcome {o.outcome_id} needs more days than the plan has")
        out_ids = [o.outcome_id for o in self.expected_outcomes]
        if len(out_ids) != len(set(out_ids)):
            # a shared id would let a check on a model prediction be read as a check on a success criterion
            raise ValueError("expected outcome_id values must be unique")
        if self.migrated_from is not None and (type(self.migrated_from) is not str or not self.migrated_from
                                               or self.migrated_from == SCHEMA_VERSION):
            raise ValueError("migrated_from names an OLDER released version (or is null)")
        check_model_text(self)          # EVERY text field: disclaimers, missing_information, basis, hints, notes ...
        return self

    @property
    def success_criteria(self) -> list[ExpectedOutcome]:
        return [o for o in self.expected_outcomes if o.used_for_success_evaluation]


def check_outcome_against_plan(plan: Plan, outcome: OutcomeEvaluation) -> None:
    """An outcome evaluation may only score the plan's own success criteria.

    * unknown outcome ids are rejected;
    * outcomes that are not success criteria (model predictions, review-only items such as HbA1c, informational
      items) can never be scored - directly or by reusing an id;
    * 'met' must cover EVERY success criterion of the plan (a plan cannot be 'met' by checking only some of them).
    """
    by_id = {o.outcome_id: o for o in plan.expected_outcomes}
    success = {o.outcome_id for o in plan.success_criteria}
    for c in outcome.checks:
        o = by_id.get(c.outcome_id)
        if o is None:
            raise ValueError(f"outcome evaluation checks unknown outcome '{c.outcome_id}'")
        if c.outcome_id not in success:
            raise ValueError(f"outcome '{c.outcome_id}' ({o.kind.value}) is not a success criterion of this plan "
                             f"and cannot be used to judge it")
    if outcome.result == OutcomeResult.MET and {c.outcome_id for c in outcome.checks} != success:
        raise ValueError("'met' requires a check for every success criterion of the plan")
