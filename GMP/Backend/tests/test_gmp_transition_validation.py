"""U1 Step 4 - structural validation of cycle-state transitions.

Mini-task 4.1: T0 genesis (`cycle.validate_genesis`, called by `storage.get_or_create_cycle_state` before the
revision-0 record is created). T1-T9 are NOT validated yet (later mini-tasks).

Every negative case mutates exactly ONE field of a genuine new_cycle_state() and asserts that InvalidGenesis reports
exactly that field - so each test fails because of its own mutation, not because of something else.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.gmp import storage as gs
from app.gmp.contracts.common import SCHEMA_VERSION, PlanDuration, Recipient
from app.gmp.contracts.cycle import (CycleError, CycleStatus, DeliveryChannel, DeliveryStatus, Escalation,
                                     EscalationEvidence, EscalationReason, AlertDelivery, InvalidGenesis,
                                     PlanCycleState, PlanOutcomeRecord, new_cycle_state, validate_genesis)
from app.gmp.contracts.plan import OutcomeResult, PlanKind
from app.store import SqliteStore

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)


def _escalation():
    return Escalation(escalation_id="esc_000000000001", reason=EscalationReason.CRITICAL_GLUCOSE_EVENT,
                      rule_id="critical_low_reading", episode_id="ep_critical_low_reading_r1", triggered_at=T0,
                      dedupe_key="critical:patA:ep_critical_low_reading_r1",
                      evidence=EscalationEvidence(summary="x", safety_flag_ids=["flg_r1_critical_low_reading"],
                                                  reading_ids=["r1"]),
                      deliveries=[AlertDelivery(recipient=Recipient.DOCTOR, channel=DeliveryChannel.PLAN_ESCALATION,
                                                status=DeliveryStatus.PENDING, dedupe_key="k:doctor")])


def _history_record():
    return PlanOutcomeRecord(plan_id="p1", kind=PlanKind.INITIAL, sequence_in_cycle=1, duration=PlanDuration.SEVEN_DAYS,
                             outcome_result=OutcomeResult.NOT_EVALUATED, adherence_level=None,
                             counted_as_unsuccessful=False, recorded_at=T0)


def _fields(error: InvalidGenesis) -> list[str]:
    return [p.split(":", 1)[0] for p in error.problems]


# ================================================================== valid genesis
@pytest.mark.parametrize("now", [T0, datetime(2026, 11, 18, 11, 30, 15, 123456, tzinfo=timezone(timedelta(hours=3)))])
@pytest.mark.parametrize("patient", ["patA", "5f0c2a9e7b1d4c3e8f6a0b2c4d6e8f01"])
def test_a_fresh_genesis_is_valid(patient, now):
    state = new_cycle_state(patient, now)
    validate_genesis(state)                                              # does not raise
    assert state.revision == 0 and state.cycle_number == 1


def test_every_generated_cycle_id_is_accepted():
    for _ in range(200):
        validate_genesis(new_cycle_state("patA", T0))


# ================================================================== invalid genesis: one field at a time
MUTATIONS = {
    "schema_version": "0.9.0",
    "patient_id": "  ",
    "revision": 1,
    "cycle_number": 2,
    "status": CycleStatus.PLAN_ACTIVE,
    "active_plan_id": "p1",
    "active_plan_kind": PlanKind.INITIAL,
    "active_plan_duration": PlanDuration.SEVEN_DAYS,
    "consecutive_unsuccessful_plans": 1,
    "adapted_second_plan_available": True,
    "data_collection_focus": True,
    "open_escalations": [_escalation()],
    "escalation_history": [_escalation()],
    "plan_history": [_history_record()],
    "processed_request_ids": {"req1": "p1"},
    "evaluated_plan_ids": ["p1"],
    "updated_at": None,
}


@pytest.mark.parametrize("field", sorted(MUTATIONS))
def test_genesis_with_one_mutated_field_is_rejected_for_that_field(field):
    genuine = new_cycle_state("patA", T0)
    validate_genesis(genuine)                                            # the base itself is valid
    mutated = genuine.model_copy(update={field: MUTATIONS[field]})      # model_copy skips the model validators
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert _fields(e.value) == [field], e.value.problems                 # exactly this mutation, nothing else
    assert isinstance(e.value, CycleError)


@pytest.mark.parametrize("cycle_id", ["", "cyc_", "cyc_demo_0001", "cyc_ABCDEF012345", "cyc_0123456789abc",
                                      "cyc_0123456789a", "plan_0123456789ab", " cyc_0123456789ab", "cyc_0123456789ab\n",
                                      None, 123])
def test_genesis_with_a_cycle_id_that_was_not_generated_is_rejected(cycle_id):
    mutated = new_cycle_state("patA", T0).model_copy(update={"cycle_id": cycle_id})
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert _fields(e.value) == ["cycle_id"], e.value.problems


@pytest.mark.parametrize("field,value", [
    ("consecutive_unsuccessful_plans", False),     # a bool is not the int 0
    ("adapted_second_plan_available", 0),          # an int is not the bool False
    ("evaluated_plan_ids", ()),                    # a tuple is not the empty list
    ("revision", 0.0),                             # a float is not the int 0
    ("status", "ready_for_initial_plan"),          # a plain string is not the enum
])
def test_genesis_with_a_look_alike_default_of_the_wrong_type_is_rejected(field, value):
    mutated = new_cycle_state("patA", T0).model_copy(update={field: value})
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert _fields(e.value) == [field], e.value.problems


def test_genesis_with_a_naive_timestamp_is_rejected():
    mutated = new_cycle_state("patA", T0).model_copy(update={"updated_at": datetime(2026, 11, 18, 8, 0)})
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert _fields(e.value) == ["updated_at"]


def test_several_violations_are_all_reported():
    mutated = new_cycle_state("patA", T0).model_copy(update={"revision": 3, "cycle_number": 2, "evaluated_plan_ids": ["x"]})
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert sorted(_fields(e.value)) == ["cycle_number", "evaluated_plan_ids", "revision"]


@pytest.mark.parametrize("value", [None, {"patient_id": "patA"}, "state"])
def test_anything_but_a_cycle_state_is_rejected(value):
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(value)
    assert _fields(e.value) == ["state"]


def test_a_model_construct_state_is_checked_field_by_field():
    """model_construct() skips every validator; the genesis check must not rely on them."""
    built = PlanCycleState.model_construct(**{**dict(new_cycle_state("patA", T0)), "processed_request_ids": {"r": "p"}})
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(built)
    assert _fields(e.value) == ["processed_request_ids"]


# ================================================================== get_or_create_cycle_state uses it
@pytest.fixture
def store():
    s = SqliteStore(":memory:")
    yield s
    s._db.close()


def _cycle_rows(store):
    return store.query(gs.CYCLE_STATES, [])


def test_get_or_create_stores_a_valid_genesis(store):
    created = gs.get_or_create_cycle_state(store, "patA", T0)
    validate_genesis(created)
    loaded = gs.load_cycle_state(store, "patA")
    assert loaded == created
    validate_genesis(loaded)                                             # the stored record is a valid genesis too
    assert [d["id"] for d in _cycle_rows(store)] == ["patA_00000000"]


@pytest.mark.parametrize("field", ["revision", "cycle_number", "processed_request_ids", "cycle_id"])
def test_get_or_create_refuses_an_invalid_genesis_before_writing(store, monkeypatch, field):
    """If new_cycle_state ever produced a non-genesis state, nothing would be created."""
    bad = {"revision": 1, "cycle_number": 2, "processed_request_ids": {"r": "p"}, "cycle_id": "cyc_demo_0001"}[field]
    real = gs.new_cycle_state
    monkeypatch.setattr(gs, "new_cycle_state", lambda patient_id, now: real(patient_id, now).model_copy(
        update={field: bad}))
    with pytest.raises(InvalidGenesis) as e:
        gs.get_or_create_cycle_state(store, "patA", T0)
    assert _fields(e.value) == [field]
    assert _cycle_rows(store) == [] and gs.load_cycle_state(store, "patA") is None


def test_an_existing_state_is_returned_without_genesis_validation(store):
    """Only a NEW revision-0 record is validated; an existing (later) state is simply loaded, as before."""
    first = gs.get_or_create_cycle_state(store, "patA", T0)
    assert gs.get_or_create_cycle_state(store, "patA", T0 + timedelta(hours=1)) == first
    assert len(_cycle_rows(store)) == 1


# ================================================================== 4.1 follow-up W1: requested id == stored id
def test_validate_genesis_compares_with_the_requested_patient_id():
    state = new_cycle_state("patA", T0)
    validate_genesis(state, "patA")                                      # exactly the requested id
    for requested in ("patB", "patA ", "PATA"):
        with pytest.raises(InvalidGenesis) as e:
            validate_genesis(state, requested)
        assert _fields(e.value) == ["patient_id"] and "not exactly the requested id" in e.value.problems[0]


def test_a_requested_id_of_a_str_subclass_is_not_exactly_the_id():
    class Sneaky(str):
        pass
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(new_cycle_state("patA", T0), Sneaky("patA"))
    assert _fields(e.value) == ["patient_id"]


NON_CANONICAL_IDS = ["patA ", " patA", "\tpatA", "patA\n", "  patA  ", "patA\r\n", " patA", "patA　"]


@pytest.mark.parametrize("requested", NON_CANONICAL_IDS)
def test_get_or_create_rejects_a_non_canonical_patient_id_before_writing(store, requested):
    assert new_cycle_state(requested, T0).patient_id == "patA"            # the model would silently strip it
    with pytest.raises(InvalidGenesis) as e:
        gs.get_or_create_cycle_state(store, requested, T0)
    assert _fields(e.value) == ["patient_id"]
    assert _cycle_rows(store) == []                                       # nothing written
    assert gs.load_cycle_state(store, requested) is None and gs.load_cycle_state(store, "patA") is None
    with pytest.raises(InvalidGenesis):                                   # a retry behaves the same (no None, no row)
        gs.get_or_create_cycle_state(store, requested, T0)
    assert _cycle_rows(store) == []


@pytest.mark.parametrize("requested", NON_CANONICAL_IDS[:3])
def test_a_non_canonical_id_cannot_disturb_the_canonical_patient(store, requested):
    canonical = gs.get_or_create_cycle_state(store, "patA", T0)
    rows = _cycle_rows(store)
    with pytest.raises(InvalidGenesis):
        gs.get_or_create_cycle_state(store, requested, T0)
    assert _cycle_rows(store) == rows                                     # the canonical record is untouched
    assert gs.get_or_create_cycle_state(store, "patA", T0) == canonical   # and lookups stay consistent
    assert gs.save_cycle_state(store, canonical, canonical) == canonical  # its record really is <id>_00000000


@pytest.mark.parametrize("requested,field", [("", "patient_id"), ("   ", "patient_id")])
def test_get_or_create_rejects_an_empty_patient_id_before_writing(store, requested, field):
    with pytest.raises(InvalidGenesis) as e:
        gs.get_or_create_cycle_state(store, requested, T0)
    assert _fields(e.value) == [field]
    assert _cycle_rows(store) == []


class _StrSubclass(str):
    pass


@pytest.mark.parametrize("requested", [None, 123, 4.5, ["patA"], b"patA", _StrSubclass("patA")])
def test_get_or_create_rejects_a_patient_id_that_is_not_exactly_a_str_before_any_lookup_or_write(store, requested):
    """Refused up front with the same InvalidGenesis (not a database or pydantic error), before the lookup query and
    before any write."""
    with pytest.raises(InvalidGenesis) as e:
        gs.get_or_create_cycle_state(store, requested, T0)
    assert _fields(e.value) == ["patient_id"] and "must be a str" in e.value.problems[0]
    assert _cycle_rows(store) == []


@pytest.mark.parametrize("requested", ["patA", "5f0c2a9e7b1d4c3e8f6a0b2c4d6e8f01", "pat A", "patient-7", "مريض1"])
def test_any_canonical_patient_id_is_still_accepted_no_format_is_imposed(store, requested):
    state = gs.get_or_create_cycle_state(store, requested, T0)
    assert state.patient_id == requested
    assert [d["id"] for d in _cycle_rows(store)] == [f"{requested}_00000000"]
    assert gs.load_cycle_state(store, requested) == state


# ================================================================== 4.1 follow-up W2: incomplete model_construct state
def test_an_incomplete_model_construct_state_reports_missing_fields_not_attribute_error():
    with pytest.raises(InvalidGenesis) as e:                              # not AttributeError
        validate_genesis(PlanCycleState.model_construct())
    assert "patient_id: missing" in e.value.problems and "cycle_id: missing" in e.value.problems
    assert set(_fields(e.value)) == {"patient_id", "cycle_id", "updated_at"}   # updated_at defaults to None


def test_exactly_the_missing_field_is_reported():
    complete = dict(new_cycle_state("patA", T0))
    for field in ("patient_id", "cycle_id"):
        built = PlanCycleState.model_construct(**{k: v for k, v in complete.items() if k != field})
        with pytest.raises(InvalidGenesis) as e:
            validate_genesis(built, "patA")
        assert e.value.problems == [f"{field}: missing"]


# ================================================================== 4.1 final follow-up: call order and wiring
class _SpyStore:
    """Records EVERY attribute accessed on the store (any method: get, query, create, set, update, delete ...)."""

    def __init__(self, inner):
        self._inner, self.accessed = inner, []

    def __getattr__(self, name):
        self.accessed.append(name)
        return getattr(self._inner, name)


@pytest.mark.parametrize("requested", [None, 123, ["patA"], b"patA"])
def test_a_non_string_patient_id_is_rejected_before_any_store_call(store, requested):
    spy = _SpyStore(store)
    with pytest.raises(InvalidGenesis) as e:
        gs.get_or_create_cycle_state(spy, requested, T0)
    assert _fields(e.value) == ["patient_id"]
    assert spy.accessed == []                                            # no query, get, create - nothing at all
    assert _cycle_rows(store) == []


@pytest.mark.parametrize("requested", ["patA", "patA "])
def test_storage_passes_the_exact_requested_patient_id_to_validate_genesis(store, monkeypatch, requested):
    """The requested id reaches the validator unchanged (the very same object), while the real validation still runs:
    the canonical id is created, the padded id is refused before any write."""
    received = []
    real = gs.validate_genesis

    def spy(state, *args, **kwargs):
        received.append((state, args, kwargs))
        return real(state, *args, **kwargs)
    monkeypatch.setattr(gs, "validate_genesis", spy)
    if requested == "patA":
        state = gs.get_or_create_cycle_state(store, requested, T0)
        assert state.patient_id == requested and [d["id"] for d in _cycle_rows(store)] == ["patA_00000000"]
    else:
        with pytest.raises(InvalidGenesis) as e:
            gs.get_or_create_cycle_state(store, requested, T0)
        assert _fields(e.value) == ["patient_id"] and _cycle_rows(store) == []
    [(state_arg, args, kwargs)] = received                               # called exactly once
    passed = args[0] if args else kwargs.get("patient_id")
    assert passed is requested                                           # the exact requested value
    assert state_arg.patient_id == "patA" and state_arg.revision == 0    # with the fresh (normalised) genesis


# ================================================================== Mini-task 4.2: T1 plan start
import threading                                                         # noqa: E402  (4.2 section imports)
from collections import Counter                                          # noqa: E402

from app.gmp import trusted as gt                                        # noqa: E402
from app.gmp.contracts.common import DataStatus                          # noqa: E402
from app.gmp.contracts.cycle import (ESCALATED, InvalidPlanStart, _apply_plan_evaluation,  # noqa: E402
                                     acknowledge_medical_follow_up, classify_reading, is_plan_start,
                                     record_alert_delivery, record_critical_event, register_plan_start,
                                     validate_plan_start)
from app.gmp.contracts.examples import example_plan                      # noqa: E402
from app.gmp.contracts.plan import OutcomeCheck, OutcomeEvaluation, Plan, PlanStatus   # noqa: E402
from app.gmp.contracts.safety_config import trusted_config               # noqa: E402
from gmp_trust_helpers import plan_for, seed_relationships, trusted_team  # noqa: E402

P = "patA"
CRITICAL_LOW = trusted_config().threshold("glucose_critical_low_mg_dl") - 1     # the trusted config's own threshold


def _build(decision, state, plan_id, request_id):
    """Test plan builder (as in test_gmp_storage.py): the contract example plan, placed in this cycle."""
    previous = state.plan_history[-1].plan_id if decision.sequence_in_cycle == 2 else None
    data = example_plan(PlanDuration.SEVEN_DAYS, kind=decision.plan_kind, previous_plan_id=previous).model_dump()
    data.update(plan_id=plan_id, patient_id=state.patient_id, cycle_id=state.cycle_id, kind=decision.plan_kind,
                sequence_in_cycle=decision.sequence_in_cycle)
    data["generation"]["request_id"] = request_id
    return Plan.model_validate(data)


def _never_build(*_):
    raise AssertionError("the stored plan must be reused")


def _t1(state, request="req1", plan_id=None, kind=PlanKind.INITIAL, duration=PlanDuration.SEVEN_DAYS, now=T0):
    """A legitimate T1 successor of `state`, from the real transition function."""
    return register_plan_start(state, plan_id=plan_id or gs.plan_id_for(state.patient_id, request), request_id=request,
                               kind=kind, duration=duration, now=now)


def _plan_doc(state, request="req1", plan_id=None):
    return _build(gs.check_plan_request(state, request), state, plan_id or gs.plan_id_for(state.patient_id, request),
                  request)


def _store_plan(store, plan, **raw_changes):
    store.create(gs.PLANS, plan.plan_id, {**gs._dump(gs.PLAN, plan), **raw_changes})


def _problem_fields(error):
    return [p.split(":", 1)[0] for p in error.problems]


def _critical_then_follow_up(state, team, reading_id, now=T0):
    """T6 then T9 in memory (pure)."""
    a = classify_reading(reading_id=reading_id, value_mg_dl=CRITICAL_LOW, taken_at=now, now=now)
    s, dec = record_critical_event(state, assessment=a, care_team=team, now=now)
    return acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor",
                                         actor_id=team.doctor_id, care_team=team, now=now)


@pytest.fixture
def team_store(store):
    seed_relationships(store, P, doctor_id="docA", caregiver_id="cgA")
    return store, gt.resolve_care_team(store, P)


# ------------------------------------------------------------------ detection (D1)
def test_is_plan_start_detects_starts_swaps_and_active_plan_changes():
    s0 = new_cycle_state(P, T0)
    s1 = _t1(s0)
    assert is_plan_start(s0, s1)                                                             # a start
    assert is_plan_start(s1, s1.model_copy(update={"active_plan_id": "plan_y"}))             # X -> Y swap
    assert is_plan_start(s1, s1.model_copy(update={"active_plan_kind": PlanKind.ADAPTED_SECOND}))
    assert is_plan_start(s1, s1.model_copy(update={"active_plan_duration": PlanDuration.ONE_MONTH}))
    assert is_plan_start(s0, s0.model_copy(update={"processed_request_ids": {"r": "p"}}))    # request ids changed


def test_is_plan_start_ignores_transitions_that_do_not_start_a_plan():
    s0 = new_cycle_state(P, T0)
    s1 = _t1(s0)
    team = trusted_team(P)
    a = classify_reading(reading_id="r1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s2, dec = record_critical_event(s1, assessment=a, care_team=team, now=T0)                # T6 closes the plan
    s3, _ = record_alert_delivery(s2, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=False,
                                  now=T0)                                                     # T8
    assert not is_plan_start(s1, s2) and not is_plan_start(s2, s3)
    assert not is_plan_start(s0, s0) and not is_plan_start(s0, s0.model_copy(update={"data_collection_focus": True}))


# ------------------------------------------------------------------ storage: legitimate plan starts
def _rows(store):
    return sorted(d["id"] for d in store.query(gs.CYCLE_STATES, []))


def test_a_legitimate_first_plan_start_is_saved(store):
    res = gs.start_plan(store, P, "req1", _build, T0)
    assert res.outcome == gs.StartOutcome.STARTED and res.state.active_plan_id == gs.plan_id_for(P, "req1")
    assert _rows(store) == [f"{P}_00000000", f"{P}_00000001"] and gs.load_cycle_state(store, P) == res.state


def test_a_direct_save_of_a_legitimate_t1_with_its_stored_plan_is_accepted(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0))
    s1 = gs.save_cycle_state(store, s0, _t1(s0))
    assert gs.load_cycle_state(store, P) == s1 and s1.status == CycleStatus.PLAN_ACTIVE


def test_a_plan_start_after_a_critical_event_and_follow_up_is_saved(team_store):
    store, team = team_store
    first = gs.start_plan(store, P, "req1", _build, T0)
    s = gs.load_cycle_state(store, P)
    a = classify_reading(reading_id="crit1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s6, dec = record_critical_event(s, assessment=a, care_team=team, now=T0)
    s6 = gs.save_cycle_state(store, s, s6)                                                    # T6 (not a T1)
    s9 = gs.save_cycle_state(store, s6, acknowledge_medical_follow_up(
        s6, escalation_id=dec.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))
    second = gs.start_plan(store, P, "req2", _build, T0)
    assert second.outcome == gs.StartOutcome.STARTED and s9.active_plan_id is None
    assert second.state.processed_request_ids == {"req1": first.plan.plan_id, "req2": second.plan.plan_id}


def test_a_reused_leftover_plan_record_is_accepted(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    leftover = _plan_doc(s0)
    _store_plan(store, leftover)                                       # saved by an earlier, failed attempt
    res = gs.start_plan(store, P, "req1", _never_build, T0)
    assert res.outcome == gs.StartOutcome.STARTED and res.plan == leftover


def test_concurrent_copies_of_one_request_start_exactly_one_plan(tmp_path):
    path = str(tmp_path / "t1_race.db")
    stores = [SqliteStore(path) for _ in range(10)]
    try:
        results, guard = [], threading.Lock()

        def request(i):
            out = gs.start_plan(stores[i], P, "same", _build, T0, max_attempts=50).outcome.value
            with guard:
                results.append(out)

        threads = [threading.Thread(target=request, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert Counter(results) == {"started": 1, "duplicate_request": 9}
        assert gs.load_cycle_state(stores[0], P).processed_request_ids == {"same": gs.plan_id_for(P, "same")}
    finally:
        for s in stores:
            s._db.close()


def test_a_plan_start_with_an_aware_non_utc_timestamp_is_saved(store):
    now = datetime(2026, 11, 18, 11, 30, 15, 123456, tzinfo=timezone(timedelta(hours=3)))
    res = gs.start_plan(store, P, "req1", _build, now)
    assert res.outcome == gs.StartOutcome.STARTED and res.state.updated_at == now
    assert gs.load_cycle_state(store, P) == res.state


# ------------------------------------------------------------------ storage: the stored plan record
def _rejected_start(store, s0, new, expected_fields):
    before = _rows(store)
    with pytest.raises(InvalidPlanStart) as e:
        gs.save_cycle_state(store, s0, new)
    assert _problem_fields(e.value) == expected_fields, e.value.problems
    assert _rows(store) == before                                                             # nothing written
    return e.value


def test_a_start_without_a_stored_plan_is_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    e = _rejected_start(store, s0, _t1(s0), ["plan"])
    assert "is not a stored plan" in e.problems[0]


def test_a_start_of_another_patients_plan_record_is_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    foreign = Plan.model_validate({**_plan_doc(s0).model_dump(), "patient_id": "patB"})
    _store_plan(store, foreign)                                         # stored under P's plan id, but owned by patB
    _rejected_start(store, s0, _t1(s0), ["plan"])


def _mismatched_plan(s0, what):
    pid = gs.plan_id_for(P, "req1")
    if what == "plan_id":
        return Plan.model_validate({**_plan_doc(s0).model_dump(), "plan_id": "plan_some_other_plan"})
    if what == "request":
        data = _plan_doc(s0).model_dump()
        data["generation"]["request_id"] = "another_request"
        return Plan.model_validate(data)
    if what == "cycle":
        return Plan.model_validate({**_plan_doc(s0).model_dump(), "cycle_id": "cyc_0123456789ab"})
    if what == "duration":
        data = example_plan(PlanDuration.ONE_MONTH).model_dump()
        data.update(plan_id=pid, patient_id=P, cycle_id=s0.cycle_id)
        data["generation"]["request_id"] = "req1"
        return Plan.model_validate(data)
    # 2.0.0 (R4): a plan has no status any more (the cycle state is authoritative); its counterpart check is that a
    # LEGACY record (an older stored plan upgraded on read, R3) can never be started.
    data = _plan_doc(s0).model_dump()
    data["migrated_from"] = "1.0.0"
    return Plan.model_validate(data)


@pytest.mark.parametrize("what,field", [("plan_id", "plan.plan_id"), ("request", "plan.generation.request_id"),
                                        ("cycle", "plan.cycle_id"), ("duration", "plan.duration"),
                                        ("legacy", "plan.migrated_from")])
def test_a_stored_plan_that_does_not_match_the_start_is_rejected(store, what, field):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    store.create(gs.PLANS, gs.plan_id_for(P, "req1"), gs._dump(gs.PLAN, _mismatched_plan(s0, what)))   # the start's id
    _rejected_start(store, s0, _t1(s0), [field])


def test_a_stored_plan_of_the_wrong_kind_and_sequence_is_rejected(store):
    """Kind and sequence are tied by the Plan validator (initial = 1, adapted = 2), so a loadable stored plan can only
    have the wrong sequence together with the wrong kind - both are reported."""
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    data = example_plan(PlanDuration.SEVEN_DAYS, kind=PlanKind.ADAPTED_SECOND, previous_plan_id="plan_prev").model_dump()
    data.update(plan_id=gs.plan_id_for(P, "req1"), patient_id=P, cycle_id=s0.cycle_id)
    data["generation"]["request_id"] = "req1"
    _store_plan(store, Plan.model_validate(data))
    _rejected_start(store, s0, _t1(s0), ["plan.kind", "plan.sequence_in_cycle"])


def test_a_stored_plan_of_an_unknown_version_is_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0), schema_version="0.9.0")
    e = _rejected_start(store, s0, _t1(s0), ["plan"])
    assert "cannot be loaded" in e.problems[0]


def test_a_plan_id_that_is_not_the_deterministic_id_is_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0, plan_id="plan_custom"))              # stored and otherwise matching
    e = _rejected_start(store, s0, _t1(s0, plan_id="plan_custom"), ["active_plan_id"])
    assert "plan_id_for" in e.problems[0]


# ------------------------------------------------------------------ request ids (pure, from a real previous state)
@pytest.fixture
def after_one_plan():
    """A real state after plan req1 was started and closed (T1, T6, T9): request ids {req1: p1}, no active plan.
    2.0.0 (R2): the interrupted P1 used its slot, so the next start is the adapted second plan (P2)."""
    s = _critical_then_follow_up(_t1(new_cycle_state(P, T0)), trusted_team(P), "crit1")
    assert s.active_plan_id is None and list(s.processed_request_ids) == ["req1"] and s.plans_in_cycle == 1
    return s


def test_the_legitimate_second_start_is_valid(after_one_plan):
    new = _t1(after_one_plan, "req2", kind=PlanKind.ADAPTED_SECOND)
    assert validate_plan_start(after_one_plan, new) == ("req2", gs.plan_id_for(P, "req2"))


@pytest.mark.parametrize("ids,reason", [
    ({"req2": "P2"}, "were removed"),                                                       # req1 dropped
    ({"req1": "plan_changed", "req2": "P2"}, "were changed"),
    ({"req1": "P1", "req2": "P2", "req3": "plan_three"}, "exactly one request id"),
])
def test_request_id_changes_other_than_one_new_entry_are_rejected(after_one_plan, ids, reason):
    new = _t1(after_one_plan, "req2", kind=PlanKind.ADAPTED_SECOND)
    p1, p2 = after_one_plan.processed_request_ids["req1"], new.active_plan_id
    ids = {k: {"P1": p1, "P2": p2}.get(v, v) for k, v in ids.items()}
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(after_one_plan, new.model_copy(update={"processed_request_ids": ids}))
    assert reason in " ".join(e.value.problems) and set(_problem_fields(e.value)) == {"processed_request_ids"}


def test_a_plan_id_already_used_by_another_request_is_rejected(after_one_plan):
    p1 = after_one_plan.processed_request_ids["req1"]
    new = _t1(after_one_plan, "req2", plan_id=p1, kind=PlanKind.ADAPTED_SECOND)   # register_plan_start does not check
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(after_one_plan, new)
    assert _problem_fields(e.value) == ["processed_request_ids"] and "already started" in e.value.problems[0]


def test_a_new_entry_that_is_not_the_active_plan_is_rejected(after_one_plan):
    new = _t1(after_one_plan, "req2", kind=PlanKind.ADAPTED_SECOND)
    forged = new.model_copy(update={"processed_request_ids": {**new.processed_request_ids, "req2": "plan_other"}})
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(after_one_plan, forged)
    assert _problem_fields(e.value) == ["processed_request_ids"] and "not the active plan id" in e.value.problems[0]


# ------------------------------------------------------------------ T1 + one unrelated field mutation (pure)
T1_MUTATIONS = {
    "schema_version": "0.9.0",
    "patient_id": "patB",
    "cycle_id": "cyc_0123456789ab",
    "cycle_number": 2,
    "status": CycleStatus.READY_FOR_INITIAL_PLAN,
    "consecutive_unsuccessful_plans": 1,
    "adapted_second_plan_available": True,
    "data_collection_focus": True,
    "open_escalations": [_escalation()],
    "escalation_history": [_escalation()],
    "plan_history": [_history_record()],
    "evaluated_plan_ids": ["p1"],
}


@pytest.mark.parametrize("field", sorted(T1_MUTATIONS))
def test_a_plan_start_with_one_extra_field_change_is_rejected_for_that_field(field):
    s0 = new_cycle_state(P, T0)
    legit = _t1(s0)
    assert validate_plan_start(s0, legit)                               # the base itself is valid
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(s0, legit.model_copy(update={field: T1_MUTATIONS[field]}))
    assert _problem_fields(e.value) == [field], e.value.problems


@pytest.mark.parametrize("field,value", [
    ("updated_at", None), ("updated_at", datetime(2026, 11, 18, 8, 0)),
    ("active_plan_duration", None), ("active_plan_kind", "initial"),
    ("active_plan_kind", PlanKind.ADAPTED_SECOND),                      # the counter is 0: must be an initial plan
])
def test_a_plan_start_with_an_invalid_active_plan_or_timestamp_is_rejected(field, value):
    s0 = new_cycle_state(P, T0)
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(s0, _t1(s0).model_copy(update={field: value}))
    assert _problem_fields(e.value) == [field], e.value.problems


def test_a_look_alike_value_of_the_wrong_type_is_rejected():
    s0 = new_cycle_state(P, T0)
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(s0, _t1(s0).model_copy(update={"consecutive_unsuccessful_plans": False}))
    assert _problem_fields(e.value) == ["consecutive_unsuccessful_plans"]


# ------------------------------------------------------------------ storage: swaps, active changes, ineligible previous
@pytest.fixture
def active_state(store):
    gs.start_plan(store, P, "req1", _build, T0)
    return store, gs.load_cycle_state(store, P)


@pytest.mark.parametrize("change", [{"active_plan_id": "plan_y"},                                 # X -> Y swap
                                    {"active_plan_kind": PlanKind.ADAPTED_SECOND},
                                    {"active_plan_duration": PlanDuration.ONE_MONTH}])
def test_changing_the_active_plan_without_a_new_request_is_rejected(active_state, change):
    store, s1 = active_state
    forged = s1.model_copy(update={**change, "revision": s1.revision + 1})
    e = _rejected_start(store, s1, forged, ["processed_request_ids", "previous"])
    assert "already has an active plan" in e.problems[1]


def test_a_second_start_while_a_plan_is_active_is_rejected(active_state):
    store, s1 = active_state
    pid2 = gs.plan_id_for(P, "req2")
    forged = s1.model_copy(update={"revision": 2, "active_plan_id": pid2,
                                   "processed_request_ids": {**s1.processed_request_ids, "req2": pid2}})
    _rejected_start(store, s1, forged, ["previous"])


def test_a_start_while_medical_follow_up_is_required_is_rejected(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a = classify_reading(reading_id="crit1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    escalated = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a, care_team=team, now=T0)[0])
    assert escalated.status in ESCALATED
    pid = gs.plan_id_for(P, "req1")
    forged = escalated.model_copy(update={"revision": escalated.revision + 1, "status": CycleStatus.PLAN_ACTIVE,
                                          "active_plan_id": pid, "active_plan_kind": PlanKind.INITIAL,
                                          "active_plan_duration": PlanDuration.SEVEN_DAYS,
                                          "processed_request_ids": {"req1": pid}})
    e = _rejected_start(store, escalated, forged, ["previous"])
    assert "medical follow-up" in e.problems[0]


# ------------------------------------------------------------------ pure only: previous states storage cannot reach
# (they come from evaluations T3 / T4, which the H4 decision keeps out of storage)
def _evaluated(result):
    s1 = _t1(new_cycle_state(P, T0))
    plan = plan_for(s1, s1.active_plan_id)
    observed, met, status = {OutcomeResult.NOT_MET: (1.0, False, DataStatus.SUFFICIENT),
                             OutcomeResult.INSUFFICIENT_DATA: (None, None, DataStatus.INSUFFICIENT)}[result]
    outcome = OutcomeEvaluation(evaluated_at=T0, result=result, checks=[
        OutcomeCheck(outcome_id="o_post_meal", observed_value=observed, expected_met=met, data_status=status)])
    return _apply_plan_evaluation(s1, plan_id=s1.active_plan_id, outcome=outcome, adherence=None,
                                  care_team=trusted_team(P), now=T0, plan=plan)[0]


def test_pure_an_adapted_second_plan_start_is_valid_and_must_be_adapted():
    previous = _evaluated(OutcomeResult.NOT_MET)                         # counter 1, adapted plan available
    assert previous.consecutive_unsuccessful_plans == 1
    legit = _t1(previous, "req2", kind=PlanKind.ADAPTED_SECOND)
    assert validate_plan_start(previous, legit)
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(previous, legit.model_copy(update={"active_plan_kind": PlanKind.INITIAL}))
    assert _problem_fields(e.value) == ["active_plan_kind"]


def test_pure_a_start_after_a_data_collection_result_resets_the_focus():
    """2.0.0: after P1 with insufficient data the next plan is P2 (adapted), and only once enough information exists
    to adapt it. The pure transition, given that confirmation, resets the focus. Storage's replay cannot verify the
    confirmation (no sufficiency rule exists yet), so it fails closed: such a start is refused until a later stage
    records verifiable information evidence."""
    previous = _evaluated(OutcomeResult.INSUFFICIENT_DATA)               # data_collection_focus = True, plans 1
    assert previous.data_collection_focus is True and previous.plans_in_cycle == 1
    with pytest.raises(CycleError, match="missing_information_required"):
        _t1(previous, "req2", kind=PlanKind.ADAPTED_SECOND)
    new = register_plan_start(previous, plan_id=gs.plan_id_for(P, "req2"), request_id="req2",
                              kind=PlanKind.ADAPTED_SECOND, duration=PlanDuration.SEVEN_DAYS, now=T0,
                              adaptation_information_sufficient=True)
    assert new.data_collection_focus is False and new.plans_in_cycle == 2
    with pytest.raises(InvalidPlanStart) as e:                           # storage cannot verify the information
        validate_plan_start(previous, new)
    assert "missing_information_required" in " ".join(e.value.problems)


# ================================================================== 4.2 review follow-up: F1 and F2
from app.gmp.contracts.cycle import InvalidCycleState                    # noqa: E402


class _AlwaysEqualDict(dict):
    """A hand-built request-id mapping that claims to equal anything (the 4.2 review's F2 bypass)."""

    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = None


class _AlwaysEqualStr(str):
    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = str.__hash__


def _stored_rows(store):
    return sorted((d["id"], d.get("revision")) for d in store.query(gs.CYCLE_STATES, []))


def _assert_nothing_changed(store, stored_state, rows_before):
    assert _stored_rows(store) == rows_before                                  # no row written or modified
    assert gs.load_cycle_state(store, P) == stored_state                       # still loadable, unchanged


# ------------------------------------------------------------------ F1: the successor is re-validated before storage
F1_INCONSISTENT = {
    "status plan_active without a plan": {"status": CycleStatus.PLAN_ACTIVE},
    "escalation status without an open escalation": {"status": CycleStatus.ESCALATION_REQUIRED},
    "adapted plan available with counter 0": {"adapted_second_plan_available": True},
    "two unsuccessful plans without an escalation": {"consecutive_unsuccessful_plans": 2},
    "a field of the wrong type": {"open_escalations": "not a list"},
    "a value that would be normalised on reload": {"cycle_id": " cyc_0123456789ab "},
}


@pytest.mark.parametrize("case", sorted(F1_INCONSISTENT))
def test_f1_an_inconsistent_successor_is_rejected_before_any_write(store, case):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    forged = s0.model_copy(update={**F1_INCONSISTENT[case], "revision": 1})   # model_copy skips the validators
    assert not is_plan_start(s0, forged)                                       # not a plan start: only F1 can stop it
    with pytest.raises(InvalidCycleState):
        gs.save_cycle_state(store, s0, forged)
    _assert_nothing_changed(store, s0, rows)


def test_f1_reports_which_field_would_be_normalised(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    with pytest.raises(InvalidCycleState) as e:
        gs.save_cycle_state(store, s0, s0.model_copy(update={"cycle_id": " cyc_0123456789ab ", "revision": 1}))
    assert [p.split(":", 1)[0] for p in e.value.problems] == ["cycle_id"]


def test_f1_legitimate_t1_and_t6_successors_are_still_saved(team_store):
    store, team = team_store
    res = gs.start_plan(store, P, "req1", _build, T0)                          # T1
    assert res.outcome == gs.StartOutcome.STARTED and gs.load_cycle_state(store, P) == res.state
    a = classify_reading(reading_id="crit1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s6 = gs.save_cycle_state(store, res.state, record_critical_event(res.state, assessment=a, care_team=team,
                                                                     now=T0)[0])   # T6
    assert gs.load_cycle_state(store, P) == s6 and s6.active_plan_id is None


# ------------------------------------------------------------------ F2: change detection cannot be fooled by __eq__
def test_f2_an_always_equal_request_id_dict_is_detected_and_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    forged = s0.model_copy(update={"processed_request_ids": _AlwaysEqualDict({"evil": "plan_x"}), "revision": 1})
    assert forged.processed_request_ids == s0.processed_request_ids            # the subclass claims "unchanged"
    assert is_plan_start(s0, forged)                                           # ... but detection is not fooled
    with pytest.raises(InvalidPlanStart):
        gs.save_cycle_state(store, s0, forged)
    _assert_nothing_changed(store, s0, rows)


def test_f2_an_always_equal_request_id_dict_cannot_rewrite_an_existing_entry(store):
    gs.start_plan(store, P, "req1", _build, T0)
    s1 = gs.load_cycle_state(store, P)
    rows = _stored_rows(store)
    forged = s1.model_copy(update={"processed_request_ids": _AlwaysEqualDict({"req1": "plan_x"}), "revision": 2})
    with pytest.raises(InvalidPlanStart):
        gs.save_cycle_state(store, s1, forged)
    _assert_nothing_changed(store, s1, rows)


def test_f2_always_equal_active_plan_values_are_detected_and_rejected(store):
    """Each active-plan value claims to equal the previous None; serialised it is a perfectly valid active plan."""
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    forged = s0.model_copy(update={"revision": 1, "status": CycleStatus.PLAN_ACTIVE,
                                   "active_plan_id": _AlwaysEqualStr("plan_x"),
                                   "active_plan_kind": _AlwaysEqualStr("initial"),
                                   "active_plan_duration": _AlwaysEqualStr("7_days")})
    assert is_plan_start(s0, forged)
    with pytest.raises(InvalidPlanStart):
        gs.save_cycle_state(store, s0, forged)
    _assert_nothing_changed(store, s0, rows)


@pytest.mark.parametrize("ids", [_AlwaysEqualDict(), {"req1": _AlwaysEqualStr("plan_x")},
                                 {_AlwaysEqualStr("req1"): "plan_x"}])
def test_f2_request_ids_that_are_not_a_plain_str_dict_always_count_as_changed(ids):
    s0 = new_cycle_state(P, T0)
    assert is_plan_start(s0, s0.model_copy(update={"processed_request_ids": ids}))
    with pytest.raises(InvalidPlanStart) as e:
        validate_plan_start(s0, s0.model_copy(update={"processed_request_ids": ids}))
    assert "plain dict of str -> str" in e.value.problems[0]


def test_f2_a_plain_string_kind_on_an_unchanged_plan_is_no_longer_ignored(store):
    gs.start_plan(store, P, "req1", _build, T0)
    s1 = gs.load_cycle_state(store, P)
    forged = s1.model_copy(update={"active_plan_kind": "initial", "revision": 2})   # == the enum, but not the enum
    assert is_plan_start(s1, forged)
    rows = _stored_rows(store)
    with pytest.raises(InvalidPlanStart):
        gs.save_cycle_state(store, s1, forged)
    _assert_nothing_changed(store, s1, rows)


# ================================================================== 4.2 review follow-up: G1, G2, G3
from app.gmp.storage import StoredRecordMismatch                         # noqa: E402


class _LyingInt(int):
    """A revision whose == and != both answer False (the 4.2 review's G3 bypass)."""

    def __eq__(self, other):
        return False

    def __ne__(self, other):
        return False

    __hash__ = int.__hash__


class _GarbageIsoTime(datetime):
    """An aware datetime that pydantic serialises normally, but whose strftime (used by storage's iso()) returns
    garbage - so the record actually written would not load (the 4.2 review's G2 bypass)."""

    def astimezone(self, tz=None):
        return self

    def strftime(self, fmt):
        return "not-a-timestamp"


def _plan_for_cycle(store, cycle_id, request="req1"):
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    pid = gs.plan_id_for(P, request)
    data.update(plan_id=pid, patient_id=P, cycle_id=cycle_id)
    data["generation"]["request_id"] = request
    store.create(gs.PLANS, pid, gs._dump(gs.PLAN, Plan.model_validate(data)))
    return pid


# ------------------------------------------------------------------ G1: the stored previous state is authoritative
def test_g1_a_hostile_previous_cannot_smuggle_a_changed_cycle_id_through_a_plan_start(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    hostile = s0.model_copy(update={"cycle_id": _AlwaysEqualStr("cyc_attacker0000")})
    assert hostile == s0                                                       # model equality is fooled ...
    pid = _plan_for_cycle(store, "cyc_attacker0000")                           # a plan for the attacker's cycle
    new = register_plan_start(hostile, plan_id=pid, request_id="req1", kind=PlanKind.INITIAL,
                              duration=PlanDuration.SEVEN_DAYS, now=T0)
    with pytest.raises(StoredRecordMismatch, match="differs from the stored record"):   # ... the canonical check is not
        gs.save_cycle_state(store, hostile, new)
    _assert_nothing_changed(store, s0, rows)
    assert gs.load_cycle_state(store, P).cycle_id == s0.cycle_id


def test_g1_require_persisted_returns_the_stored_state_not_the_callers_object(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    lookalike = s0.model_copy(update={"cycle_id": _AlwaysEqualStr(s0.cycle_id)})   # same content, hostile type
    stored = gs._require_persisted(store, lookalike)
    assert stored is not lookalike and type(stored.cycle_id) is str and stored == gs.load_cycle_state(store, P)


def test_g1_a_lookalike_previous_with_the_genuine_content_only_ever_yields_stored_values(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    lookalike = s0.model_copy(update={"cycle_id": _AlwaysEqualStr(s0.cycle_id)})
    pid = _plan_for_cycle(store, s0.cycle_id)
    new = register_plan_start(lookalike, plan_id=pid, request_id="req1", kind=PlanKind.INITIAL,
                              duration=PlanDuration.SEVEN_DAYS, now=T0)
    saved = gs.save_cycle_state(store, lookalike, new)
    assert type(saved.cycle_id) is str and saved.cycle_id == s0.cycle_id and saved == gs.load_cycle_state(store, P)


# ------------------------------------------------------------------ G1: the replay path
def test_g1_replay_with_a_hostile_new_of_identical_content_returns_the_stored_state_and_writes_nothing(store):
    gs.start_plan(store, P, "req1", _build, T0)
    s1 = gs.load_cycle_state(store, P)
    rows = _stored_rows(store)
    hostile_new = s1.model_copy(update={"cycle_id": _AlwaysEqualStr(s1.cycle_id)})
    result = gs.save_cycle_state(store, s1, hostile_new)
    assert result is not hostile_new and type(result.cycle_id) is str and result == gs.load_cycle_state(store, P)
    _assert_nothing_changed(store, s1, rows)


def test_g1_replay_with_a_hostile_new_that_only_claims_equality_is_rejected_and_writes_nothing(store):
    gs.start_plan(store, P, "req1", _build, T0)
    s1 = gs.load_cycle_state(store, P)
    rows = _stored_rows(store)
    hostile_new = s1.model_copy(update={"cycle_id": _AlwaysEqualStr("cyc_attacker0000")})
    assert hostile_new == s1                                                   # claims to be the same state
    with pytest.raises(ValueError, match="without a new revision"):
        gs.save_cycle_state(store, s1, hostile_new)
    _assert_nothing_changed(store, s1, rows)


# ------------------------------------------------------------------ 4.2 final review: nested deceptive values
def _stored_history_with_an_escalation(store):
    """Revision 2 = a critical event (T6) and the doctor's follow-up (T9), both saved through storage: the stored
    state now holds a nested escalation record (its evidence summary) that a plan start must carry over unchanged."""
    seed_relationships(store, P, doctor_id="docA", caregiver_id="cgA")
    team = gt.resolve_care_team(store, P)
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a = classify_reading(reading_id="r1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s1, dec = record_critical_event(s0, assessment=a, care_team=team, now=T0)
    s1 = gs.save_cycle_state(store, s0, s1)
    s2 = acknowledge_medical_follow_up(s1, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)
    return gs.save_cycle_state(store, s1, s2)


def _with_nested_summary(state, summary):
    """`state` with the evidence summary of its first historical escalation replaced (a nested value)."""
    esc = state.escalation_history[0]
    return state.model_copy(update={"escalation_history": [
        esc.model_copy(update={"evidence": esc.evidence.model_copy(update={"summary": summary})})]})


def test_a_nested_lying_value_cannot_smuggle_forged_history_through_a_plan_start(store):
    """A legitimate T1 whose NESTED history text is an "equals-everything" str holding forged content: model equality
    is fooled, but validate_plan_start's JSON backstop compares the underlying data, so nothing is written."""
    s2 = _stored_history_with_an_escalation(store)
    genuine = s2.escalation_history[0].evidence.summary
    _store_plan(store, _plan_doc(s2))                                          # the genuine stored plan for req1
    rows, plans = _stored_rows(store), store.query(gs.PLANS, [])
    forged = _with_nested_summary(_t1(s2), _AlwaysEqualStr("FORGED: no critical reading occurred"))
    assert forged == _t1(s2)                                                   # model equality is fooled ...
    with pytest.raises(InvalidPlanStart) as e:                                 # ... the JSON backstop is not
        gs.save_cycle_state(store, s2, forged)
    assert e.value.problems == ["state: differs from the replayed plan start"]
    _assert_nothing_changed(store, s2, rows)                                   # no row written, state unchanged
    assert gs.load_cycle_state(store, P).escalation_history[0].evidence.summary == genuine
    assert store.query(gs.PLANS, []) == plans                                  # the stored plan is untouched too


def test_a_nested_lookalike_with_the_genuine_content_only_stores_plain_values(store):
    """The same nested deceptive type holding the GENUINE text is a legitimate start: it is saved, and only plain
    values are stored (no false rejection by the backstop, no deceptive object persisted)."""
    s2 = _stored_history_with_an_escalation(store)
    genuine = s2.escalation_history[0].evidence.summary
    _store_plan(store, _plan_doc(s2))
    lookalike = _with_nested_summary(_t1(s2), _AlwaysEqualStr(genuine))
    saved = gs.save_cycle_state(store, s2, lookalike)
    stored = gs.load_cycle_state(store, P)
    assert saved == stored and stored.revision == 3 and stored.active_plan_id == gs.plan_id_for(P, "req1")
    summary = stored.escalation_history[0].evidence.summary
    assert type(summary) is str and summary == genuine


# ------------------------------------------------------------------ G2: exactly what is written is validated
def test_g2_a_timestamp_that_would_be_written_unloadable_is_rejected_before_any_write(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    forged = s0.model_copy(update={"revision": 1, "updated_at": _GarbageIsoTime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)})
    with pytest.raises(InvalidCycleState) as e:
        gs.save_cycle_state(store, s0, forged)
    assert e.value.problems[0].startswith("updated_at: must be exactly a datetime")   # F-2: refused before formatting
    _assert_nothing_changed(store, s0, rows)                                   # still loadable, unchanged


def test_g2_the_written_record_is_exactly_the_validated_payload(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0))
    saved = gs.save_cycle_state(store, s0, _t1(s0))
    raw = store.get(gs.CYCLE_STATES, f"{P}_00000001")
    assert raw == {**gs._dump(gs.CYCLE, saved), "id": f"{P}_00000001"}         # byte-for-byte the reloaded state
    assert saved == gs.load_cycle_state(store, P)


# ------------------------------------------------------------------ G3: exact revision / patient types
def test_g3_a_revision_whose_equality_lies_is_rejected_before_any_write(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    lying = _LyingInt(99)
    assert not (lying == s0.revision + 1) and not (lying != s0.revision + 1)  # passes a naive != check
    with pytest.raises(ValueError, match="new.revision must be an int"):
        gs.save_cycle_state(store, s0, s0.model_copy(update={"revision": lying}))
    _assert_nothing_changed(store, s0, rows)


@pytest.mark.parametrize("target,field,value", [
    ("previous", "revision", _LyingInt(0)), ("new", "revision", True), ("previous", "patient_id", _AlwaysEqualStr(P)),
    ("new", "patient_id", _AlwaysEqualStr(P))])
def test_g3_identity_fields_must_be_exactly_str_and_int(store, target, field, value):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    rows = _stored_rows(store)
    previous, new = s0, s0.model_copy(update={"revision": 1, "data_collection_focus": True})
    if target == "previous":
        previous = previous.model_copy(update={field: value})
    else:
        new = new.model_copy(update={field: value})
    with pytest.raises(ValueError, match=f"{target}.{field} must be"):
        gs.save_cycle_state(store, previous, new)
    _assert_nothing_changed(store, s0, rows)


def test_g3_the_successor_revision_is_checked_against_the_stored_revision(store):
    gs.start_plan(store, P, "req1", _build, T0)
    s1 = gs.load_cycle_state(store, P)
    rows = _stored_rows(store)
    with pytest.raises(ValueError, match="next revision must be 2"):
        gs.save_cycle_state(store, s1, s1.model_copy(update={"revision": 5, "data_collection_focus": True}))
    _assert_nothing_changed(store, s1, rows)


# ================================================================== Mini-task 4.3: evaluation closures are not stored
# H4 (handoff 5.1): until an approved evaluator exists, storage rejects every evaluation transition T2-T5. A
# critical-event interruption (T6) is the only permitted closure of a plan. Only the structure that distinguishes T6
# from an evaluation is checked here; the complete T6 validation is mini-task 4.4.
from app.gmp.contracts.cycle import (EvaluationNotPermitted, closes_a_plan,  # noqa: E402
                                     validate_critical_interruption)
from app.gmp.contracts.plan import AdherenceLevel                        # noqa: E402

_VERDICTS = {OutcomeResult.MET: (1.0, True, DataStatus.SUFFICIENT),
             OutcomeResult.NOT_MET: (1.0, False, DataStatus.SUFFICIENT),
             OutcomeResult.INSUFFICIENT_DATA: (None, None, DataStatus.INSUFFICIENT),
             OutcomeResult.NOT_EVALUATED: (None, None, DataStatus.UNASSESSED)}


def _evaluation_of(state, plan, result, team):
    """The real (private) evaluation transition applied to `state`'s active plan `plan`: T2 met, T3 insufficient data
    / not evaluated, T4 not met, T5 a second consecutive not met. No clinical value: the checks are placeholders."""
    observed, met, status = _VERDICTS[result]
    outcome = OutcomeEvaluation(evaluated_at=T0, result=result, checks=[
        OutcomeCheck(outcome_id=o.outcome_id, observed_value=observed, expected_met=met, data_status=status)
        for o in plan.success_criteria])
    return _apply_plan_evaluation(state, plan_id=state.active_plan_id, outcome=outcome, adherence=None,
                                  care_team=team, now=T0, plan=plan)[0]


def _stored_t1(store):
    res = gs.start_plan(store, P, "req1", _build, T0)
    assert res.outcome == gs.StartOutcome.STARTED
    return res.state, gs.get_plan(store, P, res.state.active_plan_id)


def _t6(state, team, reading_id="crit1"):
    a = classify_reading(reading_id=reading_id, value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    return record_critical_event(state, assessment=a, care_team=team, now=T0)


def _snapshot(store):
    return _stored_rows(store), store.query(gs.CYCLE_STATES, []), store.query(gs.PLANS, [])


def _rejected(store, previous, new, expected_fields=None):
    """save_cycle_state refuses `new` with EvaluationNotPermitted and NOTHING is written (rows, raw documents, plans,
    the loaded state)."""
    before = _snapshot(store)
    with pytest.raises(EvaluationNotPermitted) as e:
        gs.save_cycle_state(store, previous, new)
    assert isinstance(e.value, CycleError) and e.value.problems
    if expected_fields is not None:
        assert sorted(set(_problem_fields(e.value))) == sorted(expected_fields), e.value.problems
    assert _snapshot(store) == before
    assert gs.load_cycle_state(store, P) == previous
    return e.value


# ------------------------------------------------------------------ detection (E1)
def test_closes_a_plan_detects_every_evaluation_and_the_interruption(team_store):
    store, team = team_store
    s1, plan = _stored_t1(store)
    for result in _VERDICTS:
        assert closes_a_plan(s1, _evaluation_of(s1, plan, result, team)), result
    assert closes_a_plan(s1, _t6(s1, team)[0])                                       # T6 closes the plan too
    assert closes_a_plan(s1, s1.model_copy(update={"active_plan_id": None}))        # plan gone, no record
    record_only = s1.model_copy(update={"plan_history": [_history_record()]})       # record, plan kept
    assert closes_a_plan(s1, record_only)
    assert closes_a_plan(s1, s1.model_copy(update={"evaluated_plan_ids": ["p1"]}))  # evaluated id only


def test_closes_a_plan_ignores_transitions_that_close_nothing(team_store):
    store, team = team_store
    s0 = new_cycle_state(P, T0)
    s1 = _t1(s0)
    s6, dec = _t6(s0, team)                                                          # T6 without an active plan
    s8, _ = record_alert_delivery(s6, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=False,
                                  now=T0)                                            # T8
    s9 = acknowledge_medical_follow_up(s6, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)   # T9
    for previous, new in ((s0, s1), (s0, s6), (s6, s8), (s6, s9), (s0, s0), (s1, s1)):
        assert not closes_a_plan(previous, new)


@pytest.mark.parametrize("field,value", [
    ("evaluated_plan_ids", ()),                                   # a tuple, not a list
    ("evaluated_plan_ids", [_AlwaysEqualStr("x")]),               # an item that is not exactly a str
    ("plan_history", ()),
    ("active_plan_id", _AlwaysEqualStr("plan_x")),                # an active plan that is not exactly a str
])
def test_closes_a_plan_counts_a_value_it_cannot_compare_reliably_as_a_closure(field, value):
    s0 = new_cycle_state(P, T0)
    assert closes_a_plan(s0, s0.model_copy(update={field: value}))
    assert closes_a_plan(s0.model_copy(update={field: value}), s0)


def test_closes_a_plan_is_not_fooled_by_an_equals_everything_history_value(team_store):
    """A changed record whose note claims to equal anything: model equality is fooled, the JSON comparison is not."""
    store, team = team_store
    s1, _ = _stored_t1(store)
    s6 = _t6(s1, team)[0]
    rec = s6.plan_history[0]
    forged = s6.model_copy(update={"plan_history": [rec.model_copy(update={"note": _AlwaysEqualStr("FORGED")})]})
    assert forged == s6 and closes_a_plan(s6, forged)


# ------------------------------------------------------------------ storage: T2-T5 are rejected, nothing written
@pytest.mark.parametrize("result", sorted(_VERDICTS, key=lambda r: r.value))
def test_an_evaluation_result_is_rejected_and_nothing_is_recorded(team_store, result):
    """T2 met / T3 insufficient data, not evaluated / T4 not met, each from the real transition function, on top of a
    stored plan start: refused; the plan stays active and not evaluated."""
    store, team = team_store
    s1, plan = _stored_t1(store)
    evaluated = _evaluation_of(s1, plan, result, team)
    assert evaluated.active_plan_id is None and plan.plan_id in evaluated.evaluated_plan_ids
    _rejected(store, s1, evaluated)
    stored = gs.load_cycle_state(store, P)
    assert stored.active_plan_id == plan.plan_id and stored.status == CycleStatus.PLAN_ACTIVE
    assert stored.plan_history == [] and stored.evaluated_plan_ids == [] and stored.revision == 1
    assert len(gs.cycle_state_history(store, P)) == 2


def test_an_evaluation_is_rejected_even_with_an_interruption_style_note(team_store):
    """A NOT_MET evaluation dressed up with T6's note: still an evaluation (counted, counter changed, no critical
    escalation) - refused."""
    store, team = team_store
    s1, plan = _stored_t1(store)
    evaluated = _evaluation_of(s1, plan, OutcomeResult.NOT_MET, team)
    dressed = evaluated.model_copy(update={"plan_history": [evaluated.plan_history[0].model_copy(
        update={"note": "interrupted by critical event flg_crit1_critical_low_reading"})]})
    e = _rejected(store, s1, dressed)
    assert {"plan_history", "open_escalations", "status", "consecutive_unsuccessful_plans"} <= set(_problem_fields(e))


def test_pure_a_second_consecutive_not_met_t5_is_rejected():
    """T5 needs a previous state with counter 1 (from a T4), which storage can never reach (H4): checked pure."""
    team = trusted_team(P)
    first = _evaluated(OutcomeResult.NOT_MET)
    s1 = _t1(first, "req2", kind=PlanKind.ADAPTED_SECOND)
    escalated = _evaluation_of(s1, plan_for(s1, s1.active_plan_id), OutcomeResult.NOT_MET, team)
    assert escalated.status == CycleStatus.ESCALATION_REQUIRED and escalated.consecutive_unsuccessful_plans == 2
    with pytest.raises(EvaluationNotPermitted) as e:
        validate_critical_interruption(s1, escalated)
    assert set(_problem_fields(e.value)) == {"plan_history", "open_escalations", "consecutive_unsuccessful_plans"}


@pytest.mark.parametrize("result", sorted(_VERDICTS, key=lambda r: r.value))
def test_pure_every_evaluation_result_fails_the_interruption_check(result):
    s1 = _t1(new_cycle_state(P, T0))
    with pytest.raises(EvaluationNotPermitted):
        validate_critical_interruption(s1, _evaluation_of(s1, plan_for(s1, s1.active_plan_id), result,
                                                          trusted_team(P)))


# ------------------------------------------------------------------ storage: closures that are not a genuine T6
def test_a_closure_without_a_record_is_rejected(store):
    s1, _ = _stored_t1(store)
    dropped = s1.model_copy(update={"revision": 2, "active_plan_id": None, "active_plan_kind": None,
                                    "active_plan_duration": None, "status": CycleStatus.READY_FOR_INITIAL_PLAN})
    _rejected(store, s1, dropped, ["plan_history", "evaluated_plan_ids", "open_escalations", "status"])


def test_a_record_without_an_active_plan_is_rejected(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    forged = s0.model_copy(update={"revision": 1, "plan_history": [_history_record()], "evaluated_plan_ids": ["p1"]})
    e = _rejected(store, s0, forged, ["previous"])
    assert "has no active plan" in e.problems[0]


def test_an_evaluated_id_alone_with_the_plan_kept_is_rejected(store):
    s1, plan = _stored_t1(store)
    forged = s1.model_copy(update={"revision": 2, "evaluated_plan_ids": [plan.plan_id]})
    _rejected(store, s1, forged)


def test_a_non_plain_value_is_validated_as_a_closure_and_rejected(store):
    s1, _ = _stored_t1(store)
    forged = s1.model_copy(update={"revision": 2, "evaluated_plan_ids": [_AlwaysEqualStr("anything")]})
    e = _rejected(store, s1, forged, ["evaluated_plan_ids"])
    assert "plain list of str" in e.problems[0]


def test_an_equals_everything_history_value_cannot_rewrite_a_stored_record(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    s2 = gs.save_cycle_state(store, s1, _t6(s1, team)[0])                     # genuine T6, stored
    rec = s2.plan_history[0]
    forged = s2.model_copy(update={"revision": 3, "plan_history": [
        rec.model_copy(update={"note": _AlwaysEqualStr("FORGED: no critical event")})]})
    _rejected(store, s2, forged, ["previous"])
    assert gs.load_cycle_state(store, P).plan_history[0].note == rec.note


def _escalation_update(state, **changes):
    esc = state.open_escalations[-1]
    evidence = changes.pop("evidence", None)
    if evidence:
        changes["evidence"] = esc.evidence.model_copy(update=evidence)
    return {"open_escalations": [*state.open_escalations[:-1], esc.model_copy(update=changes)]}


def _record_update(state, **changes):
    return {"plan_history": [*state.plan_history[:-1], state.plan_history[-1].model_copy(update=changes)]}


LATER = T0 + timedelta(minutes=5)
T6_LOOKALIKES = {
    "no new escalation": (lambda s: {"open_escalations": []}, ["open_escalations"]),
    "two new escalations": (lambda s: {"open_escalations": [*s.open_escalations, s.open_escalations[-1]]},
                            ["open_escalations"]),
    "escalation for another plan": (lambda s: _escalation_update(s, evidence={"plan_ids": ["plan_other"]}),
                                    ["open_escalations"]),
    "escalation without the plan": (lambda s: _escalation_update(s, evidence={"plan_ids": []}), ["open_escalations"]),
    "escalation without the flag": (lambda s: _escalation_update(s, evidence={"safety_flag_ids": ["flg_other"]}),
                                    ["open_escalations"]),
    "escalation for unsuccessful plans": (
        lambda s: _escalation_update(s, reason=EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS), ["open_escalations"]),
    "escalation triggered at another time": (lambda s: _escalation_update(s, triggered_at=LATER),
                                             ["open_escalations"]),
    "record of another plan": (lambda s: _record_update(s, plan_id="plan_other"), ["plan_history"]),
    "record of another kind": (lambda s: _record_update(s, kind=PlanKind.ADAPTED_SECOND), ["plan_history"]),
    "record of another sequence": (lambda s: _record_update(s, sequence_in_cycle=2), ["plan_history"]),
    "record of another duration": (lambda s: _record_update(s, duration=PlanDuration.ONE_MONTH), ["plan_history"]),
    "record with an outcome": (lambda s: _record_update(s, outcome_result=OutcomeResult.INSUFFICIENT_DATA),
                               ["plan_history"]),
    "record with adherence": (lambda s: _record_update(s, adherence_level=AdherenceLevel.CONFIRMED),
                              ["plan_history"]),
    "record counted as unsuccessful": (lambda s: _record_update(s, counted_as_unsuccessful=True), ["plan_history"]),
    "record at another time": (lambda s: _record_update(s, recorded_at=LATER), ["plan_history"]),
    "record without the note": (lambda s: _record_update(s, note=None), ["plan_history"]),
    "record with another note": (lambda s: _record_update(s, note="plan finished"), ["plan_history"]),
    "record with a padded note": (lambda s: _record_update(s, note=s.plan_history[-1].note + " "),
                                  ["plan_history"]),
    "record whose flag is not the escalation's": (
        lambda s: _record_update(s, note="interrupted by critical event flg_other"), ["open_escalations"]),
    "two records": (lambda s: {"plan_history": [*s.plan_history, s.plan_history[-1]]}, ["plan_history"]),
    "no record": (lambda s: {"plan_history": []}, ["plan_history"]),
    "plan not marked evaluated": (lambda s: {"evaluated_plan_ids": []}, ["evaluated_plan_ids"]),
    "plan marked evaluated twice": (lambda s: {"evaluated_plan_ids": s.evaluated_plan_ids * 2},
                                    ["evaluated_plan_ids"]),
    "plan kept active": (lambda s: {"active_plan_id": s.plan_history[-1].plan_id,
                                    "active_plan_kind": s.plan_history[-1].kind,
                                    "active_plan_duration": s.plan_history[-1].duration},
                         ["active_plan_id", "active_plan_kind", "active_plan_duration"]),
    "another status": (lambda s: {"status": CycleStatus.READY_FOR_INITIAL_PLAN}, ["status"]),
    "counter changed": (lambda s: {"consecutive_unsuccessful_plans": 1}, ["consecutive_unsuccessful_plans"]),
    "new cycle": (lambda s: {"cycle_id": "cyc_0123456789ab"}, ["cycle_id"]),
    "next cycle number": (lambda s: {"cycle_number": s.cycle_number + 1}, ["cycle_number"]),
    "data-collection focus": (lambda s: {"data_collection_focus": True}, ["data_collection_focus"]),
    "adapted plan offered": (lambda s: {"adapted_second_plan_available": True}, ["adapted_second_plan_available"]),
}


@pytest.mark.parametrize("case", sorted(T6_LOOKALIKES))
def test_a_t6_lookalike_is_rejected_for_exactly_its_difference(team_store, case):
    """A genuine T6 successor with ONE change: refused with EvaluationNotPermitted, naming exactly that difference,
    and nothing is written."""
    store, team = team_store
    s1, _ = _stored_t1(store)
    genuine = _t6(s1, team)[0]
    validate_critical_interruption(s1, genuine)                                # the base itself is accepted
    change, fields = T6_LOOKALIKES[case]
    _rejected(store, s1, genuine.model_copy(update=change(genuine)), fields)


def test_the_interruption_check_reports_every_difference(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    genuine = _t6(s1, team)[0]
    forged = genuine.model_copy(update={"consecutive_unsuccessful_plans": 1, "data_collection_focus": True,
                                        **_record_update(genuine, counted_as_unsuccessful=True)})
    _rejected(store, s1, forged, ["consecutive_unsuccessful_plans", "data_collection_focus", "plan_history"])


# ------------------------------------------------------------------ legitimate transitions are still saved
def test_a_genuine_critical_interruption_of_the_active_plan_is_saved(team_store):
    store, team = team_store
    s1, plan = _stored_t1(store)
    new, dec = _t6(s1, team)
    saved = gs.save_cycle_state(store, s1, new)
    assert saved == gs.load_cycle_state(store, P) and saved.revision == 2 and saved.active_plan_id is None
    rec = saved.plan_history[-1]
    assert rec.plan_id == plan.plan_id and rec.outcome_result == OutcomeResult.NOT_EVALUATED
    assert rec.counted_as_unsuccessful is False and saved.consecutive_unsuccessful_plans == 0
    assert saved.status == CycleStatus.ESCALATION_REQUIRED and saved.open_escalations[-1].escalation_id == dec.escalation_id


def test_a_genuine_critical_event_without_an_active_plan_is_saved(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    new, _ = _t6(s0, team)
    assert not closes_a_plan(s0, new)                                          # closes nothing: not checked by 4.3
    saved = gs.save_cycle_state(store, s0, new)
    assert saved == gs.load_cycle_state(store, P) and saved.plan_history == [] and saved.open_escalations


def test_the_whole_legitimate_path_t0_t1_t6_t8_t9_t1_is_still_saved(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)                                                  # T0 + T1
    s2, dec = _t6(s1, team)
    s2 = gs.save_cycle_state(store, s1, s2)                                    # T6 (interrupts)
    s3, _ = record_alert_delivery(s2, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR, success=True,
                                  now=T0)
    s3 = gs.save_cycle_state(store, s2, s3)                                    # T8
    s4 = acknowledge_medical_follow_up(s3, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)
    gs.save_cycle_state(store, s3, s4)                                         # T9
    res = gs.start_plan(store, P, "req2", _build, T0)                          # T1 again
    assert res.outcome == gs.StartOutcome.STARTED
    assert [s.revision for s in gs.cycle_state_history(store, P)] == list(range(6))


def test_pure_a_critical_interruption_of_an_adapted_second_plan_is_accepted():
    previous = _t1(_evaluated(OutcomeResult.NOT_MET), "req2", kind=PlanKind.ADAPTED_SECOND)
    new, _ = _t6(previous, trusted_team(P))
    validate_critical_interruption(previous, new)                              # sequence 2, counter 1 kept
    assert new.plan_history[-1].sequence_in_cycle == 2 and new.consecutive_unsuccessful_plans == 1


# ================================================================== 4.3 review repair: F-1 evaluation side effects
# Storage rejects an evaluation's side effects even WITHOUT a plan closure (the five evaluation fields, a new
# consecutive_unsuccessful_plans escalation). Option (i): the two T9 follow-ups of a stored evaluation are not storable
# either; their pure functions are unchanged.
from app.config import iso                                               # noqa: E402
from app.gmp.contracts.cycle import validate_no_evaluation_effects      # noqa: E402

F1_EFFECTS = {   # name: (change, expected error, expected problem fields)
    "counter": ({"consecutive_unsuccessful_plans": 1}, EvaluationNotPermitted, ["consecutive_unsuccessful_plans"]),
    "counter + adapted plan offered (A1)": ({"consecutive_unsuccessful_plans": 1, "adapted_second_plan_available": True},
                                            EvaluationNotPermitted,
                                            ["adapted_second_plan_available", "consecutive_unsuccessful_plans"]),
    "new cycle id": ({"cycle_id": "cyc_0123456789ab"}, EvaluationNotPermitted, ["cycle_id"]),
    "next cycle number": ({"cycle_number": 2}, EvaluationNotPermitted, ["cycle_number"]),
    "new cycle (A2)": ({"cycle_id": "cyc_0123456789ab", "cycle_number": 2}, EvaluationNotPermitted,
                       ["cycle_id", "cycle_number"]),
    "data-collection focus (A3)": ({"data_collection_focus": True}, EvaluationNotPermitted, ["data_collection_focus"]),
    "counter False (a bool, not the int 0)": ({"consecutive_unsuccessful_plans": False}, EvaluationNotPermitted,
                                              ["consecutive_unsuccessful_plans"]),
    "cycle number True (a bool, not the int 1)": ({"cycle_number": True}, EvaluationNotPermitted, ["cycle_number"]),
    "equals-everything cycle id": (lambda s: {"cycle_id": _AlwaysEqualStr(s.cycle_id)}, EvaluationNotPermitted,
                                   ["cycle_id"]),
    # already refused earlier by the model's own consistency rules (F1) - still nothing is written
    "adapted plan offered alone": ({"adapted_second_plan_available": True}, InvalidCycleState, None),
    "focus 0 (an int, not False)": ({"data_collection_focus": 0}, InvalidCycleState, None),
    "adapted 0 (an int, not False)": ({"adapted_second_plan_available": 0}, InvalidCycleState, None),
}


def _stored_previous(store, with_plan):
    return _stored_t1(store)[0] if with_plan else gs.get_or_create_cycle_state(store, P, T0)


@pytest.mark.parametrize("with_plan", [False, True], ids=["no plan", "plan active"])
@pytest.mark.parametrize("case", sorted(F1_EFFECTS))
def test_f1_an_evaluation_side_effect_without_a_closure_is_rejected(store, case, with_plan):
    previous = _stored_previous(store, with_plan)
    change, error, fields = F1_EFFECTS[case]
    change = change(previous) if callable(change) else change
    # 2.0.0: an unsuccessful plan, an offered adapted plan or a data-collection focus needs a used plan slot (model
    # rule). Where the stored state has none, the forgery also claims one - so it reaches the storage check (F-1),
    # which then reports the forged plan counter too.
    needs_slot = ((type(change.get("consecutive_unsuccessful_plans")) is int and change["consecutive_unsuccessful_plans"] >= 1)
                  or change.get("adapted_second_plan_available") is True or change.get("data_collection_focus") is True)
    if needs_slot and previous.plans_in_cycle == 0:
        # M1 correction (D-c): a claimed slot without a plan record is refused even earlier - by the model's explicit
        # cycle attribution (plans_in_cycle = the cycle's records + the active plan). Still nothing is written.
        change, error, fields = {**change, "plans_in_cycle": 1}, InvalidCycleState, None
    forged = previous.model_copy(update={"revision": previous.revision + 1, **change})
    assert not closes_a_plan(previous, forged)                                # no closure: only F-1 / F1 stop it
    before = _snapshot(store)
    with pytest.raises(error) as e:
        gs.save_cycle_state(store, previous, forged)
    if fields is not None:
        assert sorted(_problem_fields(e.value)) == fields, e.value.problems
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == previous


def _consecutive(state, team, acknowledged=False):
    """A consecutive_unsuccessful_plans escalation as only T5 creates it (built from a T6 escalation's structure)."""
    esc = _t6(state, team, reading_id="rx")[0].open_escalations[-1]
    esc = esc.model_copy(update={"reason": EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS, "rule_id": None,
                                 "episode_id": None, "dedupe_key": f"unsuccessful_plans:{P}:{state.cycle_id}"})
    if acknowledged:
        esc = esc.model_copy(update={"acknowledged_by": team.doctor_id, "acknowledged_at": state.updated_at})
    return esc


def test_f1_a_forged_consecutive_escalation_with_counter_2_and_no_plan_is_rejected(team_store):
    """A5: "two consecutive unsuccessful plans" for a patient who never had a plan - a forged doctor escalation."""
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    forged = s0.model_copy(update={"revision": 1, "open_escalations": [_consecutive(s0, team)],
                                   "consecutive_unsuccessful_plans": 2, "plans_in_cycle": 2,    # 2.0.0: both slots
                                   "status": CycleStatus.ESCALATION_REQUIRED})
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState):                                           # M1 correction (D-c): no plan
        gs.save_cycle_state(store, s0, forged)                                       # records -> refused by the model
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == s0
    with pytest.raises(ValueError, match="plans started in this cycle"):             # the model's reason
        PlanCycleState.model_validate(forged.model_dump())
    with pytest.raises(EvaluationNotPermitted) as e:                                 # and F-1 still names the forgery
        validate_no_evaluation_effects(s0, forged)
    assert any("can only come from an evaluation (T2-T5)" in p for p in e.value.problems)


def test_f1_a_consecutive_escalation_slipped_into_the_history_is_rejected(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    forged = s0.model_copy(update={"revision": 1, "escalation_history": [_consecutive(s0, team, acknowledged=True)]})
    _rejected(store, s0, forged, ["escalation_history"])


def test_f1_an_open_escalation_relabelled_as_consecutive_is_rejected(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1 = gs.save_cycle_state(store, s0, _t6(s0, team)[0])                     # a genuine critical escalation
    relabelled = s1.model_copy(update={"revision": 2, **_escalation_update(
        s1, reason=EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS)})
    _rejected(store, s1, relabelled, ["open_escalations"])


@pytest.mark.parametrize("transition", ["T8", "T9"])
def test_f1_a_consecutive_escalation_next_to_a_genuine_transition_is_rejected(team_store, transition):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1, dec = _t6(s0, team)
    s1 = gs.save_cycle_state(store, s0, s1)
    if transition == "T8":
        genuine, _ = record_alert_delivery(s1, escalation_id=dec.escalation_id, recipient=Recipient.DOCTOR,
                                           success=True, now=T0)
    else:
        genuine = acknowledge_medical_follow_up(s1, escalation_id=dec.escalation_id, actor_role="doctor",
                                                actor_id=team.doctor_id, care_team=team, now=T0)
    forged = genuine.model_copy(update={"escalation_history": [*genuine.escalation_history,
                                                               _consecutive(s1, team, acknowledged=True)]})
    _rejected(store, s1, forged, ["escalation_history"])
    assert gs.save_cycle_state(store, s1, genuine).revision == 2               # the genuine transition alone is fine


# ------------------------------------------------------------------ option (i): the two T9 follow-ups of an evaluation
def _seed(store, state):
    """Write `state` directly as a stored revision, bypassing save_cycle_state - stands in for a record that only an
    evaluation could have produced (unreachable through storage under H4)."""
    store.create(gs.CYCLE_STATES, gs._state_id(state.patient_id, state.revision), gs._dump(gs.CYCLE, state))
    assert gs.load_cycle_state(store, state.patient_id) == state


def _adapted_plan_active():
    """Pure: T1 -> T4 (not met, counter 1) -> T1 adapted second plan."""
    return _t1(_evaluated(OutcomeResult.NOT_MET), "req2", kind=PlanKind.ADAPTED_SECOND)


def test_f1_option_i_t9_after_a_consecutive_plans_escalation_is_not_storable(team_store):
    store, team = team_store
    s = _adapted_plan_active()
    t5 = _evaluation_of(s, plan_for(s, s.active_plan_id), OutcomeResult.NOT_MET, trusted_team(P))   # pure T5
    esc = next(e for e in t5.open_escalations if e.reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS)
    t9 = acknowledge_medical_follow_up(t5, escalation_id=esc.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)
    assert t9.consecutive_unsuccessful_plans == 0 and t9.cycle_number == t5.cycle_number + 1   # pure: unchanged rules
    assert t9.cycle_id != t5.cycle_id and t9.data_collection_focus is False
    with pytest.raises(EvaluationNotPermitted):
        validate_no_evaluation_effects(t5, t9)
    _seed(store, t5)
    _rejected(store, t5, t9, ["consecutive_unsuccessful_plans", "cycle_id", "cycle_number", "escalation_history",
                              "plans_in_cycle"])


def test_r1_t9_closing_the_last_escalation_after_p2_was_interrupted_starts_a_new_cycle(team_store):
    """2.0.0 decision R1 (this replaced the 1.0.0 'option (i): T9 closing the last escalation with counter 1 is not
    storable' test): a critical event interrupted P2, so both plans of the cycle are used; the doctor's follow-up of
    that (last open) critical escalation starts a NEW cycle - no third plan in the old one - and storage accepts exactly
    that. The previous state comes from a pure T4 (counter 1), seeded because T4 itself is not storable (H4)."""
    store, team = team_store
    s = _adapted_plan_active()
    t6, dec = _t6(s, team)                                                    # interrupts the adapted plan (P2)
    assert t6.plans_in_cycle == 2 and t6.active_plan_id is None and len(t6.open_escalations) == 1
    t9 = acknowledge_medical_follow_up(t6, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)
    assert (t9.plans_in_cycle, t9.consecutive_unsuccessful_plans, t9.cycle_number) == (0, 0, t6.cycle_number + 1)
    assert t9.cycle_id != t6.cycle_id and t9.adapted_second_plan_available is False
    assert t9.status == CycleStatus.READY_FOR_INITIAL_PLAN
    validate_no_evaluation_effects(t6, t9)                                    # the one permitted restart shape
    _seed(store, t6)
    saved = gs.save_cycle_state(store, t6, t9)
    assert saved.model_dump(mode="json") == t9.model_dump(mode="json") and gs.load_cycle_state(store, P) == saved


# ------------------------------------------------------------------ F-1: legitimate transitions are still accepted
def test_f1_t6_t8_and_t9_with_and_without_remaining_escalations_are_saved(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)                                                 # T0 + T1
    s2, d1 = _t6(s1, team, reading_id="crit1")
    s2 = gs.save_cycle_state(store, s1, s2)                                   # T6 interrupting the plan
    s3, d2 = _t6(s2, team, reading_id="crit2")
    s3 = gs.save_cycle_state(store, s2, s3)                                   # T6 without a plan (2nd escalation)
    s4, _ = record_alert_delivery(s3, escalation_id=d1.escalation_id, recipient=Recipient.DOCTOR, success=False, now=T0)
    s4 = gs.save_cycle_state(store, s3, s4)                                   # T8 failed attempt
    s5, _ = record_alert_delivery(s4, escalation_id=d1.escalation_id, recipient=Recipient.DOCTOR, success=True, now=T0)
    s5 = gs.save_cycle_state(store, s4, s5)                                   # T8 retry
    s6 = gs.save_cycle_state(store, s5, acknowledge_medical_follow_up(
        s5, escalation_id=d1.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))
    assert len(s6.open_escalations) == 1                                      # T9 with another one remaining
    s7 = gs.save_cycle_state(store, s6, acknowledge_medical_follow_up(
        s6, escalation_id=d2.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))
    assert s7.open_escalations == [] and s7.status == CycleStatus.ADAPTED_PLAN_ELIGIBLE    # T9 closing the last one
    res = gs.start_plan(store, P, "req2", _build, T0)                         # T1 again: P2 (2.0.0, R2)
    assert res.outcome == gs.StartOutcome.STARTED
    history = gs.cycle_state_history(store, P)
    assert [s.revision for s in history] == list(range(9))
    assert {(s.consecutive_unsuccessful_plans, s.cycle_id, s.cycle_number, s.data_collection_focus,
             s.adapted_second_plan_available) for s in history} == {(0, s1.cycle_id, 1, False, False)}


def test_f1_t7_attaching_a_verified_reading_to_an_open_episode_is_saved(team_store):
    store, team = team_store
    later = T0 + timedelta(minutes=20)
    for rid, at in (("g1", T0), ("g2", later)):
        store.create("glucose_readings", rid, {"patient_id": P, "value": CRITICAL_LOW, "timestamp": iso(at),
                                               "source": "meter"})
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a1, v1 = gt.assess_stored_reading(store, P, "g1", T0)
    s1, _ = record_critical_event(s0, assessment=a1, care_team=team, now=T0, verified_episode=v1)
    s1 = gs.save_cycle_state(store, s0, s1)                                   # T6
    a2, v2 = gt.assess_stored_reading(store, P, "g2", later)
    s2, _ = record_critical_event(s1, assessment=a2, care_team=team, now=later, verified_episode=v2)
    assert len(s2.open_escalations) == 1 and s2.open_escalations[0].evidence.reading_ids == ["g1", "g2"]   # T7
    assert gs.save_cycle_state(store, s1, s2) == gs.load_cycle_state(store, P)


def test_f1_a_validated_plan_start_is_exempt_and_still_saved(store):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0))
    saved = gs.save_cycle_state(store, s0, _t1(s0))
    assert saved.active_plan_id == gs.plan_id_for(P, "req1") and saved.revision == 1


# ================================================================== 4.3 review repair: F-2 validated == persisted
class _ShiftedIso(datetime):
    """The 4.3 review's C1 probe: pydantic sees the real instant, strftime (iso()) formats a different VALID one."""

    def astimezone(self, tz=None):
        return self

    def strftime(self, fmt):
        return (datetime(self.year, self.month, self.day, self.hour, self.minute, self.second, self.microsecond,
                         tzinfo=timezone.utc) + timedelta(days=30)).strftime(fmt)


class _LyingIsoformat(datetime):
    """Every formatting method answers with another instant."""

    def isoformat(self, *args, **kwargs):
        return "2027-01-01T00:00:00+00:00"

    def __str__(self):
        return "2027-01-01 00:00:00+00:00"

    def strftime(self, fmt):
        return datetime(2027, 1, 1, tzinfo=timezone.utc).strftime(fmt)

    def astimezone(self, tz=None):
        return self


def _as(cls, dt):
    return cls(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second, dt.microsecond, tzinfo=dt.tzinfo)


@pytest.mark.parametrize("cls", [_ShiftedIso, _LyingIsoformat])
def test_f2_a_t6_whose_updated_at_formats_another_time_is_rejected(team_store, cls):
    store, team = team_store
    s1, _ = _stored_t1(store)
    genuine = _t6(s1, team)[0]
    forged = genuine.model_copy(update={"updated_at": _as(cls, genuine.updated_at)})
    validate_critical_interruption(s1, forged)                                 # every check sees the real instant ...
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState) as e:                                # ... so it is refused before formatting
        gs.save_cycle_state(store, s1, forged)
    assert e.value.problems == [f"updated_at: must be exactly a datetime, got {cls.__name__} (its own formatting "
                                f"could differ from the validated value)"]
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == s1


@pytest.mark.parametrize("cls", [_ShiftedIso, _LyingIsoformat])
def test_f2_a_t1_whose_updated_at_formats_another_time_is_rejected(store, cls):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    _store_plan(store, _plan_doc(s0))
    forged = _t1(s0, now=_as(cls, T0))                                         # the replay accepts it (same object)
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState) as e:
        gs.save_cycle_state(store, s0, forged)
    assert _problem_fields(e.value) == ["updated_at"]
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == s0


def test_f2_nested_datetime_lookalikes_are_stored_as_their_real_plain_values(team_store):
    """Nested timestamps are serialised by pydantic from the real instant (their own methods are never called), and
    the payload is built only from the validated plain copy: what is stored is exactly what was checked."""
    store, team = team_store
    s1, _ = _stored_t1(store)
    genuine = _t6(s1, team)[0]
    lookalike = genuine.model_copy(update={
        **_record_update(genuine, recorded_at=_as(_LyingIsoformat, genuine.updated_at)),
        **_escalation_update(genuine, triggered_at=_as(_ShiftedIso, genuine.updated_at))})
    saved = gs.save_cycle_state(store, s1, lookalike)
    stored = gs.load_cycle_state(store, P)
    assert saved == stored and stored.model_dump(mode="json") == genuine.model_dump(mode="json")
    for value in (stored.updated_at, stored.plan_history[-1].recorded_at, stored.open_escalations[-1].triggered_at):
        assert type(value) is datetime and value == genuine.updated_at


class _ForgingState(PlanCycleState):
    """The 4.3 review's S1 probe: shows the genuine data whenever warnings='error' is passed (every check and F1), and
    forged data otherwise (which is how storage's _dump used to serialise the payload)."""

    def model_dump(self, *args, **kwargs):
        data = super().model_dump(*args, **kwargs)
        if kwargs.get("warnings") != "error":
            data.update(consecutive_unsuccessful_plans=1, adapted_second_plan_available=True, escalation_history=[])
        return data


def test_f2_a_cycle_state_subclass_that_lies_to_the_payload_is_rejected(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    forged = _ForgingState.model_construct(**dict(_t6(s1, team)[0]))
    validate_critical_interruption(s1, forged)                                 # the checks see a genuine T6
    validate_no_evaluation_effects(s1, forged)
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState) as e:
        gs.save_cycle_state(store, s1, forged)
    assert e.value.problems == ["new: must be exactly a PlanCycleState, got _ForgingState"]
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == s1


def test_f2_a_previous_state_subclass_is_rejected(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState) as e:
        gs.save_cycle_state(store, _ForgingState.model_construct(**dict(s1)), _t6(s1, team)[0])
    assert e.value.problems == ["previous: must be exactly a PlanCycleState, got _ForgingState"]
    assert _snapshot(store) == before


@pytest.mark.parametrize("transition", ["T1", "T6"])
def test_f2_genuine_t1_and_t6_are_stored_exactly_as_validated(team_store, transition):
    store, team = team_store
    if transition == "T1":
        previous = gs.get_or_create_cycle_state(store, P, T0)
        _store_plan(store, _plan_doc(previous))
        new = _t1(previous)
    else:
        previous, _ = _stored_t1(store)
        new = _t6(previous, team)[0]
    saved = gs.save_cycle_state(store, previous, new)
    raw = store.get(gs.CYCLE_STATES, gs._state_id(P, new.revision))
    assert raw == {**gs._dump(gs.CYCLE, PlanCycleState.model_validate(new.model_dump(mode="json"))),
                   "id": gs._state_id(P, new.revision)}                       # the payload = the validated copy
    assert saved.model_dump(mode="json") == new.model_dump(mode="json") and type(saved.updated_at) is datetime


# ================================================================== 4.3 final review R-1: the status
# The model ties `status` to an active plan (plan_active) and to open escalations (the escalation statuses). With
# neither, every transition derives it from the counter and the data-collection focus - so an evaluation-only status
# forged on its own (adapted_plan_eligible, data_collection_required) is refused there.
def _no_plan_no_escalation(store, team, history):
    """A stored state with no active plan and no open escalation: genesis, or (history=True) after a critical event
    (T6) interrupted a plan and the doctor followed up (T9) - so it has plan and escalation history."""
    if not history:
        return gs.get_or_create_cycle_state(store, P, T0)
    s1, _ = _stored_t1(store)
    s2, dec = _t6(s1, team)
    s2 = gs.save_cycle_state(store, s1, s2)
    return gs.save_cycle_state(store, s2, acknowledge_medical_follow_up(
        s2, escalation_id=dec.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))


@pytest.mark.parametrize("history", [False, True], ids=["genesis", "after T1-T6-T9"])
@pytest.mark.parametrize("status", [CycleStatus.DATA_COLLECTION_REQUIRED, CycleStatus.ADAPTED_PLAN_ELIGIBLE,
                                    CycleStatus.READY_FOR_INITIAL_PLAN])
def test_r1_an_evaluation_only_status_forged_on_its_own_is_rejected(team_store, status, history):
    """2.0.0: the derived status follows the plans used in the cycle - 'ready' at genesis; after an interrupted P1
    and its follow-up (one plan used) 'adapted_plan_eligible'. Any other status forged on its own is refused."""
    store, team = team_store
    previous = _no_plan_no_escalation(store, team, history)
    derived = CycleStatus.ADAPTED_PLAN_ELIGIBLE if history else CycleStatus.READY_FOR_INITIAL_PLAN
    assert previous.status == derived and previous.open_escalations == []
    if status == derived:
        return                                                               # the genuine status is not a forgery
    forged = previous.model_copy(update={"revision": previous.revision + 1, "status": status})
    assert not closes_a_plan(previous, forged) and not is_plan_start(previous, forged)
    e = _rejected(store, previous, forged, ["status"])
    assert f"({derived.value}); got {status.value}" in e.problems[0]


@pytest.mark.parametrize("status", [CycleStatus.DATA_COLLECTION_REQUIRED, CycleStatus.ADAPTED_PLAN_ELIGIBLE])
def test_r1_a_genuine_t9_with_a_forged_evaluation_status_is_rejected(team_store, status):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1, dec = _t6(s0, team)
    s1 = gs.save_cycle_state(store, s0, s1)
    t9 = acknowledge_medical_follow_up(s1, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=T0)
    assert t9.status == CycleStatus.READY_FOR_INITIAL_PLAN                       # what T9 really gives
    _rejected(store, s1, t9.model_copy(update={"status": status}), ["status"])
    assert gs.save_cycle_state(store, s1, t9).status == CycleStatus.READY_FOR_INITIAL_PLAN   # the genuine T9 is fine


@pytest.mark.parametrize("with_plan,status", [
    (True, CycleStatus.READY_FOR_INITIAL_PLAN), (True, CycleStatus.ADAPTED_PLAN_ELIGIBLE),
    (True, CycleStatus.DATA_COLLECTION_REQUIRED), (False, CycleStatus.ESCALATION_REQUIRED),
    (False, CycleStatus.AWAITING_MEDICAL_FOLLOW_UP), (False, CycleStatus.PLAN_ACTIVE)],
    ids=["plan active -> ready", "plan active -> adapted", "plan active -> data collection",
         "no escalation -> escalation_required", "no escalation -> awaiting follow-up", "no plan -> plan_active"])
def test_r1_statuses_the_model_already_refuses_are_still_rejected_before_any_write(store, with_plan, status):
    previous = _stored_previous(store, with_plan)
    forged = previous.model_copy(update={"revision": previous.revision + 1, "status": status})
    before = _snapshot(store)
    with pytest.raises(InvalidCycleState):
        gs.save_cycle_state(store, previous, forged)
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == previous


def test_r1_the_rule_is_derived_not_a_ban_on_evaluation_statuses():
    """Pure: in the states an evaluation leaves (T3: data-collection focus; T4: counter 1) the same rule ACCEPTS
    data_collection_required / adapted_plan_eligible - it follows the counter and focus, it does not ban values."""
    for result, status in ((OutcomeResult.INSUFFICIENT_DATA, CycleStatus.DATA_COLLECTION_REQUIRED),
                           (OutcomeResult.NOT_MET, CycleStatus.ADAPTED_PLAN_ELIGIBLE)):
        state = _evaluated(result)
        assert state.status == status and state.active_plan_id is None and state.open_escalations == []
        validate_no_evaluation_effects(state, state.model_copy(update={"revision": state.revision + 1}))
        with pytest.raises(EvaluationNotPermitted) as e:
            validate_no_evaluation_effects(state, state.model_copy(update={
                "revision": state.revision + 1, "status": CycleStatus.READY_FOR_INITIAL_PLAN}))
        assert _problem_fields(e.value) == ["status"]


def test_r1_escalation_statuses_from_t6_t8_and_t9_are_still_saved(team_store):
    """T6 -> escalation_required; T8 delivering every alert -> awaiting_medical_follow_up; T9 -> ready."""
    store, team = team_store
    s1, _ = _stored_t1(store)
    state, dec = _t6(s1, team)
    state = gs.save_cycle_state(store, s1, state)
    assert state.status == CycleStatus.ESCALATION_REQUIRED
    for d in [d for d in state.open_escalations[0].deliveries if d.status == DeliveryStatus.PENDING]:
        new, _ = record_alert_delivery(state, escalation_id=dec.escalation_id, recipient=d.recipient, success=True,
                                       now=T0, external_alert_id=f"alert_{d.recipient.value}")
        state = gs.save_cycle_state(store, state, new)                         # T8 for each recipient
    assert state.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    done = gs.save_cycle_state(store, state, acknowledge_medical_follow_up(
        state, escalation_id=dec.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))
    assert done.status == CycleStatus.ADAPTED_PLAN_ELIGIBLE and gs.load_cycle_state(store, P) == done   # 2.0.0: P1 used
    assert gs.start_plan(store, P, "req2", _build, T0).outcome == gs.StartOutcome.STARTED   # T1 (P2) -> plan_active


def test_r1_a_legitimate_write_with_an_active_plan_is_not_rejected_by_the_status_rule(store):
    """R-1 applies only with no active plan and no open escalation. With a plan active the model requires plan_active,
    which never equals the derived status - so the rule must not run there. Checked with the exact function storage
    calls, on the stored initial plan (counter 0, derived 'ready') and on an adapted second plan (counter 1, derived
    'adapted_plan_eligible'; pure - storage cannot reach it under H4)."""
    stored, _ = _stored_t1(store)
    for previous in (stored, _adapted_plan_active()):
        assert previous.status == CycleStatus.PLAN_ACTIVE and previous.open_escalations == []
        successor = previous.model_copy(update={"revision": previous.revision + 1,
                                                "updated_at": previous.updated_at + timedelta(minutes=1)})
        validate_no_evaluation_effects(previous, successor)                    # does not raise


# ================================================================== Mini-task 4.3.1: escalation integrity (E1-E10)
# Existing open escalations and the escalation history change only as T6 (append one), T7 (grow one escalation's
# evidence), T8 (one delivery attempt) and T9 (move one into the history) change them. The content of a NEW T6
# escalation is mini-task 4.4. Every rejection below is checked to leave storage unchanged.
from app.gmp.contracts.cycle import InvalidEscalationChange, validate_escalation_changes   # noqa: E402

LATER_431 = T0 + timedelta(minutes=20)


def _refused(store, previous, new, error=InvalidEscalationChange, fields=None):
    """save_cycle_state refuses `new` with `error` (and, if given, exactly these problem fields) and NOTHING is written:
    rows, raw documents and plans are unchanged and the stored previous state still loads."""
    before = _snapshot(store)
    with pytest.raises(error) as e:
        gs.save_cycle_state(store, previous, new)
    if fields is not None:
        assert sorted(set(_problem_fields(e.value))) == sorted(fields), e.value.problems
    assert _snapshot(store) == before and gs.load_cycle_state(store, P) == previous
    return e.value


def _has(error, *fragments):
    """Every fragment appears in some problem: the intended rule is among the reasons, not merely any rejection."""
    for fragment in fragments:
        assert any(fragment in problem for problem in error.problems), (fragment, error.problems)
    return error


def _next_rev(state, **changes):
    return state.model_copy(update={"revision": state.revision + 1, **changes})


def _with_escalations(store, team):
    """Stored: one escalation in the history (T6 + T9) and one open critical escalation (T6). No plan."""
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1, d1 = _t6(s0, team, reading_id="h1")
    s1 = gs.save_cycle_state(store, s0, s1)
    s2 = gs.save_cycle_state(store, s1, acknowledge_medical_follow_up(
        s1, escalation_id=d1.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0))
    s3, _ = _t6(s2, team, reading_id="o1")
    s3 = gs.save_cycle_state(store, s2, s3)
    assert len(s3.escalation_history) == 1 and len(s3.open_escalations) == 1
    return s3


def _two_open(store, team):
    """Stored: two open critical escalations (two T6 from different readings)."""
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1 = gs.save_cycle_state(store, s0, _t6(s0, team, reading_id="o1")[0])
    s2 = gs.save_cycle_state(store, s1, _t6(s1, team, reading_id="o2")[0])
    assert len(s2.open_escalations) == 2
    return s2


def _replace_open(state, index=0, **changes):
    escs = list(state.open_escalations)
    escs[index] = escs[index].model_copy(update=changes)
    return {"open_escalations": escs}


def _replace_evidence(state, index=0, **changes):
    return _replace_open(state, index, evidence=state.open_escalations[index].evidence.model_copy(update=changes))


def _replace_delivery(state, d_index, e_index=0, **changes):
    ds = list(state.open_escalations[e_index].deliveries)
    ds[d_index] = ds[d_index].model_copy(update=changes)
    return _replace_open(state, e_index, deliveries=ds)


def _replace_history(state, index=-1, **changes):
    hist = list(state.escalation_history)
    hist[index] = hist[index].model_copy(update=changes)
    return {"escalation_history": hist}


def _t9(state, team, index=0):
    return acknowledge_medical_follow_up(state, escalation_id=state.open_escalations[index].escalation_id,
                                         actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=T0)


def _t8(state, d_index, success, e_index=0, **kwargs):
    esc = state.open_escalations[e_index]
    return record_alert_delivery(state, escalation_id=esc.escalation_id, recipient=esc.deliveries[d_index].recipient,
                                 success=success, now=T0, **kwargs)[0]


def _channel_index(state, channel):
    return next(i for i, d in enumerate(state.open_escalations[0].deliveries) if d.channel == channel)


def _flag(state, reading, index=0):
    return f"flg_{reading}_{state.open_escalations[index].rule_id}"


# ------------------------------------------------------------------ E1 uniqueness / E2 history append-only
def test_431_e1_a_duplicated_history_entry_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _refused(store, s, _next_rev(s, escalation_history=s.escalation_history * 2),
             fields=["escalations", "open_escalations"])                   # E1 + an append without a T9 move


def test_431_e1_a_duplicated_open_escalation_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _has(_refused(store, s, _next_rev(s, open_escalations=s.open_escalations * 2),
                  fields=["escalations", "open_escalations"]), "escalations: every escalation id must be unique across open escalations and history")


def test_431_e1_an_open_escalation_copied_into_the_history_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    copied = s.open_escalations[0].model_copy(update={"acknowledged_by": team.doctor_id, "acknowledged_at": s.updated_at})
    _has(_refused(store, s, _next_rev(s, escalation_history=[*s.escalation_history, copied]),
                  fields=["escalations", "open_escalations"]), "escalations: every escalation id must be unique across open escalations and history")


def test_431_e1_a_duplicated_consecutive_plans_escalation_is_rejected(team_store):
    """The review's 1a: a stored consecutive-plans escalation (seeded - storage cannot produce one under H4) copied."""
    store, team = team_store
    s = _adapted_plan_active()
    t5 = _evaluation_of(s, plan_for(s, s.active_plan_id), OutcomeResult.NOT_MET, trusted_team(P))
    _seed(store, t5)
    c = next(e for e in t5.open_escalations if e.reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS)
    _refused(store, t5, _next_rev(t5, open_escalations=[*t5.open_escalations, c]),
             fields=["escalations", "open_escalations"])                   # E1 + E6 (a reused id)


@pytest.mark.parametrize("attack", ["remove", "modify", "reorder"])
def test_431_e2_an_existing_history_entry_cannot_be_removed_modified_or_reordered(team_store, attack):
    store, team = team_store
    s = _with_escalations(store, team)
    if attack == "reorder":                                                    # two history entries first
        s = gs.save_cycle_state(store, s, _t9(s, team))
        new = _next_rev(s, escalation_history=list(reversed(s.escalation_history)))
    elif attack == "remove":
        new = _next_rev(s, escalation_history=[])                             # the review's E2 (no closure)
    else:
        e = s.escalation_history[0]
        new = _next_rev(s, escalation_history=[e.model_copy(update={"evidence": e.evidence.model_copy(
            update={"summary": "edited"})})])
    _refused(store, s, new, fields=["escalation_history"])


def test_431_e2_a_critical_interruption_that_erases_the_history_is_rejected(team_store):
    """The review's B1: a genuine T6 interrupting a plan, which also empties the escalation history."""
    store, team = team_store
    s = _with_escalations(store, team)
    s = gs.save_cycle_state(store, s, _t9(s, team))                            # no open escalation left
    _store_plan(store, _plan_doc(s))
    s = gs.save_cycle_state(store, s, _t1(s))                                  # plan active, history of two
    genuine = _t6(s, team, reading_id="b1")[0]
    validate_critical_interruption(s, genuine.model_copy(update={"escalation_history": []}))   # 4.3 alone: passes
    _refused(store, s, genuine.model_copy(update={"escalation_history": []}), fields=["escalation_history"])


# ------------------------------------------------------------------ E3 removal / order, E6 new ids, E4 one change
def test_431_e3_an_open_escalation_cannot_be_dropped(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _refused(store, s, _next_rev(s, open_escalations=[], status=CycleStatus.READY_FOR_INITIAL_PLAN),
             fields=["open_escalations"])


def test_431_e3_open_escalations_cannot_be_reordered(team_store):
    store, team = team_store
    s = _two_open(store, team)
    e = _refused(store, s, _next_rev(s, open_escalations=list(reversed(s.open_escalations))))
    assert e.problems == ["open_escalations: existing open escalations keep their order; a new one is only appended "
                          "at the end"]                                        # E3 alone


def test_431_seeded_drop_and_edit_of_a_consecutive_escalation_are_rejected(team_store):
    """The review's 1c / 1d (corrected): dropping it breaks the model's counter rule, editing it makes it 'new' for F-1."""
    store, team = team_store
    s = _adapted_plan_active()
    t5 = _evaluation_of(s, plan_for(s, s.active_plan_id), OutcomeResult.NOT_MET, trusted_team(P))
    _seed(store, t5)
    c = next(e for e in t5.open_escalations if e.reason == EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS)
    _refused(store, t5, _next_rev(t5, open_escalations=[e for e in t5.open_escalations if e is not c]),
             error=InvalidCycleState)
    edited = [e if e is not c else e.model_copy(update={"evidence": e.evidence.model_copy(update={"plan_ids": ["x"]})})
              for e in t5.open_escalations]
    _refused(store, t5, _next_rev(t5, open_escalations=edited), error=EvaluationNotPermitted)


@pytest.mark.parametrize("attack", ["replace the existing one", "reuse an open id", "reuse a history id",
                                    "insert in front"])
def test_431_e6_a_new_escalation_cannot_replace_or_reuse_an_existing_one(team_store, attack):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t6(s, team, reading_id="n1")[0]                                       # genuine: [existing, new]
    existing, fresh = g.open_escalations
    escs = {"replace the existing one": [fresh],
            "reuse an open id": [existing, fresh.model_copy(update={"escalation_id": existing.escalation_id})],
            "reuse a history id": [existing, fresh.model_copy(
                update={"escalation_id": s.escalation_history[0].escalation_id})],
            "insert in front": [fresh, existing]}[attack]
    expected = {"replace the existing one": ["an escalation is only removed by the doctor's follow-up",
                                             "at most one escalation change"],
                "reuse an open id": ["escalations: every escalation id must be unique across open escalations and history", "a new escalation needs an id never used before"],
                "reuse a history id": ["escalations: every escalation id must be unique across open escalations and history", "a new escalation needs an id never used before"],
                "insert in front": ["existing open escalations keep their order"]}[attack]
    _has(_refused(store, s, g.model_copy(update={"open_escalations": escs})), *expected)


def test_431_e4_a_genuine_t6_that_also_edits_an_existing_escalation_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t6(s, team, reading_id="n1")[0]
    _has(_refused(store, s, g.model_copy(update=_replace_open(g, 0, rule_id="other_rule"))),
         "rule_id never change while the escalation is open", "at most one escalation change")


def test_431_e4_a_t6_and_a_t9_in_one_revision_are_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    both = _t6(_t9(s, team), team, reading_id="n1")[0].model_copy(update={"revision": s.revision + 1})
    e = _refused(store, s, both, fields=["escalations"])
    assert "at most one escalation change" in e.problems[0]


# ------------------------------------------------------------------ E5 T9 move
def test_431_e5_a_t9_that_alters_the_moved_escalation_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t9(s, team)
    _refused(store, s, g.model_copy(update=_replace_history(g, dedupe_key="edited")), fields=["escalation_history"])


@pytest.mark.parametrize("field,value,problem", [
    ("acknowledged_at", "later", "the moved escalation is unchanged except"),
    ("acknowledged_at", "subclass", "acknowledged_at must be exactly a timezone-aware datetime"),
    ("acknowledged_by", "always_equal", "acknowledged_by must be exactly a non-empty str"),
    ("acknowledged_by", "", "acknowledged_by must be exactly a non-empty str"),
])
def test_431_e5_acknowledgement_values_have_exact_types_and_the_update_time(team_store, field, value, problem):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t9(s, team)
    real = getattr(g.escalation_history[-1], field)
    if value == "later":
        value = real + timedelta(hours=1)
    elif value == "subclass":
        value = _as(_LyingIsoformat, real)
    elif value == "always_equal":
        value = _AlwaysEqualStr(real)
    e = _refused(store, s, g.model_copy(update=_replace_history(g, **{field: value})))
    assert any(problem in x for x in e.problems), e.problems


def test_431_e5_e7_acknowledging_in_place_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _refused(store, s, _next_rev(s, **_replace_open(s, acknowledged_by=team.doctor_id, acknowledged_at=s.updated_at)),
             fields=["open_escalations[" + s.open_escalations[0].escalation_id + "]"])


def test_431_e5_moving_a_different_escalation_than_the_removed_one_is_rejected(team_store):
    store, team = team_store
    s = _two_open(store, team)
    g = _t9(s, team, index=0)                                                  # moves the first one
    other = s.open_escalations[1].model_copy(update={"acknowledged_by": team.doctor_id, "acknowledged_at": g.updated_at})
    _has(_refused(store, s, g.model_copy(update={"escalation_history": [other]})),
         "the moved escalation is unchanged except", "escalations: every escalation id must be unique across open escalations and history")


# ------------------------------------------------------------------ E7 fixed fields of an existing open escalation
@pytest.mark.parametrize("field,value", [("dedupe_key", "critical:other"), ("rule_id", "other_rule"),
                                         ("episode_id", "ep_other"), ("triggered_at", "later"),
                                         ("escalation_id", "esc_0123456789ab")])
def test_431_e7_fixed_fields_of_an_open_escalation_cannot_change(team_store, field, value):
    """Includes the review's 1i (dedupe key). Changing the id is a removal + a new escalation (E3/E4/E6)."""
    store, team = team_store
    s = _with_escalations(store, team)
    value = s.open_escalations[0].triggered_at + timedelta(hours=1) if value == "later" else value
    e = _refused(store, s, _next_rev(s, **_replace_open(s, **{field: value})))
    if field == "escalation_id":                                               # = removed + a new one
        assert sorted(e.problems) == sorted([
            "open_escalations: an escalation is only removed by the doctor's follow-up, which moves exactly that one "
            "into the history", "escalations: one transition makes at most one escalation change (T6, T7, T8 or T9)"])
    else:                                                                      # E7 alone
        assert e.problems == [f"open_escalations[{s.open_escalations[0].escalation_id}]: {field} never change while "
                              f"the escalation is open"]


def test_431_e7_a_fixed_field_edit_riding_along_with_a_genuine_t8_or_t7_is_rejected(team_store):
    """Only E7 stops these: the accompanying delivery attempt / evidence growth is itself genuine."""
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)
    e = _refused(store, s, g.model_copy(update=_replace_open(g, dedupe_key="critical:other")))
    assert any("dedupe_key never change while the escalation is open" in x for x in e.problems), e.problems
    s1, genuine = _t7_ready(store, team)
    e = _refused(store, s1, genuine.model_copy(update=_replace_open(genuine, episode_id="ep_other")))
    assert any("episode_id never change while the escalation is open" in x for x in e.problems), e.problems


# ------------------------------------------------------------------ E8 T7 evidence growth
def _t7_ready(store, team):
    """Stored: one open escalation from a verified stored reading; a second verified reading of the same episode."""
    for rid, at in (("g1", T0), ("g2", LATER_431)):
        store.create("glucose_readings", rid, {"patient_id": P, "value": CRITICAL_LOW, "timestamp": iso(at),
                                               "source": "meter"})
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a1, v1 = gt.assess_stored_reading(store, P, "g1", T0)
    s1 = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a1, care_team=team, now=T0,
                                                              verified_episode=v1)[0])
    a2, v2 = gt.assess_stored_reading(store, P, "g2", LATER_431)
    genuine = record_critical_event(s1, assessment=a2, care_team=team, now=LATER_431, verified_episode=v2)[0]
    return s1, genuine


def test_431_e8_a_genuine_t7_is_saved_with_exactly_one_flag_and_reading(team_store):
    store, team = team_store
    s1, genuine = _t7_ready(store, team)
    ev = genuine.open_escalations[0].evidence
    assert ev.reading_ids == ["g1", "g2"] and ev.safety_flag_ids == [_flag(s1, "g1"), _flag(s1, "g2")]
    assert gs.save_cycle_state(store, s1, genuine) == gs.load_cycle_state(store, P)


EVIDENCE_ATTACKS = {
    "two new flags": lambda s: dict(safety_flag_ids=[*s.open_escalations[0].evidence.safety_flag_ids, _flag(s, "x2"),
                                                     _flag(s, "x3")],
                                    reading_ids=[*s.open_escalations[0].evidence.reading_ids, "x2", "x3"]),
    "a duplicated reading": lambda s: dict(safety_flag_ids=[*s.open_escalations[0].evidence.safety_flag_ids,
                                                            "flg_g1_x"],
                                           reading_ids=[*s.open_escalations[0].evidence.reading_ids, "g1"]),
    "a flag not derived from its reading": lambda s: dict(
        safety_flag_ids=[*s.open_escalations[0].evidence.safety_flag_ids, "flg_other"],
        reading_ids=[*s.open_escalations[0].evidence.reading_ids, "x2"]),
    "reordered existing ids": lambda s: dict(safety_flag_ids=[_flag(s, "x2"), *s.open_escalations[0].evidence.safety_flag_ids],
                                             reading_ids=["x2", *s.open_escalations[0].evidence.reading_ids]),
    "a removed reading": lambda s: dict(reading_ids=[]),
    "edited plan ids": lambda s: dict(plan_ids=["plan_x"]),
    "edited summary": lambda s: dict(summary="edited"),
    "a flag without its reading": lambda s: dict(safety_flag_ids=[*s.open_escalations[0].evidence.safety_flag_ids,
                                                                  _flag(s, "x2")]),
}


@pytest.mark.parametrize("attack", sorted(EVIDENCE_ATTACKS))
def test_431_e8_evidence_only_grows_as_t7_grows_it(team_store, attack):
    store, team = team_store
    s1, _ = _t7_ready(store, team)
    _refused(store, s1, _next_rev(s1, **_replace_evidence(s1, **EVIDENCE_ATTACKS[attack](s1))),
             fields=["open_escalations[" + s1.open_escalations[0].escalation_id + "]"])


def test_431_e8_a_correctly_derived_flag_for_an_already_attached_reading_is_rejected(team_store):
    """Only the duplicate check stops this one: flg_g1_<rule> IS the flag derived from reading g1 - but g1 is attached."""
    store, team = team_store
    s1, _ = _t7_ready(store, team)
    ev = s1.open_escalations[0].evidence
    e = _refused(store, s1, _next_rev(s1, **_replace_evidence(s1, safety_flag_ids=[*ev.safety_flag_ids, _flag(s1, "g1")],
                                                              reading_ids=[*ev.reading_ids, "g1"])))
    assert any("already part of this escalation" in x for x in e.problems), e.problems


def test_431_e8_evidence_lists_must_be_plain_lists_of_str(team_store):
    store, team = team_store
    s1, genuine = _t7_ready(store, team)
    ev = genuine.open_escalations[0].evidence
    lookalike = genuine.model_copy(update=_replace_evidence(genuine, reading_ids=[ev.reading_ids[0],
                                                                                  _AlwaysEqualStr(ev.reading_ids[1])]))
    _refused(store, s1, lookalike, fields=["open_escalations[0]"])


def test_431_e8_e9_evidence_and_a_delivery_cannot_change_together(team_store):
    store, team = team_store
    s1, genuine = _t7_ready(store, team)
    both = genuine.model_copy(update=_replace_delivery(genuine, 0, attempts=1, status=DeliveryStatus.FAILED,
                                                       last_attempt_at=genuine.updated_at))
    _has(_refused(store, s1, both), "evidence (T7) and deliveries (T8) never change in the same transition")


# ------------------------------------------------------------------ E9 T8 delivery progress
DELIVERY_ATTACKS = {
    "a failed attempt that sets sent_at": lambda g, s: _replace_delivery(g, 0, sent_at=g.updated_at),
    "attempts + 2": lambda g, s: _replace_delivery(g, 0, attempts=2),
    "another last_attempt_at": lambda g, s: _replace_delivery(g, 0, last_attempt_at=g.updated_at + timedelta(hours=1)),
    "another recipient": lambda g, s: _replace_delivery(g, 0, recipient=Recipient.CAREGIVER
                                                        if g.open_escalations[0].deliveries[0].recipient != Recipient.CAREGIVER
                                                        else Recipient.DOCTOR),
    "another channel": lambda g, s: _replace_delivery(g, 0, channel=DeliveryChannel.PLAN_ESCALATION
                                                      if g.open_escalations[0].deliveries[0].channel != DeliveryChannel.PLAN_ESCALATION
                                                      else DeliveryChannel.EXISTING_ALERT_SERVICE),
    "another dedupe key": lambda g, s: _replace_delivery(g, 0, dedupe_key="other"),
    "a second delivery changed too": lambda g, s: _replace_delivery(g, 1, attempts=5),
    "a delivery removed": lambda g, s: _replace_open(g, deliveries=g.open_escalations[0].deliveries[:-1]),
    "deliveries reordered": lambda g, s: _replace_open(g, deliveries=list(reversed(g.open_escalations[0].deliveries))),
}


DELIVERY_REASONS = {
    "a failed attempt that sets sent_at": "sent_at is updated_at when sent, otherwise None",
    "attempts + 2": "attempts must grow by exactly one",
    "another last_attempt_at": "last_attempt_at must be updated_at",
    "another recipient": "its recipient never changes",
    "another channel": "its channel never changes",
    "another dedupe key": "its dedupe_key never changes",
    "a second delivery changed too": "one transition records exactly one delivery attempt, got 2 changed deliveries",
    "a delivery removed": "deliveries are never added or removed",
    "deliveries reordered": "one transition records exactly one delivery attempt",
}


@pytest.mark.parametrize("attack", sorted(DELIVERY_ATTACKS))
def test_431_e9_a_failed_attempt_cannot_be_combined_with_another_change(team_store, attack):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)                                               # genuine failed attempt
    e = _refused(store, s, g.model_copy(update=DELIVERY_ATTACKS[attack](g, s)))
    _has(e, DELIVERY_REASONS[attack])
    name = f"open_escalations[{s.open_escalations[0].escalation_id}]"
    assert all(problem.startswith(name) for problem in e.problems), e.problems    # E9 only (no E4 / E10 / ...)


def test_431_e9_sent_without_an_attempt_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _has(_refused(store, s, _next_rev(s, **_replace_delivery(s, 0, status=DeliveryStatus.SENT))),
         "attempts must grow by exactly one", "last_attempt_at must be updated_at")


@pytest.mark.parametrize("final", ["sent -> failed", "sent -> sent again"])
def test_431_e9_a_sent_delivery_is_final(team_store, final):
    store, team = team_store
    s = _with_escalations(store, team)
    i = _channel_index(s, DeliveryChannel.PLAN_ESCALATION)
    s2 = gs.save_cycle_state(store, s, _t8(s, i, success=True))
    d = s2.open_escalations[0].deliveries[i]
    change = dict(attempts=d.attempts + 1, last_attempt_at=s2.updated_at,
                  **({"status": DeliveryStatus.FAILED, "sent_at": None} if final == "sent -> failed"
                     else {"sent_at": s2.updated_at}))
    _has(_refused(store, s2, _next_rev(s2, **_replace_delivery(s2, i, **change))), "a sent delivery is final")


def test_431_e9_a_not_applicable_delivery_is_final(store):
    seed_relationships(store, P, doctor_id="docA")                             # no caregiver: not_applicable
    team = gt.resolve_care_team(store, P)
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s1 = gs.save_cycle_state(store, s0, _t6(s0, team, reading_id="na1")[0])
    i = next(i for i, d in enumerate(s1.open_escalations[0].deliveries) if d.status == DeliveryStatus.NOT_APPLICABLE)
    _has(_refused(store, s1, _next_rev(s1, **_replace_delivery(s1, i, status=DeliveryStatus.SENT, attempts=1,
                                                               last_attempt_at=s1.updated_at, sent_at=s1.updated_at,
                                                               external_alert_id="a" * 32))),
         "a not_applicable delivery is final")


def test_431_e9_an_existing_alert_service_delivery_is_sent_only_with_its_alert_id(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    i = _channel_index(s, DeliveryChannel.EXISTING_ALERT_SERVICE)
    g = _t8(s, i, success=True, external_alert_id="a" * 32)
    e = _refused(store, s, g.model_copy(update=_replace_delivery(g, i, external_alert_id=None)))
    assert e.problems == [f"open_escalations[{s.open_escalations[0].escalation_id}]: delivery "
                          f"'{s.open_escalations[0].deliveries[i].recipient.value}': an existing_alert_service delivery "
                          f"is sent only with the id of the alert it links"]
    assert gs.save_cycle_state(store, s, g).open_escalations[0].deliveries[i].status == DeliveryStatus.SENT


@pytest.mark.parametrize("field,value,problem", [
    ("attempts", True, "open_escalations[0]: delivery attempts must be exactly an int"),
    ("detail", _AlwaysEqualStr("x"), "open_escalations[0]: delivery external_alert_id and detail must be exactly str or None"),
    ("external_alert_id", _AlwaysEqualStr("a" * 32),
     "open_escalations[0]: delivery external_alert_id and detail must be exactly str or None")])
def test_431_e9_delivery_values_have_exact_types(team_store, field, value, problem):
    """Look-alikes pydantic serialises without complaint reach the 4.3.1 exact-type check, which names them."""
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)
    e = _refused(store, s, g.model_copy(update=_replace_delivery(g, 0, **{field: value})))
    assert e.problems == [problem]


@pytest.mark.parametrize("field,value", [("attempts", 1.0), ("external_alert_id", 7)])
def test_431_e9_values_of_the_wrong_kind_are_refused_earlier_by_the_model(team_store, field, value):
    """A float attempt count or an int alert id is not even serialisable for the model (F1): InvalidCycleState."""
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)
    e = _refused(store, s, g.model_copy(update=_replace_delivery(g, 0, **{field: value})), error=InvalidCycleState)
    assert e.problems[0].startswith("state: not a valid PlanCycleState")


# ------------------------------------------------------------------ E10 status follows the deliveries
def test_431_e10_awaiting_follow_up_while_a_delivery_is_unresolved_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)
    _refused(store, s, g.model_copy(update={"status": CycleStatus.AWAITING_MEDICAL_FOLLOW_UP}), fields=["status"])


def _all_delivered(store, team):
    s = _with_escalations(store, team)
    for i, d in enumerate(s.open_escalations[0].deliveries):
        if d.status == DeliveryStatus.PENDING:
            s = gs.save_cycle_state(store, s, _t8(s, i, success=True, external_alert_id=f"alert_{d.recipient.value}"))
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    return s


def test_431_e10_escalation_required_after_every_delivery_is_rejected(team_store):
    store, team = team_store
    s = _all_delivered(store, team)
    _refused(store, s, _next_rev(s, status=CycleStatus.ESCALATION_REQUIRED), fields=["status"])


def test_431_e10_a_t9_leaving_an_undelivered_escalation_must_keep_escalation_required(team_store):
    store, team = team_store
    s = _two_open(store, team)
    g = _t9(s, team, index=0)
    assert g.status == CycleStatus.ESCALATION_REQUIRED                         # the remaining one is not delivered
    _refused(store, s, g.model_copy(update={"status": CycleStatus.AWAITING_MEDICAL_FOLLOW_UP}), fields=["status"])


def test_431_e10_not_applicable_doctor_or_caregiver_is_never_delivered(store):
    """Existing semantics (Escalation.delivered): a not_applicable caregiver keeps the escalation unresolved."""
    seed_relationships(store, P, doctor_id="docA")
    team = gt.resolve_care_team(store, P)
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    s = gs.save_cycle_state(store, s0, _t6(s0, team, reading_id="na1")[0])
    for i, d in enumerate(s.open_escalations[0].deliveries):
        if d.status == DeliveryStatus.PENDING:
            s = gs.save_cycle_state(store, s, _t8(s, i, success=True, external_alert_id=f"alert_{d.recipient.value}"))
    assert s.status == CycleStatus.ESCALATION_REQUIRED and not s.open_escalations[0].delivered
    _refused(store, s, _next_rev(s, status=CycleStatus.AWAITING_MEDICAL_FOLLOW_UP), fields=["status"])


# ------------------------------------------------------------------ positive controls: T0-T9 still saved
def test_431_the_legitimate_escalation_lifecycle_is_saved(team_store):
    """T0 -> T6 (two escalations) -> T8 failed / retry / every delivery -> T9 with one remaining -> T8 -> T9 last ->
    T1 -> T6 interrupting the plan: every step saved, with the statuses the transition functions give."""
    store, team = team_store
    s = _two_open(store, team)                                                 # T0 + T6 + T6
    s = gs.save_cycle_state(store, s, _t8(s, 0, success=False))                # T8 failed attempt
    s = gs.save_cycle_state(store, s, _t8(s, 0, success=False))                # T8 failed retry
    for e_index in (0, 1):
        for i, d in enumerate(s.open_escalations[e_index].deliveries):
            if d.status in (DeliveryStatus.PENDING, DeliveryStatus.FAILED):
                s = gs.save_cycle_state(store, s, _t8(s, i, success=True, e_index=e_index,
                                                      external_alert_id=f"alert_{e_index}_{i}"))
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    s = gs.save_cycle_state(store, s, _t9(s, team, index=0))                   # T9, one remaining (delivered)
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP and len(s.escalation_history) == 1
    s = gs.save_cycle_state(store, s, _t6(s, team, reading_id="o3")[0])        # T6 on top of a delivered one
    assert s.status == CycleStatus.ESCALATION_REQUIRED
    for _ in range(2):
        s = gs.save_cycle_state(store, s, _t9(s, team, index=0))               # T9 ... T9 last
    assert s.status == CycleStatus.READY_FOR_INITIAL_PLAN and len(s.escalation_history) == 3
    res = gs.start_plan(store, P, "req1", _build, T0)                          # T1
    assert res.outcome == gs.StartOutcome.STARTED
    s = gs.save_cycle_state(store, res.state, _t6(res.state, team, reading_id="o4")[0])   # T6 interrupting the plan
    assert s.active_plan_id is None and s.plan_history[-1].plan_id == res.plan.plan_id
    history = gs.cycle_state_history(store, P)
    assert [x.revision for x in history] == list(range(len(history)))


def test_431_the_check_compares_the_written_successor(team_store):
    """Values come from the reloaded successor: a nested datetime look-alike with the genuine instant (which pydantic
    serialises from the real value) is checked - and written - as its plain value."""
    store, team = team_store
    s = _with_escalations(store, team)
    g = _t8(s, 0, success=False)
    lookalike = g.model_copy(update=_replace_delivery(g, 0, last_attempt_at=_as(_ShiftedIso, g.updated_at)))
    saved = gs.save_cycle_state(store, s, lookalike, authorization=_authorize_exact(s, lookalike))   # Step 5a
    d = saved.open_escalations[0].deliveries[0]
    assert type(d.last_attempt_at) is datetime and d.last_attempt_at == g.updated_at


def test_431_pure_validate_escalation_changes_accepts_every_genuine_kind(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    for genuine in (_t6(s, team, reading_id="p1")[0], _t8(s, 0, success=False), _t9(s, team)):
        validate_escalation_changes(s, genuine, genuine)
    validate_escalation_changes(s, s, s)                                       # no escalation change at all


# ------------------------------------------------------------------ 4.3.1 review M-1: combinations only E4 rejects
E4_ONLY = ["escalations: one transition makes at most one escalation change (T6, T7, T8 or T9)"]


@pytest.mark.parametrize("combination", ["T6 + T8", "T8 on two escalations", "T9 + T8"])
def test_431_e4_two_otherwise_genuine_escalation_changes_in_one_revision_are_rejected_by_e4(team_store, combination):
    """Each part is a genuine change that every other rule accepts; only E4 (one change per transition) refuses the
    combination - the problem list is exactly E4's."""
    store, team = team_store
    if combination == "T6 + T8":
        s = _with_escalations(store, team)
        combined = _t8(_t6(s, team, reading_id="c1")[0], 0, success=False, e_index=0)
    elif combination == "T8 on two escalations":
        s = _two_open(store, team)
        combined = _t8(_t8(s, 0, success=False, e_index=0), 0, success=False, e_index=1)
    else:
        s = _two_open(store, team)
        combined = _t8(_t9(s, team, index=0), 0, success=False, e_index=0)
    e = _refused(store, s, combined.model_copy(update={"revision": s.revision + 1}))
    assert e.problems == E4_ONLY


# ------------------------------------------------------------------ 4.3.1 review H-1: timestamps are instants
PLUS3 = timezone(timedelta(hours=3))
NOW_PLUS3 = datetime(2026, 11, 18, 11, 0, tzinfo=PLUS3)                     # = 08:00 UTC


def _critical_at(state, team, reading_id, now):
    a = classify_reading(reading_id=reading_id, value_mg_dl=CRITICAL_LOW, taken_at=now, now=now)
    return record_critical_event(state, assessment=a, care_team=team, now=now)


def test_431_h1_a_non_utc_t6_t8_t9_t1_lifecycle_is_saved(team_store):
    """Aware +03:00 timestamps throughout. Storage writes updated_at in UTC while nested timestamps keep +03:00 -
    the same instants, which must compare equal."""
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, NOW_PLUS3)
    s1, dec = _critical_at(s0, team, "tz1", NOW_PLUS3)
    s1 = gs.save_cycle_state(store, s0, s1)                                    # T6
    now = NOW_PLUS3
    failed_once = False
    for i, d in enumerate(s1.open_escalations[0].deliveries):
        if d.status != DeliveryStatus.PENDING:
            continue
        if not failed_once:                                                    # T8 failed, then the retry below
            now += timedelta(minutes=1)
            s1 = gs.save_cycle_state(store, s1, record_alert_delivery(
                s1, escalation_id=dec.escalation_id, recipient=d.recipient, success=False, now=now)[0])
            failed_once = True
        now += timedelta(minutes=1)
        s1 = gs.save_cycle_state(store, s1, record_alert_delivery(
            s1, escalation_id=dec.escalation_id, recipient=d.recipient, success=True, now=now,
            external_alert_id=f"alert_{d.recipient.value}")[0])                # T8 sent
    assert s1.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    stored_raw = store.get(gs.CYCLE_STATES, gs._state_id(P, s1.revision))
    assert stored_raw["updated_at"].endswith("Z")                              # stored format unchanged: UTC ...
    assert stored_raw["open_escalations"][0]["deliveries"][-1]["last_attempt_at"].endswith("+03:00")   # ... nested +03
    now += timedelta(minutes=1)
    s2 = gs.save_cycle_state(store, s1, acknowledge_medical_follow_up(
        s1, escalation_id=dec.escalation_id, actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=now))
    assert s2.status == CycleStatus.READY_FOR_INITIAL_PLAN and s2.escalation_history[0].acknowledged_at == now  # T9
    res = gs.start_plan(store, P, "req1", _build, now + timedelta(minutes=1))  # T1
    assert res.outcome == gs.StartOutcome.STARTED
    assert [x.revision for x in gs.cycle_state_history(store, P)] == list(range(s2.revision + 2))


def _non_utc_open(store, team):
    s0 = gs.get_or_create_cycle_state(store, P, NOW_PLUS3)
    s1, dec = _critical_at(s0, team, "tz1", NOW_PLUS3)
    return gs.save_cycle_state(store, s0, s1), dec


def test_431_h1_the_same_instant_in_utc_is_equal(team_store):
    """Controls: a delivery attempt / an acknowledgement given as the UTC equivalent of the +03:00 updated_at is the
    same instant and is accepted."""
    store, team = team_store
    s1, dec = _non_utc_open(store, team)
    later = NOW_PLUS3 + timedelta(minutes=1)
    t8 = record_alert_delivery(s1, escalation_id=dec.escalation_id, recipient=s1.open_escalations[0].deliveries[0].recipient,
                               success=False, now=later)[0]
    as_utc = t8.model_copy(update=_replace_delivery(t8, 0, last_attempt_at=later.astimezone(timezone.utc)))
    s2 = gs.save_cycle_state(store, s1, as_utc, authorization=_authorize_exact(s1, as_utc))   # Step 5a
    assert s2.open_escalations[0].deliveries[0].last_attempt_at == later
    t9 = acknowledge_medical_follow_up(s2, escalation_id=dec.escalation_id, actor_role="doctor",
                                       actor_id=team.doctor_id, care_team=team, now=later + timedelta(minutes=1))
    t9 = t9.model_copy(update=_replace_history(t9, acknowledged_at=(later + timedelta(minutes=1)).astimezone(timezone.utc)))
    assert gs.save_cycle_state(store, s2, t9, authorization=_authorize_exact(s2, t9)).escalation_history[0] \
        .acknowledged_at == later + timedelta(minutes=1)                                     # Step 5a: exact successor


@pytest.mark.parametrize("which", ["last_attempt_at", "acknowledged_at"])
def test_431_h1_a_different_instant_is_still_rejected_in_any_zone(team_store, which):
    """One second off - written in the other zone - is a different instant: still refused, nothing written."""
    store, team = team_store
    s1, dec = _non_utc_open(store, team)
    later = NOW_PLUS3 + timedelta(minutes=1)
    off = (later + timedelta(seconds=1)).astimezone(timezone.utc)
    if which == "last_attempt_at":
        t8 = record_alert_delivery(s1, escalation_id=dec.escalation_id,
                                   recipient=s1.open_escalations[0].deliveries[0].recipient, success=False, now=later)[0]
        _has(_refused(store, s1, t8.model_copy(update=_replace_delivery(t8, 0, last_attempt_at=off))),
             "last_attempt_at must be updated_at")
    else:
        t9 = acknowledge_medical_follow_up(s1, escalation_id=dec.escalation_id, actor_role="doctor",
                                           actor_id=team.doctor_id, care_team=team, now=later)
        _has(_refused(store, s1, t9.model_copy(update=_replace_history(t9, acknowledged_at=off))),
             "acknowledged_at = updated_at")


# ================================================================== Mini-task 4.4, item H-2: new escalations are trusted T6
# A new escalation (an id the stored previous state has in neither list) must be exactly ONE open, appended,
# unacknowledged escalation as record_critical_event builds it: a usable trusted CRITICAL rule, the derived flag /
# summary / dedupe key / plan ids, triggered at updated_at, and deliveries rebuilt from the trusted rule and the care
# team storage resolves itself. Limits: id format and episode prefix are structural only; the reading itself (U3) is
# not verified - unstored readings stay accepted.
from app.gmp.contracts.cycle import InvalidNewEscalation, new_escalation_ids, validate_new_escalations   # noqa: E402


def _newest(state):
    return state.open_escalations[-1]


def _label(state):
    return f"new escalation {_newest(state).escalation_id!r}"


def _with_newest(state, **changes):
    return {"open_escalations": [*state.open_escalations[:-1], _newest(state).model_copy(update=changes)]}


def _with_newest_evidence(state, **changes):
    return _with_newest(state, evidence=_newest(state).evidence.model_copy(update=changes))


def _with_newest_deliveries(state, change):
    return _with_newest(state, deliveries=change(list(_newest(state).deliveries)))


def _team_for(store, doctor=True, caregiver=True):
    seed_relationships(store, P, doctor_id="docA" if doctor else None, caregiver_id="cgA" if caregiver else None)
    return gt.resolve_care_team(store, P)


def _genesis_t6(store, team, reading="h1"):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    return s0, _t6(s0, team, reading_id=reading)[0]


def _only_h2(error, state, fragment):
    """Every problem is an H-2 problem about this new escalation, and the intended one is among them."""
    assert isinstance(error, InvalidNewEscalation)
    assert all(problem.startswith(_label(state)) for problem in error.problems), error.problems
    return _has(error, fragment)


# ------------------------------------------------------------------ X1-X3 (the 4.3.1 review's H-2 forgeries)
DELIVERIES_PROBLEM = "deliveries must be exactly the initial deliveries of the trusted rule for the current care team"


def test_h2_x1_a_new_escalation_without_deliveries_is_rejected(team_store):
    """Storage: E10 refuses it first (an empty list counts as delivered). H-2 alone refuses it as well (pure)."""
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    forged = g.model_copy(update=_with_newest_deliveries(g, lambda d: []))
    _refused(store, s0, forged, error=(InvalidEscalationChange, InvalidNewEscalation))
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s0, forged, forged, team)
    _only_h2(e.value, forged, DELIVERIES_PROBLEM)


def test_h2_x2_no_deliveries_with_awaiting_follow_up_is_rejected(team_store):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    forged = g.model_copy(update={**_with_newest_deliveries(g, lambda d: []),
                                  "status": CycleStatus.AWAITING_MEDICAL_FOLLOW_UP})
    _only_h2(_refused(store, s0, forged, error=InvalidNewEscalation), forged, DELIVERIES_PROBLEM)


def test_h2_x3_already_delivered_initial_deliveries_are_rejected(team_store):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    sent = lambda d: [x.model_copy(update={"status": DeliveryStatus.SENT, "attempts": 1, "last_attempt_at": g.updated_at,  # noqa: E731
                                           "sent_at": g.updated_at, "external_alert_id": "a" * 32}) for x in d]
    forged = g.model_copy(update={**_with_newest_deliveries(g, sent), "status": CycleStatus.AWAITING_MEDICAL_FOLLOW_UP})
    _only_h2(_refused(store, s0, forged, error=InvalidNewEscalation), forged, DELIVERIES_PROBLEM)


# ------------------------------------------------------------------ initial delivery records
def _by(d, recipient):
    return next(x for x in d if x.recipient == recipient)


INITIAL_DELIVERY_ATTACKS = {
    "caregiver delivery missing": lambda d: [x for x in d if x.recipient != Recipient.CAREGIVER],
    "doctor delivery duplicated": lambda d: [*d, _by(d, Recipient.DOCTOR)],
    "an extra delivery": lambda d: [*d, d[0].model_copy(update={"dedupe_key": d[0].dedupe_key + ":extra"})],
    "deliveries reordered": lambda d: list(reversed(d)),
    "doctor channel switched": lambda d: [x.model_copy(update={"channel": DeliveryChannel.EXISTING_ALERT_SERVICE})
                                          if x.recipient == Recipient.DOCTOR else x for x in d],
    "linked caregiver marked not_applicable": lambda d: [x.model_copy(update={"status": DeliveryStatus.NOT_APPLICABLE})
                                                         if x.recipient == Recipient.CAREGIVER else x for x in d],
    "a forged recipient": lambda d: [d[0].model_copy(update={"recipient": Recipient.DOCTOR}), *d[1:]],
    "attempts already 1": lambda d: [d[0].model_copy(update={"attempts": 1}), *d[1:]],
    "an alert id pre-filled": lambda d: [d[0].model_copy(update={"external_alert_id": "a" * 32}), *d[1:]],
    "a delivery dedupe key edited": lambda d: [d[0].model_copy(update={"dedupe_key": "other"}), *d[1:]],
    "a detail added": lambda d: [d[0].model_copy(update={"detail": "invented"}), *d[1:]],
    "last_attempt_at pre-filled": lambda d: [d[0].model_copy(update={"last_attempt_at": T0}), *d[1:]],
    "one delivery already sent": lambda d: [d[0].model_copy(update={"status": DeliveryStatus.SENT, "attempts": 1,
                                                                    "last_attempt_at": T0, "sent_at": T0}), *d[1:]],
}


@pytest.mark.parametrize("attack", sorted(INITIAL_DELIVERY_ATTACKS))
def test_h2_initial_deliveries_must_be_exactly_the_trusted_ones(team_store, attack):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    forged = g.model_copy(update=_with_newest_deliveries(g, INITIAL_DELIVERY_ATTACKS[attack]))
    e = _refused(store, s0, forged, error=InvalidNewEscalation)
    assert e.problems == [f"{_label(forged)}: {DELIVERIES_PROBLEM}"]


def test_h2_a_missing_caregiver_cannot_be_claimed_pending(store):
    team = _team_for(store, caregiver=False)
    s0, g = _genesis_t6(store, team)
    assert _by(_newest(g).deliveries, Recipient.CAREGIVER).status == DeliveryStatus.NOT_APPLICABLE
    forged = g.model_copy(update=_with_newest_deliveries(g, lambda d: [
        x.model_copy(update={"status": DeliveryStatus.PENDING, "detail": None}) if x.recipient == Recipient.CAREGIVER
        else x for x in d]))
    _only_h2(_refused(store, s0, forged, error=InvalidNewEscalation), forged, DELIVERIES_PROBLEM)


# ------------------------------------------------------------------ the care team is resolved by storage itself
def test_h2_a_t6_built_for_a_care_team_that_changed_is_rejected(store):
    """Decision 1: built while the caregiver was linked, saved after the link was removed - rebuild required."""
    team = _team_for(store)
    s0, g = _genesis_t6(store, team)
    store.delete("caregiver_links", P)
    _only_h2(_refused(store, s0, g, error=InvalidNewEscalation), g, DELIVERIES_PROBLEM)
    rebuilt = _t6(s0, gt.resolve_care_team(store, P), reading_id="h1")[0]       # with the current care team: saved
    assert gs.save_cycle_state(store, s0, rebuilt) == gs.load_cycle_state(store, P)


def test_h2_a_t6_built_before_a_caregiver_was_linked_is_rejected(store):
    team = _team_for(store, caregiver=False)
    s0, g = _genesis_t6(store, team)
    seed_relationships(store, P, doctor_id="docA", caregiver_id="cgA")          # the caregiver is linked now
    _only_h2(_refused(store, s0, g, error=InvalidNewEscalation), g, DELIVERIES_PROBLEM)


def test_h2_an_unresolvable_care_team_rejects_the_save_without_any_write(store):
    team = _team_for(store)
    s0, g = _genesis_t6(store, team)
    store.delete("users", P)                                                   # the patient account is gone
    e = _refused(store, s0, g, error=InvalidNewEscalation)
    assert len(e.problems) == 1 and e.problems[0].startswith("care_team: the trusted care team cannot be resolved")


def test_h2_the_validator_accepts_only_a_care_team_issued_for_this_patient(store):
    team = _team_for(store)
    seed_relationships(store, "patB", doctor_id="docB", caregiver_id="cgB")
    s0, g = _genesis_t6(store, team)
    for wrong in (gt.resolve_care_team(store, "patB"), {"doctor_id": "docA"}, None):
        with pytest.raises(InvalidNewEscalation) as e:
            validate_new_escalations(s0, g, g, wrong)
        assert len(e.value.problems) == 1 and e.value.problems[0].startswith("care_team: ")
    validate_new_escalations(s0, g, g, team)                                   # the genuine one passes


# ------------------------------------------------------------------ escalation content
ESCALATION_ATTACKS = {   # name: (change(state) -> update, expected problem fragment)
    "acknowledged_by set (F-3)": (lambda g: _with_newest(g, acknowledged_by="docA"), "never already acknowledged"),
    "acknowledged_at set (F-3)": (lambda g: _with_newest(g, acknowledged_at=g.updated_at), "never already acknowledged"),
    "both acknowledgement fields (A4)": (lambda g: _with_newest(g, acknowledged_by="docA", acknowledged_at=g.updated_at),
                                         "never already acknowledged"),
    "summary edited": (lambda g: _with_newest_evidence(g, summary="edited"), "the evidence summary must be"),
    "flag not derived from the reading": (lambda g: _with_newest_evidence(g, safety_flag_ids=["flg_other"]),
                                          "the flag must be exactly flg_<reading id>_<rule id>"),
    "two readings": (lambda g: _with_newest_evidence(g, reading_ids=["h1", "h2"]), "exactly one reading"),
    "a plan claimed although none is active": (lambda g: _with_newest_evidence(g, plan_ids=["plan_x"]),
                                               "plan_ids must be the stored state's active plan"),
    "an abnormal rule": (lambda g: _with_newest(g, rule_id="abnormal_low_reading"), "usable critical rule"),
    "an unknown rule": (lambda g: _with_newest(g, rule_id="made_up_rule"), "usable critical rule"),
    "the other critical rule": (lambda g: _with_newest(g, rule_id="critical_high_reading"),
                                "the flag must be exactly flg_<reading id>_<rule id>"),
    "an episode of another rule": (lambda g: _with_newest(g, episode_id="ep_critical_high_reading_h1"),
                                   "the episode must belong to rule"),
    "a bare episode prefix": (lambda g: _with_newest(g, episode_id="ep_critical_low_reading_"),
                              "the episode must belong to rule"),
    "dedupe key edited": (lambda g: _with_newest(g, dedupe_key="critical:patA:other"), "dedupe_key must be"),
    "triggered at another time": (lambda g: _with_newest(g, triggered_at=g.updated_at + timedelta(hours=1)),
                                  "triggered_at must be updated_at"),
    "an id not generated": (lambda g: _with_newest(g, escalation_id="esc_FORGED"), "generated form esc_"),
}


@pytest.mark.parametrize("attack", sorted(ESCALATION_ATTACKS))
def test_h2_the_new_escalation_content_must_be_what_t6_creates(team_store, attack):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    change, fragment = ESCALATION_ATTACKS[attack]
    forged = g.model_copy(update=change(g))
    _only_h2(_refused(store, s0, forged, error=InvalidNewEscalation), forged, fragment)


def test_h2_a_consecutive_plans_reason_on_a_new_escalation_is_rejected(team_store):
    """F-1 refuses it first in storage; H-2 refuses it on its own as well (pure)."""
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    forged = g.model_copy(update=_with_newest(g, reason=EscalationReason.CONSECUTIVE_UNSUCCESSFUL_PLANS))
    _refused(store, s0, forged, error=(EvaluationNotPermitted, InvalidNewEscalation))
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s0, forged, forged, team)
    _only_h2(e.value, forged, "usable critical rule")


def test_h2_a_new_escalation_interrupting_a_plan_must_name_that_plan(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    g = _t6(s1, team, reading_id="h1")[0]
    assert _newest(g).evidence.plan_ids == [s1.active_plan_id]
    forged = g.model_copy(update=_with_newest_evidence(g, plan_ids=[]))
    _refused(store, s1, forged, error=(EvaluationNotPermitted, InvalidNewEscalation))   # 4.3 sees it first
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s1, forged, forged, team)
    _only_h2(e.value, forged, "plan_ids must be the stored state's active plan")


def test_h2_an_unverified_continuation_needs_its_suffixed_dedupe_key(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a1 = classify_reading(reading_id="u1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s1 = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a1, care_team=team, now=T0)[0])
    a2 = classify_reading(reading_id="u2", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0, previous=a1)
    g = record_critical_event(s1, assessment=a2, care_team=team, now=T0)[0]    # same episode, NOT verified
    key = _newest(g).dedupe_key
    assert key == f"critical:{P}:{a1.episode_id}:u2"
    forged = g.model_copy(update=_with_newest(g, dedupe_key=key.rsplit(":", 1)[0]))
    _only_h2(_refused(store, s1, forged, error=InvalidNewEscalation), forged, "dedupe_key must be")
    assert gs.save_cycle_state(store, s1, g).open_escalations[-1].dedupe_key == key   # the genuine one is saved


# ------------------------------------------------------------------ A1-A3: new ids in the history; several new ones
def _acknowledged_new(state, team, reading):
    e = _newest(_t6(state, team, reading_id=reading)[0])
    return e.model_copy(update={"acknowledged_by": team.doctor_id, "acknowledged_at": state.updated_at})


def _history_bypasses(s, team):
    a1 = _next_rev(s, escalation_history=[*s.escalation_history, _acknowledged_new(s, team, "n1")])
    t9 = _t9(s, team)
    a2 = t9.model_copy(update={"escalation_history": [*t9.escalation_history, _acknowledged_new(s, team, "n2")]})
    a3 = _next_rev(s, open_escalations=[], status=CycleStatus.READY_FOR_INITIAL_PLAN,
                   escalation_history=[*s.escalation_history, _acknowledged_new(s, team, "n3")])
    return {"A1 a new id only in the history": a1, "A2 T9 plus a new history entry": a2,
            "A3 an open one dropped, a new acknowledged one in the history": a3}


@pytest.mark.parametrize("case", ["A1 a new id only in the history", "A2 T9 plus a new history entry",
                                  "A3 an open one dropped, a new acknowledged one in the history"])
def test_h2_a_new_escalation_stored_straight_into_the_history_is_rejected(team_store, case):
    """E5 refuses these first; H-2 is an independent second guard (pure below, and the probes disable E5)."""
    store, team = team_store
    s = _with_escalations(store, team)
    forged = _history_bypasses(s, team)[case]
    _refused(store, s, forged, error=(InvalidEscalationChange, InvalidNewEscalation))
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s, forged, forged, team)
    _has(e.value, "a new escalation is first stored OPEN")


def test_h2_two_new_escalations_in_one_revision_are_rejected_even_if_each_is_genuine(team_store):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    both = _t6(g, team, reading_id="h2")[0].model_copy(update={"revision": s0.revision + 1})
    _refused(store, s0, both, error=(InvalidEscalationChange, InvalidNewEscalation))     # E4 sees it first
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s0, both, both, team)
    first = both.open_escalations[0].escalation_id                             # each is a genuine T6: only the
    assert e.value.problems == ["escalations: one transition adds at most one new escalation, got 2",   # count
                                f"new escalation {first!r}: a new escalation is appended after every "  # and
                                f"existing open escalation"]                                           # order


def test_h2_a_new_escalation_repeated_in_one_revision_is_rejected(team_store):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    twice = g.model_copy(update={"open_escalations": [_newest(g), _newest(g)]})
    assert new_escalation_ids(s0, twice) == [_newest(g).escalation_id] * 2
    _refused(store, s0, twice, error=(InvalidEscalationChange, InvalidNewEscalation))
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s0, twice, twice, team)
    _has(e.value, "at most one new escalation, got 2", "appended after every existing open escalation")


# ------------------------------------------------------------------ exact types of the caller's new escalation
@pytest.mark.parametrize("target", ["rule_id", "episode_id", "dedupe_key", "summary", "snapshot_id", "plan_ids"])
def test_h2_look_alike_values_on_the_new_escalation_are_rejected(team_store, target):
    store, team = team_store
    if target == "plan_ids":
        previous, _ = _stored_t1(store)
        g = _t6(previous, team, reading_id="h1")[0]
    else:
        previous, g = _genesis_t6(store, team)
    e = _newest(g)
    if target in ("summary", "snapshot_id", "plan_ids"):
        value = {"summary": _AlwaysEqualStr(e.evidence.summary), "snapshot_id": _AlwaysEqualStr("snap"),
                 "plan_ids": [_AlwaysEqualStr(e.evidence.plan_ids[0])] if target == "plan_ids" else None}[target]
        forged = g.model_copy(update=_with_newest_evidence(g, **{target: value}))
    else:
        forged = g.model_copy(update=_with_newest(g, **{target: _AlwaysEqualStr(getattr(e, target))}))
    err = _refused(store, previous, forged, error=(InvalidNewEscalation, EvaluationNotPermitted, InvalidEscalationChange))
    if isinstance(err, InvalidNewEscalation):
        assert all(p.startswith(_label(forged)) for p in err.problems), err.problems
    with pytest.raises(InvalidNewEscalation) as pure:
        validate_new_escalations(previous, forged, g, team)                    # types from the caller's object
    _has(pure.value, "must be exactly" if target != "plan_ids" else "plan_ids must be a plain list of str")


# ------------------------------------------------------------------ genuine T6 positive controls
@pytest.mark.parametrize("doctor,caregiver", [(True, True), (True, False), (False, True), (False, False)],
                         ids=["full care team", "no caregiver", "no doctor", "neither"])
def test_h2_a_genuine_t6_is_saved_for_every_care_team(store, doctor, caregiver):
    team = _team_for(store, doctor=doctor, caregiver=caregiver)
    s0, g = _genesis_t6(store, team)
    saved = gs.save_cycle_state(store, s0, g)
    statuses = {d.recipient: d.status for d in _newest(saved).deliveries}
    assert statuses[Recipient.PATIENT] == DeliveryStatus.PENDING
    assert statuses[Recipient.DOCTOR] == (DeliveryStatus.PENDING if doctor else DeliveryStatus.NOT_APPLICABLE)
    assert statuses[Recipient.CAREGIVER] == (DeliveryStatus.PENDING if caregiver else DeliveryStatus.NOT_APPLICABLE)
    assert saved.status == CycleStatus.ESCALATION_REQUIRED


def test_h2_a_genuine_t6_interrupting_a_plan_is_saved(team_store):
    store, team = team_store
    s1, _ = _stored_t1(store)
    saved = gs.save_cycle_state(store, s1, _t6(s1, team, reading_id="h1")[0])
    assert _newest(saved).evidence.plan_ids == [s1.active_plan_id] and saved.active_plan_id is None


def test_h2_a_genuine_non_utc_t6_and_the_same_instant_in_utc_are_saved(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, NOW_PLUS3)
    g, _ = _critical_at(s0, team, "tz1", NOW_PLUS3)
    as_utc = g.model_copy(update=_with_newest(g, triggered_at=NOW_PLUS3.astimezone(timezone.utc)))
    saved = gs.save_cycle_state(store, s0, as_utc)                            # same instant, other zone: equal
    assert _newest(saved).triggered_at == NOW_PLUS3
    store2 = SqliteStore(":memory:")
    team2 = _team_for(store2)
    s0b = gs.get_or_create_cycle_state(store2, P, NOW_PLUS3)
    assert gs.save_cycle_state(store2, s0b, _critical_at(s0b, team2, "tz1", NOW_PLUS3)[0]).revision == 1


def test_h2_the_full_t6_t8_t9_t6_t1_lifecycle_is_saved(team_store):
    """Second T6 after the first episode was closed: a new episode, a plain dedupe key; then T1."""
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    s = gs.save_cycle_state(store, s0, g)                                       # T6
    for i, d in enumerate(_newest(s).deliveries):
        if d.status == DeliveryStatus.PENDING:
            s = gs.save_cycle_state(store, s, _t8(s, i, success=True, external_alert_id=f"alert_{i}"))   # T8
    s = gs.save_cycle_state(store, s, _t9(s, team))                             # T9
    s = gs.save_cycle_state(store, s, _t6(s, team, reading_id="h2")[0])        # T6 again
    assert _newest(s).dedupe_key == f"critical:{P}:ep_critical_low_reading_h2"
    s = gs.save_cycle_state(store, s, _t9(s, team))
    assert gs.start_plan(store, P, "req1", _build, T0).outcome == gs.StartOutcome.STARTED   # T1


def test_h2_transitions_without_a_new_escalation_never_need_a_care_team(team_store):
    """T7 / T8 / T9 add no escalation: the validator returns before even looking at the care team."""
    store, team = team_store
    s = _with_escalations(store, team)
    for genuine in (_t8(s, 0, success=False), _t9(s, team), s):
        assert new_escalation_ids(s, genuine) == []
        validate_new_escalations(s, genuine, genuine, None)


def test_h2_pure_the_validator_accepts_a_genuine_t6(team_store):
    store, team = team_store
    s0, g = _genesis_t6(store, team)
    assert new_escalation_ids(s0, g) == [_newest(g).escalation_id]
    validate_new_escalations(s0, g, g, team)


# ------------------------------------------------------------------ H-2 review M-1: a reading escalates only once
from app.gmp.contracts.cycle import _deliveries                                 # noqa: E402

REPEATED = "reading / flag already recorded in a stored escalation (a reading escalates once)"


def _forged_repeat(previous, team, reading, episode):
    """A NEW escalation for `reading`, every other field exactly as a trusted T6 derives it (trusted rule, summary, flag,
    stored-state dedupe key and plan ids, triggered at updated_at, unacknowledged, deliveries rebuilt for the resolved
    care team) - only the reading is a repeat. (record_critical_event itself would return the state unchanged.)"""
    rule = next(r for r in trusted_config().safety_rules if r.rule_id == "critical_low_reading")
    seen = any(e.episode_id == episode for e in [*previous.open_escalations, *previous.escalation_history])
    key = f"critical:{P}:{episode}" + (f":{reading}" if seen else "")
    base = [*previous.open_escalations, *previous.escalation_history][0]
    esc = base.model_copy(update={
        "escalation_id": "esc_0123456789ab", "reason": EscalationReason.CRITICAL_GLUCOSE_EVENT, "rule_id": rule.rule_id,
        "episode_id": episode, "triggered_at": previous.updated_at, "dedupe_key": key,
        "acknowledged_by": None, "acknowledged_at": None,
        "evidence": EscalationEvidence(summary=f"Critical glucose reading ({rule.rule_id}).",
                                       safety_flag_ids=[f"flg_{reading}_{rule.rule_id}"], reading_ids=[reading],
                                       plan_ids=[previous.active_plan_id] if previous.active_plan_id else []),
        "deliveries": _deliveries(rule.notify, team, key, rule.delivery_channels)})
    return previous.model_copy(update={"revision": previous.revision + 1, "status": CycleStatus.ESCALATION_REQUIRED,
                                       "open_escalations": [*previous.open_escalations, esc]})


def _stored_r1(store, team):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    return gs.save_cycle_state(store, s0, _t6(s0, team, reading_id="r1")[0])   # genuine T6 for reading r1


def test_m1_b1_a_second_escalation_for_the_same_reading_in_the_same_episode_is_rejected(team_store):
    store, team = team_store
    s1 = _stored_r1(store, team)
    episode = s1.open_escalations[0].episode_id
    forged = _forged_repeat(s1, team, "r1", episode)
    assert _newest(forged).dedupe_key == f"critical:{P}:{episode}:r1"          # correctly suffixed key
    e = _refused(store, s1, forged, error=InvalidNewEscalation)
    assert e.problems == [f"{_label(forged)}: {REPEATED}: ['flg_r1_critical_low_reading', 'r1']"]


def test_m1_b2_the_same_reading_under_another_episode_id_is_rejected(team_store):
    store, team = team_store
    s1 = _stored_r1(store, team)
    forged = _forged_repeat(s1, team, "r1", "ep_critical_low_reading_other")
    assert _newest(forged).dedupe_key == f"critical:{P}:ep_critical_low_reading_other"   # plain key
    e = _refused(store, s1, forged, error=InvalidNewEscalation)
    assert e.problems == [f"{_label(forged)}: {REPEATED}: ['flg_r1_critical_low_reading', 'r1']"]


def test_m1_a_reading_only_in_the_escalation_history_cannot_escalate_again(team_store):
    store, team = team_store
    s1 = _stored_r1(store, team)
    s2 = gs.save_cycle_state(store, s1, _t9(s1, team))                          # r1 now only in the history
    assert s2.open_escalations == [] and s2.escalation_history[0].evidence.reading_ids == ["r1"]
    forged = _forged_repeat(s2, team, "r1", "ep_critical_low_reading_r1")
    _only_h2(_refused(store, s2, forged, error=InvalidNewEscalation), forged, REPEATED)


def test_m1_a_reading_attached_later_by_t7_cannot_escalate_again(team_store):
    """Not only the first reading of a stored escalation counts: g2 was attached by T7 (verified continuation)."""
    store, team = team_store
    s1, t7 = _t7_ready(store, team)
    s2 = gs.save_cycle_state(store, s1, t7)
    assert s2.open_escalations[0].evidence.reading_ids == ["g1", "g2"]
    forged = _forged_repeat(s2, team, "g2", "ep_critical_low_reading_g2")
    _only_h2(_refused(store, s2, forged, error=InvalidNewEscalation), forged, REPEATED)


def test_m1_pure_the_validator_itself_refuses_a_repeated_reading(team_store):
    store, team = team_store
    s1 = _stored_r1(store, team)
    forged = _forged_repeat(s1, team, "r1", s1.open_escalations[0].episode_id)
    with pytest.raises(InvalidNewEscalation) as e:
        validate_new_escalations(s1, forged, forged, team)
    _only_h2(e.value, forged, REPEATED)


# ------------------------------------------------------------------ positive controls: genuinely new readings
def test_m1_a_new_reading_in_the_same_episode_is_still_saved_with_its_suffixed_key(team_store):
    """An UNVERIFIED continuation (same episode, new reading u2) still escalates - fail-safe - with its own key."""
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    a1 = classify_reading(reading_id="u1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0)
    s1 = gs.save_cycle_state(store, s0, record_critical_event(s0, assessment=a1, care_team=team, now=T0)[0])
    a2 = classify_reading(reading_id="u2", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0, previous=a1)
    saved = gs.save_cycle_state(store, s1, record_critical_event(s1, assessment=a2, care_team=team, now=T0)[0])
    new = saved.open_escalations[-1]
    assert new.episode_id == a1.episode_id and new.dedupe_key == f"critical:{P}:{a1.episode_id}:u2"
    assert new.evidence.reading_ids == ["u2"] and len(saved.open_escalations) == 2


def test_m1_a_new_reading_in_a_different_episode_is_still_saved(team_store):
    store, team = team_store
    s1 = _stored_r1(store, team)
    saved = gs.save_cycle_state(store, s1, _t6(s1, team, reading_id="r2")[0])
    new = saved.open_escalations[-1]
    assert new.episode_id == "ep_critical_low_reading_r2" and new.dedupe_key == f"critical:{P}:ep_critical_low_reading_r2"
    assert [e.evidence.reading_ids for e in saved.open_escalations] == [["r1"], ["r2"]]


def test_m1_the_t6_t8_t9_t6_lifecycle_with_a_new_reading_is_still_saved(team_store):
    store, team = team_store
    s = _stored_r1(store, team)                                                 # T6 r1
    for i, d in enumerate(_newest(s).deliveries):
        if d.status == DeliveryStatus.PENDING:
            s = gs.save_cycle_state(store, s, _t8(s, i, success=True, external_alert_id=f"alert_{i}"))   # T8
    s = gs.save_cycle_state(store, s, _t9(s, team))                             # T9
    s = gs.save_cycle_state(store, s, _t6(s, team, reading_id="r2")[0])        # T6, a new reading: saved
    assert [e.evidence.reading_ids for e in [*s.escalation_history, *s.open_escalations]] == [["r1"], ["r2"]]
    replay, decision = record_critical_event(s, assessment=classify_reading(
        reading_id="r1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0), care_team=team, now=T0)
    assert decision.duplicate and replay == s                                   # r1 again: the genuine no-op


# ================================================================== Mini-task F3 (4.2 review, second half)
# PlanCycleState._consistent: active_plan_id, active_plan_kind and active_plan_duration are set together or not at
# all. Every transition writes them together (genesis / T1 / evaluation / T6 interruption); T6 without a plan, T7,
# T8 and T9 leave them unchanged - so a kind or duration without a plan id was never legitimate.
F3_NO_ID = "without an active plan, active_plan_kind and active_plan_duration must be None"
F3_NEEDS_BOTH = "an active plan needs active_plan_kind and active_plan_duration"
F3_STRAY = {"kind only": {"active_plan_kind": PlanKind.INITIAL},
            "duration only": {"active_plan_duration": PlanDuration.SEVEN_DAYS},
            "kind and duration without id": {"active_plan_kind": PlanKind.INITIAL,
                                             "active_plan_duration": PlanDuration.SEVEN_DAYS}}


def _f3_state(**fields):
    return PlanCycleState(patient_id=P, cycle_id="cyc_0123456789ab", updated_at=T0, **fields)


@pytest.mark.parametrize("case", sorted(F3_STRAY))
def test_f3_a_kind_or_duration_without_a_plan_id_is_invalid(case):
    with pytest.raises(ValueError, match=F3_NO_ID):
        _f3_state(**F3_STRAY[case])
    with pytest.raises(ValueError, match=F3_NO_ID):                            # validating plain data too
        PlanCycleState.model_validate({**new_cycle_state(P, T0).model_dump(mode="json"),
                                       **{k: v.value for k, v in F3_STRAY[case].items()}})


@pytest.mark.parametrize("missing", ["active_plan_kind", "active_plan_duration"])
def test_f3_a_plan_id_without_kind_or_duration_is_still_invalid(missing):
    fields = {"status": CycleStatus.PLAN_ACTIVE, "active_plan_id": "plan_x", "active_plan_kind": PlanKind.INITIAL,
              "active_plan_duration": PlanDuration.SEVEN_DAYS}
    fields.pop(missing)
    with pytest.raises(ValueError, match=F3_NEEDS_BOTH):
        _f3_state(**fields)


def test_f3_all_three_none_and_all_three_set_are_valid():
    assert _f3_state().active_plan_id is None                                  # all three None (the default)
    active = _f3_state(status=CycleStatus.PLAN_ACTIVE, active_plan_id="plan_x", active_plan_kind=PlanKind.INITIAL,
                       active_plan_duration=PlanDuration.SEVEN_DAYS, plans_in_cycle=1)        # 2.0.0: P1 uses slot 1
    assert (active.active_plan_id, active.active_plan_kind, active.active_plan_duration) == (
        "plan_x", PlanKind.INITIAL, PlanDuration.SEVEN_DAYS)
    assert PlanCycleState.model_validate(active.model_dump(mode="json")) == active


@pytest.mark.parametrize("case", sorted(F3_STRAY))
def test_f3_loading_a_stored_document_with_stray_active_plan_fields_is_rejected(store, case):
    s0 = gs.get_or_create_cycle_state(store, P, T0)
    raw = {**gs._dump(gs.CYCLE, s0), **{k: v.value for k, v in F3_STRAY[case].items()}, "revision": 1}
    store.create(gs.CYCLE_STATES, gs._state_id(P, 1), raw)                     # a record written past storage
    with pytest.raises(ValueError, match=F3_NO_ID):
        gs.load_cycle_state(store, P)


@pytest.mark.parametrize("case", sorted(F3_STRAY))
def test_f3_the_genesis_check_still_names_exactly_the_mutated_fields(case):
    """model_copy() skips the model validators: validate_genesis still reports the mutated field(s) itself."""
    mutated = new_cycle_state(P, T0).model_copy(update=F3_STRAY[case])
    with pytest.raises(InvalidGenesis) as e:
        validate_genesis(mutated)
    assert sorted(_fields(e.value)) == sorted(F3_STRAY[case])


@pytest.mark.parametrize("case", sorted(F3_STRAY))
@pytest.mark.parametrize("start", ["genesis", "escalation open", "after T9"])
def test_f3_storage_rejects_stray_active_plan_fields_without_any_write(team_store, start, case):
    store, team = team_store
    s = gs.get_or_create_cycle_state(store, P, T0)
    if start != "genesis":
        s = gs.save_cycle_state(store, s, _t6(s, team, reading_id="f3")[0])
    if start == "after T9":
        s = gs.save_cycle_state(store, s, _t9(s, team))
    e = _refused(store, s, s.model_copy(update={"revision": s.revision + 1, **F3_STRAY[case]}), error=InvalidCycleState)
    assert e.problems[0].startswith("state: not a valid PlanCycleState")


@pytest.mark.parametrize("transition", ["T6 without a plan", "T8", "T9"])
def test_f3_stray_fields_cannot_ride_along_with_a_genuine_transition(team_store, transition):
    store, team = team_store
    if transition == "T6 without a plan":
        previous = gs.get_or_create_cycle_state(store, P, T0)
        genuine = _t6(previous, team, reading_id="f3")[0]
    else:
        previous = _with_escalations(store, team)
        genuine = _t8(previous, 0, success=False) if transition == "T8" else _t9(previous, team)
    _refused(store, previous, genuine.model_copy(update={"active_plan_kind": PlanKind.INITIAL,
                                                          "active_plan_duration": PlanDuration.SEVEN_DAYS}),
             error=InvalidCycleState)
    assert gs.save_cycle_state(store, previous, genuine).active_plan_kind is None   # the genuine one is saved


def test_f3_the_legitimate_lifecycle_keeps_the_three_fields_consistent(team_store):
    """T0 -> T1 -> T6 (interrupting) -> T8 -> T9 -> T1: every stored revision has all three set or none."""
    store, team = team_store
    s1, _ = _stored_t1(store)                                                  # T0 + T1
    s = gs.save_cycle_state(store, s1, _t6(s1, team, reading_id="f3")[0])     # T6 interrupting the plan
    s = gs.save_cycle_state(store, s, _t8(s, 0, success=False))                # T8
    s = gs.save_cycle_state(store, s, _t9(s, team))                            # T9
    assert gs.start_plan(store, P, "req2", _build, T0).outcome == gs.StartOutcome.STARTED   # T1 again
    for state in gs.cycle_state_history(store, P):
        fields = (state.active_plan_id, state.active_plan_kind, state.active_plan_duration)
        assert all(f is None for f in fields) or all(f is not None for f in fields), (state.revision, fields)
    assert [x.active_plan_id is not None for x in gs.cycle_state_history(store, P)] == [False, True, False, False,
                                                                                        False, True]


# ================================================================== D4: a new revision must record a real transition
# Every transition function changes a field besides `revision` / `updated_at`; their no-op replays return the SAME
# revision (storage's replay path, which writes nothing). A new revision that changes nothing else is refused - the
# last check before the write (validate_real_transition).
from app.gmp.contracts.cycle import validate_real_transition                    # noqa: E402

D4_PROBLEM = "state: a new revision must record a transition; only revision / updated_at changed"


def _d4_start(store, team, start):
    if start == "genesis":
        return gs.get_or_create_cycle_state(store, P, T0)
    if start == "plan active":
        return _stored_t1(store)[0]
    return _with_escalations(store, team)                                      # escalation open, history of one


D4_NO_CHANGE = {
    "timestamp only": lambda s: {"updated_at": s.updated_at + timedelta(minutes=1)},
    "nothing at all": lambda s: {},
    "the same instant in another zone": lambda s: {"updated_at": s.updated_at.astimezone(PLUS3)},
}


@pytest.mark.parametrize("variant", sorted(D4_NO_CHANGE))
@pytest.mark.parametrize("start", ["genesis", "plan active", "escalation open"])
def test_d4_a_revision_without_a_transition_is_rejected_without_any_write(team_store, start, variant):
    store, team = team_store
    s = _d4_start(store, team, start)
    forged = s.model_copy(update={"revision": s.revision + 1, **D4_NO_CHANGE[variant](s)})
    e = _refused(store, s, forged, error=InvalidCycleState)
    assert e.problems == [D4_PROBLEM]


def test_d4_pure_the_rule_ignores_only_revision_and_updated_at(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    with pytest.raises(InvalidCycleState) as e:
        validate_real_transition(s, s.model_copy(update={"revision": s.revision + 1,
                                                         "updated_at": s.updated_at + timedelta(days=1)}))
    assert e.value.problems == [D4_PROBLEM]
    validate_real_transition(s, s.model_copy(update={"data_collection_focus": True}))   # any other field counts


@pytest.mark.parametrize("transition", ["T1", "T6 without a plan", "T6 interrupting a plan", "T7", "T8", "T9"])
def test_d4_every_genuine_transition_is_still_saved(team_store, transition):
    store, team = team_store
    if transition == "T1":
        previous = gs.get_or_create_cycle_state(store, P, T0)
        _store_plan(store, _plan_doc(previous))
        genuine = _t1(previous)
    elif transition == "T6 without a plan":
        previous = gs.get_or_create_cycle_state(store, P, T0)
        genuine = _t6(previous, team, reading_id="d4")[0]
    elif transition == "T6 interrupting a plan":
        previous = _stored_t1(store)[0]
        genuine = _t6(previous, team, reading_id="d4")[0]
    elif transition == "T7":
        previous, genuine = _t7_ready(store, team)
    elif transition == "T8":
        previous = _with_escalations(store, team)
        genuine = _t8(previous, 0, success=False)
    else:
        previous = _with_escalations(store, team)
        genuine = _t9(previous, team)
    validate_real_transition(previous, genuine)
    saved = gs.save_cycle_state(store, previous, genuine)
    assert saved == gs.load_cycle_state(store, P) and saved.revision == previous.revision + 1


def test_d4_a_failed_delivery_retry_is_a_real_transition(team_store):
    """A second failed attempt changes only the delivery's attempts / last_attempt_at - still a real change."""
    store, team = team_store
    s = _with_escalations(store, team)
    s = gs.save_cycle_state(store, s, _t8(s, 0, success=False))
    retried = _t8(s, 0, success=False)
    assert gs.save_cycle_state(store, s, retried).open_escalations[0].deliveries[0].attempts == 2


def test_d4_a_genuine_non_utc_transition_is_saved(team_store):
    store, team = team_store
    s0 = gs.get_or_create_cycle_state(store, P, NOW_PLUS3)
    assert gs.save_cycle_state(store, s0, _critical_at(s0, team, "d4tz", NOW_PLUS3)[0]).revision == 1


def test_d4_the_exact_replay_still_returns_the_stored_state_and_writes_nothing(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    before = _snapshot(store)
    assert gs.save_cycle_state(store, s, s) == s                               # same revision: the replay path
    assert _snapshot(store) == before
    replay, decision = record_critical_event(s, assessment=classify_reading(          # a transition function's no-op
        reading_id="o1", value_mg_dl=CRITICAL_LOW, taken_at=T0, now=T0), care_team=team, now=T0)
    assert decision.duplicate and replay == s and gs.save_cycle_state(store, s, replay) == s
    assert _snapshot(store) == before


# ------------------------------------------------------------------ Step 5a migration (test-only principals)
import sys as _sys                                                               # noqa: E402

from gmp_trust_helpers import AuthorizedTransitions                              # noqa: E402


@pytest.fixture(autouse=True)
def _authorized_t8_t9(monkeypatch):
    """Step 5a: storage requires an authorization for T8 / T9. Genuine T8 / T9 built in this file go through the
    authorized entry points with TEST principals and carry their authorization to save_cycle_state. Unauthorized or
    forged T8 / T9 (pure app.gmp.contracts.cycle calls, model_copy forgeries) carry none."""
    return AuthorizedTransitions().install(monkeypatch, _sys.modules[__name__])


# ================================================================== Step 5a: T8 / T9 transition authorization
# Storage requires an authorization for exactly the change for T8 (delivery update) and T9 (doctor follow-up),
# verified last; consumed by the atomic create of revision P+1. Principals here are TEST-ONLY (not real user
# authentication - Stage 5b). A T8 authorization never proves that an alert was actually delivered (Stage 5c).
import hashlib                                                                   # noqa: E402
import json                                                                      # noqa: E402
from pathlib import Path                                                         # noqa: E402

from app.gmp import authorization as ga                                          # noqa: E402
from app.gmp.authorization import TransitionAuthorization, TransitionNotAuthorized, state_fingerprint  # noqa: E402
from app.gmp.contracts import cycle as cycle_mod                                 # noqa: E402
from app.gmp.contracts.cycle import escalation_change_kind                       # noqa: E402
from app.gmp.contracts.trust import TrustedPrincipal                             # noqa: E402
from app.store import StoreUnavailable                                           # noqa: E402
from gmp_trust_helpers import (FailingConnection, delivery_service, doctor_principal, durable_ids,  # noqa: E402
                               make_principal)


def _authorize_exact(previous, successor, principal=None):
    """Test-only: an authorization for EXACTLY this successor (for tests that save a deliberately built successor)."""
    kind, details = escalation_change_kind(previous, successor)
    if kind == "t8":
        params = {"escalation_id": details["escalation_id"], "recipient": details["recipient"],
                  "success": details["status"] == "sent"}
        return ga._issue(action=ga.ACTION_T8, previous=previous, successor=successor, params=params,
                         principal=principal or delivery_service())
    return ga._issue(action=ga.ACTION_T9, previous=previous, successor=successor,
                     params={"escalation_id": details["escalation_id"]},
                     principal=principal or doctor_principal(details["acknowledged_by"]))


def _authorized_t8(state, d_index=0, success=False, e_index=0, now=T0, **kwargs):
    esc = state.open_escalations[e_index]
    new, _, authorization = ga.authorized_alert_delivery(
        state, principal=delivery_service(), escalation_id=esc.escalation_id, recipient=esc.deliveries[d_index].recipient,
        success=success, now=now, **kwargs)
    return new, authorization


def _authorized_t9(state, team, index=0, now=T0):
    return ga.authorized_medical_follow_up(state, principal=doctor_principal(team.doctor_id),
                                           escalation_id=state.open_escalations[index].escalation_id,
                                           care_team=team, now=now)


def _pure_t8(state, d_index=0, success=False, now=T0):
    esc = state.open_escalations[0]
    return cycle_mod.record_alert_delivery(state, escalation_id=esc.escalation_id,
                                           recipient=esc.deliveries[d_index].recipient, success=success, now=now)[0]


def _pure_t9(state, team, now=T0):
    return cycle_mod.acknowledge_medical_follow_up(state, escalation_id=state.open_escalations[0].escalation_id,
                                                   actor_role="doctor", actor_id=team.doctor_id, care_team=team, now=now)


def _not_authorized(store, previous, new, authorization, fragment):
    e = _refused(store, previous, new, error=TransitionNotAuthorized) if authorization is None else None
    if e is None:
        before = _snapshot(store)
        with pytest.raises(TransitionNotAuthorized) as caught:
            gs.save_cycle_state(store, previous, new, authorization=authorization)
        assert _snapshot(store) == before and gs.load_cycle_state(store, P) == previous
        e = caught.value
    _has(e, fragment)
    return e


# ------------------------------------------------------------------ genuine authorized T8 / T9 are saved
def test_s5a_authorized_t8_failed_retry_sent_and_t9_are_saved(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    for success in (False, False):                                              # a failed attempt, then a retry
        new, a = _authorized_t8(s, 0, success=success)
        s = gs.save_cycle_state(store, s, new, authorization=a)
    for i, d in enumerate(s.open_escalations[0].deliveries):
        if d.status in (DeliveryStatus.PENDING, DeliveryStatus.FAILED):
            new, a = _authorized_t8(s, i, success=True, external_alert_id=f"alert_{i}")
            s = gs.save_cycle_state(store, s, new, authorization=a)
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    new, a = _authorized_t9(s, team)
    saved = gs.save_cycle_state(store, s, new, authorization=a)
    assert saved == gs.load_cycle_state(store, P) and saved.escalation_history[-1].acknowledged_by == team.doctor_id


def test_s5a_non_utc_authorized_t8_and_t9_are_saved(team_store):
    store, team = team_store
    s1, _ = _non_utc_open(store, team)
    later = NOW_PLUS3 + timedelta(minutes=1)
    new, a = _authorized_t8(s1, 0, success=False, now=later)
    s2 = gs.save_cycle_state(store, s1, new, authorization=a)
    new, a = _authorized_t9(s2, team, now=later + timedelta(minutes=1))
    assert gs.save_cycle_state(store, s2, new, authorization=a).escalation_history[0].acknowledged_by == team.doctor_id


def test_s5a_a_delivery_that_is_already_final_needs_no_save_and_gets_no_authorization(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    i = _channel_index(s, DeliveryChannel.PLAN_ESCALATION)
    new, a = _authorized_t8(s, i, success=True)
    s = gs.save_cycle_state(store, s, new, authorization=a)
    again, sent, none = ga.authorized_alert_delivery(s, principal=delivery_service(),
                                                     escalation_id=s.open_escalations[0].escalation_id,
                                                     recipient=s.open_escalations[0].deliveries[i].recipient,
                                                     success=True, now=T0)
    assert again is s and sent is False and none is None


# ------------------------------------------------------------------ missing / unexpected authorization
@pytest.mark.parametrize("kind", ["t8", "t9"])
def test_s5a_an_unauthorized_t8_or_t9_is_rejected_without_any_write(team_store, kind):
    store, team = team_store
    s = _with_escalations(store, team)
    new = _pure_t8(s) if kind == "t8" else _pure_t9(s, team)
    e = _not_authorized(store, s, new, None, "needs an authorization")
    assert e.problems == [f"authorization: a {ga._ACTIONS[kind]} transition needs an authorization"]


def test_s5a_an_authorization_on_a_transition_that_needs_none_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _, a = _authorized_t8(s)
    t6 = _t6(s, team, reading_id="s5a")[0]                                     # T6 needs no authorization
    _not_authorized(store, s, t6, a, "this transition needs no authorization")


# ------------------------------------------------------------------ forged / tampered / wrong key
def _tampered(a, **claims):
    data = {**json.loads(a.claims_json), **claims}
    return TransitionAuthorization(claims_json=ga._canonical(data), signature=a.signature)


@pytest.mark.parametrize("forgery", ["signature", "claims", "not an authorization", "non-canonical",
                                     "extra claim", "version"])
def test_s5a_a_forged_or_tampered_authorization_is_rejected(team_store, forgery):
    store, team = team_store
    s = _with_escalations(store, team)
    new, a = _authorized_t8(s)
    claims = json.loads(a.claims_json)
    forged, fragment = {
        "signature": (TransitionAuthorization(a.claims_json, a.signature[:-1] + ("B" if a.signature[-1] == "A" else "A")),
                       "the signature does not match"),
        "claims": (_tampered(a, principal={"id": "someone", "role": ga.DELIVERY_SERVICE_ROLE}),
                   "the signature does not match"),
        "not an authorization": ({"claims_json": a.claims_json, "signature": a.signature},
                                 "must be exactly a TransitionAuthorization"),
        "non-canonical": (TransitionAuthorization(json.dumps(claims), ga._sign(json.dumps(claims))),
                          "not in the expected canonical form"),
        "extra claim": (TransitionAuthorization(ga._canonical({**claims, "x": 1}), ga._sign(ga._canonical({**claims, "x": 1}))),
                        "not in the expected canonical form"),
        "version": (TransitionAuthorization(ga._canonical({**claims, "v": 2}), ga._sign(ga._canonical({**claims, "v": 2}))),
                    "unknown version"),
    }[forgery]
    _not_authorized(store, s, new, forged, fragment)


def test_s5a_an_authorization_signed_with_another_key_is_rejected(team_store, monkeypatch):
    store, team = team_store
    s = _with_escalations(store, team)
    monkeypatch.setenv("DMS_GMP_AUTH_KEY", "A" * 40)
    new, a = _authorized_t8(s)
    monkeypatch.setenv("DMS_GMP_AUTH_KEY", "B" * 40)
    e = _not_authorized(store, s, new, a, "the signature does not match")
    assert "A" * 40 not in str(e) and "B" * 40 not in str(e) and "A" * 40 not in repr(a)


# ------------------------------------------------------------------ replay / stale / expiry
def test_s5a_saving_the_same_authorized_transition_twice_writes_once(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    new, a = _authorized_t8(s)
    first = gs.save_cycle_state(store, s, new, authorization=a)
    rows = _snapshot(store)
    again = gs.save_cycle_state(store, s, new, authorization=a)                # identical: already stored, no write
    assert again == first and _snapshot(store) == rows


def test_s5a_a_used_authorization_cannot_authorize_another_transition(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    new, a = _authorized_t8(s, 0)
    s1 = gs.save_cycle_state(store, s, new, authorization=a)
    other = _pure_t8(s1, 1)                                                     # a later, different delivery update
    e = _not_authorized(store, s1, other, a, "previous_revision")
    _has(e, "previous_sha256", "successor_sha256", "params")


@pytest.mark.parametrize("offset,accepted", [(timedelta(0), True), (ga.AUTHORIZATION_TTL - timedelta(microseconds=1), True),
                                             (ga.AUTHORIZATION_TTL, False), (-timedelta(microseconds=1), False)],
                         ids=["at issued_at", "1us before expiry", "exactly at expires_at", "before issued_at"])
def test_s5a_the_validity_window_is_issued_at_inclusive_to_expires_at_exclusive(team_store, monkeypatch, offset,
                                                                                  accepted):
    store, team = team_store
    s = _with_escalations(store, team)
    issued = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(ga, "clock", lambda: issued)
    new, a = _authorized_t8(s)
    monkeypatch.setattr(ga, "clock", lambda: issued + offset)
    if accepted:
        assert gs.save_cycle_state(store, s, new, authorization=a).revision == s.revision + 1
    else:
        _not_authorized(store, s, new, a, "time: the authorization is not valid now")


# ------------------------------------------------------------------ substitution
def test_s5a_an_authorization_for_another_patient_is_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    _, a_for_p = _authorized_t8(s)
    seed_relationships(store, "patB", doctor_id="docB", caregiver_id="cgB")
    team_b = gt.resolve_care_team(store, "patB")
    sb0 = gs.get_or_create_cycle_state(store, "patB", T0)
    sb = gs.save_cycle_state(store, sb0, _t6(sb0, team_b, reading_id="b1")[0])
    new_b = _pure_t8(sb)
    before = _snapshot(store)
    with pytest.raises(TransitionNotAuthorized) as e:
        gs.save_cycle_state(store, sb, new_b, authorization=a_for_p)
    _has(e.value, "patient_id: the authorization is for another patient")
    assert _snapshot(store) == before


@pytest.mark.parametrize("swap", ["another recipient", "failed authorization for a sent update",
                                  "a T8 authorization for a T9", "successor changed after signing"])
def test_s5a_a_substituted_authorization_is_rejected(team_store, swap):
    store, team = team_store
    s = _with_escalations(store, team)
    _, a_failed_0 = _authorized_t8(s, 0, success=False)
    if swap == "another recipient":
        new, fragment = _pure_t8(s, 1), "params"
    elif swap == "failed authorization for a sent update":
        i = _channel_index(s, DeliveryChannel.PLAN_ESCALATION)
        _, a_failed_0 = _authorized_t8(s, i, success=False)
        new, fragment = _pure_t8(s, i, success=True), "params"
    elif swap == "a T8 authorization for a T9":
        new, fragment = _pure_t9(s, team), "action: this is a t9_follow_up transition"
    else:
        signed, a_failed_0 = _authorized_t8(s, 0, success=False)
        new = signed.model_copy(update=_replace_delivery(signed, 0, detail="changed after signing"))
        fragment = "successor_sha256"
    _not_authorized(store, s, new, a_failed_0, fragment)


# ------------------------------------------------------------------ identity
def test_s5a_the_entry_points_require_the_right_role(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    esc = s.open_escalations[0]
    with pytest.raises(TransitionNotAuthorized, match="may not perform this action"):
        ga.authorized_alert_delivery(s, principal=doctor_principal(team.doctor_id), escalation_id=esc.escalation_id,
                                     recipient=esc.deliveries[0].recipient, success=False, now=T0)
    with pytest.raises(TransitionNotAuthorized, match="may not perform this action"):
        ga.authorized_medical_follow_up(s, principal=delivery_service(), escalation_id=esc.escalation_id,
                                        care_team=team, now=T0)


def test_s5a_look_alike_principals_are_rejected(team_store):
    store, team = team_store
    s = _with_escalations(store, team)
    raw = object.__new__(TrustedPrincipal)
    object.__setattr__(raw, "principal_id", "svc_gmp_delivery")
    object.__setattr__(raw, "role", ga.DELIVERY_SERVICE_ROLE)

    class Sub(TrustedPrincipal):
        def __post_init__(self, _token):
            pass
    esc = s.open_escalations[0]
    for fake in (raw, Sub(principal_id="svc", role=ga.DELIVERY_SERVICE_ROLE), {"id": "svc"}, None):
        with pytest.raises(TransitionNotAuthorized, match="principal"):
            ga.authorized_alert_delivery(s, principal=fake, escalation_id=esc.escalation_id,
                                         recipient=esc.deliveries[0].recipient, success=False, now=T0)


@pytest.mark.parametrize("case", ["another doctor signs, acknowledged_by unchanged",
                                  "another doctor signs and is named as acknowledged_by", "a T8 signed by a doctor"])
def test_s5a_storage_checks_the_principal_against_the_change(team_store, case):
    store, team = team_store
    s = _with_escalations(store, team)
    other = doctor_principal("docX")
    if case == "a T8 signed by a doctor":
        new = _pure_t8(s)
        a = _authorize_exact(s, new, principal=other)
        fragment = "a delivery update needs role"
    else:
        new = _pure_t9(s, team)
        if case.endswith("named as acknowledged_by"):
            new = new.model_copy(update=_replace_history(new, acknowledged_by="docX"))
            fragment = "not the patient's assigned doctor"
        else:
            fragment = "acknowledged_by must be the authorizing doctor"
        a = _authorize_exact(s, new, principal=other)
    _not_authorized(store, s, new, a, fragment)


# ------------------------------------------------------------------ fingerprint, concurrency, keys, guards
@pytest.mark.parametrize("zone", ["UTC", "+03:00"])
def test_s5a_the_fingerprint_is_the_hash_of_exactly_the_storage_payload(team_store, zone):
    store, team = team_store
    s = _with_escalations(store, team) if zone == "UTC" else _non_utc_open(store, team)[0]
    for state in (s, _pure_t8(s, now=s.updated_at), gs.load_cycle_state(store, P)):
        expected = hashlib.sha256(gs._canonical(gs._dump(gs.CYCLE, state)).encode("utf-8")).hexdigest()
        assert state_fingerprint(state) == expected


def test_s5a_concurrent_authorized_writers_from_one_revision_write_exactly_once(tmp_path):
    path = str(tmp_path / "s5a_race.db")
    store = SqliteStore(path)
    seed_relationships(store, P, doctor_id="docA", caregiver_id="cgA")
    team = gt.resolve_care_team(store, P)
    s = _with_escalations(store, team)
    rivals = [_authorized_t8(s, i % len(s.open_escalations[0].deliveries), success=False, detail=f"rival {i}")
              for i in range(8)]                                                 # 8 distinct successors
    results, guard = [], threading.Lock()

    def write(i):
        new, a = rivals[i]
        try:
            gs.save_cycle_state(store, s, new, authorization=a)
            out = "saved"
        except gs.RevisionConflict:
            out = "conflict"
        with guard:
            results.append(out)
    threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("saved") == 1 and results.count("conflict") == 7
    assert gs.load_cycle_state(store, P).revision == s.revision + 1
    store._db.close()


def test_s5a_key_handling(team_store, monkeypatch):
    store, team = team_store
    s = _with_escalations(store, team)
    monkeypatch.delenv("DMS_GMP_AUTH_KEY", raising=False)
    monkeypatch.delenv("DMS_FIREBASE_CREDENTIALS", raising=False)
    new, a = _authorized_t8(s)                                                  # development: in-memory key
    ga._forget_development_key()                                                # = a process restart
    _not_authorized(store, s, new, a, "the signature does not match")           # every earlier authorization is void
    monkeypatch.setenv("DMS_FIREBASE_CREDENTIALS", "/configured/credentials.json")
    with pytest.raises(TransitionNotAuthorized, match="must be set when Firestore is configured"):
        _authorized_t8(s)                                                       # fail closed
    monkeypatch.setenv("DMS_GMP_AUTH_KEY", "short")
    with pytest.raises(TransitionNotAuthorized, match="at least 32 characters"):
        _authorized_t8(s)


def test_s5a_no_app_module_issues_principals_or_signs_outside_the_authorization_module():
    app_dir = Path(gs.__file__).resolve().parents[1]
    trust_py = (app_dir / "gmp" / "contracts" / "trust.py").resolve()
    trusted_py = (app_dir / "gmp" / "trusted.py").resolve()           # Stage 5b: the one principal issuer
    assert [str(p) for p in app_dir.rglob("*.py") if p.resolve() not in (trust_py, trusted_py)
            and "_issue_principal" in p.read_text(encoding="utf-8")] == []
    auth_py = (app_dir / "gmp" / "authorization.py").resolve()
    assert [str(p) for p in app_dir.rglob("*.py") if p.resolve() != auth_py
            and ("_sign(" in p.read_text(encoding="utf-8") or " _issue(" in p.read_text(encoding="utf-8"))] == []


# ------------------------------------------------------------------ G1-G5: write outcomes on a real SqliteStore
def _file_case(tmp_path):
    path = str(tmp_path / "s5a.db")
    store = SqliteStore(path)
    seed_relationships(store, P, doctor_id="docA", caregiver_id="cgA")
    team = gt.resolve_care_team(store, P)
    s = _with_escalations(store, team)
    proxy = FailingConnection(store._db)
    store._db = proxy
    return store, team, s, proxy, path


def _target(state):
    return gs._state_id(P, state.revision + 1)


@pytest.mark.parametrize("variant", ["pre-commit", "durable-then-raised"])
def test_s5a_g1_g2_a_failed_commit_is_an_unknown_outcome_settled_only_by_a_later_retry(tmp_path, variant):
    store, team, s, proxy, path = _file_case(tmp_path)
    new, a = _authorized_t8(s)
    proxy.fail_commit = "before" if variant == "pre-commit" else "after"
    with pytest.raises(gs.WriteOutcomeUnknown):
        gs.save_cycle_state(store, s, new, authorization=a)
    with pytest.raises(StoreUnavailable):                                       # G4: this attempt is not made ...
        gs.save_cycle_state(store, s, new, authorization=a)
    durable = _target(s) in durable_ids(path, gs.CYCLE_STATES)                  # ground truth of the injection
    assert durable is (variant == "durable-then-raised")
    store.reopen()                                                              # ... and settles nothing
    changed = new.model_copy(update=_replace_delivery(new, 0, detail="changed"))
    with pytest.raises(TransitionNotAuthorized):                                # bound to the exact transition
        gs.save_cycle_state(store, s, changed, authorization=a)
    saved = gs.save_cycle_state(store, s, new, authorization=a)                 # the identical retry settles it
    assert saved == gs.load_cycle_state(store, P) and saved.revision == s.revision + 1
    assert sorted(x.revision for x in gs.cycle_state_history(store, P)) == list(range(s.revision + 2))   # once
    store._db.close()


def test_s5a_g4_after_a_durable_unknown_outcome_a_different_successor_is_a_conflict(tmp_path):
    store, team, s, proxy, path = _file_case(tmp_path)
    new, a = _authorized_t8(s, 0)
    proxy.fail_commit = "after"
    with pytest.raises(gs.WriteOutcomeUnknown):
        gs.save_cycle_state(store, s, new, authorization=a)
    store.reopen()
    other, b = _authorized_t8(s, 1)
    with pytest.raises(gs.RevisionConflict):
        gs.save_cycle_state(store, s, other, authorization=b)
    store._db.close()


@pytest.mark.parametrize("kind", ["t8", "t9"])
def test_s5a_g3_a_failed_statement_is_not_applied_and_only_the_exact_transition_may_retry(tmp_path, kind):
    store, team, s, proxy, path = _file_case(tmp_path)
    new, a = _authorized_t8(s) if kind == "t8" else _authorized_t9(s, team)
    proxy.fail_statement = "INSERT INTO docs VALUES"
    with pytest.raises(gs.WriteNotApplied):
        gs.save_cycle_state(store, s, new, authorization=a)
    assert not proxy.closed and _target(s) not in durable_ids(path, gs.CYCLE_STATES)
    later = new.updated_at + timedelta(microseconds=1)
    if kind == "t8":
        variants = [_replace_delivery(new, 0, detail="x"), _replace_delivery(new, 0, external_alert_id="alert_x"),
                    {"updated_at": later, **_replace_delivery(new, 0, last_attempt_at=later)}]
    else:
        variants = [{"updated_at": later, **_replace_history(new, acknowledged_at=later)}]
    for update in variants:                                                     # any changed field: refused
        with pytest.raises(TransitionNotAuthorized, match="successor_sha256"):
            gs.save_cycle_state(store, s, new.model_copy(update=update), authorization=a)
    if kind == "t8":                                                            # attempts: E9 refuses it first
        with pytest.raises(InvalidEscalationChange):
            gs.save_cycle_state(store, s, new.model_copy(update=_replace_delivery(new, 0, attempts=5)),
                                authorization=a)
    assert _target(s) not in durable_ids(path, gs.CYCLE_STATES)
    assert gs.save_cycle_state(store, s, new, authorization=a).revision == s.revision + 1   # exact retry: once
    store._db.close()


def test_s5a_g5_an_authorization_that_expires_while_quarantined_is_rejected(tmp_path, monkeypatch):
    store, team, s, proxy, path = _file_case(tmp_path)
    issued = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(ga, "clock", lambda: issued)
    new, a = _authorized_t8(s)
    proxy.fail_commit = "before"
    with pytest.raises(gs.WriteOutcomeUnknown):
        gs.save_cycle_state(store, s, new, authorization=a)
    store.reopen()
    monkeypatch.setattr(ga, "clock", lambda: issued + timedelta(minutes=6))
    with pytest.raises(TransitionNotAuthorized, match="not valid now"):
        gs.save_cycle_state(store, s, new, authorization=a)
    assert _target(s) not in durable_ids(path, gs.CYCLE_STATES) and gs.load_cycle_state(store, P) == s
    store._db.close()
