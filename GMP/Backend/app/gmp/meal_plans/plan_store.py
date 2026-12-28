"""Storage for GMP meal plans (works with SqliteStore and FirestoreStore through the Store protocol).

Collections
    gmp_mealplan_states      MealPlanPatientState, APPEND-ONLY: one document per revision, id "<uid>_<rev:08d>".
                             Creating revision N+1 is the ATOMIC COMMIT POINT (store.create refuses an existing id,
                             so two writers of the same revision cannot both win - compare-and-set).
    gmp_mealplan_headers     plan header: everything except the days, id = plan_id (foods table, targets, metadata,
                             validation report). Stays far below Firestore's 1 MiB document limit.
    gmp_mealplan_days        one document per day, id "<plan_id>_<day:03d>" (a 90-day plan = 90 small documents)
    gmp_mealplan_snapshots   the auditable PatientDataSnapshot used for a generation, id = snapshot_id
    gmp_mealplan_requests    the final outcome of a request id (idempotency), id "<uid>_<request_id>"
    gmp_mealplan_events      durable glucose-event ledger (duplicate delivery check), id "<uid>_<sha(event_id)>"
    gmp_mealplan_regen_inputs  the latest patient-data bundle delivered for an open critical episode (so a
                             technically failed attempt can be retried with the authoritative data), id = episode
    gmp_mealplan_assertions  durable single-use record of accepted service assertions, id = sha256(jti)
    gmp_mealplan_replacement_assessments  a SUITABLE replacement assessment shown to the patient: owner, plan, day,
                             slot, meal, binding hash of every input, created / expires (5 minutes). Never a plan:
                             confirming recomputes everything and needs the same binding.

Visibility rule: a plan is shown ONLY when the patient's latest state revision references it. Header and day
documents written by an attempt whose commit never happened are never read as plans. Loading re-assembles the
plan and re-validates the MealPlan contract (content hash bound to the passed validation report): a missing or
altered day makes the plan unreadable instead of partially visible.
"""
from __future__ import annotations

import hashlib
import json
import os

from ...store import AlreadyExists, Store
from .library import ml
from .state import MealPlanPatientState, new_state

STATES = "gmp_mealplan_states"
HEADERS = "gmp_mealplan_headers"
DAYS = "gmp_mealplan_days"
SNAPSHOTS = "gmp_mealplan_snapshots"
REQUESTS = "gmp_mealplan_requests"
EVENTS = "gmp_mealplan_events"
REGEN_INPUTS = "gmp_mealplan_regen_inputs"
ASSERTIONS = "gmp_mealplan_assertions"
ASSESSMENTS = "gmp_mealplan_replacement_assessments"


# GMP opts in to bounded Firestore operations (the shared store keeps the SDK's default behaviour for every other
# feature). Configure with DMS_GMP_FIRESTORE_TIMEOUT_SECONDS; with Firestore unreachable a GMP request then fails
# (503, outcome-unknown writes reported as such) within about this many seconds per store operation.
GMP_TIMEOUT_ENV = "DMS_GMP_FIRESTORE_TIMEOUT_SECONDS"
DEFAULT_GMP_TIMEOUT_SECONDS = 10.0


def gmp_operation_timeout() -> float:
    raw = os.environ.get(GMP_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_GMP_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{GMP_TIMEOUT_ENV} must be a number of seconds") from None
    if not 0 < value <= 600:
        raise ValueError(f"{GMP_TIMEOUT_ENV} must be in (0, 600] seconds")
    return value


def for_gmp(store: Store) -> Store:
    """GMP's view of the shared store: Firestore operations bounded by the GMP timeout. Stores without timeout
    support (SQLite: local, no network) are used as they are. The shared store object itself is never changed."""
    with_timeout = getattr(store, "with_operation_timeout", None)
    return with_timeout(gmp_operation_timeout()) if with_timeout else store


class StateConflict(RuntimeError):
    """Another writer committed this revision first: reload and decide again (never overwrite)."""


class PlanUnreadable(RuntimeError):
    """A referenced plan is missing documents or fails its contract: it is never shown."""


def _state_id(patient_id: str, revision: int) -> str:
    return f"{patient_id}_{revision:08d}"


def _json(model) -> dict:
    return json.loads(model.model_dump_json())


def load_state(store: Store, patient_id: str) -> MealPlanPatientState | None:
    docs = store.query(STATES, [("patient_id", "==", patient_id)], order_by="revision", descending=True, limit=1)
    if not docs:
        return None
    return MealPlanPatientState.model_validate({k: v for k, v in docs[0].items() if k != "id"})


def load_or_new_state(store: Store, patient_id: str, now) -> MealPlanPatientState:
    return load_state(store, patient_id) or new_state(patient_id, now)


def commit_state(store: Store, previous: MealPlanPatientState, new: MealPlanPatientState) -> MealPlanPatientState:
    if new is previous:
        return previous
    if new.patient_id != previous.patient_id or new.revision != previous.revision + 1:
        raise ValueError("a commit appends exactly the next revision of the same patient")
    if previous.revision > 0 and store.get(STATES, _state_id(previous.patient_id, previous.revision)) is None:
        raise StateConflict("the previous revision is not stored")
    try:
        store.create(STATES, _state_id(new.patient_id, new.revision), _json(new))
    except AlreadyExists:
        raise StateConflict(f"revision {new.revision} was committed by another writer") from None
    return new


def state_history(store: Store, patient_id: str) -> list[MealPlanPatientState]:
    docs = store.query(STATES, [("patient_id", "==", patient_id)], order_by="revision")
    return [MealPlanPatientState.model_validate({k: v for k, v in d.items() if k != "id"}) for d in docs]


def _create_or_same(store: Store, coll: str, doc_id: str, data: dict) -> None:
    try:
        store.create(coll, doc_id, data)
    except AlreadyExists:
        existing = store.get(coll, doc_id) or {}
        if {k: v for k, v in existing.items() if k != "id"} != data:
            raise PlanUnreadable(f"{coll}/{doc_id} already exists with different content") from None


def save_snapshot(store: Store, snapshot):
    """Store the snapshot; a retry of the same request with the same patient data (same snapshot id, which embeds
    the bundle hash) REUSES the stored snapshot instead of colliding with it. Returns the snapshot in effect."""
    try:
        store.create(SNAPSHOTS, snapshot.snapshot_id, _json(snapshot))
        return snapshot
    except AlreadyExists:
        existing = load_snapshot(store, snapshot.snapshot_id)
        if existing is None or existing.bundle_sha256 != snapshot.bundle_sha256 \
                or existing.patient_id != snapshot.patient_id:
            raise PlanUnreadable("a different snapshot is stored under this id") from None
        return existing


def latest_snapshot(store: Store, patient_id: str):
    """The patient's most recent stored snapshot (None if the patient never requested a plan). Read only."""
    docs = store.query(SNAPSHOTS, [("patient_id", "==", patient_id)], order_by="created_at", descending=True, limit=1)
    return None if not docs else ml().contracts.PatientDataSnapshot.model_validate(
        {k: v for k, v in docs[0].items() if k != "id"})


def load_snapshot(store: Store, snapshot_id: str):
    doc = store.get(SNAPSHOTS, snapshot_id)
    return None if doc is None else ml().contracts.PatientDataSnapshot.model_validate(
        {k: v for k, v in doc.items() if k != "id"})


def stage_plan(store: Store, plan) -> None:
    """Write the day documents, then the header. NOT visible until a state revision references the plan."""
    data = _json(plan)
    days = data.pop("days")
    for d in days:
        _create_or_same(store, DAYS, f"{plan.plan_id}_{d['day_index']:03d}",
                        {"plan_id": plan.plan_id, "patient_id": plan.patient_id, "day_index": d["day_index"],
                         "day": d})
    _create_or_same(store, HEADERS, plan.plan_id, {**data, "day_count": len(days)})


def load_plan(store: Store, plan_id: str, patient_id: str):
    header = store.get(HEADERS, plan_id)
    if header is None or header.get("patient_id") != patient_id:
        raise PlanUnreadable("plan header missing")
    header = {k: v for k, v in header.items() if k != "id"}
    count = header.pop("day_count", None)
    docs = store.query(DAYS, [("plan_id", "==", plan_id)], order_by="day_index")
    docs = [d for d in docs if d.get("patient_id") == patient_id]
    if count is None or len(docs) != count:
        raise PlanUnreadable("plan days incomplete")
    try:
        return ml().contracts.MealPlan.model_validate({**header, "days": [d["day"] for d in docs]})
    except ValueError:
        raise PlanUnreadable("the stored plan fails its contract") from None


def visible_plan(store: Store, state: MealPlanPatientState, plan_id: str):
    """A plan the patient may see: committed in the state (active or superseded history)."""
    if not any(v.plan_id == plan_id for v in state.versions):
        return None
    return load_plan(store, plan_id, state.patient_id)


def get_request_record(store: Store, patient_id: str, request_id: str) -> dict | None:
    doc = store.get(REQUESTS, f"{patient_id}_{request_id}")
    return None if doc is None else {k: v for k, v in doc.items() if k != "id"}


def put_request_record(store: Store, patient_id: str, request_id: str, record: dict) -> dict:
    try:
        return store.create(REQUESTS, f"{patient_id}_{request_id}", {"patient_id": patient_id,
                                                                     "request_id": request_id, **record})
    except AlreadyExists:
        return get_request_record(store, patient_id, request_id)


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def event_seen(store: Store, patient_id: str, event_id: str) -> bool:
    return store.get(EVENTS, f"{patient_id}_{_h(event_id)[:40]}") is not None


def record_event(store: Store, patient_id: str, event_id: str, outcome: str, at) -> None:
    """Durable ledger entry (written after the state revision that processed the event)."""
    try:
        store.create(EVENTS, f"{patient_id}_{_h(event_id)[:40]}",
                     {"patient_id": patient_id, "event_id": event_id, "outcome": outcome, "at": at.isoformat()})
    except AlreadyExists:
        pass


def put_regeneration_inputs(store: Store, episode_id: str, patient_id: str, bundle) -> None:
    store.set(REGEN_INPUTS, episode_id, {"patient_id": patient_id, "bundle": _json(bundle)})


def get_regeneration_inputs(store: Store, episode_id: str, patient_id: str):
    doc = store.get(REGEN_INPUTS, episode_id)
    if doc is None or doc.get("patient_id") != patient_id:
        return None
    return ml().contracts.PatientDataBundle.model_validate(doc["bundle"])


def put_assessment(store: Store, record: dict) -> None:
    store.create(ASSESSMENTS, record["assessment_id"], record)


def get_assessment(store: Store, assessment_id: str) -> dict | None:
    doc = store.get(ASSESSMENTS, assessment_id)
    return None if doc is None else {k: v for k, v in doc.items() if k != "id"}


def purge_expired_assessments(store: Store, now, *, limit: int = 500) -> int:
    """Delete replacement assessments whose 5-minute lifetime has passed (retention clean-up). An expired assessment
    can never be confirmed anyway; deleting it only removes stored data. Bounded per call (run on a schedule)."""
    docs = store.query(ASSESSMENTS, [("expires_at", "<", now.isoformat())], order_by="expires_at", limit=limit)
    for d in docs:
        store.delete(ASSESSMENTS, d.get("id") or d["assessment_id"])
    return len(docs)


class StoreReplayGuard:
    """Durable, atomic single-use check for service assertions: the first create of sha256(jti) wins, across
    concurrent requests, processes and restarts. Store failures propagate (the request fails closed)."""

    def __init__(self, store: Store):
        self._store = store

    def accept(self, jti: str, exp: float, now: float) -> bool:
        try:
            self._store.create(ASSERTIONS, _h(jti), {"exp": exp, "seen_at": now})
            return True
        except AlreadyExists:
            return False
