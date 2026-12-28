"""GMP MealPlan contracts, schema 1.0.0. This is the single authoritative definition (the GMP Backend imports it).

Compatibility rules
* ``MEAL_PLAN_SCHEMA_VERSION`` follows semantic versioning. A new optional field is a MINOR change; renaming,
  removing or re-typing a field, or tightening a rule, is a MAJOR change. Readers refuse a document whose major
  version differs from theirs (every document carries ``schema_version`` as a Literal).
* The old task / phase ``Plan`` contract (GMP backend ``app.gmp.contracts.plan`` and its copy ``dms_ml.plan``) is
  NOT the meal-plan model and is not extended here.

Integrity rules enforced by the contract itself (structure only - arithmetic, targets, allergens and provenance are
re-checked by validator.py, which never trusts the stored numbers)
* durations 7 / 14 / 30 / 90 days; end_date = start_date + duration - 1; one PlanDay per date, consecutive;
* every configured slot exactly once per day, in configuration order;
* every item references a food in the plan's ``foods`` table; production plans contain only real namespaced refs
  (``bahrain_fct:FOOD_xxxx``, ``usda_fdc:<fdcId>``); synthetic ``ING###`` ids are refused everywhere;
* missing nutrient values are intervals with an unknown upper bound - never 0;
* a ``MealPlan`` exists only with a PASSED validation report bound to the exact content (content SHA-256);
  a failed generation is a ``GenerationRefusal``, never an incomplete MealPlan.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, field_validator, \
    model_serializer, model_validator

MEAL_PLAN_SCHEMA_VERSION = "1.0.0"
# Plan CONTENT (MealPlanDraft / MealPlan) is at 1.1.0: MealChange.fixes added (optional, so 1.0.0 plans still read).
PLAN_CONTENT_VERSION = "1.1.0"
PATIENT_BUNDLE_VERSION = "1.0.0"
SUPPORTED_DURATIONS = (7, 14, 30, 90)

NutrientKey = Literal["energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g"]
NUTRIENT_KEYS: tuple[str, ...] = ("energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g")
NUTRIENT_UNITS = {"energy_kcal": "kcal", "carbohydrate_g": "g", "protein_g": "g", "fat_g": "g", "fiber_g": "g"}
NutrientState = Literal["reported", "not_defined", "trace", "below_limit", "excluded", "not_reported"]
MealType = Literal["breakfast", "lunch", "dinner", "snack"]
# The six meal categories (Phase 3). A slot and a template are matched on the category when both carry one; the meal
# type stays the coarse class (the three snack categories are all meal type "snack").
MealCategory = Literal["breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner", "evening_snack"]
MEAL_CATEGORIES: tuple[str, ...] = ("breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner", "evening_snack")
CATEGORY_MEAL_TYPE: dict[str, str] = {"breakfast": "breakfast", "morning_snack": "snack", "lunch": "lunch",
                                      "afternoon_snack": "snack", "dinner": "dinner", "evening_snack": "snack"}
DataUse = Literal["production", "synthetic_test"]
Unit = Literal["g", "ml"]
FieldStatus = Literal["provided", "not_collected", "unknown", "not_applicable"]
AllergenCode = Literal["cereals_containing_gluten", "crustaceans", "eggs", "fish", "peanuts", "soybeans", "milk",
                       "tree_nuts", "celery", "mustard", "sesame", "sulphites", "lupin", "molluscs"]
ALLERGEN_CODES: tuple[str, ...] = AllergenCode.__args__
DietaryRestriction = Literal["vegetarian", "vegan", "gluten_free", "lactose_free"]
DIETARY_RESTRICTIONS: tuple[str, ...] = ("vegetarian", "vegan", "gluten_free", "lactose_free")
GlucoseClassification = Literal["normal", "abnormal_controlled", "critical", "unclassified"]

REAL_FOOD_REF = r"bahrain_fct:FOOD_\d{4}|usda_fdc:[1-9]\d{0,9}"
TEST_FOOD_REF = r"synthetic_test:[A-Z][A-Z0-9_]{0,39}"
FOOD_REF_RE = re.compile(rf"^(?:{REAL_FOOD_REF}|{TEST_FOOD_REF})$")
REAL_FOOD_REF_RE = re.compile(rf"^(?:{REAL_FOOD_REF})$")
ING_RE = re.compile(r"ING\d{3}")
ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
REQUEST_ID = r"^[A-Za-z0-9_-]{8,64}$"
SEMVER = r"^\d+\.\d+\.\d+$"
SHA256 = r"^[0-9a-f]{64}$"
SLOT_ID = r"^(breakfast|lunch|dinner|snack_[1-4])$"
TEST_PREFIX = "test-"
# What started a plan version. "patient_meal_replacement" (replacement.py): the patient replaced ONE meal of the active
# plan; every other meal is copied unchanged and the whole plan is validated again.
PlanTrigger = Literal["patient_request", "critical_glucose_regeneration", "controlled_glucose_update",
                      "patient_meal_replacement"]
PATIENT_TRIGGERS = ("patient_request", "patient_meal_replacement")
# Value basis of a published nutrient value (from the source's own derivation codes; D7 priority measured >
# calculated > estimated). "not_stated" = no derivation published - kept separate, never counted as estimated.
ValueBasis = Literal["measured", "calculated", "estimated", "not_stated"]


def _utc(v: datetime) -> datetime:
    return v.astimezone(timezone.utc)


def _not_a_number(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        raise ValueError("timestamps must be ISO-8601 with a timezone, not numbers")
    return v


UtcDatetime = Annotated[AwareDatetime, BeforeValidator(_not_a_number), AfterValidator(_utc)]


def _food_ref(v: str) -> str:
    if ING_RE.search(v):
        raise ValueError("synthetic ING### identifiers are never valid food references")
    if not FOOD_REF_RE.fullmatch(v):
        raise ValueError(f"not a namespaced food reference: {v!r}")
    return v


FoodRef = Annotated[str, AfterValidator(_food_ref)]
Amount = Annotated[float, Field(gt=0, le=5000, allow_inf_nan=False)]


class Contract(BaseModel):
    """Strict, immutable base: unknown fields refused, strings stripped, instances frozen."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def canonical_json(obj: Any) -> str:
    """Deterministic JSON used for every content hash (sorted keys, no whitespace, UTF-8 kept)."""
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------- slots and request
def _drop_none(data: dict, names: tuple[str, ...]) -> dict:
    """Optional fields added in Phase 3 are left out of the serialised form when absent, so the content hashes of
    documents written before they existed do not change."""
    for name in names:
        if name in data and data[name] in (None, (), []):
            data.pop(name)
    return data


class SlotSpec(Contract):
    slot_id: str = Field(pattern=SLOT_ID)
    meal_type: MealType
    order: int = Field(ge=1, le=20)
    category: MealCategory | None = Field(None, description="the slot's meal category (from the slot-category mapping); "
                                                             "None = matched on the meal type only")

    @model_validator(mode="after")
    def _type(self):
        expected = "snack" if self.slot_id.startswith("snack_") else self.slot_id
        if self.meal_type != expected:
            raise ValueError(f"slot {self.slot_id} must have meal_type {expected}")
        if self.category is not None and CATEGORY_MEAL_TYPE[self.category] != self.meal_type:
            raise ValueError(f"slot {self.slot_id}: category {self.category} is not a {self.meal_type} category")
        return self

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_none(handler(self), ("category",))


class SlotConfiguration(Contract):
    """The patient's approved meal structure: breakfast, lunch and dinner each AT MOST once (none is mandatory - the
    approved structure decides), 0-4 snacks, at least one slot. The configuration is an explicit input, never assumed."""
    configuration_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    slots: tuple[SlotSpec, ...] = Field(min_length=1, max_length=7)

    @model_validator(mode="after")
    def _shape(self):
        ids = [s.slot_id for s in self.slots]
        if len(ids) != len(set(ids)):
            raise ValueError("slot ids must be unique")
        for main in ("breakfast", "lunch", "dinner"):
            if ids.count(main) > 1:
                raise ValueError(f"{main} may appear at most once")
        if sum(1 for s in ids if s.startswith("snack_")) > 4:
            raise ValueError("at most four snacks")
        orders = [s.order for s in self.slots]
        if orders != sorted(orders) or len(set(orders)) != len(orders):
            raise ValueError("slots must be listed in strictly increasing order")
        return self

    @property
    def slot_ids(self) -> tuple[str, ...]:
        return tuple(s.slot_id for s in self.slots)


class SlotCategoryMapping(Contract):
    """Which meal category each slot of an approved meal structure has. Configurable and versioned: it is an explicit
    input (never inferred from a meal name). Main slots keep their own category; snack slots get a snack category."""
    mapping_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    categories: dict[str, MealCategory]
    decided_by: str = Field(min_length=1, max_length=200, description="who decided this mapping, and when")

    @model_validator(mode="after")
    def _v(self):
        for slot, cat in self.categories.items():
            if not re.match(SLOT_ID, slot):
                raise ValueError(f"unknown slot {slot!r}")
            expected = "snack" if slot.startswith("snack_") else slot
            if CATEGORY_MEAL_TYPE[cat] != expected:
                raise ValueError(f"slot {slot} cannot have category {cat}")
        return self


class CategoryAssignment(Contract):
    """One meal category of a template / recipe, with the reason it was assigned and its review. 'proposed' = drafted,
    not reviewed (never usable for real patients); 'reviewed' names the reviewer and date."""
    category: MealCategory
    reason: str = Field(min_length=10, max_length=300)
    # "released": part of a released template set (reviewed_by = the release id) - no approver needed
    status: Literal["proposed", "reviewed", "released", "synthetic_test"]
    reviewed_by: str | None = Field(None, pattern=ID)
    reviewed_at: str | None = Field(None, max_length=40)

    @model_validator(mode="after")
    def _v(self):
        if self.status in ("reviewed", "released") and not (self.reviewed_by and self.reviewed_at):
            raise ValueError("a reviewed / released category names its reviewer or release and date")
        if self.status == "proposed" and (self.reviewed_by or self.reviewed_at):
            raise ValueError("a proposed category has no reviewer yet")
        if self.status == "synthetic_test" and self.reviewed_by and not self.reviewed_by.startswith(TEST_PREFIX):
            raise ValueError("synthetic_test categories use 'test-' reviewers")
        return self


class GenerationRequest(Contract):
    schema_version: Literal["1.0.0"] = MEAL_PLAN_SCHEMA_VERSION
    request_id: str = Field(pattern=REQUEST_ID, description="client idempotency key")
    patient_id: str = Field(pattern=ID, description="the authenticated Firebase uid (never taken from a payload)")
    requested_at: UtcDatetime
    duration_days: Literal[7, 14, 30, 90]
    start_date: date
    time_zone: str = Field(min_length=1, max_length=64)
    slot_configuration: SlotConfiguration
    data_use: DataUse
    trigger: PlanTrigger = "patient_request"
    trigger_event_id: str | None = Field(None, pattern=ID)

    @field_validator("time_zone")
    @classmethod
    def _zone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("time_zone must be an IANA zone name") from None
        return v

    @model_validator(mode="after")
    def _trigger(self):
        if (self.trigger in PATIENT_TRIGGERS) == (self.trigger_event_id is not None):
            raise ValueError("a glucose-triggered request names its event; a patient request does not")
        return self

    @property
    def end_date(self) -> date:
        return self.start_date + timedelta(days=self.duration_days - 1)


# ------------------------------------------------------------------------------------------------------ targets
class NutrientRange(Contract):
    minimum: float | None = Field(None, gt=0, le=20000, allow_inf_nan=False)
    maximum: float | None = Field(None, gt=0, le=20000, allow_inf_nan=False)

    @model_validator(mode="after")
    def _bounds(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError("a target range needs a minimum and/or a maximum (missing is not 'no limit')")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum above maximum")
        return self

    def contains(self, value: float) -> bool:
        return (self.minimum is None or value >= self.minimum) and (self.maximum is None or value <= self.maximum)


class TargetProvenance(Contract):
    kind: Literal["clinician_entered", "approved_method", "synthetic_test"]
    supplied_by: str = Field(pattern=ID)
    supplier_role: Literal["clinician", "dietitian", "approved_method", "test"]
    source: str = Field(min_length=1, max_length=200)
    source_reference: str | None = Field(None, min_length=1, max_length=120)
    recorded_at: UtcDatetime
    # "released": calculated by a released target protocol (no approver); "pending_approval": entered and submitted
    approval_status: Literal["approved", "pending_approval", "released", "synthetic_test"]
    approved_by: str | None = Field(None, pattern=ID)
    approved_at: UtcDatetime | None = None
    method_id: str | None = Field(None, pattern=ID)
    method_version: str | None = Field(None, pattern=SEMVER)

    @model_validator(mode="after")
    def _consistent(self):
        test = (self.kind == "synthetic_test", self.supplier_role == "test", self.approval_status == "synthetic_test",
                self.supplied_by.startswith(TEST_PREFIX))
        if any(test) and not all(test):
            raise ValueError("synthetic_test targets: kind, role, approval and a 'test-' supplier must all agree")
        if self.kind == "clinician_entered" and self.supplier_role not in ("clinician", "dietitian"):
            raise ValueError("clinician-entered targets come from a clinician or dietitian")
        if (self.kind == "approved_method") != (self.supplier_role == "approved_method"):
            raise ValueError("approved_method targets name the method as supplier")
        if self.kind == "approved_method" and not (self.method_id and self.method_version):
            raise ValueError("approved_method targets name the method id and version")
        if self.approval_status == "released" and self.kind != "approved_method":
            raise ValueError("only targets calculated by a released protocol are 'released'")
        if (self.approval_status == "approved") != (self.approved_by is not None and self.approved_at is not None):
            raise ValueError("approved targets record who approved them and when (and only approved ones do)")
        return self


class TargetSet(Contract):
    """Daily and per-slot nutritional targets. Path A: entered by a clinician / dietitian. Path B: an APPROVED
    calculation method (registry empty). Nothing is defaulted; a nutrient without a range is simply not targeted."""
    schema_version: Literal["1.0.0"] = MEAL_PLAN_SCHEMA_VERSION
    target_set_id: str = Field(pattern=ID)
    version: str = Field(pattern=SEMVER)
    patient_id: str = Field(pattern=ID)
    data_use: DataUse
    effective_from: date
    effective_until: date | None = None
    daily: dict[NutrientKey, NutrientRange] = Field(min_length=1)
    per_slot: dict[str, dict[NutrientKey, NutrientRange]] = Field(min_length=1)
    provenance: TargetProvenance

    @model_validator(mode="after")
    def _consistent(self):
        if (self.data_use == "synthetic_test") != (self.provenance.kind == "synthetic_test"):
            raise ValueError("synthetic_test target sets carry synthetic_test provenance (and only they do)")
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValueError("effective_until before effective_from")
        for slot_id, ranges in self.per_slot.items():
            if not re.fullmatch(SLOT_ID, slot_id):
                raise ValueError(f"unknown slot id {slot_id!r}")
            if not ranges:
                raise ValueError(f"slot {slot_id} has no targets")
        # arithmetic feasibility only (no clinical judgement): the slot minimums must fit under the daily maximum
        for key, day in self.daily.items():
            mins = [r[key].minimum for r in self.per_slot.values() if key in r and r[key].minimum is not None]
            if day.maximum is not None and sum(mins) > day.maximum:
                raise ValueError(f"{key}: slot minimums exceed the daily maximum")
        return self

    @property
    def targeted_nutrients(self) -> tuple[str, ...]:
        keys = set(self.daily) | {k for r in self.per_slot.values() for k in r}
        return tuple(k for k in NUTRIENT_KEYS if k in keys)


# ------------------------------------------------------------------------------------------------ patient data
class _StatusField(Contract):
    status: FieldStatus
    source: str | None = Field(None, max_length=120)

    def _value_iff_provided(self, has_value: bool):
        if (self.status == "provided") != has_value:
            raise ValueError("a value is present exactly when the status is 'provided'")


class DateOfBirthField(_StatusField):
    value: date | None = None

    @model_validator(mode="after")
    def _v(self):
        self._value_iff_provided(self.value is not None)
        return self


class SexField(_StatusField):
    value: Literal["female", "male"] | None = None

    @model_validator(mode="after")
    def _v(self):
        self._value_iff_provided(self.value is not None)
        return self


class DiabetesTypeField(_StatusField):
    value: Literal["type1", "type2", "gestational", "prediabetes", "other"] | None = None
    patient_reported: bool = False

    @model_validator(mode="after")
    def _v(self):
        self._value_iff_provided(self.value is not None)
        return self


class MeasurementField(_StatusField):
    value: float | None = Field(None, gt=0, le=500, allow_inf_nan=False)
    unit: Literal["cm", "kg"]
    measured_on: date | None = None

    @model_validator(mode="after")
    def _v(self):
        self._value_iff_provided(self.value is not None)
        if self.value is not None and self.measured_on is None:
            raise ValueError("a measurement records when it was measured")
        return self


class AllergyField(_StatusField):
    """'provided' means confirmed: either confirmed_none or a non-empty allergen list. Anything else is unknown -
    missing allergy information never means 'no allergies'."""
    confirmed_none: bool = False
    allergens: tuple[AllergenCode, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status == "provided":
            if self.confirmed_none == bool(self.allergens):
                raise ValueError("provided allergy information is either confirmed_none or a non-empty list")
        elif self.confirmed_none or self.allergens:
            raise ValueError("allergens or confirmed_none only with status 'provided'")
        if len(set(self.allergens)) != len(self.allergens):
            raise ValueError("duplicate allergen")
        return self


class ConditionEntry(Contract):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    recorded_on: date | None = None


class ConditionsField(_StatusField):
    items: tuple[ConditionEntry, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status != "provided" and self.items:
            raise ValueError("conditions are listed only with status 'provided' (an empty provided list = none)")
        return self


class MedicationEntry(Contract):
    """Name and status only: GMP never reads or changes doses."""
    name: str = Field(min_length=1, max_length=200)
    status: Literal["active"]


class MedicationsField(_StatusField):
    items: tuple[MedicationEntry, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status != "provided" and self.items:
            raise ValueError("medications are listed only with status 'provided'")
        return self


class RestrictionsField(_StatusField):
    items: tuple[DietaryRestriction, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status != "provided" and self.items:
            raise ValueError("restrictions are listed only with status 'provided'")
        return self


class GlucoseReadingEntry(Contract):
    reading_id: str = Field(pattern=ID)
    measured_at: UtcDatetime
    value_mg_dl: float = Field(ge=20, le=600, allow_inf_nan=False)
    context: Literal["fasting", "pre_meal", "post_meal", "random", "unknown"] = "unknown"
    classification: GlucoseClassification = Field(description="the AUTHORITATIVE classification from the source "
                                                              "system; GMP never classifies readings itself")
    classification_source: str | None = Field(None, max_length=120)


class GlucoseReadingsField(_StatusField):
    window_days: int = Field(ge=1, le=365)
    items: tuple[GlucoseReadingEntry, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status != "provided" and self.items:
            raise ValueError("readings are listed only with status 'provided'")
        return self


class ConfirmedMealItem(Contract):
    food_ref: FoodRef
    amount: Amount
    unit: Unit
    portion_source: Literal["user_entered", "ai_visual_estimate", "measured"]


class ConfirmedMeal(Contract):
    meal_record_id: str = Field(pattern=ID)
    revision: int = Field(ge=1)
    meal_type: MealType
    eaten_at: UtcDatetime
    items: tuple[ConfirmedMealItem, ...] = Field(min_length=1, max_length=40)

    @property
    def is_measured(self) -> bool:
        return all(i.portion_source == "measured" for i in self.items)


class ConfirmedMealsField(_StatusField):
    items: tuple[ConfirmedMeal, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.status != "provided" and self.items:
            raise ValueError("meals are listed only with status 'provided'")
        keys = [(m.meal_record_id, m.revision) for m in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate meal record revision")
        return self


class TargetsField(_StatusField):
    target_set: TargetSet | None = None

    @model_validator(mode="after")
    def _v(self):
        self._value_iff_provided(self.target_set is not None)
        return self


class PatientDataBundle(Contract):
    """What the System Backend patient-data API returns for ONE patient. Every field has an explicit status;
    nothing is defaulted. Ownership of the data stays with the System Backend."""
    schema_version: Literal["1.0.0"] = PATIENT_BUNDLE_VERSION
    patient_id: str = Field(pattern=ID)
    generated_at: UtcDatetime
    source: str = Field(min_length=1, max_length=120)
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
    def _consistent(self):
        if self.height.unit != "cm" or self.weight.unit != "kg":
            raise ValueError("height is in cm and weight in kg")
        ts = self.nutrition_targets.target_set
        if ts is not None and ts.patient_id != self.patient_id:
            raise ValueError("the target set belongs to another patient")
        return self


class PatientDataSnapshot(Contract):
    """Auditable, hash-bound copy of the bundle used for ONE generation request."""
    snapshot_id: str = Field(pattern=ID)
    request_id: str = Field(pattern=REQUEST_ID)
    patient_id: str = Field(pattern=ID)
    created_at: UtcDatetime
    bundle: PatientDataBundle
    bundle_sha256: str = Field(pattern=SHA256)

    @model_validator(mode="after")
    def _bound(self):
        if self.bundle.patient_id != self.patient_id:
            raise ValueError("snapshot and bundle patient differ")
        if sha256_of(self.bundle) != self.bundle_sha256:
            raise ValueError("bundle_sha256 does not match the bundle content")
        return self


def derive_seed(request_id: str, snapshot_sha256: str) -> str:
    """The deterministic generation seed: same request + same patient data -> same seed -> same plan."""
    return hashlib.sha256(f"gmp-seed|{request_id}|{snapshot_sha256}".encode()).hexdigest()[:16]


def make_snapshot(bundle: PatientDataBundle, *, request_id: str, created_at: datetime) -> PatientDataSnapshot:
    digest = sha256_of(bundle)
    return PatientDataSnapshot(snapshot_id=f"snap-{request_id}-{digest[:12]}", request_id=request_id,
                               patient_id=bundle.patient_id, created_at=created_at, bundle=bundle,
                               bundle_sha256=digest)


# ------------------------------------------------------------------------------------------------------- foods
class FoodNutrient(Contract):
    state: NutrientState
    value: float | None = Field(None, ge=0, allow_inf_nan=False)
    limit: float | None = Field(None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _v(self):
        if (self.state == "reported") != (self.value is not None):
            raise ValueError("a value is present exactly when the state is 'reported'")
        if (self.state == "below_limit") != (self.limit is not None):
            raise ValueError("a limit is present exactly when the state is 'below_limit'")
        return self


class NutrientSource(Contract):
    """Source attribution and value classification of ONE engine nutrient value, copied from the source record (never
    recalculated, relabelled or inferred). D7: measured > calculated > estimated; 'not_stated' is its own class."""
    source_nutrient: str = Field(min_length=1, max_length=20, description="the source's nutrient number, e.g. '208'")
    basis: ValueBasis
    derivation_code: str | None = Field(None, max_length=20)


class FoodSnapshot(Contract):
    """One record of one source, as published (values per the source's own basis), plus usability.
    ``nutrient_sources`` (optional, added for D7): per REPORTED engine nutrient, which source nutrient it is and its
    value basis. Absent = not classified (e.g. synthetic test foods) - never read as 'measured'."""
    food_ref: FoodRef
    source: Literal["bahrain_fct", "usda_fdc", "synthetic_test"]
    source_record_id: str = Field(min_length=1, max_length=40)
    name_en: str = Field(min_length=1, max_length=200)
    name_ar: str | None = Field(None, max_length=200)
    food_kind: Literal["prepared_dish", "packaged_product", "generic_food", "synthetic_test_food"]
    basis_amount: float = Field(gt=0)
    basis_unit: Unit
    basis_status: Literal["confirmed", "ambiguous_printed_basis"]
    nutrients: dict[NutrientKey, FoodNutrient]
    review_status: str = Field(min_length=1, max_length=40)
    quality_flags: tuple[str, ...] = ()
    source_version: str = Field(min_length=1, max_length=120)
    source_sha256: str | None = Field(None, pattern=SHA256)
    allergen_data: Literal["reviewed", "unreviewed", "synthetic_test", "per_allergen"]
    contains_allergens: tuple[AllergenCode, ...] = ()
    # per allergen group (allergen_data "per_allergen"): present / may_contain / absent / unknown. Unknown is NEVER
    # allergen-free. contains_allergens then lists exactly the present + may_contain groups.
    allergen_status: dict[AllergenCode, Literal["present", "may_contain", "absent", "unknown"]] | None = None
    dietary_attributes: dict[DietaryRestriction, Literal["compatible", "incompatible", "unknown"]]
    usable: bool
    unusable_reasons: tuple[str, ...] = ()
    nutrient_sources: dict[NutrientKey, NutrientSource] | None = None

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_none(handler(self), ("nutrient_sources", "allergen_status"))

    @model_validator(mode="after")
    def _v(self):
        if f"{self.source}:{self.source_record_id}" != self.food_ref:
            raise ValueError("food_ref must be '<source>:<source_record_id>'")
        if (self.source == "synthetic_test") != (self.food_kind == "synthetic_test_food"):
            raise ValueError("only synthetic_test foods have kind synthetic_test_food")
        if (self.source == "synthetic_test") != (self.allergen_data == "synthetic_test"):
            raise ValueError("synthetic allergen data only for synthetic foods")
        if self.allergen_data == "unreviewed" and self.contains_allergens:
            raise ValueError("unreviewed allergen data cannot list allergens (unknown is not 'none')")
        if (self.allergen_data == "per_allergen") != (self.allergen_status is not None):
            raise ValueError("per-allergen data carries a status for every allergen group (and only it does)")
        if self.allergen_status is not None:
            if set(self.allergen_status) != set(ALLERGEN_CODES):
                raise ValueError("per-allergen data covers every allergen group (use 'unknown')")
            listed = {g for g, st in self.allergen_status.items() if st in ("present", "may_contain")}
            if set(self.contains_allergens) != listed:
                raise ValueError("contains_allergens must list exactly the present / may_contain groups")
        if set(self.nutrients) != set(NUTRIENT_KEYS):
            raise ValueError("every nutrient key is present with an explicit state")
        if set(self.dietary_attributes) != set(DIETARY_RESTRICTIONS):
            raise ValueError("every dietary attribute is present (use 'unknown')")
        if self.usable == bool(self.unusable_reasons):
            raise ValueError("unusable foods list their reasons, usable foods list none")
        for key in self.nutrient_sources or {}:
            if self.nutrients[key].state != "reported":
                raise ValueError(f"{key}: a source attribution is given only for a reported value")
        return self


# ------------------------------------------------------------------------------------------------- plan content
class NutrientInterval(Contract):
    """lower is a certain bound (>= 0); upper None = unknown. exact <=> lower == upper from reported values."""
    lower: float = Field(ge=0, allow_inf_nan=False)
    upper: float | None = Field(None, ge=0, allow_inf_nan=False)
    exact: bool

    @model_validator(mode="after")
    def _v(self):
        if self.exact and self.upper != self.lower:
            raise ValueError("an exact value has upper == lower")
        if self.upper is not None and self.upper < self.lower:
            raise ValueError("upper below lower")
        return self


Totals = dict[NutrientKey, NutrientInterval]
TargetCheck = dict[NutrientKey, Literal["within", "below", "above", "not_targeted"]]


class PlannedItem(Contract):
    item_id: str = Field(pattern=r"^i\d{1,3}$")
    food_ref: FoodRef
    amount: Amount
    unit: Unit
    portion_origin: Literal["template", "scaled", "preserved", "adjusted", "substituted"]
    nutrients: Totals

    @model_validator(mode="after")
    def _keys(self):
        if set(self.nutrients) != set(NUTRIENT_KEYS):
            raise ValueError("every nutrient key is present")
        return self


class TemplateRef(Contract):
    template_id: str = Field(pattern=r"^MT-[A-Z0-9-]{3,40}$")
    version: str = Field(pattern=SEMVER)


class SourceMealRef(Contract):
    meal_record_id: str = Field(pattern=ID)
    revision: int = Field(ge=1)


class MealChange(Contract):
    kind: Literal["portion_adjustment", "ingredient_substitution"]
    item_id: str = Field(pattern=r"^i\d{1,3}$")
    from_food_ref: FoodRef
    to_food_ref: FoodRef
    from_amount: Amount
    to_amount: Amount
    unit: Unit
    substitution_rule_id: str | None = Field(None, pattern=ID)
    nutrient_effect: dict[NutrientKey, float] = Field(description="to minus from, for exact nutrients only")
    fixes: tuple[str, ...] = Field((), description="WHY the meal was changed: the slot-target checks the ORIGINAL "
                                                   "meal failed, e.g. 'carbohydrate_g:above' (schema 1.1.0)")

    @field_validator("fixes")
    @classmethod
    def _fixes(cls, v):
        for f in v:
            if not re.fullmatch(r"(energy_kcal|carbohydrate_g|protein_g|fat_g|fiber_g):(below|above)", f):
                raise ValueError(f"not a target-check failure: {f!r}")
        if len(set(v)) != len(v) or list(v) != sorted(v):
            raise ValueError("fixes are unique and sorted")
        return v

    @model_validator(mode="after")
    def _v(self):
        if self.kind == "portion_adjustment":
            if self.from_food_ref != self.to_food_ref or self.from_amount == self.to_amount \
                    or self.substitution_rule_id is not None:
                raise ValueError("a portion adjustment keeps the food and changes the amount")
        elif self.from_food_ref == self.to_food_ref or self.substitution_rule_id is None:
            raise ValueError("a substitution changes the food under an approved substitution rule")
        return self


class ReplacedItem(Contract):
    food_ref: FoodRef
    amount: Amount
    unit: Unit


class ReplacedMeal(Contract):
    """What the slot held BEFORE a patient replacement (a summary; the full meal stays in the previous plan version)."""
    origin: Literal["preserved", "modified", "new"]
    template: TemplateRef | None = None
    source_meal: SourceMealRef | None = None
    items: tuple[ReplacedItem, ...] = Field(min_length=1, max_length=40)
    totals: Totals


class MealReplacement(Contract):
    """Record of a patient-requested replacement of ONE meal (replacement.py). The meal itself is an ordinary template
    meal; this record says why it is there and which category rule allowed it."""
    reason: Literal["patient_request"] = "patient_request"
    requested_kind: Literal["chosen_meal", "suggested_alternative"]
    replaced_at: UtcDatetime
    previous_plan_id: str = Field(pattern=ID)
    previous_meal: ReplacedMeal
    category_basis: Literal["same_category", "cross_category_rule"]
    category_rule_set: str | None = Field(None, max_length=200, description="'<rule_set_id>@<version>' when a "
                                                                            "cross-category rule allowed the meal")
    category_rule_id: str | None = Field(None, pattern=ID)
    assessment_id: str | None = Field(None, pattern=ID)

    @model_validator(mode="after")
    def _v(self):
        cross = self.category_basis == "cross_category_rule"
        if cross != (self.category_rule_id is not None and self.category_rule_set is not None):
            raise ValueError("a cross-category replacement names its approved rule (and only it does)")
        return self


class PlannedMeal(Contract):
    meal_id: str = Field(pattern=r"^d\d{1,2}-[a-z_0-9]{3,12}$")
    origin: Literal["preserved", "modified", "new"]
    template: TemplateRef | None = None
    source_meal: SourceMealRef | None = None
    change: MealChange | None = None
    items: tuple[PlannedItem, ...] = Field(min_length=1, max_length=40)
    totals: Totals
    target_check: TargetCheck
    replacement: MealReplacement | None = Field(None, description="set when the patient replaced this meal "
                                                                   "(optional; absent in every other plan)")

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_none(handler(self), ("replacement",))

    @model_validator(mode="after")
    def _origin(self):
        if self.replacement is not None and self.origin != "new":
            raise ValueError("a replaced meal is a new template meal")
        if self.origin == "new" and (self.template is None or self.source_meal or self.change):
            raise ValueError("a new meal comes from a template only")
        if self.origin == "preserved" and (self.source_meal is None or self.change or self.template):
            raise ValueError("a preserved meal references the confirmed meal and has no change")
        if self.origin == "modified" and (self.source_meal is None or self.change is None or self.template):
            raise ValueError("a modified meal references the confirmed meal and records exactly one change")
        ids = [i.item_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate item id in a meal")
        if self.change is not None and self.change.item_id not in ids:
            raise ValueError("the change refers to an item of this meal")
        if set(self.totals) != set(NUTRIENT_KEYS) or set(self.target_check) != set(NUTRIENT_KEYS):
            raise ValueError("totals and target checks cover every nutrient key")
        return self


class PlanSlot(Contract):
    slot_id: str = Field(pattern=SLOT_ID)
    meal_type: MealType
    meal: PlannedMeal
    category: MealCategory | None = None

    @model_serializer(mode="wrap")
    def _ser(self, handler):
        return _drop_none(handler(self), ("category",))


class PlanDay(Contract):
    day_index: int = Field(ge=1, le=90)
    date: date
    slots: tuple[PlanSlot, ...] = Field(min_length=1, max_length=7)
    totals: Totals
    target_check: TargetCheck


class GenerationMetadata(Contract):
    engine_version: str = Field(pattern=SEMVER)
    policy_id: str = Field(pattern=ID)
    policy_version: str = Field(pattern=SEMVER)
    policy_sha256: str = Field(pattern=SHA256)
    catalogue_id: str = Field(pattern=ID)
    catalogue_version: str = Field(pattern=SEMVER)
    catalogue_sha256: str = Field(pattern=SHA256)
    template_registry_id: str = Field(pattern=ID)
    template_registry_version: str = Field(pattern=SEMVER)
    template_registry_sha256: str = Field(pattern=SHA256)
    target_set_id: str = Field(pattern=ID)
    target_set_version: str = Field(pattern=SEMVER)
    target_set_sha256: str = Field(pattern=SHA256)
    snapshot_id: str = Field(pattern=ID)
    snapshot_sha256: str = Field(pattern=SHA256)
    seed: str = Field(pattern=r"^[0-9a-f]{16}$")
    generated_at: UtcDatetime


class ValidationCheck(Contract):
    check_id: str = Field(pattern=r"^V\d{2}_[a-z_]+$")
    passed: bool
    failures: int = Field(ge=0)
    detail: str = Field("", max_length=400)

    @model_validator(mode="after")
    def _v(self):
        if self.passed != (self.failures == 0):
            raise ValueError("a check passes exactly when it has no failures")
        return self


class ValidationReport(Contract):
    validator_version: str = Field(pattern=SEMVER)
    validated_at: UtcDatetime
    plan_content_sha256: str = Field(pattern=SHA256)
    passed: bool
    checks: tuple[ValidationCheck, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _v(self):
        ids = [c.check_id for c in self.checks]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate check id")
        if self.passed != all(c.passed for c in self.checks):
            raise ValueError("a report passes exactly when every check passes")
        return self

    @property
    def failed(self) -> tuple[ValidationCheck, ...]:
        return tuple(c for c in self.checks if not c.passed)


class ExclusionSummary(Contract):
    reason_code: str = Field(pattern=r"^[a-z][a-z0-9_]{2,60}$")
    count: int = Field(ge=1)
    examples: tuple[str, ...] = Field((), max_length=5)


class MissingInfo(Contract):
    field: str = Field(pattern=r"^[a-z][a-z0-9_.]{1,60}$")
    status: str = Field(min_length=1, max_length=40)
    effect: str = Field(min_length=1, max_length=300)


class MealPlanDraft(Contract):
    """The plan content. Never patient-visible by itself: only a MealPlan (draft + passed report) is."""
    schema_version: Literal["1.0.0", "1.1.0"] = PLAN_CONTENT_VERSION
    plan_id: str = Field(pattern=ID)
    request_id: str = Field(pattern=REQUEST_ID)
    patient_id: str = Field(pattern=ID)
    data_use: DataUse
    created_at: UtcDatetime
    duration_days: Literal[7, 14, 30, 90]
    start_date: date
    end_date: date
    time_zone: str = Field(min_length=1, max_length=64)
    slot_configuration: SlotConfiguration
    targets_used: TargetSet
    foods: dict[str, FoodSnapshot] = Field(min_length=1)
    days: tuple[PlanDay, ...]
    metadata: GenerationMetadata
    exclusions_summary: tuple[ExclusionSummary, ...] = ()
    missing_information: tuple[MissingInfo, ...] = ()
    disclaimers: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _structure(self):
        if self.end_date != self.start_date + timedelta(days=self.duration_days - 1):
            raise ValueError("end_date does not match start_date and duration")
        if len(self.days) != self.duration_days:
            raise ValueError("the plan must contain exactly one day per date of the duration")
        expected_slots = [(s.slot_id, s.meal_type) for s in self.slot_configuration.slots]
        for i, day in enumerate(self.days):
            if day.day_index != i + 1 or day.date != self.start_date + timedelta(days=i):
                raise ValueError(f"day {i + 1}: index / date are not consecutive")
            if [(s.slot_id, s.meal_type) for s in day.slots] != expected_slots:
                raise ValueError(f"day {i + 1}: slots do not match the configuration exactly")
        for ref, food in self.foods.items():
            if ref != food.food_ref:
                raise ValueError("foods table key differs from the food's ref")
            if self.data_use == "production" and (not REAL_FOOD_REF_RE.fullmatch(ref) or not food.usable):
                raise ValueError("production plans contain only usable, real namespaced foods")
        used = {it.food_ref for d in self.days for s in d.slots for it in s.meal.items}
        if not used <= set(self.foods):
            raise ValueError("an item references a food missing from the foods table")
        if self.targets_used.patient_id != self.patient_id or self.targets_used.data_use != self.data_use:
            raise ValueError("targets belong to another patient or data use")
        return self

    def content_sha256(self) -> str:
        return sha256_of(self.model_dump(mode="json", exclude={"validation"}))


class MealPlan(MealPlanDraft):
    """A validated meal plan. Cannot be constructed unless the report PASSED and is bound to this exact content."""
    validation: ValidationReport

    @model_validator(mode="after")
    def _validated(self):
        if not self.validation.passed:
            raise ValueError("a MealPlan requires a passed validation report (failed generation -> refusal)")
        if self.validation.plan_content_sha256 != self.content_sha256():
            raise ValueError("the validation report was made for different content")
        return self

    def draft(self) -> MealPlanDraft:
        return MealPlanDraft.model_validate(self.model_dump(mode="json", exclude={"validation"}))


# ------------------------------------------------------------------------------------------------------ refusal
RefusalStage = Literal["request", "eligibility", "data", "targets", "policy", "catalogue", "templates", "generation",
                       "validation", "lifecycle"]
RefusalCode = Literal[
    "data_use_mismatch", "patient_mismatch", "policy_not_approved", "catalogue_not_approved",
    "templates_not_approved", "allergy_information_missing", "dietary_restrictions_unknown", "conditions_unknown",
    "condition_rule_not_approved", "medications_unknown", "medication_rule_not_approved",
    "diabetes_type_missing", "diabetes_type_not_eligible", "required_patient_data_missing",
    "targets_missing", "targets_not_approved", "targets_not_effective", "targets_incomplete_for_slots",
    "targets_invalid", "patient_data_invalid", "estimated_portions_not_accepted", "no_candidate_for_slot", "no_valid_day",
    "search_limit_reached", "validation_failed", "generation_on_hold", "regeneration_already_used",
    "replacement_unsuitable", "replacement_not_available", "plan_needs_new_generation", "assessment_invalid",
    "assessment_expired", "plan_not_active",
    "internal_error"]


class RefusalReason(Contract):
    code: RefusalCode
    detail: str = Field(min_length=1, max_length=400)
    field: str | None = Field(None, max_length=80)


class GenerationRefusal(Contract):
    """A failed generation. It is never a plan and never shown as one."""
    schema_version: Literal["1.0.0"] = MEAL_PLAN_SCHEMA_VERSION
    request_id: str = Field(pattern=REQUEST_ID)
    patient_id: str = Field(pattern=ID)
    refused_at: UtcDatetime
    stage: RefusalStage
    reasons: tuple[RefusalReason, ...] = Field(min_length=1)
    missing_information: tuple[MissingInfo, ...] = ()
    failed_checks: tuple[ValidationCheck, ...] = ()
    exclusions_summary: tuple[ExclusionSummary, ...] = ()

    @model_validator(mode="after")
    def _v(self):
        if self.stage == "validation" and not self.failed_checks:
            raise ValueError("a validation refusal lists the failed checks")
        if any(c.passed for c in self.failed_checks):
            raise ValueError("failed_checks lists failed checks only")
        return self


# ------------------------------------------------------------------------------------------- lifecycle metadata
PlanLifecycleStatus = Literal["active", "superseded", "withdrawn"]


class PlanVersion(Contract):
    """One committed plan in a patient's history (owned and written by the GMP Backend)."""
    plan_id: str = Field(pattern=ID)
    version_number: int = Field(ge=1)
    request_id: str = Field(pattern=REQUEST_ID)
    status: PlanLifecycleStatus
    trigger: PlanTrigger
    trigger_event_id: str | None = Field(None, pattern=ID)
    duration_days: Literal[7, 14, 30, 90]
    start_date: date
    end_date: date
    activated_at: UtcDatetime
    superseded_at: UtcDatetime | None = None
    superseded_by: str | None = Field(None, pattern=ID)
    content_sha256: str = Field(pattern=SHA256)

    @model_validator(mode="after")
    def _v(self):
        if (self.status == "superseded") != (self.superseded_at is not None and self.superseded_by is not None):
            raise ValueError("a superseded plan records when and by which plan (and only it does)")
        return self


def allergen_verdict(food: "FoodSnapshot", patient_allergens) -> str | None:
    """The ONE allergy rule for a food and a patient's allergen list (None = no allergy conflict).

    * per-allergen data: for each of the patient's allergens - present / may_contain -> "contains_patient_allergen";
      unknown -> "allergen_unknown_for_patient" (missing information is never allergen-free); absent -> fine;
    * legacy food-level data: unreviewed -> "allergen_data_unreviewed" (every allergic patient excluded);
      reviewed -> excluded only when it contains one of the patient's allergens."""
    allergens = set(patient_allergens or ())
    if not allergens:
        return None
    if food.allergen_status is not None:
        if any(food.allergen_status[a] in ("present", "may_contain") for a in allergens):
            return "contains_patient_allergen"
        if any(food.allergen_status[a] != "absent" for a in allergens):
            return "allergen_unknown_for_patient"
        return None
    if food.allergen_data == "unreviewed":
        return "allergen_data_unreviewed"
    if set(food.contains_allergens) & allergens:
        return "contains_patient_allergen"
    return None
