"""Patient nutritional assessment: the patient-data bundle + request + policy -> ONE structured statement of what the
plan must satisfy and whether it may proceed. Nothing is invented: no calorie requirement, carbohydrate limit,
macronutrient split or threshold is computed here. Requirements come ONLY from the supplied (approved) TargetSet.

Every input field is classified:
    requirement   required (the plan cannot proceed without it) / optional (used when available) / not_used /
                  undetermined (whether it is required depends on a generation policy, and none is approved)
    status        available / missing / invalid / contradictory / not_approved
and every nutritional requirement is listed with its scope (daily or a slot), bounds, unit and provenance.

Checks (all objective - no clinical judgement)
  * required fields present (allergy status, diabetes type, nutritional targets, policy-required measurements,
    conditions / medications / restrictions when the policy requires their status) - eligibility.check_eligibility;
  * targets approved, effective for the whole plan, matching the configured slots - targets.check_targets;
  * INVALID data: dates in the future relative to the bundle (date of birth, measurements, readings, confirmed
    meals) - such optional data are reported and NOT used;
  * CONTRADICTORY targets: a daily minimum that the per-slot maxima can never reach, or slot minimums that exceed
    the daily maximum (arithmetic infeasibility - the plan would otherwise fail later without a clear reason).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, computed_field

from .contracts import (ID, NUTRIENT_UNITS, REQUEST_ID, Contract, GenerationRefusal, GenerationRequest, MissingInfo,
                        NutrientKey, PatientDataBundle, RefusalReason, SlotCategoryMapping, SlotConfiguration, SlotSpec, TargetSet,
                        UtcDatetime)
from .eligibility import check_eligibility
from .policy import GenerationPolicy
from .targets import check_targets

ASSESSMENT_VERSION = "1.0.0"
TARGET_CODES = frozenset({"targets_missing", "targets_not_approved", "targets_not_effective",
                          "targets_incomplete_for_slots", "targets_invalid"})


class AssessmentItem(Contract):
    field: str = Field(pattern=r"^[a-z][a-z0-9_.]{1,60}$")
    requirement: Literal["required", "optional", "not_used", "undetermined"]
    status: Literal["available", "missing", "invalid", "contradictory", "not_approved"]
    detail: str = Field("", max_length=300)


class NutritionalRequirement(Contract):
    scope: str = Field(pattern=r"^(daily|breakfast|lunch|dinner|snack_[1-4])$")
    nutrient: NutrientKey
    minimum: float | None = None
    maximum: float | None = None
    unit: str
    source_kind: Literal["clinician_entered", "approved_method", "synthetic_test"]
    approval_status: Literal["approved", "pending_approval", "released", "synthetic_test"]
    target_set: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}@\d+\.\d+\.\d+$",
                            description="'<target_set_id>@<version>'")


class NutritionalAssessment(Contract):
    assessment_version: Literal["1.0.0"] = ASSESSMENT_VERSION
    patient_id: str = Field(pattern=ID)
    request_id: str = Field(pattern=REQUEST_ID)
    assessed_at: UtcDatetime
    proceed: bool
    items: tuple[AssessmentItem, ...]
    requirements: tuple[NutritionalRequirement, ...] = ()
    targeted_nutrients: tuple[str, ...] = ()
    refusal_reasons: tuple[RefusalReason, ...] = ()
    usable_confirmed_meals: tuple[str, ...] = Field((), description="meal_record_ids that may be preserved")

    @computed_field
    @property
    def blocking_issues(self) -> tuple[RefusalReason, ...]:
        """Everything that stops a plan (= refusal_reasons); empty when the plan may proceed."""
        return self.refusal_reasons

    @computed_field
    @property
    def warnings(self) -> tuple[AssessmentItem, ...]:
        """Non-blocking: information that is missing or invalid but not required (it is reported and not used)."""
        return tuple(i for i in self.items if i.requirement in ("optional", "undetermined", "not_used")
                     and i.status in ("missing", "invalid"))

    @property
    def refusal_stage(self) -> str:
        codes = {r.code for r in self.refusal_reasons}
        if "policy_not_approved" in codes:
            return "policy"
        return "targets" if codes and codes <= TARGET_CODES else "eligibility"


def _requirements(ts: TargetSet) -> list[NutritionalRequirement]:
    out = []
    scopes = [("daily", ts.daily)] + sorted(ts.per_slot.items())
    for scope, ranges in scopes:
        for nutrient in sorted(ranges):
            r = ranges[nutrient]
            out.append(NutritionalRequirement(
                scope=scope, nutrient=nutrient, minimum=r.minimum, maximum=r.maximum, unit=NUTRIENT_UNITS[nutrient],
                source_kind=ts.provenance.kind, approval_status=ts.provenance.approval_status,
                target_set=f"{ts.target_set_id}@{ts.version}"))
    return out


def target_contradictions(ts: TargetSet) -> list[str]:
    """Arithmetic infeasibility of the targets themselves (no clinical judgement)."""
    problems = []
    for nutrient, day in ts.daily.items():
        slot_ranges = [r.get(nutrient) for r in ts.per_slot.values()]
        if day.minimum is not None and all(r is not None and r.maximum is not None for r in slot_ranges):
            reachable = sum(r.maximum for r in slot_ranges)
            if reachable < day.minimum:
                problems.append(f"{nutrient}: the daily minimum {day.minimum} exceeds the sum of the per-slot maxima "
                                f"{reachable:g}")
        mins = [r.minimum for r in slot_ranges if r is not None and r.minimum is not None]
        if day.maximum is not None and sum(mins) > day.maximum:
            problems.append(f"{nutrient}: the per-slot minimums ({sum(mins):g}) exceed the daily maximum {day.maximum}")
    return problems


def _without_policy(bundle: PatientDataBundle, request: GenerationRequest) -> list[RefusalReason]:
    """No approved generation policy: report that first, and still check what is ALWAYS required."""
    reasons = [RefusalReason(code="policy_not_approved", field="policy",
                             detail="no clinically approved meal-plan policy is configured")]
    if bundle.patient_id != request.patient_id:
        reasons.append(RefusalReason(code="patient_mismatch", field="patient_id",
                                     detail="the patient data belong to another patient"))
    if bundle.allergies.status != "provided":
        reasons.append(RefusalReason(code="allergy_information_missing", field="allergies",
                                     detail=f"allergy information is {bundle.allergies.status}"))
    if bundle.diabetes_type.status != "provided":
        reasons.append(RefusalReason(code="diabetes_type_missing", field="diabetes_type",
                                     detail=f"diabetes type is {bundle.diabetes_type.status}"))
    return reasons


def assess_patient(bundle: PatientDataBundle, request: GenerationRequest, policy: GenerationPolicy | None,
                   now: datetime) -> NutritionalAssessment:
    """``policy`` None = no approved policy: policy-dependent fields are 'undetermined' and the assessment blocks."""
    reasons = check_eligibility(bundle, request, policy)[0] if policy is not None else _without_policy(bundle, request)
    items: list[AssessmentItem] = []
    ref_time = bundle.generated_at
    today = ref_time.date()

    def item(field, requirement, status, detail=""):
        items.append(AssessmentItem(field=field, requirement=requirement, status=status, detail=detail[:300]))

    def presence(field, required, f):
        level = "undetermined" if required is None else "required" if required else "optional"
        if f.status == "provided":
            item(field, level, "available")
        else:
            item(field, level, "missing", f"status {f.status}")

    def policy_says(value):
        return None if policy is None else value

    presence("allergies", True, bundle.allergies)
    presence("diabetes_type", True, bundle.diabetes_type)
    required_fields = () if policy is None else policy.required_patient_fields
    for name in ("date_of_birth", "sex", "height", "weight"):
        presence(name, policy_says(name in required_fields), getattr(bundle, name))
    presence("conditions", policy_says(policy and policy.require_known_conditions), bundle.conditions)
    presence("medications", policy_says(policy and policy.require_known_medications), bundle.medications)
    presence("dietary_restrictions", policy_says(policy and policy.require_known_restrictions),
             bundle.dietary_restrictions)
    presence("glucose_readings", False, bundle.glucose_readings)

    # invalid (future-dated) data ------------------------------------------------------------------------------
    def invalidate(field, detail, required):
        for i, it in enumerate(items):
            if it.field == field:
                items[i] = it.model_copy(update={"status": "invalid", "detail": detail})
        if required:
            reasons.append(RefusalReason(code="patient_data_invalid", field=field, detail=detail))

    dob = bundle.date_of_birth
    if dob.status == "provided" and dob.value > today:
        invalidate("date_of_birth", "date of birth is in the future", "date_of_birth" in required_fields)
    for name in ("height", "weight"):
        m = getattr(bundle, name)
        if m.status == "provided" and m.measured_on > today:
            invalidate(name, f"{name} was measured in the future", name in required_fields)
    if any(r.measured_at > ref_time for r in bundle.glucose_readings.items):
        invalidate("glucose_readings", "a reading is dated after the bundle was generated", False)

    meals = bundle.confirmed_meals
    future = [m.meal_record_id for m in meals.items if m.eaten_at > ref_time]
    usable = tuple(m.meal_record_id for m in meals.items if m.eaten_at <= ref_time)
    if meals.status != "provided":
        item("confirmed_meals", "optional", "missing", f"status {meals.status}: no meal can be preserved")
    elif future:
        item("confirmed_meals", "optional", "invalid",
             f"{len(future)} meal(s) dated after the bundle are not used for preservation")
    else:
        item("confirmed_meals", "optional", "available")

    # targets ----------------------------------------------------------------------------------------------------
    requirements, targeted = [], ()
    ts_field = bundle.nutrition_targets
    if ts_field.status != "provided" or ts_field.target_set is None:
        item("nutrition_targets", "required", "missing", f"status {ts_field.status}; never defaulted")
        reasons.append(RefusalReason(code="targets_missing", field="nutrition_targets",
                                     detail=f"nutritional targets are {ts_field.status}; they are never defaulted"))
    else:
        ts = ts_field.target_set
        _, t_reasons = check_targets(bundle, request)
        contradictions = target_contradictions(ts)
        if contradictions:
            item("nutrition_targets", "required", "contradictory", "; ".join(contradictions))
            t_reasons.append(RefusalReason(code="targets_invalid", field="nutrition_targets",
                                           detail="; ".join(contradictions)[:400]))
        elif any(r.code == "targets_not_approved" for r in t_reasons):
            item("nutrition_targets", "required", "not_approved", ts.provenance.approval_status)
        elif t_reasons:
            item("nutrition_targets", "required", "invalid", "; ".join(r.detail for r in t_reasons))
        else:
            item("nutrition_targets", "required", "available",
                 f"{ts.target_set_id}@{ts.version} ({ts.provenance.kind}, {ts.provenance.approval_status})")
        reasons += t_reasons
        requirements = _requirements(ts)
        targeted = ts.targeted_nutrients

    # de-duplicate reasons (eligibility and targets can report the same mismatch) ---------------------------------
    seen, unique = set(), []
    for r in reasons:
        key = (r.code, r.field)
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return NutritionalAssessment(patient_id=bundle.patient_id, request_id=request.request_id, assessed_at=now,
                                 proceed=not unique, items=tuple(items), requirements=tuple(requirements),
                                 targeted_nutrients=targeted, refusal_reasons=tuple(unique),
                                 usable_confirmed_meals=usable)


# ------------------------------------------------------------------------------ request helpers (one definition)
SLOT_ORDER = {"breakfast": 1, "snack_1": 2, "lunch": 3, "snack_2": 4, "dinner": 5, "snack_3": 6, "snack_4": 7}
_MAIN_SLOTS = ("breakfast", "lunch", "dinner")


# The slot-category mapping decided for GMP (Phase 3 authorization, 27 Dec 2026). It is a configuration passed in by
# the caller (the GMP Backend), not built into the slot logic: another approved mapping can be passed instead.
APPROVED_SLOT_CATEGORY_MAPPING = SlotCategoryMapping(
    mapping_id="gmp-slot-categories", version="1.0.0",
    categories={"breakfast": "breakfast", "snack_1": "morning_snack", "lunch": "lunch", "snack_2": "afternoon_snack",
                "dinner": "dinner", "snack_3": "evening_snack", "snack_4": "evening_snack"},
    decided_by="GMP project decision, Phase 3 authorization 2026-12-27 (snack 1 morning, snack 2 afternoon, "
               "snacks 3 and 4 evening)")


def slot_configuration_for(ts: TargetSet | None, mapping: SlotCategoryMapping | None = None) -> SlotConfiguration:
    """The slots are the ones the approved targets define (never assumed; breakfast, lunch and dinner are not added
    when the approved structure leaves them out). Without targets there is nothing to plan; the three main slots are
    used only to describe the request - the assessment then refuses (targets_missing) before any slot is used.
    ``mapping``: the slot-category mapping; each slot then carries its meal category (None = meal type only, the
    behaviour before Phase 3). A slot the mapping does not name is refused (never guessed)."""
    ids = sorted(ts.per_slot, key=lambda s: SLOT_ORDER.get(s, 99)) if ts is not None else list(_MAIN_SLOTS)
    if mapping is not None:
        unmapped = [s for s in ids if s not in mapping.categories]
        if unmapped:
            raise ValueError(f"the slot-category mapping has no category for {', '.join(unmapped)}")
    specs = tuple(SlotSpec(slot_id=s, meal_type="snack" if s.startswith("snack_") else s, order=SLOT_ORDER[s],
                           category=mapping.categories[s] if mapping is not None else None)
                  for s in ids)
    if ts is None:
        return SlotConfiguration(configuration_id="no-targets", version="0.0.0", slots=specs)
    return SlotConfiguration(configuration_id=f"targets.{ts.target_set_id}"[:128], version=ts.version, slots=specs)


def assess_plan_request(bundle: PatientDataBundle, *, request_id: str, duration_days: int, start_date: date,
                        time_zone: str, data_use: str, policy: GenerationPolicy | None, now: datetime,
                        trigger: str = "patient_request", trigger_event_id: str | None = None,
                        slot_mapping: SlotCategoryMapping | None = None
                        ) -> tuple[NutritionalAssessment, GenerationRequest]:
    """Assess a patient for a plan request described by its parameters (what an API receives). ``slot_mapping``: the
    slot-category mapping to apply (the GMP Backend passes the approved one); None = meal types only."""
    request = GenerationRequest(request_id=request_id, patient_id=bundle.patient_id, requested_at=now,
                                duration_days=duration_days, start_date=start_date, time_zone=time_zone,
                                slot_configuration=slot_configuration_for(bundle.nutrition_targets.target_set,
                                                                          slot_mapping),
                                data_use=data_use, trigger=trigger, trigger_event_id=trigger_event_id)
    return assess_patient(bundle, request, policy, now), request


_EFFECT = {"missing": "not available; not used by this plan (the plan follows the supplied nutritional targets)",
           "invalid": "dated in the future relative to the patient data; not used by this plan"}


def assessment_notes(assessment: NutritionalAssessment) -> list[MissingInfo]:
    """Non-blocking information gaps, as plan / refusal notes."""
    return [MissingInfo(field=i.field, status=i.status, effect=_EFFECT[i.status]) for i in assessment.warnings
            if i.field not in ("confirmed_meals", "glucose_readings")]


def refusal_from_assessment(assessment: NutritionalAssessment, request: GenerationRequest,
                            now: datetime) -> GenerationRefusal:
    if assessment.proceed:
        raise ValueError("the assessment allows the plan; there is nothing to refuse")
    return GenerationRefusal(request_id=request.request_id, patient_id=request.patient_id, refused_at=now,
                             stage=assessment.refusal_stage, reasons=assessment.refusal_reasons,
                             missing_information=tuple(assessment_notes(assessment)))
