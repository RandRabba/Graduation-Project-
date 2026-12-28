"""GMP meal plans against a REAL Firestore emulator (not SQLite, not a fake).

Opt-in: runs only when FIRESTORE_EMULATOR_HOST points at a LOCAL emulator (127.0.0.1 / localhost) and the project
is a "demo-" project (never a real one). Every test starts from an empty emulator database. SYNTHETIC data only.

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 PYTHONPATH=<ML repo> python -m pytest tests/test_gmp_meal_plans_firestore.py

1. Every test of tests/test_gmp_meal_plans.py is collected again here with the app's real FirestoreStore (the same
   class production uses; only its client points at the emulator).
2. Firestore-specific scenarios: failures at every storage stage, true multi-threaded concurrency, restarts (a new
   client on the same database), Firestore unavailable, document sizes, 7/14/30/90-day retrieval.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.request
from datetime import timedelta

import pytest

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
PROJECT = os.environ.get("GMP_FIRESTORE_TEST_PROJECT", "demo-gmp")
pytestmark = pytest.mark.skipif(not HOST, reason="set FIRESTORE_EMULATOR_HOST to a local Firestore emulator")
if HOST and (HOST.split(":")[0] not in ("127.0.0.1", "localhost") or not PROJECT.startswith("demo-")):
    raise RuntimeError("Firestore integration tests run only against a LOCAL emulator and a demo- project")

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")
pytest.importorskip("google.cloud.firestore", reason="google-cloud-firestore is not installed")

from test_gmp_meal_plans import *  # noqa: E402,F401,F403  (re-collect every meal-plan test on Firestore)
from test_gmp_meal_plans import (A, B, H, body, event, ep, make_plan, run_endpoint, state,  # noqa: E402
                                 tick)

from app.store import FirestoreStore, StoreError, get_store  # noqa: E402


def _client(host=None):
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore
    old = os.environ.get("FIRESTORE_EMULATOR_HOST")
    os.environ["FIRESTORE_EMULATOR_HOST"] = host or HOST
    try:
        return firestore.Client(project=PROJECT, credentials=AnonymousCredentials())
    finally:
        os.environ["FIRESTORE_EMULATOR_HOST"] = old


def emulator_store(host=None) -> FirestoreStore:
    """The app's own FirestoreStore class with a client on the emulator (its __init__ needs real credentials)."""
    s = FirestoreStore.__new__(FirestoreStore)
    s._db = _client(host)
    return s


def _clear():
    url = f"http://{HOST}/emulator/v1/projects/{PROJECT}/databases/(default)/documents"
    urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=10).read()


@pytest.fixture
def store():
    """Overrides tests/conftest.py's SqliteStore fixture for every test collected in this module."""
    _clear()
    # The shared store already carries GMP's default timeout, so the GMP routes' view (plan_store.for_gmp) is this
    # very object and the failure injections of the re-collected tests reach it. GMP_TIMEOUT_ENV is not set here.
    s = emulator_store().with_operation_timeout(plan_store.DEFAULT_GMP_TIMEOUT_SECONDS)  # noqa: F405
    app.dependency_overrides[get_store] = lambda: s  # noqa: F405
    yield s
    app.dependency_overrides.clear()  # noqa: F405


def test_this_module_really_uses_the_firestore_emulator(env):
    assert isinstance(env["store"], FirestoreStore)
    make_plan(env)
    raw = env["store"]._db.collection(plan_store.STATES).get()  # noqa: F405
    assert len(raw) == 1                                    # the commit point exists as a Firestore document


# ----------------------------------------------------------------------------------------- A / D: creation
@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_full_plan_round_trip_and_document_sizes(env, duration):
    plan = make_plan(env, duration=duration)
    loaded = plan_store.load_plan(env["store"], plan["plan_id"], A)  # noqa: F405
    assert [d.date for d in loaded.days] == sorted(d.date for d in loaded.days) and len(loaded.days) == duration
    assert json.loads(loaded.model_dump_json()) == plan          # every day, slot, item, total, metadata intact
    assert loaded.validation.passed
    sizes = [len(json.dumps(d.to_dict()).encode()) for c in (plan_store.HEADERS, plan_store.DAYS)  # noqa: F405
             for d in env["store"]._db.collection(c).get()]
    assert len(sizes) == duration + 1 and max(sizes) < 1_048_576 // 4   # far below Firestore's 1 MiB limit


def test_staged_plan_is_invisible_until_the_state_commit(env, monkeypatch):
    real = env["store"].create

    def no_commit(coll, doc_id, data):
        if coll == plan_store.STATES:  # noqa: F405
            raise CreateNotApplied("test: commit refused")  # noqa: F405
        return real(coll, doc_id, data)
    monkeypatch.setattr(env["store"], "create", no_commit)
    assert env["client"].post("/gmp/meal-plans", json=body(), headers=H(A)).status_code == 503
    staged = env["store"]._db.collection(plan_store.HEADERS).get()  # noqa: F405
    assert len(staged) == 1                                     # documents exist in Firestore ...
    plan_id = staged[0].id
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 404
    assert env["client"].get(f"/gmp/meal-plans/{plan_id}", headers=H(A)).status_code == 404   # ... but invisible


# -------------------------------------------------------------------------- C: failures at every stage
@pytest.mark.parametrize("failing", ["gmp_mealplan_snapshots", "gmp_mealplan_days", "gmp_mealplan_headers",
                                     "gmp_mealplan_states"])
def test_a_failure_at_any_storage_stage_keeps_the_old_plan_and_a_retry_recovers(env, monkeypatch, failing):
    p1 = make_plan(env)
    real = env["store"].create
    hits = {"n": 0}

    def flaky(coll, doc_id, data):
        if coll == failing and hits["n"] == 0:
            hits["n"] += 1
            raise CreateNotApplied(f"test: {failing} write failed")  # noqa: F405
        return real(coll, doc_id, data)
    monkeypatch.setattr(env["store"], "create", flaky)
    res = env["client"].post("/gmp/meal-plans", json=body("req-000002"), headers=H(A))
    assert res.status_code == 503 and hits["n"] == 1
    assert state(env).active_plan_id == p1["plan_id"] and len(state(env).versions) == 1
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).json()["plan"]["plan_id"] == p1["plan_id"]
    tick(env)
    retry = env["client"].post("/gmp/meal-plans", json=body("req-000002"), headers=H(A))
    assert retry.status_code == 201
    st = state(env)
    assert [v.status for v in st.versions] == ["superseded", "active"] and st.active_plan_id != p1["plan_id"]


# ----------------------------------------------------------------------------- B: real concurrency
def _race(n, fn):
    barrier, out = threading.Barrier(n), [None] * n

    def run(i):
        barrier.wait()
        try:
            out[i] = fn(i)
        except Exception as exc:          # recorded, then asserted on
            out[i] = exc
    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


def test_threads_racing_for_the_same_revision_exactly_one_wins(env):
    make_plan(env)
    base = state(env)
    succeeded = _race(8, lambda i: plan_store.commit_state(  # noqa: F405
        emulator_store(), base, base.model_copy(update={"revision": base.revision + 1})))
    wins = [x for x in succeeded if not isinstance(x, Exception)]
    assert len(wins) == 1 and all(isinstance(x, plan_store.StateConflict) for x in succeeded if x not in wins)  # noqa


def test_concurrent_plan_requests_never_produce_two_active_plans(env):
    make_plan(env)

    def request(i):
        return orchestrator.request_plan(  # noqa: F405
            emulator_store(), identity=fx.FakeVerifier().verify(f"tok-{A}"), request_id=f"req-race-{i:04d}",  # noqa
            duration_days=7, start_date=fx.START, time_zone="Asia/Bahrain", source=env["source"],  # noqa: F405
            engine=fx.engine(), now=fx.NOW).kind  # noqa: F405
    kinds = _race(6, request)
    st = state(env)
    assert sum(v.status == "active" for v in st.versions) == 1
    assert st.active_plan_id == next(v.plan_id for v in st.versions if v.status == "active")
    assert len(st.versions) == 1 + kinds.count("generated")
    assert set(kinds) <= {"generated", "retryable_failure"}         # losers retry safely; none corrupts state


def test_concurrent_identical_requests_commit_exactly_one_plan(env):
    kinds = _race(5, lambda i: orchestrator.request_plan(  # noqa: F405
        emulator_store(), identity=fx.FakeVerifier().verify(f"tok-{A}"), request_id="req-same-0001",  # noqa: F405
        duration_days=7, start_date=fx.START, time_zone="Asia/Bahrain", source=env["source"],
        engine=fx.engine(), now=fx.NOW).kind)  # noqa: F405
    st = state(env)
    assert len(st.versions) == 1 and st.versions[0].request_id == "req-same-0001"
    assert "generated" in kinds


def test_concurrent_critical_events_and_workers_produce_exactly_one_regeneration(env):
    make_plan(env)
    bundle = fx.bundle(A)  # noqa: F405

    def deliver(i):
        ev = GlucoseEvent(event_id=f"crit-race-{i}", patient_id=A, reading_id=f"r{i}",  # noqa: F405
                          measured_at=fx.NOW, classification="critical", classification_source="TEST")  # noqa
        return orchestrator.handle_glucose_event(emulator_store(), event=ev, bundle=bundle,  # noqa: F405
                                                 engine=fx.engine(), now=fx.NOW + timedelta(minutes=1))  # noqa
    _race(6, deliver)
    st = state(env)
    assert len(st.episodes) == 1 and len(st.versions) == 2
    assert [v.status for v in st.versions] == ["superseded", "active"]
    assert st.episodes[0].regeneration == "succeeded"


# ---------------------------------------------------------------------- E / F: durability across restarts
def test_ledger_replay_records_and_lifecycle_survive_a_backend_restart(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    restarted = emulator_store()                                     # a new process: new client, same database
    app.dependency_overrides[get_store] = lambda: restarted  # noqa: F405
    env["store"] = restarted
    assert plan_store.event_seen(restarted, A, "ev-crit-1")  # noqa: F405
    assert event(env, "ev-crit-1", "critical").json()["action"] == "duplicate"
    assert event(env, "ev-crit-2", "critical").json()["action"] == "hold_set"
    assert run_endpoint(env).json()["action"] == "nothing_to_run"
    ok = env["client"].post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-9"},
                            headers=H("doctor1"))
    assert ok.status_code == 200 and state(env).holds[-1].cleared_by == "doctor1"


class _FirestoreDown:
    """SIMULATED outage at the SDK boundary: every Firestore operation raises google's own ServiceUnavailable at once
    (a real unreachable host makes each call wait for the client's retries - minutes; see the real-host test)."""

    def _down(self, *a, **k):
        from google.api_core.exceptions import ServiceUnavailable
        raise ServiceUnavailable("simulated Firestore outage")

    def _chain(self, *a, **k):
        return self
    collection = document = where = order_by = limit = _chain
    get = create = set = update = delete = stream = _down


def test_real_unreachable_firestore_is_translated_into_store_errors():
    """Regression (found on the emulator): transport errors escaped as google.api_core exceptions. REAL transport:
    a client pointed at a port where nothing listens. With the GMP opt-in timeout (here 2 s) each call ends within
    the deadline; without it each call waits for the SDK's own retries (~170 s measured)."""
    from app.store import CreateOutcomeUnknown, StoreReadFailed
    dead = emulator_store(host="127.0.0.1:1").with_operation_timeout(2)
    with pytest.raises(CreateOutcomeUnknown):                         # write outcome unknown, never "not applied"
        plan_store.StoreReplayGuard(dead).accept("jti-dead", 0, 0)  # noqa: F405
    with pytest.raises(StoreReadFailed):
        plan_store.load_state(dead, A)  # noqa: F405


def test_firestore_outage_fails_closed_at_every_entry_point(env):
    from app.store import StoreReadFailed
    down = FirestoreStore.__new__(FirestoreStore)
    down._db = _FirestoreDown()                                       # the app's real FirestoreStore methods
    assert issubclass(StoreReadFailed, StoreError)
    app.dependency_overrides[get_store] = lambda: down  # noqa: F405
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,  # noqa
                                          purpose="gmp.glucose_event", secret=SECRET)  # noqa: F405
    payload = {"event": {"event_id": "e-dead", "patient_id": A, "reading_id": "r1",
                         "measured_at": "2027-01-03T08:00:00Z", "classification": "critical",
                         "classification_source": "TEST"}}
    res = env["client"].post("/gmp/internal/glucose-events", json=payload, headers={"X-DMS-Service-Assertion": token})
    assert res.status_code == 503                                    # refused, not processed, not a crash
    req = env["client"].post("/gmp/meal-plans", json=body("req-dead-01"), headers=H(A))
    assert req.status_code == 503 and req.json()["status"] == "retry_later"
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 503
    out = orchestrator.run_pending_regeneration(down, patient_id=A, engine=fx.engine(), now=fx.NOW)  # noqa: F405
    assert out.kind == "retryable_failure"
