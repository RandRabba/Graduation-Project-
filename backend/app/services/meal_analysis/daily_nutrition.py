"""Daily nutrition context (D2): what the RECORDED, confirmed meals of one local day add up to, and, only when an
approved daily target exists and nothing is uncertain, how far that is from the target.

Built on D1 (history.py): the meals are D1's confirmed meals placed on the local day of their OWN time zone snapshot,
one record per meal (latest revision), pending / processing / discarded never included. Read only.

Rules
-----
* Missing is never 0. A nutrient is ``complete`` only when every recorded meal of the day has a complete value for it,
  no meal has unidentified items, and the day's records are complete (see below). Otherwise ``partial`` with
  ``known_amount`` = the sum of the KNOWN values only (a lower bound), or ``unknown``. Different units are never added.
* The day's records are ``complete`` only when D1 retrieved every record that could belong to the day, no undated
  (legacy) meal could belong to it, no record of that time span had to be excluded, no possible duplicate is among
  its meals and none has a data issue. Possible duplicates are counted (never removed: D1 decision) but make the day
  uncertain. "complete" is about the RECORDS; it never means the patient recorded every meal they ate.
* No portion in the system is measured: every known value is ``from_estimated_portions``, and the portions are
  counted by source (AI visual estimate / typed by the patient / measured = 0).
* Targets come ONLY from an approved :class:`DailyTargetSource`. None is approved yet, so in production
  :class:`NoApprovedDailyTargetSource` answers "not available" and nothing is computed. There are no default targets,
  and nothing is derived from sex, age, weight or any personal information.
* Remaining is a plain difference (target bound minus consumed), only when the target exists for that nutrient and
  the consumed value is complete. It is an estimate and not advice.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Protocol

from app.schemas.daily_nutrition import (DAILY_NUTRIENTS, DAILY_UNITS, ConsumedNutrient, DailyNutritionOut,
                                         DailyNutritionTargets, PortionSources, RemainingNutrient)
from app.schemas.meal_history import HistoryMealOut, MealHistoryOut

from .history import MAX_AHEAD, MAX_BEHIND

NO_APPROVED_SOURCE = "no_approved_daily_target_source"


class DailyTargetSource(Protocol):
    def targets_for(self, patient_uid: str, local_date: date) -> tuple[DailyNutritionTargets | None, str | None]:
        """The patient's approved daily targets for that day, or (None, reason)."""


class NoApprovedDailyTargetSource:
    """The production source until a daily target source is approved: never any targets, never defaults."""

    def targets_for(self, patient_uid: str, local_date: date):
        return None, NO_APPROVED_SOURCE


def day_span(day: date) -> tuple[datetime, datetime]:
    """Every UTC moment that can be on local date ``day`` in some zone (UTC-12 .. UTC+14)."""
    start = datetime.combine(day, time(0), tzinfo=timezone.utc)
    return start - MAX_AHEAD, start + timedelta(days=1) + MAX_BEHIND


def _consumed(key: str, meals: list[HistoryMealOut], records_complete: bool) -> ConsumedNutrient:
    unit = DAILY_UNITS[key]
    complete, partial, without, amounts, units = [], [], [], [], set()
    for m in meals:
        t = m.confirmation.totals.nutrients.get(key)
        if t is None or t.amount is None:
            without.append(m.record_id)
            continue
        units.add(t.unit)
        amounts.append(t.amount)
        (complete if t.complete and not m.unidentified_items else partial).append(m.record_id)
    if units and units != {unit}:               # never add different units
        return ConsumedNutrient(status="unknown", known_amount=None, unit=unit, meals_with_complete_value=(),
                                meals_with_partial_value=(), meals_without_value=tuple(m.record_id for m in meals),
                                from_estimated_portions=False)
    if not amounts:
        status = "unknown"
    elif not partial and not without and records_complete:
        status = "complete"
    else:
        status = "partial"
    return ConsumedNutrient(status=status, known_amount=round(sum(amounts), 3) if amounts else None, unit=unit,
                            meals_with_complete_value=tuple(complete), meals_with_partial_value=tuple(partial),
                            meals_without_value=tuple(without), from_estimated_portions=bool(amounts))


def _remaining(key: str, consumed: ConsumedNutrient, targets: DailyNutritionTargets | None,
               targets_reason: str | None) -> RemainingNutrient:
    target = targets.nutrients.get(key) if targets is not None else None
    reasons = []
    if targets is None:
        reasons.append(targets_reason or NO_APPROVED_SOURCE)
    elif target is None:
        reasons.append("no_target_for_this_nutrient")
    if consumed.status != "complete":
        reasons.append(f"consumed_{consumed.status}")
    if reasons:
        return RemainingNutrient(status="not_computed", reasons=tuple(reasons), target=target,
                                 minimum_minus_consumed=None, maximum_minus_consumed=None, is_estimate=True)
    c = consumed.known_amount
    return RemainingNutrient(
        status="computed", reasons=(), target=target,
        minimum_minus_consumed=round(target.minimum - c, 3) if target.minimum is not None else None,
        maximum_minus_consumed=round(target.maximum - c, 3) if target.maximum is not None else None,
        is_estimate=True)


def build_daily_nutrition(history: MealHistoryOut, day: date, *, patient_uid: str, now: datetime,
                          records_retrieved: bool, excluded_in_span: tuple[str, ...],
                          targets: DailyNutritionTargets | None, targets_reason: str | None) -> DailyNutritionOut:
    group = next((d for d in history.days if d.local_date == day), None)
    meals = list(group.meals) if group else []
    ids = {m.record_id for m in meals}
    start, end = day_span(day)
    undated = tuple(m.record_id for m in history.undated_meals if start <= m.eaten_at_utc < end)
    duplicates = tuple(tuple(g.record_ids) for g in history.possible_duplicates if ids & set(g.record_ids))
    unidentified = tuple(m.record_id for m in meals if m.unidentified_items)
    issues = tuple(m.record_id for m in meals if m.data_issues)

    uncertainties = []
    if not meals:
        uncertainties.append("no_recorded_meals")
    if not records_retrieved:
        uncertainties.append("records_not_fully_retrieved")
    if undated:
        uncertainties.append("undated_meals_possibly_on_this_day")
    if excluded_in_span:
        uncertainties.append("excluded_records_in_this_time_span")
    if duplicates:
        uncertainties.append("possible_duplicates")
    if issues:
        uncertainties.append("meal_data_issues")
    records_complete = not uncertainties

    if targets is not None and targets.patient_uid != patient_uid:
        targets, targets_reason = None, "targets_belong_to_another_patient"
    consumed = {k: _consumed(k, meals, records_complete) for k in DAILY_NUTRIENTS}
    counted = [c for m in meals for c in m.confirmation.components if c.contributes_to_totals]
    return DailyNutritionOut(
        local_date=day, generated_at=now, meal_record_ids=tuple(m.record_id for m in meals),
        records_status="complete" if records_complete else "incomplete",
        records_uncertainties=tuple(uncertainties), undated_meals_possibly_on_this_day=undated,
        possible_duplicates=duplicates, meals_with_unidentified_items=unidentified,
        portion_sources=PortionSources(
            ai_visual_estimate=sum(c.portion.source == "ai_visual_estimate" for c in counted),
            user_entered=sum(c.portion.source == "user_entered" for c in counted)),
        consumed=consumed,
        targets_status="available" if targets is not None else "not_available",
        targets_reason=None if targets is not None else (targets_reason or NO_APPROVED_SOURCE),
        targets_data_use=(None if targets is None else
                          "clinical" if targets.status == "clinician_provided" else "synthetic_test"),
        remaining={k: _remaining(k, consumed[k], targets, targets_reason) for k in DAILY_NUTRIENTS},
        excluded_records=excluded_in_span)
