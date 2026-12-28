"""The patient's historical meal records (D1): confirmed meals on the local day of their own time zone snapshot.

Kept free of FastAPI and Firestore (plain dictionaries in, the response model out) and READ ONLY: nothing here writes.

Rules
-----
* Only confirmed meals are history. Pending, processing and discarded analyses are not eaten meals; a document that
  has a confirmed time but is not ``confirmed`` (or is not the patient's, or cannot be read) is listed in
  ``excluded_records`` with the reason, never dropped silently.
* One record is one meal. A re-confirmed record is stored once with its latest confirmation (``revision``), so it is
  counted once.
* Local date: from the meal's own snapshot (``time_zone``); for a meal confirmed before snapshots, from the non-UTC
  offset its ``eaten_at`` was sent with (no zone is made up); otherwise unknown -> ``undated_meals``. The patient's
  current zone and the ``Asia/Hebron`` fallback are never used for an old meal.
* Possible duplicates (two uploads of the same meal) are only FLAGGED: same set of foods, eaten within
  :data:`DUPLICATE_WINDOW` of each other. Nothing is removed, merged or excluded.
* Missing nutrition stays as stored (null, incomplete totals). No day totals are computed here (D2).
* A day without any recorded meal is not listed: that is unknown, never a skipped meal.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.schemas.meal_history import (DUPLICATE_RULE, ExcludedRecordOut, HistoryDayOut, HistoryMealOut,
                                      MealHistoryOut, PossibleDuplicateOut)

from .records import StoredRecordError, record_out

DUPLICATE_WINDOW = timedelta(minutes=60)
# The widest UTC offsets in use (UTC+14 Kiribati, UTC-12). A local day D lies, for ANY zone or offset, within
# [D 00:00 UTC - 14 h, D+1 00:00 UTC + 12 h); used to say whether this answer can hold every record of a day.
MAX_AHEAD = timedelta(hours=14)
MAX_BEHIND = timedelta(hours=12)


def _utc(value: Any) -> datetime | None:
    return value.astimezone(timezone.utc) if isinstance(value, datetime) and value.tzinfo is not None else None


def _meal(record, doc: dict[str, Any]) -> HistoryMealOut:
    c = record.confirmation
    local_date, basis = record.eaten_local_date, record.eaten_local_date_basis
    if basis == "time_zone":
        local_time = c.eaten_at.astimezone(ZoneInfo(c.time_zone)).strftime("%H:%M")
    elif basis == "original_offset":
        local_time = c.eaten_at.strftime("%H:%M")
    else:
        local_time = None
    issues = []
    stored_moment = _utc(doc.get("confirmedEatenAt"))
    if stored_moment is None or stored_moment != c.eaten_at.astimezone(timezone.utc):
        issues.append("eaten_at_mismatch")      # the indexed time and the confirmation disagree; kept, flagged
    return HistoryMealOut(
        record_id=record.id, eaten_at_utc=c.eaten_at.astimezone(timezone.utc), local_date=local_date,
        local_time=local_time, local_date_basis=basis, time_zone=c.time_zone, time_zone_source=c.time_zone_source,
        revision=c.revision, possible_duplicate_of=(), data_issues=tuple(issues),
        unidentified_items=tuple(record.ai_result.unidentified_items), confirmation=c)


def _duplicate_groups(meals: list[HistoryMealOut]) -> list[tuple[str, ...]]:
    """Groups of record ids with the same foods eaten within DUPLICATE_WINDOW of one another (chained)."""
    by_foods: dict[tuple[str, ...], list[HistoryMealOut]] = defaultdict(list)
    for m in meals:
        by_foods[tuple(sorted(comp.food_identity for comp in m.confirmation.components))].append(m)
    groups = []
    for same in by_foods.values():
        same.sort(key=lambda m: (m.eaten_at_utc, m.record_id))
        current = [same[0]]
        for m in same[1:]:
            if m.eaten_at_utc - current[-1].eaten_at_utc <= DUPLICATE_WINDOW:
                current.append(m)
            else:
                if len(current) > 1:
                    groups.append(tuple(x.record_id for x in current))
                current = [m]
        if len(current) > 1:
            groups.append(tuple(x.record_id for x in current))
    return sorted(groups)


def _covers(day: date, *, since: datetime | None, now: datetime, oldest_if_cut: datetime | None) -> bool:
    earliest = datetime.combine(day, time(0), tzinfo=timezone.utc) - MAX_AHEAD
    latest = datetime.combine(day + timedelta(days=1), time(0), tzinfo=timezone.utc) + MAX_BEHIND
    if since is not None and since > earliest:
        return False                            # the window starts after this day may have started somewhere
    if now < latest:
        return False                            # the day may still be going on somewhere
    if oldest_if_cut is not None and oldest_if_cut >= earliest:
        return False                            # the limit cut the answer inside (or after) this day
    return True


def records_retrieved_for(day: date, docs: list[dict[str, Any]], *, since: datetime | None, now: datetime,
                          limit: int) -> bool:
    """D1's ``all_records_retrieved`` for any local day, also one without a recorded meal (used by D2)."""
    oldest = min((t for t in (_utc(d.get("confirmedEatenAt")) for d in docs) if t is not None), default=None)
    return _covers(day, since=since, now=now, oldest_if_cut=oldest if len(docs) >= limit else None)


def build_history(docs: list[dict[str, Any]], *, patient_uid: str, since: datetime | None, now: datetime,
                  limit: int) -> MealHistoryOut:
    """``docs``: the documents with a confirmed time, newest first, as the repository returned them (at most
    ``limit``)."""
    meals: list[HistoryMealOut] = []
    excluded: list[ExcludedRecordOut] = []
    for doc in docs:
        rid = str(doc.get("id"))
        if doc.get("patientUid") != patient_uid:
            excluded.append(ExcludedRecordOut(record_id=rid, reason="owner_mismatch"))
            continue
        if doc.get("status") != "confirmed":
            excluded.append(ExcludedRecordOut(record_id=rid, reason="not_confirmed"))
            continue
        try:
            record = record_out(doc)
        except StoredRecordError:
            excluded.append(ExcludedRecordOut(record_id=rid, reason="unreadable"))
            continue
        if record.confirmation is None:
            excluded.append(ExcludedRecordOut(record_id=rid, reason="unreadable"))
            continue
        meals.append(_meal(record, doc))

    groups = _duplicate_groups(meals)
    partners: dict[str, set[str]] = defaultdict(set)
    for g in groups:
        for rid in g:
            partners[rid].update(x for x in g if x != rid)
    meals = [m.model_copy(update={"possible_duplicate_of": tuple(sorted(partners[m.record_id]))}) for m in meals]

    limit_reached = len(docs) >= limit
    oldest = min((t for t in (_utc(d.get("confirmedEatenAt")) for d in docs) if t is not None), default=None)
    oldest_if_cut = oldest if limit_reached else None

    by_day: dict[date, list[HistoryMealOut]] = defaultdict(list)
    undated = []
    for m in meals:
        (by_day[m.local_date] if m.local_date is not None else undated).append(m)
    days = tuple(
        HistoryDayOut(local_date=d, all_records_retrieved=_covers(d, since=since, now=now, oldest_if_cut=oldest_if_cut),
                      meals=tuple(sorted(by_day[d], key=lambda m: (m.eaten_at_utc, m.record_id))))
        for d in sorted(by_day, reverse=True))
    return MealHistoryOut(
        generated_at=now, since=since, record_limit=limit, limit_reached=limit_reached, days=days,
        undated_meals=tuple(sorted(undated, key=lambda m: (m.eaten_at_utc, m.record_id), reverse=True)),
        possible_duplicates=tuple(PossibleDuplicateOut(record_ids=g, rule=DUPLICATE_RULE,
                                                       window_minutes=int(DUPLICATE_WINDOW.total_seconds() // 60))
                                  for g in groups),
        excluded_records=tuple(excluded))
