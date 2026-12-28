"""GMP PatientDataBundle 1.0.0 - the System Backend's side of the API contract with the GMP Backend.

Mirror of dms_ml.meal_plan.contracts.PatientDataBundle (the GMP library owns the contract; this server only
produces it). Strict: unknown fields refused. Every field carries an explicit status - provided / not_collected /
unknown / not_applicable - and nothing is defaulted: missing allergy information is NEVER "no allergies".
The golden fixture tests/fixtures/gmp/patient_data_bundle_golden.json is produced from this model and is also
validated by the ML repository against the authoritative contract (tests/test_meal_plan_bundle_sync.py there).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FieldStatus = Literal["provided", "not_collected", "unknown", "not_applicable"]
ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Field(_Strict):
    status: FieldStatus
    source: str | None = Field(None, max_length=120)


class DateOfBirthField(_Field):
    value: date | None = None


class SexField(_Field):
    value: Literal["female", "male"] | None = None


class DiabetesTypeField(_Field):
    value: Literal["type1", "type2", "gestational", "prediabetes", "other"] | None = None
    patient_reported: bool = False


class MeasurementField(_Field):
    value: float | None = None
    unit: Literal["cm", "kg"]
    measured_on: date | None = None


class AllergyField(_Field):
    confirmed_none: bool = False
    allergens: tuple[str, ...] = ()


class ConditionEntry(_Strict):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    recorded_on: date | None = None


class ConditionsField(_Field):
    items: tuple[ConditionEntry, ...] = ()


class MedicationEntry(_Strict):
    name: str = Field(min_length=1, max_length=200)
    status: Literal["active"]


class MedicationsField(_Field):
    items: tuple[MedicationEntry, ...] = ()


class RestrictionsField(_Field):
    items: tuple[str, ...] = ()


class GlucoseReadingEntry(_Strict):
    reading_id: str = Field(pattern=ID)
    measured_at: datetime
    value_mg_dl: float = Field(ge=20, le=600)
    context: Literal["fasting", "pre_meal", "post_meal", "random", "unknown"] = "unknown"
    classification: Literal["normal", "abnormal_controlled", "critical", "unclassified"]
    classification_source: str | None = None


class GlucoseReadingsField(_Field):
    window_days: int = Field(ge=1, le=365)
    items: tuple[GlucoseReadingEntry, ...] = ()


class ConfirmedMealItem(_Strict):
    food_ref: str = Field(pattern=r"^(bahrain_fct:FOOD_\d{4}|usda_fdc:[1-9]\d{0,9})$")
    amount: float = Field(gt=0, le=5000)
    unit: Literal["g", "ml"]
    portion_source: Literal["user_entered", "ai_visual_estimate", "measured"]


class ConfirmedMeal(_Strict):
    meal_record_id: str = Field(pattern=ID)
    revision: int = Field(ge=1)
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"]
    eaten_at: datetime
    items: tuple[ConfirmedMealItem, ...] = Field(min_length=1)


class ConfirmedMealsField(_Field):
    items: tuple[ConfirmedMeal, ...] = ()


class TargetsField(_Field):
    target_set: dict | None = None


class PatientDataBundle(_Strict):
    schema_version: Literal["1.0.0"] = "1.0.0"
    patient_id: str = Field(pattern=ID)
    generated_at: datetime
    source: str
    date_of_birth: DateOfBirthField
    sex: SexField
    diabetes_type: DiabetesTypeField
    height: MeasurementField
    weight: MeasurementField
    allergies: AllergyField
    conditions: ConditionsField
    medications: MedicationsField
    dietary_restrictions: RestrictionsField
    glucose_readings: GlucoseReadingsField
    confirmed_meals: ConfirmedMealsField
    nutrition_targets: TargetsField

    @model_validator(mode="after")
    def _no_value_without_provided(self):
        for name in ("date_of_birth", "sex", "diabetes_type", "height", "weight"):
            f = getattr(self, name)
            if (f.status == "provided") != (f.value is not None):
                raise ValueError(f"{name}: a value exactly when provided")
        return self


class DoctorAuthorizationOut(_Strict):
    linked: Literal[True]
    doctor_uid: str
