"""Phase 6 - the meal-planning intelligence: nutritional assessment, portion variants, cross-day backtracking,
variety feasibility, modification reasons, substitution approval and nutrient arithmetic.

All data are SYNTHETIC test fixtures (tests/meal_plan_fixtures.py) - made-up values, not clinical targets or limits."""
from __future__ import annotations

import copy
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

import meal_plan_fixtures as fx
from dms_ml.meal_plan import arithmetic, policy as polmod
from dms_ml.meal_plan.assessment import assess_patient, target_contradictions
from dms_ml.meal_plan.builder import build_days
from dms_ml.meal_plan.contracts import (NUTRIENT_KEYS, AllergyField, DateOfBirthField, FoodNutrient, GenerationRefusal,
                                        MealPlan, MealPlanDraft, MeasurementField, NutrientInterval,
                                        TargetProvenance, make_snapshot)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.portions import ItemSpec, MealOption
from dms_ml.meal_plan.preservation import preserve_meal
from dms_ml.meal_plan.restrictions import FoodFilter
from dms_ml.meal_plan.templates import SubstitutionRule, TemplateRegistry
from dms_ml.meal_plan.validator import validate_plan


def gen(duration=7, **kw):
    return generate_meal_plan(**fx.inputs(duration, **kw), now=fx.NOW)


def assess(**bundle_kw):
    b = fx.bundle(**bundle_kw)
    return assess_patient(b, fx.request(7), fx.policy(), fx.NOW)


# ----------------------------------------------------------------------------- A. nutritional assessment
def test_complete_patient_gives_a_structured_requirement_and_proceeds():
    a = assess()
    assert a.proceed and not a.refusal_reasons
    status = {i.field: (i.requirement, i.status) for i in a.items}
    assert status["allergies"] == ("required", "available")
    assert status["nutrition_targets"] == ("required", "available")
    assert status["sex"] == ("optional", "missing")                      # missing is reported, never defaulted
    scopes = {(r.scope, r.nutrient) for r in a.requirements}
    assert ("daily", "energy_kcal") in scopes and ("dinner", "fiber_g") in scopes
    assert all(r.source_kind == "synthetic_test" and r.unit for r in a.requirements)
    assert a.targeted_nutrients == ("energy_kcal", "carbohydrate_g", "fiber_g")


def test_missing_mandatory_information_stops_the_plan_with_every_reason():
    a = assess(allergies=AllergyField(status="unknown"), target_set=None)
    assert not a.proceed
    codes = {r.code for r in a.refusal_reasons}
    assert {"allergy_information_missing", "targets_missing"} <= codes
    status = {i.field: i.status for i in a.items}
    assert status["allergies"] == "missing" and status["nutrition_targets"] == "missing"
    r = gen(bundle_kwargs={"allergies": AllergyField(status="unknown"), "target_set": None})
    assert isinstance(r, GenerationRefusal) and r.stage == "eligibility"
    assert {"allergy_information_missing", "targets_missing"} <= {x.code for x in r.reasons}


def test_contradictory_targets_are_detected_before_any_search():
    ts = fx.targets(daily={"energy_kcal": fx.R(5000, None), "carbohydrate_g": fx.R(100, 220)})
    assert target_contradictions(ts)                                   # 450+250+600+650 < 5000
    a = assess(target_set=ts)
    assert not a.proceed and {i.field: i.status for i in a.items}["nutrition_targets"] == "contradictory"
    r = gen(bundle_kwargs={"target_set": ts})
    assert isinstance(r, GenerationRefusal) and r.stage == "targets" and r.reasons[0].code == "targets_invalid"
    assert "sum of the per-slot maxima" in r.reasons[0].detail


def test_targets_from_an_unreleased_protocol_are_reported_not_approved():
    # submitted entered targets are accepted (no approval step); a calculation by an unreleased protocol is not
    prov = TargetProvenance(kind="approved_method", supplied_by="some-protocol", supplier_role="approved_method",
                            source="SYNTHETIC calculation", recorded_at=fx.NOW, approval_status="released",
                            method_id="some-protocol", method_version="1.0.0")
    b = fx.bundle(target_set=fx.targets(data_use="production", provenance=prov))
    a = assess_patient(b, fx.request(7, data_use="production"), fx.policy(), fx.NOW)
    assert {i.field: i.status for i in a.items}["nutrition_targets"] == "not_approved"
    sub = TargetProvenance(kind="clinician_entered", supplied_by="dr-1", supplier_role="clinician",
                           source="SYNTHETIC clinic entry", recorded_at=fx.NOW, approval_status="pending_approval")
    a2 = assess_patient(fx.bundle(target_set=fx.targets(data_use="production", provenance=sub)),
                        fx.request(7, data_use="production"), fx.policy(), fx.NOW)
    assert {i.field: i.status for i in a2.items}["nutrition_targets"] == "available"


def test_invalid_future_data_refuses_when_required_and_is_ignored_when_optional():
    future = fx.NOW.date() + timedelta(days=30)
    pol = fx.policy(required_patient_fields=("weight",))
    b = fx.bundle(weight=MeasurementField(status="provided", value=80, unit="kg", measured_on=future))
    a = assess_patient(b, fx.request(7), pol, fx.NOW)
    assert not a.proceed and a.refusal_reasons[0].code == "patient_data_invalid"
    b2 = fx.bundle(date_of_birth=DateOfBirthField(status="provided", value=future))
    a2 = assess_patient(b2, fx.request(7), fx.policy(), fx.NOW)          # optional -> reported, plan proceeds
    assert a2.proceed and {i.field: i.status for i in a2.items}["date_of_birth"] == "invalid"


def test_future_dated_confirmed_meals_are_never_preserved():
    good = fx.cmeal("rec-b-now", "breakfast", [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)])
    future = good.model_copy(update={"meal_record_id": "rec-b-future",
                                     "eaten_at": fx.NOW + timedelta(days=3)})
    plan = gen(bundle_kwargs={"meals": (future,)})
    assert isinstance(plan, MealPlan)
    assert all(d.slots[0].meal.origin == "new" for d in plan.days)
    assert any(m.field == "confirmed_meals" and m.status == "invalid" for m in plan.missing_information)


# ----------------------------------------------------------------- C. portion variants and cross-day search
def test_portion_variants_let_the_search_meet_daily_targets_reference_portions_cannot():
    ts = fx.targets(daily={"energy_kcal": fx.R(1400, 1900), "carbohydrate_g": fx.R(100, 220)})
    only_reference = gen(14, bundle_kwargs={"target_set": ts}, pol=fx.policy(max_candidates_per_slot=1))
    assert isinstance(only_reference, GenerationRefusal) and only_reference.reasons[0].code == "no_valid_day"
    plan = gen(14, bundle_kwargs={"target_set": ts})
    assert isinstance(plan, MealPlan)
    scaled = [i for d in plan.days for s in d.slots for i in s.meal.items if i.portion_origin == "scaled"]
    assert scaled                                                       # permitted portions, not reference only
    assert all(1400 <= d.totals["energy_kcal"].lower <= 1900 for d in plan.days)


def _opt(key, variety, kcal, origin="new", change=0.0):
    nut = {k: NutrientInterval(lower=kcal if k == "energy_kcal" else 0.0,
                               upper=kcal if k == "energy_kcal" else 0.0, exact=True) for k in NUTRIENT_KEYS}
    return MealOption(key=key, variety_key=variety, origin=origin,
                      items=(ItemSpec("i1", fx.ref("EGG"), 100.0, "g", "template"),), item_nutrients=(nut,),
                      totals=nut, change_size=change)


def test_the_search_backtracks_to_an_earlier_day_when_a_later_day_is_impossible():
    """Greedy day 1 = P + L1 (best ranked) makes day 2 impossible (variety: each meal once per 2 days, and N1 + L2 is
    outside the daily range). The search must revisit day 1 and choose P + L2 instead."""
    req = fx.request(7)
    loose = {"fiber_g": fx.R(None, 100)}                       # slot targets play no role in build_days
    ts = fx.targets(daily={"energy_kcal": fx.R(600, 800)},
                    per_slot={s: dict(loose) for s in ("breakfast", "lunch", "dinner", "snack_1")})
    options = {
        "breakfast": [_opt("P", "meal:P", 300, origin="preserved"), _opt("N1", "template:N1", 500)],
        "lunch": [_opt("L1", "template:L1", 300, change=0.0), _opt("L2", "template:L2", 500, change=0.1)],
        "dinner": [_opt("D1", "template:D1", 0), _opt("D2", "template:D2", 0, change=0.1)],
        "snack_1": [_opt("S1", "template:S1", 0), _opt("S2", "template:S2", 0, change=0.1)],
    }
    pol = fx.policy(variety=polmod.VarietyRules(window_days=2, max_uses_in_window=1))
    days, refusal = build_days(req, ts, options, policy=pol, seed="0" * 16)
    assert refusal is None and len(days) == 7
    assert (days[0]["breakfast"].key, days[0]["lunch"].key) == ("P", "L2")      # not the greedy P + L1
    for d in days:
        assert 600 <= sum(o.totals["energy_kcal"].lower for o in d.values()) <= 800
    for a, b in zip(days, days[1:]):                                            # variety window respected
        assert not {o.variety_key for o in a.values()} & {o.variety_key for o in b.values()}


def test_impossible_variety_is_refused_immediately_with_the_reason():
    r = gen(7, snacks=2)                                 # 4 snack templates x 3 uses < 7 days x 2 snack slots
    assert isinstance(r, GenerationRefusal) and r.reasons[0].code == "no_valid_day"
    assert "snack_1+snack_2" in r.reasons[0].field and "cannot be filled" in r.reasons[0].detail
    veg = gen(14, bundle_kwargs={"restrictions": ("vegetarian",)})
    assert isinstance(veg, GenerationRefusal) and veg.reasons[0].code in ("no_valid_day", "no_candidate_for_slot")


@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_every_duration_still_generates_valid_varied_plans(duration):
    plan = gen(duration)
    assert isinstance(plan, MealPlan) and plan.schema_version == "1.1.0"
    keys = [[s.meal.template.template_id for s in d.slots] for d in plan.days]
    for end in range(len(keys)):
        assert max(Counter(k for d in keys[max(0, end - 6):end + 1] for k in d).values()) <= 3


def test_generation_remains_deterministic_with_variants_and_backtracking():
    a, b = gen(30), gen(30)
    assert a.model_dump_json() == b.model_dump_json()


# ---------------------------------------------------------------------- F. preservation with reasons
def test_a_modification_records_why_and_its_nutritional_impact():
    big_rice = fx.cmeal("rec-lunch-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)])
    plan = gen(7, bundle_kwargs={"meals": (big_rice,)})
    ch = plan.days[0].slots[2].meal.change
    assert ch.kind == "portion_adjustment" and ch.fixes == ("carbohydrate_g:above",)
    assert ch.nutrient_effect["carbohydrate_g"] < 0
    white = fx.cmeal("rec-dinner-1", "dinner", [("CHICKEN", 100), ("BREAD_WHITE", 80)])
    plan2 = gen(7, bundle_kwargs={"meals": (white,)})
    ch2 = plan2.days[0].slots[3].meal.change
    assert ch2.kind == "ingredient_substitution" and ch2.fixes == ("fiber_g:below",)


def test_a_suitable_meal_is_preserved_unchanged_without_a_reason():
    good = fx.cmeal("rec-b-1", "breakfast", [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)])
    meal = gen(7, bundle_kwargs={"meals": (good,)}).days[0].slots[0].meal
    assert meal.origin == "preserved" and meal.change is None


def _modified_plan():
    big_rice = fx.cmeal("rec-lunch-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)])
    inputs = fx.inputs(7, bundle_kwargs={"meals": (big_rice,)})
    return generate_meal_plan(**inputs, now=fx.NOW), inputs


def _revalidate(data, inputs):
    data.pop("validation", None)
    draft = MealPlanDraft.model_validate(data)
    return validate_plan(draft, validated_at=fx.NOW, **{k: inputs[k] for k in
                                                        ("request", "snapshot", "catalogue", "registry", "policy")})


def test_the_validator_rejects_a_wrong_or_missing_modification_reason():
    plan, inputs = _modified_plan()
    for wrong in (["fiber_g:below"], []):
        data = copy.deepcopy(plan.model_dump(mode="json"))
        data["days"][0]["slots"][2]["meal"]["change"]["fixes"] = wrong
        report = _revalidate(data, inputs)
        assert "V21_preservation" in {c.check_id for c in report.failed}


def test_plans_of_schema_1_0_0_without_reasons_still_validate():
    plan, inputs = _modified_plan()
    data = copy.deepcopy(plan.model_dump(mode="json"))
    data["schema_version"] = "1.0.0"
    for d in data["days"]:
        for s in d["slots"]:
            if s["meal"]["change"]:
                s["meal"]["change"].pop("fixes")
    assert _revalidate(data, inputs).passed


def test_unapproved_substitutions_are_never_used():
    pending = SubstitutionRule(rule_id="SUB-P-BREAD", from_food_ref=fx.ref("BREAD_WHITE"),
                               to_food_ref=fx.ref("BREAD_WG"), amount_ratio=1.0, meal_types=("dinner",),
                               approval="pending", data_use="production", source="SYNTHETIC pending rule")
    reg = TemplateRegistry(registry_id="prod-like", version="1.0.0", data_use="production", substitutions=(pending,))
    assert reg.usable_substitutions() == ()
    white = fx.cmeal("rec-dinner-1", "dinner", [("CHICKEN", 100), ("BREAD_WHITE", 80)])
    b = fx.bundle(meals=(white,))
    ff = FoodFilter(catalogue=fx.catalogue(), bundle=b, policy=fx.policy(), targeted=("energy_kcal", "fiber_g"),
                    data_use="synthetic_test")
    ex = Counter()
    out = preserve_meal(white, fx.targets().per_slot["dinner"], catalogue=fx.catalogue(), food_filter=ff,
                        registry=reg, policy=fx.policy(), exclusions=ex)
    assert out is None and ex["confirmed_meal_cannot_be_preserved"] == 1


def test_empty_production_registries_refuse_production_generation():
    from dms_ml.meal_plan.catalogue import CatalogueSource, FoodCatalogue, is_production_catalogue
    from dms_ml.meal_plan.templates import is_production_registry
    real = fx.food("X", (100, 10, 1, 1, 1)).model_dump()
    real.update(food_ref="usda_fdc:999001", source="usda_fdc", source_record_id="999001", food_kind="generic_food",
                allergen_data="unreviewed", contains_allergens=())
    from dms_ml.meal_plan.contracts import FoodSnapshot
    cat = FoodCatalogue(catalogue_id="prod-like-catalogue", version="1.0.0", data_use="production",
                        sources=(CatalogueSource(source="usda_fdc", version="SYNTHETIC", description="SYNTHETIC"),),
                        foods={"usda_fdc:999001": FoodSnapshot(**real)})
    reg = TemplateRegistry(registry_id="prod-like", version="1.0.0", data_use="production")
    assert not is_production_catalogue(cat) and not is_production_registry(reg)   # nothing is pinned
    req = fx.request(7, data_use="production")
    prov = TargetProvenance(kind="clinician_entered", supplied_by="dr-1", supplier_role="clinician",
                            source="SYNTHETIC", recorded_at=fx.NOW, approval_status="approved", approved_by="dr-2",
                            approved_at=fx.NOW)
    b = fx.bundle(target_set=fx.targets(data_use="production", provenance=prov))
    pol = fx.policy(data_use="production", approval=polmod.PolicyApproval(
        status="approved", approved_by="dr-2", approved_at=fx.NOW, reference="SYNTHETIC not pinned"))
    r = generate_meal_plan(request=req, snapshot=make_snapshot(b, request_id=req.request_id, created_at=fx.NOW),
                           catalogue=cat, registry=reg, policy=pol, now=fx.NOW)
    assert isinstance(r, GenerationRefusal) and r.reasons[0].code == "policy_not_approved"


# ------------------------------------------------------------------------------- D. nutrient arithmetic
def test_item_nutrients_scale_with_quantity_and_round_half_even():
    egg = fx.catalogue().food(fx.ref("EGG"))                            # 155 kcal per 100 g (synthetic)
    assert arithmetic.item_nutrients(egg, 50)["energy_kcal"].lower == 77.5
    assert arithmetic.item_nutrients(egg, 33)["energy_kcal"].lower == 51.15
    assert arithmetic.item_nutrients(egg, 200)["energy_kcal"].lower == 310.0
    total = arithmetic.total([arithmetic.item_nutrients(egg, 50), arithmetic.item_nutrients(egg, 33)])
    assert total["energy_kcal"].lower == 128.65 and total["energy_kcal"].exact


def test_unknown_values_stay_unknown_and_below_limit_is_a_bound_not_a_number():
    base = fx.catalogue().food(fx.ref("EGG"))
    nut = dict(base.nutrients)
    nut["fiber_g"] = FoodNutrient(state="below_limit", limit=0.5)
    nut["fat_g"] = FoodNutrient(state="trace")
    nut["protein_g"] = FoodNutrient(state="not_defined")
    f = base.model_copy(update={"nutrients": nut})
    out = arithmetic.item_nutrients(f, 200)
    assert (out["fiber_g"].lower, out["fiber_g"].upper, out["fiber_g"].exact) == (0.0, 1.0, False)
    assert (out["fat_g"].upper, out["protein_g"].upper) == (None, None)
    total = arithmetic.total([out, arithmetic.item_nutrients(base, 100)])
    assert total["fat_g"].upper is None and not total["fat_g"].exact       # one unknown -> total unknown
    with pytest.raises(ValueError):                                          # a targeted unknown cannot be judged
        arithmetic.check_against(total, {"fat_g": fx.R(1, 50)})


def test_units_are_never_converted():
    milk_ml = fx.food("MILKML", (60, 5, 3, 3, 0)).model_copy(update={"basis_unit": "ml"})
    cat = fx.catalogue(extra=[milk_ml])
    t = fx._t("MT-T-SNK-MILK", ["snack"], [("MILKML", 200)])                 # template in g, food per 100 ml
    from dms_ml.meal_plan.templates import template_problems
    assert template_problems(t, cat) == ["c1:unit_differs_from_food_basis"]


# ------------------------------------------------------------- Phase 7: assessment as an API-ready result
from dms_ml.meal_plan.assessment import assess_plan_request, refusal_from_assessment, slot_configuration_for  # noqa


def _plan_request(bundle, policy=None, **kw):
    params = dict(request_id="test-req-0001", duration_days=7, start_date=fx.START, time_zone="Asia/Bahrain",
                  data_use="synthetic_test", policy=policy, now=fx.NOW)
    params.update(kw)
    return assess_plan_request(bundle, **params)


def test_without_an_approved_policy_requirements_are_undetermined_and_the_plan_blocks():
    a, _ = _plan_request(fx.bundle(allergies=AllergyField(status="unknown")))
    assert not a.proceed and a.refusal_stage == "policy"
    assert [r.code for r in a.refusal_reasons][:2] == ["policy_not_approved", "allergy_information_missing"]
    levels = {i.field: i.requirement for i in a.items}
    assert levels["allergies"] == "required" and levels["nutrition_targets"] == "required"
    assert {levels[f] for f in ("sex", "height", "weight", "conditions", "medications")} == {"undetermined"}


def test_assessment_json_carries_blocking_issues_and_warnings():
    a, _ = _plan_request(fx.bundle(), policy=fx.policy())
    data = a.model_dump(mode="json")
    assert data["proceed"] is True and data["blocking_issues"] == []
    assert {w["field"] for w in data["warnings"]} >= {"sex", "height", "weight"}       # optional and missing
    assert all(w["requirement"] != "required" for w in data["warnings"])
    blocked, _ = _plan_request(fx.bundle(target_set=None), policy=fx.policy())
    assert [b["code"] for b in blocked.model_dump(mode="json")["blocking_issues"]] == ["targets_missing"]


def test_no_targets_means_no_requirements_never_invented_ones():
    a, req = _plan_request(fx.bundle(target_set=None), policy=fx.policy())
    assert a.requirements == () and a.targeted_nutrients == ()
    assert req.slot_configuration.configuration_id == "no-targets"          # descriptive only; refused before use


def test_the_request_slots_come_from_the_patients_own_targets():
    cfg = slot_configuration_for(fx.targets(2))
    assert [s.slot_id for s in cfg.slots] == ["breakfast", "snack_1", "lunch", "snack_2", "dinner"]


def test_refusal_from_assessment_is_the_single_refusal_path():
    a, req = _plan_request(fx.bundle(target_set=None), policy=fx.policy())
    r = refusal_from_assessment(a, req, fx.NOW)
    assert r.stage == "targets" and [x.code for x in r.reasons] == ["targets_missing"]
    ok, req2 = _plan_request(fx.bundle(), policy=fx.policy())
    with pytest.raises(ValueError):
        refusal_from_assessment(ok, req2, fx.NOW)
