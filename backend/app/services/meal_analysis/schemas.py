"""The structured result of one meal analysis (Meal Analysis, Phase 2).

This is the shape a future API endpoint will return and a future Firestore record may store. It deliberately has no
field for the photo: no bytes, no base64, no URL, no file name, no hash. ``extra="forbid"`` prevents adding one by
accident.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "meal-analysis-v1"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PortionEstimate(_Strict):
    amount: float | None                      # None = not estimated
    unit: Literal["g", "ml"] | None
    confidence: float = Field(ge=0, le=1)
    status: Literal["estimated", "low_confidence", "not_estimated"]
    source: Literal["ai_visual_estimate"] = "ai_visual_estimate"
    is_measurement: Literal[False] = False    # a photo estimate is never a measurement
    note: str | None = None


class CandidateOut(_Strict):
    ref: str                                  # "bahrain_fct:FOOD_0001" / "usda_fdc:171284"
    name: str
    accepted: bool
    reason: str


class NutritionMatchOut(_Strict):
    status: Literal["matched", "ambiguous", "unknown", "source_unavailable", "not_attempted"]
    reason: str
    source: Literal["bahrain_fct", "usda_fdc"] | None = None
    source_name: str | None = None
    record_id: str | None = None              # the source's own ID, unchanged
    record_name: str | None = None
    source_version: str | None = None
    review_status: str | None = None
    basis: str | None = None                  # e.g. "per 100 g"
    candidates: tuple[CandidateOut, ...] = ()


class NutrientOut(_Strict):
    amount: float | None                      # None = missing (never 0)
    unit: str | None
    status: str                               # the source's status: reported / not_defined / trace / ...


class ComponentResult(_Strict):
    component_id: str
    display_name: str
    food_identity: str
    preparation: tuple[str, ...]
    food_type: Literal["prepared_dish", "single_food", "drink", "packaged_product"]
    is_composite: bool
    visible_parts: tuple[str, ...]
    brand: str | None
    visibility: Literal["clearly_visible", "partially_visible"]
    identification_confidence: float = Field(ge=0, le=1)
    identification_status: Literal["confident", "low_confidence", "ambiguous"]
    alternative_identities: tuple[str, ...]
    portion: PortionEstimate
    nutrition_match: NutritionMatchOut
    nutrients: dict[str, NutrientOut]         # for the estimated portion; empty when not calculated
    missing_data: tuple[str, ...]             # why something is missing (never silently)
    contributes_to_totals: bool
    note: str | None = None


class NutrientTotalOut(_Strict):
    amount: float | None
    unit: str | None
    complete: bool                            # every analysed component contributed this nutrient
    components_included: int
    missing_from: tuple[str, ...] = ()        # component ids


class TotalsOut(_Strict):
    status: Literal["complete", "partial", "unavailable"]
    components_counted: int
    components_total: int
    nutrients: dict[str, NutrientTotalOut]
    note: str


class ModelInfo(_Strict):
    provider: Literal["anthropic"] = "anthropic"
    model_requested: str
    model_served: str
    fallback_used: bool
    effort: str
    prompt_version: str
    request_id: str | None = None


class NutritionSourceInfo(_Strict):
    source: Literal["bahrain_fct", "usda_fdc"]
    name: str
    version: str | None
    checksum: str | None = None
    enabled: bool = True


class MealAnalysisResult(_Strict):
    schema_version: Literal["meal-analysis-v1"] = SCHEMA_VERSION
    analysis_id: str
    analysed_at: datetime
    is_food_image: bool
    image_notes: str | None
    components: tuple[ComponentResult, ...]
    unidentified_items: tuple[str, ...]
    totals: TotalsOut
    warnings: tuple[str, ...]
    model: ModelInfo
    nutrition_sources: tuple[NutritionSourceInfo, ...]
    disclaimer: str = ("Foods and portions are AI estimates from a photo, not measurements. Nutrition values come only "
                       "from the listed databases. Check before using them for insulin dosing.")
