"""Request and response shapes of the meal analysis API (Meal Analysis, Phase 3).

A stored meal analysis keeps two clearly separated parts:

* ``ai_result``     the analysis exactly as produced from the photo (AI recognition + AI portion estimates + Phase 1
                    nutrition). It is never changed after it is stored.
* ``confirmation``  what the patient confirmed: the meal type, when it was eaten and, per component, whether the AI
                    result was kept, corrected or removed, or a food was added. Its nutrition is recalculated from the
                    Phase 1 sources only. A patient-entered portion is marked ``user_entered``.

Time zone snapshot: a confirmation stores the IANA zone the meal was confirmed in (``time_zone``) and where the
backend took it from (``time_zone_source``: ``device``, ``profile`` or ``fallback``). The local date of a meal is
read with that zone, so a later change of the patient's zone never moves an older meal to another day. Meals
confirmed before snapshots existed have no zone (``time_zone`` null, ``time_zone_source`` ``zone_unknown``); they are
never given the patient's current zone. ``eaten_at`` itself is unchanged.

None of these shapes has a field for the photo (no bytes, URL, path, file name, hash or metadata);
``extra="forbid"`` keeps it that way.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.services.meal_analysis.schemas import (MealAnalysisResult, NutrientOut, NutritionMatchOut, TotalsOut)
from app.services.nutrition.usda import PREPARATION_TERMS
from app.services.patient_time_zone import ZONE_UNKNOWN, InvalidTimeZone, validate_time_zone

MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")      # Patient App MealType, dashboard MEAL_TYPES
RECORD_STATUSES = ("pending_review", "confirmed", "discarded")
TIME_ZONE_SOURCES = ("device", "profile", "fallback", ZONE_UNKNOWN)
CLIENT_REQUEST_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ------------------------------------------------------------------------------------------------ confirmation
class ConfirmedPortion(_Strict):
    amount: float | None
    unit: Literal["g", "ml"] | None
    source: Literal["ai_visual_estimate", "user_entered"]
    is_measurement: Literal[False] = False      # neither a photo estimate nor a typed amount is a weighed measurement
    confidence: float | None = None             # AI confidence; None for a user-entered amount


class ConfirmedComponent(_Strict):
    component_id: str
    origin: Literal["ai_kept", "user_corrected", "user_added"]
    ai_component_id: str | None                 # which AI component this comes from (None when added by the user)
    display_name: str
    food_identity: str
    preparation: tuple[str, ...]
    portion: ConfirmedPortion
    nutrition_match: NutritionMatchOut
    nutrients: dict[str, NutrientOut]
    missing_data: tuple[str, ...]
    contributes_to_totals: bool


class ConfirmationOut(_Strict):
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"]
    eaten_at: datetime
    confirmed_at: datetime
    revision: int = Field(ge=1)                 # 1 for the first confirmation, +1 for every later edit
    components: tuple[ConfirmedComponent, ...]
    removed_ai_components: tuple[str, ...]      # AI components the patient said are not part of the meal
    totals: TotalsOut
    corrected: bool                             # True when anything differs from the AI result
    # The snapshot, decided and stored by the backend. The defaults are what a confirmation stored before snapshots
    # existed reads as: no zone, ``zone_unknown`` (the stored document is not rewritten).
    time_zone: str | None = None
    time_zone_source: Literal["device", "profile", "fallback", "zone_unknown"] = ZONE_UNKNOWN

    @model_validator(mode="after")
    def _snapshot(self):
        if (self.time_zone is None) != (self.time_zone_source == ZONE_UNKNOWN):
            raise ValueError("time_zone is null exactly when time_zone_source is 'zone_unknown'")
        if self.time_zone is not None:
            try:
                validate_time_zone(self.time_zone)
            except InvalidTimeZone as e:
                raise ValueError(f"time_zone: {e}") from None
        return self


class MealAnalysisRecordOut(_Strict):
    id: str
    status: Literal["pending_review", "confirmed", "discarded"]
    created_at: datetime
    updated_at: datetime
    ai_result: MealAnalysisResult
    confirmation: ConfirmationOut | None
    discarded_at: datetime | None = None

    @computed_field
    @property
    def eaten_local_date(self) -> date | None:
        """The patient's local date of the confirmed meal (see ``eaten_local_date_basis``); null when not known."""
        return _local_date(self.confirmation)[0]

    @computed_field
    @property
    def eaten_local_date_basis(self) -> Literal["time_zone", "original_offset", "unknown", "not_confirmed"]:
        """How ``eaten_local_date`` was read: with the meal's ``time_zone`` snapshot; for a meal confirmed before
        snapshots, with the non-UTC offset ``eaten_at`` was sent with (no zone is made up from it); ``unknown`` when
        neither exists (never a guess with the current or the fallback zone); ``not_confirmed`` without a
        confirmation."""
        return _local_date(self.confirmation)[1]


def _local_date(c: ConfirmationOut | None):
    if c is None:
        return None, "not_confirmed"
    if c.time_zone is not None:
        return c.eaten_at.astimezone(ZoneInfo(c.time_zone)).date(), "time_zone"
    offset = c.eaten_at.utcoffset()
    if offset is not None and offset != timedelta(0):
        # The time as it was sent, e.g. 09:30+03:00: its own offset gives its local date. A +00:00 is not used: it
        # is also what a meal without a time from the app gets, so it says nothing about where it was eaten.
        return c.eaten_at.date(), "original_offset"
    return None, "unknown"


class MealAnalysisListOut(_Strict):
    items: tuple[MealAnalysisRecordOut, ...]


# ------------------------------------------------------------------------------------------------ requests
class ComponentDecisionIn(_Strict):
    """One decision about the meal. ``component_id`` names an AI component (``c1``...); leave it out to add a food.

    * ``keep``     the AI component is correct (also confirms an identification the AI was unsure about)
    * ``correct``  change the food and/or the portion (fields left out keep the AI value)
    * ``remove``   the component is not part of the meal
    * ``add``      a food the photo missed (``food_identity`` and a portion are required)
    """
    action: Literal["keep", "correct", "remove", "add"]
    component_id: str | None = Field(default=None, pattern=r"^c[0-9]{1,3}$")
    food_identity: str | None = Field(default=None, min_length=1, max_length=120)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    preparation: tuple[str, ...] | None = None
    portion_amount: float | None = Field(default=None, gt=0, le=3000)
    portion_unit: Literal["g", "ml"] | None = None

    @field_validator("preparation")
    @classmethod
    def _known_preparation(cls, v):
        if v is None:
            return v
        terms = tuple(sorted({p.strip().lower() for p in v}))
        unknown = set(terms) - PREPARATION_TERMS
        if unknown:
            raise ValueError(f"unknown preparation terms: {sorted(unknown)}")
        return terms

    @model_validator(mode="after")
    def _consistent(self):
        if self.action == "add":
            if self.component_id is not None:
                raise ValueError("an added food has no component_id")
            if not self.food_identity or self.portion_amount is None or self.portion_unit is None:
                raise ValueError("an added food needs food_identity, portion_amount and portion_unit")
        elif self.component_id is None:
            raise ValueError(f"'{self.action}' needs the component_id of an AI component")
        if self.action in ("keep", "remove") and any(
                v is not None for v in (self.food_identity, self.display_name, self.preparation, self.portion_amount,
                                        self.portion_unit)):
            raise ValueError(f"'{self.action}' takes no food or portion fields (use 'correct')")
        if self.action == "correct" and all(
                v is None for v in (self.food_identity, self.preparation, self.portion_amount, self.portion_unit,
                                    self.display_name)):
            raise ValueError("'correct' needs at least one changed field")
        if (self.portion_amount is None) != (self.portion_unit is None):
            raise ValueError("portion_amount and portion_unit go together")
        return self


class ConfirmationIn(_Strict):
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"]
    eaten_at: datetime | None = None            # default: when the photo was analysed
    components: tuple[ComponentDecisionIn, ...] = Field(default=(), max_length=40)
    # The IANA zone the Patient App read on the phone at confirmation (flutter_timezone); optional. Only a candidate:
    # the backend checks it and decides the stored zone and its source (an invalid or missing one is not an error,
    # the profile zone or the fallback is used). The client never sends time_zone or time_zone_source.
    device_time_zone: str | None = Field(default=None, max_length=200)

    @field_validator("eaten_at")
    @classmethod
    def _aware(cls, v):
        if v is not None and v.tzinfo is None:
            raise ValueError("eaten_at needs a time zone (e.g. 2026-12-11T13:05:00Z)")
        return v


# ------------------------------------------------------------------------------------------------ doctor dashboard
class DashboardMealOut(BaseModel):
    """One confirmed meal in the shape of doctor_dashboard/js (``GET /patients/{id}/meals``).

    ``carbs``/``kcal``/``protein``/``fat`` are given only when that total is complete; otherwise they are null and
    ``partial`` is true with the incomplete nutrients in ``missing``. ``before``/``after`` (glucose) are not stored
    with meals and are always null here."""
    id: str
    name: str
    type: Literal["breakfast", "lunch", "dinner", "snack"]
    at: int                                     # Unix seconds (when eaten)
    carbs: float | None
    kcal: float | None
    protein: float | None
    fat: float | None
    items: list[str]
    before: None = None
    after: None = None
    partial: bool
    totalsStatus: Literal["complete", "partial", "unavailable"]
    missing: list[str]
    corrected: bool
