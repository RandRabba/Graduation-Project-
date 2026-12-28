"""GMP Backend: patient meal replacement (assess -> confirm) through the real API routes, the real orchestrator code,
the real ML library and a SQLite store. SYNTHETIC fixtures and TEST DOUBLES only (gmp_meal_plan_fixtures.py); the
cross-category rule sets are TEST rule sets, not clinical rules."""
from __future__ import annotations

from datetime import timedelta

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

from fastapi.testclient import TestClient  # noqa: E402

import gmp_meal_plan_fixtures as fx  # noqa: E402
from dms_ml.meal_plan import validator as ml_validator  # noqa: E402
from dms_ml.meal_plan.assessment import APPROVED_SLOT_CATEGORY_MAPPING  # noqa: E402
from dms_ml.meal_plan.category_rules import CategoryRuleSet, CrossCategoryRule  # noqa: E402
from dms_ml.meal_plan.contracts import AllergyField, CategoryAssignment  # noqa: E402
from dms_ml.meal_plan.policy import PolicyApproval  # noqa: E402
from dms_ml.meal_plan.templates import TemplateRegistry  # noqa: E402
from dms_ml.meal_plan.text_screen import engine_text_problem  # noqa: E402
from app.gmp.meal_plans import orchestrator, plan_store, replacements, service_auth  # noqa: E402
from app.gmp.meal_plans.orchestrator import EngineConfig  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402
from app.store import StoreError  # noqa: E402

SECRET = "test-service-secret-test-service-secret-42"
A, B = "patientA", "patientB"
BIG = fx._t("MT-T-BBIG", "breakfast", [("DATES", 200), ("BREAD", 150)])          # too much energy for breakfast


def _engine(registry=None, rules=None, mapping=None):
    reg = registry or TemplateRegistry(registry_id="test-backend-templates", version="1.0.0",
                                       data_use="synthetic_test", templates=(*fx.registry().templates, BIG))
    return EngineConfig(data_use="synthetic_test", catalogue=fx.catalogue(), registry=reg, policy=fx.policy(),
                        slot_mapping=mapping, category_rules=rules)


@pytest.fixture
def env(store, monkeypatch):
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", SECRET)
    source = fx.FakeSource()
    source.bundles = {A: fx.bundle(A), B: fx.bundle(B)}
    clock = {"now": fx.NOW}
    holder = {"engine": _engine()}
    app.dependency_overrides.update({
        r.get_token_verifier: lambda: fx.FakeVerifier(), r.get_data_source: lambda: source,
        r.get_doctor_authority: lambda: fx.FakeAuthority({"doctor1": [A]}),
        r.get_engine_config: lambda: holder["engine"], r.get_clock: lambda: (lambda: clock["now"])})
    yield {"client": TestClient(app), "source": source, "store": store, "clock": clock, "engine": holder}


def H(uid=A):
    return {"Authorization": f"Bearer tok-{uid}"}


def tick(env, **kw):
    env["clock"]["now"] += timedelta(**kw)
    return env["clock"]["now"]


def make_plan(env, uid=A, rid="req-000001"):
    res = env["client"].post("/gmp/meal-plans", json={"request_id": rid, "duration_days": 7,
                                                      "start_date": fx.START.isoformat(),
                                                      "time_zone": "Asia/Bahrain"}, headers=H(uid))
    assert res.status_code == 201, res.text
    return res.json()["plan"]


def meal(plan, day, slot):
    return next(s["meal"] for s in plan["days"][day - 1]["slots"] if s["slot_id"] == slot)


def assess(env, plan_id, day, slot, template_id, uid=A):
    return env["client"].post(f"/gmp/meal-plans/{plan_id}/replacements/assess",
                              json={"day_index": day, "slot_id": slot, "template_id": template_id}, headers=H(uid))


def confirm(env, plan_id, assessment_id, rid="rep-000001", uid=A):
    return env["client"].post(f"/gmp/meal-plans/{plan_id}/replacements",
                              json={"request_id": rid, "assessment_id": assessment_id}, headers=H(uid))


def suitable(env, plan, day=2, slot="breakfast", uid=A):
    """A suitable chosen meal for the slot: (template_id, response json)."""
    cur = meal(plan, day, slot)["template"]["template_id"]
    for t in [x.template_id for x in env["engine"]["engine"].registry.templates]:
        if t == cur or not t.startswith({"breakfast": "MT-T-B", "lunch": "MT-T-L", "dinner": "MT-T-D"}[slot]):
            continue
        res = assess(env, plan["plan_id"], day, slot, t, uid)
        assert res.status_code == 200, res.text
        if res.json()["chosen"]["assessment"]["status"] == "suitable":
            return t, res.json()
    raise AssertionError("no suitable meal")


def active(env, uid=A):
    return plan_store.load_state(env["store"], uid)


def changed(old, new):
    return [(d["day_index"], s["slot_id"]) for od, d in zip(old["days"], new["days"])
            for os_, s in zip(od["slots"], d["slots"]) if os_["meal"] != s["meal"]]


# ----------------------------------------------------------------------------------------------- assess / confirm
def test_assessing_a_suitable_meal_shows_the_full_calculation_and_changes_nothing(env):
    plan = make_plan(env)
    before = active(env)
    t, data = suitable(env, plan)
    entry = data["chosen"]
    a = entry["assessment"]
    assert a["status"] == "suitable" and a["template"]["template_id"] == t
    assert entry["assessment_id"].startswith("ra-")
    assert entry["expires_at"] == (fx.NOW + timedelta(minutes=5)).isoformat()
    assert a["items"] and all(set(i["nutrients"]) == {"energy_kcal", "carbohydrate_g", "protein_g", "fat_g",
                                                      "fiber_g"} for i in a["items"])
    # values the catalogue does not publish stay unknown (upper bound None), never 0
    assert all(i["nutrients"]["protein_g"]["upper"] is None for i in a["items"])
    assert {c["nutrient"]: c["result"] for c in a["meal_check"]}["energy_kcal"] == "within"
    assert a["day_totals"] is not None and a["day_check"]
    assert {m["template_id"] for m in data["meal_names"]} >= {t}
    after = active(env)
    assert after.revision == before.revision and after.active_plan_id == plan["plan_id"]


def test_confirming_activates_a_new_validated_plan_with_one_meal_changed(env):
    plan = make_plan(env)
    t, data = suitable(env, plan)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert res.status_code == 201, res.text
    body = res.json()
    new = body["plan"]
    assert body["status"] == "replaced" and new["validation"]["passed"]
    assert changed(plan, new) == [(2, "breakfast")]
    rec = body["replacement"]
    assert rec["previous_plan_id"] == plan["plan_id"] and rec["category_basis"] == "same_category"
    assert rec["assessment_id"] == data["chosen"]["assessment_id"] and rec["requested_kind"] == "chosen_meal"
    st = active(env)
    assert st.active_plan_id == new["plan_id"]
    assert [v.status for v in st.versions] == ["superseded", "active"]
    assert st.versions[-1].trigger == "patient_meal_replacement"
    assert st.versions[0].superseded_by == new["plan_id"]
    got = env["client"].get("/gmp/meal-plans/active", headers=H()).json()
    assert got["plan"]["plan_id"] == new["plan_id"] and meal(got["plan"], 2, "breakfast")["template"][
        "template_id"] == t


def test_confirmation_is_idempotent_per_request_id(env):
    plan = make_plan(env)
    _, data = suitable(env, plan)
    first = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    again = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["plan"]["plan_id"] == first.json()["plan"]["plan_id"]
    assert len(active(env).versions) == 2
    other = env["client"].post(f"/gmp/meal-plans/{plan['plan_id']}/replacements",
                               json={"request_id": "rep-000001", "assessment_id": "ra-" + "0" * 32}, headers=H())
    assert other.status_code == 409                                             # same id, different content


def test_clients_cannot_send_amounts_nutrients_or_a_suitability_flag(env):        # S1 / H6
    plan = make_plan(env)
    c = env["client"]
    for extra in ({"amount": 50}, {"energy_kcal": 100}, {"suitable": True}, {"override": True}):
        res = c.post(f"/gmp/meal-plans/{plan['plan_id']}/replacements/assess",
                     json={"day_index": 2, "slot_id": "breakfast", "template_id": "MT-T-B2", **extra}, headers=H())
        assert res.status_code == 422
        res = c.post(f"/gmp/meal-plans/{plan['plan_id']}/replacements",
                     json={"request_id": "rep-000009", "assessment_id": "ra-" + "1" * 32, **extra}, headers=H())
        assert res.status_code == 422


# ----------------------------------------------------------------------------------------------- unsuitable requests
def test_a_high_energy_meal_is_explained_not_added_and_checked_alternatives_are_offered(env):
    plan = make_plan(env)
    res = assess(env, plan["plan_id"], 2, "breakfast", "MT-T-BBIG")
    data = res.json()
    a = data["chosen"]["assessment"]
    assert a["status"] == "unsuitable" and data["chosen"]["assessment_id"] is None
    reason = next(x for x in a["reasons"] if x["code"] == "meal_target_exceeded")
    assert reason["nutrient"] == "energy_kcal" and reason["limit"] == 450 and reason["value"] > 450
    assert all(not engine_text_problem(x["detail"]) for x in a["reasons"])
    assert data["alternatives"]
    for alt in data["alternatives"]:
        assert alt["assessment"]["status"] == "suitable" and alt["assessment_id"].startswith("ra-")
        assert alt["assessment"]["template"]["template_id"] != "MT-T-BBIG"
        assert alt["assessment"]["requested_kind"] == "suggested_alternative"
    assert active(env).active_plan_id == plan["plan_id"] and len(active(env).versions) == 1
    # an alternative can be confirmed directly
    res = confirm(env, plan["plan_id"], data["alternatives"][0]["assessment_id"])
    assert res.status_code == 201
    assert res.json()["replacement"]["requested_kind"] == "suggested_alternative"


def test_options_respect_exclusions_and_report_when_nothing_is_available(env):
    plan = make_plan(env)
    url = f"/gmp/meal-plans/{plan['plan_id']}/replacements/options"
    first = env["client"].post(url, json={"day_index": 3, "slot_id": "lunch"}, headers=H()).json()
    ids = [e["assessment"]["template"]["template_id"] for e in first["alternatives"]]
    assert ids and all(e["assessment"]["status"] == "suitable" for e in first["alternatives"])
    every = [t.template_id for t in env["engine"]["engine"].registry.templates]
    none = env["client"].post(url, json={"day_index": 3, "slot_id": "lunch", "exclude": every}, headers=H()).json()
    assert none["alternatives"] == []


def test_the_meal_list_contains_the_approved_catalogue_meals_same_category_first(env):
    plan = make_plan(env)
    res = env["client"].get(f"/gmp/meal-plans/{plan['plan_id']}/replacements/meals",
                            params={"day_index": 1, "slot_id": "breakfast"}, headers=H())
    meals = res.json()["meals"]
    assert {m["template_id"] for m in meals} == {t.template_id for t in env["engine"]["engine"].registry.templates}
    flags = [m["same_category"] for m in meals]
    assert flags == sorted(flags, reverse=True) and sum(m["current"] for m in meals) == 1


def test_an_allergy_recorded_after_generation_is_applied_to_the_replacement(env):
    plan = make_plan(env)
    sesame = AllergyField(status="provided", allergens=("sesame",))
    env["source"].bundles[A] = fx.bundle(A).model_copy(update={"allergies": sesame})
    res = assess(env, plan["plan_id"], 2, "breakfast", "MT-T-B3")                # hummus contains sesame
    a = res.json()["chosen"]["assessment"]
    if meal(plan, 2, "breakfast")["template"]["template_id"] == "MT-T-B3":
        pytest.skip("B3 already in this slot")
    assert a["status"] == "unsuitable"
    assert any(x["code"] == "contains_patient_allergen" and x["allergens"] == ["sesame"] for x in a["reasons"])


# ----------------------------------------------------------------------------------------------- assessment validity
def test_an_assessment_expires_after_five_minutes(env):                                  # test 4
    plan = make_plan(env)
    _, data = suitable(env, plan)
    tick(env, minutes=5)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert res.status_code == 200 and res.json()["refusal"]["reasons"][0]["code"] == "assessment_expired"
    assert len(active(env).versions) == 1


def test_within_five_minutes_confirmation_still_recomputes_and_revalidates(env, monkeypatch):   # test 9
    plan = make_plan(env)
    _, data = suitable(env, plan)
    tick(env, minutes=4, seconds=59)
    calls = {"assess": 0, "verify": 0}
    real_assess, real_verify = replacements.ml().replacement.assess_replacement, ml_validator.verify_meal_plan

    def counting_assess(*a, **k):
        calls["assess"] += 1
        return real_assess(*a, **k)

    def failing_verify(*a, **k):
        calls["verify"] += 1
        rep = real_verify(*a, **k)
        bad = rep.checks[0].model_copy(update={"passed": False, "failures": 1, "detail": "forced test failure"})
        return rep.model_copy(update={"passed": False, "checks": (bad, *rep.checks[1:])})
    monkeypatch.setattr(replacements.ml().replacement, "assess_replacement", counting_assess)
    monkeypatch.setattr(ml_validator, "verify_meal_plan", failing_verify)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert calls == {"assess": 1, "verify": 1}
    assert res.json()["refusal"]["reasons"][0]["code"] == "validation_failed"
    assert active(env).active_plan_id == plan["plan_id"] and len(active(env).versions) == 1
    monkeypatch.setattr(ml_validator, "verify_meal_plan", real_verify)
    ok = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"], rid="rep-000002")
    assert ok.status_code == 201 and calls["assess"] == 2


@pytest.mark.parametrize("change", ["allergy", "restriction", "targets", "condition"])
def test_a_change_of_patient_information_invalidates_the_assessment(env, change):       # test 5
    plan = make_plan(env)
    _, data = suitable(env, plan)
    b = fx.bundle(A)
    ts = b.nutrition_targets.target_set
    new = {"allergy": b.model_copy(update={"allergies": AllergyField(status="provided", allergens=("fish",))}),
           "restriction": b.model_copy(update={"dietary_restrictions": b.dietary_restrictions.model_copy(
               update={"items": ("vegetarian",)})}),
           "targets": b.model_copy(update={"nutrition_targets": b.nutrition_targets.model_copy(update={
               "target_set": ts.model_copy(update={"version": "1.0.1"})})}),
           "condition": b.model_copy(update={"conditions": b.conditions.model_copy(update={"items": ()}),
                                             "source": "test-double-system-backend-2"})}[change]
    env["source"].bundles[A] = new
    tick(env, seconds=30)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    body = res.json()
    assert res.status_code == 200 and body["status"] == "refused"
    assert body["refusal"]["reasons"][0]["code"] in ("assessment_invalid", "plan_needs_new_generation")
    assert len(active(env).versions) == 1


def test_a_plan_revision_invalidates_older_assessments(env):                             # test 6
    plan = make_plan(env)
    _, first = suitable(env, plan, day=2, slot="breakfast")
    _, second = suitable(env, plan, day=3, slot="lunch")
    assert confirm(env, plan["plan_id"], first["chosen"]["assessment_id"]).status_code == 201
    res = confirm(env, plan["plan_id"], second["chosen"]["assessment_id"], rid="rep-000002")
    assert res.json()["refusal"]["reasons"][0]["code"] == "assessment_invalid"
    assert len(active(env).versions) == 2


@pytest.mark.parametrize("what", ["catalogue", "registry", "policy", "rules"])
def test_a_catalogue_or_rule_version_change_invalidates_the_assessment(env, what):        # test 7
    plan = make_plan(env)
    _, data = suitable(env, plan)
    e = env["engine"]["engine"]
    rules = CategoryRuleSet(rule_set_id="test-rules", version="1.0.0", data_use="synthetic_test",
                            approval=PolicyApproval(status="synthetic_test", approved_by="test-approver",
                                                    approved_at=fx.NOW, reference="SYNTHETIC test rule set"),
                            rules=())
    env["engine"]["engine"] = EngineConfig(
        data_use="synthetic_test",
        catalogue=e.catalogue.model_copy(update={"version": "1.0.1"}) if what == "catalogue" else e.catalogue,
        registry=e.registry.model_copy(update={"version": "1.0.1"}) if what == "registry" else e.registry,
        policy=e.policy.model_copy(update={"version": "1.0.1"}) if what == "policy" else e.policy,
        category_rules=rules if what == "rules" else None)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert res.json()["status"] == "refused"
    assert res.json()["refusal"]["reasons"][0]["code"] in ("assessment_invalid", "plan_needs_new_generation")
    assert len(active(env).versions) == 1


def _critical(env, eid, bundle):
    now = tick(env, minutes=1)
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.glucose_event", secret=SECRET)
    payload = {"event": {"event_id": eid, "patient_id": A, "reading_id": f"rd-{eid}",
                         "measured_at": (now - timedelta(seconds=10)).isoformat(), "classification": "critical",
                         "classification_source": "TEST authoritative classifier"},
               "bundle": bundle.model_dump(mode="json")}
    return env["client"].post("/gmp/internal/glucose-events", json=payload, headers={"X-DMS-Service-Assertion": token})


def test_an_open_episode_alone_does_not_block_but_an_active_hold_does(env):    # test 8 (scope decision 2026-12-28)
    plan = make_plan(env)
    _, data = suitable(env, plan)
    # a critical reading opens an episode; its one regeneration attempt is REFUSED here (the bundle delivered with
    # the event has unknown allergies), so the active plan stays the same plan and the episode stays OPEN, no hold
    assert _critical(env, "e1", fx.bundle(A, allergies="unknown")).status_code == 202
    st = active(env)
    assert st.active_plan_id == plan["plan_id"] and st.open_episode is not None and st.active_hold is None
    ok = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert ok.status_code == 201, ok.text                       # the open episode alone does not block
    replaced = ok.json()["plan"]
    st = active(env)
    assert st.active_plan_id == replaced["plan_id"] and len(st.versions) == 2 and st.open_episode is not None
    _, data2 = suitable(env, replaced, day=4, slot="dinner")    # assessed before the hold exists
    # still critical after the completed attempt -> Critical Glucose Hold -> replacements refused
    assert _critical(env, "e2", fx.bundle(A)).status_code == 202
    assert active(env).active_hold is not None
    blocked = assess(env, replaced["plan_id"], 2, "breakfast", "MT-T-B2")
    assert blocked.status_code == 409 and blocked.json()["status"] == "on_hold"
    again = confirm(env, replaced["plan_id"], data2["chosen"]["assessment_id"], rid="rep-000002")
    assert again.json()["status"] == "refused"
    assert again.json()["refusal"]["reasons"][0]["code"] == "assessment_invalid"
    assert "doctor" in again.json()["refusal"]["reasons"][0]["detail"]
    assert active(env).active_plan_id == replaced["plan_id"] and len(active(env).versions) == 2


def _run_owed(env):
    token = service_auth.encode_assertion(issuer=service_auth.SYSTEM, audience=service_auth.GMP, subject=A,
                                          purpose="gmp.regeneration_retry", secret=SECRET)
    return env["client"].post("/gmp/internal/regenerations/run", json={"patient_uid": A},
                              headers={"X-DMS-Service-Assertion": token})


def test_an_owed_regeneration_does_not_block_and_still_runs_exactly_once_afterwards(env, monkeypatch):
    plan = make_plan(env)
    _, data = suitable(env, plan)
    monkeypatch.setattr(r, "_run_in_background", lambda *a, **k: None)       # keep the ONE attempt owed (pending)
    assert _critical(env, "e1", fx.bundle(A)).status_code == 202
    st = active(env)
    assert st.open_episode.regeneration == "pending" and st.active_hold is None
    ok = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert ok.status_code == 201, ok.text                       # not blocked by the open episode
    replaced = ok.json()["plan"]["plan_id"]
    # the owed attempt is not lost: it runs once and supersedes the replaced plan, which stays in history
    assert _run_owed(env).json()["action"] == "regenerated"
    st = active(env)
    assert st.open_episode.regeneration == "succeeded" and st.active_hold is None
    assert [v.status for v in st.versions] == ["superseded", "superseded", "active"]
    assert st.versions[1].plan_id == replaced and st.versions[2].trigger == "critical_glucose_regeneration"
    assert _run_owed(env).json()["action"] == "nothing_to_run"   # never a second attempt


def test_after_the_doctor_clears_the_hold_replacements_are_possible_again(env):
    plan = make_plan(env)
    assert _critical(env, "e1", fx.bundle(A, allergies="unknown")).status_code == 202      # attempt refused
    assert _critical(env, "e2", fx.bundle(A)).status_code == 202                            # still critical
    assert active(env).active_hold is not None
    assert assess(env, plan["plan_id"], 2, "breakfast", "MT-T-B2").status_code == 409
    c = env["client"]
    by_patient = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "self-cleared"},
                        headers=H(A))
    assert by_patient.status_code == 403 and active(env).active_hold is not None           # patient cannot clear
    cleared = c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-77"},
                     headers=H("doctor1"))
    assert cleared.status_code == 200
    st = active(env)
    assert st.active_hold is None and st.open_episode is None and st.holds[-1].cleared_by == "doctor1"
    _, data = suitable(env, plan)
    ok = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"], rid="rep-000009")
    assert ok.status_code == 201, ok.text
    assert active(env).active_plan_id == ok.json()["plan"]["plan_id"]


def test_concurrent_changes_never_produce_a_partial_or_inconsistent_save(env, monkeypatch):   # test 10
    plan = make_plan(env)
    _, one = suitable(env, plan, day=2, slot="breakfast")
    _, two = suitable(env, plan, day=4, slot="dinner")
    real_stage = plan_store.stage_plan
    raced = {"done": False}

    def stage_then_race(store, p):
        real_stage(store, p)
        if not raced["done"]:                     # while confirmation 2 is between staging and commit,
            raced["done"] = True                  # confirmation 1 commits first
            assert confirm(env, plan["plan_id"], one["chosen"]["assessment_id"], rid="rep-000001").status_code == 201
    monkeypatch.setattr(plan_store, "stage_plan", stage_then_race)
    res = confirm(env, plan["plan_id"], two["chosen"]["assessment_id"], rid="rep-000002")
    assert res.json()["refusal"]["reasons"][0]["code"] == "assessment_invalid"
    st = active(env)
    assert len(st.versions) == 2 and sum(v.status == "active" for v in st.versions) == 1
    winner = plan_store.load_plan(env["store"], st.active_plan_id, A).model_dump(mode="json")
    assert changed(plan, winner) == [(2, "breakfast")]               # exactly confirmation 1, nothing of 2


def test_a_storage_failure_leaves_the_active_plan_unchanged(env, monkeypatch):
    plan = make_plan(env)
    _, data = suitable(env, plan)

    def broken(*a, **k):
        raise StoreError("test: storage down")
    monkeypatch.setattr(plan_store, "stage_plan", broken)
    res = confirm(env, plan["plan_id"], data["chosen"]["assessment_id"])
    assert res.status_code == 503 and active(env).active_plan_id == plan["plan_id"]


def test_assessments_belong_to_their_patient_and_plan(env):
    plan_a = make_plan(env, A)
    plan_b = make_plan(env, B, rid="req-000002")
    _, data = suitable(env, plan_a)
    stolen = confirm(env, plan_b["plan_id"], data["chosen"]["assessment_id"], uid=B)
    assert stolen.json()["refusal"]["reasons"][0]["code"] == "assessment_invalid"
    assert assess(env, plan_a["plan_id"], 2, "breakfast", "MT-T-B2", uid=B).status_code == 409
    assert env["client"].post(f"/gmp/meal-plans/{plan_a['plan_id']}/replacements/assess",
                              json={"day_index": 2, "slot_id": "breakfast", "template_id": "MT-T-B2"}).status_code \
        == 401


def test_past_days_cannot_be_replaced(env):
    plan = make_plan(env)
    tick(env, days=3)
    res = assess(env, plan["plan_id"], 1, "breakfast", "MT-T-B2")
    assert res.status_code == 422


# ----------------------------------------------------------------------------------------------- categories
def _cat_engine(decision=None):
    cats = {"breakfast": ("breakfast",), "lunch": ("lunch",), "dinner": ("dinner",)}
    reg = TemplateRegistry(registry_id="test-cat", version="1.0.0", data_use="synthetic_test", templates=tuple(
        t.model_copy(update={"categories": tuple(CategoryAssignment(category=c, reason=f"SYNTHETIC test category {c}",
                                                                    status="synthetic_test")
                                                 for c in cats[t.meal_types[0]])})
        for t in fx.registry().templates))
    rules = None if decision is None else CategoryRuleSet(
        rule_set_id="test-rules", version="1.0.0", data_use="synthetic_test",
        approval=PolicyApproval(status="synthetic_test", approved_by="test-approver", approved_at=fx.NOW,
                                reference="SYNTHETIC test rule set - not a clinical rule"),
        rules=(CrossCategoryRule(rule_id="CCR-T-BRK-LUNCH", slot_category="breakfast", meal_category="lunch",
                                 decision=decision, reason="SYNTHETIC test rule - not a clinical rule"),))
    return _engine(registry=reg, rules=rules, mapping=APPROVED_SLOT_CATEGORY_MAPPING)


@pytest.mark.parametrize("decision,expected", [("permitted", "suitable"), ("prohibited", "category_prohibited"),
                                               (None, "category_rule_missing")])
def test_cross_category_requests_follow_the_approved_rules(env, decision, expected):       # tests 1-3
    env["engine"]["engine"] = _cat_engine(decision)
    plan = make_plan(env)
    res = assess(env, plan["plan_id"], 2, "breakfast", "MT-T-L1")
    a = res.json()["chosen"]["assessment"]
    if expected == "suitable":
        assert a["status"] == "suitable" and a["category"] == "permitted", a["reasons"]
        done = confirm(env, plan["plan_id"], res.json()["chosen"]["assessment_id"])
        assert done.status_code == 201, done.text
        rec = done.json()["replacement"]
        assert rec["category_basis"] == "cross_category_rule" and rec["category_rule_id"] == "CCR-T-BRK-LUNCH"
    else:
        assert a["status"] == "unsuitable" and expected in [x["code"] for x in a["reasons"]]
        assert res.json()["chosen"]["assessment_id"] is None
        assert a["items"], "the meal is still fully assessed and its nutrition shown"


def test_production_has_no_cross_category_rules_and_never_loads_unregistered_ones(monkeypatch, tmp_path):
    rules = CategoryRuleSet(rule_set_id="prod-rules", version="1.0.0", data_use="production",
                            approval=PolicyApproval(status="approved", approved_by="gmp-doctor", approved_at=fx.NOW,
                                                    reference="SYNTHETIC unregistered rule set"), rules=())
    path = tmp_path / "rules.json"
    path.write_text(rules.model_dump_json(), encoding="utf-8")
    monkeypatch.setenv("DMS_GMP_CATEGORY_RULES_PATH", str(path))
    monkeypatch.setenv("DMS_GMP_CATEGORY_RULES_SHA256", rules.sha256)
    assert orchestrator.production_engine_config().category_rules is None


# ------------------------------------------------- D2 x replacement rule: the complete sequence (scope 2026-12-28)
def test_d2_sequence_replacement_before_the_one_regeneration_then_hold_then_doctor_clearance(env, monkeypatch):
    c = env["client"]
    # 1. an active plan (version 1)
    v1 = make_plan(env)["plan_id"]
    # 2. a critical glucose episode begins; its ONE regeneration attempt is owed but has not run yet
    monkeypatch.setattr(r, "_run_in_background", lambda *a, **k: None)
    assert _critical(env, "e1", fx.bundle(A)).status_code == 202
    status = c.get("/gmp/meal-plans/status", headers=H(A)).json()
    assert status["open_episode"]["regeneration"] == "pending" and status["doctor_evaluation_required"] is False
    # 3. before the regeneration, the patient replaces a meal (version 2) - the open episode alone does not block
    chosen, data = suitable(env, {"plan_id": v1, **c.get(f"/gmp/meal-plans/{v1}", headers=H(A)).json()["plan"]})
    ok = confirm(env, v1, data["chosen"]["assessment_id"])
    assert ok.status_code == 201, ok.text
    v2 = ok.json()["plan"]["plan_id"]
    # 4. the one permitted regeneration runs
    assert _run_owed(env).json()["action"] == "regenerated"
    # 5. the regenerated plan is the active plan, presented with its trigger
    act = c.get("/gmp/meal-plans/active", headers=H(A)).json()
    v3 = act["plan"]["plan_id"]
    assert v3 not in (v1, v2) and act["status"] == "active"
    assert act["version"]["trigger"] == "critical_glucose_regeneration" and act["version"]["version_number"] == 3
    # 6. the previous plan WITH the patient's replacement stays accessible in history
    hist = c.get("/gmp/meal-plans/history", headers=H(A)).json()
    assert hist["active_plan_id"] == v3
    assert [(v["plan_id"], v["status"], v["trigger"]) for v in hist["versions"]] == [
        (v3, "active", "critical_glucose_regeneration"),
        (v2, "superseded", "patient_meal_replacement"),
        (v1, "superseded", hist["versions"][2]["trigger"])]
    assert hist["versions"][1]["superseded_by"] == v3
    old = c.get(f"/gmp/meal-plans/{v2}", headers=H(A)).json()
    assert old["status"] == "superseded"
    slot = next(s for s in old["plan"]["days"][1]["slots"] if s["slot_id"] == "breakfast")
    assert slot["meal"]["template"]["template_id"] == chosen
    assert slot["meal"]["replacement"]["previous_plan_id"] == v1
    doc = c.get(f"/gmp/clinician/patients/{A}/plans/history", headers=H("doctor1")).json()
    rep = next(e for e in doc["versions"] if e["version"]["plan_id"] == v2)["replacement"]
    assert rep["day_index"] == 2 and rep["slot_id"] == "breakfast" and rep["new_template"]["template_id"] == chosen
    # 7. a second regeneration is not allowed
    assert _run_owed(env).json()["action"] == "nothing_to_run"
    # 8. still critical after the completed attempt -> hold: no regeneration, replacements blocked
    held = _critical(env, "e2", fx.bundle(A))
    assert held.status_code == 202 and held.json()["action"] == "hold_set"
    assert _run_owed(env).json()["action"] == "nothing_to_run"
    st = active(env)
    assert len(st.versions) == 3 and st.active_plan_id == v3 and st.active_hold is not None
    blocked = assess(env, v3, 2, "breakfast", "MT-T-B2")
    assert blocked.status_code == 409 and blocked.json()["status"] == "on_hold"
    # 9. the linked doctor clears the hold -> replacements are available again
    assert c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-d2-1"},
                  headers=H("doctor2")).status_code == 403                          # not the linked doctor
    assert c.post("/gmp/meal-plans/holds/clear", json={"patient_uid": A, "decision_reference": "consult-d2-1"},
                  headers=H("doctor1")).status_code == 200
    plan3 = c.get(f"/gmp/meal-plans/{v3}", headers=H(A)).json()["plan"]
    _, again = suitable(env, plan3)
    done = confirm(env, v3, again["chosen"]["assessment_id"], rid="rep-000020")
    assert done.status_code == 201, done.text
    assert [v.status for v in active(env).versions] == ["superseded", "superseded", "superseded", "active"]
