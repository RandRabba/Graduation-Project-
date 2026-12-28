"""Food catalogue Phase 2: source layer, review layer, recipes / snacks, safe builder, independent checker, worksheet,
named substitution reviewers.

Engineering tests use a SYNTHETIC BFCT-shaped document (FOOD_9xxx records with made-up values, test- reviewers,
data_use synthetic_test): they prove the software behaviour, NOT any clinical or nutritional fact. Read-only tests on
the real frozen BFCT file run when DMS_BAHRAIN_FCT_PATH is set; they never write it.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from dms_ml.meal_plan import catalogue_check, catalogue_review as cr, portions
from dms_ml.meal_plan.catalogue_publish import publish
from dms_ml.meal_plan.catalogue_recipes import RecipeComponent, RecipeDefinition, RecipeServing
from dms_ml.meal_plan.catalogue_source import BFCT_PINNED_SHA256, SourceError, load_bfct_source, source_records
from dms_ml.meal_plan.contracts import NUTRIENT_KEYS
from dms_ml.meal_plan.templates import ReviewRecord, SubstitutionRule, template_problems

T = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
R = "test-reviewer"
BFCT = os.environ.get("DMS_BAHRAIN_FCT_PATH")
KEYS = ["water", "energy_kcal", "carbohydrate_g", "fiber_g", "protein_g", "fat_g", "sodium_mg"]


def _food(fid, name, ftype, values, *, ann=None, status="verified", flags=(), printed_basis="per 100 g", recipe=None,
          name_ar=None):
    return {"food_id": fid, "canonical_name_en": name, "canonical_name_ar": name_ar, "aliases": [f"{name} alias"],
            "aliases_printed_in_source": [], "name_as_printed": {"en": name}, "category": "SYNTHETIC",
            "subcategory": None, "food_type": ftype,
            "nutritional_basis": {"amount": 100, "unit": "g", "as_printed": printed_basis},
            "nutrients": {k: values.get(k) for k in KEYS}, "nutrient_annotations": ann or {},
            "printed_values": {k: str(v) for k, v in values.items() if v is not None},
            "source_information": {"document": "SYNTHETIC", "data_status": status},
            "recipe_ingredients": recipe, "quality_flags": [dict(severity=s, code=c, message="SYNTHETIC", nutrient=n)
                                                            for s, c, n in flags],
            "excluded_values": [], "duplicate_group": None, "search_terms": [name.lower()]}


DOC = {
    "nutrient_keys": KEYS,
    "nutrient_definitions": {"water": {"unit": None}, "energy_kcal": {"unit": "kcal"},
                             "carbohydrate_g": {"unit": "g"}, "fiber_g": {"unit": "g"}, "protein_g": {"unit": "g"},
                             "fat_g": {"unit": "g"},
                             "sodium_mg": {"unit": "mg", "available_for": ["traditional_dish"]}},
    "foods": [
        _food("FOOD_9001", "SYNTHETIC grain", "market_product",
              {"energy_kcal": 130.0, "carbohydrate_g": 28.0, "fiber_g": 0.4, "protein_g": 2.5, "fat_g": 0.3}),
        _food("FOOD_9002", "SYNTHETIC dish", "traditional_dish",
              {"energy_kcal": 180.0, "carbohydrate_g": 20.0, "protein_g": 7.0, "fat_g": 8.0, "sodium_mg": 300.0},
              ann={"fiber_g": {"printed": "T", "status": "trace"}},
              printed_basis="per 100 (column units ml/100, kcal/100, g/100)", name_ar="طبق تجريبي",
              recipe={"ingredients_as_printed": "300g SYNTHETIC grain, 2 Tomatoes, Salt.",
                      "ingredient_items": ["300g SYNTHETIC grain", "2 Tomatoes", "Salt."]}),
        _food("FOOD_9003", "SYNTHETIC flagged", "market_product",
              {"energy_kcal": 90.0, "protein_g": 3.0, "fat_g": 1.0, "fiber_g": 1.0},
              ann={"carbohydrate_g": {"printed": "<0.50", "status": "below_limit", "limit": 0.5},
                   "sodium_mg": {"printed": "ND", "status": "not_defined"}},
              status="needs_manual_review", flags=[("high", "IMPLAUSIBLE_VALUE", "energy_kcal")]),
        _food("FOOD_9004", "SYNTHETIC side", "market_product",
              {"energy_kcal": 250.0, "carbohydrate_g": 50.0, "fiber_g": 3.0, "protein_g": 9.0, "fat_g": 2.0},
              flags=[("low", "ROUNDING", "fat_g")]),
    ],
}


@pytest.fixture
def src():
    return source_records(copy.deepcopy(DOC))


def ref(n):
    return f"bahrain_fct:FOOD_{n}"


def D(evidence="SYNTHETIC test decision", who=R):
    return cr.Decision(decided_by=who, decided_at=T, evidence=evidence)


ALL_CLEAR = {c: "does_not_contain" for c in cr.ALLERGEN_CODES}


def complete_review(rec, *, allergens=None, serving_unit="g", basis=None, flags=()):
    """A synthetic review with every item decided (by test-reviewer), still in status imported."""
    rv = cr.imported_review(rec, "synthetic_test")
    return rv.model_copy(update={
        "basis": basis or (cr.BasisReview(decision="confirmed_as_stored", record=D()) if rec.basis_ambiguous
                           else cr.BasisReview()),
        "servings": (cr.ServingDefinition(serving_id="std", label_en="SYNTHETIC serving", amount=150, unit=serving_unit,
                                          source="SYNTHETIC", record=D()),),
        "allergens": cr.AllergenReview(status="reviewed", values=allergens or ALL_CLEAR, record=D()),
        "dietary": cr.DietaryReview(status="reviewed", attributes={"vegetarian": "compatible", "vegan": "unknown",
                                                                   "gluten_free": "unknown",
                                                                   "lactose_free": "compatible"}, record=D()),
        "nutrition": cr.NutritionReview(status="accepted", accepted_flags=flags, record=D())})


def approve(rv, rec):
    for step in ("needs_review", "reviewed", "approved"):
        rv = cr.transition(rv, step, by=R, at=T, record=rec)
    return rv


def approved(src, *nums):
    return [approve(complete_review(src[ref(n)]), src[ref(n)]) for n in nums]


def build(src, reviews, defs=(), subs=(), use="synthetic_test", **kw):
    return publish(src, list(reviews), list(defs), list(subs), catalogue_id="test-catalogue",
                   registry_id="test-registry", version="1.0.0", data_use=use, **kw)


def reasons(result, item):
    return next(x.reasons for x in result.exclusions if x.item == item)


NO_SERVING = object()


def recipe(rid="RCP-0001", method="analysed_dish", comps=None, serving=None, status="approved", **kw):
    comps = comps or (RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=250, unit="g",
                                      quantity_source="SYNTHETIC"),)
    serving = None if serving is NO_SERVING else serving if serving is not None else RecipeServing(
        definition="fraction_of_batch" if method == "calculated_from_ingredients" else "as_served_amount",
        servings_per_batch=4 if method == "calculated_from_ingredients" else None, label_en="SYNTHETIC serving",
        source="SYNTHETIC", record=D())
    kind = "snack" if rid.startswith("SNK") else "recipe"
    base = dict(recipe_id=rid, version="1.0.0", kind=kind, data_use="synthetic_test", name_en="SYNTHETIC recipe",
                meal_types=("snack",) if kind == "snack" else ("lunch",), composition_method=method,
                components=comps, serving=serving, sources=("SYNTHETIC test definition",), status=status,
                reviewed=D() if status in ("reviewed", "approved") else None,
                approved=D() if status == "approved" else None)
    base.update(kw)
    return RecipeDefinition(**base)


# ------------------------------------------------------------------------------------------------ source layer
def test_source_records_are_lossless_immutable_and_keep_every_state(src):
    rec = src[ref(9002)]
    assert rec.raw() == DOC["foods"][1]
    copy_ = rec.raw()
    copy_["nutrients"]["energy_kcal"] = 0
    assert rec.raw()["nutrients"]["energy_kcal"] == 180.0                      # copies only
    with pytest.raises(ValidationError):
        rec.name_en = "changed"                                                 # frozen
    n = rec.nutrients
    assert n["fiber_g"].state == "trace" and n["fiber_g"].value is None        # never 0
    assert n["sodium_mg"].value == 300.0 and n["sodium_mg"].unit == "mg"
    assert n["water"].state == "not_reported" and n["water"].unit is None      # no unit invented
    flagged = src[ref(9003)].nutrients
    assert (flagged["carbohydrate_g"].state, flagged["carbohydrate_g"].limit) == ("below_limit", 0.5)
    assert flagged["sodium_mg"].state == "not_defined" and not flagged["sodium_mg"].published_for_type
    assert rec.basis_ambiguous and not src[ref(9001)].basis_ambiguous
    assert rec.record_sha256 == hashlib.sha256(json.dumps(DOC["foods"][1], sort_keys=True, separators=(",", ":"),
                                                          ensure_ascii=False).encode()).hexdigest()


def test_recipe_text_is_verbatim_and_parsed_quantities_are_unverified(src):
    rec = src[ref(9002)]
    assert rec.recipe_text == "300g SYNTHETIC grain, 2 Tomatoes, Salt."
    items = rec.parsed_items
    assert (items[0].quantity, items[0].unit, items[0].verification) == (300.0, "g", "unverified")
    assert items[1].quantity is None and items[1].issue == "number without a unit"
    assert items[2].issue == "no quantity" and rec.missing_quantities == ("2 Tomatoes", "Salt.")


def test_engine_view_stays_five_nutrients(src):
    eng = src[ref(9003)].engine_nutrients()
    assert set(eng) == set(NUTRIENT_KEYS) and len(NUTRIENT_KEYS) == 5
    assert eng["carbohydrate_g"].state == "below_limit" and eng["carbohydrate_g"].limit == 0.5


def test_a_different_file_is_refused(tmp_path):
    p = tmp_path / "x.json"
    p.write_text(json.dumps(DOC), encoding="utf-8")
    with pytest.raises(SourceError):
        load_bfct_source(p)


# ---------------------------------------------------------------------------------------------- review layer
def test_lifecycle_never_skips_and_needs_complete_reviews(src):
    rec = src[ref(9001)]
    rv = cr.imported_review(rec, "synthetic_test")
    with pytest.raises(cr.ReviewRefused):
        cr.transition(rv, "approved", by=R, at=T, record=rec)                  # no shortcut
    rv = cr.transition(rv, "needs_review", by=R, at=T, record=rec)
    with pytest.raises(cr.ReviewRefused) as e:
        cr.transition(rv, "reviewed", by=R, at=T, record=rec)                  # nothing decided yet
    assert "allergens_unreviewed" in str(e.value) and "no_serving_definition" in str(e.value)
    done = approve(complete_review(rec), rec)
    assert done.status == "approved" and done.approved.decided_by == R and done.version == 4
    assert [h.to_status for h in done.history] == ["needs_review", "reviewed", "approved"]
    with pytest.raises(cr.ReviewRefused):
        cr.transition(done, "rejected", by=R, at=T, record=rec, reason="x")    # approved is final for a version
    with pytest.raises(cr.ReviewRefused):
        cr.transition(rv, "rejected", by=R, at=T, record=rec)                  # a reason is required
    rej = cr.transition(rv, "rejected", by=R, at=T, record=rec, reason="SYNTHETIC: wrong record")
    assert rej.rejection.evidence == "SYNTHETIC: wrong record"


def test_no_reviewer_is_invented_for_production(src):
    rec = src[ref(9001)]
    rv = cr.imported_review(rec, "production")
    with pytest.raises(cr.ReviewRefused):
        cr.transition(rv, "needs_review", by="dr-someone", at=T, record=rec)   # registry is empty
    with pytest.raises(cr.ReviewRefused):
        cr.transition(rv, "needs_review", by=R, at=T, record=rec)              # test reviewer on production data
    assert cr.CATALOGUE_REVIEWERS == {}
    ok = cr.transition(rv, "needs_review", by="dr-registered", at=T, record=rec,
                       reviewers={"dr-registered": "SYNTHETIC registry passed by the test"})
    assert ok.status == "needs_review"


def test_allergen_reviews_use_the_r1_scale_and_are_fail_closed():
    # cross-check with the separate DMS meal-recommendation module; skipped when it is not installed (GMP-only package)
    r1 = pytest.importorskip("dms_ml.recommend.allergens")
    vocab = json.loads((r1.Path(r1.__file__).parent / "allergen_vocabulary.json").read_text(encoding="utf-8"))
    assert tuple(c["code"] for c in vocab["allergens"]) == cr.ALLERGEN_CODES               # same 14 codes, order
    assert set(cr.AllergenValue.__args__) == {v.value for v in r1.AllergenPresence}         # same R1 scale
    with pytest.raises(ValidationError):
        cr.AllergenReview(status="reviewed", values={"milk": "does_not_contain"}, record=D())   # all 14 needed
    with pytest.raises(ValidationError):
        cr.AllergenReview(status="unreviewed", values={"milk": "contains"})                     # unknown != none
    review = cr.AllergenReview(status="reviewed", record=D(), values={**ALL_CLEAR, "milk": "may_contain",
                                                                      "soybeans": "contains_exempt_derivative"})
    assert review.blocking == ("soybeans", "milk")


# ------------------------------------------------------------------------------------------------- builder
def test_only_approved_complete_foods_are_published_with_reasons(src):
    rev_9001, = approved(src, 9001)
    pending = cr.transition(complete_review(src[ref(9004)]), "needs_review", by=R, at=T, record=src[ref(9004)])
    r = build(src, [rev_9001, pending])
    assert r.published_foods == (ref(9001),)
    assert reasons(r, ref(9004)) == ("review_not_approved:needs_review",)
    assert reasons(r, ref(9002)) == ("no_review",) and reasons(r, ref(9003)) == ("no_review",)
    snap = r.catalogue.foods[ref(9001)]
    assert snap.nutrients == src[ref(9001)].engine_nutrients() and snap.basis_status == "confirmed"
    assert snap.allergen_data == "reviewed" and snap.contains_allergens == ()
    assert catalogue_check.check_published(r.catalogue, r.registry, src, [rev_9001, pending], []) == []


def test_ambiguous_basis_flags_required_nutrients_and_source_status_block_publication(src):
    unresolved = complete_review(src[ref(9002)], basis=cr.BasisReview())
    probs = cr.food_review_problems(unresolved, src[ref(9002)])
    assert "basis_ambiguous_unresolved" in probs
    flagged = complete_review(src[ref(9003)])
    probs = cr.food_review_problems(flagged, src[ref(9003)])
    assert {"source_needs_manual_review_not_accepted", "quality_flag_not_accepted:high:IMPLAUSIBLE_VALUE:energy_kcal",
            "required_nutrient_not_reported:carbohydrate_g"} <= set(probs)
    accepted = flagged.model_copy(update={"nutrition": cr.NutritionReview(
        status="accepted", accept_review_status=True, accepted_flags=("high:IMPLAUSIBLE_VALUE:energy_kcal",),
        record=D())})
    assert cr.food_review_problems(accepted, src[ref(9003)]) == ["required_nutrient_not_reported:carbohydrate_g"]
    wrong_unit = complete_review(src[ref(9001)], serving_unit="ml")
    assert "serving_unit_differs_from_basis:std" in cr.food_review_problems(wrong_unit, src[ref(9001)])


def test_a_changed_source_invalidates_the_review(src):
    rev, = approved(src, 9001)
    doc = copy.deepcopy(DOC)
    doc["foods"][0]["nutrients"]["energy_kcal"] = 131.0
    changed = source_records(doc)
    r = build(changed, [rev])
    assert "source_changed_since_review" in reasons(r, ref(9001)) and r.catalogue is None


def test_allergen_results_are_published_fail_closed(src):
    rv = approve(complete_review(src[ref(9001)], allergens={**ALL_CLEAR, "cereals_containing_gluten": "may_contain"}),
                 src[ref(9001)])
    r = build(src, [rv])
    assert r.catalogue.foods[ref(9001)].contains_allergens == ("cereals_containing_gluten",)


def test_the_catalogue_stays_empty_without_approvals(src):
    r = build(src, [], [recipe()])
    assert r.catalogue is None and r.registry is None and r.published_templates == ()
    assert {x.item for x in r.exclusions} == {ref(9001), ref(9002), ref(9003), ref(9004), "RCP-0001"}
    assert catalogue_check.check_published(None, None, src, [], []) == []


# --------------------------------------------------------------------------------------- recipes and snacks
@pytest.fixture
def pub(src):
    return approved(src, 9001, 9002, 9004)


def test_an_analysed_dish_recipe_with_a_side_is_published_as_an_engine_template(src, pub):
    d = recipe(comps=(RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=250, unit="g",
                                      quantity_source="SYNTHETIC"),
                      RecipeComponent(component_id="c2", food_ref=ref(9004), role="side", quantity=60, unit="g",
                                      quantity_source="SYNTHETIC")), name_ar="وصفة تجريبية")
    r = build(src, pub, [d])
    t = r.registry.templates[0]
    assert t.template_id == "MT-RCP-0001" and [c.reference_amount for c in t.components] == [250, 60]
    assert t.approval == "test_only" and t.review.reviewed_by == R and t.name_ar == "وصفة تجريبية"
    assert template_problems(t, r.catalogue) == []
    fits = portions.fit_template_variants(t, {}, _rules(), r.catalogue, limit=1)
    assert fits and fits[0][3]["energy_kcal"].exact                            # the engine can portion it
    assert catalogue_check.check_published(r.catalogue, r.registry, src, pub, [d]) == []


def _rules():
    from dms_ml.meal_plan.policy import PortionRules
    return PortionRules(min_scale=0.5, max_scale=1.5, scale_step=0.1, amount_step=5, min_adjustment=0.5,
                        max_adjustment=1.5)


def test_a_calculated_recipe_divides_the_documented_batch_by_its_servings(src, pub):
    d = recipe(method="calculated_from_ingredients",
               comps=(RecipeComponent(component_id="c1", food_ref=ref(9001), role="ingredient", quantity=600, unit="g",
                                      quantity_source="SYNTHETIC"),
                      RecipeComponent(component_id="c2", food_ref=ref(9004), role="ingredient", quantity=100,
                                      unit="g", quantity_source="SYNTHETIC")))
    r = build(src, pub, [d])
    assert [c.reference_amount for c in r.registry.templates[0].components] == [150.0, 25.0]
    assert catalogue_check.check_published(r.catalogue, r.registry, src, pub, [d]) == []


@pytest.mark.parametrize("comps,expected", [
    ((RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=None, unit="g"),),
     "quantity_missing:c1"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=1, unit="cup"),),
     "unit_unsupported:c1:cup"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=250, unit="ml"),),
     "unit_differs_from_basis:c1"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=250, unit="g"),
      RecipeComponent(component_id="c2", food_ref=ref(9001), role="ingredient", quantity=75, unit="g")),
     "double_counting_or_missing_dish"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9002), role="dish", quantity=250, unit="g"),
      RecipeComponent(component_id="c2", food_ref=ref(9002), role="side", quantity=50, unit="g")),
     f"duplicate_food:{ref(9002)}"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9003), role="dish", quantity=250, unit="g"),),
     f"food_not_published:{ref(9003)}"),
    ((RecipeComponent(component_id="c1", food_ref=ref(9999), role="dish", quantity=250, unit="g"),),
     f"food_not_in_source:{ref(9999)}"),
])
def test_invalid_recipes_are_excluded_with_the_reason(src, pub, comps, expected):
    r = build(src, pub, [recipe(comps=comps)])
    assert expected in reasons(r, "RCP-0001") and r.published_templates == ()


def test_unlinked_ingredients_missing_servings_and_unapproved_definitions_are_excluded(src, pub):
    r = build(src, pub, [recipe(unlinked_ingredients=("salt",)), recipe("RCP-0002", serving=NO_SERVING),
                         recipe("RCP-0003", status="needs_review"),
                         recipe("RCP-0004", method="calculated_from_ingredients",
                                comps=(RecipeComponent(component_id="c1", food_ref=ref(9001), role="ingredient",
                                                       quantity=600, unit="g"),),
                                serving=RecipeServing(definition="as_served_amount", label_en="x", source="x",
                                                      record=D()))])
    assert "unlinked_ingredients:salt" in reasons(r, "RCP-0001")
    assert "serving_missing" in reasons(r, "RCP-0002")
    assert "not_approved:needs_review" in reasons(r, "RCP-0003")
    assert any(x.startswith("serving_incomplete") for x in reasons(r, "RCP-0004"))


def test_snacks_single_food_and_combination(src, pub):
    single = recipe("SNK-0001", method="single_food",
                    comps=(RecipeComponent(component_id="c1", food_ref=ref(9004), role="food", quantity=30, unit="g"),))
    combo = recipe("SNK-0002", method="food_combination",
                   comps=(RecipeComponent(component_id="c1", food_ref=ref(9004), role="food", quantity=30, unit="g"),
                          RecipeComponent(component_id="c2", food_ref=ref(9001), role="food", quantity=80, unit="g")))
    r = build(src, pub, [single, combo])
    assert r.published_templates == ("MT-SNK-0001", "MT-SNK-0002")
    assert all(t.meal_types == ("snack",) for t in r.registry.templates)
    with pytest.raises(ValidationError):
        recipe("SNK-0003", method="calculated_from_ingredients")              # snacks: food / combination / dish


def test_synthetic_ing_identifiers_from_the_79_dish_catalogue_are_never_food_references():
    with pytest.raises(ValidationError):
        RecipeComponent(component_id="c1", food_ref="ING001", role="ingredient", quantity=100, unit="g")


def test_production_publication_needs_registered_reviewers(src):
    rec = src[ref(9001)]
    rv = complete_review(rec).model_copy(update={"data_use": "production"})
    assert any(p.startswith("reviewer_not_permitted") for p in cr.food_review_problems(rv, rec))
    r = build(src, [rv], use="production")
    assert r.catalogue is None


# ------------------------------------------------------------------------------------------ independent check
def test_the_independent_checker_detects_tampering(src, pub):
    d = recipe()
    r = build(src, pub, [d])
    cat, reg = r.catalogue, r.registry
    food = cat.foods[ref(9001)]
    bad_food = food.model_copy(update={"nutrients": {**food.nutrients, "energy_kcal": food.nutrients["carbohydrate_g"]},
                                       "contains_allergens": ()})
    bad_cat = cat.model_copy(update={"foods": {**cat.foods, ref(9001): bad_food}})
    assert any(p.startswith("C3") for p in catalogue_check.check_published(bad_cat, reg, src, pub, [d]))
    t = reg.templates[0]
    bad_t = t.model_copy(update={"components": (t.components[0].model_copy(update={"reference_amount": 400.0}),)})
    bad_reg = reg.model_copy(update={"templates": (bad_t,)})
    assert any(p.startswith("C7") for p in catalogue_check.check_published(cat, bad_reg, src, pub, [d]))
    assert any(p.startswith("C6") for p in catalogue_check.check_published(cat, reg, src, pub, []))  # no definition
    unreviewed = [x for x in pub if x.food_ref != ref(9001)]
    assert any(p.startswith("C1") for p in catalogue_check.check_published(cat, reg, src, unreviewed, [d]))


# ----------------------------------------------------------------------------------- substitution reviewers
def test_approved_substitutions_name_their_reviewer_and_old_registries_keep_their_hash():
    import meal_plan_fixtures as fx
    base = dict(rule_id="SUB-RICE-BROWN", from_food_ref=ref(9001), to_food_ref=ref(9004), amount_ratio=1.0,
                meal_types=("lunch",), data_use="production", source="SYNTHETIC")
    with pytest.raises(ValidationError):
        SubstitutionRule(**base, approval="approved")                          # no named reviewer
    ok = SubstitutionRule(**base, approval="approved",
                          review=ReviewRecord(status="reviewed", reviewed_by="dr-named", reviewed_at=T.isoformat()))
    assert ok.model_dump()["review"]["reviewed_by"] == "dr-named"
    pending = SubstitutionRule(**base, approval="pending")
    assert "review" not in pending.model_dump()                                 # unchanged serialisation
    assert fx.registry().sha256 == "a17fa6daf157ac478e8f61f67850231bca55cc137dbc0f2426d5de9f6ece99fa"


def test_substitutions_are_published_only_between_published_foods_with_permitted_reviewers(src, pub):
    sub = SubstitutionRule(rule_id="SUB-T-SWAP", from_food_ref=ref(9001), to_food_ref=ref(9004), amount_ratio=1.0,
                           meal_types=("lunch",), approval="test_only", data_use="synthetic_test", source="SYNTHETIC",
                           review=ReviewRecord(status="synthetic_test", reviewed_by=R))
    to_unpublished = sub.model_copy(update={"rule_id": "SUB-T-SWAP2", "to_food_ref": ref(9003)})
    r = build(src, pub, [], [sub, to_unpublished])
    assert [s.rule_id for s in r.registry.substitutions] == ["SUB-T-SWAP"]
    assert f"food_not_published:{ref(9003)}" in reasons(r, "SUB-T-SWAP2")


# ----------------------------------------------------------------------------------------- real BFCT (read only)
@pytest.mark.skipif(not BFCT, reason="set DMS_BAHRAIN_FCT_PATH to the frozen BFCT file")
def test_real_bfct_source_layer_is_lossless_and_matches_the_existing_six_nutrient_path():
    from dms_ml.food_data.bahrain_fct import PINNED_SHA256, load_bahrain_fct
    from dms_ml.meal_plan.catalogue_build import bahrain_food_snapshots
    before = hashlib.sha256(open(BFCT, "rb").read()).hexdigest()
    src = load_bfct_source(BFCT)
    raw = {f"bahrain_fct:{f['food_id']}": f for f in json.load(open(BFCT, encoding="utf-8"))["foods"]}
    assert PINNED_SHA256 == BFCT_PINNED_SHA256 == before and len(src) == 196
    assert all(src[r].raw() == raw[r] and len(src[r].nutrients) == 38 for r in src)
    snaps = bahrain_food_snapshots(load_bahrain_fct(BFCT))
    assert all(src[r].engine_nutrients() == snaps[r].nutrients for r in src)          # backward compatible
    assert sum(r.basis_ambiguous for r in src.values()) == 83
    assert hashlib.sha256(open(BFCT, "rb").read()).hexdigest() == before               # never written


@pytest.mark.skipif(not BFCT, reason="set DMS_BAHRAIN_FCT_PATH to the frozen BFCT file")
def test_real_bfct_worksheet_and_coverage(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("ws", os.path.join(os.path.dirname(__file__), "..", "scripts",
                                                                      "catalogue_review_worksheet.py"))
    ws = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ws)
    assert ws.main(["--bfct", BFCT, "--out", str(tmp_path)]) == 0
    sheet = json.loads((tmp_path / "bfct_review_worksheet.json").read_text(encoding="utf-8"))
    assert len(sheet["records"]) == 196
    raw = {f["food_id"]: f for f in json.load(open(BFCT, encoding="utf-8"))["foods"]}
    for e in sheet["records"]:
        r = raw[e["food_id"]]["recipe_ingredients"]
        assert e["recipe_text_verbatim"] == (r["ingredients_as_printed"] if r else None)
        assert all(line["verification"] == "unverified" for line in e["recipe_lines"])
    cov = json.loads((tmp_path / "catalogue_coverage.json").read_text(encoding="utf-8"))
    assert cov["published_records"] == 0 and cov["exclusion_reasons"] == {"no_review": 196}
    assert cov["records_requiring_measurement_basis_review"] == 83 and cov["records_without_arabic_name"] == 113
