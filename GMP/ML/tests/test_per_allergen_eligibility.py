"""Per-allergen evaluation: a food is judged for THE PATIENT'S allergens only, group by group.

present / may_contain -> excluded; unknown -> excluded (missing information is never allergen-free); absent -> may be
used. The legacy food-level flag ("unreviewed" excludes the food for every allergic patient) is unchanged for foods
that carry no per-allergen data. SYNTHETIC test data only (real-namespace fixture records, made-up values)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

import meal_plan_fixtures as fx
from dms_ml.meal_plan.contracts import (ALLERGEN_CODES, AllergyField, FoodSnapshot, MealPlan, allergen_verdict)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.restrictions import FoodFilter
from dms_ml.meal_plan import policy as polmod


def per_allergen(name, record_id, values, statuses):
    """A real-namespace fixture food with per-allergen data; every group not listed is 'unknown'."""
    base = fx.food(name, values).model_dump()
    status = {g: "unknown" for g in ALLERGEN_CODES}
    status.update(statuses)
    contains = tuple(sorted(g for g, s in status.items() if s in ("present", "may_contain")))
    base.update(source="usda_fdc", source_record_id=record_id, food_ref=f"usda_fdc:{record_id}",
                food_kind="generic_food", allergen_data="per_allergen", allergen_status=status,
                contains_allergens=contains)
    return FoodSnapshot(**base)


PEANUT = AllergyField(status="provided", allergens=("peanuts",))
UNKNOWN_PEANUT = {"NUTS", "DATES"}


@pytest.mark.parametrize("state, verdict", [("present", "contains_patient_allergen"),
                                            ("may_contain", "contains_patient_allergen"),
                                            ("unknown", "allergen_unknown_for_patient"),
                                            ("absent", None)])
def test_each_state_of_the_patients_allergen(state, verdict):
    f = per_allergen("BANANA", "1001", (90, 23, 1, 0.3, 2.6), {"peanuts": state})
    assert allergen_verdict(f, ("peanuts",)) == verdict


def test_only_the_patients_own_allergens_matter():
    # peanut absent, everything else unknown: fine for a peanut-allergic patient, excluded for a milk-allergic one
    f = per_allergen("BANANA", "1001", (90, 23, 1, 0.3, 2.6), {"peanuts": "absent"})
    assert allergen_verdict(f, ("peanuts",)) is None
    assert allergen_verdict(f, ("milk",)) == "allergen_unknown_for_patient"
    assert allergen_verdict(f, ("peanuts", "milk")) == "allergen_unknown_for_patient"
    assert allergen_verdict(f, ()) is None                      # no allergy: allergen data is not a blocker


def test_per_allergen_data_must_be_complete_and_consistent():
    f = per_allergen("BREAD", "1002", (250, 45, 9, 3, 7), {"cereals_containing_gluten": "present"})
    assert f.contains_allergens == ("cereals_containing_gluten",)
    data = f.model_dump()
    bad = dict(data, allergen_status={k: v for k, v in data["allergen_status"].items() if k != "milk"})
    with pytest.raises(ValidationError):                        # a missing group is not 'absent'
        FoodSnapshot(**bad)
    with pytest.raises(ValidationError):                        # the listed allergens must match the statuses
        FoodSnapshot(**dict(data, contains_allergens=()))
    with pytest.raises(ValidationError):                        # the status needs the per-allergen marker
        FoodSnapshot(**dict(data, allergen_data="reviewed"))


def test_legacy_food_level_data_keeps_its_behaviour():
    data = fx.food("NEWFOOD", (100, 10, 1, 1, 1)).model_dump()
    data.update(source="usda_fdc", source_record_id="999", food_ref="usda_fdc:999", food_kind="generic_food",
                allergen_data="unreviewed")
    old = FoodSnapshot(**data)
    assert old.allergen_status is None and "allergen_status" not in old.model_dump()   # hashes of old data unchanged
    assert allergen_verdict(old, ("peanuts",)) == "allergen_data_unreviewed"


def test_the_filter_uses_the_per_allergen_rule():
    ok = per_allergen("BANANA", "1001", (90, 23, 1, 0.3, 2.6), {"peanuts": "absent"})
    unk = per_allergen("COOKIE", "1003", (480, 60, 6, 22, 2), {})
    cat = fx.catalogue(extra=[ok, unk])
    f = FoodFilter(catalogue=cat, bundle=fx.bundle(allergies=PEANUT), policy=fx.policy(), targeted=("energy_kcal",),
                   data_use="synthetic_test")
    assert f.reason("usda_fdc:1001") is None
    assert f.reason("usda_fdc:1003") == "allergen_unknown_for_patient"


def test_a_generated_plan_for_a_peanut_allergic_patient_uses_only_foods_with_peanut_absent():
    # every catalogue food gets per-allergen data: peanut "absent", except two foods where it is "unknown"
    cat = fx.catalogue()
    foods, ref_map, name_of = {}, {}, {}
    for i, (ref, f) in enumerate(sorted(cat.foods.items())):
        if f.source != "synthetic_test":
            foods[ref] = f
            continue
        rec = f"9{i:03d}"
        statuses = {g: "present" for g in f.contains_allergens}
        statuses["peanuts"] = "unknown" if f.source_record_id in UNKNOWN_PEANUT else "absent"
        name_of[f"usda_fdc:{rec}"] = f.source_record_id
        pa = per_allergen(f.source_record_id, rec, tuple(f.nutrients[k].value or 0 for k in fx.KEYS), statuses)
        if f.nutrients["energy_kcal"].state != "reported":
            continue
        foods[pa.food_ref] = pa.model_copy(update={"usable": f.usable, "unusable_reasons": f.unusable_reasons,
                                                   "basis_status": f.basis_status})
        ref_map[ref] = pa.food_ref
    # templates refer to the synthetic refs: map them to the new records
    reg = fx.registry()
    templates = tuple(t.model_copy(update={"components": tuple(c.model_copy(update={"food_ref": ref_map.get(c.food_ref,
                                                                                                         c.food_ref)})
                                                                  for c in t.components)}) for t in reg.templates)
    reg = reg.model_copy(update={"templates": templates, "substitutions": ()})
    cat = cat.model_copy(update={"foods": foods})
    loose = fx.policy(variety=polmod.VarietyRules(window_days=7, max_uses_in_window=7))
    inp = fx.inputs(7, bundle_kwargs={"allergies": PEANUT}, cat=cat, reg=reg, pol=loose)
    plan = generate_meal_plan(**inp, now=fx.NOW)
    assert isinstance(plan, MealPlan), getattr(plan, "reasons", None)
    assert plan.validation.passed
    used = {it.food_ref for d in plan.days for s in d.slots for it in s.meal.items}
    assert used and all(foods[r].allergen_status["peanuts"] == "absent" for r in used)
    unknown_refs = {r for r in foods if name_of.get(r) in UNKNOWN_PEANUT}
    assert unknown_refs and not used & unknown_refs               # never a food whose peanut status is unknown
    codes = {e.reason_code for e in plan.exclusions_summary}
    assert any("allergen_unknown_for_patient" in c for c in codes)
