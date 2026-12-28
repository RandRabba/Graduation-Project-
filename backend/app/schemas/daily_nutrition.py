"""Daily nutrition context of one local day (D2, ``GET /meals/daily-nutrition``) and the daily target contract.

Scope: the meals the patient RECORDED and confirmed (D1 history), never the meals they actually ate. A day with no
recorded meal is unknown, not zero and not "skipped". Every value is from estimated portions: no backend portion is a
weighed measurement.

Consumed, per nutrient (kept separate: energy, carbohydrate, protein, fat, fiber):
  complete   every recorded meal of the day has a complete value, nothing could be missing from the records
  partial    some values are known; ``known_amount`` is only the sum of the KNOWN values (a lower bound of the
             recorded meals), never a total
  unknown    no value is known (or no meal was recorded, or units differ)

Remaining is given only when an approved daily target exists for the nutrient AND the consumed value is complete AND
nothing makes the day uncertain; otherwise it is ``not_computed`` with the reasons. It is a plain difference, not
advice.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DAILY_NUTRIENTS = ("energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g")
DAILY_UNITS = {"energy_kcal": "kcal", "carbohydrate_g": "g", "protein_g": "g", "fat_g": "g", "fiber_g": "g"}
Nutrient = Literal["energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ------------------------------------------------------------------------------------------------ targets (input)
class TargetProvenance(_Strict):
    supplier_role: Literal["clinician", "test"]
    supplier_id: str = Field(min_length=1, max_length=120)
    source: str = Field(min_length=1, max_length=300)


class DailyNutrientTarget(_Strict):
    """A daily range. A missing bound is None, never 0."""
    minimum: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    maximum: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    unit: Literal["kcal", "g"]

    @model_validator(mode="after")
    def _range(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError("a target needs a minimum and/or a maximum")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum is above maximum")
        return self


class DailyNutritionTargets(_Strict):
    """One patient's daily targets, as an APPROVED source supplies them. Nutrients without a target are absent
    (unknown); nothing is filled in."""
    patient_uid: str
    status: Literal["clinician_provided", "synthetic_test"]
    provenance: TargetProvenance
    nutrients: dict[Nutrient, DailyNutrientTarget]

    @model_validator(mode="after")
    def _consistent(self):
        if (self.status == "synthetic_test") != (self.provenance.supplier_role == "test"):
            raise ValueError("synthetic_test targets come from a test supplier, clinical ones from a clinician")
        if self.status == "synthetic_test" and not self.provenance.source.startswith("SYNTHETIC"):
            raise ValueError("synthetic_test targets must name a SYNTHETIC source")
        for k, t in self.nutrients.items():
            if t.unit != DAILY_UNITS[k]:
                raise ValueError(f"{k} is in {DAILY_UNITS[k]}")
        return self


# ------------------------------------------------------------------------------------------------ output
class ConsumedNutrient(_Strict):
    status: Literal["complete", "partial", "unknown"]
    known_amount: float | None                  # sum of the known values only; None when nothing is known
    unit: str
    meals_with_complete_value: tuple[str, ...]
    meals_with_partial_value: tuple[str, ...]   # the meal's own total is partial (a component is missing)
    meals_without_value: tuple[str, ...]
    from_estimated_portions: bool               # always True when anything is known: no portion is measured


class RemainingNutrient(_Strict):
    status: Literal["computed", "not_computed"]
    reasons: tuple[str, ...]                    # why not computed (empty when computed)
    target: DailyNutrientTarget | None
    minimum_minus_consumed: float | None        # > 0: below the minimum by this much; <= 0: minimum reached
    maximum_minus_consumed: float | None        # >= 0: this much below the maximum; < 0: above it
    is_estimate: bool                           # consumed values come from estimated portions


class PortionSources(_Strict):
    ai_visual_estimate: int                     # components whose portion the AI estimated from the photo
    user_entered: int                           # typed by the patient (not weighed)
    measured: Literal[0] = 0                    # no weighed or measured portion exists in the system


class DailyNutritionOut(_Strict):
    local_date: date
    generated_at: datetime
    scope: Literal["recorded_confirmed_meals_only"] = "recorded_confirmed_meals_only"
    meal_record_ids: tuple[str, ...]            # the confirmed meals of this local day (each meal's own zone)
    records_status: Literal["complete", "incomplete"]
    records_uncertainties: tuple[str, ...]      # why the day's records may be incomplete or uncertain
    undated_meals_possibly_on_this_day: tuple[str, ...]
    possible_duplicates: tuple[tuple[str, ...], ...]   # counted (never removed), but they block "remaining"
    meals_with_unidentified_items: tuple[str, ...]
    portion_sources: PortionSources
    consumed: dict[Nutrient, ConsumedNutrient]
    targets_status: Literal["available", "not_available"]
    targets_reason: str | None
    targets_data_use: Literal["clinical", "synthetic_test"] | None
    remaining: dict[Nutrient, RemainingNutrient]
    excluded_records: tuple[str, ...]           # documents D1 could not use (listed there with the reason)
