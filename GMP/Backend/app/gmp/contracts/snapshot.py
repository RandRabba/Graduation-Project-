"""PatientSnapshot (A): everything Generate My Plan may know about one patient at one moment.

The backend assembles a snapshot from its stores (users, glucose_readings, meals, hba1c_records, plans,
plan_cycle_states ...) and hands it to the plan engine. The engine never queries the database itself, so a
snapshot is also the exact, reproducible record of what a plan was based on.

Status of each source in the current app (Documents/patient_interface), checked during Phase 1:
    profile.diabetes_type, date_of_birth, care_team ............ EXIST (users, caregiver_links)
    glucose_readings ........................................... EXIST (/glucose/readings; no reading context yet)
    meals ...................................................... NEW  (Meal Analysis backend, see meal_contract.py)
    hba1c_records, weight, activity, treatment_type, sex ....... NEW  (not stored anywhere yet)
    plans / cycle state / adherence evidence ................... NEW  (Generate My Plan)
"""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import AwareDatetime, Field, model_validator

from .common import (SCHEMA_VERSION, Contract, DataStatus, DiabetesType, GlucoseSource, PlanDuration,
                     ReadingContext, TaskCompletionState)
from .cycle import CareTeam, PlanCycleState, SafetyFlag
from .meal_contract import MealRecord
from .plan import AdherenceLevel, OutcomeResult, PlanKind, PlanStatus


class TreatmentType(str, Enum):
    """Context for SAFETY only (e.g. hypo awareness for insulin users). The system never changes treatment."""
    DIET_ONLY = "diet_only"
    ORAL_MEDICATION = "oral_medication"
    NON_INSULIN_INJECTABLE = "non_insulin_injectable"
    BASAL_INSULIN = "basal_insulin"
    MULTIPLE_DAILY_INJECTIONS = "multiple_daily_injections"
    INSULIN_PUMP = "insulin_pump"
    OTHER = "other"


class MonitoringMethod(str, Enum):
    CGM = "cgm"
    METER = "meter"
    MIXED = "mixed"


class ActivityLevel(str, Enum):
    SEDENTARY = "sedentary"
    LIGHT = "light"
    MODERATE = "moderate"
    ACTIVE = "active"


class DietaryPreference(str, Enum):
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    GLUTEN_FREE = "gluten_free"
    LACTOSE_FREE = "lactose_free"
    OTHER = "other"


class PatientProfile(Contract):
    patient_id: str
    diabetes_type: DiabetesType | None = None                       # exists in app
    date_of_birth: date | None = None                               # exists in app
    sex: str | None = Field(None, pattern="^(female|male)$")        # NEW, optional
    treatment_type: TreatmentType | None = None                     # NEW
    uses_insulin: bool | None = Field(None, description="NEW; derived from treatment_type when known")
    monitoring_method: MonitoringMethod | None = None               # NEW (can be inferred from reading sources)
    height_cm: float | None = Field(None, ge=50, le=250)            # NEW
    activity_level: ActivityLevel | None = None                     # NEW
    dietary_preferences: list[DietaryPreference] = Field(default_factory=list)   # NEW
    care_team: CareTeam                                             # exists (doctor_id, caregiver_links)

    @model_validator(mode="after")
    def _insulin(self):
        insulin = {TreatmentType.BASAL_INSULIN, TreatmentType.MULTIPLE_DAILY_INJECTIONS, TreatmentType.INSULIN_PUMP}
        if self.treatment_type and self.treatment_type != TreatmentType.OTHER and self.uses_insulin is not None:
            if self.uses_insulin != (self.treatment_type in insulin):
                raise ValueError("uses_insulin contradicts treatment_type")
        return self


class GlucoseReading(Contract):
    reading_id: str
    timestamp: AwareDatetime
    value_mg_dl: float = Field(ge=20, le=600)                       # same bounds as the backend's ReadingIn
    source: GlucoseSource
    context: ReadingContext = ReadingContext.UNKNOWN                # NEW (backend has free-text `note` only)
    linked_meal_id: str | None = None


class HbA1cSource(str, Enum):
    LAB = "lab"
    POINT_OF_CARE = "point_of_care"
    PATIENT_REPORTED = "patient_reported"


class HbA1cRecord(Contract):
    record_id: str
    measured_on: date
    value_percent: float = Field(ge=3, le=20, description="plausibility bounds for data entry, not clinical targets")
    source: HbA1cSource
    entered_by_role: str = Field(pattern="^(patient|doctor|system)$")


class ActivityRecord(Contract):
    record_id: str
    day: date
    activity_type: str = Field(max_length=60)
    duration_minutes: int = Field(ge=0, le=1440)
    source: str = Field(pattern="^(patient_reported|device)$")


class WeightRecord(Contract):
    record_id: str
    measured_on: date
    weight_kg: float = Field(ge=20, le=400)
    source: str = Field(pattern="^(patient_reported|device|clinic)$")


class Lifestyle(Contract):
    activity_records: list[ActivityRecord] = Field(default_factory=list)
    weight_records: list[WeightRecord] = Field(default_factory=list)


class PlanHistoryEntry(Contract):
    plan_id: str
    kind: PlanKind
    duration: PlanDuration
    status: PlanStatus
    start_date: date
    end_date: date
    outcome_result: OutcomeResult | None
    adherence_level: AdherenceLevel | None


class AdherenceEvidence(Contract):
    """One piece of evidence about the ACTIVE plan's tasks (check-ins or records that verify a task)."""
    evidence_id: str
    plan_id: str
    task_id: str
    due_date: date
    state: TaskCompletionState
    source: str = Field(pattern="^(patient_checkin|derived_from_meal_records|derived_from_glucose_records|derived_from_activity_records)$")
    recorded_at: AwareDatetime


class DataDomain(str, Enum):
    GLUCOSE = "glucose"
    MEALS = "meals"
    HBA1C = "hba1c"
    PROFILE = "profile"
    LIFESTYLE = "lifestyle"
    ADHERENCE = "adherence"


class DomainSufficiency(Contract):
    domain: DataDomain
    status: DataStatus
    observed: dict[str, float] = Field(default_factory=dict, description="e.g. {'days_with_readings': 9}")
    required: dict[str, float | None] = Field(default_factory=dict, description="from the config; null = not configured")
    reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unconfigured(self):
        if self.required and any(v is None for v in self.required.values()) and self.status in (
                DataStatus.SUFFICIENT, DataStatus.INSUFFICIENT, DataStatus.LIMITED):
            raise ValueError("sufficiency cannot be judged against an unconfigured rule: use 'unassessed'")
        return self


class MissingItem(Contract):
    field: str
    domain: DataDomain
    why_needed: str
    blocks: list[str] = Field(default_factory=list, description="features that cannot run without it")


class PatientSnapshot(Contract):
    schema_version: str = SCHEMA_VERSION
    snapshot_id: str
    patient_id: str
    generated_at: AwareDatetime
    window_start: date
    window_end: date
    profile: PatientProfile
    glucose_readings: list[GlucoseReading] = Field(default_factory=list)
    meals: list[MealRecord] = Field(default_factory=list)
    hba1c_records: list[HbA1cRecord] = Field(default_factory=list)
    lifestyle: Lifestyle = Field(default_factory=Lifestyle)
    plan_history: list[PlanHistoryEntry] = Field(default_factory=list)
    active_plan_id: str | None = None
    adherence_evidence: list[AdherenceEvidence] = Field(default_factory=list)
    cycle_state: PlanCycleState
    data_sufficiency: list[DomainSufficiency]
    safety_flags: list[SafetyFlag] = Field(default_factory=list)
    missing_information: list[MissingItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self):
        pid = self.patient_id
        if self.profile.patient_id != pid or self.cycle_state.patient_id != pid:
            raise ValueError("profile and cycle_state must belong to the snapshot's patient")
        if any(m.patient_id != pid for m in self.meals):
            raise ValueError("all meals must belong to the snapshot's patient")
        if any(m.is_demo for m in self.meals):
            raise ValueError("demo meal analyses must not be included in a snapshot")
        if self.window_end < self.window_start:
            raise ValueError("window_end before window_start")
        for name, items, key in [("glucose_readings", self.glucose_readings, "reading_id"), ("meals", self.meals, "meal_id"),
                                 ("hba1c_records", self.hba1c_records, "record_id")]:
            ids = [getattr(i, key) for i in items]
            if len(ids) != len(set(ids)):
                raise ValueError(f"duplicate ids in {name}")
        if any(r.timestamp > self.generated_at for r in self.glucose_readings):
            raise ValueError("readings cannot be newer than the snapshot")
        if any(m.eaten_at > self.generated_at for m in self.meals):
            raise ValueError("meals cannot be newer than the snapshot")
        if self.active_plan_id != self.cycle_state.active_plan_id:
            raise ValueError("active_plan_id must match cycle_state.active_plan_id")
        if any(e.plan_id != self.active_plan_id for e in self.adherence_evidence):
            raise ValueError("adherence evidence must belong to the active plan")
        domains = [d.domain for d in self.data_sufficiency]
        if sorted(domains, key=lambda d: d.value) != sorted(DataDomain, key=lambda d: d.value):
            raise ValueError("data_sufficiency must contain every domain exactly once")
        return self
