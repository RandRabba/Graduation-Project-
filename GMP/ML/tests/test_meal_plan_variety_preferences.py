"""Engine 1.3.0 ranking preferences (builder.build_days), on the SYNTHETIC USDA demo profiles (tests/gmp_usda_demo.py):

  1. within-day variety - an option already placed today ranks after the others (two snack slots get two different
     snacks when an alternative fits); a preference only: a single eligible snack still fills both slots;
  2. avoid yesterday - a NEW main meal used on the previous day ranks after the other new meals; a preference only:
     a repeat is still chosen when no alternative fits; the patient's own (preserved / modified) meals keep priority.

Neither is a clinical rule; nutritional feasibility, filtering and the independent validation are unchanged.
Golden hashes / counts below were produced by the PRE-change engine (1.2.0) on the same inputs: plans where the new
preferences are irrelevant must stay byte-identical.
"""
from __future__ import annotations

import hashlib
import json

import pytest

import gmp_usda_demo as demo
import meal_plan_fixtures as fx
from dms_ml.meal_plan.contracts import GenerationRefusal
from dms_ml.meal_plan.evaluation import evaluate_case
from dms_ml.meal_plan.generator import ENGINE_VERSION, generate_meal_plan
from dms_ml.meal_plan.policy import VarietyRules
from dms_ml.meal_plan.templates import TemplateRegistry
from dms_ml.meal_plan.validator import verify_meal_plan

MAINS = ("breakfast", "lunch", "dinner")


def profile(pid: str) -> demo.Profile:
    return next(p for p in demo.PROFILES if p.profile_id == pid)


def key(meal) -> str:
    return meal.template.template_id if meal.template else f"own:{meal.source_meal}"


def generate(inputs):
    plan = generate_meal_plan(**inputs, now=fx.NOW)
    assert not isinstance(plan, GenerationRefusal), plan
    return plan


def assert_valid(plan, inputs):
    report = verify_meal_plan(plan, request=inputs["request"], snapshot=inputs["snapshot"],
                              catalogue=inputs["catalogue"], registry=inputs["registry"], policy=inputs["policy"],
                              validated_at=fx.NOW)
    assert report.passed, [c for c in report.checks if not c.passed]


def days_hash(plan) -> str:
    return hashlib.sha256(json.dumps([d.model_dump(mode="json") for d in plan.days],
                                     sort_keys=True).encode()).hexdigest()[:16]


def with_registry(inputs: dict, keep) -> dict:
    """The same inputs with a reduced SYNTHETIC registry (only templates for which keep(template) is true)."""
    reg = inputs["registry"]
    return dict(inputs, registry=TemplateRegistry(registry_id=reg.registry_id, version=reg.version,
                                                  data_use=reg.data_use,
                                                  templates=tuple(t for t in reg.templates if keep(t))))


def test_engine_version_records_the_change():
    assert ENGINE_VERSION == "1.3.0"


# ------------------------------------------------------------------------------------------- 1. within-day variety
@pytest.mark.parametrize("days", demo.DURATIONS)
def test_two_snack_slots_get_different_snacks_when_alternatives_exist(days):
    inputs = profile("d-two-snacks").inputs(days)
    plan = generate(inputs)
    assert_valid(plan, inputs)
    for d in plan.days:
        snacks = [key(s.meal) for s in d.slots if s.meal_type == "snack"]
        assert len(snacks) == 2 and snacks[0] != snacks[1], (d.day_index, snacks)   # before 1.3.0: 83 of 90 days


def test_a_single_eligible_snack_still_fills_both_snack_slots():
    one = "MT-T-USDA-SNK-APPLE"
    base = profile("d-two-snacks").inputs(7)
    # a generous SYNTHETIC variety cap so one snack may legally appear twice a day for 7 days
    inputs = with_registry(dict(base, policy=fx.policy(variety=VarietyRules(window_days=7, max_uses_in_window=14))),
                           lambda t: "snack" not in t.meal_types or t.template_id == one)
    plan = generate(inputs)
    assert_valid(plan, inputs)
    for d in plan.days:
        assert [key(s.meal) for s in d.slots if s.meal_type == "snack"] == [one, one]   # allowed, never refused


# ------------------------------------------------------------------------------------------- 2. avoid yesterday
@pytest.mark.parametrize("days", demo.DURATIONS)
def test_a_new_main_meal_is_not_repeated_on_the_next_day_when_alternatives_exist(days):
    inputs = profile("e-meal-history").inputs(days)
    plan = generate(inputs)
    assert_valid(plan, inputs)
    for prev, cur in zip(plan.days, plan.days[1:]):
        before = {s.slot_id: key(s.meal) for s in prev.slots}
        for s in cur.slots:
            if s.slot_id in MAINS and s.meal.origin == "new":
                assert before[s.slot_id] != key(s.meal), (cur.day_index, s.slot_id)   # before: 4/8/17/52 repeats


def test_a_repeat_is_still_allowed_when_no_alternative_exists():
    only = "MT-T-USDA-DIN-CHKRICECUCUMBER"
    base = profile("a-standard").inputs(7)
    inputs = with_registry(dict(base, policy=fx.policy(variety=VarietyRules(window_days=7, max_uses_in_window=7))),
                           lambda t: "dinner" not in t.meal_types or t.template_id == only)
    plan = generate(inputs)
    assert_valid(plan, inputs)
    assert {key(s.meal) for d in plan.days for s in d.slots if s.slot_id == "dinner"} == {only}


@pytest.mark.parametrize("days,own", [(7, 3), (30, 14), (90, 39)])
def test_patient_meal_history_preferences_are_preserved(days, own):
    inputs = profile("e-meal-history").inputs(days)
    plan = generate(inputs)
    origins = [(s.slot_id, s.meal.origin) for d in plan.days for s in d.slots]
    # identical to engine 1.2.0: the patient's breakfast kept and lunch modified on exactly as many days
    assert origins.count(("breakfast", "preserved")) == own
    assert origins.count(("lunch", "modified")) == own
    assert {o for _, o in origins} == {"preserved", "modified", "new"}
    eaten = {it.food_ref for m in inputs["snapshot"].bundle.confirmed_meals.items for it in m.items}
    new_mains = [s.meal for d in plan.days for s in d.slots if s.slot_id in MAINS and s.meal.origin == "new"]
    assert new_mains and all(any(it.food_ref in eaten for it in m.items) for m in new_mains)  # familiar foods kept


def test_higher_energy_with_limited_dinners_still_plans_and_repeats_only_where_unavoidable():
    inputs = profile("c-higher-energy").inputs(90)
    plan = generate(inputs)
    assert_valid(plan, inputs)
    repeats = sum(1 for a, b in zip(plan.days, plan.days[1:])
                  for sa, sb in zip(a.slots, b.slots) if key(sa.meal) == key(sb.meal))
    assert repeats <= 5                     # engine 1.2.0: 10; the rest are dinners few templates can fill
    dinners = {key(s.meal) for d in plan.days for s in d.slots if s.slot_id == "dinner"}
    assert len(dinners) >= 5


# ------------------------------------------------------------------------------------ safety, determinism, scope
@pytest.mark.parametrize("pid", ["a-standard", "b-lower-carb", "c-higher-energy", "d-two-snacks", "e-meal-history"])
@pytest.mark.parametrize("days", demo.DURATIONS)
def test_every_plan_stays_valid_and_deterministic(pid, days):
    r = evaluate_case(profile(pid).inputs(days), now=fx.NOW)
    assert r["outcome"] == "plan" and r["deterministic"]
    assert r["hard"]["violations"] == 0


@pytest.mark.parametrize("pid", ["f-milk-allergy", "g-vegetarian", "h-no-targets"])
def test_refusals_are_unchanged(pid):
    for days in demo.DURATIONS:
        r = evaluate_case(profile(pid).inputs(days), now=fx.NOW)
        assert r["outcome"] == "refused" and r["deterministic"]


GOLDEN_1_2_0 = {      # sha256(days JSON)[:16] from engine 1.2.0 - plans the new preferences do not touch
    ("a-standard", 7): "a946ce7b142d00e8", ("a-standard", 14): "e38a2e0637ab9f06",
    ("a-standard", 30): "f22e966351f9f053", ("a-standard", 90): "674662b45cb2f282",
    ("b-lower-carb", 7): "6c99d5552ff841aa", ("b-lower-carb", 14): "148adeafaa0d0b3a",
    ("b-lower-carb", 30): "80e1446d068ae82a", ("b-lower-carb", 90): "964429ea0eac35f6",
    ("c-higher-energy", 7): "fafdc64b8c64c12b", ("c-higher-energy", 14): "45550bcbf4e333f5",
    ("c-higher-energy", 30): "e1974ad408dc2da2",
}


@pytest.mark.parametrize("pid,days", sorted(GOLDEN_1_2_0))
def test_plans_where_the_preferences_are_irrelevant_are_unchanged(pid, days):
    assert days_hash(generate(profile(pid).inputs(days))) == GOLDEN_1_2_0[(pid, days)]
