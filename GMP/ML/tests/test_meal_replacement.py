"""Patient meal replacement (dms_ml.meal_plan.replacement): assessment of a chosen meal, suggested alternatives,
cross-category rules, binding of an assessment to its inputs, D6 fibre handling, D7 provenance, and the independent
whole-plan validation (V14 / V23) of the new plan.

SYNTHETIC test data only (meal_plan_fixtures: made-up foods, targets and "test-" approvals). Cross-category rule sets
here are TEST rule sets, not clinical rules; production has none (category_rules.PRODUCTION_CATEGORY_RULE_SETS).
"""
from __future__ import annotations

from datetime import date

import pytest

import meal_plan_fixtures as fx
from test_food_catalogue import ALL_CLEAR, approve, complete_review
from dms_ml.meal_plan import arithmetic
from dms_ml.meal_plan.catalogue_check import check_published
from dms_ml.meal_plan.catalogue_publish import publish
from dms_ml.meal_plan.catalogue_source_usda import load_usda_foundation_source
from dms_ml.meal_plan.category_rules import (PRODUCTION_CATEGORY_RULE_SETS, CategoryRuleSet, CrossCategoryRule,
                                             evaluate)
from dms_ml.meal_plan.contracts import (AllergyField, CategoryAssignment, DIETARY_RESTRICTIONS, FoodNutrient,
                                        FoodSnapshot, MealPlan, NutrientSource, SlotConfiguration, SlotSpec,
                                        make_snapshot)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.policy import PolicyApproval, VarietyRules
from dms_ml.meal_plan.replacement import (ReplacementInputs, assess_replacement, relevant_patient_data_sha256,
                                          replacement_alternatives, replacement_candidates)
from dms_ml.meal_plan.templates import TemplateRegistry
from dms_ml.meal_plan.text_screen import engine_text_problem
from dms_ml.meal_plan.validator import validate_plan, verify_meal_plan

REP_ID = "test-rep-0001"
# SYNTHETIC test policy with a wide variety allowance, so that the small fixture registry can always build a base
# plan (also for allergic / restricted test patients). Variety itself is tested with an explicit strict policy.
POL = fx.policy(variety=VarietyRules(window_days=7, max_uses_in_window=7))
NO_FIBRE_TS = fx.targets(1, per_slot={**fx.targets(1).per_slot, "dinner": {"energy_kcal": fx.R(280, 600),
                                                                           "carbohydrate_g": fx.R(20, 60)}})


# ---------------------------------------------------------------------------------------------------- helpers
def _plan(*, reg=None, cat=None, pol=None, slots=None, ts=None, bundle_kwargs=None, duration=7):
    ts = ts or fx.targets(1)
    req = fx.request(duration, **({"slot_configuration": slots} if slots else {}))
    b = fx.bundle(target_set=ts, **(bundle_kwargs or {}))
    snap = make_snapshot(b, request_id=req.request_id, created_at=fx.NOW)
    plan = generate_meal_plan(request=req, snapshot=snap, catalogue=cat or fx.catalogue(),
                              registry=reg or fx.registry(), policy=pol or POL, now=fx.NOW, plan_id="mp-base")
    assert isinstance(plan, MealPlan), plan
    return plan


def _inputs(plan, *, reg=None, cat=None, pol=None, ts=None, bundle_kwargs=None, rules=None, rid=REP_ID,
            bundle=None):
    req = fx.request(plan.duration_days, request_id=rid, trigger="patient_meal_replacement",
                     slot_configuration=plan.slot_configuration)
    b = bundle or fx.bundle(target_set=ts or plan.targets_used, **(bundle_kwargs or {}))
    snap = make_snapshot(b, request_id=req.request_id, created_at=fx.NOW)
    return ReplacementInputs(plan=plan, request=req, snapshot=snap, catalogue=cat or fx.catalogue(),
                             registry=reg or fx.registry(), policy=pol or POL, now=fx.NOW,
                             category_rules=rules, new_plan_id=f"mp-{rid}")


def _slot(plan, day, slot):
    return next(s for s in plan.days[day - 1].slots if s.slot_id == slot)


def _other_template(plan, day, slot, candidates, **kw):
    """The first candidate (not the current meal) that is SUITABLE with the base inputs (variety etc. respected)."""
    cur = _slot(plan, day, slot).meal.template.template_id
    inp = _inputs(plan, **kw)
    return next(t for t in candidates if t != cur and
                assess_replacement(inp, day_index=day, slot_id=slot, template_id=t).assessment.status == "suitable")


def _codes(outcome):
    return [r.code for r in outcome.assessment.reasons]


def _changed_meals(old, new):
    out = []
    for od, nd in zip(old.days, new.days):
        for os_, ns in zip(od.slots, nd.slots):
            if os_.meal != ns.meal:
                out.append((nd.day_index, ns.slot_id))
    return out


def _tmpl(tid, meal_types, comps, cats=(), name=None):
    t = fx._t(tid, meal_types, comps)
    upd = {"categories": tuple(CategoryAssignment(category=c, reason=f"SYNTHETIC test category {c}",
                                                  status="synthetic_test") for c in cats)}
    if name:
        upd["name_en"] = name
    return t.model_copy(update=upd)


BREAKFASTS = ["MT-T-BRK-EGG", "MT-T-BRK-YOG", "MT-T-BRK-HUM"]


# ---------------------------------------------------------------------------------------------------- S1 / S2 / N1
def test_a_suitable_chosen_meal_is_fully_calculated_from_the_catalogue_and_validated():
    plan = _plan()
    inp = _inputs(plan)
    tid = _other_template(plan, 2, "breakfast", BREAKFASTS)
    out = assess_replacement(inp, day_index=2, slot_id="breakfast", template_id=tid)
    a = out.assessment
    assert a.status == "suitable", a.reasons
    assert a.category == "same_category" and a.portion_basis == "fits_targets"
    t = fx.registry().template(tid)
    cat = fx.catalogue()
    # every ingredient, its amount and all five nutrients come from the catalogue (independent recomputation)
    assert [i.food_ref for i in a.items] == [c.food_ref for c in t.components]
    for item in a.items:
        assert item.nutrients == arithmetic.item_nutrients(cat.food(item.food_ref), item.amount)
        assert set(item.nutrients) == {"energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g"}
    assert a.meal_totals == arithmetic.total([i.nutrients for i in a.items])
    assert {c.nutrient: c.result for c in a.meal_check}["energy_kcal"] == "within"
    # the new plan exists, passed the independent validator and only this meal changed
    p = out.plan
    assert p is not None and p.validation.passed
    assert [c.check_id for c in p.validation.checks][-1] == "V23_replacement"
    assert _changed_meals(plan, p) == [(2, "breakfast")]
    meal = _slot(p, 2, "breakfast").meal
    assert meal.template.template_id == tid and meal.replacement.previous_plan_id == plan.plan_id
    assert meal.replacement.requested_kind == "chosen_meal" and meal.replacement.category_basis == "same_category"
    assert meal.replacement.previous_meal.template == _slot(plan, 2, "breakfast").meal.template
    # re-verification with the previous plan independently passes; day totals recomputed
    rep = verify_meal_plan(p, request=inp.request, snapshot=inp.snapshot, catalogue=inp.catalogue,
                           registry=inp.registry, policy=inp.policy, validated_at=fx.NOW, previous_plan=plan)
    assert rep.passed
    assert p.days[1].totals == arithmetic.total([s.meal.totals for s in p.days[1].slots])


def test_the_portion_is_one_permitted_scale_of_the_template():                      # S9 / P1
    plan = _plan()
    inp = _inputs(plan)
    tid = _other_template(plan, 3, "lunch", ["MT-T-LUN-CHK", "MT-T-LUN-FISH", "MT-T-LUN-LEN"])
    a = assess_replacement(inp, day_index=3, slot_id="lunch", template_id=tid).assessment
    assert a.status == "suitable"
    t = fx.registry().template(tid)
    rules = fx.policy().portion
    assert rules.min_scale <= a.portion_scale <= rules.max_scale
    for item, comp in zip(a.items, t.components):
        expected = comp.reference_amount if (not comp.scalable or a.portion_scale == 1) else \
            arithmetic.round_to_step(arithmetic.dec(comp.reference_amount) * arithmetic.dec(a.portion_scale),
                                     rules.amount_step)
        assert item.amount == expected
        assert item.amount % rules.amount_step == 0 or not comp.scalable


def test_different_approved_targets_give_different_portions_of_the_same_meal():      # P2 / H4
    big = _tmpl("MT-T-BRK-BIG", ["breakfast"], [("NUTS", 150), ("DATES", 100)])
    reg = fx.registry((*fx.TEMPLATES, big))
    plan = _plan(reg=reg)
    small_out = assess_replacement(_inputs(plan, reg=reg), day_index=1, slot_id="breakfast",
                                   template_id="MT-T-BRK-BIG")
    assert small_out.assessment.status == "unsuitable"
    roomy = fx.targets(1, per_slot={**fx.targets(1).per_slot, "breakfast": {"energy_kcal": fx.R(250, 1500),
                                                                             "carbohydrate_g": fx.R(20, 130)}},
                       daily={"energy_kcal": fx.R(1100, 3200), "carbohydrate_g": fx.R(100, 320)})
    plan2 = _plan(reg=reg, ts=roomy)
    ok = assess_replacement(_inputs(plan2, reg=reg), day_index=1, slot_id="breakfast", template_id="MT-T-BRK-BIG")
    assert ok.assessment.status == "suitable", ok.assessment.reasons
    assert ok.plan is not None


# ---------------------------------------------------------------------------------------------------- H1-H3
def test_a_high_energy_meal_is_refused_with_the_calculated_value_and_the_approved_limit():
    big = _tmpl("MT-T-BRK-BIG", ["breakfast"], [("NUTS", 150), ("DATES", 100)])
    reg = fx.registry((*fx.TEMPLATES, big))
    plan = _plan(reg=reg)
    out = assess_replacement(_inputs(plan, reg=reg), day_index=1, slot_id="breakfast", template_id="MT-T-BRK-BIG")
    a = out.assessment
    assert a.status == "unsuitable" and out.plan is None
    assert a.portion_basis == "smallest_permitted" and a.portion_scale == fx.policy().portion.min_scale
    r = next(r for r in a.reasons if r.code == "meal_target_exceeded" and r.nutrient == "energy_kcal")
    assert r.limit == 450 and r.value == a.meal_totals["energy_kcal"].lower and r.value > 450
    assert "450" in r.detail and "smallest permitted portion" in r.detail
    assert all(not engine_text_problem(x.detail) for x in a.reasons)


def test_a_meal_that_fits_its_slot_but_breaks_the_daily_range_is_refused():          # H2
    plan = _plan()
    day = plan.days[0]
    others = sum(s.meal.totals["energy_kcal"].lower for s in day.slots if s.slot_id != "breakfast")
    ts = plan.targets_used.model_copy(update={"daily": {**plan.targets_used.daily,
                                                        "energy_kcal": fx.R(100, others + 200)}})
    tid = _other_template(plan, 1, "breakfast", BREAKFASTS)
    a = assess_replacement(_inputs(plan, ts=ts), day_index=1, slot_id="breakfast", template_id=tid).assessment
    assert a.status == "unsuitable"
    r = next(r for r in a.reasons if r.code == "day_target_exceeded")
    assert r.nutrient == "energy_kcal" and r.limit == others + 200


def test_carbohydrate_below_the_approved_minimum_is_refused():                        # H3
    low = _tmpl("MT-T-BRK-LOW", ["breakfast"], [("EGG", 150), ("CHEESE", 40)])
    reg = fx.registry((*fx.TEMPLATES, low))
    plan = _plan(reg=reg)
    a = assess_replacement(_inputs(plan, reg=reg), day_index=1, slot_id="breakfast",
                           template_id="MT-T-BRK-LOW").assessment
    assert a.status == "unsuitable"
    assert any(r.code == "meal_target_not_reached" and r.nutrient == "carbohydrate_g" for r in a.reasons)


# ---------------------------------------------------------------------------------------------------- allergies
def test_an_allergen_in_a_secondary_ingredient_refuses_the_meal():                   # A1 / A2
    nut = AllergyField(status="provided", allergens=("tree_nuts",), source="test")
    plan = _plan(bundle_kwargs={"allergies": nut})
    a = assess_replacement(_inputs(plan, bundle_kwargs={"allergies": nut}), day_index=1, slot_id="breakfast",
                           template_id="MT-T-BRK-YOG").assessment         # yogurt + dates + NUTS (third ingredient)
    assert a.status == "unsuitable"
    r = next(r for r in a.reasons if r.code == "contains_patient_allergen")
    assert r.food_ref == fx.ref("NUTS") and r.allergens == ("tree_nuts",)


def test_the_meal_name_is_not_used_only_the_ingredients():                            # A5
    hidden = _tmpl("MT-T-BRK-PLAIN", ["breakfast"], [("YOGURT", 150), ("NUTS", 10), ("APPLE", 100)],
                   name="Plain morning bowl")
    named = _tmpl("MT-T-BRK-NAMED", ["breakfast"], [("YOGURT", 150), ("APPLE", 150), ("DATES", 20)],
                  name="Nut-style morning bowl")
    reg = fx.registry((*fx.TEMPLATES, hidden, named))
    nut = AllergyField(status="provided", allergens=("tree_nuts",), source="test")
    plan = _plan(reg=reg, bundle_kwargs={"allergies": nut})
    inp = _inputs(plan, reg=reg, bundle_kwargs={"allergies": nut})
    assert "contains_patient_allergen" in _codes(assess_replacement(inp, day_index=1, slot_id="breakfast",
                                                                    template_id="MT-T-BRK-PLAIN"))
    assert "contains_patient_allergen" not in _codes(assess_replacement(inp, day_index=1, slot_id="breakfast",
                                                                        template_id="MT-T-BRK-NAMED"))


def test_unknown_allergen_information_is_never_treated_as_safe():                     # A3
    unknown = FoodSnapshot(food_ref="usda_fdc:999001", source="usda_fdc", source_record_id="999001",
                           name_en="Test real-namespace food", food_kind="generic_food", basis_amount=100.0,
                           basis_unit="g", basis_status="confirmed",
                           nutrients={k: FoodNutrient(state="reported", value=v)
                                      for k, v in zip(fx.KEYS, (60, 5, 4, 3, 0))},
                           review_status="synthetic_test", source_version="synthetic-test-fixture",
                           allergen_data="unreviewed", dietary_attributes={r: "unknown" for r in DIETARY_RESTRICTIONS},
                           usable=True)
    cat = fx.catalogue((unknown,))
    t = fx._t("MT-T-BRK-UNK", ["breakfast"], [("APPLE", 100), ("BREAD_WG", 60)]).model_copy(
        update={"components": (*fx._t("MT-T-BRK-UNK", ["breakfast"], [("APPLE", 100), ("BREAD_WG", 60)]).components,
                               fx.TemplateComponent(component_id="c3", food_ref="usda_fdc:999001",
                                                    reference_amount=150, unit="g", scalable=True))})
    reg = fx.registry((*fx.TEMPLATES, t))
    milk = AllergyField(status="provided", allergens=("milk",), source="test")
    plan = _plan(reg=reg, cat=cat, bundle_kwargs={"allergies": milk})
    a = assess_replacement(_inputs(plan, reg=reg, cat=cat, bundle_kwargs={"allergies": milk}), day_index=1,
                           slot_id="breakfast", template_id="MT-T-BRK-UNK").assessment
    assert a.status == "unsuitable"
    assert any(r.code == "allergen_information_unknown" and r.food_ref == "usda_fdc:999001" for r in a.reasons)


def test_a_newly_recorded_allergy_affecting_another_meal_requires_a_new_plan():       # A4
    plan = _plan()
    egg_days = [d.day_index for d in plan.days for s in d.slots
                if any(i.food_ref == fx.ref("EGG") for i in s.meal.items)]
    assert egg_days, "fixture plan uses eggs somewhere"
    egg = AllergyField(status="provided", allergens=("eggs",), source="test")
    inp = _inputs(plan, bundle_kwargs={"allergies": egg})
    # a replacement that itself contains no egg, on a day with or without eggs elsewhere in the plan
    out = assess_replacement(inp, day_index=1, slot_id="snack_1", template_id=_other_template(
        plan, 1, "snack_1", ["MT-T-SNK-APPLE", "MT-T-SNK-NUTS"]))
    assert out.assessment.status == "unsuitable" and out.plan is None
    assert "plan_needs_new_generation" in _codes(out)


def test_a_dietary_restriction_is_checked_on_every_ingredient():
    plan = _plan(bundle_kwargs={"restrictions": ("vegetarian",)}, reg=fx.registry(
        [t for t in fx.TEMPLATES if not any(c.food_ref in (fx.ref("CHICKEN"), fx.ref("FISH")) for c in t.components)]
        + [fx._t("MT-T-LUN-LEN2", ["lunch"], [("LENTILS", 180), ("RICE_BROWN", 100), ("SALAD", 100)])]))
    reg = fx.registry()
    a = assess_replacement(_inputs(plan, reg=reg, bundle_kwargs={"restrictions": ("vegetarian",)}), day_index=1,
                           slot_id="lunch", template_id="MT-T-LUN-CHK").assessment
    assert a.status == "unsuitable" and any(r.code == "restriction_not_confirmed" for r in a.reasons)


# ---------------------------------------------------------------------------------------------------- catalogue
def test_a_meal_outside_the_approved_catalogue_cannot_be_added():                     # S7
    plan = _plan()
    a = assess_replacement(_inputs(plan), day_index=1, slot_id="breakfast", template_id="MT-T-DOES-NOT-EXIST")
    assert a.assessment.status == "unsuitable" and _codes(a) == ["meal_not_in_catalogue"] and a.plan is None


def test_a_targeted_nutrient_missing_for_an_ingredient_refuses_the_meal():           # S8 / N2
    t = _tmpl("MT-T-BRK-MYS", ["breakfast"], [("MYSTERY", 100), ("BREAD_WG", 60)])
    reg = fx.registry((*fx.TEMPLATES, t))
    plan = _plan(reg=reg)
    a = assess_replacement(_inputs(plan, reg=reg), day_index=1, slot_id="breakfast",
                           template_id="MT-T-BRK-MYS").assessment
    assert a.status == "unsuitable"
    assert any(r.code == "nutrient_value_missing" and r.nutrient == "energy_kcal" for r in a.reasons)
    # the missing value stays missing (unknown upper bound), it is never zero
    item = next(i for i in a.items if i.food_ref == fx.ref("MYSTERY"))
    assert item.nutrients["energy_kcal"].upper is None and not item.nutrients["energy_kcal"].exact


def test_missing_fibre_without_a_fibre_target_does_not_refuse_a_meal():               # test 11 / D6
    nofib = fx.food("NOFIB", (120, 20, 5, 2, 0))
    nofib = nofib.model_copy(update={"nutrients": {**nofib.nutrients, "fiber_g": FoodNutrient(state="not_reported")}})
    cat = fx.catalogue((nofib,))
    t = _tmpl("MT-T-BRK-NOFIB", ["breakfast"], [("NOFIB", 150), ("APPLE", 100)])
    reg = fx.registry((*fx.TEMPLATES, t))
    plan = _plan(reg=reg, cat=cat, ts=NO_FIBRE_TS)
    assert "fiber_g" not in plan.targets_used.targeted_nutrients              # no approved fibre target (D6)
    out = assess_replacement(_inputs(plan, reg=reg, cat=cat), day_index=1, slot_id="breakfast",
                             template_id="MT-T-BRK-NOFIB")
    a = out.assessment
    assert a.status == "suitable", a.reasons
    assert a.meal_totals["fiber_g"].upper is None                              # shown as not available, never 0
    assert {c.nutrient: c.result for c in a.meal_check}["fiber_g"] == "not_targeted"
    assert "fiber_not_available_not_targeted" in a.notes
    assert out.plan is not None and out.plan.validation.passed


def test_when_a_fibre_target_is_approved_it_is_checked_like_any_target():
    plan = _plan()
    assert "fiber_g" in plan.targets_used.per_slot["dinner"]                    # fixture dinner has a fibre minimum
    low = _tmpl("MT-T-DIN-LOWFIB", ["dinner"], [("CHICKEN", 150), ("RICE_WHITE", 150)])
    reg = fx.registry((*fx.TEMPLATES, low))
    plan = _plan(reg=reg)
    a = assess_replacement(_inputs(plan, reg=reg), day_index=1, slot_id="dinner",
                           template_id="MT-T-DIN-LOWFIB").assessment
    assert a.status == "unsuitable"
    assert any(r.nutrient == "fiber_g" and r.code == "meal_target_not_reached" for r in a.reasons)


# ---------------------------------------------------------------------------------------------------- variety / plan
def test_variety_limits_are_rechecked_for_the_changed_day():                          # R6
    pol = fx.policy(variety=VarietyRules(window_days=7, max_uses_in_window=7))
    plan = _plan(pol=pol)
    used = _slot(plan, 2, "breakfast").meal.template.template_id
    strict = fx.policy(variety=VarietyRules(window_days=7, max_uses_in_window=1))
    count = sum(1 for d in plan.days for s in d.slots if s.meal.template and s.meal.template.template_id == used)
    assert count >= 1
    other_day = next(d.day_index for d in plan.days
                     if _slot(plan, d.day_index, "breakfast").meal.template.template_id != used)
    a = assess_replacement(_inputs(plan, pol=strict), day_index=other_day, slot_id="breakfast",
                           template_id=used).assessment
    assert a.status == "unsuitable" and "variety_limit_reached" in [r.code for r in a.reasons]


def test_the_current_meal_is_not_offered_as_its_own_replacement():
    plan = _plan()
    cur = _slot(plan, 1, "breakfast").meal.template.template_id
    assert "already_in_this_slot" in _codes(assess_replacement(_inputs(plan), day_index=1, slot_id="breakfast",
                                                               template_id=cur))
    assert cur not in replacement_candidates(_inputs(plan), day_index=1, slot_id="breakfast")


def test_alternatives_have_all_passed_every_check_and_respect_exclusions():           # S4 / H5
    plan = _plan()
    inp = _inputs(plan)
    alts = replacement_alternatives(inp, day_index=4, slot_id="lunch", limit=3)
    assert alts and all(o.assessment.status == "suitable" and o.plan.validation.passed for o in alts)
    for o in alts:
        assert _changed_meals(plan, o.plan) == [(4, "lunch")]
        assert o.assessment.requested_kind == "suggested_alternative"
        rep = validate_plan(o.plan.draft(), request=inp.request, snapshot=inp.snapshot, catalogue=inp.catalogue,
                            registry=inp.registry, policy=inp.policy, validated_at=fx.NOW, previous_plan=plan)
        assert rep.passed
    first = alts[0].assessment.template.template_id
    again = replacement_alternatives(inp, day_index=4, slot_id="lunch", exclude=(first,), limit=3)
    assert first not in [o.assessment.template.template_id for o in again]
    assert [o.assessment.template.template_id for o in alts] == \
        [o.assessment.template.template_id for o in replacement_alternatives(inp, day_index=4, slot_id="lunch")]
    everything = tuple(replacement_candidates(inp, day_index=4, slot_id="lunch"))
    assert replacement_alternatives(inp, day_index=4, slot_id="lunch", exclude=everything) == []


def test_validator_rejects_a_plan_where_more_than_one_meal_changed():                  # R1 / V23
    plan = _plan()
    inp = _inputs(plan)
    out = assess_replacement(inp, day_index=2, slot_id="breakfast",
                             template_id=_other_template(plan, 2, "breakfast", BREAKFASTS))
    p = out.plan.draft()
    # tamper: also swap the lunch of day 5 for the lunch of day 6
    days = list(p.days)
    d5, d6 = days[4], days[5]
    lunch6 = next(s for s in d6.slots if s.slot_id == "lunch").meal
    if lunch6 == next(s for s in d5.slots if s.slot_id == "lunch").meal.model_copy(update={"meal_id": lunch6.meal_id}):
        pytest.skip("both lunches are identical")
    new_slots = tuple(s.model_copy(update={"meal": lunch6.model_copy(update={"meal_id": "d5-lunch"})})
                      if s.slot_id == "lunch" else s for s in d5.slots)
    days[4] = d5.model_copy(update={"slots": new_slots})
    tampered = p.model_copy(update={"days": tuple(days)})
    rep = validate_plan(tampered, request=inp.request, snapshot=inp.snapshot, catalogue=inp.catalogue,
                        registry=inp.registry, policy=inp.policy, validated_at=fx.NOW, previous_plan=plan)
    assert not rep.passed and "V23_replacement" in [c.check_id for c in rep.failed]


def test_validator_rejects_a_replacement_record_that_misdescribes_the_old_meal():
    plan = _plan()
    inp = _inputs(plan)
    out = assess_replacement(inp, day_index=2, slot_id="breakfast",
                             template_id=_other_template(plan, 2, "breakfast", BREAKFASTS))
    p = out.plan.draft()
    days = list(p.days)
    slot = _slot(out.plan, 2, "breakfast")
    rec = slot.meal.replacement
    wrong = rec.model_copy(update={"previous_meal": rec.previous_meal.model_copy(
        update={"items": rec.previous_meal.items[:1]})})
    days[1] = days[1].model_copy(update={"slots": tuple(
        s.model_copy(update={"meal": s.meal.model_copy(update={"replacement": wrong})}) if s.slot_id == "breakfast"
        else s for s in days[1].slots)})
    rep = validate_plan(p.model_copy(update={"days": tuple(days)}), request=inp.request, snapshot=inp.snapshot,
                        catalogue=inp.catalogue, registry=inp.registry, policy=inp.policy, validated_at=fx.NOW,
                        previous_plan=plan)
    assert not rep.passed and "V23_replacement" in [c.check_id for c in rep.failed]


def test_assessing_never_changes_the_previous_plan():
    plan = _plan()
    before = plan.model_dump_json()
    assess_replacement(_inputs(plan), day_index=1, slot_id="breakfast",
                       template_id=_other_template(plan, 1, "breakfast", BREAKFASTS))
    assert plan.model_dump_json() == before


def test_patient_data_that_cannot_support_a_plan_stop_the_assessment():
    plan = _plan()
    unknown = AllergyField(status="unknown")
    a = assess_replacement(_inputs(plan, bundle_kwargs={"allergies": unknown}), day_index=1, slot_id="breakfast",
                           template_id="MT-T-BRK-EGG").assessment
    assert a.status == "cannot_assess" and any(r.code.startswith("patient_allergy") for r in a.reasons)


# ---------------------------------------------------------------------------------------------------- categories
CAT_SLOTS = SlotConfiguration(configuration_id="test-slots-cat", version="1.0.0", slots=(
    SlotSpec(slot_id="breakfast", meal_type="breakfast", order=1, category="breakfast"),
    SlotSpec(slot_id="snack_1", meal_type="snack", order=2, category="morning_snack"),
    SlotSpec(slot_id="lunch", meal_type="lunch", order=3, category="lunch"),
    SlotSpec(slot_id="dinner", meal_type="dinner", order=5, category="dinner")))


def _cat_registry():
    cats = {"breakfast": ("breakfast",), "lunch": ("lunch",), "dinner": ("dinner",),
            "snack": ("morning_snack", "afternoon_snack")}
    return TemplateRegistry(registry_id="test-cat-templates", version="1.0.0", data_use="synthetic_test",
                            templates=tuple(t.model_copy(update={"categories": tuple(
                                CategoryAssignment(category=c, reason=f"SYNTHETIC test category {c}",
                                                   status="synthetic_test") for c in cats[t.meal_types[0]])})
                                            for t in fx.TEMPLATES))


def _rules(decision="permitted", *, data_use="synthetic_test", pair=("breakfast", "lunch"), version="1.0.0"):
    status = "synthetic_test" if data_use == "synthetic_test" else "approved"
    return CategoryRuleSet(rule_set_id="test-category-rules", version=version, data_use=data_use,
                           approval=PolicyApproval(status=status, approved_by="test-approver" if status ==
                                                   "synthetic_test" else "gmp-doctor", approved_at=fx.NOW,
                                                   reference="SYNTHETIC test rule set - not a clinical rule"),
                           rules=(CrossCategoryRule(rule_id="CCR-T-BRK-LUNCH", slot_category=pair[0],
                                                    meal_category=pair[1], decision=decision,
                                                    reason="SYNTHETIC test rule - not a clinical rule"),))


def test_cross_category_replacement_permitted_by_an_approved_rule():                 # test 1
    reg = _cat_registry()
    plan = _plan(reg=reg, slots=CAT_SLOTS)
    rules = _rules("permitted")
    inp = _inputs(plan, reg=reg, rules=rules)
    out = assess_replacement(inp, day_index=1, slot_id="breakfast", template_id="MT-T-LUN-CHK")
    a = out.assessment
    assert a.status == "suitable", a.reasons
    assert a.category == "permitted" and a.category_rule_id == "CCR-T-BRK-LUNCH"
    rec = _slot(out.plan, 1, "breakfast").meal.replacement
    assert rec.category_basis == "cross_category_rule" and rec.category_rule_id == "CCR-T-BRK-LUNCH"
    assert rec.category_rule_set == "test-category-rules@1.0.0"
    # the independent validator accepts it ONLY with the approved rule set
    kw = dict(request=inp.request, snapshot=inp.snapshot, catalogue=inp.catalogue, registry=reg, policy=inp.policy,
              validated_at=fx.NOW, previous_plan=plan)
    assert verify_meal_plan(out.plan, category_rules=rules, **kw).passed
    no_rules = verify_meal_plan(out.plan, **kw)
    assert not no_rules.passed and "V14_templates" in [c.check_id for c in no_rules.failed]
    prohibited = verify_meal_plan(out.plan, category_rules=_rules("prohibited"), **kw)
    assert "V14_templates" in [c.check_id for c in prohibited.failed]


def test_cross_category_replacement_rejected_by_a_prohibiting_rule():               # test 2
    reg = _cat_registry()
    plan = _plan(reg=reg, slots=CAT_SLOTS)
    out = assess_replacement(_inputs(plan, reg=reg, rules=_rules("prohibited")), day_index=1, slot_id="breakfast",
                             template_id="MT-T-LUN-CHK")
    assert out.assessment.status == "unsuitable" and out.assessment.category == "prohibited"
    assert "category_prohibited" in _codes(out) and out.plan is None
    # the meal is still fully assessed and its nutrition shown
    assert out.assessment.items and out.assessment.meal_totals is not None


@pytest.mark.parametrize("rules", [None, "other_pair", "production_unregistered"])
def test_a_missing_or_unapproved_category_rule_is_a_safe_refusal(rules):            # test 3
    reg = _cat_registry()
    plan = _plan(reg=reg, slots=CAT_SLOTS)
    rs = {None: None, "other_pair": _rules("permitted", pair=("dinner", "lunch")),
          "production_unregistered": _rules("permitted", data_use="production")}[rules]
    assert not PRODUCTION_CATEGORY_RULE_SETS                                    # nothing approved in production
    out = assess_replacement(_inputs(plan, reg=reg, rules=rs), day_index=1, slot_id="breakfast",
                             template_id="MT-T-LUN-CHK")
    assert out.assessment.status == "unsuitable" and out.plan is None
    assert out.assessment.category in ("rule_missing", "not_approved")
    assert {"category_rule_missing", "category_rules_not_approved"} & set(_codes(out))


def test_category_rule_evaluation_fails_safe():
    rs = _rules("permitted")
    assert evaluate(rs, None, ("lunch",), data_use="synthetic_test").result == "rule_missing"
    assert evaluate(rs, "breakfast", (), data_use="synthetic_test").result == "rule_missing"
    assert evaluate(rs, "breakfast", ("dinner",), data_use="synthetic_test").result == "rule_missing"
    assert evaluate(rs, "breakfast", ("lunch",), data_use="production").result == "not_approved"
    both = CategoryRuleSet(rule_set_id="r", version="1.0.0", data_use="synthetic_test", approval=rs.approval,
                           rules=(*rs.rules, CrossCategoryRule(rule_id="CCR-T-BRK-DIN", slot_category="breakfast",
                                                               meal_category="dinner", decision="prohibited",
                                                               reason="SYNTHETIC test rule - not a clinical rule")))
    assert evaluate(both, "breakfast", ("lunch", "dinner"), data_use="synthetic_test").result == "prohibited"


def test_suggestions_include_cross_category_meals_only_when_a_rule_permits_them():
    reg = _cat_registry()
    plan = _plan(reg=reg, slots=CAT_SLOTS)
    plain = replacement_candidates(_inputs(plan, reg=reg), day_index=1, slot_id="breakfast")
    assert all(reg.template(t).meal_types == ("breakfast",) for t in plain)
    ruled = replacement_candidates(_inputs(plan, reg=reg, rules=_rules("permitted")), day_index=1,
                                   slot_id="breakfast")
    assert set(ruled) - set(plain) == {t.template_id for t in reg.templates if t.meal_types == ("lunch",)}
    assert ruled[:len(plain)] == plain                                          # own category first


# ---------------------------------------------------------------------------------------------------- binding
def _binding(plan, **kw):
    tid = kw.pop("tid", None) or _other_template(plan, 2, "breakfast", BREAKFASTS)
    return assess_replacement(_inputs(plan, **kw), day_index=2, slot_id="breakfast", template_id=tid
                              ).assessment.binding_sha256


def test_the_binding_is_stable_for_the_same_inputs_and_changes_with_every_relevant_input():   # tests 5 / 7
    plan = _plan()
    base = _binding(plan)
    assert _binding(plan, rid="test-rep-0002") == base                         # request / snapshot ids do not matter
    later = fx.bundle(target_set=plan.targets_used, generated_at=fx.NOW.replace(hour=11),
                      readings=(fx.reading("r1", "normal"),))
    assert _binding(plan, bundle=later) == base                                # delivery time / glucose monitoring
    nut = AllergyField(status="provided", allergens=("sesame",), source="test")
    assert _binding(plan, bundle_kwargs={"allergies": nut}) != base            # allergies
    assert _binding(plan, bundle_kwargs={"restrictions": ("vegetarian",)}) != base   # dietary restrictions
    assert _binding(plan, bundle_kwargs={"conditions": ("hypertension",)}) != base   # patient information
    ts2 = plan.targets_used.model_copy(update={"version": "1.0.1"})
    assert _binding(plan, ts=ts2) != base                                      # nutritional targets
    cat2 = fx.catalogue().model_copy(update={"version": "1.0.1"})
    assert _binding(plan, cat=cat2) != base                                    # catalogue version
    reg2 = fx.registry().model_copy(update={"version": "1.0.1"})
    assert _binding(plan, reg=reg2) != base                                    # template registry version
    pol2 = POL.model_copy(update={"version": "1.0.1"})
    assert _binding(plan, pol=pol2) != base                                    # clinical rules (policy) version
    assert _binding(plan, rules=_rules("permitted")) != base                   # category rules version
    assert _binding(plan, rules=_rules("permitted")) != _binding(plan, rules=_rules("permitted", version="1.0.1"))


def test_the_binding_changes_after_a_plan_revision():                                 # test 6
    plan = _plan()
    out = assess_replacement(_inputs(plan), day_index=2, slot_id="breakfast",
                             template_id=_other_template(plan, 2, "breakfast", BREAKFASTS))
    revised = out.plan
    tid = _other_template(revised, 3, "lunch", ["MT-T-LUN-CHK", "MT-T-LUN-FISH", "MT-T-LUN-LEN"])
    b_old = assess_replacement(_inputs(plan), day_index=3, slot_id="lunch", template_id=tid).assessment
    b_new = assess_replacement(_inputs(revised, rid="test-rep-0003"), day_index=3, slot_id="lunch", template_id=tid)
    assert b_old.binding_sha256 != b_new.assessment.binding_sha256
    # a second replacement on the revised plan is again exactly one change relative to ITS previous plan
    assert b_new.assessment.status == "suitable"
    assert _changed_meals(revised, b_new.plan) == [(3, "lunch")]
    assert _slot(b_new.plan, 2, "breakfast").meal == _slot(revised, 2, "breakfast").meal   # earlier record kept


def test_relevant_patient_data_hash_ignores_delivery_time_only():
    b1 = fx.bundle()
    b2 = fx.bundle(generated_at=fx.NOW.replace(minute=30))
    s1 = make_snapshot(b1, request_id="test-req-a001", created_at=fx.NOW)
    s2 = make_snapshot(b2, request_id="test-req-a002", created_at=fx.NOW)
    assert s1.bundle_sha256 != s2.bundle_sha256
    assert relevant_patient_data_sha256(s1) == relevant_patient_data_sha256(s2)


# ---------------------------------------------------------------------------------------------------- D7 provenance
@pytest.fixture(scope="module")
def usda():
    return load_usda_foundation_source()


def test_usda_provenance_is_copied_to_snapshots_checked_and_never_relabelled(usda):   # test 12
    refs = ["usda_fdc:748967", "usda_fdc:2758994"]
    src = {r: usda[r] for r in refs}
    reviews = [approve(complete_review(src[r], allergens={**ALL_CLEAR, "eggs": "contains"} if r.endswith("748967")
                                       else {**ALL_CLEAR, "cereals_containing_gluten": "contains"},
                                       flags=tuple(f for f in src[r].quality_flags if f.startswith("medium"))), src[r])
               for r in refs]
    res = publish(src, reviews, [], catalogue_id="test-usda", registry_id="test-usda-registry", version="1.0.0",
                  data_use="synthetic_test")
    for r in refs:
        food = res.catalogue.foods[r]
        expected = {k: (s.nutrient_number, s.basis, s.derivation_code)
                    for k, s in src[r].engine_sources.items() if s.nutrient_number is not None}
        assert {k: (v.source_nutrient, v.basis, v.derivation_code) for k, v in food.nutrient_sources.items()} == \
            expected
        assert all(food.nutrients[k].state == "reported" for k in food.nutrient_sources)
    assert check_published(res.catalogue, res.registry, src, reviews, []) == []
    # a relabelled basis is caught by the independent checker
    f = res.catalogue.foods[refs[0]]
    key = next(iter(f.nutrient_sources))
    other = "estimated" if f.nutrient_sources[key].basis != "estimated" else "measured"
    bad = f.model_copy(update={"nutrient_sources": {**f.nutrient_sources, key: f.nutrient_sources[key].model_copy(
        update={"basis": other})}})
    cat = res.catalogue.model_copy(update={"foods": {**res.catalogue.foods, refs[0]: bad}})
    assert any(p.startswith(f"C3 {refs[0]} {key}: published source attribution") for p in
               check_published(cat, res.registry, src, reviews, []))


def test_measured_calculated_and_estimated_values_keep_their_class_through_assessment_and_plan():  # test 12
    srcs = {"energy_kcal": NutrientSource(source_nutrient="208", basis="calculated", derivation_code="NC"),
            "carbohydrate_g": NutrientSource(source_nutrient="205", basis="estimated", derivation_code="BFZN"),
            "protein_g": NutrientSource(source_nutrient="203", basis="measured", derivation_code="A")}
    prov = fx.food("PROV", (150, 25, 6, 3, 2)).model_copy(update={"nutrient_sources": srcs})
    cat = fx.catalogue((prov,))
    t = _tmpl("MT-T-BRK-PROV", ["breakfast"], [("PROV", 150), ("APPLE", 100)])
    reg = fx.registry((*fx.TEMPLATES, t))
    plan = _plan(reg=reg, cat=cat)
    out = assess_replacement(_inputs(plan, reg=reg, cat=cat), day_index=1, slot_id="breakfast",
                             template_id="MT-T-BRK-PROV")
    a = out.assessment
    assert a.status == "suitable", a.reasons
    item = next(i for i in a.items if i.food_ref == fx.ref("PROV"))
    assert item.sources == srcs                                                 # not recalculated or relabelled
    assert "contains_estimated_values" in a.notes                               # estimated is marked, not approved
    apple = next(i for i in a.items if i.food_ref == fx.ref("APPLE"))
    assert apple.sources == {} and "some_values_not_classified" in a.notes      # absent is never read as measured
    assert out.plan.foods[fx.ref("PROV")].nutrient_sources == srcs              # preserved in the saved record
    assert MealPlan.model_validate_json(out.plan.model_dump_json()).foods[fx.ref("PROV")].nutrient_sources == srcs


def test_snapshots_without_provenance_keep_their_previous_content_hash():
    f = fx.food("EGG", (155, 1, 13, 11, 0), ("eggs",))
    assert "nutrient_sources" not in f.model_dump()
    with pytest.raises(ValueError):
        f.model_copy(update={}).model_validate({**f.model_dump(), "nutrient_sources": {
            "energy_kcal": {"source_nutrient": "208", "basis": "measured"}},
            "nutrients": {**f.model_dump()["nutrients"], "energy_kcal": {"state": "not_reported"}}})


def test_replacement_texts_pass_the_text_screen():
    big = _tmpl("MT-T-BRK-BIG", ["breakfast"], [("NUTS", 150), ("DATES", 100)])
    reg = fx.registry((*fx.TEMPLATES, big))
    nut = AllergyField(status="provided", allergens=("tree_nuts",), source="test")
    plan = _plan(reg=reg, bundle_kwargs={"allergies": nut})
    a = assess_replacement(_inputs(plan, reg=reg, bundle_kwargs={"allergies": nut}), day_index=1,
                           slot_id="breakfast", template_id="MT-T-BRK-BIG").assessment
    assert a.reasons and all(not engine_text_problem(r.detail) for r in a.reasons)
    assert date.fromisoformat(a.date) == plan.days[0].date
