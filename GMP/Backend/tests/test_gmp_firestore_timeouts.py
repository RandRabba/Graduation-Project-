"""Firestore operation timeouts (opt-in per caller) and outcome-unknown writes.

Part 1 - always runs, no network: the exact SDK arguments FirestoreStore passes with and without a timeout, error
translation, configuration, and that only GMP opts in (every other feature keeps the SDK's default behaviour).
Part 2 - opt-in (FIRESTORE_EMULATOR_HOST = a LOCAL emulator; demo- projects; SYNTHETIC data):
  * REAL transport timeouts against a black-holed address (10.255.255.1 - nothing answers, packets are dropped);
  * "applied but response lost" writes on the emulator: the write really happens, then the SDK call raises
    DeadlineExceeded - exactly what a timeout after a successful commit looks like to the caller.
"""
from __future__ import annotations

import os
import time
import urllib.request

import pytest

from app.store import (AlreadyExists, CreateOutcomeUnknown, FirestoreStore, SqliteStore, StoreReadFailed,
                       StoreWriteOutcomeUnknown)


# ============================================================================================ Part 1 (no network)
class _Recorder:
    """Stands in for the Firestore client; records the keyword arguments of every SDK call."""

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def collection(self, *a):
        return self

    def document(self, *a):
        return self

    def where(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def limit(self, *a):
        return self

    def _op(name):
        def call(self, *a, **k):
            self.calls.append((name, k))
            if self.fail:
                raise self.fail
            if name == "get":
                return type("Snap", (), {"exists": False, "id": "x", "to_dict": lambda s: {}})()
            return [] if name == "stream" else None
        return call
    get, create, set = _op("get"), _op("create"), _op("set")
    update, delete, stream = _op("update"), _op("delete"), _op("stream")


def _store(db, timeout=None):
    s = FirestoreStore.__new__(FirestoreStore)
    s._db = db
    return s if timeout is None else s.with_operation_timeout(timeout)


def _exercise(s):
    s.get("c", "d")
    s.create("c", "d", {"a": 1})
    s.set("c", "d", {"a": 1})
    s.update("c", "d", {"a": 1})
    s.delete("c", "d")
    s.query("c", [("a", "==", 1)], order_by="a", limit=1)


def test_without_a_timeout_the_store_passes_no_retry_or_timeout_arguments():
    """Every feature that does not opt in keeps EXACTLY the SDK's default behaviour."""
    db = _Recorder()
    _exercise(_store(db))
    assert [n for n, _ in db.calls] == ["get", "create", "set", "update", "get", "delete", "stream"]
    assert all(kwargs == {} for _, kwargs in db.calls)


def test_with_a_timeout_reads_get_a_bounded_retry_and_writes_a_single_attempt():
    db = _Recorder()
    _exercise(_store(db, timeout=7))
    for name, kw in db.calls:
        assert kw["timeout"] == 7.0, name
        if name in ("get", "stream"):
            assert kw["retry"] is not None and kw["retry"].timeout == 7.0      # one deadline for all attempts
        else:
            assert kw["retry"] is None                                        # no automatic re-send of a write


def test_opting_in_never_changes_the_shared_store():
    db = _Recorder()
    shared = _store(db)
    gmp = shared.with_operation_timeout(10)
    assert shared.operation_timeout is None and gmp.operation_timeout == 10.0 and gmp._db is shared._db
    for bad in (0, -1, 601, float("nan"), "10", True):
        with pytest.raises(ValueError):
            shared.with_operation_timeout(bad)


@pytest.mark.parametrize("op,expected", [("get", StoreReadFailed), ("query", StoreReadFailed),
                                         ("create", CreateOutcomeUnknown), ("set", StoreWriteOutcomeUnknown),
                                         ("update", StoreWriteOutcomeUnknown), ("delete", StoreWriteOutcomeUnknown)])
def test_timeouts_are_translated_and_writes_stay_outcome_unknown(op, expected):
    from google.api_core.exceptions import DeadlineExceeded, RetryError
    for error in (DeadlineExceeded("timed out"), RetryError("deadline", cause=None)):
        s = _store(_Recorder(fail=error), timeout=1)
        call = {"get": lambda: s.get("c", "d"), "query": lambda: s.query("c"),
                "create": lambda: s.create("c", "d", {}), "set": lambda: s.set("c", "d", {}),
                "update": lambda: s.update("c", "d", {"a": 1}), "delete": lambda: s.delete("c", "d")}[op]
        with pytest.raises(expected):
            call()


def test_gmp_timeout_configuration(monkeypatch):
    pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")
    from app.gmp.meal_plans import plan_store
    monkeypatch.delenv(plan_store.GMP_TIMEOUT_ENV, raising=False)
    assert plan_store.gmp_operation_timeout() == 10.0
    monkeypatch.setenv(plan_store.GMP_TIMEOUT_ENV, "4.5")
    assert plan_store.for_gmp(_store(_Recorder())).operation_timeout == 4.5
    for bad in ("0", "-2", "abc", "601"):
        monkeypatch.setenv(plan_store.GMP_TIMEOUT_ENV, bad)
        with pytest.raises(ValueError):
            plan_store.gmp_operation_timeout()


def test_sqlite_is_used_as_it_is(tmp_path):
    pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")
    from app.gmp.meal_plans import plan_store
    s = SqliteStore(str(tmp_path / "t.db"))
    assert plan_store.for_gmp(s) is s


def test_only_the_gmp_meal_plan_routes_opt_in():
    from pathlib import Path
    app_dir = Path(__file__).resolve().parents[1] / "app"
    users = sorted(p.relative_to(app_dir).as_posix() for p in app_dir.rglob("*.py")
                   if "with_operation_timeout" in p.read_text(encoding="utf-8")
                   or "get_gmp_store" in p.read_text(encoding="utf-8"))
    assert users == ["gmp/meal_plans/plan_store.py", "routers/gmp_meal_plans.py", "store.py"]


# ============================================================================== Part 2 (emulator / real transport)
HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
PROJECT = "demo-gmp-timeouts"
needs_emulator = pytest.mark.skipif(not HOST, reason="set FIRESTORE_EMULATOR_HOST to a local Firestore emulator")
if HOST and HOST.split(":")[0] not in ("127.0.0.1", "localhost"):
    raise RuntimeError("these tests run only against a LOCAL Firestore emulator")
BLACK_HOLE = "10.255.255.1:8085"


def _client(host):
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore
    old = os.environ.get("FIRESTORE_EMULATOR_HOST")
    os.environ["FIRESTORE_EMULATOR_HOST"] = host
    try:
        return firestore.Client(project=PROJECT, credentials=AnonymousCredentials())
    finally:
        if old is None:
            os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
        else:
            os.environ["FIRESTORE_EMULATOR_HOST"] = old


def _real_store(host, timeout=None):
    s = FirestoreStore.__new__(FirestoreStore)
    s._db = _client(host)
    return s if timeout is None else s.with_operation_timeout(timeout)


def _timed(fn):
    t = time.monotonic()
    try:
        fn()
        return time.monotonic() - t, None
    except Exception as exc:
        return time.monotonic() - t, exc


@needs_emulator
@pytest.mark.parametrize("op,expected", [("get", StoreReadFailed), ("query", StoreReadFailed),
                                         ("create", CreateOutcomeUnknown), ("set", StoreWriteOutcomeUnknown),
                                         ("update", StoreWriteOutcomeUnknown)])
def test_real_transport_operation_exceeding_its_timeout_fails_within_the_deadline(op, expected):
    s = _real_store(BLACK_HOLE, timeout=2)
    fn = {"get": lambda: s.get("c", "d"), "query": lambda: s.query("c", [("a", "==", 1)], order_by="a"),
          "create": lambda: s.create("c", "d", {"a": 1}), "set": lambda: s.set("c", "d", {"a": 1}),
          "update": lambda: s.update("c", "d", {"a": 1})}[op]
    elapsed, exc = _timed(fn)
    assert isinstance(exc, expected), exc
    assert elapsed < 2 + 3, f"{op} took {elapsed:.1f}s with a 2 s timeout"


def _clear():
    url = f"http://{HOST}/emulator/v1/projects/{PROJECT}/databases/(default)/documents"
    urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=10).read()


@needs_emulator
def test_operations_complete_normally_before_the_timeout():
    _clear()
    s = _real_store(HOST, timeout=10)
    s.create("c", "a", {"k": 1, "n": 1})
    s.set("c", "b", {"k": 1, "n": 2})
    s.update("c", "b", {"n": 3})
    assert s.get("c", "b")["n"] == 3
    assert [d["id"] for d in s.query("c", [("k", "==", 1)], order_by="n")] == ["a", "b"]
    s.delete("c", "a")
    assert s.get("c", "a") is None


class LostResponse:
    """Firestore APPLIES the write, then the SDK call raises DeadlineExceeded (the response was lost)."""

    def __init__(self, store, collections, times=1):
        self.store, self.collections, self.left = store, set(collections), times
        self.hits = []
        real_ref = store._ref

        def ref(coll, doc_id):
            doc = real_ref(coll, doc_id)
            if coll not in self.collections or self.left <= 0:
                return doc
            outer = self

            class Proxy:
                def __getattr__(self, name):
                    return getattr(doc, name)

                def create(self, data, **kw):
                    doc.create(data, **kw)
                    return outer._lose(coll)

                def set(self, data, **kw):
                    doc.set(data, **kw)
                    return outer._lose(coll)
            return Proxy()
        store._ref = ref

    def _lose(self, coll):
        from google.api_core.exceptions import DeadlineExceeded
        self.left -= 1
        self.hits.append(coll)
        raise DeadlineExceeded("SIMULATED: applied, response lost")


@needs_emulator
def test_an_applied_but_lost_create_is_outcome_unknown_and_detected_on_retry():
    _clear()
    s = _real_store(HOST, timeout=10)
    LostResponse(s, {"c"})
    with pytest.raises(CreateOutcomeUnknown):
        s.create("c", "x", {"v": 1})
    assert s.get("c", "x")["v"] == 1                         # it WAS applied: "unknown" was the honest answer
    with pytest.raises(AlreadyExists):                       # a retry learns that, it never writes twice
        s.create("c", "x", {"v": 1})


# ----------------------------------------------------------------------------------- GMP recovery through the API
try:
    import gmp_meal_plan_fixtures as fx  # noqa: E402
    from test_gmp_meal_plans import A, H, body, ep, env, event, make_plan, run_endpoint, state, tick  # noqa: F401
    from app.gmp.meal_plans import plan_store  # noqa: E402
    from app.main import app  # noqa: E402
    from app.routers import gmp_meal_plans as r  # noqa: E402
    from app.store import get_store  # noqa: E402
    HAVE_GMP = True
except Exception:  # the ML library is not on the path
    HAVE_GMP = False
needs_gmp = pytest.mark.skipif(not (HOST and HAVE_GMP), reason="needs the emulator and the ML library")


@pytest.fixture
def store():
    """Overrides tests/conftest.py's SqliteStore: the shared store is a FirestoreStore WITHOUT a timeout."""
    _clear()
    s = _real_store(HOST)
    app.dependency_overrides[get_store] = lambda: s
    yield s
    app.dependency_overrides.clear()


def _gmp_store_with_lost(env, collections, times=1):
    gs = env["store"].with_operation_timeout(10)
    lost = LostResponse(gs, collections, times)
    app.dependency_overrides[r.get_gmp_store] = lambda: gs
    return gs, lost


@needs_gmp
def test_the_gmp_routes_really_use_the_timeout_view(env):
    seen = {}
    real = r.get_gmp_store

    def spy():
        gs = plan_store.for_gmp(env["store"])
        seen["timeout"] = gs.operation_timeout
        return gs
    app.dependency_overrides[real] = spy
    make_plan(env)
    assert seen["timeout"] == 10.0 and env["store"].operation_timeout is None


@needs_gmp
@pytest.mark.parametrize("collection,first_status", [
    ("gmp_mealplan_snapshots", 503), ("gmp_mealplan_days", 503), ("gmp_mealplan_headers", 503),
    ("gmp_mealplan_states", 503), ("gmp_mealplan_requests", 201)])
def test_lost_write_responses_at_every_stage_recover_with_exactly_one_plan(env, collection, first_status):
    p1 = make_plan(env)
    gs, lost = _gmp_store_with_lost(env, {collection})
    first = env["client"].post("/gmp/meal-plans", json=body("req-lost-01"), headers=H(A))
    assert lost.hits == [collection] and first.status_code == first_status, first.text
    tick(env)
    retry = env["client"].post("/gmp/meal-plans", json=body("req-lost-01"), headers=H(A))
    assert retry.status_code in (200, 201), retry.text
    st = state(env)
    assert [v.status for v in st.versions] == ["superseded", "active"]          # exactly one new plan, one active
    assert st.versions[0].plan_id == p1["plan_id"] and st.versions[1].request_id == "req-lost-01"
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).json()["plan"]["plan_id"] == \
        retry.json()["plan"]["plan_id"]


@needs_gmp
def test_replay_record_lost_or_timed_out_never_processes_twice(env):
    from app.gmp.meal_plans import service_auth
    make_plan(env)
    gs, lost = _gmp_store_with_lost(env, {plan_store.ASSERTIONS})
    secret = os.environ["DMS_GMP_SERVICE_SECRET"]

    def deliver(token):
        payload = {"event": {"event_id": "ev-lost-1", "patient_id": A, "reading_id": "r1",
                             "measured_at": fx.NOW.isoformat(), "classification": "abnormal_controlled",
                             "classification_source": "TEST"}}
        return env["client"].post("/gmp/internal/glucose-events", json=payload,
                                  headers={"X-DMS-Service-Assertion": token})
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.glucose_event", secret=secret)
    assert deliver(token).status_code == 503 and lost.hits == [plan_store.ASSERTIONS]   # nothing processed
    assert not plan_store.event_seen(gs, A, "ev-lost-1")
    assert deliver(token).status_code == 401                 # the record WAS applied: the token is used up
    fresh = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.glucose_event", secret=secret)
    assert deliver(fresh).json()["action"] == "recorded"     # a new token is processed exactly once


@needs_gmp
def test_lost_ledger_and_state_responses_are_recognised_on_redelivery(env):
    make_plan(env)
    gs, lost = _gmp_store_with_lost(env, {plan_store.STATES})
    first = event(env, "ev-crit-L", "critical")              # state revision applied, response lost
    assert first.status_code == 503 and lost.hits == [plan_store.STATES]
    again = event(env, "ev-crit-L", "critical")              # redelivery of the SAME event
    assert again.json()["action"] == "duplicate" and again.json()["regeneration"] == "scheduled"
    assert len(state(env).episodes) == 1 and ep(env).regeneration == "succeeded"
    assert len(state(env).versions) == 2                     # exactly one regeneration


@needs_gmp
def test_regeneration_survives_timeouts_without_consuming_the_clinical_attempt(env):
    p1 = make_plan(env)
    gs, lost = _gmp_store_with_lost(env, {plan_store.DAYS})   # staging the new plan times out (lost response)
    event(env, "ev-crit-T", "critical")
    e = ep(env)
    assert lost.hits == [plan_store.DAYS]
    assert e.regeneration == "pending" and e.technical_failures == 1 and e.completed_at is None
    assert state(env).active_plan_id == p1["plan_id"]       # old plan kept, nothing partial visible
    tick(env)
    assert run_endpoint(env).json()["action"] == "regenerated"
    assert [v.status for v in state(env).versions] == ["superseded", "active"]


@needs_gmp
def test_a_lost_claim_response_expires_and_the_attempt_is_still_run_once(env):
    from datetime import timedelta
    make_plan(env)
    import app.gmp.meal_plans.orchestrator as orch
    orch.record_glucose_event(env["store"], event=fx_event("ev-crit-C"), bundle=fx.bundle(A), now=tick(env))
    gs, lost = _gmp_store_with_lost(env, {plan_store.STATES})  # the claim commit applies, its response is lost
    assert run_endpoint(env).status_code == 503 and ep(env).regeneration == "in_progress"
    assert run_endpoint(env).json()["action"] == "nothing_to_run"            # live (orphaned) claim is respected
    env["clock"]["now"] = env["clock"]["now"] + timedelta(minutes=10)        # lease expired
    assert run_endpoint(env).json()["action"] == "regenerated"
    assert len(state(env).versions) == 2 and ep(env).regeneration == "succeeded"


def fx_event(eid):
    from app.gmp.meal_plans.state import GlucoseEvent
    return GlucoseEvent(event_id=eid, patient_id=A, reading_id=f"r-{eid}", measured_at=fx.NOW,
                        classification="critical", classification_source="TEST")


def test_same_timeout_returns_the_same_store_and_a_new_timeout_a_new_view():
    shared = _store(_Recorder())
    ten = shared.with_operation_timeout(10)
    assert ten.with_operation_timeout(10) is ten and ten.with_operation_timeout(5) is not ten
    assert shared.with_operation_timeout(None) is shared
