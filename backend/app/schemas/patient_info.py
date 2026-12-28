"""Patient information for GMP: allergies, dietary restrictions, sex, height / weight and clinician-entered
NUTRITION targets (requests the API accepts).

Codes, units and target structure are exactly the ones the GMP contract supports (dms_ml.meal_plan.contracts, mirrored
in app/schemas/gmp_patient_data.py); nothing else is accepted, so a stored record can never produce a bundle the GMP
Backend would reject.

Important distinctions
* An EMPTY list never means "none": "no known allergies / no restrictions" is an explicit ``confirmed_none``.
* Nutrition targets are NOT glucose-monitoring targets. The consultation's ``targets`` (glucose low / high / time in
  range) are not read or changed here.
* Nothing here computes a value: targets are typed by a clinician; height / weight are measurements.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The 14 allergen groups of the GMP contract (EU Regulation 1169/2011 Annex II) and its 4 dietary restrictions.
AllergenCode = Literal["cereals_containing_gluten", "crustaceans", "eggs", "fish", "peanuts", "soybeans", "milk",
                       "tree_nuts", "celery", "mustard", "sesame", "sulphites", "lupin", "molluscs"]
RestrictionCode = Literal["vegetarian", "vegan", "gluten_free", "lactose_free"]
NutrientKey = Literal["energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g"]
NUTRIENT_UNITS = {"energy_kcal": "kcal", "carbohydrate_g": "g", "protein_g": "g", "fat_g": "g", "fiber_g": "g"}
SlotId = Literal["breakfast", "lunch", "dinner", "snack_1", "snack_2", "snack_3", "snack_4"]
MAIN_SLOTS = ("breakfast", "lunch", "dinner")
MEASUREMENT_UNITS = {"height": "cm", "weight": "kg"}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------------------------------- allergies
class AllergenIn(_In):
    code: AllergenCode
    details: str = Field("", max_length=300, description="free text (reaction, severity) - kept, never interpreted")


class AllergiesIn(_In):
    """Either ``confirmed_none`` (no known allergies, explicitly confirmed) or at least one allergy.
    ``other_allergies``: allergies outside the 14 supported groups - recorded; GMP cannot filter for them, so it then
    receives the allergy information as "unknown" and refuses to plan (never silently ignored)."""
    confirmed_none: bool = False
    allergens: list[AllergenIn] = Field(default_factory=list, max_length=14)
    other_allergies: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _v(self):
        if any(not a.strip() or len(a) > 100 for a in self.other_allergies):
            raise ValueError("other allergies are 1-100 characters")
        has_any = bool(self.allergens or self.other_allergies)
        if self.confirmed_none == has_any:
            raise ValueError("either confirm that there are no known allergies, or list at least one allergy "
                             "(an empty list is not 'no allergies')")
        codes = [a.code for a in self.allergens]
        if len(codes) != len(set(codes)):
            raise ValueError("each allergen once")
        return self


# ------------------------------------------------------------------------------------------- dietary restrictions
class RestrictionIn(_In):
    code: RestrictionCode
    kind: Literal["preference", "medical"] = Field(description="a personal preference or a medically required "
                                                                "restriction - recorded as given, never inferred")
    details: str = Field("", max_length=300)


class RestrictionsIn(_In):
    confirmed_none: bool = False
    restrictions: list[RestrictionIn] = Field(default_factory=list, max_length=4)
    other_restrictions: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _v(self):
        if any(not a.strip() or len(a) > 100 for a in self.other_restrictions):
            raise ValueError("other restrictions are 1-100 characters")
        has_any = bool(self.restrictions or self.other_restrictions)
        if self.confirmed_none == has_any:
            raise ValueError("either confirm that there are no dietary restrictions, or list at least one")
        codes = [r.code for r in self.restrictions]
        if len(codes) != len(set(codes)):
            raise ValueError("each restriction once")
        return self


# ---------------------------------------------------------------------------------------------------- sex
class SexIn(_In):
    value: Literal["female", "male", "declined"] = Field(description="'declined': the person chose not to say")


# ------------------------------------------------------------------------------------------ height / weight
class MeasurementIn(_In):
    kind: Literal["height", "weight"]
    value: float = Field(gt=0, le=500, allow_inf_nan=False)
    unit: str = Field(description="cm for height, kg for weight - other units are refused, never converted")
    measured_on: date

    @model_validator(mode="after")
    def _v(self):
        if self.unit != MEASUREMENT_UNITS[self.kind]:
            raise ValueError(f"{self.kind} is recorded in {MEASUREMENT_UNITS[self.kind]} (no unit conversion)")
        return self


# ------------------------------------------------------------------------------------------ nutrition targets
class NutrientRangeIn(_In):
    minimum: float | None = Field(None, gt=0, le=20000, allow_inf_nan=False)
    maximum: float | None = Field(None, gt=0, le=20000, allow_inf_nan=False)
    unit: str

    @model_validator(mode="after")
    def _v(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError("a target needs a minimum and/or a maximum (missing is not 'no limit')")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum above maximum")
        return self


def _check_units(ranges: dict, where: str):
    for key, r in ranges.items():
        if r.unit != NUTRIENT_UNITS[key]:
            raise ValueError(f"{where} {key}: the unit is {NUTRIENT_UNITS[key]} (got {r.unit!r}; no conversion)")


class NutritionTargetsIn(_In):
    """Daily and per-meal-slot nutrient ranges typed by a clinician. Only the nutrients, units and slots of the GMP
    contract. The slots of the plan are exactly the slots listed here (breakfast, lunch and dinner are required,
    snack_1..snack_4 optional)."""
    daily: dict[NutrientKey, NutrientRangeIn] = Field(min_length=1)
    per_slot: dict[SlotId, dict[NutrientKey, NutrientRangeIn]]
    effective_from: date
    effective_until: date | None = None
    notes: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def _v(self):
        _check_units(self.daily, "daily")
        for slot in MAIN_SLOTS:
            if slot not in self.per_slot:
                raise ValueError(f"per_slot needs {slot} (breakfast, lunch and dinner are always planned)")
        for slot, ranges in self.per_slot.items():
            if not ranges:
                raise ValueError(f"slot {slot} has no targets")
            _check_units(ranges, slot)
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValueError("effective_until before effective_from")
        # arithmetic consistency only (no clinical judgement): the same checks the GMP contract / assessment apply
        for key, day in self.daily.items():
            slot_ranges = [r.get(key) for r in self.per_slot.values()]
            mins = sum(r.minimum for r in slot_ranges if r is not None and r.minimum is not None)
            if day.maximum is not None and mins > day.maximum:
                raise ValueError(f"{key}: the per-slot minimums ({mins:g}) exceed the daily maximum {day.maximum:g}")
            if day.minimum is not None and all(r is not None and r.maximum is not None for r in slot_ranges):
                reach = sum(r.maximum for r in slot_ranges)
                if reach < day.minimum:
                    raise ValueError(f"{key}: the daily minimum {day.minimum:g} exceeds the sum of the per-slot "
                                     f"maxima ({reach:g})")
        return self


class RejectIn(_In):
    reason: str = Field(min_length=1, max_length=500)
