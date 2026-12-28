"""GMP meal-plan library: contracts, targets, catalogue, eligibility, generation, preservation, determinism and
refusals. All data are SYNTHETIC test fixtures (tests/meal_plan_fixtures.py) - not clinical values."""
from __future__ import annotations

import copy
import json
from collections import Counter
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

import meal_plan_fixtures as fx
from dms_ml.meal_plan import catalogue as catmod
from dms_ml.meal_plan import policy as polmod
from dms_ml.meal_plan import targets as tgtmod
from dms_ml.meal_plan import templates as tplmod
from dms_ml.meal_plan.catalogue import CatalogueError, UsdaSubset, load_catalogue, load_usda_subset, \
    usda_food_snapshots
from dms_ml.meal_plan.contracts import (AllergyField, ConfirmedMealItem, FoodNutrient, GenerationRefusal, MealPlan,
                                        MeasurementField, NutrientRange, PatientDataSnapshot, SlotConfiguration,
                                        SlotSpec, TargetProvenance, TargetsField, make_snapshot, sha256_of)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.glucose import glucose_context


def gen(duration=7, **kw):
    return generate_meal_plan(**fx.inputs(duration, **kw), now=fx.NOW)


def meals_of(plan):
    return [s.meal for d in plan.days for s in d.slots]


# ------------------------------------------------------------------------------------------------- contracts
@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_every_supported_duration_gives_a_complete_validated_plan(duration):
    plan = gen(duration)
    assert isinstance(plan, MealPlan) and plan.validation.passed
    assert len(plan.days) == duration and plan.end_date == fx.START + timedelta(days=duration - 1)
    assert [d.date for d in plan.days] == [fx.START + timedelta(days=i) for i in range(duration)]
    for d in plan.days:
        assert [s.slot_id for s in d.slots] == ["breakfast", "snack_1", "lunch", "dinner"]
    assert {c.check_id for c in plan.validation.checks} >= {"V07_item_nutrients", "V13_allergy_restrictions"}


@pytest.mark.parametrize("bad", [0, 1, 10, 28, 31, 84, 91])
def test_unsupported_durations_are_refused_by_the_contract(bad):
    with pytest.raises(ValidationError):
        fx.request(bad)


def test_two_snack_configuration_with_a_wider_test_variety_rule():
    pol = fx.policy(variety=polmod.VarietyRules(window_days=7, max_uses_in_window=4))
    plan = gen(14, snacks=2, pol=pol)
    assert isinstance(plan, MealPlan)
    assert [s.slot_id for s in plan.days[0].slots] == ["breakfast", "snack_1", "lunch", "snack_2", "dinner"]


def test_slot_configuration_rules():
    # Phase 3: breakfast, lunch and dinner are no longer mandatory (the patient's approved structure decides)
    no_dinner = SlotConfiguration(configuration_id="x", version="1.0.0",
                                  slots=(SlotSpec(slot_id="breakfast", meal_type="breakfast", order=1),
                                         SlotSpec(slot_id="lunch", meal_type="lunch", order=2),
                                         SlotSpec(slot_id="snack_1", meal_type="snack", order=3)))
    assert no_dinner.slot_ids == ("breakfast", "lunch", "snack_1")
    with pytest.raises(ValidationError):    # no slot at all
        SlotConfiguration(configuration_id="x", version="1.0.0", slots=())
    with pytest.raises(ValidationError):    # a main meal twice
        SlotConfiguration(configuration_id="x", version="1.0.0",
                          slots=(SlotSpec(slot_id="lunch", meal_type="lunch", order=2),
                                 SlotSpec(slot_id="lunch", meal_type="lunch", order=4)))
    with pytest.raises(ValidationError):    # wrong meal type for slot
        SlotSpec(slot_id="lunch", meal_type="snack", order=1)


def test_food_refs_reject_ing_ids_and_unknown_namespaces():
    for bad in ("ING001", "synthetic_test:ING001", "bahrain_fct:1", "usda:123", "usda_fdc:0", "FOOD_0001"):
        with pytest.raises(ValidationError):
            ConfirmedMealItem(food_ref=bad, amount=10, unit="g", portion_source="measured")
    for good in ("bahrain_fct:FOOD_0001", "usda_fdc:171284", "synthetic_test:EGG"):
        ConfirmedMealItem(food_ref=good, amount=10, unit="g", portion_source="measured")


def test_missing_nutrient_values_are_never_zero():
    with pytest.raises(ValidationError):
        FoodNutrient(state="not_reported", value=0.0)
    with pytest.raises(ValidationError):
        FoodNutrient(state="reported")
    with pytest.raises(ValidationError):
        NutrientRange()                         # missing target is not "no limit"


def test_allergy_status_semantics():
    with pytest.raises(ValidationError):
        AllergyField(status="provided")                          # neither none nor a list
    with pytest.raises(ValidationError):
        AllergyField(status="unknown", confirmed_none=True)
    AllergyField(status="provided", allergens=("fish",))


def test_snapshot_is_hash_bound_to_its_bundle():
    snap = make_snapshot(fx.bundle(), request_id="test-req-0001", created_at=fx.NOW)
    data = snap.model_dump(mode="json")
    data["bundle"]["diabetes_type"]["value"] = "type1"
    with pytest.raises(ValidationError):
        PatientDataSnapshot.model_validate(data)


def test_measurements_record_when_they_were_measured():
    with pytest.raises(ValidationError):
        MeasurementField(status="provided", value=70, unit="kg")
    MeasurementField(status="provided", value=70, unit="kg", measured_on=date(2026, 12, 1))


def test_target_provenance_rules():
    with pytest.raises(ValidationError):     # test supplier but approved status
        TargetProvenance(kind="synthetic_test", supplied_by="test-x", supplier_role="test", source="SYNTHETIC",
                         recorded_at=fx.NOW, approval_status="approved", approved_by="a", approved_at=fx.NOW)
    with pytest.raises(ValidationError):     # approved without approver
        TargetProvenance(kind="clinician_entered", supplied_by="dr-1", supplier_role="clinician",
                         source="SYNTHETIC clinic", recorded_at=fx.NOW, approval_status="approved")
    with pytest.raises(ValidationError):     # slot minimums exceed the daily maximum
        fx.targets(daily={"energy_kcal": fx.R(100, 500), "carbohydrate_g": fx.R(10, 300)})


def test_plan_json_round_trip_and_content_binding():
    plan = gen(7)
    again = MealPlan.model_validate_json(plan.model_dump_json())
    assert again == plan
    assert plan.validation.plan_content_sha256 == plan.content_sha256()


# ---------------------------------------------------------------------------------------------- determinism
def test_generation_is_deterministic():
    a, b = gen(30), gen(30)
    assert a.model_dump_json() == b.model_dump_json()


def test_different_request_ids_give_different_but_valid_rotations():
    a = gen(14)
    b = gen(14, request_kwargs={"request_id": "test-req-0002"})
    assert isinstance(b, MealPlan) and a.metadata.seed != b.metadata.seed


def test_variety_rule_is_respected():
    plan = gen(30)
    keys = [[s.meal.template.template_id for s in d.slots] for d in plan.days]
    for end in range(len(keys)):
        c = Counter(k for d in keys[max(0, end - 6):end + 1] for k in d)
        assert max(c.values()) <= 3


def test_meal_and_daily_totals_reconcile_and_meet_targets():
    plan = gen(14)
    ts = plan.targets_used
    for d in plan.days:
        for k in ("energy_kcal", "carbohydrate_g"):
            assert round(sum(s.meal.totals[k].lower for s in d.slots), 2) == d.totals[k].lower
            assert ts.daily[k].contains(d.totals[k].lower)
        for s in d.slots:
            for k, r in ts.per_slot[s.slot_id].items():
                assert r.contains(s.meal.totals[k].lower) and s.meal.target_check[k] == "within"


# -------------------------------------------------------------------------------------------------- refusals
def _refused(result, code, stage=None):
    assert isinstance(result, GenerationRefusal), result
    assert code in [r.code for r in result.reasons], result.reasons
    if stage:
        assert result.stage == stage


def test_missing_allergy_information_is_refused():
    _refused(gen(7, bundle_kwargs={"allergies": AllergyField(status="not_collected")}),
             "allergy_information_missing", "eligibility")


def test_unknown_allergy_information_is_refused():
    _refused(gen(7, bundle_kwargs={"allergies": AllergyField(status="unknown")}), "allergy_information_missing")


def test_missing_targets_are_refused():
    _refused(gen(7, bundle_kwargs={"target_set": None}), "targets_missing", "targets")


def test_targets_not_effective_for_the_whole_period_are_refused():
    ts = fx.targets(effective_until=fx.START + timedelta(days=10))
    _refused(gen(14, bundle_kwargs={"target_set": ts}), "targets_not_effective")


def test_targets_for_other_slots_are_refused():
    ts = fx.targets(1)
    _refused(gen(7, snacks=2, bundle_kwargs={"target_set": ts}), "targets_incomplete_for_slots")


def test_submitted_production_targets_need_no_approval_but_an_unreleased_method_is_refused():
    # 2026-12-28 requirement: GMP has no approval step - entered targets are used once submitted
    prov = TargetProvenance(kind="clinician_entered", supplied_by="dr-1", supplier_role="clinician",
                            source="SYNTHETIC clinic entry", recorded_at=fx.NOW, approval_status="pending_approval")
    ts = fx.targets(data_use="production", provenance=prov)
    req = fx.request(data_use="production")
    from dms_ml.meal_plan.targets import check_targets
    _, reasons = check_targets(fx.bundle(target_set=ts), req)
    assert "targets_not_approved" not in [r.code for r in reasons]
    calc = TargetProvenance(kind="approved_method", supplied_by="some-protocol", supplier_role="approved_method",
                            source="SYNTHETIC calculation", recorded_at=fx.NOW, approval_status="released",
                            method_id="some-protocol", method_version="1.0.0")
    _, reasons = check_targets(fx.bundle(target_set=fx.targets(data_use="production", provenance=calc)), req)
    assert "targets_not_approved" in [r.code for r in reasons]        # protocol not in the release registry


def test_diabetes_type_not_in_policy_is_refused():
    from dms_ml.meal_plan.contracts import DiabetesTypeField
    _refused(gen(7, bundle_kwargs={"diabetes_type": DiabetesTypeField(status="provided", value="gestational")}),
             "diabetes_type_not_eligible")


def test_condition_without_approved_rule_is_refused():
    _refused(gen(7, bundle_kwargs={"conditions": ("ckd",)}), "condition_rule_not_approved")
    assert isinstance(gen(7, bundle_kwargs={"conditions": ("hypertension",)}), MealPlan)


def test_active_medication_blocks_when_no_rule_is_approved():
    pol = fx.policy(medication_rule="block_when_active")
    _refused(gen(7, pol=pol, bundle_kwargs={"medications": ("Test medicine A",)}), "medication_rule_not_approved")
    assert isinstance(gen(7, pol=pol), MealPlan)        # no active medication -> no block


def test_required_patient_fields_missing_are_refused():
    pol = fx.policy(required_patient_fields=("height", "weight"))
    r = gen(7, pol=pol)
    _refused(r, "required_patient_data_missing")
    assert {x.field for x in r.reasons} == {"height", "weight"}


def test_production_request_without_approved_inputs_is_refused():
    req = fx.request(data_use="production")
    snap = make_snapshot(fx.bundle(), request_id=req.request_id, created_at=fx.NOW)
    r = generate_meal_plan(request=req, snapshot=snap, catalogue=fx.catalogue(), registry=fx.registry(),
                           policy=fx.policy(), now=fx.NOW)
    _refused(r, "data_use_mismatch")


def test_no_candidate_for_a_slot_is_refused_never_partial():
    reg = fx.registry(templates=[t for t in fx.TEMPLATES if "snack" not in t.meal_types])
    _refused(gen(7, reg=reg), "no_candidate_for_slot", "generation")


def test_infeasible_daily_targets_are_refused():
    ts = fx.targets(daily={"energy_kcal": fx.R(1800, 1900), "carbohydrate_g": fx.R(100, 220)})
    _refused(gen(7, bundle_kwargs={"target_set": ts}), "no_valid_day")


def test_search_limit_gives_a_refusal():
    ts = fx.targets(daily={"energy_kcal": fx.R(1899, 1900), "carbohydrate_g": fx.R(100, 220)})
    r = gen(7, pol=fx.policy(max_search_steps=100), bundle_kwargs={"target_set": ts})
    assert isinstance(r, GenerationRefusal) and r.reasons[0].code in ("search_limit_reached", "no_valid_day")


# ------------------------------------------------------------------------------------------ hard food filters
LOOSE = fx.policy(variety=polmod.VarietyRules(window_days=7, max_uses_in_window=4))   # SYNTHETIC test rule


def test_allergic_patient_never_receives_the_allergen():
    plan = gen(30, pol=LOOSE, bundle_kwargs={"allergies": AllergyField(status="provided",
                                                                       allergens=("fish", "sesame"))})
    assert isinstance(plan, MealPlan)
    used = {it.food_ref for m in meals_of(plan) for it in m.items}
    assert fx.ref("FISH") not in used and fx.ref("HUMMUS") not in used
    codes = {e.reason_code for e in plan.exclusions_summary}
    assert "food_contains_patient_allergen" in codes


def test_unreviewed_allergen_data_is_excluded_for_allergic_patients():
    unreviewed = fx.food("NEWFOOD", (100, 10, 1, 1, 1)).model_copy(update={})
    data = unreviewed.model_dump()
    data.update(source="usda_fdc", source_record_id="999", food_ref="usda_fdc:999", food_kind="generic_food",
                allergen_data="unreviewed")
    from dms_ml.meal_plan.contracts import FoodSnapshot
    from dms_ml.meal_plan.restrictions import FoodFilter
    cat = fx.catalogue(extra=[FoodSnapshot(**data)])
    b = fx.bundle(allergies=AllergyField(status="provided", allergens=("milk",)))
    f = FoodFilter(catalogue=cat, bundle=b, policy=fx.policy(), targeted=("energy_kcal",), data_use="synthetic_test")
    assert f.reason("usda_fdc:999") == "allergen_data_unreviewed"
    b2 = fx.bundle()     # confirmed no allergies -> unreviewed allergen data is not a blocker
    f2 = FoodFilter(catalogue=cat, bundle=b2, policy=fx.policy(), targeted=("energy_kcal",), data_use="synthetic_test")
    assert f2.reason("usda_fdc:999") is None


def test_dietary_restriction_requires_confirmed_compatibility():
    plan = gen(14, bundle_kwargs={"restrictions": ("vegetarian",)})
    if isinstance(plan, MealPlan):
        used = {it.food_ref for m in meals_of(plan) for it in m.items}
        assert not used & {fx.ref("CHICKEN"), fx.ref("FISH")}
    else:
        assert plan.reasons[0].code in ("no_candidate_for_slot", "no_valid_day")
    plan2 = gen(7, bundle_kwargs={"restrictions": ("gluten_free",)})   # every food 'unknown' -> nothing allowed
    _refused(plan2, "no_candidate_for_slot")


def test_unusable_incomplete_and_ambiguous_foods_are_excluded():
    from dms_ml.meal_plan.restrictions import FoodFilter
    b = fx.bundle()
    f = FoodFilter(catalogue=fx.catalogue(), bundle=b, policy=fx.policy(), targeted=("energy_kcal",),
                   data_use="synthetic_test")
    assert f.reason(fx.ref("BROKEN")) == "food_unusable"
    assert f.reason(fx.ref("MYSTERY")) == "targeted_nutrient_not_reported_energy_kcal"
    assert f.reason(fx.ref("AMBIG")) == "ambiguous_basis_not_allowed"
    f2 = FoodFilter(catalogue=fx.catalogue(), bundle=b, policy=fx.policy(allow_ambiguous_basis=True),
                    targeted=("energy_kcal",), data_use="synthetic_test")
    assert f2.reason(fx.ref("AMBIG")) is None


def test_template_with_excluded_food_is_never_used():
    bad = fx._t("MT-T-LUN-MYST", ["lunch"], [("MYSTERY", 200), ("CHICKEN", 100)])
    plan = gen(14, reg=fx.registry(templates=fx.TEMPLATES + (bad,)))
    assert isinstance(plan, MealPlan)
    assert all(m.template.template_id != "MT-T-LUN-MYST" for m in meals_of(plan))


# -------------------------------------------------------------------------------------------------- preservation
GOOD_BREAKFAST = [("EGG", 100), ("BREAD_WG", 60), ("SALAD", 80)]


def test_a_suitable_confirmed_meal_is_kept_exactly():
    meal = fx.cmeal("rec-breakfast-1", "breakfast", GOOD_BREAKFAST)
    plan = gen(7, bundle_kwargs={"meals": (meal,)})
    first = plan.days[0].slots[0].meal
    assert first.origin == "preserved" and first.change is None and first.template is None
    assert [(i.food_ref, i.amount) for i in first.items] == [(fx.ref(n), a) for n, a in GOOD_BREAKFAST]
    assert first.source_meal.meal_record_id == "rec-breakfast-1"
    n = sum(1 for d in plan.days if d.slots[0].meal.origin == "preserved")
    assert n == 3          # variety rule of the test policy: at most 3 uses in 7 days


def test_portion_adjustment_is_preferred_over_substitution():
    big_rice = fx.cmeal("rec-lunch-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)])
    plan = gen(7, bundle_kwargs={"meals": (big_rice,)})
    lunch = plan.days[0].slots[2].meal
    assert lunch.origin == "modified" and lunch.change.kind == "portion_adjustment"
    assert lunch.change.from_food_ref == fx.ref("RICE_WHITE") and lunch.change.to_amount < 300
    assert lunch.change.nutrient_effect["carbohydrate_g"] < 0
    other = [i for i in lunch.items if i.item_id != lunch.change.item_id]
    assert [(i.food_ref, i.amount) for i in other] == [(fx.ref("CHICKEN"), 120), (fx.ref("SALAD"), 100)]


def test_one_substitution_is_used_when_no_portion_change_fits():
    white = fx.cmeal("rec-dinner-1", "dinner", [("CHICKEN", 100), ("BREAD_WHITE", 80)])
    plan = gen(7, bundle_kwargs={"meals": (white,)})
    dinner = plan.days[0].slots[3].meal
    assert dinner.origin == "modified" and dinner.change.kind == "ingredient_substitution"
    assert (dinner.change.from_food_ref, dinner.change.to_food_ref) == (fx.ref("BREAD_WHITE"), fx.ref("BREAD_WG"))
    assert dinner.change.substitution_rule_id == "SUB-T-BREAD-WG"
    assert dinner.change.nutrient_effect["fiber_g"] > 0


def test_full_replacement_only_when_preservation_is_impossible():
    dates_lunch = fx.cmeal("rec-lunch-2", "lunch", [("DATES", 300)])
    plan = gen(7, bundle_kwargs={"meals": (dates_lunch,)})
    assert all(d.slots[2].meal.origin == "new" for d in plan.days)
    assert "confirmed_meal_cannot_be_preserved" in {e.reason_code for e in plan.exclusions_summary}


def test_estimated_portions_are_not_preserved_unless_the_policy_accepts_them():
    est = fx.cmeal("rec-breakfast-2", "breakfast", GOOD_BREAKFAST, source="ai_visual_estimate")
    plan = gen(7, bundle_kwargs={"meals": (est,)})
    assert plan.days[0].slots[0].meal.origin == "new"
    pol = fx.policy(preservation=polmod.PreservationRules(enabled=True, accept_estimated_portions=True,
                                                          max_history_meals_per_type=5))
    plan2 = gen(7, pol=pol, bundle_kwargs={"meals": (est,)})
    assert plan2.days[0].slots[0].meal.origin == "preserved"


def test_confirmed_meal_with_allergen_is_not_preserved():
    fishy = fx.cmeal("rec-lunch-3", "lunch", [("FISH", 120), ("RICE_BROWN", 150), ("SALAD", 100)])
    plan = gen(7, pol=LOOSE, bundle_kwargs={"meals": (fishy,),
                                 "allergies": AllergyField(status="provided", allergens=("fish",))})
    assert all(d.slots[2].meal.origin == "new" for d in plan.days)


def test_original_meal_history_is_never_modified():
    meal = fx.cmeal("rec-lunch-1", "lunch", [("CHICKEN", 120), ("RICE_WHITE", 300), ("SALAD", 100)])
    inputs = fx.inputs(7, bundle_kwargs={"meals": (meal,)})
    before = inputs["snapshot"].model_dump_json()
    plan = generate_meal_plan(**inputs, now=fx.NOW)
    assert inputs["snapshot"].model_dump_json() == before
    assert meal.items[1].amount == 300
    assert isinstance(plan, MealPlan)


# ----------------------------------------------------------------------------------------------------- glucose
def test_controlled_abnormal_readings_do_not_stop_generation_and_are_noted():
    readings = (fx.reading("r1", "abnormal_controlled"), fx.reading("r2", "normal", day=16))
    plan = gen(7, bundle_kwargs={"readings": readings})
    assert isinstance(plan, MealPlan)
    assert "glucose_adjustment_rules" in {m.field for m in plan.missing_information}
    assert glucose_context(fx.bundle(readings=readings)).latest_classification == "abnormal_controlled"


# --------------------------------------------------------------------------------------------- registries/catalogue
def test_production_registries_are_empty():
    assert polmod.PRODUCTION_POLICIES == {} and tplmod.PRODUCTION_TEMPLATE_REGISTRIES == {}
    assert catmod.PRODUCTION_CATALOGUES == {} and catmod.PRODUCTION_USDA_SUBSET is None
    assert tgtmod.APPROVED_METHODS == {}


def test_target_method_path_b_refuses_without_an_approved_method():
    r = tgtmod.compute_targets(fx.bundle(), fx.request(), method_id="any-equation", method_version="1.0.0")
    assert r.code == "targets_not_approved"


def test_catalogue_file_round_trip_and_pinning(tmp_path):
    cat = fx.catalogue()
    p = tmp_path / "cat.json"
    p.write_text(json.dumps(cat.model_dump(mode="json")), encoding="utf-8")
    assert load_catalogue(p, expected_sha256=cat.sha256) == cat
    with pytest.raises(CatalogueError):
        load_catalogue(p, expected_sha256="0" * 64)
    p.write_text('{"a": 1, "a": 2}', encoding="utf-8")
    with pytest.raises(CatalogueError):
        load_catalogue(p, expected_sha256=cat.sha256)


def _usda_subset(review="synthetic_test", data_use="synthetic_test", energy="reported"):
    nut = {k: {"state": "reported", "value": 10.0, "nutrient_number": "205"} for k in
           ("carbohydrate_g", "protein_g", "fat_g", "fiber_g")}
    nut["energy_kcal"] = {"state": energy, "value": 50.0 if energy == "reported" else None,
                          "nutrient_number": "208" if energy == "reported" else None}
    return UsdaSubset.model_validate({
        "subset_id": "test-usda-subset", "version": "1.0.0", "fdc_release": "SYNTHETIC fixture", "data_use": data_use,
        "review_status": review, "reviewed_by": None,
        "foods": [{"fdc_id": 171284, "description": "Test fixture food", "data_type": "SR Legacy",
                   "publication_date": "2019-04-01", "nutrients": nut}]})


def test_usda_subset_loader_and_snapshot_conversion(tmp_path):
    subset = _usda_subset()
    p = tmp_path / "usda.json"
    p.write_text(json.dumps(subset.model_dump(mode="json")), encoding="utf-8")
    loaded = load_usda_subset(p, expected_sha256=subset.sha256)
    snaps = usda_food_snapshots(loaded)
    f = snaps["usda_fdc:171284"]
    assert f.usable and f.basis_unit == "g" and f.allergen_data == "unreviewed"
    unreviewed = usda_food_snapshots(_usda_subset(review="unreviewed", data_use="production"))
    assert not unreviewed["usda_fdc:171284"].usable
    no_energy = usda_food_snapshots(_usda_subset(energy="not_reported"))
    assert "energy_kcal_not_reported" in no_energy["usda_fdc:171284"].unusable_reasons
    with pytest.raises(CatalogueError):
        load_usda_subset(p, expected_sha256="1" * 64)


def test_template_registry_rules():
    with pytest.raises(ValidationError):      # synthetic template cannot be 'approved'
        fx.TEMPLATES[0].model_copy(update={}).model_validate({**fx.TEMPLATES[0].model_dump(), "approval": "approved"})
    with pytest.raises(ValidationError):      # a production registry cannot hold synthetic templates
        tplmod.TemplateRegistry(registry_id="x", version="1.0.0", data_use="production", templates=fx.TEMPLATES[:1])
    assert tplmod.template_problems(fx.TEMPLATES[0], fx.catalogue()) == []
    t = tplmod.template_totals(fx.TEMPLATES[0], fx.catalogue())
    assert t["energy_kcal"].lower == 321.0 and t["energy_kcal"].exact


def test_policy_disclaimer_is_screened():
    with pytest.raises(ValidationError):
        fx.policy(disclaimers=("Take your insulin dose with breakfast.",))
    with pytest.raises(ValidationError):
        fx.policy(disclaimers=("This plan is safe for everyone.",))


def test_hash_helpers_are_stable():
    assert sha256_of(fx.targets()) == sha256_of(fx.targets())
    b = fx.bundle()
    data = copy.deepcopy(b.model_dump(mode="json"))
    assert sha256_of(data) == sha256_of(b)
