"""GMP meal-plan backend: authentication, isolation, idempotency, snapshots, generation, independent validation,
storage and commit, retrieval, replacement, history, glucose-triggered regeneration, temporary hold and doctor
clearance. Uses SYNTHETIC fixtures and TEST DOUBLES (tests/gmp_meal_plan_fixtures.py)."""
from __future__ import annotations

from datetime import timedelta

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

from fastapi.testclient import TestClient  # noqa: E402

import gmp_meal_plan_fixtures as fx  # noqa: E402
from app.gmp.meal_plans import lifecycle, orchestrator, plan_store, service_auth  # noqa: E402
from app.gmp.meal_plans.state import GlucoseEvent  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402
from app.store import CreateNotApplied  # noqa: E402

SECRET = "test-service-secret-test-service-secret-42"
A, B = "patientA", "patientB"


@pytest.fixture
def env(store, monkeypatch):
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", SECRET)
    source = fx.FakeSource()
    source.bundles = {A: fx.bundle(A), B: fx.bundle(B)}
    authority = fx.FakeAuthority({"doctor1": [A]})
    clock = {"now": fx.NOW}
    app.dependency_overrides.update({
        r.get_token_verifier: lambda: fx.FakeVerifier(), r.get_data_source: lambda: source,
        r.get_doctor_authority: lambda: authority, r.get_engine_config: fx.engine,
        r.get_clock: lambda: (lambda: clock["now"])})
    yield {"client": TestClient(app), "source": source, "store": store, "clock": clock}


def H(uid):
    return {"Authorization": f"Bearer tok-{uid}"}


def body(rid="req-000001", duration=7, start=fx.START):
    return {"request_id": rid, "duration_days": duration, "start_date": start.isoformat(),
            "time_zone": "Asia/Bahrain"}


def make_plan(env, uid=A, rid="req-000001", duration=7):
    res = env["client"].post("/gmp/meal-plans", json=body(rid, duration), headers=H(uid))
    assert res.status_code == 201, res.text
    return res.json()["plan"]


def tick(env, minutes=1):
    env["clock"]["now"] += timedelta(minutes=minutes)
    return env["clock"]["now"]


def event(env, eid, classification, uid=A, with_bundle=True, measured=None):
    """Deliver one authoritative classification; the clock moves on one minute per delivery and the reading is
    measured 10 s before delivery unless ``measured`` says otherwise."""
    now = tick(env)
    measured = measured or now - timedelta(seconds=10)
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=uid,
                                          purpose="gmp.glucose_event", secret=SECRET)
    payload = {"event": {"event_id": eid, "patient_id": uid, "reading_id": f"rd-{eid}",
                         "measured_at": measured.isoformat(), "classification": classification,
                         "classification_source": "TEST authoritative classifier"},
               "bundle": fx.bundle(uid).model_dump(mode="json") if with_bundle else None}
    return env["client"].post("/gmp/internal/glucose-events", json=payload,
                              headers={"X-DMS-Service-Assertion": token})


def state(env, uid=A):
    return plan_store.load_state(env["store"], uid)


# ------------------------------------------------------------------------------------------- authentication
def test_requests_need_a_valid_firebase_token(env):
    c = env["client"]
    assert c.post("/gmp/meal-plans", json=body()).status_code == 401
    assert c.post("/gmp/meal-plans", json=body(), headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/gmp/meal-plans/active").status_code == 401


def test_unconfigured_firebase_verification_answers_503(env):
    from app.gmp.meal_plans.identity import FirebaseTokenVerifier
    app.dependency_overrides[r.get_token_verifier] = lambda: FirebaseTokenVerifier(project_id="")
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 503


# ------------------------------------------------------------ Firebase ID-token verification (real logic, local key)
def _keypair():
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-securetoken")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(dt.datetime(2020, 1, 1)).not_valid_after(dt.datetime(2040, 1, 1))
            .sign(key, hashes.SHA256()))
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    return pem_key, cert.public_bytes(serialization.Encoding.PEM).decode()


KEY, CERT = _keypair()
PROJECT = "test-project"


def _token(**over):
    import time as _t

    import jwt as _jwt
    now = int(_t.time())
    claims = {"aud": PROJECT, "iss": f"https://securetoken.google.com/{PROJECT}", "sub": "uid-123", "iat": now - 10,
              "exp": now + 600, "auth_time": now - 20}
    claims.update(over.pop("claims", {}))
    headers = {"kid": over.pop("kid", "k1")}
    return _jwt.encode(claims, KEY, algorithm="RS256", headers=headers)


def _verifier():
    from app.gmp.meal_plans.identity import FirebaseTokenVerifier
    return FirebaseTokenVerifier(PROJECT, cert_source=lambda: ({"k1": CERT}, 3600.0))


def test_firebase_verifier_accepts_a_valid_token():
    v = _verifier().verify(_token())
    assert v.uid == "uid-123"


@pytest.mark.parametrize("bad", [
    {"claims": {"aud": "other-project"}}, {"claims": {"iss": "https://securetoken.google.com/other"}},
    {"claims": {"exp": 1000, "iat": 900}}, {"kid": "unknown"}, {"claims": {"sub": ""}},
    {"claims": {"iat": 4_000_000_000, "exp": 4_000_000_600}}])
def test_firebase_verifier_refuses_bad_tokens(bad):
    from app.gmp.meal_plans.identity import InvalidIdentity
    with pytest.raises(InvalidIdentity):
        _verifier().verify(_token(**bad))


def test_firebase_verifier_refuses_symmetric_algorithms_and_garbage():
    import jwt as _jwt

    from app.gmp.meal_plans.identity import InvalidIdentity
    forged = _jwt.encode({"sub": "uid-123", "aud": PROJECT}, "x" * 40, algorithm="HS256", headers={"kid": "k1"})
    for tok in (forged, "not-a-token", ""):
        with pytest.raises(InvalidIdentity):
            _verifier().verify(tok)


# --------------------------------------------------------------------------------------- generation + visibility
@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_valid_bundle_gives_a_stored_visible_validated_plan(env, duration):
    plan = make_plan(env, duration=duration)
    assert plan["validation"]["passed"] and len(plan["days"]) == duration
    act = env["client"].get("/gmp/meal-plans/active", headers=H(A)).json()
    assert act["plan"]["plan_id"] == plan["plan_id"] and act["version"]["status"] == "active"
    st = state(env)
    assert st.active_plan_id == plan["plan_id"] and len(st.versions) == 1
    snap = plan_store.load_snapshot(env["store"], plan["metadata"]["snapshot_id"])
    assert snap is not None and snap.bundle_sha256 == plan["metadata"]["snapshot_sha256"]
    days = env["store"].query(plan_store.DAYS, [("plan_id", "==", plan["plan_id"])])
    assert len(days) == duration                           # one document per day


def test_patient_isolation(env):
    plan = make_plan(env, A)
    c = env["client"]
    assert c.get(f"/gmp/meal-plans/{plan['plan_id']}", headers=H(B)).status_code == 404
    assert c.get("/gmp/meal-plans/active", headers=H(B)).status_code == 404
    assert c.get("/gmp/meal-plans/history", headers=H(B)).json()["versions"] == []


def test_request_idempotency_and_conflict(env):
    plan = make_plan(env)
    c = env["client"]
    again = c.post("/gmp/meal-plans", json=body(), headers=H(A))
    assert again.status_code == 200 and again.json()["plan"]["plan_id"] == plan["plan_id"]
    assert len(state(env).versions) == 1 and env["source"].calls == 1          # not regenerated
    clash = c.post("/gmp/meal-plans", json=body(duration=14), headers=H(A))
    assert clash.status_code == 409


def test_missing_allergy_information_is_refused_and_nothing_is_visible(env):
    env["source"].bundles[A] = fx.bundle(A, allergies="unknown")
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.status_code == 200 and res.json()["status"] == "refused"
    assert res.json()["refusal"]["reasons"][0]["code"] == "allergy_information_missing"
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 404


def test_missing_targets_are_refused(env):
    env["source"].bundles[A] = fx.bundle(A, with_targets=False)
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.json()["refusal"]["reasons"][0]["code"] == "targets_missing"


def test_production_configuration_refuses_because_nothing_is_approved(env):
    app.dependency_overrides[r.get_engine_config] = lambda: orchestrator.EngineConfig(
        data_use="production", catalogue=None, registry=None, policy=None)
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.json()["refusal"]["reasons"][0]["code"] == "policy_not_approved"


def test_source_unavailable_is_retryable_and_changes_nothing(env):
    env["source"].unavailable = True
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.status_code == 503 and res.json()["status"] == "retry_later"
    assert state(env) is None
    env["source"].unavailable = False
    assert env["client"].post("/gmp/meal-plans", json=body(), headers=H(A)).status_code == 201


def test_start_date_in_the_past_is_refused(env):
    res = env["client"].post("/gmp/meal-plans", json=body(start=fx.NOW.date().replace(day=1)), headers=H(A))
    assert res.status_code == 422


def test_failed_independent_validation_is_never_visible(env, monkeypatch):
    real = orchestrator.ml().validator.verify_meal_plan

    def broken(plan, **kw):
        rep = real(plan, **kw)
        checks = list(rep.checks)
        checks[0] = checks[0].model_copy(update={"passed": False, "failures": 1, "detail": "test failure"})
        C = orchestrator.ml().contracts
        return C.ValidationReport(validator_version=rep.validator_version, validated_at=rep.validated_at,
                                  plan_content_sha256=rep.plan_content_sha256, passed=False, checks=tuple(checks))
    monkeypatch.setattr(orchestrator.ml().validator, "verify_meal_plan", broken)
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.json()["status"] == "refused" and res.json()["refusal"]["stage"] == "validation"
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 404


def test_storage_failure_keeps_the_previous_active_plan(env, monkeypatch):
    first = make_plan(env)
    real_create = env["store"].create

    def failing(coll, doc_id, data):
        if coll == plan_store.STATES:
            raise CreateNotApplied("test: commit refused")
        return real_create(coll, doc_id, data)
    monkeypatch.setattr(env["store"], "create", failing)
    res = env["client"].post("/gmp/meal-plans", json=body("req-000002"), headers=H(A))
    assert res.status_code == 503
    monkeypatch.setattr(env["store"], "create", real_create)
    assert state(env).active_plan_id == first["plan_id"] and len(state(env).versions) == 1


def test_staged_but_uncommitted_plan_is_never_visible(env):
    make_plan(env)
    st = state(env)
    plan = plan_store.load_plan(env["store"], st.active_plan_id, A)
    other = plan.model_copy(update={"plan_id": "mp-uncommitted-1"})
    C = orchestrator.ml().contracts
    other = C.MealPlan.model_validate({**other.model_dump(mode="json"),
                                       "validation": {**plan.validation.model_dump(mode="json"),
                                                      "plan_content_sha256": other.content_sha256()}})
    plan_store.stage_plan(env["store"], other)
    assert env["client"].get("/gmp/meal-plans/mp-uncommitted-1", headers=H(A)).status_code == 404


def test_a_missing_day_document_makes_the_plan_unreadable_never_partial(env):
    plan = make_plan(env)
    env["store"].delete(plan_store.DAYS, f"{plan['plan_id']}_003")
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 503


def test_replacement_supersedes_and_keeps_history(env):
    p1 = make_plan(env, rid="req-000001")
    p2 = make_plan(env, rid="req-000002", duration=14)
    st = state(env)
    assert st.active_plan_id == p2["plan_id"]
    assert [(v.plan_id, v.status) for v in st.versions] == [(p1["plan_id"], "superseded"), (p2["plan_id"], "active")]
    assert st.versions[0].superseded_by == p2["plan_id"]
    hist = env["client"].get("/gmp/meal-plans/history", headers=H(A)).json()
    assert [v["plan_id"] for v in hist["versions"]] == [p2["plan_id"], p1["plan_id"]]
    old = env["client"].get(f"/gmp/meal-plans/{p1['plan_id']}", headers=H(A)).json()
    assert old["status"] == "superseded" and old["plan"]["plan_id"] == p1["plan_id"]


# ------------------------------------------------------------------------------------------- glucose lifecycle
# Semantics (lifecycle.py): an episode's ONE clinical attempt starts pending; only a clinical outcome completes it;
# technical failures release it; "still critical" = critical reading MEASURED after the attempt completed.
def run_endpoint(env, uid=A):
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=uid,
                                          purpose="gmp.regeneration_retry", secret=SECRET)
    return env["client"].post("/gmp/internal/regenerations/run", json={"patient_uid": uid},
                              headers={"X-DMS-Service-Assertion": token})


def ep(env):
    return state(env).episodes[-1]


def test_controlled_abnormal_reading_keeps_normal_operation(env):
    p1 = make_plan(env)
    res = event(env, "ev-1", "abnormal_controlled")
    assert res.status_code == 202 and res.json()["action"] == "recorded" and res.json()["regeneration"] is None
    st = state(env)
    assert st.active_plan_id == p1["plan_id"] and st.active_hold is None and st.open_episode is None
    assert make_plan(env, rid="req-000002")             # generation continues


def test_first_critical_event_is_accepted_fast_and_regenerates_once_atomically(env):
    p1 = make_plan(env)
    res = event(env, "ev-crit-1", "critical")
    assert res.status_code == 202 and res.json() == {"status": "accepted", "action": "episode_opened",
                                                     "regeneration": "scheduled"}
    st = state(env)                                       # the background attempt has run
    assert [v.status for v in st.versions] == ["superseded", "active"] and st.active_plan_id != p1["plan_id"]
    assert st.versions[1].trigger == "critical_glucose_regeneration"
    e = ep(env)
    assert e.regeneration == "succeeded" and e.completed_at is not None and e.technical_failures == 0


def test_duplicate_delivery_never_causes_another_attempt(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    for _ in range(3):
        dup = event(env, "ev-crit-1", "critical")
        assert dup.json()["action"] == "duplicate" and dup.json()["regeneration"] is None
    assert len(state(env).versions) == 2


def test_still_critical_after_the_attempt_sets_a_hold_and_blocks_generation(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    held = event(env, "ev-crit-2", "critical")                 # measured after the attempt completed
    assert held.json()["action"] == "hold_set"
    st = state(env)
    assert st.active_hold is not None and st.active_hold.critical_event_id == "ev-crit-2"
    assert len(st.versions) == 2 and st.active_plan_id is not None        # plan and history kept
    blocked = env["client"].post("/gmp/meal-plans", json=body("req-000003"), headers=H(A))
    assert blocked.status_code == 409 and blocked.json()["status"] == "on_hold"
    third = event(env, "ev-crit-3", "critical")
    assert third.json()["action"] == "recorded_during_hold" and len(state(env).versions) == 2
    assert run_endpoint(env).json()["action"] == "nothing_to_run"           # no third plan during a hold
    status = env["client"].get("/gmp/meal-plans/status", headers=H(A)).json()
    assert status["doctor_evaluation_required"] is True


def test_a_late_reading_measured_before_the_attempt_completed_decides_nothing(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    completed = ep(env).completed_at
    late = event(env, "ev-crit-late", "critical", measured=completed - timedelta(minutes=5))
    assert late.json()["action"] == "late_reading" and state(env).active_hold is None


def test_non_critical_reading_after_the_attempt_closes_the_episode(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    assert event(env, "ev-ok-1", "abnormal_controlled").json()["action"] == "episode_resolved"
    assert state(env).open_episode is None and ep(env).status == "resolved"
    assert event(env, "ev-crit-9", "critical").json()["action"] == "episode_opened"   # new episode, own attempt
    assert len(state(env).versions) == 3 and len(state(env).episodes) == 2


def test_non_critical_reading_while_the_attempt_is_owed_keeps_the_episode_open(env, monkeypatch):
    make_plan(env)
    _fail_staging_once(monkeypatch)
    event(env, "ev-crit-1", "critical")
    assert ep(env).regeneration == "pending"                                   # technical failure released it
    assert event(env, "ev-ok-1", "normal").json()["action"] == "recorded"
    assert state(env).open_episode is not None


def test_doctor_clearance_releases_the_hold_and_generation_resumes(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical")
    event(env, "ev-crit-2", "critical")
    c = env["client"]
    unlinked = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-1"},
                      headers=H("doctor2"))
    assert unlinked.status_code == 403 and state(env).active_hold is not None
    ok = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-2027-01-03"},
                headers=H("doctor1"))
    assert ok.status_code == 200
    hold = state(env).holds[-1]
    assert (hold.status, hold.cleared_by, hold.decision_reference) == ("cleared", "doctor1", "consult-2027-01-03")
    assert hold.cleared_at is not None and state(env).active_hold is None and ep(env).status == "cleared"
    assert make_plan(env, rid="req-000009")
    again = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "x-1"},
                   headers=H("doctor1"))
    assert again.status_code == 409                       # nothing to clear


def test_clinical_refusal_completes_the_attempt_and_keeps_the_active_plan(env):
    p1 = make_plan(env)
    app.dependency_overrides[r.get_engine_config] = lambda: orchestrator.EngineConfig(
        data_use="synthetic_test", catalogue=None, registry=None, policy=None)
    event(env, "ev-crit-1", "critical")
    st = state(env)
    assert st.active_plan_id == p1["plan_id"] and ep(env).regeneration == "refused"
    assert event(env, "ev-crit-2", "critical").json()["action"] == "hold_set"


def _fail_staging_once(monkeypatch, times=1):
    real = plan_store.stage_plan
    calls = {"n": 0}

    def flaky(store, plan):
        calls["n"] += 1
        if calls["n"] <= times:
            raise CreateNotApplied("test: transient storage failure")
        return real(store, plan)
    monkeypatch.setattr(plan_store, "stage_plan", flaky)
    return calls


def test_a_technical_failure_does_not_consume_the_clinical_attempt(env, monkeypatch):
    p1 = make_plan(env)
    _fail_staging_once(monkeypatch)
    event(env, "ev-crit-1", "critical")
    e = ep(env)
    assert e.regeneration == "pending" and e.technical_failures == 1 and e.completed_at is None
    assert state(env).active_plan_id == p1["plan_id"]                         # old plan untouched
    tick(env)
    res = run_endpoint(env)                                                    # scheduler retry
    assert res.status_code == 200 and res.json()["action"] == "regenerated"
    assert [v.status for v in state(env).versions] == ["superseded", "active"]  # exactly ONE regeneration
    assert run_endpoint(env).json()["action"] == "nothing_to_run"


def test_a_redelivered_or_new_event_retries_an_owed_attempt_without_a_hold(env, monkeypatch):
    make_plan(env)
    _fail_staging_once(monkeypatch)
    event(env, "ev-crit-1", "critical")
    assert ep(env).regeneration == "pending"
    res = event(env, "ev-crit-2", "critical")                 # attempt not completed -> no hold, retried
    assert res.json() == {"status": "accepted", "action": "already_regenerating", "regeneration": "scheduled"}
    assert ep(env).regeneration == "succeeded" and state(env).active_hold is None
    assert len(state(env).versions) == 2


def test_exhausted_technical_failures_fail_safe(env, monkeypatch):
    make_plan(env)
    _fail_staging_once(monkeypatch, times=lifecycle.MAX_TECHNICAL_FAILURES)
    event(env, "ev-crit-1", "critical")
    for _ in range(lifecycle.MAX_TECHNICAL_FAILURES - 1):
        tick(env)
        run_endpoint(env)
    e = ep(env)
    assert e.regeneration == "technical_failure_exhausted" and e.completed_at is not None
    assert len(state(env).versions) == 1
    assert event(env, "ev-crit-2", "critical").json()["action"] == "hold_set"


def test_event_without_patient_data_waits_for_data_instead_of_consuming_the_attempt(env):
    make_plan(env)
    event(env, "ev-crit-1", "critical", with_bundle=False)
    assert ep(env).regeneration == "pending" and ep(env).last_technical_error
    res = event(env, "ev-crit-2", "critical")                 # next delivery carries the bundle
    assert res.json()["action"] == "already_regenerating" and res.json()["regeneration"] == "scheduled"
    assert ep(env).regeneration == "succeeded" and len(state(env).versions) == 2


def test_a_live_claim_blocks_other_workers_and_an_expired_claim_is_taken_over(env):
    make_plan(env)
    # open the episode without running it (record only)
    orchestrator.record_glucose_event(env["store"], event=_ev("ev-crit-1"), bundle=fx.bundle(A), now=tick(env))
    st = state(env)
    claimed = lifecycle.claim_attempt(st, st.open_episode.episode_id, "claim-other-worker", fx.NOW + timedelta(hours=1))
    plan_store.commit_state(env["store"], st, claimed)
    env["clock"]["now"] = fx.NOW + timedelta(hours=1, minutes=1)        # lease still live
    assert run_endpoint(env).json()["action"] == "nothing_to_run"
    env["clock"]["now"] = fx.NOW + timedelta(hours=2)                    # lease expired (worker crashed)
    assert run_endpoint(env).json()["action"] == "regenerated"
    assert len(state(env).versions) == 2


def test_concurrent_events_and_claims_allow_exactly_one_attempt(env):
    make_plan(env)
    st = state(env)
    s1, a1 = lifecycle.on_glucose_event(st, _ev("c1"), fx.NOW)
    s2, a2 = lifecycle.on_glucose_event(st, _ev("c2"), fx.NOW)        # both computed from the same revision
    assert a1 == a2 == "episode_opened"
    plan_store.commit_state(env["store"], st, s1)
    with pytest.raises(plan_store.StateConflict):                        # the loser cannot commit
        plan_store.commit_state(env["store"], st, s2)
    _, a3 = lifecycle.on_glucose_event(state(env), _ev("c2"), fx.NOW)     # reloaded: same episode
    assert a3 == "already_regenerating"
    base = state(env)
    eid = base.open_episode.episode_id
    c1 = lifecycle.claim_attempt(base, eid, "claim-1", fx.NOW)
    c2 = lifecycle.claim_attempt(base, eid, "claim-2", fx.NOW)
    plan_store.commit_state(env["store"], base, c1)
    with pytest.raises(plan_store.StateConflict):
        plan_store.commit_state(env["store"], base, c2)
    with pytest.raises(lifecycle.LifecycleError):                        # reloaded: claimed by claim-1
        lifecycle.claim_attempt(state(env), eid, "claim-2", fx.NOW)
    with pytest.raises(lifecycle.LifecycleError):                        # only the claim owner completes it
        lifecycle.complete_attempt(state(env), eid, "claim-2", "refused", fx.NOW)


def test_critical_without_active_plan_records_not_applicable(env):
    res = event(env, "ev-crit-1", "critical")
    assert res.json()["action"] == "episode_opened"
    assert ep(env).regeneration == "not_applicable"


def _ev(eid, classification="critical", measured=None):
    return GlucoseEvent(event_id=eid, patient_id=A, reading_id=f"r-{eid}", measured_at=measured or fx.NOW,
                        classification=classification, classification_source="TEST")


def test_glucose_events_need_a_valid_service_assertion(env, monkeypatch):
    c = env["client"]
    payload = {"event": {"event_id": "e1", "patient_id": A, "reading_id": "r1", "measured_at": "2027-01-03T08:00:00Z",
                         "classification": "normal", "classification_source": "TEST"}}
    assert c.post("/gmp/internal/glucose-events", json=payload).status_code == 401
    wrong = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.patient_bundle", secret=SECRET)
    assert c.post("/gmp/internal/glucose-events", json=payload,
                  headers={"X-DMS-Service-Assertion": wrong}).status_code == 401
    other = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=B,
                                          purpose="gmp.glucose_event", secret=SECRET)
    assert c.post("/gmp/internal/glucose-events", json=payload,
                  headers={"X-DMS-Service-Assertion": other}).status_code == 401
    reflected = service_auth.encode_assertion(issuer=service_auth.GMP, audience=service_auth.SYSTEM, subject=A,
                                              purpose="gmp.glucose_event", secret=SECRET)
    assert c.post("/gmp/internal/glucose-events", json=payload,
                  headers={"X-DMS-Service-Assertion": reflected}).status_code == 401
    retry_purpose = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                                  purpose="gmp.glucose_event", secret=SECRET)
    assert c.post("/gmp/internal/regenerations/run", json={"patient_uid": A},
                  headers={"X-DMS-Service-Assertion": retry_purpose}).status_code == 401
    monkeypatch.delenv("DMS_GMP_SERVICE_SECRET")
    assert c.post("/gmp/internal/glucose-events", json=payload,
                  headers={"X-DMS-Service-Assertion": wrong}).status_code == 503


def test_service_assertion_replay_is_refused_durably_across_restarts(env):
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.glucose_event", secret=SECRET)
    payload = {"event": {"event_id": "e-replay", "patient_id": A, "reading_id": "r1",
                         "measured_at": "2027-01-03T08:00:00Z", "classification": "normal",
                         "classification_source": "TEST"}}
    h = {"X-DMS-Service-Assertion": token}
    assert env["client"].post("/gmp/internal/glucose-events", json=payload, headers=h).status_code == 202
    assert env["client"].post("/gmp/internal/glucose-events", json=payload, headers=h).status_code == 401
    restarted = TestClient(app)                                  # a new client / guard instance, same durable store
    assert restarted.post("/gmp/internal/glucose-events", json=payload, headers=h).status_code == 401
    g1, g2 = plan_store.StoreReplayGuard(env["store"]), plan_store.StoreReplayGuard(env["store"])
    assert g1.accept("jti-x", 0, 0) is True and g2.accept("jti-x", 0, 0) is False


def test_replay_check_fails_closed_when_storage_is_unavailable(env, monkeypatch):
    def broken(*a, **k):
        raise CreateNotApplied("test: store down")
    monkeypatch.setattr(env["store"], "create", broken)
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.glucose_event", secret=SECRET)
    payload = {"event": {"event_id": "e-x", "patient_id": A, "reading_id": "r1",
                         "measured_at": "2027-01-03T08:00:00Z", "classification": "critical",
                         "classification_source": "TEST"}}
    res = env["client"].post("/gmp/internal/glucose-events", json=payload, headers={"X-DMS-Service-Assertion": token})
    assert res.status_code == 503 and state(env) is None


def test_event_ledger_detects_duplicates_beyond_the_in_state_window(env):
    make_plan(env)
    plan_store.record_event(env["store"], A, "very-old-event", "recorded", fx.NOW)
    res = event(env, "very-old-event", "critical")
    assert res.json()["action"] == "duplicate" and state(env).open_episode is None


# ------------------------------------------------------------------------------------- retry / idempotency
def test_retry_after_a_commit_failure_succeeds_with_one_committed_plan(env, monkeypatch):
    real = env["store"].create

    def failing(coll, doc_id, data):
        if coll == plan_store.STATES:
            raise CreateNotApplied("test: commit refused")
        return real(coll, doc_id, data)
    monkeypatch.setattr(env["store"], "create", failing)
    assert env["client"].post("/gmp/meal-plans", json=body(), headers=H(A)).status_code == 503
    monkeypatch.setattr(env["store"], "create", real)
    tick(env)                                                    # a later retry (different created_at)
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.status_code == 201, res.text
    assert len(state(env).versions) == 1


def test_lost_outcome_record_is_recovered_from_the_committed_state(env, monkeypatch):
    real = plan_store.put_request_record
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise CreateNotApplied("test: record write failed")
        return real(*a, **k)
    monkeypatch.setattr(plan_store, "put_request_record", flaky)
    first = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert first.status_code == 201
    again = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert again.status_code == 200 and again.json()["plan"]["plan_id"] == first.json()["plan"]["plan_id"]
    assert len(state(env).versions) == 1


def test_state_never_holds_two_plans_for_one_request_or_two_active_plans(env):
    make_plan(env)
    st = state(env)
    v = st.versions[0].model_dump(mode="json")
    for second in ({**v, "plan_id": "mp-x", "version_number": 2},                       # two active
                   {**v, "plan_id": "mp-y", "version_number": 2, "status": "superseded",
                    "superseded_at": v["activated_at"], "superseded_by": "mp-x"}):     # same request id twice
        with pytest.raises(ValueError):
            type(st).model_validate({**st.model_dump(mode="json"), "versions": [v, second]})


def test_the_running_service_only_builds_production_configurations():
    cfg = orchestrator.production_engine_config()
    assert cfg.data_use == "production" and cfg.policy is None and cfg.registry is None


def test_firebase_verifier_requires_auth_time_and_throttles_unknown_key_refetches():
    from app.gmp.meal_plans.identity import FirebaseTokenVerifier, InvalidIdentity
    with pytest.raises(InvalidIdentity):
        _verifier().verify(_token(claims={"auth_time": None}))
    fetches = {"n": 0}

    def source():
        fetches["n"] += 1
        return {"k1": CERT}, 3600.0
    v = FirebaseTokenVerifier(PROJECT, cert_source=source)
    v.verify(_token())
    for _ in range(20):
        with pytest.raises(InvalidIdentity):
            v.verify(_token(kid=f"made-up-{_}"))
    assert fetches["n"] == 1


def test_invalid_food_data_is_refused_end_to_end(env):
    """Integration scenario 4: every catalogue food unusable -> refusal, nothing stored as a plan."""
    cat = fx.catalogue()
    bad = {ref: food.model_copy(update={"usable": False, "unusable_reasons": ("test_invalid_food_data",)})
           for ref, food in cat.foods.items()}
    broken = cat.model_copy(update={"foods": bad})
    app.dependency_overrides[r.get_engine_config] = lambda: orchestrator.EngineConfig(
        data_use="synthetic_test", catalogue=broken, registry=fx.registry(), policy=fx.policy())
    res = env["client"].post("/gmp/meal-plans", json=body(), headers=H(A))
    assert res.json()["status"] == "refused"
    assert res.json()["refusal"]["reasons"][0]["code"] == "no_candidate_for_slot"
    assert any(e["reason_code"] == "template_food_unusable" for e in res.json()["refusal"]["exclusions_summary"])
    assert env["client"].get("/gmp/meal-plans/active", headers=H(A)).status_code == 404


def test_read_endpoints_answer_503_when_the_store_cannot_be_read(env, monkeypatch):
    """Regression (found on the Firestore emulator): a store read failure escaped the read routes as a 500."""
    from app.store import StoreReadFailed
    make_plan(env)

    def down(*a, **k):
        raise StoreReadFailed("test: store unreadable")
    monkeypatch.setattr(env["store"], "query", down)
    for path in ("/gmp/meal-plans/active", "/gmp/meal-plans/history", "/gmp/meal-plans/status",
                 "/gmp/meal-plans/mp-anything"):
        assert env["client"].get(path, headers=H(A)).status_code == 503, path
