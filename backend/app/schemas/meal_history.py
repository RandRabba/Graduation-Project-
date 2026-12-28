"""Response shape of the patient's historical meal records (D1, ``GET /meals/history``).

D1 only lists what was recorded: confirmed meals, each with its confirmation exactly as stored, placed on the local
day of its OWN time zone snapshot. It adds no totals per day (D2), no glucose (D3) and no advice.

* A day that is not listed has no recorded meal in this answer. That is NOT a skipped meal: it is unknown.
* ``all_records_retrieved`` says whether every record that could belong to that day was inside the window and the
  limit of this answer; it does not mean the patient recorded every meal they ate.
* Meals whose local date is not known (confirmed before time zone snapshots, sent without a local offset) are in
  ``undated_meals``: they could belong to any day near their UTC time and are never put on a day by guessing.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.meal_analysis import ConfirmationOut

DUPLICATE_RULE = "same_foods_within_window"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HistoryMealOut(_Strict):
    record_id: str
    eaten_at_utc: datetime                      # the confirmed moment, in UTC
    local_date: date | None
    local_time: str | None                      # "HH:MM" on that local date
    local_date_basis: Literal["time_zone", "original_offset", "unknown"]
    time_zone: str | None                       # the meal's own snapshot (never the patient's current zone)
    time_zone_source: Literal["device", "profile", "fallback", "zone_unknown"]
    revision: int                               # the latest confirmation of this record; one record = one meal
    possible_duplicate_of: tuple[str, ...]      # flagged only; nothing is removed or merged
    data_issues: tuple[str, ...]                # e.g. "eaten_at_mismatch"
    unidentified_items: tuple[str, ...]         # things in the photo the AI could not identify (the meal may hold
                                                # more than its confirmed foods); from the stored AI result
    confirmation: ConfirmationOut               # as stored: foods, portions, nutrition with missing values as null


class HistoryDayOut(_Strict):
    local_date: date
    all_records_retrieved: bool
    meals: tuple[HistoryMealOut, ...]           # oldest first within the day


class PossibleDuplicateOut(_Strict):
    record_ids: tuple[str, ...]
    rule: Literal["same_foods_within_window"]
    window_minutes: int


class ExcludedRecordOut(_Strict):
    record_id: str
    reason: Literal["unreadable", "owner_mismatch", "not_confirmed"]


class MealHistoryOut(_Strict):
    generated_at: datetime
    since: datetime | None                      # window start (UTC), as asked
    record_limit: int
    limit_reached: bool                         # older records may exist beyond this answer
    days: tuple[HistoryDayOut, ...]             # newest day first; only days with at least one recorded meal
    undated_meals: tuple[HistoryMealOut, ...]   # local date unknown, newest first
    possible_duplicates: tuple[PossibleDuplicateOut, ...]
    excluded_records: tuple[ExcludedRecordOut, ...]   # never dropped silently
