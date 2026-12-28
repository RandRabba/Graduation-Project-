"""Meal Analysis data contract (E).

The Meal Analysis backend (built separately) must store meals in this shape so Generate My Plan can read them
through PatientSnapshot. Field names line up with the Flutter app's MealAnalysis / FoodItem classes
(lib/meal_analysis.dart): foods -> items, grams -> quantity_g, carbs -> carbohydrates_g, accuracy ->
overall_confidence, isDemo -> is_demo. The full API is described in docs/generate_my_plan/MEAL_ANALYSIS_CONTRACT.md.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum

from pydantic import AwareDatetime, Field, model_validator

from .common import Contract, MealType

TOTAL_TOLERANCE_G = 0.5        # rounding tolerance when totals are compared with the sum of items
TOTAL_TOLERANCE_KCAL = 2.0


class Nutrients(Contract):
    carbohydrates_g: float = Field(ge=0, le=1000, description="Total carbohydrate, including fibre and sugars")
    protein_g: float = Field(ge=0, le=1000)
    fat_g: float = Field(ge=0, le=1000)
    fiber_g: float = Field(ge=0, le=500)
    sugar_g: float | None = Field(None, ge=0, le=1000, description="Optional; null when the analyser cannot estimate it")
    calories_kcal: float = Field(ge=0, le=10000)

    @model_validator(mode="after")
    def _parts_within_carbs(self):
        if self.fiber_g > self.carbohydrates_g + TOTAL_TOLERANCE_G:
            raise ValueError("fiber_g cannot exceed carbohydrates_g (fibre is part of total carbohydrate)")
        if self.sugar_g is not None and self.sugar_g > self.carbohydrates_g + TOTAL_TOLERANCE_G:
            raise ValueError("sugar_g cannot exceed carbohydrates_g (sugars are part of total carbohydrate)")
        return self


class MealSource(str, Enum):
    PHOTO_ANALYSIS = "photo_analysis"                  # analyser result accepted as-is
    PHOTO_ANALYSIS_EDITED = "photo_analysis_edited"    # analyser result corrected by the patient
    MANUAL_ENTRY = "manual_entry"                      # typed by the patient, no photo analysis


class MealItem(Contract):
    item_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    food_id: str | None = Field(None, max_length=64, description=(
        "ID in the Meal Analysis food database. Optional, but needed for ingredient swaps; "
        "include the mapping to the DMS food catalog (e.g. 'ING002') when available"))
    quantity_g: float = Field(gt=0, le=3000, description="Edible amount in grams (ml for drinks)")
    nutrients: Nutrients
    glycemic_index: float | None = Field(None, ge=0, le=110, description="Null when unknown or carbohydrate is negligible")
    confidence: float | None = Field(None, ge=0, le=1, description="Analyser confidence for this item, 0-1")
    user_edited: bool = False


class MealAnalysisInfo(Contract):
    analysis_id: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=80)
    model_version: str = Field(min_length=1, max_length=40)
    analyzed_at: AwareDatetime
    overall_confidence: float | None = Field(None, ge=0, le=1)
    is_demo: bool = Field(description="True for placeholder results. Demo meals are never used by Generate My Plan")


def _sum_items(items: list[MealItem]) -> dict[str, float | None]:
    keys = ["carbohydrates_g", "protein_g", "fat_g", "fiber_g", "calories_kcal"]
    out: dict[str, float | None] = {k: sum(getattr(i.nutrients, k) for i in items) for k in keys}
    sugars = [i.nutrients.sugar_g for i in items]
    out["sugar_g"] = None if any(s is None for s in sugars) else sum(sugars)
    return out


class MealRecord(Contract):
    """One saved meal - the unit Generate My Plan reads."""
    meal_id: str = Field(min_length=1, max_length=64)
    patient_id: str = Field(min_length=1, max_length=64)
    eaten_at: AwareDatetime = Field(description="When the meal STARTED (not when it was logged)")
    logged_at: AwareDatetime
    meal_type: MealType
    source: MealSource
    items: list[MealItem] = Field(min_length=1, max_length=50)
    totals: Nutrients = Field(description="Must equal the sum of items (tolerance 0.5 g / 2 kcal)")
    total_weight_g: float = Field(gt=0, le=10000)
    glycemic_load: float | None = Field(None, ge=0, le=500, description="sum((carbs - fibre) x GI / 100); null if any GI unknown for a carb item")
    user_confirmed: bool = Field(description="The patient reviewed and saved this meal")
    analysis: MealAnalysisInfo | None = None
    notes: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _consistent(self):
        s = _sum_items(self.items)
        for k in ["carbohydrates_g", "protein_g", "fat_g", "fiber_g"]:
            if abs(getattr(self.totals, k) - s[k]) > TOTAL_TOLERANCE_G:
                raise ValueError(f"totals.{k} ({getattr(self.totals, k)}) != sum of items ({s[k]:.1f})")
        if abs(self.totals.calories_kcal - s["calories_kcal"]) > TOTAL_TOLERANCE_KCAL:
            raise ValueError("totals.calories_kcal != sum of items")
        if s["sugar_g"] is not None and self.totals.sugar_g is not None and abs(self.totals.sugar_g - s["sugar_g"]) > TOTAL_TOLERANCE_G:
            raise ValueError("totals.sugar_g != sum of items")
        if abs(self.total_weight_g - sum(i.quantity_g for i in self.items)) > TOTAL_TOLERANCE_G:
            raise ValueError("total_weight_g != sum of item quantities")
        if self.source != MealSource.MANUAL_ENTRY and self.analysis is None:
            raise ValueError("photo-analysis meals must include the analysis block")
        if self.eaten_at > self.logged_at + timedelta(minutes=5):
            raise ValueError("eaten_at cannot be after logged_at")
        ids = [i.item_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("item_id values must be unique within a meal")
        return self

    @property
    def is_demo(self) -> bool:
        return bool(self.analysis and self.analysis.is_demo)


# ---------------------------------------------------------------------------------------- API bodies
class MealAnalyzeResponse(Contract):
    """POST /meals/analyze -> a DRAFT the patient reviews. Nothing is saved yet."""
    analysis: MealAnalysisInfo
    suggested_meal_type: MealType
    items: list[MealItem] = Field(min_length=0, max_length=50)
    totals: Nutrients
    total_weight_g: float = Field(ge=0)
    glycemic_load: float | None = None
    warnings: list[str] = Field(default_factory=list, description="e.g. 'low confidence: please check portions'")


class MealCreate(Contract):
    """POST /meals body. patient_id comes from the session token, never from the body."""
    eaten_at: AwareDatetime
    meal_type: MealType
    source: MealSource
    items: list[MealItem] = Field(min_length=1, max_length=50)
    analysis_id: str | None = Field(None, description="Links to the draft from /meals/analyze; required unless manual_entry")
    notes: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def _analysis_link(self):
        if self.source != MealSource.MANUAL_ENTRY and not self.analysis_id:
            raise ValueError("analysis_id is required for photo-analysis meals")
        return self


class MealPage(Contract):
    """GET /meals -> newest first, same paging style as GET /glucose/readings."""
    items: list[MealRecord]
    next_before: datetime | None = None
