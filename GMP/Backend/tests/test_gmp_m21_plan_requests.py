"""GMP M2.1: plan-request outcomes (limitation #2; findings F1 / F2 of the M2.0 audit).

F1  storage.start_plan returns PLAN_LIMIT_REACHED / MISSING_INFORMATION_REQUIRED BEFORE the plan builder is called or a
    plan document is read or written; any other refusal fails closed (CycleError) without reaching the builder.
F2  GET /gmp/me/plan-eligibility reports the request outcome and ONE next step per outcome - never derived from
    CycleState.status, so a fail-closed legacy cycle is 'plan_limit_reached' + 'doctor_review_required'.
The eligibility route is read-only (not even a first cycle state is written) and patient-only. Limitation #3: P2 after
insufficient data stays MISSING_INFORMATION_REQUIRED everywhere.
"""
import logging
from collections import deque

import pytest
from pydantic import ValidationError

from app.config import now as server_now
from app.gmp import plan_requests as pr
from app.gmp import storage as gs
from app.gmp.contracts.cycle import (ESCALATED, MAX_PLANS_PER_CYCLE, CycleError, CycleStatus, PlanRequestDecision,
                                     RequestOutcome, check_plan_request, new_cycle_state)
from app.gmp.contracts.plan import PlanKind
from app.gmp.plan_requests import EligibilityNextStep as Step
from app.security import issue_token
from conftest import auth, register
from gmp_trust_helpers import seed_relationships
from test_gmp_m1_two_plan_lifecycle import P, T0, _build, _stored_critical, _successors, legacy, start, upgraded

URL = "/gmp/me/plan-eligibility"
FIELDS = {"outcome", "allowed", "next_step", "plan_kind", "sequence_in_cycle", "plans_in_cycle",
          "max_plans_per_cycle", "message"}


# ------------------------------------------------------------------ helpers
class SpyBuilder:
    """Counts calls; builds a genuine plan only when called (it must never be called for a refused request)."""

    def __init__(self):
        self.calls = []

    def __call__(self, decision, state, plan_id, request_id):
        self.calls.append(decision.outcome)
        return _build(decision, state, plan_id, request_id)


def _rows(store):
    """Every stored row (collection, id, data) - to prove a request wrote nothing."""
    return store._db.execute("SELECT coll, id, data FROM docs ORDER BY coll, id").fetchall()


def _store_legacy(store, doc):
    store.create(gs.CYCLE_STATES, gs._state_id(P, doc["revision"]), doc)
    return gs.load_cycle_state(store, P)


def expected(state):
    """Independent oracle for the eligibility of a state (the approved M1 policy + the M2.1 next-step table)."""
    if state.status in ESCALATED:
        return RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED, Step.AWAIT_MEDICAL_FOLLOW_UP
    if state.active_plan_id is not None:
        return RequestOutcome.ACTIVE_PLAN_EXISTS, Step.CONTINUE_ACTIVE_PLAN
    if state.plans_in_cycle >= MAX_PLANS_PER_CYCLE:
        return RequestOutcome.PLAN_LIMIT_REACHED, Step.DOCTOR_REVIEW_REQUIRED
    if state.plans_in_cycle == 1 and state.data_collection_focus:
        return RequestOutcome.MISSING_INFORMATION_REQUIRED, Step.PROVIDE_MORE_INFORMATION
    if state.plans_in_cycle == 1:
        return RequestOutcome.ALLOWED, Step.START_ADAPTED_PLAN
    return RequestOutcome.ALLOWED, Step.START_INITIAL_PLAN


def assert_eligibility(state):
    e = pr.plan_eligibility(state)
    outcome, step = expected(state)
    assert (e.outcome, e.next_step) == (outcome, step), (state.status, state.plans_in_cycle)
    assert e.outcome == check_plan_request(state, "any-unused-id").outcome             # the rule start_plan applies
    assert e.allowed is (outcome == RequestOutcome.ALLOWED)
    assert e.plans_in_cycle == state.plans_in_cycle and e.max_plans_per_cycle == MAX_PLANS_PER_CYCLE
    if e.allowed:
        assert e.plan_kind == (PlanKind.INITIAL if state.plans_in_cycle == 0 else PlanKind.ADAPTED_SECOND)
        assert e.sequence_in_cycle == state.plans_in_cycle + 1
    else:
        assert e.plan_kind is None and e.sequence_in_cycle is None
        assert e.next_step not in (Step.START_INITIAL_PLAN, Step.START_ADAPTED_PLAN)     # never "available" when refused
    return e


@pytest.fixture
def patient_p(store, client):
    """The registered patient P (the id the legacy fixtures use), with a doctor and an active caregiver."""
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    return client, {"Authorization": f"Bearer {issue_token(store.get('users', P))}"}


# ================================================================== F1: start_plan refusals never reach the builder
@pytest.mark.parametrize("doc,outcome", [
    (legacy(2, missing_request=True), gs.StartOutcome.PLAN_LIMIT_REACHED),                       # fail-closed legacy
    (legacy(1, extra={"data_collection_focus": True}), gs.StartOutcome.MISSING_INFORMATION_REQUIRED),
], ids=["plan_limit_reached", "missing_information_required"])
def test_refused_start_returns_its_outcome_before_the_builder(store, doc, outcome):
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    state = _store_legacy(store, doc)
    before, spy = _rows(store), SpyBuilder()
    res = gs.start_plan(store, P, "req-new", spy, T0)
    assert res.outcome == outcome and res.plan is None and res.orphan_plan_id is None
    assert res.state == state                                                     # the stored state, unchanged
    assert spy.calls == []                                                         # the builder is never called
    assert _rows(store) == before                                                  # nothing written (no plan, no state)
    assert store.query(gs.PLANS) == []


def test_a_saved_but_unstarted_plan_does_not_change_the_refusal(store):
    """Before M2.1 an orphan plan for the same request id turned a plan-limit refusal into REQUEST_ID_ALREADY_USED;
    the refusal is now reported as what it is, and the orphan is neither read into a start nor changed."""
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    _store_legacy(store, legacy(2, missing_request=True))
    orphan = {"patient_id": P, "created_at": "2026-12-01T00:00:00.000000Z", "note": "an unrelated stored document"}
    store.create(gs.PLANS, gs.plan_id_for(P, "req-new"), orphan)
    before, spy = _rows(store), SpyBuilder()
    assert gs.start_plan(store, P, "req-new", spy, T0).outcome == gs.StartOutcome.PLAN_LIMIT_REACHED
    assert spy.calls == [] and _rows(store) == before


def test_an_unknown_refusal_fails_closed_without_calling_the_builder(store, monkeypatch):
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    gs.get_or_create_cycle_state(store, P, T0)
    for decision in (PlanRequestDecision(outcome=RequestOutcome.ALLOWED, allowed=False, message="inconsistent"),
                     PlanRequestDecision(outcome=RequestOutcome.PLAN_LIMIT_REACHED, allowed=True, message="forged"),
                     PlanRequestDecision(outcome=RequestOutcome.ALLOWED, allowed=False, plan_kind=PlanKind.INITIAL,
                                         sequence_in_cycle=1, message="refused but with a kind")):
        monkeypatch.setattr(gs, "check_plan_request", lambda *a, d=decision, **k: d)
        before, spy = _rows(store), SpyBuilder()
        if decision.outcome == RequestOutcome.PLAN_LIMIT_REACHED:                  # a known outcome is still refused
            assert gs.start_plan(store, P, "req-x", spy, T0).outcome == gs.StartOutcome.PLAN_LIMIT_REACHED
        else:
            with pytest.raises(CycleError, match="never called"):
                gs.start_plan(store, P, "req-x", spy, T0)
        assert spy.calls == [] and _rows(store) == before


def test_an_outcome_start_plan_does_not_know_fails_closed_even_when_marked_allowed(store, monkeypatch):
    """A future refusal outcome (not handled by an early return) that arrives with allowed=True must not reach the
    builder: the guard checks the outcome itself, not only the allowed flag."""
    from types import SimpleNamespace
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    gs.get_or_create_cycle_state(store, P, T0)
    future = SimpleNamespace(outcome=SimpleNamespace(value="some_future_refusal"), allowed=True,
                             plan_kind=PlanKind.INITIAL, sequence_in_cycle=1, existing_plan_id=None)
    monkeypatch.setattr(gs, "check_plan_request", lambda *a, **k: future)
    before, spy = _rows(store), SpyBuilder()
    with pytest.raises(CycleError, match="some_future_refusal"):
        gs.start_plan(store, P, "req-x", spy, T0)
    assert spy.calls == [] and _rows(store) == before


def test_start_plan_never_confirms_information_sufficiency(store, monkeypatch):
    """Limitation #3: start_plan asks check_plan_request without the confirmation (default False), every time."""
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    _store_legacy(store, legacy(1, extra={"data_collection_focus": True}))
    seen, real = [], gs.check_plan_request

    def spy(state, request_id, **kwargs):
        seen.append(kwargs.get("adaptation_information_sufficient", False))
        return real(state, request_id, **kwargs)
    monkeypatch.setattr(gs, "check_plan_request", spy)
    assert gs.start_plan(store, P, "req-p2", SpyBuilder(), T0).outcome == gs.StartOutcome.MISSING_INFORMATION_REQUIRED
    assert seen and not any(seen)


def test_allowed_starts_are_unchanged(store):
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    spy = SpyBuilder()
    res = gs.start_plan(store, P, "a", spy, T0)
    assert res.outcome == gs.StartOutcome.STARTED and spy.calls == [RequestOutcome.ALLOWED]
    assert gs.start_plan(store, P, "a", spy, T0).outcome == gs.StartOutcome.DUPLICATE_REQUEST   # idempotent
    assert gs.start_plan(store, P, "b", spy, T0).outcome == gs.StartOutcome.ACTIVE_PLAN_EXISTS
    assert spy.calls == [RequestOutcome.ALLOWED]


# ================================================================== F2: eligibility = one next step per outcome
def test_eligibility_over_every_reachable_state():
    """Breadth-first over the M1 pure transitions (depth 7, states deduplicated by their lifecycle shape)."""
    root = new_cycle_state(P, T0)
    queue, seen, steps = deque([(root, 0)]), set(), set()

    def key(s):
        return (s.status, s.plans_in_cycle, s.data_collection_focus, s.adapted_second_plan_available,
                s.active_plan_kind, tuple(sorted(e.reason.value for e in s.open_escalations)))
    while queue:
        state, depth = queue.popleft()
        if key(state) in seen:
            continue
        seen.add(key(state))
        steps.add(assert_eligibility(state).next_step)
        if depth < 7:
            queue.extend((new, depth + 1) for _, new, _ in _successors(state))
    # every next step that a 2.x lineage can reach was reached; DOCTOR_REVIEW_REQUIRED only arises from legacy cycles
    assert steps == set(Step) - {Step.DOCTOR_REVIEW_REQUIRED}, steps


@pytest.mark.parametrize("doc,outcome,step", [
    (legacy(2, missing_request=True), RequestOutcome.PLAN_LIMIT_REACHED, Step.DOCTOR_REVIEW_REQUIRED),
    (legacy(1, extra={"data_collection_focus": True}), RequestOutcome.MISSING_INFORMATION_REQUIRED,
     Step.PROVIDE_MORE_INFORMATION),
    (legacy(1), RequestOutcome.ALLOWED, Step.START_ADAPTED_PLAN),
    (legacy(2), RequestOutcome.ALLOWED, Step.START_INITIAL_PLAN),                    # completed: new identity
    (legacy(2, last_open=True), RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED, Step.AWAIT_MEDICAL_FOLLOW_UP),
    (legacy(1, active=True), RequestOutcome.ACTIVE_PLAN_EXISTS, Step.CONTINUE_ACTIVE_PLAN),
    (legacy(2, active=True), RequestOutcome.ACTIVE_PLAN_EXISTS, Step.CONTINUE_ACTIVE_PLAN),
], ids=["fail_closed", "focus", "one_start", "completed", "open_escalation", "active_slot_2", "active_later_slot"])
def test_eligibility_of_legacy_states(doc, outcome, step):
    e = assert_eligibility(upgraded(doc))
    assert (e.outcome, e.next_step) == (outcome, step)


def test_f2_a_fail_closed_legacy_cycle_is_never_reported_as_a_new_plan():
    s = upgraded(legacy(2, missing_request=True))
    assert s.status == CycleStatus.READY_FOR_INITIAL_PLAN and s.plans_in_cycle == 2      # the stored status misleads
    e = pr.plan_eligibility(s)
    assert (e.outcome, e.allowed, e.next_step) == (RequestOutcome.PLAN_LIMIT_REACHED, False,
                                                   Step.DOCTOR_REVIEW_REQUIRED)
    assert "doctor" in e.message.lower()


def test_p2_after_insufficient_data_is_never_offered_without_the_information():
    s = upgraded(legacy(1, extra={"data_collection_focus": True}))
    assert check_plan_request(s, "x", adaptation_information_sufficient=True).allowed    # only with the confirmation
    e = pr.plan_eligibility(s)
    assert (e.outcome, e.next_step) == (RequestOutcome.MISSING_INFORMATION_REQUIRED, Step.PROVIDE_MORE_INFORMATION)


def test_the_next_step_table_is_total_and_fails_closed():
    for outcome in RequestOutcome:
        if outcome == RequestOutcome.DUPLICATE_REQUEST:
            with pytest.raises(ValueError):
                pr.next_step_for(outcome, None)
        elif outcome == RequestOutcome.ALLOWED:
            assert pr.next_step_for(outcome, PlanKind.INITIAL) == Step.START_INITIAL_PLAN
            assert pr.next_step_for(outcome, PlanKind.ADAPTED_SECOND) == Step.START_ADAPTED_PLAN
            with pytest.raises(ValueError):
                pr.next_step_for(outcome, None)
        else:
            assert pr.next_step_for(outcome, None) in set(Step)
    refused = {o: pr.next_step_for(o, None) for o in RequestOutcome
               if o not in (RequestOutcome.ALLOWED, RequestOutcome.DUPLICATE_REQUEST)}
    assert len(set(refused.values())) == len(refused)                                    # one step per outcome
    assert refused == {RequestOutcome.ACTIVE_PLAN_EXISTS: Step.CONTINUE_ACTIVE_PLAN,
                       RequestOutcome.MEDICAL_FOLLOW_UP_REQUIRED: Step.AWAIT_MEDICAL_FOLLOW_UP,
                       RequestOutcome.PLAN_LIMIT_REACHED: Step.DOCTOR_REVIEW_REQUIRED,
                       RequestOutcome.MISSING_INFORMATION_REQUIRED: Step.PROVIDE_MORE_INFORMATION}


@pytest.mark.parametrize("fields", [
    dict(outcome="plan_limit_reached", allowed=True, next_step="doctor_review_required"),
    dict(outcome="plan_limit_reached", allowed=False, next_step="start_initial_plan"),
    dict(outcome="missing_information_required", allowed=False, next_step="start_adapted_plan"),
    dict(outcome="allowed", allowed=False, next_step="start_initial_plan", plan_kind="initial", sequence_in_cycle=1),
    dict(outcome="allowed", allowed=True, next_step="start_adapted_plan", plan_kind="initial", sequence_in_cycle=1),
    dict(outcome="active_plan_exists", allowed=False, next_step="continue_active_plan", plan_kind="initial"),
    dict(outcome="duplicate_request", allowed=False, next_step="continue_active_plan"),
])
def test_the_response_model_rejects_inconsistent_answers(fields):
    base = dict(plan_kind=None, sequence_in_cycle=None, plans_in_cycle=1, max_plans_per_cycle=2, message="m")
    with pytest.raises(ValidationError):
        pr.PlanEligibility(**{**base, **fields})


def test_eligibility_asks_with_an_unused_request_id(monkeypatch):
    s = start(new_cycle_state(P, T0), "a")
    s = s.model_copy(update={"processed_request_ids": {**s.processed_request_ids, "eligibility-" + "0" * 32: "plan_a"}})

    class FakeUuid:
        def __init__(self, h):
            self.hex = h
    ids = iter(["0" * 32, "1" * 32])
    monkeypatch.setattr(pr.uuid, "uuid4", lambda: FakeUuid(next(ids)))
    assert pr._unused_request_id(s) == "eligibility-" + "1" * 32                        # the colliding id is skipped


# ================================================================== the future start route's response mapping
def test_every_start_outcome_has_a_defined_response(store):
    seed_relationships(store, P, doctor_id="doc1", caregiver_id="cg1")
    res = gs.start_plan(store, P, "a", SpyBuilder(), T0)
    for outcome in gs.StartOutcome:
        if outcome in (gs.StartOutcome.STARTED, gs.StartOutcome.DUPLICATE_REQUEST):
            status, body = pr.start_outcome_response(gs.StartResult(outcome, res.state, res.plan))
            assert status == (201 if outcome == gs.StartOutcome.STARTED else 200)
            assert body == {"outcome": outcome.value, "plan": res.plan.model_dump(mode="json")}
            with pytest.raises(ValueError):
                pr.start_outcome_response(gs.StartResult(outcome, res.state))          # a plan result needs its plan
        else:
            status, body = pr.start_outcome_response(gs.StartResult(outcome, res.state))
            assert status == 409 and set(body) == {"code", "message"} and body["code"] == outcome.value
            assert P not in body["message"] and res.state.cycle_id not in body["message"]


# ================================================================== GET /gmp/me/plan-eligibility
def test_a_new_patient_may_start_p1_and_nothing_is_written(client, store):
    s = register(client, "new@example.com")
    before = _rows(store)
    r = client.get(URL, headers=auth(s))
    assert r.status_code == 200 and set(r.json()) == FIELDS
    assert r.json() == {"outcome": "allowed", "allowed": True, "next_step": "start_initial_plan",
                        "plan_kind": "initial", "sequence_in_cycle": 1, "plans_in_cycle": 0,
                        "max_plans_per_cycle": 2, "message": "New plan."}
    assert _rows(store) == before and store.query(gs.CYCLE_STATES) == []                 # no genesis revision


@pytest.mark.parametrize("doc,body", [
    (legacy(2, missing_request=True), {"outcome": "plan_limit_reached", "allowed": False,
                                       "next_step": "doctor_review_required", "plans_in_cycle": 2}),
    (legacy(1, extra={"data_collection_focus": True}), {"outcome": "missing_information_required", "allowed": False,
                                                        "next_step": "provide_more_information", "plans_in_cycle": 1}),
    (legacy(1), {"outcome": "allowed", "allowed": True, "next_step": "start_adapted_plan", "plans_in_cycle": 1,
                 "plan_kind": "adapted_second", "sequence_in_cycle": 2}),
    (legacy(2, last_open=True), {"outcome": "medical_follow_up_required", "allowed": False,
                                 "next_step": "await_medical_follow_up", "plans_in_cycle": 2}),
], ids=["fail_closed", "focus", "p2_next", "open_escalation"])
def test_stored_states_through_the_route(patient_p, store, doc, body):
    client, headers = patient_p
    _store_legacy(store, doc)
    before = _rows(store)
    r = client.get(URL, headers=headers)
    assert r.status_code == 200 and set(r.json()) == FIELDS
    assert {k: r.json()[k] for k in body} == body
    if not body["allowed"]:
        assert r.json()["plan_kind"] is None and r.json()["sequence_in_cycle"] is None
    assert _rows(store) == before


def test_the_route_agrees_with_start_plan(patient_p, store):
    """For every refusal start_plan reports, the route reports the same outcome first."""
    client, headers = patient_p
    assert client.get(URL, headers=headers).json()["next_step"] == "start_initial_plan"
    gs.start_plan(store, P, "a", SpyBuilder(), T0)
    r = client.get(URL, headers=headers).json()
    assert (r["outcome"], r["next_step"], r["plans_in_cycle"]) == ("active_plan_exists", "continue_active_plan", 1)
    assert gs.start_plan(store, P, "b", SpyBuilder(), T0).outcome.value == r["outcome"]
    _stored_critical(store, gs.resolve_care_team(store, P), gs.load_cycle_state(store, P))
    r = client.get(URL, headers=headers).json()
    assert (r["outcome"], r["next_step"]) == ("medical_follow_up_required", "await_medical_follow_up")
    assert gs.start_plan(store, P, "c", SpyBuilder(), T0).outcome.value == r["outcome"]


def test_only_patients_and_only_their_own_state(client, store, patient_p, doctor, caregiver):
    _, headers = patient_p
    _store_legacy(store, legacy(2, missing_request=True))
    other = register(client, "other@example.com")
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.get(URL, headers=auth(doctor)).status_code == 403
    assert client.get(URL, headers=auth(caregiver)).status_code == 403
    assert client.get(URL, headers=headers).json()["outcome"] == "plan_limit_reached"
    mine = client.get(URL, headers=auth(other), params={"patient_id": P}).json()           # request values ignored
    assert mine["outcome"] == "allowed" and mine["plans_in_cycle"] == 0


def test_the_route_only_reads(client):
    from app.main import app
    routes = [(r.path, sorted(r.methods)) for r in app.routes if getattr(r, "path", "") == URL]
    assert routes == [(URL, ["GET"])]
    s = register(client, "p@example.com")
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(URL, headers=auth(s)).status_code == 405


def test_an_unavailable_store_is_a_503(patient_p, store):
    client, headers = patient_p
    store._quarantined = True
    r = client.get(URL, headers=headers)
    assert r.status_code == 503 and r.json() == {"detail": "Service temporarily unavailable. Please try again later."}


def test_an_unreadable_state_is_a_generic_500_without_patient_data_in_the_log(patient_p, store, caplog):
    client, headers = patient_p
    doc = {**legacy(1), "schema_version": "9.9.9"}
    store.create(gs.CYCLE_STATES, gs._state_id(P, doc["revision"]), doc)
    with caplog.at_level(logging.INFO):
        r = client.get(URL, headers=headers)
    assert r.status_code == 500 and r.json() == {"detail": "Internal Server Error"}
    assert P not in caplog.text and "9.9.9" not in caplog.text


def test_the_stage_5b_router_still_has_exactly_its_one_route():
    from app.routers import gmp as gmp_router
    assert [(r.path, sorted(r.methods)) for r in gmp_router.router.routes] == [
        ("/gmp/patients/{patient_id}/escalations/{escalation_id}/follow-up", ["POST"])]


def test_eligibility_uses_the_server_clock_only_for_an_in_memory_state(store):
    seed_relationships(store, P)
    e = pr.patient_plan_eligibility(store, P, server_now())
    assert e.outcome == RequestOutcome.ALLOWED and store.query(gs.CYCLE_STATES) == []
