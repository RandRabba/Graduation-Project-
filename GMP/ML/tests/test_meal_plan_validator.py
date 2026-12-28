"""Independent validator: every manipulation of a valid plan is rejected - either by the contract (content hash /
structure) or, when the manipulator also recomputes the hash, by re-running the validator. SYNTHETIC fixtures."""
from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

import meal_plan_fixtures as fx
from dms_ml.meal_plan.contracts import AllergyField, MealPlan, MealPlanDraft, sha256_of
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.validator import CHECK_IDS, validate_plan, verify_meal_plan

INPUTS = None


@pytest.fixture(scope="module")
def base():
    meal = fx.cmeal("rec-lunch-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)])
    good = fx.cmeal("rec-breakfast-1", "breakfast", [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)])
    inputs = fx.inputs(14, bundle_kwargs={"meals": (meal, good)})
    plan = generate_meal_plan(**inputs, now=fx.NOW)
    assert isinstance(plan, MealPlan)
    return plan, inputs


def ctx(inputs, **over):
    d = {k: inputs[k] for k in ("request", "snapshot", "catalogue", "registry", "policy")}
    d.update(over)
    return d


def rejected(plan: MealPlan, inputs, mutate, *, expect=None, **over):
    """Apply ``mutate`` to the plan's JSON. Rejected if (a) the stored plan no longer constructs (hash binding), and
    (b) a manipulator who re-binds the hash still fails the independent validator."""
    data = copy.deepcopy(plan.model_dump(mode="json"))
    mutate(data)
    with pytest.raises(ValidationError):
        MealPlan.model_validate(data)                          # (a) stale report
    data.pop("validation")
    try:
        draft = MealPlanDraft.model_validate(data)
    except ValidationError:
        return "contract"                                      # structure itself refused
    report = validate_plan(draft, validated_at=fx.NOW, **ctx(inputs, **over))
    assert not report.passed, "the validator accepted a manipulated plan"
    failed = {c.check_id for c in report.failed}
    if expect:
        assert expect in failed, failed
    return failed


def first_new_meal(data):
    for d in data["days"]:
        for s in d["slots"]:
            if s["meal"]["origin"] == "new":
                return s["meal"]
    raise AssertionError


def test_the_unchanged_plan_passes_every_check(base):
    plan, inputs = base
    report = verify_meal_plan(plan, validated_at=fx.NOW, **ctx(inputs))
    assert report.passed and [c.check_id for c in report.checks] == list(CHECK_IDS)


def test_quantity_changed_without_nutrients(base):
    plan, inputs = base
    rejected(plan, inputs, lambda d: first_new_meal(d)["items"][0].__setitem__("amount", 999.0),
             expect="V07_item_nutrients")


def test_meal_total_changed(base):
    plan, inputs = base

    def m(d):
        first_new_meal(d)["totals"]["energy_kcal"].update(lower=1.0, upper=1.0)
    rejected(plan, inputs, m, expect="V08_meal_totals")


def test_daily_total_changed(base):
    plan, inputs = base

    def m(d):
        d["days"][3]["totals"]["carbohydrate_g"].update(lower=150.0, upper=150.0)
    rejected(plan, inputs, m, expect="V09_day_totals")


def test_day_removed(base):
    plan, inputs = base
    assert rejected(plan, inputs, lambda d: d["days"].pop()) == "contract"


def test_day_removed_with_duration_rewritten(base):
    plan, inputs = base

    def m(d):
        d["days"] = d["days"][:7]
        d["duration_days"] = 7
        d["end_date"] = d["days"][-1]["date"]
    rejected(plan, inputs, m, expect="V01_duration")


def test_slot_duplicated(base):
    plan, inputs = base
    assert rejected(plan, inputs, lambda d: d["days"][0]["slots"].append(d["days"][0]["slots"][0])) == "contract"


def test_invalid_food_reference(base):
    plan, inputs = base

    def m(d):
        first_new_meal(d)["items"][0]["food_ref"] = "ING001"
    assert rejected(plan, inputs, m) == "contract"


def test_food_not_in_catalogue(base):
    plan, inputs = base

    def m(d):
        meal = first_new_meal(d)
        old = meal["items"][0]["food_ref"]
        meal["items"][0]["food_ref"] = "synthetic_test:GHOST"
        d["foods"]["synthetic_test:GHOST"] = {**d["foods"][old], "food_ref": "synthetic_test:GHOST",
                                              "source_record_id": "GHOST"}
    rejected(plan, inputs, m, expect="V04_food_refs")


def test_unapproved_template(base):
    plan, inputs = base
    first_new_meal(plan.model_dump(mode="json"))

    def m(d):
        first_new_meal(d)["template"]["template_id"] = "MT-T-NOT-APPROVED"
    rejected(plan, inputs, m, expect="V14_templates")


def test_template_version_changed(base):
    plan, inputs = base
    rejected(plan, inputs, lambda d: first_new_meal(d)["template"].__setitem__("version", "9.9.9"),
             expect="V14_templates")


def test_missing_nutrient_replaced_by_zero_in_the_foods_table(base):
    plan, inputs = base

    def m(d):
        ref = sorted(d["foods"])[0]
        d["foods"][ref]["nutrients"]["fiber_g"] = {"state": "reported", "value": 0.0, "limit": None}
    rejected(plan, inputs, m, expect="V05_food_provenance")


def test_unknown_nutrient_presented_as_exact_zero(base):
    plan, inputs = base
    from dms_ml.meal_plan.contracts import FoodNutrient
    cat = inputs["catalogue"]
    ref = fx.ref("SALAD")
    patched = cat.foods[ref].model_copy(update={"nutrients": {**cat.foods[ref].nutrients,
                                                              "protein_g": FoodNutrient(state="not_reported")}})
    cat2 = cat.model_copy(update={"foods": {**cat.foods, ref: patched}})
    report = verify_meal_plan(plan, validated_at=fx.NOW, **ctx(inputs, catalogue=cat2))
    failed = {c.check_id for c in report.failed}
    assert {"V05_food_provenance", "V07_item_nutrients", "V17_catalogue"} <= failed


def test_allergy_conflict_introduced(base):
    plan, inputs = base
    allergic = fx.bundle(meals=inputs["snapshot"].bundle.confirmed_meals.items,
                         allergies=AllergyField(status="provided", allergens=("eggs",)))
    from dms_ml.meal_plan.contracts import make_snapshot
    snap = make_snapshot(allergic, request_id=inputs["request"].request_id, created_at=fx.NOW)
    report = verify_meal_plan(plan, validated_at=fx.NOW, **ctx(inputs, snapshot=snap))
    assert "V13_allergy_restrictions" in {c.check_id for c in report.failed}


def test_unsupported_unit(base):
    plan, inputs = base

    def m(d):
        first_new_meal(d)["items"][0]["unit"] = "ml"
    rejected(plan, inputs, m, expect="V06_units_basis")


def test_catalogue_hash_changed(base):
    plan, inputs = base
    rejected(plan, inputs, lambda d: d["metadata"].__setitem__("catalogue_sha256", "a" * 64),
             expect="V17_catalogue")


def test_target_changed_after_generation(base):
    plan, inputs = base

    def m(d):
        d["targets_used"]["daily"]["energy_kcal"]["maximum"] = 5000.0
    rejected(plan, inputs, m, expect="V15_policy_targets")


def test_patient_targets_changed_after_generation(base):
    plan, inputs = base
    ts = fx.targets(version="1.1.0")
    from dms_ml.meal_plan.contracts import make_snapshot
    b = fx.bundle(meals=inputs["snapshot"].bundle.confirmed_meals.items, target_set=ts)
    snap = make_snapshot(b, request_id=inputs["request"].request_id, created_at=fx.NOW)
    report = verify_meal_plan(plan, validated_at=fx.NOW, **ctx(inputs, snapshot=snap))
    assert {"V15_policy_targets", "V20_metadata"} <= {c.check_id for c in report.failed}


def test_failed_validation_marked_as_passed(base):
    plan, inputs = base
    data = copy.deepcopy(plan.model_dump(mode="json"))
    data["validation"]["checks"][6]["passed"] = False
    data["validation"]["checks"][6]["failures"] = 1
    with pytest.raises(ValidationError):           # report says passed but a check failed
        MealPlan.model_validate(data)
    data["validation"]["passed"] = False
    with pytest.raises(ValidationError):           # a failed report can never make a MealPlan
        MealPlan.model_validate(data)


def test_portion_outside_permitted_scale(base):
    plan, inputs = base

    def m(d):
        meal = first_new_meal(d)
        it = meal["items"][0]
        food = d["foods"][it["food_ref"]]
        it["amount"] = 7.0                          # recompute nutrients so only the portion rule is broken
        from dms_ml.meal_plan import arithmetic
        from dms_ml.meal_plan.contracts import FoodSnapshot
        nut = arithmetic.item_nutrients(FoodSnapshot.model_validate(food), 7.0)
        it["nutrients"] = {k: v.model_dump() for k, v in nut.items()}
    rejected(plan, inputs, m, expect="V16_portions")


def test_preserved_meal_changed(base):
    plan, inputs = base

    def m(d):
        for day in d["days"]:
            for s in day["slots"]:
                if s["meal"]["origin"] == "preserved":
                    s["meal"]["items"][0]["amount"] = 105.0
                    return
        raise AssertionError("no preserved meal")
    rejected(plan, inputs, m)


def test_modified_meal_with_wrong_change_record(base):
    plan, inputs = base

    def m(d):
        for day in d["days"]:
            for s in day["slots"]:
                if s["meal"]["origin"] == "modified":
                    s["meal"]["change"]["from_amount"] = 250.0
                    return
        raise AssertionError("no modified meal")
    rejected(plan, inputs, m, expect="V21_preservation")


def test_seed_or_snapshot_reference_changed(base):
    plan, inputs = base
    rejected(plan, inputs, lambda d: d["metadata"].__setitem__("seed", "0123456789abcdef"), expect="V20_metadata")


def test_disclaimer_replaced(base):
    plan, inputs = base
    rejected(plan, inputs, lambda d: d.__setitem__("disclaimers", ["Guaranteed to cure diabetes."]),
             expect="V19_text_safety")


def test_policy_swapped(base):
    plan, inputs = base
    other = fx.policy(version="1.0.1")
    report = verify_meal_plan(plan, validated_at=fx.NOW, **ctx(inputs, policy=other))
    assert "V15_policy_targets" in {c.check_id for c in report.failed}


def test_variety_violation(base):
    plan, inputs = base

    def m(d):
        src = d["days"][0]["slots"][0]
        for day in d["days"][1:7]:
            day["slots"][0]["meal"] = {**copy.deepcopy(src["meal"]), "meal_id": f"d{day['day_index']}-breakfast"}
    rejected(plan, inputs, m)


def test_validator_never_crashes_on_garbage(base):
    plan, inputs = base
    draft = plan.draft()
    report = validate_plan(draft, validated_at=fx.NOW, **ctx(inputs, registry=fx.registry(templates=())))
    assert not report.passed
