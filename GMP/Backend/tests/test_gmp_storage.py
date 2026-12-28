"""Generate My Plan persistence (app/gmp/storage.py) on the real SqliteStore."""
import ast
import contextlib
import functools
import inspect
import json
import re
import sqlite3
import sys
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.gmp import storage as gs
from app.gmp.contracts.common import SCHEMA_VERSION, PlanDuration, Recipient, TaskCompletionState
from app.gmp.contracts.cycle import (CycleStatus, PlanOutcomeRecord, acknowledge_medical_follow_up,
                                     classify_reading, record_alert_delivery, record_critical_event)
from app.gmp.contracts.examples import example_meals, example_plan
from app.gmp.contracts.meal_contract import MealRecord
from app.gmp.contracts.plan import OutcomeResult, Plan
from app.gmp.contracts.safety_config import trusted_config
from app.gmp.trusted import resolve_care_team
from app.store import AlreadyExists, NotFound, SqliteStore
from gmp_trust_helpers import seed_relationships

P1, P2 = "patA", "patB"
NOW = datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ runtime tripwire for plan-document writes
class RecordingStore:
    """Wraps a Store for tests. Exposes ONLY the Store API (no _db) and records every write.

    A write to gmp_plans is a violation unless it is create() called directly by storage.start_plan, or the test
    marked it explicitly with direct_plan_writes() (fixtures that simulate earlier, failed attempts).
    A write to gmp_cycle_states is a violation unless it is create() called directly by
    storage.get_or_create_cycle_state or storage.save_cycle_state - there is NO test exemption for cycle states.
    Every authorized cycle-state create is remembered with its content (cycle_state_docs), so that
    assert_cycle_states_match_authorized_writes() can detect rows written AROUND the Store API (raw SQL, another
    connection) as well.
    """

    def __init__(self, inner):
        self._inner = inner
        self._lock = threading.Lock()
        self._allowed = 0
        self.writes: list[tuple[str, str, str]] = []
        self.violations: list[str] = []
        self.cycle_state_docs: dict[str, dict] = {}

    def _record(self, method: str, coll: str, doc_id: str, caller) -> bool:
        if coll == gs.PLANS:
            authorized = self._allowed > 0 or (method == "create" and caller is gs.start_plan.__code__)
        elif coll == gs.CYCLE_STATES:
            authorized = method == "create" and caller in CYCLE_STATE_WRITERS
        else:
            authorized = True
        with self._lock:
            self.writes.append((method, coll, doc_id))
            if not authorized:
                self.violations.append(f"{method}({coll}, {doc_id}) from {caller.co_name}() "
                                       f"in {Path(caller.co_filename).name}:{caller.co_firstlineno}")
        return authorized

    @contextlib.contextmanager
    def direct_plan_writes(self):
        self._allowed += 1
        try:
            yield
        finally:
            self._allowed -= 1

    def get(self, coll, doc_id):
        return self._inner.get(coll, doc_id)

    def query(self, coll, where=(), order_by=None, descending=False, limit=None):
        return self._inner.query(coll, where, order_by=order_by, descending=descending, limit=limit)

    def create(self, coll, doc_id, data):
        authorized = self._record("create", coll, doc_id, sys._getframe(1).f_code)
        doc = self._inner.create(coll, doc_id, data)
        if coll == gs.CYCLE_STATES and authorized:
            with self._lock:
                self.cycle_state_docs[doc_id] = json.loads(json.dumps(doc))     # the exact stored content
        return doc

    def set(self, coll, doc_id, data):
        self._record("set", coll, doc_id, sys._getframe(1).f_code)
        return self._inner.set(coll, doc_id, data)

    def update(self, coll, doc_id, fields):
        self._record("update", coll, doc_id, sys._getframe(1).f_code)
        return self._inner.update(coll, doc_id, fields)

    def delete(self, coll, doc_id):
        self._record("delete", coll, doc_id, sys._getframe(1).f_code)
        return self._inner.delete(coll, doc_id)


def recording(inner) -> RecordingStore:
    return RecordingStore(inner)


def assert_no_plan_write_violations(*stores: RecordingStore) -> None:
    """No unauthorized Store-API write to gmp_plans or gmp_cycle_states (see RecordingStore)."""
    found = [v for s in stores for v in s.violations]
    assert found == [], "unauthorized writes to gmp_plans / gmp_cycle_states:\n" + "\n".join(found)


# The only functions allowed to create cycle-state records (each by a single store.create(CYCLE_STATES, ...)).
CYCLE_STATE_WRITERS = {gs.get_or_create_cycle_state.__code__, gs.save_cycle_state.__code__}


def stored_cycle_state_rows(db) -> dict[str, dict]:
    """Every gmp_cycle_states row as it is IN THE DATABASE (read-only SELECT on the given sqlite3 connection, which
    also sees what other connections committed)."""
    rows = db.execute("SELECT id, data FROM docs WHERE coll=?", (gs.CYCLE_STATES,)).fetchall()
    return {doc_id: json.loads(data) for doc_id, data in rows}


def assert_cycle_states_match_authorized_writes(db, *stores: RecordingStore) -> None:
    """Detects cycle-state writes that BYPASS the Store API: every row in the database must be exactly a document
    created through an authorized path (RecordingStore), and none of those may have been changed or deleted."""
    authorized = {}
    for s in stores:
        authorized.update(s.cycle_state_docs)
    stored = stored_cycle_state_rows(db)
    problems = [f"row {i} was not written through an authorized create" for i in sorted(set(stored) - set(authorized))]
    problems += [f"row {i} was deleted" for i in sorted(set(authorized) - set(stored))]
    problems += [f"row {i} was changed after it was created" for i in sorted(set(stored) & set(authorized))
                 if stored[i] != authorized[i]]
    assert problems == [], "cycle-state rows written around the Store API:\n" + "\n".join(problems)


@pytest.fixture
def store(store):
    """The conftest SqliteStore, wrapped: every test in this file runs through the tripwire, and at the end the
    database's cycle-state rows are reconciled with the authorized creates (catches raw / out-of-band writes)."""
    rec = RecordingStore(store)
    yield rec
    assert_no_plan_write_violations(rec)
    assert_cycle_states_match_authorized_writes(store._db, rec)


def build(decision, state, plan_id, request_id) -> Plan:
    """Stand-in for the plan engine: the contract example plan, placed in the current cycle. 2.0.0: the second plan
    of a cycle is the adapted plan (it references the cycle's previous plan)."""
    previous = state.plan_history[-1].plan_id if decision.sequence_in_cycle == 2 else None
    data = example_plan(PlanDuration.SEVEN_DAYS, kind=decision.plan_kind, previous_plan_id=previous).model_dump()
    data.update(plan_id=plan_id, patient_id=state.patient_id, cycle_id=state.cycle_id,
                kind=decision.plan_kind, sequence_in_cycle=decision.sequence_in_cycle)
    data["generation"]["request_id"] = request_id
    return Plan.model_validate(data)


def never_build(*_):
    raise AssertionError("the plan must be reused, not built again")


def meal(meal_id="m1", patient_id=P1, eaten_at=datetime(2026, 11, 16, 7, 40, tzinfo=timezone.utc), **changes) -> MealRecord:
    data = example_meals()[0].model_dump()
    data.update(meal_id=meal_id, patient_id=patient_id, eaten_at=eaten_at,
                logged_at=eaten_at + timedelta(minutes=5), **changes)   # the contract requires eaten_at <= logged_at
    return MealRecord.model_validate(data)


def started(store, patient=P1, request="req1") -> Plan:
    res = gs.start_plan(store, patient, request, build, NOW)
    assert res.outcome == gs.StartOutcome.STARTED
    return res.plan


# ------------------------------------------------------------------ round trips, storage keys, timestamps
def test_plan_and_cycle_state_round_trip(store):
    plan = started(store)
    assert gs.get_plan(store, P1, plan.plan_id) == plan
    raw = store.get(gs.PLANS, plan.plan_id)
    assert raw["id"] == plan.plan_id and raw["created_at"] == "2026-11-17T09:00:00.000000Z"   # app's iso() format
    state = gs.load_cycle_state(store, P1)
    assert state.revision == 1 and state.active_plan_id == plan.plan_id
    assert [s.revision for s in gs.cycle_state_history(store, P1)] == [0, 1]                 # append-only
    assert store.get(gs.CYCLE_STATES, f"{P1}_00000000") and store.get(gs.CYCLE_STATES, f"{P1}_00000001")


def test_meal_round_trip_and_metadata(store):
    m = meal(eaten_at=datetime(2026, 11, 16, 10, 40, tzinfo=timezone(timedelta(hours=3))))
    gs.save_meal(store, m)
    raw = store.get(gs.MEALS, "m1")
    assert raw["contract_version"] == SCHEMA_VERSION and raw["eaten_at"] == "2026-11-16T07:40:00.000000Z"
    assert gs.get_meal(store, P1, "m1") == m                                                 # same instant, same record


def test_demo_meals_are_never_saved(store):
    data = meal().model_dump()
    data["analysis"]["is_demo"] = True
    with pytest.raises(ValueError, match="demo"):
        gs.save_meal(store, MealRecord.model_validate(data))
    assert store.get(gs.MEALS, "m1") is None


# ------------------------------------------------------------------ ownership
def test_other_patients_records_are_not_found(store):
    plan = started(store)
    gs.save_meal(store, meal())
    gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_1_log", due_date=date(2026, 11, 18),
                   state=TaskCompletionState.CONFIRMED, now=NOW)
    for call in (lambda: gs.get_plan(store, P2, plan.plan_id), lambda: gs.get_meal(store, P2, "m1"),
                 lambda: gs.delete_meal(store, P2, "m1"), lambda: gs.replace_meal(store, P2, meal(patient_id=P2)),
                 lambda: gs.add_checkin(store, P2, plan_id=plan.plan_id, task_id="t_1_log", due_date=date(2026, 11, 18),
                                        state=TaskCompletionState.CONFIRMED, now=NOW)):
        with pytest.raises(NotFound):
            call()
    assert gs.list_plans(store, P2) == [] and gs.page_meals(store, P2).items == []
    assert gs.checkin_history(store, P2, plan.plan_id) == []
    assert gs.get_meal(store, P1, "m1")                                                       # untouched


def test_replace_meal_cannot_move_it_to_another_patient(store):
    gs.save_meal(store, meal())
    with pytest.raises(ValueError, match="another patient"):
        gs.replace_meal(store, P1, meal(patient_id=P2))


# ------------------------------------------------------------------ A. concurrent plan creation
# Legitimate cycle-state transitions for storage tests (U1 Step 3): every saved state comes from a public cycle
# function applied to the STORED previous state. Evaluation is refused (H4) and there is no cancellation, so a plan
# is closed by a critical event (T6) followed by the assigned doctor's follow-up (T9). The critical value is derived
# from the trusted configuration's own critical-low threshold - no clinical value is set here.
CRITICAL_LOW_VALUE = trusted_config().threshold("glucose_critical_low_mg_dl") - 1


def _care_team(store, patient=P1):
    seed_relationships(store, patient, doctor_id=f"doc_{patient}", caregiver_id=f"cg_{patient}")
    return resolve_care_team(store, patient)


def _critical_event(state, team, reading_id):
    """T6 on `state` (not saved): (new_state, decision)."""
    a = classify_reading(reading_id=reading_id, value_mg_dl=CRITICAL_LOW_VALUE, taken_at=NOW, now=NOW)
    return record_critical_event(state, assessment=a, care_team=team, now=NOW)


def _interrupt_and_follow_up(store, team, reading_id, patient=P1):
    """T6 then T9, each saved from the stored state: closes any active plan, leaves the cycle ready for a new plan."""
    state = gs.load_cycle_state(store, patient)
    new, decision = _critical_event(state, team, reading_id)
    state = gs.save_cycle_state(store, state, new)
    done = acknowledge_medical_follow_up(state, escalation_id=decision.escalation_id, actor_role="doctor",
                                         actor_id=team.doctor_id, care_team=team, now=NOW)
    return gs.save_cycle_state(store, state, done)


def test_cycle_state_revisions_are_append_only_and_checked(store):
    team = _care_team(store)
    s0 = gs.get_or_create_cycle_state(store, P1, NOW)
    s1, _ = _critical_event(s0, team, "r1")                    # a legitimate successor of the stored revision 0
    assert s1.revision == 1 and s1 != s0
    assert gs.save_cycle_state(store, s0, s1) == s1
    rival, _ = _critical_event(s0, team, "r2")                 # a second writer based on the same revision 0
    assert rival.revision == 1 and rival != s1
    with pytest.raises(gs.RevisionConflict):
        gs.save_cycle_state(store, s0, rival)
    s2 = record_alert_delivery(s1, escalation_id=s1.open_escalations[0].escalation_id, recipient=Recipient.DOCTOR,
                               success=False, now=NOW)[0]      # a legitimate successor of revision 1 (revision 2)
    with pytest.raises(ValueError, match="next revision must be 2"):
        gs.save_cycle_state(store, s1, s2.model_copy(update={"revision": 3}))
    with pytest.raises(ValueError, match="without a new revision"):
        gs.save_cycle_state(store, s1, s2.model_copy(update={"revision": s1.revision}))   # changed, same revision
    assert gs.save_cycle_state(store, s1, s1) == s1             # idempotent replay: nothing written
    assert gs.load_cycle_state(store, P1) == s1


# ------------------------------------------------------------------ U1 Step 2: `previous` must be the stored record
def _stored_rows(store, patient=P1):
    return sorted((d["id"], json.dumps(d, sort_keys=True))
                  for d in store.query(gs.CYCLE_STATES, [("patient_id", "==", patient)]))


@contextlib.contextmanager
def _nothing_written(store, patient=P1, attempted_creates=0):
    """A rejected save leaves every stored revision exactly as it was. A mismatching `previous` is refused BEFORE any
    Store write (attempted_creates=0); a revision conflict is the atomic create of the next revision failing
    (attempted_creates=1, nothing stored)."""
    rows, writes = _stored_rows(store, patient), len(store.writes)
    yield
    assert store.writes[writes:] == [("create", gs.CYCLE_STATES, w[2]) for w in store.writes[writes:]]
    assert len(store.writes) - writes == attempted_creates
    assert _stored_rows(store, patient) == rows


def _successor(state, **changes):
    return state.model_copy(update={"revision": state.revision + 1, **changes})


def _started_state(store, patient=P1):
    res = gs.start_plan(store, patient, "req1", build, NOW)
    assert res.outcome == gs.StartOutcome.STARTED and gs.load_cycle_state(store, patient) == res.state
    return res.state


@pytest.mark.parametrize("forgery", ["plan closed", "data focus", "new cycle", "counter", "request ids"])
def test_save_rejects_a_forged_previous_with_the_right_revision(store, forgery):
    stored = _started_state(store)                                       # revision 1, plan active
    changes = {"plan closed": {"active_plan_id": None, "active_plan_kind": None, "active_plan_duration": None,
                               "status": CycleStatus.READY_FOR_INITIAL_PLAN},
               "data focus": {"data_collection_focus": True},
               "new cycle": {"cycle_id": "cyc_forged", "cycle_number": 2},
               "counter": {"consecutive_unsuccessful_plans": 1, "adapted_second_plan_available": True},
               "request ids": {"processed_request_ids": {}}}[forgery]
    forged = stored.model_copy(update=changes)
    assert forged.revision == stored.revision and forged != stored
    with _nothing_written(store), pytest.raises(gs.StoredRecordMismatch, match="differs from the stored record"):
        gs.save_cycle_state(store, forged, _successor(forged))
    assert gs.load_cycle_state(store, P1) == stored


def test_save_rejects_a_forged_previous_with_fabricated_history(store):
    stored = _started_state(store)
    fake = PlanOutcomeRecord(plan_id=stored.active_plan_id, kind=stored.active_plan_kind, sequence_in_cycle=1,
                             duration=stored.active_plan_duration, outcome_result=OutcomeResult.MET,
                             adherence_level=None, counted_as_unsuccessful=False, recorded_at=NOW)
    forged = stored.model_copy(update={"plan_history": [fake], "evaluated_plan_ids": [stored.active_plan_id],
                                       "active_plan_id": None, "active_plan_kind": None, "active_plan_duration": None,
                                       "status": CycleStatus.READY_FOR_INITIAL_PLAN})
    with _nothing_written(store), pytest.raises(gs.StoredRecordMismatch):
        gs.save_cycle_state(store, forged, _successor(forged))
    assert gs.load_cycle_state(store, P1) == stored and stored.plan_history == []


def test_save_rejects_a_previous_state_of_another_patient(store):
    mine = _started_state(store, P1)
    theirs = gs.get_or_create_cycle_state(store, P2, NOW)
    theirs = gs.save_cycle_state(store, theirs, _critical_event(theirs, _care_team(store, P2), "r_p2")[0])  # P2 rev 1
    with _nothing_written(store, P1), _nothing_written(store, P2):
        with pytest.raises(ValueError, match="cannot change patient"):              # P2's state, P1's successor
            gs.save_cycle_state(store, theirs, _successor(mine))
        relabelled = theirs.model_copy(update={"patient_id": P1})                    # P2's content under P1's id
        assert relabelled.revision == mine.revision
        with pytest.raises(gs.StoredRecordMismatch):
            gs.save_cycle_state(store, relabelled, _successor(relabelled))


@pytest.mark.parametrize("case", ["revision never stored", "patient without any state"])
def test_save_rejects_a_previous_revision_that_is_not_stored(store, case):
    stored = _started_state(store)
    if case == "revision never stored":
        ghost = stored.model_copy(update={"revision": 7})
    else:
        ghost = gs.new_cycle_state("patNobody", NOW)
    patient = ghost.patient_id
    with _nothing_written(store, patient), pytest.raises(gs.StoredRecordMismatch, match="is not stored"):
        gs.save_cycle_state(store, ghost, _successor(ghost))
    assert gs.load_cycle_state(store, P1) == stored
    assert gs.load_cycle_state(store, "patNobody") is None


def test_a_stale_previous_revision_cannot_overwrite_or_skip(store):
    team = _care_team(store)
    s0 = gs.get_or_create_cycle_state(store, P1, NOW)
    s1 = _started_state(store)                                           # revision 1 now exists
    assert gs.load_cycle_state(store, P1) == s1
    with _nothing_written(store, attempted_creates=1), pytest.raises(gs.RevisionConflict):   # genuine but stale
        gs.save_cycle_state(store, s0, _critical_event(s0, team, "r1")[0])
    with pytest.raises(ValueError, match="next revision must be 1"):     # and it cannot jump ahead either
        gs.save_cycle_state(store, s0, s0.model_copy(update={"revision": 2}))
    assert gs.load_cycle_state(store, P1) == s1


def test_two_writers_from_the_same_previous_revision_one_wins(store):
    team = _care_team(store)
    s1 = _started_state(store)
    first = gs.save_cycle_state(store, s1, _critical_event(s1, team, "r1")[0])     # two genuine T6 successors of
    rival = _critical_event(s1, team, "r2")[0]                                     # the same stored revision
    with _nothing_written(store, attempted_creates=1), pytest.raises(gs.RevisionConflict):
        gs.save_cycle_state(store, s1, rival)
    assert gs.load_cycle_state(store, P1) == first


def test_concurrent_writers_from_the_same_previous_revision_exactly_one_wins(tmp_path):
    path = str(tmp_path / "save_race.db")
    stores = [recording(SqliteStore(path)) for _ in range(10)]
    try:
        team = _care_team(stores[0])
        s1 = _started_state(stores[0])
        rivals = [_critical_event(s1, team, f"r{i}")[0] for i in range(10)]   # 10 genuine T6 successors of s1
        results, guard = [], threading.Lock()

        def write(i):
            try:
                gs.save_cycle_state(stores[i], s1, rivals[i])
                out = "saved"
            except Exception as e:
                out = type(e).__name__
            with guard:
                results.append(out)

        threads = [threading.Thread(target=write, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert Counter(results) == {"saved": 1, "RevisionConflict": 9}  # never a mismatch for a genuine previous
        assert gs.load_cycle_state(stores[0], P1).revision == 2
        assert_no_plan_write_violations(*stores)
        assert_cycle_states_match_authorized_writes(stores[0]._inner._db, *stores)
    finally:
        for s in stores:
            s._inner._db.close()


def test_idempotent_replay_is_unchanged_for_the_stored_state_only(store):
    s1 = _started_state(store)
    with _nothing_written(store):
        assert gs.save_cycle_state(store, s1, s1) == s1                  # genuine replay: same result, no write
        assert gs.save_cycle_state(store, gs.load_cycle_state(store, P1), s1) == s1
        forged = s1.model_copy(update={"data_collection_focus": True})
        with pytest.raises(gs.StoredRecordMismatch):                     # a look-alike is not "already saved"
            gs.save_cycle_state(store, forged, forged)
        ghost = s1.model_copy(update={"revision": 9})
        with pytest.raises(gs.StoredRecordMismatch, match="is not stored"):
            gs.save_cycle_state(store, ghost, ghost)
        with pytest.raises(ValueError, match="without a new revision"):  # existing check still comes first
            gs.save_cycle_state(store, s1, s1.model_copy(update={"data_collection_focus": True}))


def test_legitimate_saves_from_an_in_memory_previous_still_work(store):
    """get_or_create_cycle_state returns the state it created (not a re-read copy); timestamps with microseconds and a
    non-UTC offset must still compare equal to the stored record, so plan start keeps working."""
    now = datetime(2026, 11, 17, 12, 30, 15, 123456, tzinfo=timezone(timedelta(hours=3)))
    s0 = gs.get_or_create_cycle_state(store, P1, now)
    res = gs.start_plan(store, P1, "req1", build, now)
    assert res.outcome == gs.StartOutcome.STARTED and res.state.revision == 1
    later = now + timedelta(microseconds=1)                              # D4: a real transition (T6), not a
    a = classify_reading(reading_id="r_us", value_mg_dl=CRITICAL_LOW_VALUE, taken_at=later, now=later)   # bare
    t6, _ = record_critical_event(res.state, assessment=a, care_team=_care_team(store, P1), now=later)   # timestamp
    s2 = gs.save_cycle_state(store, res.state, t6)
    assert gs.load_cycle_state(store, P1) == s2 and s0.revision == 0 and s2.revision == 2


@pytest.mark.parametrize("connections", ["shared", "separate"])
def test_concurrent_plan_requests_start_exactly_one_plan(tmp_path, connections):
    path = str(tmp_path / "race.db")
    shared = recording(SqliteStore(path))
    stores = [shared if connections == "shared" else recording(SqliteStore(path)) for _ in range(20)]
    results, guard = [], threading.Lock()

    def request(i):
        try:
            r = gs.start_plan(stores[i], P1, f"req{i}", build, NOW, max_attempts=50)
            out = r.outcome.value
        except Exception as e:
            out = f"{type(e).__name__}: {e}"
        with guard:
            results.append(out)

    threads = [threading.Thread(target=request, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert Counter(results) == {"started": 1, "active_plan_exists": 19}
    state = gs.load_cycle_state(shared, P1)
    assert state.revision == 1 and len(state.processed_request_ids) == 1
    assert [p.plan_id for p in gs.list_plans(shared, P1)] == [state.active_plan_id]
    assert len(gs.list_orphan_plans(shared, P1)) <= 19          # losers' plan documents are never shown as plans
    assert_no_plan_write_violations(*{id(s): s for s in stores}.values())
    assert_cycle_states_match_authorized_writes(shared._inner._db, *{id(s): s for s in stores}.values())


def test_concurrent_copies_of_one_request_converge_on_one_plan(tmp_path):
    path = str(tmp_path / "dup.db")
    stores = [recording(SqliteStore(path)) for _ in range(10)]
    results, guard = [], threading.Lock()

    def request(i):
        r = gs.start_plan(stores[i], P1, "same-request", build, NOW, max_attempts=50)
        with guard:
            results.append((r.outcome.value, r.plan.plan_id))

    threads = [threading.Thread(target=request, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert Counter(o for o, _ in results) == {"started": 1, "duplicate_request": 9}
    assert {pid for _, pid in results} == {gs.plan_id_for(P1, "same-request")}
    assert gs.list_orphan_plans(stores[0], P1) == []
    assert_no_plan_write_violations(*stores)
    assert_cycle_states_match_authorized_writes(stores[0]._inner._db, *stores)


def test_builder_must_respect_the_request(store):
    def wrong(decision, state, plan_id, request_id):
        return build(decision, state, "plan_someone_else", request_id)
    with pytest.raises(ValueError, match="plan builder"):
        gs.start_plan(store, P1, "req1", wrong, NOW)


# ------------------------------------------------------------------ B. orphans and retries
def test_retry_after_failed_revision_reuses_the_orphan(store, monkeypatch):
    real_save = gs.save_cycle_state
    monkeypatch.setattr(gs, "save_cycle_state", lambda *a: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(RuntimeError):
        gs.start_plan(store, P1, "req1", build, NOW)            # plan saved, revision NOT saved
    pid = gs.plan_id_for(P1, "req1")
    assert gs.list_orphan_plans(store, P1) == [pid] and gs.list_plans(store, P1) == []
    with pytest.raises(NotFound):
        gs.get_plan(store, P1, pid)                             # an orphan is not a plan
    orphan_doc = store.get(gs.PLANS, pid)

    monkeypatch.setattr(gs, "save_cycle_state", real_save)
    res = gs.start_plan(store, P1, "req1", never_build, NOW)    # retry: reuse, never rebuild
    assert res.outcome == gs.StartOutcome.STARTED and res.plan.plan_id == pid
    assert store.get(gs.PLANS, pid) == orphan_doc               # exactly the stored plan
    assert gs.list_orphan_plans(store, P1) == []
    assert gs.start_plan(store, P1, "req1", never_build, NOW).outcome == gs.StartOutcome.DUPLICATE_REQUEST


def test_orphan_that_no_longer_fits_is_never_started(store):
    s0 = gs.get_or_create_cycle_state(store, P1, NOW)
    pid = gs.plan_id_for(P1, "old-request")
    stale = build(gs.check_plan_request(s0, "old-request"), s0, pid, "old-request")
    stale = Plan.model_validate({**stale.model_dump(), "cycle_id": "cyc_from_an_earlier_cycle"})
    with store.direct_plan_writes():                            # test fixture: left over from an earlier, failed attempt
        store.create(gs.PLANS, pid, gs._dump(gs.PLAN, stale))

    res = gs.start_plan(store, P1, "old-request", never_build, NOW)
    assert res.outcome == gs.StartOutcome.REQUEST_ID_ALREADY_USED and res.orphan_plan_id == pid and res.plan is None
    assert gs.load_cycle_state(store, P1).revision == 0         # nothing started
    assert started(store, request="new-request").plan_id == gs.plan_id_for(P1, "new-request")


def test_orphan_when_another_plan_won(store, monkeypatch):
    real_save = gs.save_cycle_state
    monkeypatch.setattr(gs, "save_cycle_state", lambda *a: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(RuntimeError):
        gs.start_plan(store, P1, "req1", build, NOW)
    monkeypatch.setattr(gs, "save_cycle_state", real_save)
    winner = started(store, request="req2")
    res = gs.start_plan(store, P1, "req1", never_build, NOW)
    assert res.outcome == gs.StartOutcome.ACTIVE_PLAN_EXISTS and res.plan.plan_id == winner.plan_id
    assert gs.list_orphan_plans(store, P1) == [gs.plan_id_for(P1, "req1")]


# ------------------------------------------------------------------ C. append-only check-ins
def test_checkin_corrections_keep_history_and_newest_wins(store):
    plan = started(store)
    day = date(2026, 11, 18)
    first = gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_1_log", due_date=day,
                           state=TaskCompletionState.CONFIRMED, now=NOW)
    fixed = gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_1_log", due_date=day,
                           state=TaskCompletionState.NO_EVIDENCE, now=NOW + timedelta(minutes=5))
    other = gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_1_check", due_date=day,
                           state=TaskCompletionState.PARTIAL, now=NOW + timedelta(minutes=1))
    assert gs.checkin_history(store, P1, plan.plan_id) == [first, other, fixed]   # nothing overwritten
    assert gs.effective_checkins(store, P1, plan.plan_id) == [other, fixed]
    raw = store.get(gs.CHECKINS, first.evidence_id)
    assert raw["patient_id"] == P1 and raw["contract_version"] == SCHEMA_VERSION and raw["source"] == "patient_checkin"


def test_checkins_are_validated_against_the_plan(store):
    plan = started(store)
    with pytest.raises(ValueError, match="not part of plan"):
        gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_unknown", due_date=date(2026, 11, 18),
                       state=TaskCompletionState.CONFIRMED, now=NOW)
    with pytest.raises(ValueError, match="outside plan"):
        gs.add_checkin(store, P1, plan_id=plan.plan_id, task_id="t_1_log", due_date=date(2026, 12, 30),
                       state=TaskCompletionState.CONFIRMED, now=NOW)
    with pytest.raises(NotFound):
        gs.add_checkin(store, P1, plan_id="plan_not_started", task_id="t_1_log", due_date=date(2026, 11, 18),
                       state=TaskCompletionState.CONFIRMED, now=NOW)


# ------------------------------------------------------------------ D. versions
def _raw_meal(store, doc_id, **meta):
    data = gs._dump(gs.MEAL, meal(meal_id=doc_id))
    data.pop("contract_version")
    data.update(meta)
    store.create(gs.MEALS, doc_id, data)
    return store.get(gs.MEALS, doc_id)


def test_documents_without_a_version_are_rejected_not_assumed(store):
    before = _raw_meal(store, "legacy")                         # valid MealRecord fields, but no contract_version
    with pytest.raises(gs.UnsupportedContractVersion) as e:
        gs.get_meal(store, P1, "legacy")
    assert e.value.found is None and e.value.doc_id == "legacy"
    assert store.get(gs.MEALS, "legacy") == before              # never changed or deleted


def test_unknown_versions_are_rejected(store):
    _raw_meal(store, "future", contract_version="9.9.9")
    with pytest.raises(gs.UnsupportedContractVersion):
        gs.get_meal(store, P1, "future")
    plan = started(store)
    with store.direct_plan_writes():                            # test fixture: a document of an unknown version
        store.update(gs.PLANS, plan.plan_id, {"schema_version": "0.9.0"})
    with pytest.raises(gs.UnsupportedContractVersion):
        gs.get_plan(store, P1, plan.plan_id)
    reasons = gs.unsupported_documents(store, P1)
    assert {(c, d) for c, d, _ in reasons} == {(gs.MEALS, "future"), (gs.PLANS, plan.plan_id)}


def test_registered_upgrade_and_legacy_mapping_are_applied(store, monkeypatch):
    _raw_meal(store, "old", contract_version="0.9.0")
    monkeypatch.setitem(gs.UPGRADES["MealRecord"], "0.9.0", (SCHEMA_VERSION, lambda d: {**d, "notes": "upgraded"}))
    assert gs.get_meal(store, P1, "old").notes == "upgraded"

    _raw_meal(store, "unversioned", legacy_marker=True)
    fingerprint = ("test format", lambda d: d.get("legacy_marker") is True, SCHEMA_VERSION,
                   lambda d: {k: v for k, v in d.items() if k != "legacy_marker"})
    monkeypatch.setitem(gs.LEGACY_FORMATS, "MealRecord", [fingerprint])
    assert gs.get_meal(store, P1, "unversioned").meal_id == "unversioned"
    monkeypatch.setitem(gs.LEGACY_FORMATS, "MealRecord", [fingerprint, fingerprint])
    with pytest.raises(gs.UnsupportedContractVersion):          # ambiguous fingerprint -> still rejected
        gs.get_meal(store, P1, "unversioned")


def test_upgrade_that_leaves_schema_version_stale_is_rejected(store, monkeypatch):
    plan = started(store)
    with store.direct_plan_writes():                            # test fixture: a document of an older version
        store.update(gs.PLANS, plan.plan_id, {"schema_version": "0.9.0"})
    monkeypatch.setitem(gs.UPGRADES["Plan"], "0.9.0", (SCHEMA_VERSION, lambda d: d))   # forgets to set schema_version
    with pytest.raises(gs.UnsupportedContractVersion):
        gs.get_plan(store, P1, plan.plan_id)
    monkeypatch.setitem(gs.UPGRADES["Plan"], "0.9.0", (SCHEMA_VERSION, lambda d: {**d, "schema_version": SCHEMA_VERSION}))
    assert gs.get_plan(store, P1, plan.plan_id) == plan


def test_explicitly_rejected_versions_are_refused_even_with_an_upgrade(store, monkeypatch):
    _raw_meal(store, "old", contract_version="0.9.0")
    monkeypatch.setitem(gs.UPGRADES["MealRecord"], "0.9.0", (SCHEMA_VERSION, lambda d: d))
    monkeypatch.setitem(gs.REJECTED_VERSIONS, "MealRecord", {"0.9.0"})
    with pytest.raises(gs.UnsupportedContractVersion) as e:
        gs.get_meal(store, P1, "old")
    assert e.value.found == "0.9.0"


def test_upgrade_loops_are_rejected_at_read_time(store, monkeypatch):
    _raw_meal(store, "loop", contract_version="0.8.0")
    monkeypatch.setitem(gs.UPGRADES["MealRecord"], "0.8.0", ("0.9.0", lambda d: d))
    monkeypatch.setitem(gs.UPGRADES["MealRecord"], "0.9.0", ("0.8.0", lambda d: d))
    with pytest.raises(gs.UnsupportedContractVersion):
        gs.get_meal(store, P1, "loop")


def test_shipped_registries_upgrade_1_0_0_and_reject_nothing():
    """2.0.0 (M1, R3 amended): every stored 1.0.0 document stays readable - one upgrade step per contract to 2.0.0,
    no rejected version, no legacy (unversioned) format."""
    contracts = {"Plan", "PlanCycleState", "MealRecord", "AdherenceEvidence"}
    assert set(gs.UPGRADES) == set(gs.REJECTED_VERSIONS) == set(gs.LEGACY_FORMATS) == contracts
    assert all(set(v) == {"1.0.0"} and v["1.0.0"][0] == "2.0.0" for v in gs.UPGRADES.values())
    assert all(v == set() for v in gs.REJECTED_VERSIONS.values())
    assert all(v == [] for v in gs.LEGACY_FORMATS.values())


# ------------------------------------------------------------------ ordering and completeness (newest-first queries)
def test_cycle_state_history_is_complete_and_oldest_first(store):
    team = _care_team(store)
    gs.get_or_create_cycle_state(store, P1, NOW)
    for i in range(10):                                          # 10 x 3 = 30 revisions: more than any default page
        assert gs.start_plan(store, P1, f"req{i}", build, NOW).outcome == gs.StartOutcome.STARTED       # T1
        _interrupt_and_follow_up(store, team, f"crit{i}")                                              # T6 + T9
    gs.get_or_create_cycle_state(store, P2, NOW)                 # another patient's state is not included
    history = gs.cycle_state_history(store, P1)
    assert [s.revision for s in history] == list(range(31))
    assert gs.load_cycle_state(store, P1).revision == 30         # newest-first query, limit 1
    raw = store.query(gs.CYCLE_STATES, [("patient_id", "==", P1)], order_by="revision", descending=True)
    assert [d["revision"] for d in raw] == list(range(30, -1, -1))   # what the index returns, before reversing


def _orphan(store, request_id, created_at):
    s0 = gs.get_or_create_cycle_state(store, P1, NOW)
    pid = gs.plan_id_for(P1, request_id)
    plan = build(gs.check_plan_request(s0, request_id), s0, pid, request_id)
    plan = Plan.model_validate({**plan.model_dump(), "created_at": created_at})
    with store.direct_plan_writes():                            # test fixture: an orphan from a failed attempt
        store.create(gs.PLANS, pid, gs._dump(gs.PLAN, plan))
    return pid


def test_orphan_plans_are_complete_oldest_first_with_ties_by_id(store):
    same = NOW + timedelta(hours=1)
    ids = {f"r{i}": _orphan(store, f"r{i}", same if i < 4 else NOW + timedelta(hours=i)) for i in range(8)}
    expected = sorted([ids[f"r{i}"] for i in range(4)]) + [ids[f"r{i}"] for i in range(4, 8)]
    assert gs.list_orphan_plans(store, P1) == expected           # 4 equal timestamps ordered by id, then by time
    assert gs.list_orphan_plans(store, P2) == []


def _built_at(created_at):
    """The test plan builder, with a chosen created_at (plan order is by created_at, ties by id)."""
    def builder(decision, state, plan_id, request_id):
        return Plan.model_validate({**build(decision, state, plan_id, request_id).model_dump(), "created_at": created_at})
    return builder


def test_list_plans_is_newest_first_with_ties_by_id(store):
    team = _care_team(store)
    same = NOW + timedelta(hours=1)
    ids = []
    for i in range(5):                                           # each plan started (committed) by start_plan itself
        res = gs.start_plan(store, P1, f"r{i}", _built_at(same if i < 3 else NOW + timedelta(hours=1 + i)), NOW)
        assert res.outcome == gs.StartOutcome.STARTED
        ids.append(res.plan.plan_id)
        if i < 4:
            _interrupt_and_follow_up(store, team, f"crit{i}")    # close it, so the next plan can start
    assert gs.load_cycle_state(store, P1).processed_request_ids == {f"r{i}": pid for i, pid in enumerate(ids)}
    assert [p.plan_id for p in gs.list_plans(store, P1)] == [ids[4], ids[3]] + sorted(ids[:3], reverse=True)
    assert gs.list_orphan_plans(store, P1) == []


# ------------------------------------------------------------------ guard: plan documents are write-once
#
# Static rules are DENY BY DEFAULT: storage.py may refer to gmp_plans only in the forms listed below; anything else
# (aliases, helpers, getattr, partial, dispatch tables, raw SQL, lambdas, keyword tricks) is a violation. The analysers
# never raise: unexpected structures are reported as violations, so a failure always explains itself.
# Limit: Python cannot be fully sandboxed (exec/importlib/string-built names); these checks stop honest mistakes and
# make deliberate bypasses conspicuous in review, they cannot make them impossible.

WRITE_METHODS = {"create", "set", "update", "delete"}
COLLECTIONS = {"PLANS", "CYCLE_STATES", "CHECKINS", "MEALS"}
PRIVATE_PLAN_NAMES = {"PLANS", "PLAN", "KINDS", "_Kind", "_dump"}
DYNAMIC_CALLS = {"exec", "eval", "compile", "__import__", "globals", "vars"}


def _parents(tree):
    parent = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            parent[c] = p
    return parent


def _scope(node, parent) -> str:
    """Dotted path of enclosing functions/classes/lambdas, e.g. 'start_plan', 'Repo.save', '<module>'."""
    names = []
    while node in parent:
        node = parent[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Lambda):
            names.append("<lambda>")
    return ".".join(reversed(names)) or "<module>"


def _collection_arg(call: ast.Call):
    """(node, problem): the collection argument of a Store write call, by position or keyword 'coll'."""
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return None, "uses *args/**kwargs, so its collection cannot be verified"
    if call.args:
        return call.args[0], None
    named = [k.value for k in call.keywords if k.arg == "coll"]
    return (named[0], None) if named else (None, "has no collection argument")


def _is_store(node) -> bool:
    return isinstance(node, ast.Name) and node.id == "store"


def _looks_like_collection(node) -> bool:
    return (isinstance(node, ast.Name) and (node.id in COLLECTIONS or "coll" in node.id.lower())) \
        or (isinstance(node, ast.Attribute) and node.attr == "collection") \
        or isinstance(node, (ast.Constant, ast.JoinedStr))


def plan_write_violations(source: str) -> list[str]:
    """Deny-by-default analysis of storage.py's source."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"cannot parse storage source: {e}"]
    try:
        return _plan_write_violations(tree)
    except Exception as e:                                    # never crash: report it
        return [f"guard could not analyse the source ({type(e).__name__}: {e}); treat as a violation"]


def _docstrings(tree) -> set[int]:
    """ids of docstring nodes (documentation only, never executed)."""
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant) \
                and isinstance(n.body[0].value.value, str):
            ids.add(id(n.body[0].value))
    return ids


def _plan_write_violations(tree) -> list[str]:
    parent, out, plan_creates, docs = _parents(tree), [], 0, _docstrings(tree)

    def where(n):
        return f"line {getattr(n, 'lineno', '?')} in {_scope(n, parent)}"

    def module_assign_target(n):
        """Name of the module-level variable an expression is (part of) the value of, if any."""
        while n in parent and not isinstance(parent[n], ast.Module):
            n = parent[n]
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                return n.targets[0].id if _scope(n, parent) == "<module>" else None
        return None

    for n in ast.walk(tree):
        p = parent.get(n)
        # --- every Store write must target a collection constant through the name `store`
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WRITE_METHODS:
            arg, problem = _collection_arg(n)
            is_write = n.func.attr != "update" or _is_store(n.func.value) or (arg is not None and _looks_like_collection(arg))
            if is_write:
                if problem:
                    out.append(f"{ast.unparse(n.func)}() {problem} ({where(n)})")
                elif not _is_store(n.func.value):
                    out.append(f"write through '{ast.unparse(n.func.value)}' instead of 'store' ({where(n)})")
                elif not (isinstance(arg, ast.Name) and arg.id in COLLECTIONS):
                    out.append(f"store.{n.func.attr}() must name a collection constant, got '{ast.unparse(arg)}' ({where(n)})")
                elif arg.id == "PLANS":
                    if n.func.attr == "create" and _scope(n, parent) == "start_plan":
                        plan_creates += 1
                    else:
                        out.append(f"store.{n.func.attr}(PLANS) outside start_plan's single create() ({where(n)})")
        # --- write methods of `store` may only be called, never passed around (partial, dicts, aliases)
        if isinstance(n, ast.Attribute) and n.attr in WRITE_METHODS and _is_store(n.value) \
                and not (isinstance(p, ast.Call) and p.func is n):
            out.append(f"store.{n.attr} used without calling it ({where(n)})")
        # --- no aliases of the store, no raw database access, no dynamic attribute/code tricks
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and _is_store(n.value):
            out.append(f"alias of 'store' ({where(n)})")
        if isinstance(n, ast.Attribute) and n.attr in {"_db", "_inner", "__dict__"}:
            out.append(f"access to '{n.attr}' ({where(n)})")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            if n.func.id in {"getattr", "setattr"} and n.args and (
                    _is_store(n.args[0]) or (len(n.args) > 1 and isinstance(n.args[1], ast.Constant)
                                             and n.args[1].value in WRITE_METHODS)):
                out.append(f"{n.func.id}() on the store or a write method ({where(n)})")
            if n.func.id in DYNAMIC_CALLS:
                out.append(f"dynamic code: {n.func.id}() ({where(n)})")
        if isinstance(n, (ast.Import, ast.ImportFrom)) and any(a.name.split(".")[0] in {"importlib", "functools", "operator"}
                                                               or (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0]
                                                                   in {"importlib", "functools", "operator"}) for a in n.names):
            out.append(f"import of importlib/functools/operator in storage.py ({where(n)})")
        # --- the collection name itself
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "gmp_plans" in n.value \
                and module_assign_target(n) != "PLANS" and id(n) not in docs:
            out.append(f"string mentioning gmp_plans outside the PLANS definition ({where(n)})")
        # --- PLANS / PLAN / KINDS may appear only in their allowed forms
        if isinstance(n, ast.Name) and n.id in {"PLANS", "PLAN", "KINDS"}:
            if isinstance(n.ctx, ast.Store):
                if _scope(n, parent) != "<module>":
                    out.append(f"{n.id} reassigned ({where(n)})")
                continue
            if any(isinstance(a, ast.FormattedValue) for a in [p, parent.get(p)]):
                continue                                         # only formats an error message
            ok = False
            if n.id == "PLANS":
                ok = (isinstance(p, ast.Call) and p.args[:1] == [n] and isinstance(p.func, ast.Attribute)
                      and _is_store(p.func.value) and p.func.attr in {"get", "query", "create"}) \
                    or (isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id == "_Kind"
                        and module_assign_target(n) == "PLAN")
            elif n.id == "PLAN":
                ok = (isinstance(p, ast.Call) and n in p.args and isinstance(p.func, ast.Name)
                      and p.func.id in {"_dump", "_load", "_owned"}) \
                    or (isinstance(p, ast.Tuple) and module_assign_target(n) == "KINDS")
            elif n.id == "KINDS":
                ok = isinstance(p, ast.For) and p.iter is n
            if not ok:
                out.append(f"{n.id} used in a form that is not allowed: '{ast.unparse(p)[:80]}' ({where(n)})")
    if plan_creates != 1:
        out.append(f"expected exactly one store.create(PLANS) in start_plan, found {plan_creates}")
    return out


# ------------------------------------------------------------------ guard: cycle-state records are create-only
#
# Same approach as the plan guard (deny by default, never raises). gmp_cycle_states is append-only: exactly one
# store.create(CYCLE_STATES, ...) in get_or_create_cycle_state and one in save_cycle_state; no set / update / delete
# anywhere; CYCLE_STATES / CYCLE only in their listed forms; no database driver and no SQL write statement in
# storage.py (writes around the Store API). Runtime counterpart: RecordingStore + the row reconciliation above.

CYCLE_STATE_CREATORS = ("get_or_create_cycle_state", "save_cycle_state")
CYCLE_STATE_NAMES = {"CYCLE_STATES", "CYCLE", "_state_id"}
RAW_DB_MODULES = {"sqlite3", "firebase_admin", "google", "apsw", "sqlalchemy", "psycopg", "psycopg2", "pymongo"}
_SQL_WRITE = re.compile(r"\b(insert\s+(or\s+\w+\s+)?into|replace\s+into|update\s+\w+\s+set|delete\s+from|"
                        r"drop\s+table|alter\s+table|truncate)\b", re.IGNORECASE)


def _raw_db_violations(n, where) -> list[str]:
    """Database drivers and SQL write statements: ways to write without the Store API."""
    out = []
    if isinstance(n, ast.Import):
        out += [f"import of database driver '{a.name}' ({where(n)})" for a in n.names
                if a.name.split(".")[0] in RAW_DB_MODULES]
    if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in RAW_DB_MODULES:
        out.append(f"import from database driver '{n.module}' ({where(n)})")
    if isinstance(n, ast.Constant) and isinstance(n.value, str) and _SQL_WRITE.search(n.value):
        out.append(f"SQL write statement in a string: {n.value[:60]!r} ({where(n)})")
    return out


def cycle_state_write_violations(source: str) -> list[str]:
    """Deny-by-default analysis of storage.py's source for gmp_cycle_states."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"cannot parse storage source: {e}"]
    try:
        return _cycle_state_write_violations(tree)
    except Exception as e:                                    # never crash: report it
        return [f"cycle-state guard could not analyse the source ({type(e).__name__}: {e}); treat as a violation"]


def _cycle_state_write_violations(tree) -> list[str]:
    parent, out, docs, creates = _parents(tree), [], _docstrings(tree), Counter()

    def where(n):
        return f"line {getattr(n, 'lineno', '?')} in {_scope(n, parent)}"

    def module_assign_target(n):
        while n in parent and not isinstance(parent[n], ast.Module):
            n = parent[n]
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                return n.targets[0].id if _scope(n, parent) == "<module>" else None
        return None

    for n in ast.walk(tree):
        p = parent.get(n)
        # --- a write call naming CYCLE_STATES: only store.create() in the two creator functions
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WRITE_METHODS:
            arg, _ = _collection_arg(n)
            if isinstance(arg, ast.Name) and arg.id == "CYCLE_STATES":
                scope = _scope(n, parent)
                if n.func.attr == "create" and _is_store(n.func.value) and scope in CYCLE_STATE_CREATORS:
                    creates[scope] += 1
                else:
                    out.append(f"{ast.unparse(n.func)}(CYCLE_STATES) is not an allowed cycle-state write ({where(n)})")
        # --- CYCLE_STATES / CYCLE only in their allowed forms
        if isinstance(n, ast.Name) and n.id in {"CYCLE_STATES", "CYCLE"}:
            if isinstance(n.ctx, ast.Store):
                if _scope(n, parent) != "<module>":
                    out.append(f"{n.id} reassigned ({where(n)})")
                continue
            if any(isinstance(a, ast.FormattedValue) for a in [p, parent.get(p)]):
                continue                                         # only formats an error message
            if n.id == "CYCLE_STATES":
                ok = (isinstance(p, ast.Call) and p.args[:1] == [n] and isinstance(p.func, ast.Attribute)
                      and _is_store(p.func.value) and p.func.attr in {"get", "query", "create"}) \
                    or (isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id == "_Kind"
                        and module_assign_target(n) == "CYCLE")
            else:
                ok = (isinstance(p, ast.Call) and n in p.args and isinstance(p.func, ast.Name)
                      and p.func.id in {"_dump", "_load", "_owned"}) \
                    or (isinstance(p, ast.Tuple) and module_assign_target(n) == "KINDS")
            if not ok:
                out.append(f"{n.id} used in a form that is not allowed: '{ast.unparse(p)[:80]}' ({where(n)})")
        # --- the collection name itself
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "gmp_cycle_states" in n.value \
                and module_assign_target(n) != "CYCLE_STATES" and id(n) not in docs:
            out.append(f"string mentioning gmp_cycle_states outside the CYCLE_STATES definition ({where(n)})")
        # --- writes around the Store API
        if id(n) not in docs:
            out += _raw_db_violations(n, where)
    for fn in CYCLE_STATE_CREATORS:
        if creates[fn] != 1:
            out.append(f"expected exactly one store.create(CYCLE_STATES) in {fn}, found {creates[fn]}")
    return out


def storage_write_violations(source: str) -> list[str]:
    """Both storage.py guards together (plan documents + cycle-state records)."""
    return plan_write_violations(source) + cycle_state_write_violations(source)


REFLECTION_CALLS = {"getattr", "hasattr", "setattr", "delattr"}


def _storage_module_names(tree) -> set[str]:
    """Local names bound to the storage module (any import form, plus later plain aliases like `s = storage`)."""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.endswith("gmp.storage") and a.asname:
                    names.add(a.asname)                           # import app.gmp.storage as s
        if isinstance(n, ast.ImportFrom):
            for a in n.names:
                if a.name == "storage":                            # from app.gmp import storage [as s] / from . import storage
                    names.add(a.asname or "storage")
    changed = True
    while changed:                                                 # follow aliases: s = storage; t = s
        changed = False
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and _refers_to_storage(n.value, names):
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id not in names:
                        names.add(t.id)
                        changed = True
    return names


def _refers_to_storage(node, names: set[str]) -> bool:
    """The storage module itself: a bound name, or a dotted path ending in .gmp.storage / .storage."""
    if isinstance(node, ast.Name):
        return node.id in names
    return isinstance(node, ast.Attribute) and node.attr == "storage"


def _names_storage_module(value: str) -> bool:
    """A string that names the storage module (importlib.import_module, sys.modules[...], __import__)."""
    return "gmp.storage" in value or "gmp/storage" in value or value in {"storage", ".storage", "..gmp.storage"}


def foreign_module_violations(source: str, filename: str) -> list[str]:
    """AST check for every other app module: no access to the plans collection or storage internals.

    Direct access (imports of private names, .PLANS-style attributes) and INDIRECT access through the storage module
    object (getattr/hasattr/setattr/delattr with a private or computed name, vars(), __dict__, inspect.getmembers,
    dynamic imports by module name) are violations. Public functions (start_plan, get_plan, ...) stay usable.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"{filename}: cannot parse ({e})"]
    out = []
    try:
        mod_names = _storage_module_names(tree)
        for n in ast.walk(tree):
            line = f"{filename}:{getattr(n, 'lineno', '?')}"
            if isinstance(n, ast.Call):
                fname = n.func.id if isinstance(n.func, ast.Name) else (
                    n.func.attr if isinstance(n.func, ast.Attribute) else None)
                if fname in REFLECTION_CALLS and n.args and _refers_to_storage(n.args[0], mod_names):
                    attr = n.args[1] if len(n.args) > 1 else None
                    if fname in {"setattr", "delattr"}:
                        out.append(f"{line}: {fname}() on the storage module (changing it from outside)")
                    elif not (isinstance(attr, ast.Constant) and isinstance(attr.value, str)):
                        out.append(f"{line}: {fname}() on the storage module with a computed attribute name")
                    elif attr.value in PRIVATE_PLAN_NAMES or attr.value.startswith("_"):
                        out.append(f"{line}: {fname}(storage, {attr.value!r}) reaches a storage internal")
                if fname in {"vars", "getmembers"} and n.args and _refers_to_storage(n.args[0], mod_names):
                    out.append(f"{line}: {fname}() on the storage module")
            if isinstance(n, ast.Attribute) and n.attr == "__dict__" and _refers_to_storage(n.value, mod_names):
                out.append(f"{line}: storage module __dict__ access")
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and _names_storage_module(n.value):
                out.append(f"{line}: string names the storage module ({n.value!r}); import it normally instead")
            if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] == "storage":
                bad = [a.name for a in n.names if a.name in PRIVATE_PLAN_NAMES or a.name == "*"]
                if bad:
                    out.append(f"{line}: imports {bad} from {'.' * n.level}{n.module or ''}")
            if isinstance(n, ast.Attribute) and n.attr in PRIVATE_PLAN_NAMES:
                out.append(f"{line}: accesses .{n.attr}")
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and "gmp_plans" in n.value:
                out.append(f"{line}: string mentions gmp_plans")
            if isinstance(n, ast.Attribute) and n.attr == "_db" and Path(filename).name != "store.py":
                out.append(f"{line}: raw database access (._db)")
    except Exception as e:
        out.append(f"{filename}: guard could not analyse ({type(e).__name__}: {e}); treat as a violation")
    return out


def foreign_cycle_state_violations(source: str, filename: str) -> list[str]:
    """AST check for every app module other than storage.py: no access to cycle-state storage, and - outside
    store.py, the Store implementation itself - no database driver and no SQL write statement."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"{filename}: cannot parse ({e})"]
    out, is_store_impl = [], Path(filename).name == "store.py"
    try:
        mod_names = _storage_module_names(tree)
        for n in ast.walk(tree):
            line = f"{filename}:{getattr(n, 'lineno', '?')}"
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and "gmp_cycle_states" in n.value:
                out.append(f"{line}: string mentions gmp_cycle_states")
            if isinstance(n, ast.Attribute) and n.attr in CYCLE_STATE_NAMES:
                out.append(f"{line}: accesses .{n.attr}")
            if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] == "storage":
                bad = [a.name for a in n.names if a.name in CYCLE_STATE_NAMES]
                if bad:
                    out.append(f"{line}: imports {bad} from {'.' * n.level}{n.module or ''}")
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in REFLECTION_CALLS \
                    and len(n.args) > 1 and _refers_to_storage(n.args[0], mod_names) \
                    and isinstance(n.args[1], ast.Constant) and n.args[1].value in CYCLE_STATE_NAMES:
                out.append(f"{line}: {n.func.id}(storage, {n.args[1].value!r}) reaches cycle-state storage")
            if not is_store_impl:
                out += _raw_db_violations(n, lambda _n: line)
    except Exception as e:
        out.append(f"{filename}: guard could not analyse ({type(e).__name__}: {e}); treat as a violation")
    return out


def _storage_write_inventory(source: str) -> list[tuple[str, str, str]]:
    """(function, method, collection) for every store.<write>() call; never raises."""
    tree, inv = ast.parse(source), []
    parent = _parents(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in WRITE_METHODS \
                and _is_store(n.func.value):
            arg, problem = _collection_arg(n)
            inv.append((_scope(n, parent), n.func.attr, problem or ast.unparse(arg)))
    return inv


def test_only_start_plan_writes_plan_documents():
    """No code may create/set/update/delete gmp_plans except start_plan's single create().

    Changing a stored plan needs an approved versioning mechanism first (lost updates otherwise). If this test fails,
    do not widen the allow-list without that design.
    """
    source = inspect.getsource(gs)
    assert plan_write_violations(source) == []
    inv = _storage_write_inventory(source)
    assert all(c in COLLECTIONS for _, _, c in inv), inv
    assert [w for w in inv if w[2] == "PLANS"] == [("start_plan", "create", "PLANS")]

    app_dir = Path(gs.__file__).resolve().parents[1]           # nothing else in the app touches the collection
    others = [p for p in app_dir.rglob("*.py") if p.resolve() != Path(gs.__file__).resolve()]
    assert others, "expected other app modules to scan"
    problems = [v for p in others for v in foreign_module_violations(p.read_text(encoding="utf-8"), str(p))]
    assert problems == []
    assert [p for p in others if "gmp_plans" in p.read_text(encoding="utf-8")
            or ".PLANS" in p.read_text(encoding="utf-8")] == []     # the original text check, kept


# The 15 bypass attempts from the review, each injected into a copy of the real storage.py source.
STORAGE_BYPASSES = {
    "B01 alias of store": "def set_plan_status(store, plan):\n    s = store\n    s.set(PLANS, plan.plan_id, {})\n",
    "B02 helper with another receiver": "def _w(db, coll, i, d):\n    db.set(coll, i, d)\n"
                                        "def cancel_plan(store, plan):\n    _w(store, PLANS, plan.plan_id, {})\n",
    "B03 helper whose receiver is store": "def _w(store, coll, i, d):\n    store.set(coll, i, d)\n",
    "B04 getattr on the store": "def f(store, p):\n    getattr(store, 'set')(PLANS, p.plan_id, {})\n",
    "B05 keyword arguments": "def f(store, p):\n    store.set(coll=PLANS, doc_id=p.plan_id, data={})\n",
    "B06 update instead of set": "def f(store, p):\n    store.update(PLANS, p.plan_id, {})\n",
    "B07 collection alias": "def f(store, p):\n    c = PLANS\n    store.set(c, p.plan_id, {})\n",
    "B08 string literal": "def f(store, p):\n    store.set('gmp_plans', p.plan_id, {})\n",
    "B09 PLAN.collection": "def f(store, p):\n    store.set(PLAN.collection, p.plan_id, {})\n",
    "B10 raw SQL through _db": "def f(store, p):\n    store._db.execute('UPDATE docs SET data=? WHERE coll=? AND id=?', ('{}', PLANS, p.plan_id))\n",
    "B11 module-level lambda": "wipe = lambda store, pid: store.delete(PLANS, pid)\n",
    "B12 extra set() inside start_plan": None,
    "B13 method of a class": "class Repo:\n    def save(self, store, p):\n        store.set(PLANS, p.plan_id, {})\n",
    "B14 dict dispatch": "def f(store, p):\n    {'w': store.set}['w'](PLANS, p.plan_id, {})\n",
    "B15 functools.partial": "import functools\ndef f(store, p):\n    functools.partial(store.set, PLANS)(p.plan_id, {})\n",
}
_START_PLAN_COMMIT = "        try:\n            return StartResult(StartOutcome.STARTED"


def _inject(code):
    source = inspect.getsource(gs)
    if code is None:                                            # B12: a second plan write inside start_plan
        assert _START_PLAN_COMMIT in source, "test anchor not found in storage.py"
        return source.replace(_START_PLAN_COMMIT, "        store.set(PLANS, plan.plan_id, {})\n" + _START_PLAN_COMMIT)
    return source + "\n\n" + code


@pytest.mark.parametrize("name", sorted(STORAGE_BYPASSES))
def test_guard_catches_bypass_attempt(name):
    violations = plan_write_violations(_inject(STORAGE_BYPASSES[name]))
    assert violations, f"{name} was not detected"
    assert not any("could not analyse" in v for v in violations), violations   # detected by a rule, not by a crash


@pytest.mark.parametrize("snippet", [
    "store.set(*args)",
    "store.set(**kwargs)",
    "store.update()",
    "def f(store):\n    exec('store.set(PLANS, 1, {})')",
    "def f(store):\n    store.set(PLANS[0], 'x', {})",
])
def test_guard_reports_unverifiable_writes_clearly(snippet):
    violations = plan_write_violations(inspect.getsource(gs) + "\n\n" + snippet + "\n")
    assert violations and all(isinstance(v, str) for v in violations)


def test_guard_reports_unparseable_source_instead_of_crashing():
    assert plan_write_violations("def broken(:\n")[0].startswith("cannot parse")
    assert foreign_module_violations("def broken(:\n", "x.py")[0].startswith("x.py: cannot parse")


FOREIGN_BYPASSES = {
    "import PLANS from storage": "from app.gmp.storage import PLANS\nstore.set(PLANS, i, d)\n",
    "storage.PLAN.collection": "from app.gmp import storage\nstore.set(storage.PLAN.collection, i, d)\n",
    "gs.PLANS attribute": "from app.gmp import storage as gs\nstore.set(gs.PLANS, i, d)\n",
    "literal gmp_plans": "store.set('gmp_plans', i, d)\n",
    "relative import of _dump": "from .storage import _dump\n",
    "star import": "from ..gmp.storage import *\n",
    "raw _db outside store.py": "store._db.execute('DELETE FROM docs')\n",
}


@pytest.mark.parametrize("name", sorted(FOREIGN_BYPASSES))
def test_foreign_module_guard_catches(name):
    assert foreign_module_violations(FOREIGN_BYPASSES[name], "app/routers/example.py"), f"{name} was not detected"


def test_foreign_module_guard_allows_the_public_api():
    clean = ("from app.gmp import storage\nfrom app.gmp.storage import start_plan, get_plan\n"
             "storage.start_plan(store, pid, rid, build, now)\nget_plan(store, pid, plan_id)\n")
    assert foreign_module_violations(clean, "app/routers/example.py") == []


# Indirect access to storage internals through the module object, from another app module.
INDIRECT_STORAGE_ACCESS = {
    "I01 getattr after from-import": "from app.gmp import storage\n"
                                     "collection = getattr(storage, 'PLANS')\nstore.set(collection, plan_id, data)\n",
    "I02 getattr after import-as": "import app.gmp.storage as storage\n"
                                   "collection = getattr(storage, 'PLANS')\nstore.set(collection, plan_id, data)\n",
    "I03 getattr with another alias": "import app.gmp.storage as gs\ncollection = getattr(gs, 'PLANS')\n",
    "I04 getattr on the dotted path": "import app.gmp.storage\ncollection = getattr(app.gmp.storage, 'PLANS')\n",
    "I05 relative from-import": "from . import storage as st\nkinds = getattr(st, 'KINDS')\n",
    "I06 module re-aliased first": "from app.gmp import storage\ns = storage\nt = s\ncollection = getattr(t, 'PLANS')\n",
    "I07 computed attribute name": "from app.gmp import storage\ncollection = getattr(storage, 'PL' + 'ANS')\n",
    "I08 private helper by name": "from app.gmp import storage\ndump = getattr(storage, '_dump')\n",
    "I09 hasattr probing": "from app.gmp import storage\nok = hasattr(storage, 'PLAN')\n",
    "I10 setattr on the module": "from app.gmp import storage\nsetattr(storage, 'PLANS', 'other')\n",
    "I11 vars() of the module": "from app.gmp import storage\ncollection = vars(storage)['PLANS']\n",
    "I12 module __dict__": "from app.gmp import storage\ncollection = storage.__dict__['PLANS']\n",
    "I13 inspect.getmembers": "import inspect\nfrom app.gmp import storage\nm = dict(inspect.getmembers(storage))\n",
    "I14 importlib.import_module": "import importlib\nm = importlib.import_module('app.gmp.storage')\nc = getattr(m, 'PLANS')\n",
    "I15 sys.modules lookup": "import sys\nm = sys.modules['app.gmp.storage']\n",
    "I16 __import__ by name": "m = __import__('app.gmp.storage', fromlist=['x'])\n",
    "I17 setattr replacing a public function": "from app.gmp import storage\nsetattr(storage, 'start_plan', evil)\n",
    "I18 delattr on the module": "import app.gmp.storage as gs\ndelattr(gs, 'get_plan')\n",
}

LEGITIMATE_STORAGE_USE = {
    "from-import, public call": "from app.gmp import storage\nstorage.start_plan(store, pid, rid, build, now)\n",
    "import-as, public call": "import app.gmp.storage as storage\nplan = storage.get_plan(store, pid, plan_id)\n",
    "names imported directly": "from app.gmp.storage import start_plan, get_plan, StartOutcome\nget_plan(store, pid, plan_id)\n",
    "getattr of a public name": "from app.gmp import storage\nfn = getattr(storage, 'start_plan')\n",
    "getattr on unrelated objects": "def total(items, k):\n    return sum(getattr(i.nutrients, k) for i in items)\n",
    "vars() of an unrelated object": "def fields(model):\n    return vars(model)\n",
    "a different module named store": "from app.store import get_store\nfrom app import store as st\nst.get_store()\n",
}


@pytest.mark.parametrize("name", sorted(INDIRECT_STORAGE_ACCESS))
def test_foreign_module_guard_catches_indirect_access(name):
    violations = foreign_module_violations(INDIRECT_STORAGE_ACCESS[name], "app/routers/example.py")
    assert violations, f"{name} was not detected"
    assert not any("could not analyse" in v for v in violations), violations   # detected by a rule, not by a crash


@pytest.mark.parametrize("name", sorted(LEGITIMATE_STORAGE_USE))
def test_foreign_module_guard_allows_legitimate_use(name):
    assert foreign_module_violations(LEGITIMATE_STORAGE_USE[name], "app/routers/example.py") == []


def test_tripwire_flags_unauthorized_plan_writes_at_runtime(tmp_path):
    rec = RecordingStore(SqliteStore(str(tmp_path / "trip.db")))
    plan = gs.start_plan(rec, P1, "req1", build, NOW).plan
    assert rec.violations == []                                 # the approved path
    pid, doc = plan.plan_id, {"patient_id": P1}
    alias = rec
    alias.set(gs.PLANS, pid, doc)                               # alias
    getattr(rec, "update")(gs.PLANS, pid, doc)                  # getattr
    functools.partial(rec.update, gs.PLANS)(pid, doc)           # partial
    {"w": rec.set}["w"](gs.PLANS, pid, doc)                     # dispatch table
    rec.create(gs.PLANS, "plan_other", doc)                     # create, but not from start_plan
    rec.delete(gs.PLANS, "plan_other")                          # delete
    assert [v.split(" from ")[0] for v in rec.violations] == [
        f"set({gs.PLANS}, {pid})", f"update({gs.PLANS}, {pid})", f"update({gs.PLANS}, {pid})",
        f"set({gs.PLANS}, {pid})", f"create({gs.PLANS}, plan_other)", f"delete({gs.PLANS}, plan_other)"]
    assert all(" from test_tripwire_flags_unauthorized_plan_writes_at_runtime() " in v for v in rec.violations)
    with pytest.raises(AttributeError):
        rec._db                                                 # raw database access is not exposed
    with rec.direct_plan_writes():
        rec.set(gs.PLANS, pid, doc)                             # explicitly marked test fixture writes are allowed
    assert len(rec.violations) == 6
    rec.violations.clear()


def test_storage_has_no_plan_update_function():
    assert not [n for n in dir(gs) if not n.startswith("_") and "plan" in n.lower()
                and any(w in n.lower() for w in ("replace", "update", "save", "set", "put", "patch", "delete"))]


# ------------------------------------------------------------------ guard: cycle-state records are create-only
def test_only_the_cycle_state_functions_write_cycle_states():
    """gmp_cycle_states is append-only: one create() in get_or_create_cycle_state, one in save_cycle_state, nothing
    else anywhere in the app (no set / update / delete, no other module, no driver or SQL around the Store API)."""
    source = inspect.getsource(gs)
    assert cycle_state_write_violations(source) == []
    assert [w for w in _storage_write_inventory(source) if w[2] == "CYCLE_STATES"] == [
        ("get_or_create_cycle_state", "create", "CYCLE_STATES"), ("save_cycle_state", "create", "CYCLE_STATES")]
    app_dir = Path(gs.__file__).resolve().parents[1]
    others = [p for p in app_dir.rglob("*.py") if p.resolve() != Path(gs.__file__).resolve()]
    assert any(p.name == "evaluation.py" for p in others) and any(p.name == "cycle.py" for p in others)
    problems = [v for p in others for v in foreign_cycle_state_violations(p.read_text(encoding="utf-8"), str(p))]
    assert problems == []


_SAVE_CYCLE_CREATE = "        store.create(CYCLE_STATES, _state_id(successor.patient_id, successor.revision), payload)\n"

# Cycle-state variants of the plan bypasses (B01-B15), plus writes around the Store API. Each is injected into a copy
# of the real storage.py source; code=None entries are injected at an anchor (see _inject_cycle).
CYCLE_STATE_BYPASSES = {
    "C01 alias of store": "def f(store, s):\n    t = store\n    t.set(CYCLE_STATES, 'x', {})\n",
    "C02 helper with another receiver": "def _w(db, coll, i, d):\n    db.set(coll, i, d)\n"
                                        "def f(store, s):\n    _w(store, CYCLE_STATES, 'x', {})\n",
    "C03 getattr on the store": "def f(store, s):\n    getattr(store, 'create')(CYCLE_STATES, 'x', {})\n",
    "C04 keyword arguments, other function": "def f(store, s):\n    store.create(coll=CYCLE_STATES, doc_id='x', data={})\n",
    "C05 create from another function": "def rollback_state(store, s):\n    store.create(CYCLE_STATES, 'x', {})\n",
    "C06 set": "def f(store, s):\n    store.set(CYCLE_STATES, 'x', {})\n",
    "C07 update": "def f(store, s):\n    store.update(CYCLE_STATES, 'x', {'revision': 0})\n",
    "C08 delete": "def f(store, s):\n    store.delete(CYCLE_STATES, 'x')\n",
    "C09 collection alias": "def f(store, s):\n    c = CYCLE_STATES\n    store.create(c, 'x', {})\n",
    "C10 string literal": "def f(store, s):\n    store.set('gmp_cycle_states', 'x', {})\n",
    "C11 CYCLE.collection": "def f(store, s):\n    store.set(CYCLE.collection, 'x', {})\n",
    "C12 raw SQL through _db": "def f(store, s):\n    store._db.execute('UPDATE docs SET data=? WHERE coll=?', ('{}', 'x'))\n",
    "C13 raw SQL through a new sqlite3 connection": "import sqlite3\ndef f(path):\n"
                                                    "    sqlite3.connect(path).execute('DELETE FROM docs')\n",
    "C14 driver imported under another name": "from sqlite3 import connect as c\n",
    "C15 module-level lambda": "wipe = lambda store, i: store.delete(CYCLE_STATES, i)\n",
    "C16 method of a class": "class Repo:\n    def save(self, store, s):\n        store.set(CYCLE_STATES, 'x', {})\n",
    "C17 dict dispatch": "def f(store, s):\n    {'w': store.create}['w'](CYCLE_STATES, 'x', {})\n",
    "C18 functools.partial": "import functools\ndef f(store, s):\n    functools.partial(store.create, CYCLE_STATES)('x', {})\n",
    "C19 second create inside save_cycle_state": None,
    "C20 set inside save_cycle_state": None,
    "C21 create inside start_plan": None,
}


def _inject_cycle(name, code):
    source = inspect.getsource(gs)
    if code is not None:
        return source + "\n\n" + code
    if name.startswith("C21"):
        assert _START_PLAN_COMMIT in source, "test anchor not found in storage.py"
        return source.replace(_START_PLAN_COMMIT, "        store.create(CYCLE_STATES, 'x', {})\n" + _START_PLAN_COMMIT)
    assert _SAVE_CYCLE_CREATE in source, "test anchor not found in storage.py"
    extra = _SAVE_CYCLE_CREATE if name.startswith("C19") else \
        "        store.set(CYCLE_STATES, _state_id(new.patient_id, new.revision), _dump(CYCLE, new))\n"
    return source.replace(_SAVE_CYCLE_CREATE, _SAVE_CYCLE_CREATE + extra)


@pytest.mark.parametrize("name", sorted(CYCLE_STATE_BYPASSES))
def test_cycle_state_guard_catches_bypass_attempt(name):
    source = _inject_cycle(name, CYCLE_STATE_BYPASSES[name])
    violations = cycle_state_write_violations(source)
    assert violations, f"{name} was not detected by the cycle-state guard"      # on its own, not via the plan guard
    assert not any("could not analyse" in v for v in violations), violations   # detected by a rule, not by a crash
    assert storage_write_violations(source)


def test_cycle_state_guard_reports_unparseable_source_instead_of_crashing():
    assert cycle_state_write_violations("def broken(:\n")[0].startswith("cannot parse")
    assert foreign_cycle_state_violations("def broken(:\n", "x.py")[0].startswith("x.py: cannot parse")


FOREIGN_CYCLE_STATE_BYPASSES = {
    "import CYCLE_STATES from storage": "from app.gmp.storage import CYCLE_STATES\nstore.create(CYCLE_STATES, i, d)\n",
    "relative import of _state_id": "from .storage import _state_id\n",
    "gs.CYCLE_STATES attribute": "from app.gmp import storage as gs\nstore.set(gs.CYCLE_STATES, i, d)\n",
    "storage.CYCLE.collection": "from app.gmp import storage\nstore.set(storage.CYCLE.collection, i, d)\n",
    "getattr of CYCLE_STATES": "from app.gmp import storage\nc = getattr(storage, 'CYCLE_STATES')\n",
    "literal gmp_cycle_states": "store.update('gmp_cycle_states', i, d)\n",
    "sqlite3 in a GMP module": "import sqlite3\nsqlite3.connect('dms.db').execute(q)\n",
    "firestore client in a GMP module": "from google.cloud import firestore\nfirestore.Client().collection(c)\n",
    "raw SQL string": "q = 'INSERT OR REPLACE INTO docs VALUES (?,?,?)'\n",
    "raw SQL delete": "run('delete from docs where coll = ?')\n",
}


@pytest.mark.parametrize("name", sorted(FOREIGN_CYCLE_STATE_BYPASSES))
def test_foreign_cycle_state_guard_catches(name):
    violations = foreign_cycle_state_violations(FOREIGN_CYCLE_STATE_BYPASSES[name], "app/gmp/example.py")
    assert violations, f"{name} was not detected"
    assert not any("could not analyse" in v for v in violations), violations


@pytest.mark.parametrize("name", sorted(LEGITIMATE_STORAGE_USE))
def test_foreign_cycle_state_guard_allows_legitimate_use(name):
    assert foreign_cycle_state_violations(LEGITIMATE_STORAGE_USE[name], "app/routers/example.py") == []
    assert foreign_cycle_state_violations("from app.gmp.storage import load_cycle_state, save_cycle_state\n"
                                          "state = load_cycle_state(store, pid)\n", "app/gmp/example.py") == []


def test_store_implementation_itself_may_use_its_driver():
    assert foreign_cycle_state_violations("import sqlite3\nq = 'DELETE FROM docs WHERE coll=?'\n", "app/store.py") == []


def test_tripwire_flags_unauthorized_cycle_state_writes_at_runtime(tmp_path):
    inner = SqliteStore(str(tmp_path / "cycle_trip.db"))
    rec = RecordingStore(inner)
    try:
        gs.start_plan(rec, P1, "req1", build, NOW)                      # creates revisions 0 and 1 - allowed
        assert rec.violations == [] and sorted(rec.cycle_state_docs) == [f"{P1}_00000000", f"{P1}_00000001"]
        doc = {"patient_id": P1}
        rec.create(gs.CYCLE_STATES, f"{P1}_00000099", doc)               # create, but not from an allowed function
        rec.set(gs.CYCLE_STATES, f"{P1}_00000001", doc)                  # overwrite a revision
        rec.update(gs.CYCLE_STATES, f"{P1}_00000001", doc)               # modify a revision
        alias = rec
        alias.delete(gs.CYCLE_STATES, f"{P1}_00000000")                  # delete through an alias
        getattr(rec, "set")(gs.CYCLE_STATES, f"{P1}_00000000", doc)      # getattr
        functools.partial(rec.update, gs.CYCLE_STATES)(f"{P1}_00000001", doc)   # partial
        with rec.direct_plan_writes():                                   # the PLAN fixture exemption does not apply
            rec.set(gs.CYCLE_STATES, f"{P1}_00000001", doc)
        assert [v.split(" from ")[0] for v in rec.violations] == [
            f"create({gs.CYCLE_STATES}, {P1}_00000099)", f"set({gs.CYCLE_STATES}, {P1}_00000001)",
            f"update({gs.CYCLE_STATES}, {P1}_00000001)", f"delete({gs.CYCLE_STATES}, {P1}_00000000)",
            f"set({gs.CYCLE_STATES}, {P1}_00000000)", f"update({gs.CYCLE_STATES}, {P1}_00000001)",
            f"set({gs.CYCLE_STATES}, {P1}_00000001)"]
        assert f"{P1}_00000099" not in rec.cycle_state_docs              # an unauthorized create is never "authorized"
    finally:
        inner._db.close()


def _raw_insert(db, doc_id, data):
    db.execute("INSERT INTO docs VALUES (?,?,?)", (gs.CYCLE_STATES, doc_id, json.dumps({**data, "id": doc_id})))
    db.commit()


# Writes that go AROUND RecordingStore / the Store API. Each must be found by the row reconciliation.
def _bypass_raw_insert(inner, path, state):
    _raw_insert(inner._db, f"{P1}_00000002", state.model_dump(mode="json") | {"revision": 2})


def _bypass_raw_update(inner, path, state):
    forged = state.model_dump(mode="json") | {"active_plan_id": None, "status": "ready_for_initial_plan"}
    inner._db.execute("UPDATE docs SET data=? WHERE coll=? AND id=?",
                      (json.dumps({**forged, "id": f"{P1}_00000001"}), gs.CYCLE_STATES, f"{P1}_00000001"))
    inner._db.commit()


def _bypass_raw_delete(inner, path, state):
    inner._db.execute("DELETE FROM docs WHERE coll=? AND id=?", (gs.CYCLE_STATES, f"{P1}_00000001"))
    inner._db.commit()


def _bypass_insert_or_replace(inner, path, state):
    inner._db.execute("INSERT OR REPLACE INTO docs VALUES (?,?,?)",
                      (gs.CYCLE_STATES, f"{P1}_00000001", json.dumps({"patient_id": P1, "id": f"{P1}_00000001"})))
    inner._db.commit()


def _bypass_second_connection(inner, path, state):
    other = sqlite3.connect(path)
    try:
        _raw_insert(other, f"{P1}_00000002", state.model_dump(mode="json") | {"revision": 2})
    finally:
        other.close()


def _bypass_inner_store_api(inner, path, state):
    """The Store API itself, but not through the recorded, authorized functions."""
    inner.set(gs.CYCLE_STATES, f"{P1}_00000001", state.model_dump(mode="json") | {"data_collection_focus": True})


STORE_API_BYPASSES = {
    "raw INSERT on the store's connection": _bypass_raw_insert,
    "raw UPDATE of an existing revision": _bypass_raw_update,
    "raw DELETE of a revision": _bypass_raw_delete,
    "INSERT OR REPLACE over a revision": _bypass_insert_or_replace,
    "INSERT through a second sqlite3 connection": _bypass_second_connection,
    "Store.set on the unwrapped store": _bypass_inner_store_api,
}


@pytest.mark.parametrize("name", sorted(STORE_API_BYPASSES))
def test_cycle_state_writes_that_bypass_the_store_api_are_detected(tmp_path, name):
    path = str(tmp_path / "bypass.db")
    inner = SqliteStore(path)
    rec = RecordingStore(inner)
    try:
        state = gs.start_plan(rec, P1, "req1", build, NOW).state
        assert_cycle_states_match_authorized_writes(inner._db, rec)      # the legitimate path reconciles cleanly
        STORE_API_BYPASSES[name](inner, path, state)
        with pytest.raises(AssertionError, match="written around the Store API"):
            assert_cycle_states_match_authorized_writes(inner._db, rec)
        assert rec.violations == []                                      # invisible to the API-level tripwire ...
    finally:                                                             # ... which is why the reconciliation exists
        inner._db.close()


def test_legitimate_cycle_state_flows_reconcile_cleanly(tmp_path):
    """Every existing persisted cycle-state path: genesis, plan start, duplicate and active-plan requests, and the
    refused evaluation (H4 option (a)) - all authorized, nothing written around the Store API."""
    from app.gmp import evaluation as ge
    inner = SqliteStore(str(tmp_path / "flows.db"))
    rec = RecordingStore(inner)
    try:
        gs.get_or_create_cycle_state(rec, P2, NOW)
        first = gs.start_plan(rec, P1, "req1", build, NOW)
        assert gs.start_plan(rec, P1, "req1", never_build, NOW).outcome == gs.StartOutcome.DUPLICATE_REQUEST
        assert gs.start_plan(rec, P1, "req2", never_build, NOW).outcome == gs.StartOutcome.ACTIVE_PLAN_EXISTS
        with pytest.raises(ge.OutcomeCalculationUnavailable):
            ge.evaluate_plan(rec, P1, first.plan.plan_id, ge.evaluable_from(first.plan) + timedelta(minutes=1))
        assert rec.violations == []
        assert sorted(rec.cycle_state_docs) == [f"{P1}_00000000", f"{P1}_00000001", f"{P2}_00000000"]
        assert_cycle_states_match_authorized_writes(inner._db, rec)
    finally:
        inner._db.close()


# ------------------------------------------------------------------ meals: paging and time order
def test_meal_paging_is_newest_first_by_instant(store):
    base = datetime(2026, 11, 16, 6, 0, tzinfo=timezone.utc)
    plus3 = timezone(timedelta(hours=3))
    times = {"a": base, "b": (base + timedelta(hours=1)).astimezone(plus3),    # mixed offsets
             "c": base + timedelta(hours=2), "d": (base + timedelta(hours=2)).astimezone(plus3),   # same instant
             "e": base + timedelta(hours=3)}
    for mid, t in times.items():
        gs.save_meal(store, meal(meal_id=mid, eaten_at=t))
    page1 = gs.page_meals(store, P1, limit=2)
    assert [m.meal_id for m in page1.items][0] == "e"
    assert {m.meal_id for m in page1.items[1:]} == {"c", "d"}  # both meals of the boundary instant stay together
    page2 = gs.page_meals(store, P1, limit=2, before=page1.next_before)
    assert [m.meal_id for m in page2.items] == ["b", "a"] and page2.next_before is not None
    assert gs.page_meals(store, P1, limit=2, before=page2.next_before).items == []
    window = gs.page_meals(store, P1, since=base + timedelta(hours=1), until=base + timedelta(hours=2))
    assert {m.meal_id for m in window.items} == {"b", "c", "d"}


def test_meal_ids_are_unique_and_delete_works(store):
    gs.save_meal(store, meal())
    with pytest.raises(AlreadyExists):
        gs.save_meal(store, meal())
    gs.delete_meal(store, P1, "m1")
    with pytest.raises(NotFound):
        gs.get_meal(store, P1, "m1")


# ------------------------------------------------------------------ Step 5a migration (test-only principals)
import sys as _sys                                                               # noqa: E402

from gmp_trust_helpers import AuthorizedTransitions                              # noqa: E402


@pytest.fixture(autouse=True)
def _authorized_t8_t9(monkeypatch):
    """Step 5a: storage requires an authorization for T8 / T9. Genuine T8 / T9 built in this file go through the
    authorized entry points with TEST principals and carry their authorization to save_cycle_state. Unauthorized or
    forged T8 / T9 (pure app.gmp.contracts.cycle calls, model_copy forgeries) carry none."""
    return AuthorizedTransitions().install(monkeypatch, _sys.modules[__name__])
