"""GMP Stage 5b - the doctor T9 HTTP route, the in-process T8 delivery service and its credential.

Route tests go through the real FastAPI app with the existing conftest fixtures (`store` overrides get_store with a
temporary SqliteStore; `client` is a TestClient). Stage 5a (authorization, storage, store) is used unchanged.
"""
import ast
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.config import get_settings
from app.gmp import service as svc
from app.gmp import storage as gs
from app.gmp import trusted as gt
from app.gmp.authorization import DELIVERY_SERVICE_ROLE, TransitionAuthorization
from app.gmp.contracts.common import Recipient
from app.gmp.contracts.cycle import (CycleStatus, DeliveryStatus, EscalationReason, classify_reading,
                                     record_critical_event)
from app.gmp.contracts.safety_config import trusted_config
from app.routers import gmp as gmp_router
from app.security import issue_token
from app.store import StoreUnavailable
from gmp_trust_helpers import FailingConnection, durable_ids, seed_relationships

P, DOC_A, DOC_B, CARER = "pat5b", "docA5b", "docB5b", "cg5b"
T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
CRITICAL_LOW = trusted_config().threshold("glucose_critical_low_mg_dl") - 1   # the trusted config's own threshold
NOT_FOUND = b'{"detail":"Not Found"}'
NOT_PERMITTED = {"detail": "Not permitted."}
CONFLICT = {"detail": "Conflict"}
UNAVAILABLE = {"detail": "Service temporarily unavailable. Please try again later."}
INTERNAL = {"detail": "Internal Server Error"}
SERVICE_KEY = "delivery-service-key-for-tests-0123456789"


# ------------------------------------------------------------------ setup
def _url(patient_id=P, escalation_id="x"):
    return f"/gmp/patients/{patient_id}/escalations/{escalation_id}/follow-up"


def _token(user_id, role):
    return {"Authorization": f"Bearer {issue_token({'id': user_id, 'role': role})}"}


def _rows(store):
    with store._lock:
        return store._db.execute("SELECT coll, id, data FROM docs ORDER BY coll, id").fetchall()


def _cycle_rows(store):
    return [r for r in _rows(store) if r[0] == gs.CYCLE_STATES]


def _t6(store, state, reading_id="r1"):
    team = gt.resolve_care_team(store, P)
    a = classify_reading(reading_id=reading_id, value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    new, _ = record_critical_event(state, assessment=a, care_team=team, now=T0)
    return gs.save_cycle_state(store, state, new)


@pytest.fixture
def case(store, client):
    """Patient P with assigned doctor A and an active caregiver; doctor B exists but is not P's doctor. Stored: one
    open critical escalation (a genuine T6)."""
    seed_relationships(store, P, doctor_id=DOC_A, caregiver_id=CARER)
    store.create("users", DOC_B, {"role": "doctor", "full_name": "Dr B", "email": "b@example.com"})
    s1 = _t6(store, gs.get_or_create_cycle_state(store, P, T0))
    esc = s1.open_escalations[0].escalation_id

    class Case:
        pass
    c = Case()
    c.store, c.client, c.state, c.esc, c.url = store, client, s1, esc, _url(P, esc)
    c.doc_a, c.doc_b = _token(DOC_A, "doctor"), _token(DOC_B, "doctor")
    return c


def _unknown_patient_body(c):
    r = c.client.post(_url("nobody", c.esc), headers=c.doc_a)
    assert r.status_code == 404
    return r.content


def _assert_unchanged(c, before):
    assert _rows(c.store) == before
    assert gs.load_cycle_state(c.store, P) == c.state


# ------------------------------------------------------------------ accepted
def test_the_assigned_doctor_records_follow_up(case):
    c = case
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 200, r.text
    saved = gs.load_cycle_state(c.store, P)
    assert r.json() == {"patient_id": P, "escalation_id": c.esc, "revision": c.state.revision + 1,
                        "status": saved.status.value}
    assert saved.status == CycleStatus.READY_FOR_INITIAL_PLAN         # no plan yet, no escalation left
    assert saved.revision == c.state.revision + 1 and saved.open_escalations == []
    assert [e.escalation_id for e in saved.escalation_history] == [c.esc]
    assert saved.escalation_history[0].acknowledged_by == DOC_A
    assert [s.revision for s in gs.cycle_state_history(c.store, P)] == [0, 1, 2]


# ------------------------------------------------------------------ 401 / 403 (existing login and role checks)
def _forged(secret, **claims):
    base = {"sub": DOC_A, "role": "doctor", "iat": datetime.now(timezone.utc),
            "exp": datetime.now(timezone.utc) + timedelta(days=1)}
    return {"Authorization": f"Bearer {jwt.encode({**base, **claims}, secret, algorithm='HS256')}"}


@pytest.mark.parametrize("headers", [
    lambda: {},
    lambda: {"Authorization": "Bearer not-a-jwt"},
    lambda: _forged("another-secret-another-secret-another-1"),
    lambda: _forged(get_settings().jwt_secret, exp=datetime.now(timezone.utc) - timedelta(seconds=1)),
], ids=["no token", "malformed", "wrong signature", "expired"])
def test_401_without_a_valid_session(case, headers):
    before = _rows(case.store)
    r = case.client.post(case.url, headers=headers())
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    _assert_unchanged(case, before)


def test_401_for_a_deleted_doctor_account(case):
    case.store.delete("users", DOC_A)
    before = _rows(case.store)
    assert case.client.post(case.url, headers=case.doc_a).status_code == 401
    _assert_unchanged(case, before)


@pytest.mark.parametrize("who,role", [(P, "patient"), (CARER, "caregiver")])
def test_403_for_patients_and_caregivers(case, who, role):
    before = _rows(case.store)
    r = case.client.post(case.url, headers=_token(who, role))
    assert r.status_code == 403 and r.json() == {"detail": "This account can't do that."}
    _assert_unchanged(case, before)


def test_a_token_role_claim_cannot_make_a_patient_a_doctor(case):
    r = case.client.post(case.url, headers=_forged(get_settings().jwt_secret, sub=P, role="doctor"))
    assert r.status_code == 403                             # the STORED role is checked, not the claim


def test_403_when_the_stored_role_no_longer_is_doctor_at_principal_issue(case, monkeypatch):
    real = svc.principal_for_user

    def demoted(store, user, role):
        store.update("users", DOC_A, {"role": "patient"})  # between the login check and the principal re-read
        return real(store, user, role)
    monkeypatch.setattr(svc, "principal_for_user", demoted)
    cycle_before = _cycle_rows(case.store)
    r = case.client.post(case.url, headers=case.doc_a)
    assert r.status_code == 403 and r.json() == NOT_PERMITTED
    assert _cycle_rows(case.store) == cycle_before and gs.load_cycle_state(case.store, P) == case.state


# ------------------------------------------------------------------ 404: one answer for every "not yours / not there"
def test_404_bodies_are_identical_for_unknown_and_other_doctors_patients(case):
    c = case
    before = _rows(c.store)
    unknown = _unknown_patient_body(c)
    assert unknown == NOT_FOUND
    other = c.client.post(c.url, headers=c.doc_b)            # doctor B: P is not B's patient
    no_esc = c.client.post(_url(P, "esc_unknown"), headers=c.doc_a)
    unmatched = c.client.post("/gmp/patients/x/escalations/y/not-a-route", headers=c.doc_a)
    for r in (other, no_esc, unmatched):
        assert (r.status_code, r.content) == (404, NOT_FOUND)
    _assert_unchanged(c, before)


def test_404_for_a_patient_with_no_cycle_state_or_no_doctor(case):
    c = case
    seed_relationships(c.store, "pat_empty", doctor_id=DOC_A)        # no cycle state
    seed_relationships(c.store, "pat_nodoc")                           # cycle state, no doctor
    _ = gs.get_or_create_cycle_state(c.store, "pat_nodoc", T0)
    for pid in ("pat_empty", "pat_nodoc"):
        r = c.client.post(_url(pid, c.esc), headers=c.doc_a)
        assert (r.status_code, r.content) == (404, NOT_FOUND)


def test_404_for_an_escalation_already_moved_to_the_history(case):
    c = case
    assert c.client.post(c.url, headers=c.doc_a).status_code == 200
    before = _rows(c.store)
    r = c.client.post(c.url, headers=c.doc_a)
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    assert _rows(c.store) == before


# ------------------------------------------------------------------ B: path values -> 404, never 422
@pytest.mark.parametrize("path", [
    "/gmp/patients//escalations/e1/follow-up",
    f"/gmp/patients/{P}/escalations//follow-up",
    f"/gmp/patients/{'p' * 129}/escalations/e1/follow-up",
    f"/gmp/patients/{P}/escalations/{'e' * 129}/follow-up",
    f"/gmp/patients/{P}%01/escalations/e1/follow-up",
    f"/gmp/patients/{P}/escalations/e1%7F/follow-up",
    f"/gmp/patients/{'p' * 128}/escalations/{'e' * 128}/follow-up",       # within the limit, unknown
], ids=["empty patient", "empty escalation", "129-char patient", "129-char escalation", "control char",
        "DEL char", "128-char unknown"])
def test_bad_or_unknown_path_values_are_404_not_422(case, path):
    before = _rows(case.store)
    r = case.client.post(path, headers=case.doc_a, content=b"{not json", params={"revision": "abc"})
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    _assert_unchanged(case, before)


@pytest.mark.parametrize("length,expected", [(128, 200), (129, 404)])
def test_the_path_limit_applies_even_to_a_real_stored_patient(store, client, length, expected):
    """A stored patient whose id is 128 / 129 characters: the limit, not 'unknown id', decides."""
    pid = "p" * length
    seed_relationships(store, pid, doctor_id=DOC_A)
    s0 = gs.get_or_create_cycle_state(store, pid, T0)
    team = gt.resolve_care_team(store, pid)
    a = classify_reading(reading_id="r1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s1 = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a, care_team=team, now=T0)[0])
    r = client.post(_url(pid, s1.open_escalations[0].escalation_id), headers=_token(DOC_A, "doctor"))
    assert r.status_code == expected
    if expected == 404:
        assert r.content == NOT_FOUND and gs.load_cycle_state(store, pid) == s1


@pytest.mark.parametrize("char,encoded", [("\x01", "%01"), ("\x7f", "%7F")])
def test_control_characters_are_404_even_for_a_real_stored_patient(store, client, char, encoded):
    pid = f"p{char}x"
    seed_relationships(store, pid, doctor_id=DOC_A)
    s0 = gs.get_or_create_cycle_state(store, pid, T0)
    team = gt.resolve_care_team(store, pid)
    a = classify_reading(reading_id="r1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s1 = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a, care_team=team, now=T0)[0])
    r = client.post(_url(f"p{encoded}x", s1.open_escalations[0].escalation_id), headers=_token(DOC_A, "doctor"))
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    assert gs.load_cycle_state(store, pid) == s1


def test_an_overlong_value_without_a_token_is_401_login_is_checked_first(case):
    assert case.client.post(_url("p" * 129, "e"), headers={}).status_code == 401


def test_a_malformed_body_and_junk_query_are_ignored_not_422(case):
    r = case.client.post(case.url, headers={**case.doc_a, "Content-Type": "application/json"},
                         content=b"{not json", params={"revision": "abc", "now": "x"})
    assert r.status_code == 200


# ------------------------------------------------------------------ the actor never comes from the request
def test_actor_claims_in_body_and_query_are_ignored(case):
    c = case
    spoof = {"actor_id": DOC_B, "role": "doctor", "acknowledged_by": DOC_B, "actor_role": "doctor"}
    r = c.client.post(c.url, headers=c.doc_a, json=spoof, params=spoof)
    assert r.status_code == 200
    assert gs.load_cycle_state(c.store, P).escalation_history[0].acknowledged_by == DOC_A


def test_another_doctor_claiming_the_assigned_doctor_is_404(case):
    c = case
    before = _rows(c.store)
    spoof = {"actor_id": DOC_A, "acknowledged_by": DOC_A}
    r = c.client.post(c.url, headers=c.doc_b, json=spoof, params=spoof)
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    _assert_unchanged(c, before)


# ------------------------------------------------------------------ the relationship, on every request
def test_after_the_patient_switches_doctor_only_the_new_doctor_may_follow_up(case):
    """M2.2 (D6, approved change C1): switching revokes the old doctor at once; the new doctor may follow up only
    after confirming the patient's request."""
    c = case
    c.store.update("users", P, {"doctor_id": DOC_B})                   # selection changed, no request recorded yet
    for doctor in (c.doc_a, c.doc_b):                                  # users and links disagree: nobody
        r = c.client.post(c.url, headers=doctor)
        assert (r.status_code, r.content) == (404, NOT_FOUND)
    patient = _token(P, "patient")
    assert c.client.put("/patients/me/doctor", json={"doctor_id": DOC_B}, headers=patient).status_code == 200
    for doctor in (c.doc_a, c.doc_b):                                  # B's request is only pending
        r = c.client.post(c.url, headers=doctor)
        assert (r.status_code, r.content) == (404, NOT_FOUND)
    assert gs.load_cycle_state(c.store, P) == c.state                  # nothing was written so far
    assert c.client.post(f"/doctor/patients/{P}/confirm", headers=c.doc_b).status_code == 200
    r = c.client.post(c.url, headers=c.doc_a)
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    r = c.client.post(c.url, headers=c.doc_b)
    assert r.status_code == 200
    assert gs.load_cycle_state(c.store, P).escalation_history[0].acknowledged_by == DOC_B


def _race(monkeypatch, change):
    """`change(store)` runs after the service checked the relationship and before storage writes (Stage 5a then
    resolves the care team again at write time)."""
    real = svc.authorized_medical_follow_up

    def racing(state, *, principal, escalation_id, care_team, now):
        result = real(state, principal=principal, escalation_id=escalation_id, care_team=care_team, now=now)
        change()
        return result
    monkeypatch.setattr(svc, "authorized_medical_follow_up", racing)


@pytest.mark.parametrize("change", ["switched doctor", "patient deleted", "doctor account deleted"])
def test_a_relationship_change_during_the_request_is_the_same_404(case, monkeypatch, change):
    c = case
    unknown = _unknown_patient_body(c)
    cycle_before = _cycle_rows(c.store)
    _race(monkeypatch, {"switched doctor": lambda: c.store.update("users", P, {"doctor_id": DOC_B}),
                        "patient deleted": lambda: c.store.delete("users", P),
                        "doctor account deleted": lambda: c.store.delete("users", DOC_A)}[change])
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 404 and r.content == unknown == NOT_FOUND
    assert _cycle_rows(c.store) == cycle_before                      # Stage 5a refused: nothing written


def test_a_genuine_authorization_refusal_with_the_relationship_intact_is_403(case, monkeypatch):
    c = case
    real = svc.authorized_medical_follow_up

    def tampered(state, **kwargs):
        new, a = real(state, **kwargs)
        return new, TransitionAuthorization(a.claims_json, "forged-signature")
    monkeypatch.setattr(svc, "authorized_medical_follow_up", tampered)
    before = _rows(c.store)
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 403 and r.json() == NOT_PERMITTED
    _assert_unchanged(c, before)


def _failing_recheck(monkeypatch, c, fail):
    """The relationship changes during the request (storage refuses), then the service's re-check of the stored
    relationship (its 2nd resolve_care_team call) meets `fail`."""
    _race(monkeypatch, lambda: c.store.update("users", P, {"doctor_id": DOC_B}))
    real, calls = svc.resolve_care_team, []

    def resolve(store, patient_id):
        calls.append(patient_id)
        if len(calls) == 2:
            fail()
        return real(store, patient_id)
    monkeypatch.setattr(svc, "resolve_care_team", resolve)
    return calls


def test_store_unavailable_during_the_race_recheck_is_503_never_404(tmp_path, case, monkeypatch):
    c = case
    cycle_before = _cycle_rows(c.store)
    calls = _failing_recheck(monkeypatch, c, lambda: c.store._quarantine())   # the REAL store becomes unavailable
    r = c.client.post(c.url, headers=c.doc_a)
    assert len(calls) == 2
    assert r.status_code == 503 and r.json() == UNAVAILABLE
    with pytest.raises(StoreUnavailable):
        c.store.get("users", P)
    c.store.reopen()
    assert _cycle_rows(c.store) == cycle_before


def test_an_unexpected_error_during_the_race_recheck_is_a_generic_500_never_404(case, monkeypatch):
    c = case
    cycle_before = _cycle_rows(c.store)

    def boom():
        raise RuntimeError("secret internal detail")
    calls = _failing_recheck(monkeypatch, c, boom)
    r = c.client.post(c.url, headers=c.doc_a)
    assert len(calls) == 2
    assert r.status_code == 500 and r.json() == INTERNAL and b"secret" not in r.content
    assert _cycle_rows(c.store) == cycle_before


# ------------------------------------------------------------------ 409
def test_two_concurrent_follow_ups_one_succeeds_one_conflicts(case, monkeypatch):
    c = case
    barrier, real_save = threading.Barrier(2, timeout=10), svc.save_cycle_state
    times = iter([T0 + timedelta(days=1), T0 + timedelta(days=1, seconds=1)])
    lock = threading.Lock()

    def now():
        with lock:
            return next(times)

    def save(*args, **kwargs):
        barrier.wait()                                     # both requests loaded the same state before either saves
        return real_save(*args, **kwargs)
    monkeypatch.setattr(svc, "_now", now)
    monkeypatch.setattr(svc, "save_cycle_state", save)
    results = []

    def go():
        r = c.client.post(c.url, headers=c.doc_a)
        results.append((r.status_code, r.json()))
    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(s for s, _ in results) == [200, 409]
    assert [b for s, b in results if s == 409] == [CONFLICT]
    assert [s.revision for s in gs.cycle_state_history(c.store, P)] == [0, 1, 2]


def test_a_structural_refusal_is_409_the_blocked_consecutive_plans_follow_up(store, client):
    """Seeded raw: an open consecutive-plans escalation (as T5 would create it). Its T9 is not storable (4.3 option
    (i): evaluation effects are never stored) -> a structural refusal -> 409, nothing written."""
    seed_relationships(store, P, doctor_id=DOC_A, caregiver_id=CARER)
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    team = gt.resolve_care_team(store, P)
    a = classify_reading(reading_id="rx", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    esc = record_critical_event(s0, assessment=a, care_team=team, now=T0)[0].open_escalations[-1]
    esc = esc.model_copy(update={"reason": EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS, "rule_id": None,
                                 "episode_id": None, "dedupe_key": f"unsuccessful_plans:{P}:{s0.cycle_id}"})
    records = [{"plan_id": f"plan_{i}", "kind": kind, "sequence_in_cycle": i, "duration": "7_days",
                "outcome_result": "not_met", "adherence_level": None, "counted_as_unsuccessful": True,
                "recorded_at": T0, "cycle_id": s0.cycle_id}                 # 2.0.0: the cycle's two plans (D-c)
               for i, kind in ((1, "initial"), (2, "adapted_second"))]
    s1 = s0.model_validate({**s0.model_dump(), "revision": 1, "open_escalations": [esc.model_dump()],
                            "consecutive_unsuccessful_plans": 2, "plans_in_cycle": 2, "plan_history": records,
                            "evaluated_plan_ids": ["plan_1", "plan_2"],
                            "processed_request_ids": {"r1": "plan_1", "r2": "plan_2"},
                            "status": CycleStatus.ESCALATION_REQUIRED})
    store.create(gs.CYCLE_STATES, gs._state_id(P, 1), gs._dump(gs.CYCLE, s1))
    before = _rows(store)
    r = client.post(_url(P, esc.escalation_id), headers=_token(DOC_A, "doctor"))
    assert r.status_code == 409 and r.json() == CONFLICT
    assert _rows(store) == before


# ------------------------------------------------------------------ 503 / 500
def test_a_quarantined_store_is_503_even_during_the_login_check(case):
    c = case
    before = _rows(c.store)
    c.store._quarantine()
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 503 and r.json() == UNAVAILABLE
    c.store.reopen()
    assert _rows(c.store) == before


@pytest.mark.parametrize("failure", ["statement", "commit"])
def test_a_failed_write_is_503_and_nothing_is_stored(tmp_path, client, failure):
    from app.main import app
    from app.store import SqliteStore, get_store
    path = str(tmp_path / "w.db")
    store = SqliteStore(path)
    app.dependency_overrides[get_store] = lambda: store
    seed_relationships(store, P, doctor_id=DOC_A, caregiver_id=CARER)
    s1 = _t6(store, gs.get_or_create_cycle_state(store, P, T0))
    proxy = FailingConnection(store._db)
    store._db = proxy
    if failure == "statement":
        proxy.fail_statement = "INSERT INTO docs VALUES"
    else:
        proxy.fail_commit = "before"
    ids_before = durable_ids(path, gs.CYCLE_STATES)
    r = client.post(_url(P, s1.open_escalations[0].escalation_id), headers=_token(DOC_A, "doctor"))
    assert r.status_code == 503 and r.json() == UNAVAILABLE
    assert durable_ids(path, gs.CYCLE_STATES) == ids_before
    if failure == "commit":
        store.reopen()
    assert gs.load_cycle_state(store, P) == s1


def test_an_unexpected_error_is_a_generic_500(case, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("internal detail xyz")
    monkeypatch.setattr(svc, "record_medical_follow_up", broken)
    r = case.client.post(case.url, headers=case.doc_a)
    assert r.status_code == 500 and r.json() == INTERNAL and b"xyz" not in r.content


def test_the_route_wrapper_passes_fastapi_exceptions_through_unchanged():
    """_GmpRoute must not turn HTTPException / RequestValidationError into 500 (an isolated app, test-only)."""
    from fastapi import APIRouter
    router = APIRouter(route_class=gmp_router._GmpRoute)

    @router.get("/teapot")
    def teapot():
        raise HTTPException(418, "short and stout", headers={"X-Kept": "yes"})

    @router.get("/typed")
    def typed(n: int):
        return {"n": n}
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    r = client.get("/teapot")
    assert (r.status_code, r.json(), r.headers["x-kept"]) == (418, {"detail": "short and stout"}, "yes")
    r = client.get("/typed", params={"n": "abc"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["query", "n"]
    assert client.get("/typed", params={"n": "3"}).json() == {"n": 3}


# ------------------------------------------------------------------ T8 delivery-service credential
@pytest.fixture
def issued(monkeypatch):
    calls = []
    real = gt._issue_principal

    def counting(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)
    monkeypatch.setattr(gt, "_issue_principal", counting)
    return calls


def _secrets_absent(message, *values):
    return all(v not in message for v in values if v)


@pytest.mark.parametrize("configured,presented", [
    (None, SERVICE_KEY),
    ("", ""),
    ("k" * 31, "k" * 31),
    ("JWT", "JWT"),
    ("GMP", "GMP"),
    (SERVICE_KEY, SERVICE_KEY + "x"),
    (SERVICE_KEY, SERVICE_KEY[:-1]),
    (SERVICE_KEY, None),
    (SERVICE_KEY, SERVICE_KEY.encode()),
    (SERVICE_KEY, type("S", (str,), {})(SERVICE_KEY)),
], ids=["missing", "empty", "31 chars", "equals JWT secret", "equals GMP auth key", "wrong (longer)",
        "wrong (shorter)", "None presented", "bytes presented", "str subclass presented"])
def test_the_delivery_service_principal_fails_closed(monkeypatch, issued, configured, presented):
    gmp_key = "gmp-auth-key-for-stage5b-tests-0123456789"
    monkeypatch.setenv("DMS_GMP_AUTH_KEY", gmp_key)
    jwt_secret = get_settings().jwt_secret
    configured = {"JWT": jwt_secret, "GMP": gmp_key}.get(configured, configured)
    presented = {"JWT": jwt_secret, "GMP": gmp_key}.get(presented, presented)
    if configured is None:
        monkeypatch.delenv(gt.DELIVERY_SERVICE_KEY_ENV, raising=False)
    else:
        monkeypatch.setenv(gt.DELIVERY_SERVICE_KEY_ENV, configured)
    with pytest.raises(gt.ServiceCredentialError) as e:
        gt.delivery_service_principal(presented)
    assert issued == []
    shown = str(e.value) + repr(e.value)
    assert _secrets_absent(shown, configured, presented if isinstance(presented, str) else None, jwt_secret, gmp_key)


def test_a_valid_credential_records_a_delivery_in_process(case, monkeypatch, issued):
    c = case
    monkeypatch.setenv(gt.DELIVERY_SERVICE_KEY_ENV, SERVICE_KEY)
    principal = gt.delivery_service_principal(SERVICE_KEY)
    assert (principal.principal_id, principal.role) == (gt.DELIVERY_SERVICE_ID, DELIVERY_SERVICE_ROLE)
    assert len(issued) == 1
    pending = next(d for d in c.state.open_escalations[0].deliveries if d.status == DeliveryStatus.PENDING)
    saved, sent_now = svc.record_alert_delivery(c.store, principal, P, c.esc, Recipient(pending.recipient), True,
                                                external_alert_id="alert_test_1")
    assert sent_now and saved.revision == c.state.revision + 1
    stored = gs.load_cycle_state(c.store, P)
    assert next(d for d in stored.open_escalations[0].deliveries
                if d.recipient == pending.recipient).status == DeliveryStatus.SENT


def test_record_alert_delivery_refuses_other_principals(case):
    c = case
    doctor = gt.principal_for_user(c.store, {"id": DOC_A}, "doctor")
    recipient = Recipient(c.state.open_escalations[0].deliveries[0].recipient)
    before = _rows(c.store)
    for principal in (doctor, object(), None):
        with pytest.raises(svc.NotPermitted):
            svc.record_alert_delivery(c.store, principal, P, c.esc, recipient, True)
    _assert_unchanged(c, before)


def test_record_alert_delivery_unknown_escalation_is_not_found(case, monkeypatch):
    monkeypatch.setenv(gt.DELIVERY_SERVICE_KEY_ENV, SERVICE_KEY)
    principal = gt.delivery_service_principal(SERVICE_KEY)
    with pytest.raises(svc.NotFound):
        svc.record_alert_delivery(case.store, principal, P, "esc_unknown", Recipient.PATIENT, True)
    with pytest.raises(svc.NotFound):
        svc.record_alert_delivery(case.store, principal, "nobody", case.esc, Recipient.PATIENT, True)


@pytest.mark.parametrize("user", [{"id": "missing"}, {"id": P}, {"id": 5}, {}, None, {"id": DOC_A, "role": "x"}])
def test_principal_for_user_uses_the_stored_record_only(case, user):
    if user == {"id": DOC_A, "role": "x"}:                  # a wrong role in the PASSED dict is ignored
        assert gt.principal_for_user(case.store, user, "doctor").role == "doctor"
        return
    with pytest.raises(gt.PrincipalError):
        gt.principal_for_user(case.store, user, "doctor")


# ------------------------------------------------------------------ guards
APP = Path(gs.__file__).resolve().parents[1]


def test_only_the_trusted_modules_issue_principals():
    allowed = {(APP / "gmp" / "contracts" / "trust.py").resolve(), (APP / "gmp" / "trusted.py").resolve()}
    assert [str(p) for p in APP.rglob("*.py") if p.resolve() not in allowed
            and ("_issue_principal" in p.read_text(encoding="utf-8")
                 or "TrustedPrincipal(" in p.read_text(encoding="utf-8"))] == []


def test_the_route_takes_no_actor_from_the_request():
    tree = ast.parse((APP / "routers" / "gmp.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "record_follow_up")
    assert [a.arg for a in fn.args.args] == ["patient_id", "escalation_id", "user", "store"]
    names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
    assert not names & {"Body", "Query", "Header", "Form", "Request", "request"}
    attrs = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    assert not attrs & {"json", "body", "query_params", "headers"}
    routes = [r for r in gmp_router.router.routes]
    assert [(r.path, sorted(r.methods)) for r in routes] == [
        ("/gmp/patients/{patient_id}/escalations/{escalation_id}/follow-up", ["POST"])]   # no T8 route


# ------------------------------------------------------------------ signing-key configuration (Stage 5b follow-up)
# Stage 5a fails closed with TransitionNotAuthorized when its signing key is unusable (Firestore configured without
# DMS_GMP_AUTH_KEY, or a key shorter than 32 characters). The service classifies a refusal ONLY from its own
# traceback (innermost frame): CONFIG -> 503, a known Stage 5a refusal -> unchanged 404 / 403, anything else -> 500.
from app.gmp import authorization as ga                                          # noqa: E402
from app.gmp.authorization import TransitionNotAuthorized                        # noqa: E402

FIRESTORE_ENV, AUTH_KEY_ENV = "DMS_FIREBASE_CREDENTIALS", "DMS_GMP_AUTH_KEY"
VALID_AUTH_KEY, OTHER_AUTH_KEY, SHORT_AUTH_KEY = "a" * 40, "b" * 40, "c" * 31
CONFIG_WORDS = (FIRESTORE_ENV, AUTH_KEY_ENV, VALID_AUTH_KEY, OTHER_AUTH_KEY, SHORT_AUTH_KEY, "firestore")


def _firestore_without_key(monkeypatch):
    monkeypatch.setenv(FIRESTORE_ENV, "configured-for-this-test")
    monkeypatch.delenv(AUTH_KEY_ENV, raising=False)


def _key_failure():
    """A real Stage 5a key failure (call with the configuration already broken)."""
    ga._signing_key()


def _caught(fn):
    try:
        fn()
    except TransitionNotAuthorized as e:
        return e
    raise AssertionError("expected TransitionNotAuthorized")


def _innermost(exc):
    tb = exc.__traceback__
    while tb.tb_next is not None:
        tb = tb.tb_next
    return tb.tb_frame.f_code.co_name


def _no_config_detail(*texts):
    return not any(w.lower() in t.lower() for t in texts for w in CONFIG_WORDS)


# ---- how the traceback behaves for each re-raise form (real _signing_key failure)
def _bare_reraise():
    try:
        _key_failure()
    except TransitionNotAuthorized:
        raise


def _named_reraise():
    try:
        _key_failure()
    except TransitionNotAuthorized as exc:
        raise exc


def _named_reraise_after_block():
    try:
        _key_failure()
    except TransitionNotAuthorized as exc:
        saved = exc
    raise saved


def _stripped():
    try:
        _key_failure()
    except TransitionNotAuthorized as exc:
        raise exc.with_traceback(None)


def _wrapped():
    try:
        _key_failure()
    except TransitionNotAuthorized as exc:
        raise TransitionNotAuthorized(["wrapped"]) from exc


@pytest.mark.parametrize("form,expected", [
    (_key_failure, svc.CONFIG),
    (_bare_reraise, svc.CONFIG),                      # bare raise keeps the traceback
    (_named_reraise, svc.CONFIG),                     # raise exc adds the current frame ON TOP; innermost unchanged
    (_named_reraise_after_block, svc.CONFIG),
    (_stripped, svc.UNKNOWN),                         # origin lost -> unknown, never config / refusal
    (_wrapped, svc.UNKNOWN),                          # a new exception; its __cause__ is NOT followed
], ids=["direct", "bare raise", "raise exc", "raise exc after the except block", "with_traceback(None)",
        "raise from exc"])
def test_classify_reraise_forms(monkeypatch, form, expected):
    _firestore_without_key(monkeypatch)
    assert svc._classify(_caught(form)) == expected


def test_classify_without_traceback_information_is_unknown():
    assert svc._classify(TransitionNotAuthorized(["never raised"])) == svc.UNKNOWN
    assert svc._classify(None) == svc.UNKNOWN
    assert svc._classify(object()) == svc.UNKNOWN


def test_classify_does_not_follow_the_cause(monkeypatch):
    _firestore_without_key(monkeypatch)
    wrapped = _caught(_wrapped)
    assert svc._classify(wrapped.__cause__) == svc.CONFIG and svc._classify(wrapped) == svc.UNKNOWN


# ---- pinning: the Stage 5a raise sites the classifier relies on
def test_pin_the_stage5a_transition_not_authorized_raise_sites():
    raising = set()
    for module in (ga, gs):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(
                    isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)
                    and getattr(n.exc.func, "id", None) == "TransitionNotAuthorized" for n in ast.walk(fn)):
                raising.add(fn.name)
    assert raising == {"_signing_key", "_principal", "authorized_alert_delivery",
                       "verify_transition_authorization", "save_cycle_state"}
    assert svc._KEY_CODE is ga._signing_key.__code__
    assert [f.__code__ for f in svc._REFUSAL_FUNCTIONS] == list(svc._REFUSAL_CODES)
    assert svc._REFUSAL_FUNCTIONS == (ga._principal, ga.authorized_alert_delivery,
                                      ga.verify_transition_authorization, gs.save_cycle_state)


def _break_key_after(monkeypatch, name, key=SHORT_AUTH_KEY, also=lambda: None):
    """Issue with the configured key, then change the key configuration before storage verifies."""
    real = getattr(svc, name)

    def wrapper(*args, **kwargs):
        result = real(*args, **kwargs)
        monkeypatch.setenv(AUTH_KEY_ENV, key)
        also()
        return result
    monkeypatch.setattr(svc, name, wrapper)


def _forging(monkeypatch, name):
    """The authorization's signature is replaced (a genuine refusal; Stage 5a reads the key successfully first)."""
    real = getattr(svc, name)

    def forged(*args, **kwargs):
        *rest, a = real(*args, **kwargs)
        return (*rest, TransitionAuthorization(a.claims_json, "forged-signature"))
    monkeypatch.setattr(svc, name, forged)


def _t8(c, monkeypatch):
    monkeypatch.setenv(gt.DELIVERY_SERVICE_KEY_ENV, SERVICE_KEY)
    principal = gt.delivery_service_principal(SERVICE_KEY)
    pending = next(d for d in c.state.open_escalations[0].deliveries if d.status == DeliveryStatus.PENDING)
    return lambda: svc.record_alert_delivery(c.store, principal, P, c.esc, Recipient(pending.recipient), True,
                                             external_alert_id="alert_test_1")


def test_pin_the_real_t9_and_t8_frame_chains(case, monkeypatch):
    c = case
    t8 = _t8(c, monkeypatch)

    def t9():
        return svc.record_medical_follow_up(c.store, {"id": DOC_A}, P, c.esc)

    def chain(fn):
        try:
            fn()
        except (svc.SigningUnavailable, TransitionNotAuthorized) as e:
            cause = e.__cause__ if isinstance(e, svc.SigningUnavailable) else e
            return type(e).__name__, _innermost(cause), svc._classify(cause)
        raise AssertionError("expected a refusal")
    config = ("SigningUnavailable", "_signing_key", svc.CONFIG)
    monkeypatch.setenv(AUTH_KEY_ENV, SHORT_AUTH_KEY)                                       # issuing
    assert chain(t9) == chain(t8) == config
    for name, fn in (("authorized_medical_follow_up", t9), ("authorized_alert_delivery", t8)):   # verifying
        monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
        with monkeypatch.context() as m:
            _break_key_after(m, name)
            assert chain(fn) == config
    monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)                                       # forged signature
    for name, fn in (("authorized_medical_follow_up", t9), ("authorized_alert_delivery", t8)):
        with monkeypatch.context() as m:
            _forging(m, name)
            assert chain(fn) == ("TransitionNotAuthorized", "verify_transition_authorization", svc.REFUSAL)
    assert gs.load_cycle_state(c.store, P) == c.state


# ---- route: configuration failures are 503, without detail
@pytest.mark.parametrize("setup", ["firestore without key", "31-character key", "broken before verification",
                                   "broken before verification + doctor switched"])
def test_a_signing_key_configuration_failure_is_503(case, monkeypatch, caplog, setup):
    c = case
    if setup == "firestore without key":
        _firestore_without_key(monkeypatch)
    elif setup == "31-character key":
        monkeypatch.setenv(AUTH_KEY_ENV, SHORT_AUTH_KEY)
    else:
        monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
        switch = (lambda: c.store.update("users", P, {"doctor_id": DOC_B})) if "switched" in setup else (lambda: None)
        _break_key_after(monkeypatch, "authorized_medical_follow_up", also=switch)
    dev_key = ga._development_key
    cycle_before = _cycle_rows(c.store)
    caplog.set_level("DEBUG")
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 503 and r.json() == UNAVAILABLE                  # also not 404 when the doctor switched
    assert _no_config_detail(r.text, caplog.text)
    assert ga._development_key is dev_key                                    # neither created nor replaced
    assert _cycle_rows(c.store) == cycle_before


def test_a_stripped_configuration_failure_is_a_generic_500_not_403_or_503(case, monkeypatch):
    c = case
    _firestore_without_key(monkeypatch)
    real = svc.authorized_medical_follow_up

    def stripped(*args, **kwargs):
        try:
            return real(*args, **kwargs)
        except TransitionNotAuthorized as exc:
            raise exc.with_traceback(None)
    monkeypatch.setattr(svc, "authorized_medical_follow_up", stripped)
    cycle_before = _cycle_rows(c.store)
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 500 and r.json() == INTERNAL and _no_config_detail(r.text)
    assert _cycle_rows(c.store) == cycle_before


def test_a_refusal_raised_outside_stage5a_is_a_generic_500(case, monkeypatch):
    c = case

    def impostor(*args, **kwargs):
        raise TransitionNotAuthorized(["not from Stage 5a"])
    monkeypatch.setattr(svc, "authorized_medical_follow_up", impostor)
    cycle_before = _cycle_rows(c.store)
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 500 and r.json() == INTERNAL and b"Stage 5a" not in r.content
    assert _cycle_rows(c.store) == cycle_before


# ---- route: unchanged behaviour with a valid configured key
def test_with_a_configured_key_genuine_refusals_stay_403_and_success_stays_200(case, monkeypatch):
    c = case
    monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
    before = _rows(c.store)
    with monkeypatch.context() as m:                                         # forged signature (key read OK first)
        _forging(m, "authorized_medical_follow_up")
        r = c.client.post(c.url, headers=c.doc_a)
        assert r.status_code == 403 and r.json() == NOT_PERMITTED
    with monkeypatch.context() as m:                                         # rotated to another VALID key
        _break_key_after(m, "authorized_medical_follow_up", key=OTHER_AUTH_KEY)
        r = c.client.post(c.url, headers=c.doc_a)
        assert r.status_code == 403 and r.json() == NOT_PERMITTED
    _assert_unchanged(c, before)
    monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
    assert c.client.post(c.url, headers=c.doc_a).status_code == 200


def test_with_a_configured_key_the_relationship_race_stays_404(case, monkeypatch):
    c = case
    monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
    cycle_before = _cycle_rows(c.store)
    _race(monkeypatch, lambda: c.store.update("users", P, {"doctor_id": DOC_B}))
    r = c.client.post(c.url, headers=c.doc_a)
    assert (r.status_code, r.content) == (404, NOT_FOUND)
    assert _cycle_rows(c.store) == cycle_before


# ---- T8 (in-process)
def test_t8_a_signing_key_failure_is_signing_unavailable(case, monkeypatch):
    c = case
    t8 = _t8(c, monkeypatch)
    _firestore_without_key(monkeypatch)
    before = _rows(c.store)
    with pytest.raises(svc.SigningUnavailable) as e:
        t8()
    assert _no_config_detail(str(e.value), repr(e.value))
    _assert_unchanged(c, before)


def test_t8_genuine_and_unclassifiable_refusals_are_re_raised_unchanged(case, monkeypatch):
    c = case
    t8 = _t8(c, monkeypatch)
    monkeypatch.setenv(AUTH_KEY_ENV, VALID_AUTH_KEY)
    before = _rows(c.store)
    with monkeypatch.context() as m:
        _forging(m, "authorized_alert_delivery")
        with pytest.raises(TransitionNotAuthorized) as e:
            t8()
        assert type(e.value) is TransitionNotAuthorized and svc._classify(e.value) == svc.REFUSAL
    impostor = TransitionNotAuthorized(["not from Stage 5a"])
    with monkeypatch.context() as m:
        def raise_impostor(*args, **kwargs):
            raise impostor
        m.setattr(svc, "authorized_alert_delivery", raise_impostor)
        with pytest.raises(TransitionNotAuthorized) as e:
            t8()
        assert e.value is impostor                                          # not converted to SigningUnavailable
    _assert_unchanged(c, before)
    saved, sent_now = t8()                                                  # valid key: the delivery is saved
    assert sent_now and saved.revision == c.state.revision + 1


# ------------------------------------------------------------------ message-free logging (500 / 503)
import inspect                                                                   # noqa: E402
import logging                                                                   # noqa: E402

SENTINELS = ("SENTINEL-MESSAGE", "SENTINEL-CAUSE", "glucose 38", P, DOC_A, AUTH_KEY_ENV, FIRESTORE_ENV, "firestore")


def _gmp_records(caplog):
    return [r for r in caplog.records if r.name == gmp_router.log.name]


def _assert_message_free(record):
    text = record.getMessage()
    assert record.exc_info is None and record.exc_text is None and record.stack_info is None   # no traceback
    assert not any(s.lower() in text.lower() for s in SENTINELS), text
    assert "/" not in text and "\\" not in text, text                                         # no full paths
    return text


def test_an_unexpected_500_logs_only_types_and_the_raise_site(case, monkeypatch, caplog):
    site = {}

    def broken(*args, **kwargs):
        try:
            raise ValueError(f"SENTINEL-CAUSE {AUTH_KEY_ENV}={VALID_AUTH_KEY}")
        except ValueError as cause:
            site["line"] = inspect.currentframe().f_lineno + 1
            raise RuntimeError(f"SENTINEL-MESSAGE glucose 38 mg/dL for patient {P}") from cause
    monkeypatch.setattr(svc, "record_medical_follow_up", broken)
    caplog.set_level(logging.DEBUG)
    r = case.client.post(case.url, headers=case.doc_a)
    assert r.status_code == 500 and r.json() == INTERNAL
    records = _gmp_records(caplog)
    assert [rec.levelno for rec in records] == [logging.ERROR]
    text = _assert_message_free(records[0])
    assert text == ("GMP request failed unexpectedly: RuntimeError <- ValueError raised at "
                    f"test_gmp_stage5b.py:{site['line']} in broken")
    assert VALID_AUTH_KEY not in caplog.text and "SENTINEL" not in caplog.text


def test_an_unknown_origin_500_log_has_no_configuration_detail(case, monkeypatch, caplog):
    c = case
    _firestore_without_key(monkeypatch)
    real = svc.authorized_medical_follow_up

    def stripped(*args, **kwargs):
        try:
            return real(*args, **kwargs)
        except TransitionNotAuthorized as exc:
            raise exc.with_traceback(None)
    monkeypatch.setattr(svc, "authorized_medical_follow_up", stripped)
    caplog.set_level(logging.DEBUG)
    r = c.client.post(c.url, headers=c.doc_a)
    assert r.status_code == 500 and r.json() == INTERNAL
    records = _gmp_records(caplog)
    assert [rec.levelno for rec in records] == [logging.ERROR]
    text = _assert_message_free(records[0])
    assert text.startswith("GMP request failed unexpectedly: UnclassifiedRefusal <- TransitionNotAuthorized "
                           "raised at service.py:") and text.endswith(" in record_medical_follow_up")
    assert _no_config_detail(caplog.text) and "Traceback" not in caplog.text


def test_a_503_logs_only_the_exception_type(case, monkeypatch, caplog):
    monkeypatch.setenv(AUTH_KEY_ENV, SHORT_AUTH_KEY)
    caplog.set_level(logging.DEBUG)
    r = case.client.post(case.url, headers=case.doc_a)
    assert r.status_code == 503 and r.json() == UNAVAILABLE
    records = _gmp_records(caplog)
    assert [(rec.levelno, _assert_message_free(rec)) for rec in records] == [
        (logging.WARNING, "GMP request: service unavailable: SigningUnavailable")]


def _chain(*names):
    """Exceptions linked by __cause__ (first <- second <- ...)."""
    excs = [type(n, (Exception,), {})(f"SENTINEL-MESSAGE {n}") for n in names]
    for outer, inner in zip(excs, excs[1:]):
        outer.__cause__ = inner
    return excs


def test_the_type_chain_is_bounded_cycle_safe_and_names_only():
    a, b = _chain("Outer", "Inner")
    assert gmp_router._type_chain(a) == "Outer <- Inner"
    b.__cause__ = a                                                          # a cycle
    assert gmp_router._type_chain(a) == "Outer <- Inner <- (cycle)"
    a.__cause__ = a                                                          # a self-cycle
    assert gmp_router._type_chain(a) == "Outer <- (cycle)"
    long = _chain(*[f"E{i}" for i in range(12)])
    assert gmp_router._type_chain(long[0]) == "E0 <- E1 <- E2 <- E3 <- E4 <- ..."
    ctx = ValueError("SENTINEL-MESSAGE")
    ctx.__context__ = KeyError("SENTINEL-CAUSE")
    assert gmp_router._type_chain(ctx) == "ValueError <- KeyError"
    ctx.__suppress_context__ = True                                          # `raise ... from None`
    assert gmp_router._type_chain(ctx) == "ValueError"
    assert "SENTINEL" not in gmp_router._type_chain(long[0])
    assert gmp_router._raise_site(ValueError("never raised")) == ("unknown", 0, "unknown")
