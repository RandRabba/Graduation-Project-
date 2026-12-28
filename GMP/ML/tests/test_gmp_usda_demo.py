"""Isolated engineering demo on REAL USDA SR Legacy ingredients (tests/gmp_usda_demo.py).

The ingredient data are real USDA values (copied verbatim, verified here against the pinned release when the zip is
available); the templates, patient profiles, targets and policy are SYNTHETIC / TEST-ONLY. Passing these tests shows
the engine works end to end on real ingredient data in an isolated test mode - it is NOT clinical validation, and the
ingredients are NOT reviewed for allergens or dietary suitability.
"""
from __future__ import annotations

import csv
import io
import os
import zipfile
from pathlib import Path

import pytest

import gmp_usda_demo as demo
import meal_plan_fixtures as fx
from dms_ml.meal_plan import catalogue as catmod, policy as polmod, templates as tmod
from dms_ml.meal_plan.catalogue import UsdaSubset, is_production_catalogue, usda_food_snapshots
from dms_ml.meal_plan.contracts import GenerationRefusal, MealPlan
from dms_ml.meal_plan.evaluation import evaluate_case, pairwise_differences
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.templates import template_problems

ZIP = Path(os.environ.get("DMS_USDA_SR_LEGACY_ZIP", "GMP_sources/usda_fdc_sr_legacy_2018-04/"
                                                    "FoodData_Central_sr_legacy_food_csv_2018-04.zip"))
needs_zip = pytest.mark.skipif(not ZIP.exists(), reason="the pinned SR Legacy zip is not available "
                                                        "(set DMS_USDA_SR_LEGACY_ZIP)")


def _builder():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bus", Path(__file__).parents[1] / "scripts" / "build_usda_subset.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------------------------- the subset
def test_the_subset_is_pinned_and_has_the_25_approved_records():
    s = demo.subset()                                        # load_usda_subset checks the pinned SHA-256
    assert s.sha256 == demo.SUBSET_SHA256 and len(s.foods) == 25
    assert {f.fdc_id for f in s.foods} == {fid for fid, _ in _builder().FDC_IDS.values()}
    assert all(f.data_type == "SR Legacy" and f.basis_amount == 100 and f.basis_unit == "g" for f in s.foods)
    assert s.data_use == "synthetic_test" and s.review_status == "synthetic_test"   # demo label, not approved
    assert all(f.allergen_review == "unreviewed" and not f.contains_allergens for f in s.foods)


@needs_zip
def test_the_subset_rebuilds_byte_identically_from_the_pinned_release(tmp_path):
    out = tmp_path / "subset.json"
    assert _builder().main(["--zip", str(ZIP), "--out", str(out)]) == 0
    assert out.read_bytes() == demo.SUBSET_PATH.read_bytes()
    with pytest.raises(SystemExit):
        _builder().main(["--zip", str(ZIP), "--out", str(out)])          # never overwrites


@needs_zip
def test_every_value_unit_derivation_and_measure_is_verbatim_from_usda():
    z = zipfile.ZipFile(ZIP)
    rows = lambda n: csv.DictReader(io.TextIOWrapper(z.open(f"FoodData_Central_sr_legacy_food_csv_2018-04/{n}"),  # noqa
                                                     encoding="utf-8"))
    nut = {r["id"]: r for r in rows("nutrient.csv")}
    ids = {str(f.fdc_id) for f in demo.subset().foods}
    src = {}
    for r in rows("food_nutrient.csv"):
        if r["fdc_id"] in ids and nut[r["nutrient_id"]]["nutrient_nbr"] in ("208", "205", "203", "204", "291"):
            src[(int(r["fdc_id"]), nut[r["nutrient_id"]]["nutrient_nbr"])] = (float(r["amount"]), r["derivation_id"],
                                                                             nut[r["nutrient_id"]]["unit_name"])
    portions = {int(r["id"]): float(r["gram_weight"]) for r in rows("food_portion.csv") if r["fdc_id"] in ids}
    checked = 0
    for f in demo.subset().foods:
        for n in f.nutrients.values():
            value, der, unit = src[(f.fdc_id, n.nutrient_number)]
            assert (n.value, n.unit) == (value, unit) and n.derivation.stated == bool(der)
            checked += 1
        for p in f.portions:
            assert portions[p.portion_id] == p.gram_weight
    assert checked == 125


def test_derivations_are_preserved_and_visible_on_engine_foods():
    s = demo.subset()
    codes = [n.derivation.code for f in s.foods for n in f.nutrients.values()]
    assert codes.count("Z") == 5 and codes.count(None) == 37             # assumed zero / not stated kept
    snaps = usda_food_snapshots(s)
    chicken = snaps["usda_fdc:171077"]
    assert "info:USDA_ASSUMED_ZERO:fiber_g" in chicken.quality_flags and chicken.nutrients["fiber_g"].value == 0.0
    assert "info:USDA_DERIVATION_NOT_STATED:fiber_g" in snaps["usda_fdc:171265"].quality_flags     # milk
    assert all(v == "unknown" for f in snaps.values() for v in f.dietary_attributes.values())       # kept unknown
    assert all(f.allergen_data == "unreviewed" and f.usable for f in snaps.values())


def test_existing_subsets_keep_their_content_hash():
    import test_meal_plan as tmp
    assert tmp._usda_subset().sha256 == "82a579dc05de4f3ff2b9bbf523fdbf5aa0b5e21aca34e52a4f21c85fbf28313f"


# -------------------------------------------------------------------------------------------- the templates
def test_every_template_quantity_is_a_traceable_usda_household_measure():
    s = demo.subset()
    by_food = {f.fdc_id: {p.portion_id: p for p in f.portions} for f in s.foods}
    prov = demo.provenance()
    for t in demo.templates():
        assert t.approval == "test_only" and t.data_use == "synthetic_test"
        assert template_problems(t, demo.catalogue()) == []
        for c in t.components:
            p = prov[t.template_id][c.component_id]
            measure = by_food[p["fdc_id"]][p["portion_id"]]                 # the portion belongs to that food
            assert c.food_ref == f"usda_fdc:{p['fdc_id']}"
            assert c.reference_amount == measure.gram_weight * p["multiplier"] and p["multiplier"] in (1, 2)
            assert "NLEA" not in measure.modifier                           # no label "servings" used
    assert {mt for t in demo.templates() for mt in t.meal_types} == {"breakfast", "lunch", "dinner", "snack"}


# ------------------------------------------------------------------------------------------- generation
PLAN_PROFILES = [p for p in demo.PROFILES if p.expect == "plan"]


@pytest.mark.parametrize("duration", demo.DURATIONS)
def test_every_duration_generates_valid_deterministic_plans_on_real_ingredients(duration):
    for p in PLAN_PROFILES:
        r = evaluate_case(p.inputs(duration), now=fx.NOW)
        assert r["outcome"] == "plan", (p.profile_id, duration, r.get("refusal_codes"))
        assert r["hard"]["revalidation_passed"] and r["hard"]["violations"] == 0, (p.profile_id, r["hard"])
        assert r["deterministic"] and r["soft"]["days"] == duration
        foods = {i.food_ref for d in r["plan"].days for s in d.slots for i in s.meal.items}
        assert foods and all(f.startswith("usda_fdc:") for f in foods)


def test_different_patients_get_meaningfully_different_plans():
    plans = {p.profile_id: generate_meal_plan(**p.inputs(30), now=fx.NOW) for p in PLAN_PROFILES}
    for pair, d in pairwise_differences(plans).items():
        assert d["identical_slot_day_share"] < 0.6, (pair, d)

    def mean(plan, k):
        return sum(d.totals[k].lower for d in plan.days) / len(plan.days)
    assert mean(plans["b-lower-carb"], "carbohydrate_g") < mean(plans["a-standard"], "carbohydrate_g")
    assert mean(plans["c-higher-energy"], "energy_kcal") > mean(plans["a-standard"], "energy_kcal")
    assert all(len(d.slots) == 5 for d in plans["d-two-snacks"].days)
    for day in plans["b-lower-carb"].days:
        assert day.totals["carbohydrate_g"].lower <= 175                     # its own (synthetic) daily maximum


def test_the_patients_own_meals_are_kept_or_minimally_changed():
    plan = generate_meal_plan(**demo.PROFILES[4].inputs(7), now=fx.NOW)
    first = {s.slot_id: s.meal for s in plan.days[0].slots}
    assert first["breakfast"].origin == "preserved" and first["breakfast"].change is None
    lunch = first["lunch"]
    assert lunch.origin == "modified" and lunch.change.kind == "portion_adjustment"
    # 316 g cooked rice + 86 g chicken + 47 g lettuce exceed the SYNTHETIC lunch maxima for carbohydrate AND energy;
    # the smallest permitted one-item change reduces the rice (V21 re-checks reason and minimality independently)
    assert lunch.change.fixes == ("carbohydrate_g:above", "energy_kcal:above")
    assert (lunch.change.from_food_ref, lunch.change.from_amount, lunch.change.to_amount) == ("usda_fdc:169757", 316.0,
                                                                                             255.0)


def test_unreviewed_allergen_and_dietary_data_fail_closed_and_missing_targets_refuse():
    for p in demo.PROFILES:
        if p.expect != "refused":
            continue
        r = generate_meal_plan(**p.inputs(7), now=fx.NOW)
        assert isinstance(r, GenerationRefusal), p.profile_id
    milk = generate_meal_plan(**demo.PROFILES[5].inputs(7), now=fx.NOW)
    assert {e.reason_code for e in milk.exclusions_summary} >= {"food_allergen_data_unreviewed"}
    veg = generate_meal_plan(**demo.PROFILES[6].inputs(7), now=fx.NOW)
    assert any(e.reason_code == "food_restriction_not_confirmed_vegetarian" for e in veg.exclusions_summary)
    none = generate_meal_plan(**demo.PROFILES[7].inputs(7), now=fx.NOW)
    assert none.reasons[0].code == "targets_missing"


# -------------------------------------------------------------------------------------------- isolation
def test_demo_inputs_never_reach_production():
    inputs = demo.PROFILES[0].inputs(7)
    prod_req = inputs["request"].model_copy(update={"data_use": "production"})
    r = generate_meal_plan(**dict(inputs, request=prod_req), now=fx.NOW)
    assert isinstance(r, GenerationRefusal) and r.reasons[0].code == "data_use_mismatch"
    assert not is_production_catalogue(demo.catalogue())
    assert catmod.PRODUCTION_CATALOGUES == {} and catmod.PRODUCTION_USDA_SUBSET is None
    assert tmod.PRODUCTION_TEMPLATE_REGISTRIES == {} and polmod.PRODUCTION_POLICIES == {}
    relabelled = UsdaSubset.model_validate({**demo.subset_json(), "data_use": "production",
                                            "review_status": "unreviewed"})
    assert not any(f.usable for f in usda_food_snapshots(relabelled).values())   # production needs a review
    prod_registry = demo.registry().model_copy(update={"data_use": "production"})
    assert prod_registry.usable_templates() == ()                                # test_only never usable there


def test_demo_variety_no_same_day_main_meal_twice_and_no_next_day_repeats_when_alternatives_exist():
    """Demo-data quality (2026-12-23): lunch and dinner templates are disjoint, so a main meal never repeats on one
    day; with 41 templates the three main profiles have no meal on two consecutive days in 7-day plans."""
    from collections import Counter
    assert not [t.template_id for t in demo.templates() if {"lunch", "dinner"} <= set(t.meal_types)]
    for p in demo.PROFILES[:3]:
        plan = generate_meal_plan(**p.inputs(7), now=fx.NOW)
        keys = [[s.meal.template.template_id for s in d.slots] for d in plan.days]
        assert all(len(k) == len(set(k)) for k in keys), p.profile_id
        assert not any(set(a) & set(b) for a, b in zip(keys, keys[1:])), p.profile_id
        assert max(Counter(x for k in keys for x in k).values()) <= fx.policy().variety.max_uses_in_window
