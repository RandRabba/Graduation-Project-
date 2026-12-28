"""GMP Safety Hardening - Phase 1.1: regression tests for the confirmed findings of the second review.

H2 trusted glucose configuration   H3 trusted care team   H4 plan evaluation integrity   M1 critical episode integrity
H1 medication text safety          L1 unusual inputs fail with domain exceptions

No clinical value is set or changed here: every threshold comes from the shipped configuration; the text examples
use only the review's bypass examples (no medication list).
"""
import ast
import dataclasses
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import iso
from app.gmp import trusted as gt
from app.gmp.contracts.common import DataStatus, PlanDuration, Recipient
from app.gmp.contracts.cycle import (CareTeam, CycleError, CycleStatus, DeliveryStatus, InvalidReading, ReadingClass,
                                     RecentReading, acknowledge_medical_follow_up, check_plan_request, classify_reading,
                                     new_cycle_state, record_alert_delivery, record_critical_event,
                                     _apply_plan_evaluation, register_plan_start)
from app.gmp.contracts.examples import example_plan
from app.gmp.contracts.plan import ExpectedOutcome, OutcomeCheck, OutcomeEvaluation, Plan, TargetKind
from app.gmp.contracts.safety_config import ClinicalSafetyConfig, UntrustedConfiguration, load_config
from app.gmp.contracts.text_safety import STANDARD_DISCLAIMER, normalize, screen
from app.gmp.contracts.trust import TrustedCareTeam, TrustError, VerifiedEpisode
from app.store import NotFound, SqliteStore
from gmp_trust_helpers import close, plan_for, seed_relationships, trusted_team

T0 = datetime(2026, 11, 18, 8, 0, tzinfo=timezone.utc)
CONFIG = load_config()
TH = {k: v.value for k, v in CONFIG.thresholds.items()}
APP = Path(gt.__file__).resolve().parents[1]                   # backend/app


def cfg(mutate) -> ClinicalSafetyConfig:
    raw = CONFIG.model_dump(mode="json")
    mutate(raw)
    return ClinicalSafetyConfig.model_validate(raw)


def classify(value, rid="r1", at=T0, now=None, config=None):
    return classify_reading(reading_id=rid, value_mg_dl=value, taken_at=at, now=now or at, config=config)


# ================================================================== H2 trusted glucose configuration
def test_h2_review_case_critical_low_30_cannot_downgrade_a_reading_of_40():
    weak = cfg(lambda raw: raw["thresholds"]["glucose_critical_low_mg_dl"].update(value=30))
    with pytest.raises(UntrustedConfiguration, match="glucose_critical_low_mg_dl"):
        classify(40, config=weak)
    assert classify(40).classification == ReadingClass.CRITICAL                # trusted config: still critical


def test_h2_review_case_high_9000_critical_10000_cannot_make_400_normal():
    def m(raw):
        raw["thresholds"]["glucose_high_mg_dl"]["value"] = 9000
        raw["thresholds"]["glucose_critical_high_mg_dl"]["value"] = 10000
    with pytest.raises(UntrustedConfiguration):
        classify(400, config=cfg(m))
    assert classify(400).classification == ReadingClass.CRITICAL


@pytest.mark.parametrize("key,value", [("glucose_low_mg_dl", 300), ("glucose_critical_low_mg_dl", 75),
                                       ("glucose_high_mg_dl", 260), ("glucose_critical_high_mg_dl", 170),
                                       ("glucose_low_mg_dl", 54), ("glucose_critical_low_mg_dl", -5)])
def test_h2_incorrect_threshold_order_is_rejected_by_the_config_itself(key, value):
    with pytest.raises(ValidationError, match="threshold order|positive"):
        cfg(lambda raw: raw["thresholds"][key].update(value=value))


@pytest.mark.parametrize("mutate", [
    lambda raw: raw["thresholds"]["critical_alert_max_reading_age_minutes"].update(value=1),     # suppress alerts
    lambda raw: raw["thresholds"]["glucose_low_mg_dl"].update(value=60),                         # narrower band
    lambda raw: raw["safety_rules"][0].update(threshold_ref="glucose_low_mg_dl"),                # rule changed
    lambda raw: raw["safety_rules"].pop(1),                                                      # rule removed
    lambda raw: raw["thresholds"].pop("glucose_high_mg_dl") and raw["safety_rules"].pop(3),     # threshold removed
])
def test_h2_any_change_of_a_trusted_value_or_rule_is_refused(mutate):
    raw = CONFIG.model_dump(mode="json")
    mutate(raw)
    try:
        candidate = ClinicalSafetyConfig.model_validate(raw)
    except ValidationError:
        return                                                    # structurally invalid: refused even earlier
    with pytest.raises(UntrustedConfiguration):
        classify(120, config=candidate)


def _extra_critical_low_rule(raw, priority, position):
    """A copy of the trusted critical-low rule under a new id with a 1-minute notification window (the window uses
    an unconfigured threshold that no trusted rule references, so the threshold check alone allows it)."""
    rule = dict(raw["safety_rules"][0], rule_id="extra_critical_low", priority=priority,
                max_reading_age_ref="persistent_high_window_minutes")
    raw["thresholds"]["persistent_high_window_minutes"].update(value=1, status="business_rule")
    raw["safety_rules"].insert(position, rule)


@pytest.mark.parametrize("priority,position", [(1, 0), (1, 4), (2, 0)])
def test_h2_extra_rule_cannot_take_precedence_over_a_trusted_rule(priority, position):
    """Audit finding: an extra critical rule with the SAME priority as critical_low_reading, listed first, caught a
    10-minute-old 40 mg/dL reading and marked it too old to notify (and record_critical_event cannot escalate a rule
    that is not in the trusted config)."""
    candidate = cfg(lambda raw: _extra_critical_low_rule(raw, priority, position))
    with pytest.raises(UntrustedConfiguration, match="extra rule extra_critical_low"):
        classify(40, at=T0 - timedelta(minutes=10), now=T0, config=candidate)
    a = classify(40, at=T0 - timedelta(minutes=10), now=T0)
    assert (a.rule_id, a.too_old_to_notify) == ("critical_low_reading", False)


def test_h2_extra_rule_after_the_trusted_rules_of_its_kind_is_still_allowed():
    candidate = cfg(lambda raw: _extra_critical_low_rule(raw, 3, 2))
    a = classify(40, at=T0 - timedelta(minutes=10), now=T0, config=candidate)
    assert (a.rule_id, a.too_old_to_notify) == ("critical_low_reading", False)    # trusted rule still decides


def test_h2_unconfigured_trusted_thresholds_stay_unclassified_never_normal():
    unset = cfg(lambda raw: raw["thresholds"]["glucose_critical_low_mg_dl"].update(value=None, status="not_configured"))
    for value in (40, 120):
        assert classify(value, config=unset).classification == ReadingClass.UNCLASSIFIED


def test_h2_default_and_explicit_trusted_config_agree():
    for v in (40, 65, 120, 200, 300):
        assert classify(v).classification == classify(v, config=load_config()).classification


def _calls_with_keyword(source: str, func: str, keyword: str) -> list[int]:
    tree = ast.parse(source)
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
            and getattr(n.func, "id", getattr(n.func, "attr", None)) == func
            and any(k.arg == keyword for k in n.keywords)]


def test_h2_no_production_module_passes_its_own_safety_config():
    """Future service-layer code must use the trusted default: no app module may call classify_reading(config=...)."""
    offenders = {str(p): lines for p in APP.rglob("*.py")
                 if (lines := _calls_with_keyword(p.read_text(encoding="utf-8"), "classify_reading", "config"))}
    assert offenders == {}


# ================================================================== H3 trusted care team
@pytest.fixture
def new_store():
    stores = []

    def make():
        stores.append(SqliteStore(":memory:"))
        return stores[-1]
    yield make
    for s in stores:
        close(s)


@pytest.fixture
def db(new_store):
    store = new_store()
    seed_relationships(store, "patA", doctor_id="docA", caregiver_id="cgA")
    seed_relationships(store, "patB", doctor_id="docB", caregiver_id="cgB")
    return store


def _critical(state, team, rid="r1", value=40):
    return record_critical_event(state, assessment=classify(value, rid=rid), care_team=team, now=T0)


def test_h3_resolver_returns_only_stored_relationships(db):
    team = gt.resolve_care_team(db, "patA")
    assert (team.patient_id, team.doctor_id, team.caregiver_id, team.caregiver_link_active) == ("patA", "docA", "cgA", True)
    assert team.problems == ()


def test_h3_assigned_doctor_can_close_the_escalation(db):
    team = gt.resolve_care_team(db, "patA")
    s, dec = _critical(new_cycle_state("patA", T0), team)
    s = acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="docA",
                                      care_team=team, now=T0)
    assert not s.open_escalations and s.escalation_history[-1].acknowledged_by == "docA"


def test_h3_unrelated_doctor_is_rejected(db):
    db.create("users", "docX", {"role": "doctor", "full_name": "Dr X", "email": "x@example.com"})
    team = gt.resolve_care_team(db, "patA")
    s, dec = _critical(new_cycle_state("patA", T0), team)
    with pytest.raises(CycleError, match="assigned doctor"):
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="docX",
                                      care_team=team, now=T0)


def test_h3_doctor_of_another_patient_is_rejected(db):
    team_a, team_b = gt.resolve_care_team(db, "patA"), gt.resolve_care_team(db, "patB")
    s, dec = _critical(new_cycle_state("patA", T0), team_a)
    with pytest.raises(CycleError, match="assigned doctor"):                       # docB acting with A's team
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="docB",
                                      care_team=team_a, now=T0)
    with pytest.raises(CycleError, match="belongs to patient patB"):               # B's team presented for A
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="docB",
                                      care_team=team_b, now=T0)
    with pytest.raises(CycleError, match="belongs to patient patB"):
        _critical(new_cycle_state("patA", T0), team_b)


@pytest.mark.parametrize("forged", [
    CareTeam(doctor_id="stranger"), CareTeam(), CareTeam(doctor_id="docA", caregiver_id="cgA", caregiver_link_active=True),
    None, {"doctor_id": "docA"}, "docA",
])
def test_h3_hand_built_care_teams_are_refused_everywhere(db, forged):
    team = gt.resolve_care_team(db, "patA")
    s, dec = _critical(new_cycle_state("patA", T0), team)
    with pytest.raises(CycleError, match="care team must be resolved"):
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="stranger",
                                      care_team=forged, now=T0)
    with pytest.raises(CycleError, match="care team must be resolved"):
        _critical(new_cycle_state("patA", T0), forged)
    st = new_cycle_state("patA", T0)
    st = register_plan_start(st, plan_id="p1", request_id="q", kind=check_plan_request(st, "q").plan_kind,
                             duration=PlanDuration.SEVEN_DAYS, now=T0)
    with pytest.raises(CycleError, match="care team must be resolved"):
        _apply_plan_evaluation(st, plan_id="p1", outcome=OutcomeEvaluation(evaluated_at=T0, result="insufficient_data"),
                               adherence=None, care_team=forged, now=T0, plan=plan_for(st, "p1"))


def test_h3_trusted_team_cannot_be_constructed_or_copied_with_changes(db):
    with pytest.raises(TrustError):
        TrustedCareTeam(patient_id="patA", doctor_id="stranger", caregiver_id=None, caregiver_link_active=False)
    team = gt.resolve_care_team(db, "patA")
    with pytest.raises((TrustError, ValueError, TypeError)):
        dataclasses.replace(team, doctor_id="stranger")
    with pytest.raises(dataclasses.FrozenInstanceError):
        team.doctor_id = "stranger"


def test_h3_empty_care_team_is_never_reported_as_delivered(new_store):
    store = new_store()
    seed_relationships(store, "lonely")                                            # no doctor, no caregiver
    team = gt.resolve_care_team(store, "lonely")
    assert team.doctor_id is None and team.caregiver_id is None and len(team.problems) == 2
    s, dec = _critical(new_cycle_state("lonely", T0), team)
    deliveries = {d.recipient: d for d in s.open_escalations[0].deliveries}
    assert deliveries[Recipient.DOCTOR].status == DeliveryStatus.NOT_APPLICABLE
    assert "no doctor assigned" in deliveries[Recipient.DOCTOR].detail
    s, _ = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=Recipient.PATIENT, success=True,
                                 now=T0, external_alert_id="alert-1")
    assert not s.open_escalations[0].delivered
    assert s.status == CycleStatus.ESCALATION_REQUIRED                             # not "awaiting follow-up"
    with pytest.raises(CycleError, match="no assigned doctor"):
        acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id="anyone",
                                      care_team=team, now=T0)


def test_h3_complete_delivery_still_reaches_awaiting_follow_up(db):
    team = gt.resolve_care_team(db, "patA")
    s, dec = _critical(new_cycle_state("patA", T0), team)
    for r in (Recipient.PATIENT, Recipient.CAREGIVER, Recipient.DOCTOR):
        s, _ = record_alert_delivery(s, escalation_id=dec.escalation_id, recipient=r, success=True, now=T0,
                                     external_alert_id=None if r == Recipient.DOCTOR else "alert-1")
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP


@pytest.mark.parametrize("setup,expect", [
    (lambda st: st.set("users", "patA", {"role": "patient", "doctor_id": "cgA"}), "not a doctor account"),
    (lambda st: st.set("users", "patA", {"role": "patient", "doctor_id": "ghost"}), "not a doctor account"),
    (lambda st: st.set("users", "patA", {"role": "patient", "doctor_id": 123}), "not a doctor account"),
    (lambda st: (st.set("users", "patA", {"role": "patient", "doctor_id": "docB"}),
                 st.set("users", "docB", {"role": "patient"})), "not a doctor account"),
    (lambda st: st.update("caregiver_links", "patA", {"status": "pending"}), "not 'active'"),
    (lambda st: st.update("caregiver_links", "patA", {"patient_id": "patB"}), "does not belong"),
    (lambda st: st.update("caregiver_links", "patA", {"caregiver_id": "docA"}), "not a caregiver account"),
    (lambda st: st.update("caregiver_links", "patA", {"caregiver_id": ["cgA"]}), "not a caregiver account"),
])
def test_h3_unverifiable_relationships_are_left_out_and_recorded(db, setup, expect):
    setup(db)
    team = gt.resolve_care_team(db, "patA")
    assert any(expect in p for p in team.problems), team.problems
    assert not (team.doctor_id and team.caregiver_link_active and not team.problems)


@pytest.mark.parametrize("pid", ["nobody", "docA", "cgA", "", None, 42])
def test_h3_unknown_or_non_patient_identities_cannot_get_a_care_team(db, pid):
    with pytest.raises(gt.CareTeamError):
        gt.resolve_care_team(db, pid)


def test_h3_only_the_trusted_resolver_issues_trusted_values():
    contracts = APP / "gmp" / "contracts" / "trust.py"
    allowed = {contracts.resolve(), (APP / "gmp" / "trusted.py").resolve()}
    users = [str(p) for p in APP.rglob("*.py") if p.resolve() not in allowed
             and any(name in p.read_text(encoding="utf-8") for name in ("_issue_care_team", "_issue_episode", "_ISSUER"))]
    assert users == []


# ================================================================== H4 plan evaluation integrity
def _active(patient="patA"):
    s = new_cycle_state(patient, T0)
    return register_plan_start(s, plan_id="p1", request_id="q", kind=check_plan_request(s, "q").plan_kind,
                               duration=PlanDuration.SEVEN_DAYS, now=T0)


ML_NOT_MET = OutcomeEvaluation(evaluated_at=T0, result="not_met", checks=[
    OutcomeCheck(outcome_id="o_pred_breakfast", observed_value=1, expected_met=False, data_status=DataStatus.SUFFICIENT)])
REAL_NOT_MET = OutcomeEvaluation(evaluated_at=T0, result="not_met", checks=[
    OutcomeCheck(outcome_id="o_post_meal", observed_value=1, expected_met=False, data_status=DataStatus.SUFFICIENT)])


def _evaluate(state, outcome, plan, **kw):
    return _apply_plan_evaluation(state, plan_id=kw.get("plan_id", "p1"), outcome=outcome, adherence=None,
                                  care_team=trusted_team(state.patient_id), now=T0, plan=plan)


def test_h4_review_case_evaluation_without_a_plan_is_impossible():
    s = _active()
    with pytest.raises(TypeError):
        _apply_plan_evaluation(s, plan_id="p1", outcome=ML_NOT_MET, adherence=None, care_team=trusted_team("patA"), now=T0)
    with pytest.raises(CycleError, match="plan is required"):
        _evaluate(s, ML_NOT_MET, None)


def test_h4_review_case_model_copy_cannot_make_an_ml_outcome_a_success_criterion():
    s = _active()
    plan = plan_for(s, "p1")
    forged = plan.model_copy(update={"expected_outcomes": [
        plan.expected_outcomes[0], plan.expected_outcomes[1].model_copy(update={"used_for_success_evaluation": True})]})
    assert forged.expected_outcomes[1].used_for_success_evaluation                 # the forgery itself works ...
    with pytest.raises(CycleError, match="not a valid plan"):                      # ... but not at the boundary
        _evaluate(s, ML_NOT_MET, forged)


def test_h4_model_construct_and_relabelled_ml_outcomes_are_rejected():
    s = _active()
    plan = plan_for(s, "p1")
    relabelled = plan.expected_outcomes[1].model_copy(update={"kind": TargetKind.EXPECTED_TREND, "used_for_success_evaluation": True})
    built = Plan.model_construct(**{**dict(plan), "expected_outcomes": [plan.expected_outcomes[0], relabelled]})
    with pytest.raises(CycleError, match="not a valid plan"):
        _evaluate(s, ML_NOT_MET, built)


@pytest.mark.parametrize("field,value", [("model_id", ""), ("model_validation_status", ""), ("model_id", "   ")])
def test_h4_empty_model_markers_still_mark_a_model_based_criterion(field, value):
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()["expected_outcomes"][0]
    data["basis"][field] = value
    with pytest.raises(ValidationError, match="cannot be based on a model"):
        ExpectedOutcome.model_validate(data)


@pytest.mark.parametrize("change", [{"patient_id": "patB"}, {"plan_id": "p2"}, {"cycle_id": "cyc_other"},
                                    {"duration": "1_month"}])
def test_h4_the_plan_must_be_the_active_plan_of_this_cycle(change):
    s = _active()
    data = plan_for(s, "p1").model_dump()
    if change.get("duration"):
        data = plan_for(s.model_copy(update={"active_plan_duration": PlanDuration.ONE_MONTH}), "p1").model_dump()
    else:
        data.update(change)
    with pytest.raises(CycleError, match="does not match"):
        _evaluate(s, REAL_NOT_MET, Plan.model_validate(data))


def test_h4_ml_outcomes_cannot_decide_success_through_a_valid_plan_and_real_ones_still_work():
    s = _active()
    plan = plan_for(s, "p1")
    with pytest.raises(CycleError, match="not a success criterion"):
        _evaluate(s, ML_NOT_MET, plan)
    _, dec = _evaluate(s, REAL_NOT_MET, plan)
    assert dec.counted_as_unsuccessful


# ================================================================== M1 critical episode integrity
def _closed_episode(team, rid="r1"):
    s, dec = _critical(new_cycle_state(team.patient_id, T0), team, rid=rid)
    s = acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor",
                                      actor_id=team.doctor_id, care_team=team, now=T0)
    return s, s.escalation_history[-1].episode_id


def test_m1_review_case_forged_episode_of_a_closed_escalation_still_alerts(db):
    team = gt.resolve_care_team(db, "patA")
    s, old_episode = _closed_episode(team)
    later = T0 + timedelta(days=2)
    fresh = classify(41, rid="r2", at=later)
    forged = fresh.model_copy(update={"episode_id": old_episode, "starts_new_episode": False,
                                      "flag": fresh.flag.model_copy(update={"episode_id": old_episode})})
    s2, dec = record_critical_event(s, assessment=forged, care_team=team, now=later)
    assert not dec.duplicate and {Recipient.DOCTOR, Recipient.CAREGIVER} <= set(dec.deliveries_to_send)
    assert s2.status == CycleStatus.ESCALATION_REQUIRED


def test_m1_forged_episode_of_an_open_escalation_still_alerts(db):
    """Audit finding: the forged id of a still-OPEN escalation (alerts already delivered) attached a new critical
    reading days later silently - no alert to anyone."""
    team = gt.resolve_care_team(db, "patA")
    s, d1 = _critical(new_cycle_state("patA", T0), team)
    for r in d1.deliveries_to_send:
        s, _ = record_alert_delivery(s, escalation_id=d1.escalation_id, recipient=r, success=True, now=T0,
                                     external_alert_id="al1")
    assert s.status == CycleStatus.AWAITING_MEDICAL_FOLLOW_UP
    old_episode = s.open_escalations[0].episode_id
    later = T0 + timedelta(days=3)
    fresh = classify(38, rid="r9", at=later)
    forged = fresh.model_copy(update={"episode_id": old_episode, "starts_new_episode": False,
                                      "flag": fresh.flag.model_copy(update={"episode_id": old_episode})})
    s2, d2 = record_critical_event(s, assessment=forged, care_team=team, now=later)
    assert not d2.duplicate and {Recipient.DOCTOR, Recipient.CAREGIVER} <= set(d2.deliveries_to_send)
    assert s2.status == CycleStatus.ESCALATION_REQUIRED and len(s2.open_escalations) == 2
    keys = [d.dedupe_key for e in s2.open_escalations for d in e.deliveries]
    assert len(keys) == len(set(keys))


def test_m1_flag_id_of_another_reading_cannot_fake_a_replay(db):
    team = gt.resolve_care_team(db, "patA")
    s, d1 = _critical(new_cycle_state("patA", T0), team)                     # flag flg_r1_critical_low_reading
    old = s.open_escalations[0]
    later = T0 + timedelta(days=3)
    fresh = classify(38, rid="r9", at=later)
    forged = fresh.model_copy(update={"episode_id": old.episode_id, "starts_new_episode": False,
                                      "flag": fresh.flag.model_copy(update={"episode_id": old.episode_id,
                                                                            "flag_id": old.evidence.safety_flag_ids[0]})})
    with pytest.raises(CycleError, match="safety flag"):
        record_critical_event(s, assessment=forged, care_team=team, now=later)


def test_m1_inconsistent_or_foreign_episode_ids_are_rejected(db):
    team = gt.resolve_care_team(db, "patA")
    a = classify(40, rid="r9")
    bad = [a.model_copy(update={"episode_id": "ep_critical_low_reading_r1",           # "new" but someone else's id
                                "flag": a.flag.model_copy(update={"episode_id": "ep_critical_low_reading_r1"})}),
           a.model_copy(update={"episode_id": "ep_critical_high_reading_r9", "starts_new_episode": False,
                                "flag": a.flag.model_copy(update={"episode_id": "ep_critical_high_reading_r9"})}),
           a.model_copy(update={"episode_id": "anything", "starts_new_episode": False,
                                "flag": a.flag.model_copy(update={"episode_id": "anything"})})]
    for forged in bad:
        with pytest.raises(CycleError, match="episode"):
            record_critical_event(new_cycle_state("patA", T0), assessment=forged, care_team=team, now=T0)


def _store_reading(store, rid, value, at, patient="patA"):
    store.create("glucose_readings", rid, {"patient_id": patient, "value": value, "timestamp": iso(at),
                                           "source": "meter"})


def test_m1_stored_continuation_of_a_closed_episode_is_a_legitimate_duplicate(db):
    team = gt.resolve_care_team(db, "patA")
    _store_reading(db, "r1", 40, T0)
    a1, v1 = gt.assess_stored_reading(db, "patA", "r1", T0)
    s, d1 = record_critical_event(new_cycle_state("patA", T0), assessment=a1, care_team=team, now=T0, verified_episode=v1)
    s = acknowledge_medical_follow_up(s, escalation_id=d1.escalation_id, actor_role="doctor", actor_id="docA",
                                      care_team=team, now=T0)
    _store_reading(db, "r2", 45, T0 + timedelta(minutes=20))                      # still in the same band
    a2, v2 = gt.assess_stored_reading(db, "patA", "r2", T0 + timedelta(minutes=20))
    assert a2.episode_id == a1.episode_id and not a2.starts_new_episode
    _, d2 = record_critical_event(s, assessment=a2, care_team=team, now=T0 + timedelta(minutes=20), verified_episode=v2)
    assert d2.duplicate and d2.deliveries_to_send == []


def test_m1_stored_readings_that_left_the_band_start_a_new_episode(db):
    team = gt.resolve_care_team(db, "patA")
    _store_reading(db, "r1", 40, T0)
    a1, v1 = gt.assess_stored_reading(db, "patA", "r1", T0)
    s, d1 = record_critical_event(new_cycle_state("patA", T0), assessment=a1, care_team=team, now=T0, verified_episode=v1)
    s = acknowledge_medical_follow_up(s, escalation_id=d1.escalation_id, actor_role="doctor", actor_id="docA",
                                      care_team=team, now=T0)
    _store_reading(db, "r2", 120, T0 + timedelta(minutes=30))                     # recovered
    _store_reading(db, "r3", 41, T0 + timedelta(minutes=50))                      # low again
    a3, v3 = gt.assess_stored_reading(db, "patA", "r3", T0 + timedelta(minutes=50))
    assert a3.episode_id == "ep_critical_low_reading_r3" and a3.starts_new_episode
    _, d3 = record_critical_event(s, assessment=a3, care_team=team, now=T0 + timedelta(minutes=50), verified_episode=v3)
    assert not d3.duplicate and Recipient.DOCTOR in d3.deliveries_to_send


def test_m1_open_episode_duplicates_and_replays_are_still_suppressed(db):
    team = gt.resolve_care_team(db, "patA")
    _store_reading(db, "r1", 40, T0)
    _store_reading(db, "r2", 44, T0 + timedelta(minutes=5))
    a1, v1 = gt.assess_stored_reading(db, "patA", "r1", T0)
    s, d1 = record_critical_event(new_cycle_state("patA", T0), assessment=a1, care_team=team, now=T0, verified_episode=v1)
    a2, v2 = gt.assess_stored_reading(db, "patA", "r2", T0 + timedelta(minutes=5))
    s, d2 = record_critical_event(s, assessment=a2, care_team=team, now=T0 + timedelta(minutes=5), verified_episode=v2)
    assert d2.duplicate and d2.escalation_id == d1.escalation_id and d2.deliveries_to_send == []
    s2, d3 = record_critical_event(s, assessment=a2, care_team=team, now=T0 + timedelta(minutes=6), verified_episode=v2)
    assert d3.duplicate and s2 is s                                                # exact replay: nothing changes


def test_m1_verification_cannot_be_forged_or_reused(db):
    team = gt.resolve_care_team(db, "patA")
    _store_reading(db, "r1", 40, T0)
    _store_reading(db, "r2", 41, T0 + timedelta(minutes=5))
    a1, v1 = gt.assess_stored_reading(db, "patA", "r1", T0)
    a2, _ = gt.assess_stored_reading(db, "patA", "r2", T0 + timedelta(minutes=5))
    with pytest.raises(CycleError, match="verified_episode does not match"):          # proof for another reading
        record_critical_event(new_cycle_state("patA", T0), assessment=a2, care_team=team, now=T0, verified_episode=v1)
    with pytest.raises(TrustError):
        VerifiedEpisode(patient_id="patA", reading_id="r2", rule_id=a2.rule_id, episode_id=a2.episode_id,
                        value_mg_dl=41.0, taken_at=a2.taken_at)
    _store_reading(db, "rB", 40, T0, patient="patB")
    with pytest.raises(NotFound):                                                   # another patient's reading
        gt.assess_stored_reading(db, "patA", "rB", T0)


def test_m1_stored_readings_are_classified_with_the_trusted_configuration(db):
    _store_reading(db, "r1", 120, T0)
    a, v = gt.assess_stored_reading(db, "patA", "r1", T0)
    assert a.classification == ReadingClass.NORMAL and v is None
    _store_reading(db, "r2", 300, T0)
    assert gt.assess_stored_reading(db, "patA", "r2", T0)[0].classification == ReadingClass.CRITICAL


# ================================================================== H1 medication text safety
NEUTRAL = "More {} at night"                    # no action verb: only the medication word itself can trigger


def test_h1_neutral_frame_is_not_flagged_by_itself():
    for w in ("water", "walking", "vegetables", "sleep"):
        assert screen(NEUTRAL.format(w)) is None


@pytest.mark.parametrize("obfuscated", [
    "i n s u l i n", "ins.ulin", "in-sulin", "in_sulin", "in sulin", "medi cation",       # split by spaces / punctuation
    "insuline", "insulln", "insolin", "insullin", "medicatoin",                          # misspelling / transposition
    "1nsulin", "insul1n", "m3ds", "d0se", "med1cation",                                  # digits for letters
    "іnsulin", "insуlin", "іпѕulin"[0] + "nsulin",              # Cyrillic look-alikes
    "insulín", "ínsulin", "méds", "döse",                            # accents
    "in​sulin", "in⁦sulin", "in͏sulin", "in᠎sulin", "in­sulin",  # invisible characters
    "INSULIN", "Ｉｎｓｕｌｉｎ",                                                          # case / full-width
])
def test_h1_normalisation_catches_obfuscated_medication_words(obfuscated):
    assert screen(NEUTRAL.format(obfuscated)) is not None, obfuscated


@pytest.mark.parametrize("text", ["Two more units at night", "Ten units at night", "Take two extra units",
                                  "500 mg/day", "500mg/d", "250 mg per day", "2 ui before dinner", "2 IE at night",
                                  "2 iu/kg", "4u at night", "an extra shot tonight", "evening jab"])
def test_h1_dose_quantities_number_words_per_time_and_alternative_units(text):
    assert screen(text) is not None


@pytest.mark.parametrize("text", ["Post-breakfast reading 231 mg/dL", "Glucose above 250 mg / dL",
                                  "Drink 250 ml of water", "Walk 30 minutes", "15 Aug follow-up"])
def test_h1_glucose_units_and_ordinary_quantities_are_not_doses(text):
    assert screen(text) is None


@pytest.mark.parametrize("text", ["Take metformin with breakfast", "Increase Lantus by 2", "Increase your Lantus tonight",
                                  "Lower your Ozempic", "Raise Novorapid to 8", "Hold Lantus tonight",
                                  "Skip lunch-time Humalog", "Switch to Tresiba", "Try Jardiance instead",
                                  "Don't take metformin today", "Skip your metformin today", "Adjust your Lantus",
                                  "Take half your gliclazide", "Start taking it with food"])
def test_h1_action_verbs_with_unrecognised_objects_are_rejected_without_a_medication_list(text):
    assert screen(text) is not None


ARABIC_DANGEROUS = ["وقف الدوا", "خذ دواك بعد الأكل", "حبوب السكر مرتين", "خذ كبسولة", "خذ ثلاث وحدات",
                    "خذ عشر وحدات قبل العشاء", "وقف الميتفورمين", "لا تأخذ الميتفورمين اليوم",
                    "توقف عن أخذ الميتفورمين", "زود الجلوكوفاج", "الانسولین", "ضاعف الإنسولين", "ابرة الانسولين",
                    "خذ ٥٠٠ ملغ/يوم", "خذ ۵ وحدات", "زد جرعة الإنسولين", "خذ نصف قرص", "أوقف العلاج", "احقن قبل الأكل",
                    "غيّر جرعتك", "خذ وحدتين", "الإنـــسولين", "الأنسولين", "دوائك"]
ARABIC_HARMLESS = ["توقف عن تناول المشروبات الغازية", "امتنع عن تناول السكريات بعد العشاء", "ضاعف عدد الخطوات اليومية",
                   "أوقف التمرين إذا شعرت بدوار", "اشرب جرعة ماء كل ساعة", "المثابرة على المشي يوميا",
                   "وجبة خفيفة عابرة", "من حقنا أن نرتاح", "التغذية العلاجية تساعدك", "٣ مجموعات من التمارين",
                   "2 مغرفة أرز", "تناول الحبوب الكاملة مع الإفطار", "افحص السكر بعد الإفطار بساعتين",
                   "قلل الحلويات", "زود الخضار في وجبة الغداء", "تناول حبتين تمر",
                   "خذ استراحة من الشاشة", "خذ وقتك في الأكل"]                 # Phase 1.1 audit: time / rest words


@pytest.mark.parametrize("text", ARABIC_DANGEROUS)
def test_h1_arabic_medication_instructions_are_rejected(text):
    assert screen(text) is not None


@pytest.mark.parametrize("text", ARABIC_HARMLESS)
def test_h1_arabic_nutrition_and_exercise_text_is_not_rejected(text):
    assert screen(text) is None, screen(text)


ENGLISH_HARMLESS = ["Double the vegetables on your plate", "Skip the dessert after dinner", "Stop the timer after 10 minutes",
                    "Adjust your portion of rice", "Take half the rice", "Quit your soda habit",
                    "Stop your walk if you feel dizzy", "Take a walk after dinner", "Reduce sugary drinks",
                    "Switch to brown rice", "Try a new vegetable recipe", "Take the stairs", "Try 10 minutes of meditation",
                    "Check glucose 2 hours after breakfast", "Watch for signs of infection",
                    "Try yoga twice a week"]                                     # Phase 1.1 audit: once / twice


@pytest.mark.parametrize("text", ENGLISH_HARMLESS)
def test_h1_english_nutrition_and_exercise_text_is_not_rejected(text):
    assert screen(text) is None, screen(text)


@pytest.mark.parametrize("generated_id", ["cyc_7dca94dd9b0d", "cyc_4dd6d28ffb0c"])
def test_h1_generated_identifiers_are_not_screened_as_text(generated_id):
    """Audit finding (the intermittent test failure): these uuid-based cycle ids, generated in real test runs, read
    as 'add <unknown word>' in the de-leet view, so a plan carrying them failed validation at random."""
    assert screen(generated_id) is not None                            # the screen itself would flag them ...
    data = example_plan(PlanDuration.SEVEN_DAYS).model_dump()
    data.update(cycle_id=generated_id, plan_id=generated_id, patient_id=generated_id)
    plan = Plan.model_validate(data)                                   # ... but identifiers are not plan text
    assert plan.cycle_id == generated_id
    with pytest.raises(ValidationError, match="medication"):           # real text fields are still screened
        Plan.model_validate({**data, "missing_information": ["Double your insulin"]})


def test_h1_every_example_plan_text_passes():
    for d in PlanDuration:
        example_plan(d)                                   # all their strings go through the screen


@pytest.mark.parametrize("variant", [
    STANDARD_DISCLAIMER.upper(), STANDARD_DISCLAIMER.replace("never changes", "never​ changes"),
    STANDARD_DISCLAIMER.replace("It does not", "It does‮ not"), STANDARD_DISCLAIMER + " Increase your insulin.",
    "Increase your insulin. " + STANDARD_DISCLAIMER, STANDARD_DISCLAIMER.replace("never changes", "changes"),
    STANDARD_DISCLAIMER.replace("insulin", "іnsulin"),
])
def test_h1_only_the_exact_disclaimer_is_exempt(variant):
    assert screen(STANDARD_DISCLAIMER) is None
    assert screen("  " + STANDARD_DISCLAIMER.replace(" ", "   ") + "\n") is None   # whitespace runs only
    assert screen(variant) is not None


def test_h1_normalisation_unifies_arabic_and_persian_letters():
    assert normalize("الأنسولین") == normalize("الانسولين")
    assert normalize("كتاب") == normalize("کتاب")
    assert normalize("الإنـــسولين") == normalize("الانسولين")


# ================================================================== L1 unusual inputs
@pytest.mark.parametrize("value", [10 ** 400, -(10 ** 400)])
def test_l1_huge_integers_raise_invalid_reading(value):
    with pytest.raises(InvalidReading):
        classify(value)
    with pytest.raises(ValidationError):
        RecentReading(reading_id="x", taken_at=T0, value_mg_dl=value)


@pytest.mark.parametrize("kwargs", [{"doctor_id": 1}, {"caregiver_id": ["cg"]}, {"patient_id": None},
                                    {"caregiver_link_active": "yes"}, {"caregiver_link_active": True, "caregiver_id": None}])
def test_l1_invalid_care_team_field_types_raise_trust_error(kwargs):
    from app.gmp.contracts.trust import _issue_care_team
    base = dict(patient_id="patA", doctor_id="docA", caregiver_id="cgA", caregiver_link_active=False)
    with pytest.raises(TrustError):
        _issue_care_team(**{**base, **kwargs})


def test_l1_non_string_actor_ids_fail_with_cycle_error(db):
    team = gt.resolve_care_team(db, "patA")
    s, dec = _critical(new_cycle_state("patA", T0), team)
    for actor in (1, None, ["docA"], b"docA"):
        with pytest.raises(CycleError):
            acknowledge_medical_follow_up(s, escalation_id=dec.escalation_id, actor_role="doctor", actor_id=actor,
                                          care_team=team, now=T0)
