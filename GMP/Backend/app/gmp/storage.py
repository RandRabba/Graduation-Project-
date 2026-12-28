"""Generate My Plan persistence (Phase 2), built only on the existing Store API (store.py).

Collections
    gmp_plans          Plan; id = plan_id_for(patient_id, request_id) - one plan id per request, forever.
                       Written once by start_plan and never changed (no plan mutations yet)
    gmp_cycle_states   PlanCycleState; APPEND-ONLY, one document per revision, id = "<patient_id>_<revision:08d>"
    gmp_checkins       AdherenceEvidence (+ patient_id, contract_version); APPEND-ONLY, newest submission wins
    meals              MealRecord (+ contract_version), as specified in MEAL_ANALYSIS_CONTRACT.md
PatientSnapshots are NOT stored: they are rebuilt from the original records when needed.

Rules
* The latest cycle-state revision is the only source of truth for "the active plan". Saving revision N+1 is an
  atomic Store.create(), so of two concurrent writers exactly one wins; the loser gets RevisionConflict.
* A plan is "committed" once its id is in the latest state's processed_request_ids. Plan documents that are not
  committed (orphans: the plan was saved but its cycle-state revision was not) are never returned as plans.
* Storage-only keys ("id" added by Store, check-ins' "patient_id", "contract_version") are removed before a
  document is validated against its contract, and every document must carry a known version (see _load).
* Timestamps at the top level of a stored document are written with config.iso(), so text order == time order.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Callable

from pydantic_core import PydanticSerializationError

from ..config import iso
from ..store import AlreadyExists, NotFound, Store
from .contracts.common import SCHEMA_VERSION, TaskCompletionState
from .contracts.cycle import (CycleError, PlanCycleState, PlanOutcomeRecord, PlanRequestDecision, RequestOutcome,
                              check_plan_request,
                              InvalidCycleState, InvalidGenesis, InvalidPlanStart, closes_a_plan, is_plan_start,
                              new_cycle_state, register_plan_start, validate_critical_interruption, validate_genesis,
                              validate_escalation_changes, validate_no_evaluation_effects, validate_plan_start,
                              InvalidNewEscalation, new_escalation_ids, validate_new_escalations,
                              validate_real_transition, escalation_change_kind)
from .contracts.trust import TrustError
from .trusted import resolve_care_team
from ..store import CreateNotApplied, StoreUnavailable
from .authorization import TransitionNotAuthorized, verify_transition_authorization
from .contracts.meal_contract import MealPage, MealRecord
from .contracts.plan import Plan, PlanStatus
from .contracts.snapshot import AdherenceEvidence

PLANS = "gmp_plans"
CYCLE_STATES = "gmp_cycle_states"
CHECKINS = "gmp_checkins"
MEALS = "meals"

DEFAULT_MAX_ATTEMPTS = 3


# ------------------------------------------------------------------------------------------ errors
class StorageError(Exception):
    pass


class UnsupportedContractVersion(StorageError):
    """A stored document has no recognised version. It is never guessed, changed or deleted."""

    def __init__(self, collection: str, doc_id: str | None, found: object):
        self.collection, self.doc_id, self.found = collection, doc_id, found
        super().__init__(f"{collection}/{doc_id}: unsupported contract version {found!r} (current {SCHEMA_VERSION})")


class StoredRecordMismatch(StorageError, ValueError):
    """A stored document's content does not match its record id (e.g. gmp_plans/<A> holds plan <B>), or a state
    supplied as stored (save_cycle_state's `previous`) is not the persisted record. Never used / never saved."""


class RevisionConflict(StorageError):
    """Another writer saved this cycle-state revision first. Reload and decide again; never overwrite."""


class WriteNotApplied(StorageError):
    """Step 5a (authorized T8 / T9 saves): the store guarantees THIS attempt wrote nothing (store.CreateNotApplied).
    It says nothing about an earlier attempt. The same authorization may retry exactly the same transition."""


class WriteOutcomeUnknown(StorageError):
    """Step 5a (authorized T8 / T9 saves): whether THIS attempt's revision was stored cannot be established (e.g. a
    commit failed). Never assume either way; repeating the identical save later settles it (once, never twice)."""


# ------------------------------------------------------------------------------------------ versioning
# Every released version other than the current one needs ONE explicit decision per stored contract, enforced by
# tests/test_gmp_schema_drift.py against tests/gmp_schemas/RELEASED.json:
#   UPGRADES[contract][version] = (next_version, fn(data) -> data)   - the chain must reach SCHEMA_VERSION, or
#   REJECTED_VERSIONS[contract] contains version                      - documents of that version are refused.
# GMP M1 (decision R3, amended): every 1.0.0 document stays READABLE. Upgrades run on read, on a copy, in memory only;
# a stored document is never rewritten, migrated or deleted. No version is rejected.

# Plan fields that 2.0.0 moved out of the immutable plan document (the cycle state is authoritative for the status;
# completions / progress / evaluations are separate records). A 1.0.0 document keeps them on disk; the upgraded view
# drops them and is marked as a legacy record (Plan.migrated_from), which never starts a new plan.
_PLAN_1_0_0_MOVED_FIELDS = ("status", "status_history", "completion_records", "progress", "adherence_evaluation",
                            "outcome_evaluation")


def _upgrade_plan_1_0_0(data: dict) -> dict:
    data = {k: v for k, v in data.items() if k not in _PLAN_1_0_0_MOVED_FIELDS}
    return {**data, "schema_version": "2.0.0", "migrated_from": "1.0.0"}


_LEGACY_INTERRUPTION = re.compile(r"interrupted by critical event (\S+)")


def _legacy_cycle_evidence(data: dict) -> tuple[int, list[int], bool, bool]:
    """From the 1.0.0 state's OWN records only (no inference from what is merely absent), returns
    (boundary, current, ambiguous, completed):
      boundary  index of the last plan record that ended an EARLIER cycle (-1 = none): a 'met' evaluation, or the last
                plan of an acknowledged consecutive-plans escalation (both restart the cycle in 1.0.0 too);
      current   indexes of the records that belong to the state's current cycle (after the boundary);
      ambiguous the starts (processed_request_ids) do not match the closed records + the active plan, a record or
                start repeats, or an acknowledged consecutive escalation names a plan the history does not contain;
      completed the current cycle has two or more starts, no active plan and no open escalation, AND its last plan
                was interrupted by a critical event whose escalation the doctor acknowledged (the follow-up that ends
                a cycle under 2.0.0, decision R1). Without that evidence an exhausted cycle is NOT completed."""
    history = data.get("plan_history") or []
    closed = [r.get("plan_id") for r in history]
    active = data.get("active_plan_id")
    starts = list((data.get("processed_request_ids") or {}).values())
    ambiguous = (len(set(closed)) != len(closed) or len(set(starts)) != len(starts) or active in closed
                 or set(starts) != set(closed) | ({active} if active is not None else set()))
    boundary = max((i for i, r in enumerate(history) if r.get("outcome_result") == "met"), default=-1)
    escalations = data.get("escalation_history") or []
    for e in escalations:
        if e.get("reason") == "consecutive_unsuccessful_plans" and e.get("acknowledged_by"):
            ids = (e.get("evidence") or {}).get("plan_ids") or []
            if not ids or any(i not in closed for i in ids):
                ambiguous = True
            else:
                boundary = max(boundary, max(closed.index(i) for i in ids))
    current = list(range(boundary + 1, len(history)))
    used = len(current) + (1 if active is not None else 0)
    completed = False
    if not ambiguous and used >= 2 and active is None and not data.get("open_escalations"):
        last = history[current[-1]]
        note = _LEGACY_INTERRUPTION.fullmatch(last.get("note") or "")
        completed = note is not None and last.get("outcome_result") == "not_evaluated" and any(
            e.get("reason") == "critical_glucose_event" and e.get("acknowledged_by")
            and (e.get("evidence") or {}).get("plan_ids") == [last.get("plan_id")]
            and note.group(1) in ((e.get("evidence") or {}).get("safety_flag_ids") or []) for e in escalations)
    return boundary, current, ambiguous, completed


def _upgrade_cycle_state_1_0_0(data: dict) -> dict:
    """1.0.0 -> 2.0.0 on read (in memory; the stored document is never changed). Decisions D-a / D-b / D-c (M1
    correction): historical plan usage is NEVER discarded.

    * Usage = the plans actually STARTED in the current cycle: its closed records (interrupted ones included) + the
      active plan, from the state's own evidence (_legacy_cycle_evidence). Records of the current cycle get its
      cycle_id; records of an earlier cycle cannot be attributed from this document and stay cycle_id null.
    * Ambiguous history -> fail closed: plans_in_cycle 2 (no automatic plan; doctor review required), nothing reset.
    * Two or more starts, no active plan, no open escalation: a completed legacy cycle ONLY with the evidence above;
      then the upgraded state continues in a NEW cycle identity (deterministic id, next number) and the old records
      keep the old cycle_id. Without the evidence: fail closed (plans_in_cycle 2).
    * Otherwise plans_in_cycle = min(starts, 2); a legacy active INITIAL plan in a later slot is allowed only because
      the state is marked migrated_from = '1.0.0' (D-b).
    Flags that only describe an automatically offered next plan (adapted / data-collection focus) are cleared when
    no automatic plan is possible (plans 2) or a new cycle starts."""
    data = dict(data)
    boundary, current, ambiguous, completed = _legacy_cycle_evidence(data)
    history = [dict(r) for r in data.get("plan_history") or []]
    for i, record in enumerate(history):
        record["cycle_id"] = data.get("cycle_id") if i > boundary else None
    used = len(current) + (1 if data.get("active_plan_id") is not None else 0)
    data.update(schema_version="2.0.0", migrated_from="1.0.0", plan_history=history)
    if completed:
        old = data.get("cycle_id") or ""
        data.update(cycle_id="cyc_" + hashlib.sha256(f"{old}|legacy-1.0.0-cycle-completed".encode()).hexdigest()[:12],
                    cycle_number=(data.get("cycle_number") or 1) + 1, plans_in_cycle=0,
                    consecutive_unsuccessful_plans=0, adapted_second_plan_available=False,
                    data_collection_focus=False, status="ready_for_initial_plan")
    elif ambiguous or used >= 2:
        data.update(plans_in_cycle=2, adapted_second_plan_available=False, data_collection_focus=False)
    else:
        data["plans_in_cycle"] = used
        if used == 1 and data.get("active_plan_id") is None and not data.get("open_escalations"):
            data["status"] = "data_collection_required" if data.get("data_collection_focus") else "adapted_plan_eligible"
    return data


def _unchanged_1_0_0(data: dict) -> dict:                   # MealRecord / AdherenceEvidence: same structure in 2.0.0
    return dict(data)


UPGRADES: dict[str, dict[str, tuple[str, Callable[[dict], dict]]]] = {
    "Plan": {"1.0.0": ("2.0.0", _upgrade_plan_1_0_0)},
    "PlanCycleState": {"1.0.0": ("2.0.0", _upgrade_cycle_state_1_0_0)},
    "MealRecord": {"1.0.0": ("2.0.0", _unchanged_1_0_0)},
    "AdherenceEvidence": {"1.0.0": ("2.0.0", _unchanged_1_0_0)},
}
REJECTED_VERSIONS: dict[str, set[str]] = {
    "Plan": set(), "PlanCycleState": set(), "MealRecord": set(), "AdherenceEvidence": set(),
}
# Documents WITHOUT any version: (label, is_this_format(data), assigned_version, fn(data) -> data). Empty on purpose:
# no legacy format exists, and a missing version is never assumed to be 1.0.0. An entry needs a reliable fingerprint,
# a test and approval; assigned_version must be a released version with a path to the current one.
LEGACY_FORMATS: dict[str, list[tuple[str, Callable[[dict], bool], str, Callable[[dict], dict]]]] = {
    "Plan": [], "PlanCycleState": [], "MealRecord": [], "AdherenceEvidence": [],
}


@dataclass(frozen=True)
class _Kind:
    contract: str
    model: type
    collection: str
    version_key: str          # "schema_version" (a contract field) or "contract_version" (storage metadata)
    storage_keys: tuple[str, ...] = ()

    @property
    def metadata_version(self) -> bool:
        return self.version_key == "contract_version"


PLAN = _Kind("Plan", Plan, PLANS, "schema_version")
CYCLE = _Kind("PlanCycleState", PlanCycleState, CYCLE_STATES, "schema_version")
MEAL = _Kind("MealRecord", MealRecord, MEALS, "contract_version")
CHECKIN = _Kind("AdherenceEvidence", AdherenceEvidence, CHECKINS, "contract_version", ("patient_id",))
KINDS = (PLAN, CYCLE, MEAL, CHECKIN)


def _dump(kind: _Kind, obj, **storage_fields) -> dict:
    data = obj.model_dump(mode="json")
    for name in type(obj).model_fields:                     # top-level timestamps in the app's one fixed format
        value = getattr(obj, name)
        if isinstance(value, datetime):
            data[name] = iso(value)
    if kind.metadata_version:
        data["contract_version"] = SCHEMA_VERSION
    data.update(storage_fields)
    return data


def _load(kind: _Kind, doc: dict):
    """Stored document -> contract object, or UnsupportedContractVersion. Never guesses a version."""
    data = dict(doc)
    doc_id = data.pop("id", None)
    for k in kind.storage_keys:
        data.pop(k, None)
    version = data.pop("contract_version", None) if kind.metadata_version else data.get("schema_version")
    if version is None:
        matches = [f for f in LEGACY_FORMATS[kind.contract] if f[1](data)]
        if len(matches) != 1:                               # no (or an ambiguous) reliable fingerprint -> reject
            raise UnsupportedContractVersion(kind.collection, doc_id, None)
        _, _, version, convert = matches[0]
        data = convert(data)
    seen = set()
    while version != SCHEMA_VERSION:
        step = UPGRADES[kind.contract].get(version)
        if step is None or version in seen or version in REJECTED_VERSIONS[kind.contract]:
            raise UnsupportedContractVersion(kind.collection, doc_id, version)
        seen.add(version)
        version, upgrade = step
        data = upgrade(data)
    if not kind.metadata_version and data.get("schema_version") != SCHEMA_VERSION:
        raise UnsupportedContractVersion(kind.collection, doc_id, data.get("schema_version"))  # upgrade left it stale
    return kind.model.model_validate(data)


def unsupported_documents(store: Store, patient_id: str) -> list[tuple[str, str, str]]:
    """Read-only diagnostic: (collection, doc_id, reason) for every document of this patient that cannot be loaded."""
    out = []
    for kind in KINDS:
        for doc in store.query(kind.collection, [("patient_id", "==", patient_id)]):
            try:
                _load(kind, doc)
            except UnsupportedContractVersion as e:
                out.append((kind.collection, doc["id"], str(e)))
            except ValueError as e:                         # pydantic ValidationError is a ValueError
                out.append((kind.collection, doc["id"], f"invalid {kind.contract}: {str(e).splitlines()[0]}"))
    return out


def _owned(store: Store, kind: _Kind, patient_id: str, doc_id: str) -> dict:
    doc = store.get(kind.collection, doc_id)
    if not doc or doc.get("patient_id") != patient_id:     # same answer whether missing or someone else's
        raise NotFound(f"{kind.collection}/{doc_id}")
    return doc


# ------------------------------------------------------------------------------------------ cycle state
def _state_id(patient_id: str, revision: int) -> str:
    return f"{patient_id}_{revision:08d}"


def load_cycle_state(store: Store, patient_id: str) -> PlanCycleState | None:
    """The latest revision, or None if the patient has no cycle state yet."""
    docs = store.query(CYCLE_STATES, [("patient_id", "==", patient_id)], order_by="revision", descending=True, limit=1)
    return _load(CYCLE, docs[0]) if docs else None


def get_or_create_cycle_state(store: Store, patient_id: str, now: datetime) -> PlanCycleState:
    if type(patient_id) is not str:                         # 4.1 W1: a stored state always has a str id; refuse early
        raise InvalidGenesis([f"patient_id: must be a str, got {type(patient_id).__name__}"])
    state = load_cycle_state(store, patient_id)
    if state is not None:
        return state
    fresh = new_cycle_state(patient_id, now)                # revision 0
    validate_genesis(fresh, patient_id)                     # T0 (U1 Step 4.1): only a fresh genesis of EXACTLY this id
    try:
        store.create(CYCLE_STATES, _state_id(patient_id, fresh.revision), _dump(CYCLE, fresh))
        return fresh
    except AlreadyExists:                                   # another request created it first: use theirs
        return load_cycle_state(store, patient_id)


def _canonical(payload: dict) -> str:
    """The canonical text of a storage payload. JSON encoding reads the underlying str / int / float data, so a value
    with its own __eq__ / __ne__ (e.g. a str subclass that "equals everything") cannot fake equality here."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _state_payload(state: PlanCycleState) -> str | None:
    """Canonical text of what _dump(CYCLE, state) would write; None if it cannot even be serialised."""
    try:
        state.model_dump(mode="json", warnings="error")           # wrongly typed values fail, never just warn
        return _canonical(_dump(CYCLE, state))
    except (PydanticSerializationError, ValueError, TypeError, AttributeError, OverflowError):
        return None


def _require_exact_identity(state, what: str) -> None:
    """G3 (U1 Step 4.2 review): patient_id and revision must be exactly str and int before they are compared or used
    to build a record id - never objects whose ==, != or formatting the caller controls."""
    if type(getattr(state, "patient_id", None)) is not str:
        raise ValueError(f"{what}.patient_id must be a str")
    if type(getattr(state, "revision", None)) is not int:
        raise ValueError(f"{what}.revision must be an int")


def _require_persisted(store: Store, state: PlanCycleState) -> PlanCycleState:
    """`state` must be exactly the stored record <patient_id>_<revision> - not a look-alike built by the caller.
    Returns the STORED state, which callers use from then on (G1, U1 Step 4.2 review).

    Compared canonically (the storage payload's JSON text, see _canonical), not with ==: model equality defers to the
    field values' own __eq__, so a hand-built `previous` with a str subclass that "equals everything" used to pass.
    Revision records are created once and never changed (tests/test_gmp_storage.py tripwire), so a record that
    matches now still matches when the next revision is created: read-then-create(N+1) is a compare-and-set."""
    _require_exact_identity(state, "previous")
    doc = store.get(CYCLE_STATES, _state_id(state.patient_id, state.revision))
    if doc is None:
        raise StoredRecordMismatch(f"cycle state revision {state.revision} of patient {state.patient_id} is not stored")
    stored = _load(CYCLE, doc)
    if stored != state or _state_payload(state) != _canonical(_dump(CYCLE, stored)):
        raise StoredRecordMismatch(f"the supplied cycle state revision {state.revision} of patient {state.patient_id} "
                                   f"differs from the stored record")
    return stored


def _require_valid_successor(new: PlanCycleState) -> tuple[dict, PlanCycleState]:
    """F1 + G2 (U1 Step 4.2 review): returns (payload, reloaded) - the EXACT payload that will be written and the
    state it loads back as. `new` must be a complete, valid and canonical PlanCycleState:

    1. re-validated from its own strict dump (model_copy / model_construct skip the validators; e.g. status
       plan_active without a plan could otherwise be stored and never load again), and it must serialise exactly
       like the re-validated state (else a value would be silently normalised on reload, e.g. stripped whitespace);
    2. G2: the actual storage payload _dump(CYCLE, checked) - built ONLY from the validated plain copy `checked`,
       never from `new` (4.3 review F-2); it formats top-level timestamps differently (iso()) - is round-tripped
       through JSON as the store does, loaded back with _load, and must re-serialise to the identical payload. Only
       that validated payload is written; nothing else is serialised afterwards."""
    try:
        dumped = new.model_dump(mode="json", warnings="error")   # a wrongly typed value fails here, never just warns
        checked = PlanCycleState.model_validate(dumped)
    except (PydanticSerializationError, ValueError, TypeError, AttributeError) as e:   # ValidationError is a ValueError
        raise InvalidCycleState([f"state: not a valid PlanCycleState ({str(e).splitlines()[0]})"]) from e
    # 4.3 review F-2: top-level timestamps are formatted for storage by iso() (strftime). A datetime SUBCLASS could
    # format a different time than the one every check read, so it is refused - only exactly `datetime` is accepted.
    timestamps = [name for name in PlanCycleState.model_fields if type(getattr(checked, name)) is datetime]
    odd = [name for name in timestamps if type(getattr(new, name, None)) is not datetime]
    if odd:
        raise InvalidCycleState([f"{name}: must be exactly a datetime, got {type(getattr(new, name, None)).__name__} "
                                 f"(its own formatting could differ from the validated value)" for name in odd])
    if checked.model_dump(mode="json") != dumped:
        changed = sorted(k for k, v in checked.model_dump(mode="json").items() if dumped.get(k) != v)
        raise InvalidCycleState([f"{k}: would be stored in a non-canonical form" for k in changed]
                                or ["state: would be stored in a non-canonical form"])
    try:                                                          # G2: exactly what will be written
        payload = _dump(CYCLE, checked)       # F-2: built ONLY from the validated plain copy, never from `new`
        text = _canonical(payload)
        reloaded = _load(CYCLE, json.loads(text))
        reloaded_text = _canonical(_dump(CYCLE, reloaded))
    except (PydanticSerializationError, UnsupportedContractVersion, ValueError, TypeError, AttributeError,
            OverflowError) as e:
        raise InvalidCycleState([f"state: the storage payload cannot be loaded back ({str(e).splitlines()[0]})"]) from e
    if reloaded_text != text:
        again = json.loads(reloaded_text)
        changed = sorted(k for k in set(payload) | set(again) if payload.get(k) != again.get(k))
        raise InvalidCycleState([f"{k}: the storage payload is not canonical" for k in changed]
                                or ["state: the storage payload is not canonical"])
    return payload, reloaded


def _require_record_matches_plan(store: Store, stored: PlanCycleState, new: PlanCycleState) -> None:
    """D-c (M1 correction): the plan record a closure appends must be attributed to the cycle of its plan DOCUMENT
    (written once at the start) and of the stored state. Reads the plan record directly; InvalidCycleState otherwise."""
    records = getattr(new, "plan_history", None)
    record = records[-1] if type(records) is list and records else None
    if type(record) is not PlanOutcomeRecord or type(record.plan_id) is not str:
        raise InvalidCycleState(["plan_history: a closure must append a plan record"])
    try:
        plan = _load(PLAN, _owned(store, PLAN, stored.patient_id, record.plan_id))
    except (NotFound, UnsupportedContractVersion, ValueError) as e:
        raise InvalidCycleState([f"plan_history: the closed plan {record.plan_id!r} is not a stored plan of this "
                                 f"patient ({str(e).splitlines()[0]})"]) from e
    if not (record.cycle_id == plan.cycle_id == stored.cycle_id):
        raise InvalidCycleState([f"plan_history: the record's cycle_id {record.cycle_id!r} must be its plan document's "
                                 f"cycle {plan.cycle_id!r} and the stored cycle {stored.cycle_id!r}"])


def save_cycle_state(store: Store, previous: PlanCycleState, new: PlanCycleState, *,
                     authorization=None) -> PlanCycleState:
    """Append revision previous+1. Unchanged state (an idempotent replay) writes nothing.

    Step 5a: a T8 (delivery update) or T9 (doctor follow-up) successor needs `authorization` from
    app.gmp.authorization for exactly this change (verified last, before the write); every other transition must not
    carry one. For authorized saves the write outcome is reported precisely: WriteNotApplied (this attempt wrote
    nothing), WriteOutcomeUnknown (cannot be established), success also when an identical revision is already stored
    (an earlier attempt of this exact transition), RevisionConflict when a different one is. No retries here.

    `previous` must be EXACTLY the persisted revision (StoredRecordMismatch otherwise, nothing written): a caller
    cannot build a look-alike `previous` with the right revision number and save a successor of it. A stale but
    genuine `previous` fails at the atomic create of revision previous+1 (RevisionConflict: reload and decide again).

    U1 Step 4.2 review: the STORED previous state (G1) and the reloaded validated successor (G2) - never the caller's
    objects - are used for every check, the record id and the result; patient_id / revision must be exactly str /
    int (G3).
    """
    for state, what in ((previous, "previous"), (new, "new")):    # F-2: no subclass may override model_dump & co.
        if type(state) is not PlanCycleState:
            raise InvalidCycleState([f"{what}: must be exactly a PlanCycleState, got {type(state).__name__}"])
    _require_exact_identity(previous, "previous")               # G3: before any comparison
    _require_exact_identity(new, "new")
    if new.patient_id != previous.patient_id:
        raise ValueError("a cycle state cannot change patient")
    if new.revision == previous.revision:
        if new != previous:
            raise ValueError("state changed without a new revision")
        stored = _require_persisted(store, previous)        # a replay only "succeeds" for a state that IS stored
        if _state_payload(new) != _canonical(_dump(CYCLE, stored)):         # G1: canonical, not __eq__
            raise ValueError("state changed without a new revision")
        return stored                                        # the stored state, never the caller's object
    if new.revision != previous.revision + 1:
        raise ValueError(f"next revision must be {previous.revision + 1}, got {new.revision}")
    stored = _require_persisted(store, previous)            # G1: from here on only the stored previous state
    plan_start = is_plan_start(stored, new)
    if plan_start:                                          # T1 (U1 Step 4.2); other transitions: later mini-tasks
        request_id, plan_id = validate_plan_start(stored, new)
        _require_plan_for_start(store, stored, new, request_id, plan_id)
    if closes_a_plan(stored, new):                          # 4.3 (H4): evaluation results T2-T5 are never stored;
        validate_critical_interruption(stored, new)         # only a critical-event interruption (T6) may close a plan
        _require_record_matches_plan(store, stored, new)    # D-c: the record's cycle = its plan document's cycle
    payload, successor = _require_valid_successor(new)      # F1 + G2: the exact payload, validated by reloading it
    if not plan_start:                                      # 4.3 review F-1: no evaluation side effects either
        validate_no_evaluation_effects(stored, new)         # (a validated T1 replay already fixes every field)
    validate_escalation_changes(stored, new, successor)     # 4.3.1: escalations change only as T6-T9 change them
    if new_escalation_ids(stored, successor):               # 4.4 H-2: a new escalation is exactly a trusted T6 one,
        try:                                                # its deliveries rebuilt for the care team resolved HERE
            care_team = resolve_care_team(store, stored.patient_id)
        except TrustError as e:                             # (CareTeamError is a TrustError) - nothing is written
            raise InvalidNewEscalation([f"care_team: the trusted care team cannot be resolved: {e}"]) from e
        validate_new_escalations(stored, new, successor, care_team)
    if successor.patient_id != stored.patient_id or successor.revision != stored.revision + 1:   # G3, plain values
        raise ValueError(f"next revision must be {stored.revision + 1} of patient {stored.patient_id}, got "
                         f"{successor.revision} of patient {successor.patient_id}")
    validate_real_transition(stored, successor)             # D4: a new revision records a real transition
    change = escalation_change_kind(stored, successor)      # Step 5a: T8 / T9 need an authorization (last check)
    if change is None:
        if authorization is not None:
            raise TransitionNotAuthorized(["authorization: this transition needs no authorization"])
    else:
        kind, details = change
        doctor_id = None
        if kind == "t9":
            try:
                doctor_id = resolve_care_team(store, stored.patient_id).doctor_id
            except TrustError as e:
                raise TransitionNotAuthorized([f"care_team: the trusted care team cannot be resolved: {e}"]) from e
        verify_transition_authorization(authorization, kind=kind, details=details, previous=stored,
                                        successor=successor, care_team_doctor_id=doctor_id)
    try:
        store.create(CYCLE_STATES, _state_id(successor.patient_id, successor.revision), payload)
    except AlreadyExists as e:
        if change is None:
            raise RevisionConflict(f"revision {successor.revision} for patient {successor.patient_id} was saved by "
                                   f"another writer") from e
        return _settle_existing_revision(store, successor, payload, e)
    except StoreUnavailable:
        raise                                               # this attempt was not made; says nothing about earlier ones
    except CreateNotApplied as e:
        if change is None:
            raise
        raise WriteNotApplied(f"revision {successor.revision} for patient {successor.patient_id}: this attempt wrote "
                              f"nothing") from e
    except Exception as e:                                  # noqa: BLE001 - e.g. a failed commit (outcome unknown)
        if change is None:
            raise
        raise WriteOutcomeUnknown(f"revision {successor.revision} for patient {successor.patient_id}: the write "
                                  f"outcome cannot be established") from e
    return successor


def _settle_existing_revision(store: Store, successor: PlanCycleState, payload: dict,
                              conflict: AlreadyExists) -> PlanCycleState:
    """Authorized save, revision P+1 already exists: read it back (no write). Identical to our exact payload -> an
    earlier attempt of this exact transition is stored -> success. Different -> another writer won. Unreadable /
    missing -> the outcome cannot be established. (A present identical record is positive proof: revision records
    are immutable.)"""
    doc_id = _state_id(successor.patient_id, successor.revision)
    try:
        existing = store.get(CYCLE_STATES, doc_id)
    except Exception as e:                                  # noqa: BLE001
        raise WriteOutcomeUnknown(f"{doc_id} exists but cannot be read back") from e
    if existing is None:
        raise WriteOutcomeUnknown(f"{doc_id} was reported to exist but cannot be found") from conflict
    if _canonical(existing) == _canonical({**payload, "id": doc_id}):
        return successor
    raise RevisionConflict(f"revision {successor.revision} for patient {successor.patient_id} was saved by another "
                           f"writer") from conflict


def cycle_state_history(store: Store, patient_id: str) -> list[PlanCycleState]:
    """Every saved revision, oldest first (audit trail). No limit: the history is complete.

    Queried newest first - the same index as load_cycle_state - and reversed here. Revision numbers are unique per
    patient (they are part of the document id), so the order has no ties.
    """
    docs = store.query(CYCLE_STATES, [("patient_id", "==", patient_id)], order_by="revision", descending=True)
    return [_load(CYCLE, d) for d in reversed(docs)]


# ------------------------------------------------------------------------------------------ plans
def plan_id_for(patient_id: str, request_id: str) -> str:
    """Deterministic: the same patient + request_id always maps to the same plan id."""
    return "plan_" + hashlib.sha256(f"{patient_id}|{request_id}".encode()).hexdigest()[:24]


class StartOutcome(str, Enum):
    STARTED = "started"
    DUPLICATE_REQUEST = "duplicate_request"                 # this request_id already started a plan
    ACTIVE_PLAN_EXISTS = "active_plan_exists"
    MEDICAL_FOLLOW_UP_REQUIRED = "medical_follow_up_required"
    REQUEST_ID_ALREADY_USED = "request_id_already_used"     # its plan was saved but never started and no longer fits
    PLAN_LIMIT_REACHED = "plan_limit_reached"               # M2.1: both plans of the cycle are used (never a P3)
    MISSING_INFORMATION_REQUIRED = "missing_information_required"   # M2.1: P2 after insufficient data needs more info


@dataclass
class StartResult:
    outcome: StartOutcome
    state: PlanCycleState
    plan: Plan | None = None
    orphan_plan_id: str | None = None


# Builds the plan for an allowed request: (decision, current state, plan_id, request_id) -> Plan.
# Supplied by the plan engine (a later stage); it must use the given plan_id and request_id.
PlanBuilder = Callable[[PlanRequestDecision, PlanCycleState, str, str], Plan]


def _committed_ids(state: PlanCycleState | None) -> set[str]:
    return set(state.processed_request_ids.values()) if state else set()


def _fits(plan: Plan, patient_id: str, request_id: str, state: PlanCycleState, decision: PlanRequestDecision) -> bool:
    """May this stored (orphan) plan still be started for this request in the current state?"""
    return (plan.patient_id == patient_id and plan.generation.request_id == request_id
            and plan.cycle_id == state.cycle_id and plan.kind == decision.plan_kind
            and plan.sequence_in_cycle == decision.sequence_in_cycle)


def _require_plan_for_start(store: Store, previous: PlanCycleState, new: PlanCycleState, request_id: str,
                            plan_id: str) -> None:
    """T1 (U1 Step 4.2): the plan a start activates must be STORED, owned by this patient and exactly the plan for this
    request. Read straight from storage: start_plan() creates the plan record before it saves the cycle state, and
    get_plan() only returns committed plans. Nothing comes from the caller's plan object; InvalidPlanStart otherwise."""
    patient = previous.patient_id
    problems = []
    expected_id = plan_id_for(patient, request_id)
    if plan_id != expected_id:
        problems.append(f"active_plan_id: must be plan_id_for(patient, request) = {expected_id!r}, got {plan_id!r}")
    try:
        doc = _owned(store, PLAN, patient, plan_id)
    except NotFound:
        raise InvalidPlanStart(problems + [f"plan: {PLANS}/{plan_id} is not a stored plan of patient {patient}"])
    try:
        plan = _load(PLAN, doc)
    except (UnsupportedContractVersion, ValueError) as e:      # unknown version / not a valid Plan
        raise InvalidPlanStart(problems + [f"plan: the stored plan cannot be loaded ({str(e).splitlines()[0]})"])
    decision = check_plan_request(previous, request_id)
    # 2.0.0 (R4): the plan document has no status any more - the cycle state is authoritative. A plan that starts must
    # be a current-version plan (never a legacy record read from an older version, R3) that this cycle never closed.
    expected = {"plan_id": plan_id, "patient_id": patient, "generation.request_id": request_id,
                "cycle_id": previous.cycle_id, "kind": new.active_plan_kind, "duration": new.active_plan_duration,
                "sequence_in_cycle": decision.sequence_in_cycle, "migrated_from": None, "already_closed": False}
    actual = {"plan_id": plan.plan_id, "patient_id": plan.patient_id, "generation.request_id": plan.generation.request_id,
              "cycle_id": plan.cycle_id, "kind": plan.kind, "duration": plan.duration,
              "sequence_in_cycle": plan.sequence_in_cycle, "migrated_from": plan.migrated_from,
              "already_closed": plan.plan_id in previous.evaluated_plan_ids}
    problems += [f"plan.{k}: must be {v!r} for this start, the stored plan has {actual[k]!r}"
                 for k, v in expected.items() if actual[k] != v]
    if not problems and not _fits(plan, patient, request_id, previous, decision):   # the existing start_plan rule
        problems.append("plan: does not fit this request (storage._fits)")
    if problems:
        raise InvalidPlanStart(problems)


def start_plan(store: Store, patient_id: str, request_id: str, build: PlanBuilder, now: datetime,
               max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> StartResult:
    """Save a new plan and make it active, safely under concurrency and retries.

    1. plan document (deterministic id) is created - or an existing one for this request is reused, never rebuilt
    2. cycle-state revision N+1 is created - the COMMIT POINT. On RevisionConflict: reload and decide again.

    M2.1 (F1): every refused request returns its outcome BEFORE the plan builder is called or any plan document is read
    or written. A refusal this function does not know raises CycleError (fail closed) - never reaches the builder.
    The information-sufficiency confirmation is never given here (limitation #3): P2 after insufficient data stays
    MISSING_INFORMATION_REQUIRED.
    """
    plan_id = plan_id_for(patient_id, request_id)
    for _ in range(max_attempts):
        state = get_or_create_cycle_state(store, patient_id, now)
        decision = check_plan_request(state, request_id)
        if decision.outcome == RequestOutcome.DUPLICATE_REQUEST:
            return StartResult(StartOutcome.DUPLICATE_REQUEST, state, get_plan(store, patient_id, decision.existing_plan_id))
        if decision.outcome == RequestOutcome.ACTIVE_PLAN_EXISTS:
            return StartResult(StartOutcome.ACTIVE_PLAN_EXISTS, state, get_plan(store, patient_id, decision.existing_plan_id))
        if decision.outcome == RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED:
            return StartResult(StartOutcome.MEDICAL_FOLLOW_UP_REQUIRED, state)
        if decision.outcome == RequestOutcome.PLAN_LIMIT_REACHED:
            return StartResult(StartOutcome.PLAN_LIMIT_REACHED, state)
        if decision.outcome == RequestOutcome.MISSING_INFORMATION_REQUIRED:
            return StartResult(StartOutcome.MISSING_INFORMATION_REQUIRED, state)
        if decision.allowed is not True or decision.outcome != RequestOutcome.ALLOWED:
            raise CycleError(f"plan request refused ({decision.outcome.value}); the plan builder is never called")

        existing = store.get(PLANS, plan_id)
        if existing is None:
            plan = build(decision, state, plan_id, request_id)
            if plan.plan_id != plan_id or not _fits(plan, patient_id, request_id, state, decision):
                raise ValueError("the plan builder must use the given plan_id, patient, request_id, cycle_id and decision")
            try:
                store.create(PLANS, plan_id, _dump(PLAN, plan))
            except AlreadyExists:                           # a concurrent copy of this request saved it first
                existing = store.get(PLANS, plan_id)
        if existing is not None:
            if existing.get("patient_id") != patient_id:
                raise StorageError(f"{PLANS}/{plan_id} belongs to another patient")
            plan = _load(PLAN, existing)
            if not _fits(plan, patient_id, request_id, state, decision):
                return StartResult(StartOutcome.REQUEST_ID_ALREADY_USED, state, orphan_plan_id=plan_id)

        new = register_plan_start(state, plan_id=plan.plan_id, request_id=request_id, kind=plan.kind,
                                  duration=plan.duration, now=now)
        try:
            return StartResult(StartOutcome.STARTED, save_cycle_state(store, state, new), plan)
        except RevisionConflict:
            continue                                        # someone else changed the state: decide again
    raise RevisionConflict(f"could not start a plan for patient {patient_id} after {max_attempts} attempts")


def get_plan(store: Store, patient_id: str, plan_id: str) -> Plan:
    """A committed plan of this patient; orphans and other patients' plans are NotFound.

    The plan inside the document must carry the document's own id (StoredRecordMismatch otherwise): a record whose
    content is another plan is never returned under this plan's id."""
    if plan_id not in _committed_ids(load_cycle_state(store, patient_id)):
        raise NotFound(f"{PLANS}/{plan_id}")
    plan = _load(PLAN, _owned(store, PLAN, patient_id, plan_id))
    if plan.plan_id != plan_id or plan.patient_id != patient_id:
        raise StoredRecordMismatch(f"{PLANS}/{plan_id} contains plan {plan.plan_id!r} of patient {plan.patient_id!r}")
    return plan


def _plan_docs_newest_first(store: Store, patient_id: str) -> list[dict]:
    """Every plan document of the patient (no limit), newest first; equal created_at ordered by id (descending)."""
    docs = store.query(PLANS, [("patient_id", "==", patient_id)], order_by="created_at", descending=True)
    return sorted(docs, key=lambda d: (d["created_at"], d["id"]), reverse=True)


def list_plans(store: Store, patient_id: str) -> list[Plan]:
    """All committed plans, newest first. (Plans per patient are few, so no paging.)"""
    committed = _committed_ids(load_cycle_state(store, patient_id))
    return [_load(PLAN, d) for d in _plan_docs_newest_first(store, patient_id) if d["id"] in committed]


def list_orphan_plans(store: Store, patient_id: str) -> list[str]:
    """Diagnostic: ids of saved plans that were never started, oldest first (kept for audit, never shown as plans)."""
    committed = _committed_ids(load_cycle_state(store, patient_id))
    return [d["id"] for d in reversed(_plan_docs_newest_first(store, patient_id)) if d["id"] not in committed]


# Plan documents are written ONCE, by start_plan (Store.create). There is deliberately no function that changes a
# stored plan: plan mutations (status, reviews, progress, evaluations) need an approved versioning mechanism first.
# tests/test_gmp_storage.py::test_only_start_plan_writes_plan_documents enforces this.


# ------------------------------------------------------------------------------------------ check-ins
def add_checkin(store: Store, patient_id: str, *, plan_id: str, task_id: str, due_date: date,
                state: TaskCompletionState, now: datetime) -> AdherenceEvidence:
    """Append one patient check-in. Corrections are new submissions; nothing is overwritten."""
    plan = get_plan(store, patient_id, plan_id)
    if task_id not in {t.task_id for t in plan.tasks}:
        raise ValueError(f"task {task_id} is not part of plan {plan_id}")
    if not plan.start_date <= due_date <= plan.end_date:
        raise ValueError(f"{due_date} is outside plan {plan_id}")
    ev = AdherenceEvidence(evidence_id=f"chk_{uuid.uuid4().hex}", plan_id=plan_id, task_id=task_id, due_date=due_date,
                           state=state, source="patient_checkin", recorded_at=now)
    store.create(CHECKINS, ev.evidence_id, _dump(CHECKIN, ev, patient_id=patient_id))
    return ev


def checkin_history(store: Store, patient_id: str, plan_id: str) -> list[AdherenceEvidence]:
    """Every submission for the plan, oldest first, including corrected ones."""
    docs = store.query(CHECKINS, [("patient_id", "==", patient_id), ("plan_id", "==", plan_id)], order_by="recorded_at")
    return sorted((_load(CHECKIN, d) for d in docs), key=lambda e: (e.recorded_at, e.evidence_id))


def effective_checkins(store: Store, patient_id: str, plan_id: str) -> list[AdherenceEvidence]:
    """The newest submission per (task, due date)."""
    latest: dict[tuple[str, date], AdherenceEvidence] = {}
    for ev in checkin_history(store, patient_id, plan_id):
        latest[(ev.task_id, ev.due_date)] = ev              # history is oldest first, so the last one wins
    return sorted(latest.values(), key=lambda e: (e.due_date, e.task_id))


# ------------------------------------------------------------------------------------------ meals
def _check_meal(meal: MealRecord) -> None:
    if meal.analysis is not None and meal.analysis.is_demo:
        raise ValueError("demo meal analyses are never saved")


def save_meal(store: Store, meal: MealRecord) -> MealRecord:
    """Store a new meal (meal_id must be new)."""
    _check_meal(meal)
    store.create(MEALS, meal.meal_id, _dump(MEAL, meal))
    return meal


def get_meal(store: Store, patient_id: str, meal_id: str) -> MealRecord:
    return _load(MEAL, _owned(store, MEAL, patient_id, meal_id))


def replace_meal(store: Store, patient_id: str, meal: MealRecord) -> MealRecord:
    _owned(store, MEAL, patient_id, meal.meal_id)
    if meal.patient_id != patient_id:
        raise ValueError("a meal cannot move to another patient")
    _check_meal(meal)
    store.set(MEALS, meal.meal_id, _dump(MEAL, meal))
    return meal


def delete_meal(store: Store, patient_id: str, meal_id: str) -> None:
    _owned(store, MEAL, patient_id, meal_id)
    store.delete(MEALS, meal_id)


def page_meals(store: Store, patient_id: str, limit: int = 50, before: datetime | None = None,
               since: datetime | None = None, until: datetime | None = None) -> MealPage:
    """Newest first by eaten_at, paged with next_before - same rules as GET /glucose/readings."""
    where = [("patient_id", "==", patient_id)]
    if before:
        where.append(("eaten_at", "<", iso(before)))
    if since:
        where.append(("eaten_at", ">=", iso(since)))
    if until:
        where.append(("eaten_at", "<=", iso(until)))
    docs = store.query(MEALS, where, order_by="eaten_at", descending=True, limit=limit)
    full = len(docs) == limit
    if full:                                                # keep every meal of the boundary instant on this page
        last, seen = docs[-1]["eaten_at"], {d["id"] for d in docs}
        docs += [d for d in store.query(MEALS, [("patient_id", "==", patient_id), ("eaten_at", "==", last)])
                 if d["id"] not in seen]
    items = [_load(MEAL, d) for d in docs]
    return MealPage(items=items, next_before=items[-1].eaten_at if full else None)
