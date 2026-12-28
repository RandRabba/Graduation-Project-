"""Phase 5.2: choose a patient's fasting readings for A1 and build the ML request. PURE: no Firestore, no HTTP.

    prepare_fasting_request(patient_uid=..., profile=..., readings=[...], requested_at=..., verifier=...)
        -> A1Ready | A1NotAvailable | A1NeedsAction

Inputs are what a later stage will read (not this one): ``profile`` = the ``users/{uid}`` document, ``readings`` =
documents of ``patients/{uid}/readings`` as dictionaries with their ``id`` (the shape ``DoctorRepository.readings``
returns: ``value``, ``at`` (aware datetime), ``source``, ``timing``, ``sensor``, ``note``, ``createdAt``). The
caller must pass only that patient's own readings.

Order of the checks (the first two stop at once; the rest are all reported together so they can all be fixed):

1. Synthetic provenance (D-01): only an injected verifier decides (provenance.py); the production default verifies
   nobody. Unverified, missing or failing verifier -> ``needs_action``; the readings are not even looked at.
2. Time zone (D-05): ``users/{uid}.timeZone`` exactly as saved, checked with ``validate_time_zone``. Missing or
   invalid -> ``needs_action``. Never a default, never the ``Asia/Hebron`` fallback, never guessed from timestamps.
3. Which readings are A1 candidates (D-02), from explicit fields only (``note`` and times are never read for this):

   | ``timing``                                     | ``source``                          | result              |
   |------------------------------------------------|-------------------------------------|---------------------|
   | absent / None, or before_meal/after_meal/random | any                                 | not fasting: skipped|
   | ``fasting`` or anything unrecognised            | dexcom / sensor / simulator / meter | not manual: skipped |
   | ``fasting`` or anything unrecognised            | missing, empty or unrecognised      | ambiguous_source    |
   | unrecognised (not one of the four app values)   | ``manual``                          | ambiguous_timing    |
   | ``fasting``                                     | ``manual``                          | CANDIDATE           |

4. Every candidate: a timezone-aware ``at`` (a naive time is never interpreted), a finite number ``value``, within
   40-400 mg/dL (D-04: never clipped, never dropped, no unit conversion), not later than ``requested_at``.
5. One candidate per LOCAL calendar day in the saved zone (D-03): a day with several -> ``needs_action``; no reading
   is chosen (not the first, last, newest or an average).

Then: fewer than 14 candidates -> ``not_available`` (``insufficient_history``, the contract's code; nothing is sent).
Otherwise the candidates are sorted oldest first; if there are more than 400 (the contract's request cap) the NEWEST
400 are sent and ``older_readings_not_sent`` says how many older, fully validated readings were left out. No age
or span limit is applied (D2). The request is built by the Phase 5.1 ``build_fasting_request`` with
``data_use="synthetic_test"``; nothing is sent.

Reasons carry reading ids and local dates (for the patient to correct them); logs carry only the outcome and the
reason codes, never ids, values or the uid.
"""
from __future__ import annotations

import logging
import math
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterable, Literal, Mapping
from zoneinfo import ZoneInfo

from app.services.patient_time_zone import PROFILE_FIELD, InvalidTimeZone, validate_time_zone

from .client import FastingReading, build_fasting_request
from .errors import ForecastRequestError
from .provenance import NoVerifiedSyntheticAccounts, SyntheticAccountVerifier, check_synthetic_account

logger = logging.getLogger(__name__)

A1_MIN_READINGS = 14                  # D1 (the ML contract: fewer -> insufficient_history)
A1_MAX_READINGS = 400                 # the ML contract's request cap (FastingForecastRequest.readings maxItems)
VALUE_MIN_MG_DL = 40.0                # D-04 / D9: the ML service's supported input range
VALUE_MAX_MG_DL = 400.0
MANUAL_SOURCE = "manual"
FASTING = "fasting"
APP_TIMINGS = frozenset({"fasting", "before_meal", "after_meal", "random"})     # patient_interface manual_reading.dart
KNOWN_NON_MANUAL_SOURCES = frozenset({"dexcom", "sensor", "simulator", "meter"})  # never A1 (D-02)

PRODUCTION_VERIFIER = NoVerifiedSyntheticAccounts()

ActionCode = Literal[
    "synthetic_provenance_unverified", "synthetic_verifier_unavailable", "time_zone_missing", "time_zone_invalid",
    "invalid_record", "ambiguous_source", "ambiguous_timing", "invalid_timestamp", "invalid_value",
    "value_out_of_range", "reading_after_request", "duplicate_fasting_day", "request_not_buildable",
]


@dataclass(frozen=True)
class ActionReason:
    code: ActionCode
    reading_ids: tuple[str, ...] = ()
    local_dates: tuple[str, ...] = ()                   # YYYY-MM-DD in the patient's saved zone


@dataclass(frozen=True)
class A1NeedsAction:
    reasons: tuple[ActionReason, ...]
    status: Literal["needs_action"] = "needs_action"

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(r.code for r in self.reasons)


@dataclass(frozen=True)
class A1NotAvailable:
    provided: int
    required: int = A1_MIN_READINGS
    code: Literal["insufficient_history"] = "insufficient_history"
    status: Literal["not_available"] = "not_available"


@dataclass(frozen=True)
class A1Ready:
    request: Mapping[str, Any] = field(repr=False)      # the contract 1.0 FastingForecastRequest (Phase 5.1 builder)
    request_id: str
    time_zone: str
    reading_ids: tuple[str, ...]                        # the readings sent, oldest first
    older_readings_not_sent: int = 0
    skipped_not_fasting: int = 0
    skipped_not_manual: int = 0
    status: Literal["ready"] = "ready"


A1Preparation = A1Ready | A1NotAvailable | A1NeedsAction


def _aware(value: Any) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _reading_id(doc: Mapping, index: int) -> str:
    rid = doc.get("id")
    return rid if isinstance(rid, str) and rid else f"#{index}"        # position, when the id is unusable


def _needs_action(*reasons: ActionReason) -> A1NeedsAction:
    result = A1NeedsAction(tuple(reasons))
    logger.info("glucose_a1_preparation outcome=needs_action reasons=%s", ",".join(result.codes))
    return result


def prepare_fasting_request(*, patient_uid: str, profile: Mapping[str, Any] | None, readings: Iterable[Any],
                            requested_at: datetime,
                            verifier: SyntheticAccountVerifier | None = PRODUCTION_VERIFIER,
                            request_id: str | None = None,
                            new_request_id: Callable[[], str] = lambda: f"a1-{uuid.uuid4().hex}",
                            build_request: Callable[..., dict] = build_fasting_request) -> A1Preparation:
    if not _aware(requested_at):
        raise ValueError("requested_at must be a timezone-aware datetime")

    # 1. provenance (D-01): nothing about the account or its readings is looked at before this passes
    provenance = check_synthetic_account(verifier, patient_uid)
    if provenance == "verifier_unavailable":
        return _needs_action(ActionReason("synthetic_verifier_unavailable"))
    if provenance != "verified":
        return _needs_action(ActionReason("synthetic_provenance_unverified"))

    # 2. saved time zone (D-05)
    saved = (profile or {}).get(PROFILE_FIELD)
    if saved is None or saved == "":
        return _needs_action(ActionReason("time_zone_missing"))
    try:
        time_zone = validate_time_zone(saved)
    except InvalidTimeZone:
        return _needs_action(ActionReason("time_zone_invalid"))
    zone = ZoneInfo(time_zone)

    # 3. candidates (D-02) and 4. their values (D-04)
    problems: dict[str, list[str]] = defaultdict(list)
    candidates: list[tuple[datetime, Any, str]] = []        # (at, value as stored, id)
    skipped_not_fasting = skipped_not_manual = 0
    for index, doc in enumerate(readings):
        if not isinstance(doc, Mapping):
            problems["invalid_record"].append(f"#{index}")
            continue
        rid = _reading_id(doc, index)
        timing, source = doc.get("timing"), doc.get("source")
        if timing is None or (isinstance(timing, str) and timing in APP_TIMINGS and timing != FASTING):
            skipped_not_fasting += 1
            continue
        if isinstance(source, str) and source in KNOWN_NON_MANUAL_SOURCES:
            skipped_not_manual += 1
            continue
        if source != MANUAL_SOURCE:
            problems["ambiguous_source"].append(rid)
            continue
        if timing != FASTING:
            problems["ambiguous_timing"].append(rid)
            continue
        at, value = doc.get("at"), doc.get("value")
        if not _aware(at):
            problems["invalid_timestamp"].append(rid)
            continue
        candidates.append((at, value, rid))
        if not _finite_number(value):
            problems["invalid_value"].append(rid)
        elif not VALUE_MIN_MG_DL <= value <= VALUE_MAX_MG_DL:
            problems["value_out_of_range"].append(rid)
        if at > requested_at:
            problems["reading_after_request"].append(rid)

    # 5. one per local day (D-03)
    by_day: dict[str, list[str]] = defaultdict(list)
    for at, _, rid in candidates:
        by_day[at.astimezone(zone).date().isoformat()].append(rid)
    duplicates = [ActionReason("duplicate_fasting_day", tuple(ids), (day,))
                  for day, ids in sorted(by_day.items()) if len(ids) > 1]

    reasons = [ActionReason(code, tuple(ids)) for code, ids in problems.items()] + duplicates
    if reasons:
        return _needs_action(*reasons)

    if len(candidates) < A1_MIN_READINGS:
        logger.info("glucose_a1_preparation outcome=not_available reasons=insufficient_history")
        return A1NotAvailable(provided=len(candidates))

    candidates.sort(key=lambda c: c[0])                     # oldest first (no two share an instant: D-03 above)
    sent = candidates[-A1_MAX_READINGS:]
    rid_out = request_id if request_id is not None else new_request_id()
    try:
        request = build_request(request_id=rid_out, time_zone=time_zone, requested_at=requested_at,
                                readings=[FastingReading(at, value) for at, value, _ in sent],
                                data_use="synthetic_test")
    except ForecastRequestError:
        return _needs_action(ActionReason("request_not_buildable"))
    logger.info("glucose_a1_preparation outcome=ready readings=%d", len(sent))
    return A1Ready(request=request, request_id=rid_out, time_zone=time_zone,
                   reading_ids=tuple(rid for _, _, rid in sent),
                   older_readings_not_sent=len(candidates) - len(sent),
                   skipped_not_fasting=skipped_not_fasting, skipped_not_manual=skipped_not_manual)
