"""Phase 3: USDA Foundation Foods source layer, food / template review and publishing with USDA records, the six meal
categories, the configurable slot-category mapping, optional main meals and category-aware 7/14/30/90-day generation.

SYNTHETIC reviews only ("test-" reviewers, data_use synthetic_test): they exercise the workflow and are NOT clinical
approvals. The USDA values are the real published Foundation Foods values (pinned file in data/usda_foundation).
"""
from __future__ import annotations

import json
from datetime import date

import pytest
from pydantic import ValidationError

import gmp_usda_demo as demo
import meal_plan_fixtures as fx
from test_food_catalogue import ALL_CLEAR, D, R, T, approve, complete_review
from dms_ml.meal_plan import catalogue_review as cr
from dms_ml.meal_plan.assessment import APPROVED_SLOT_CATEGORY_MAPPING, slot_configuration_for
from dms_ml.meal_plan.catalogue_check import check_published
from dms_ml.meal_plan.catalogue_publish import publish
from dms_ml.meal_plan.catalogue_recipes import RecipeComponent, RecipeDefinition, RecipeServing
from dms_ml.meal_plan.catalogue_source_usda import (CALCULATED, KNOWN_ESTIMATED, MEASURED, USDA_FOUNDATION_PATH,
                                                    USDA_FOUNDATION_SHA256, UsdaSourceError,
                                                    load_usda_foundation_source, value_basis)
from dms_ml.meal_plan.contracts import (CategoryAssignment, GenerationRefusal, MealPlan, SlotCategoryMapping,
                                        SlotConfiguration, SlotSpec, make_snapshot)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.templates import MealTemplate, ReviewRecord, TemplateComponent, TemplateRegistry, fits_slot
from dms_ml.meal_plan.validator import verify_meal_plan

ROOT = USDA_FOUNDATION_PATH.parents[2]


@pytest.fixture(scope="module")
def usda():
    return load_usda_foundation_source()


# ===================================================================================== USDA source layer
def test_pinned_source_loads_all_foundation_records(usda):
    assert len(usda) == 424
    assert all(ref == f"usda_fdc:{rec.food_id}" for ref, rec in usda.items())


def test_a_changed_source_file_is_refused(tmp_path):
    with pytest.raises(UsdaSourceError):
        load_usda_foundation_source(expected_sha256="0" * 64)
    doc = json.loads(USDA_FOUNDATION_PATH.read_text(encoding="utf-8"))
    doc["foods"][0]["values"][0]["amount"] = 999.0                    # one value changed
    bad = tmp_path / "changed.json"
    bad.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(UsdaSourceError):
        load_usda_foundation_source(bad)


def test_the_pin_is_independent_of_line_endings_and_formatting(tmp_path):
    doc = json.loads(USDA_FOUNDATION_PATH.read_text(encoding="utf-8"))
    other = tmp_path / "reformatted.json"
    other.write_bytes(json.dumps(doc, indent=4).replace("\n", "\r\n").encode("utf-8"))
    assert len(load_usda_foundation_source(other, expected_sha256=USDA_FOUNDATION_SHA256)) == 424


def test_published_values_are_kept_exactly_with_source_identity(usda):
    egg = usda["usda_fdc:748967"]
    assert egg.name_en == "Eggs, Grade A, Large, egg whole"
    en = egg.engine_nutrients()
    assert (en["energy_kcal"].value, en["carbohydrate_g"].value) == (148.0, 0.96)
    assert egg.engine_sources["energy_kcal"].nutrient_number == "208"
    assert egg.raw()["fdc_id"] == 748967 and egg.raw()["values"]            # every published value is in the record
    assert {v.nutrient_number for v in egg.values} >= {"208", "205", "203", "204"}


def test_missing_values_stay_missing_never_zero(usda):
    cheddar = usda["usda_fdc:328637"]
    assert not any(v.nutrient_number == "291" for v in cheddar.values)       # USDA publishes no fibre for cheddar
    fib = cheddar.engine_nutrients()["fiber_g"]
    assert fib.state == "not_reported" and fib.value is None


def test_negative_published_values_are_kept_but_never_used_or_zeroed(usda):
    chicken = usda["usda_fdc:2727569"]
    raw = [v for v in chicken.raw()["values"] if v["nutrient_number"] == "205"]
    assert raw and raw[0]["amount"] < 0                                       # as USDA published it
    carb = chicken.engine_nutrients()["carbohydrate_g"]
    assert carb.state == "not_reported" and carb.value is None
    assert "medium:USDA_NEGATIVE_PUBLISHED_VALUE_205:carbohydrate_g" in chicken.quality_flags


def test_value_basis_distinguishes_measured_calculated_and_estimated(usda):
    assert value_basis("A") == "measured" and value_basis("NC") == "calculated"
    assert value_basis("Z") == "estimated" and value_basis("BFZN") == "estimated"
    assert value_basis(None) == "not_stated" and value_basis("XYZ") == "not_stated"
    assert len(MEASURED | CALCULATED | KNOWN_ESTIMATED) == 64                 # every code of USDA's published table
    assert not (MEASURED & CALCULATED) and not (MEASURED & KNOWN_ESTIMATED) and not (CALCULATED & KNOWN_ESTIMATED)


def test_alternative_energy_and_estimated_values_need_explicit_acceptance(usda):
    bread = usda["usda_fdc:2758994"]
    assert bread.engine_sources["energy_kcal"].nutrient_number == "957"       # USDA publishes no nutrient 208 here
    assert "medium:USDA_ALTERNATIVE_NUTRIENT_957:energy_kcal" in bread.quality_flags
    assert "info:USDA_CALCULATED_NC:carbohydrate_g" in bread.quality_flags   # calculated = visible, standard
    for rec in usda.values():
        for key, src in rec.engine_sources.items():
            if src.basis in ("estimated", "not_stated"):
                assert any(f.startswith("medium:") and f.endswith(f":{key}") for f in rec.quality_flags)


def test_every_record_records_its_source_decision_and_bahrain_is_excluded(usda):
    for rec in usda.values():
        d = rec.source_decision
        assert d["source"] == "usda_fdc_foundation"
        assert "excluded" in d["bahrain_fct"] and "no cross-source" in d["matching"]
        assert "NOT a verified match" in d["regional_use"]
    assert all(rec.source == "usda_fdc" for rec in usda.values())


# ===================================================================================== review and publishing
def test_an_imported_usda_review_decides_nothing_and_cannot_be_approved(usda):
    rec = usda["usda_fdc:2758994"]
    rv = cr.imported_review(rec, "production")
    problems = cr.food_review_problems(rv, rec)
    assert {"allergens_unreviewed", "dietary_unreviewed", "no_serving_definition", "nutrition_review_missing"} <= \
        set(problems)
    with pytest.raises(cr.ReviewRefused):                       # nobody is registered: no production decision
        cr.transition(rv, "needs_review", by="gmp-doctor", at=T, record=rec)


def test_medium_flags_block_approval_until_the_reviewer_accepts_them(usda):
    rec = usda["usda_fdc:2758994"]
    rv = complete_review(rec)
    assert "quality_flag_not_accepted:medium:USDA_ALTERNATIVE_NUTRIENT_957:energy_kcal" in \
        cr.food_review_problems(rv, rec)
    accepted = complete_review(rec, flags=tuple(f for f in rec.quality_flags if f.startswith("medium")))
    assert cr.food_review_problems(accepted, rec) == []


def _usda_meal_definition(foods, **kw):
    comps = tuple(RecipeComponent(component_id=f"c{n}", food_ref=ref, role="ingredient", quantity=q, unit="g",
                                  quantity_source="SYNTHETIC")
                  for n, (ref, q) in enumerate(foods, 1))
    base = dict(recipe_id="RCP-0901", version="1.0.0", kind="recipe", data_use="synthetic_test",
                name_en="SYNTHETIC egg and bread", meal_types=("breakfast", "lunch"),
                categories=(CategoryAssignment(category="breakfast", reason="SYNTHETIC reason for breakfast",
                                               status="synthetic_test", reviewed_by=R, reviewed_at=T.isoformat()),
                            CategoryAssignment(category="lunch", reason="SYNTHETIC reason for lunch",
                                               status="synthetic_test", reviewed_by=R, reviewed_at=T.isoformat())),
                composition_method="calculated_from_ingredients", components=comps,
                serving=RecipeServing(definition="fraction_of_batch", servings_per_batch=1, label_en="SYNTHETIC",
                                      source="SYNTHETIC", record=D()),
                sources=("SYNTHETIC",), status="approved", reviewed=D(), approved=D())
    base.update(kw)
    return RecipeDefinition(**base)


def test_reviewed_usda_foods_and_a_categorised_template_publish_and_pass_the_independent_check(usda):
    refs = ["usda_fdc:748967", "usda_fdc:2758994"]
    src = {r: usda[r] for r in refs}
    reviews = [approve(complete_review(src[r], allergens={**ALL_CLEAR, "eggs": "contains"} if r.endswith("748967")
                                       else {**ALL_CLEAR, "cereals_containing_gluten": "contains"},
                                       flags=tuple(f for f in src[r].quality_flags if f.startswith("medium"))), src[r])
               for r in refs]
    d = _usda_meal_definition([(refs[0], 100.6), (refs[1], 56)])
    res = publish(src, reviews, [d], catalogue_id="test-usda", registry_id="test-usda-registry", version="1.0.0",
                  data_use="synthetic_test")
    assert res.catalogue is not None and set(res.catalogue.foods) == set(refs)
    assert {s.source for s in res.catalogue.sources} == {"usda_fdc"}          # Bahrain is never declared
    t = res.registry.template("MT-RCP-0901")
    assert {c.category for c in t.categories} == {"breakfast", "lunch"}
    assert res.catalogue.foods[refs[0]].contains_allergens == ("eggs",)
    assert check_published(res.catalogue, res.registry, src, reviews, [d]) == []


def test_production_definitions_need_reviewed_categories(usda):
    src = {"usda_fdc:748967": usda["usda_fdc:748967"]}
    proposed = (CategoryAssignment(category="breakfast", reason="Proposed draft category reason", status="proposed"),)
    d = _usda_meal_definition([("usda_fdc:748967", 100)], data_use="production", meal_types=("breakfast",),
                              categories=proposed)
    res = publish(src, [], [d], catalogue_id="c", registry_id="r", version="1.0.0", data_use="production")
    assert res.registry is None or not res.registry.templates
    none = _usda_meal_definition([("usda_fdc:748967", 100)], data_use="production", meal_types=("breakfast",),
                                 categories=())
    from dms_ml.meal_plan.catalogue_publish import _definition_problems
    assert "category_not_reviewed:breakfast" in _definition_problems(d, {}, src, "production", None)
    assert "categories_missing" in _definition_problems(none, {}, src, "production", None)


def test_the_draft_package_is_complete_traceable_and_nothing_is_approved(usda):
    defs = [RecipeDefinition.model_validate(x) for x in
            json.loads((ROOT / "data" / "phase3_drafts" / "template_definitions_draft.json").read_text("utf-8"))]
    reviews = [cr.FoodReview.model_validate(x) for x in
               json.loads((ROOT / "data" / "phase3_drafts" / "food_reviews_draft.json").read_text("utf-8"))]
    assert len(defs) >= 18 and {c.category for d in defs for c in d.categories} == \
        {"breakfast", "morning_snack", "lunch", "afternoon_snack", "dinner", "evening_snack"}
    assert any(len(d.categories) > 1 for d in defs)                             # multi-category drafts exist
    for d in defs:
        assert d.status == "needs_review" and d.approved is None and d.serving is None
        assert all(c.status == "proposed" and c.reviewed_by is None and len(c.reason) >= 10 for c in d.categories)
        assert all(c.food_ref in usda and c.quantity and c.unit == "g" and c.quantity_source for c in d.components)
        assert any("PROPOSED DRAFT" in s for s in d.sources)
    assert all(r.status == "imported" and r.approved is None and r.allergens.status == "unreviewed" for r in reviews)
    assert {c.food_ref for d in defs for c in d.components} == {r.food_ref for r in reviews}
    res = publish({r.food_ref: usda[r.food_ref] for r in reviews}, reviews, defs, catalogue_id="c", registry_id="r",
                  version="1.0.0", data_use="production")
    assert res.catalogue is None and res.registry is None                       # nothing publishable: nothing approved


# ===================================================================================== categories (contracts)
def test_category_assignment_records_reason_and_reviewer():
    with pytest.raises(ValidationError):
        CategoryAssignment(category="lunch", reason="short", status="proposed")
    with pytest.raises(ValidationError):
        CategoryAssignment(category="lunch", reason="A reviewed category needs its reviewer", status="reviewed")
    with pytest.raises(ValidationError):
        CategoryAssignment(category="lunch", reason="A proposed category has no reviewer", status="proposed",
                           reviewed_by="doctor")
    ok = CategoryAssignment(category="morning_snack", reason="Reviewed reason for the morning snack",
                            status="reviewed", reviewed_by="gmp-doctor", reviewed_at="2026-12-27T10:00:00Z")
    assert ok.reviewed_by == "gmp-doctor"


def _template(tid, meal_types, cats, approval="test_only", data_use="synthetic_test", status="synthetic_test"):
    return MealTemplate(template_id=tid, version="1.0.0", name_en="SYNTHETIC", meal_types=meal_types,
                        components=(TemplateComponent(component_id="c1", food_ref="usda_fdc:173424",
                                                      reference_amount=50, unit="g", scalable=True),),
                        review=ReviewRecord(status=status, reviewed_by="gmp-doctor" if status == "reviewed" else R,
                                            reviewed_at="2026-12-27"),
                        approval=approval, source="SYNTHETIC", data_use=data_use,
                        categories=tuple(CategoryAssignment(category=c, reason=f"SYNTHETIC reason {c}",
                                                            status="synthetic_test") for c in cats))


def test_template_categories_must_match_meal_types_and_approved_templates_need_reviewed_categories():
    assert _template("MT-X-000", ("snack",), ("morning_snack",)).categories     # the helper itself is valid
    reviewed = (CategoryAssignment(category="lunch", reason="Reviewed reason for lunch", status="reviewed",
                                   reviewed_by="gmp-doctor", reviewed_at="2026-12-27"),)
    approved = MealTemplate(**{**_template("MT-X-005", ("lunch",), ()).model_dump(), "approval": "approved",
                               "data_use": "production", "review": ReviewRecord(status="reviewed", reviewed_by="gmp-doctor",
                                                                                 reviewed_at="2026-12-27"),
                               "categories": reviewed})
    assert approved.categories[0].reviewed_by == "gmp-doctor"
    with pytest.raises(ValidationError):
        _template("MT-X-001", ("snack",), ("lunch",))
    with pytest.raises(ValidationError):                         # categories must cover every meal type
        _template("MT-X-002", ("breakfast", "lunch"), ("breakfast",))
    with pytest.raises(ValidationError):                         # approved + no categories
        _template("MT-X-003", ("lunch",), (), approval="approved", data_use="production", status="reviewed")
    legacy = _template("MT-X-004", ("lunch",), ())
    assert "categories" not in legacy.model_dump()                # templates before Phase 3: hash unchanged


def test_fits_slot_uses_the_category_when_both_sides_have_one():
    morning = _template("MT-X-010", ("snack",), ("morning_snack",))
    both = _template("MT-X-011", ("snack",), ("morning_snack", "afternoon_snack"))
    legacy = _template("MT-X-012", ("snack",), ())
    slot = lambda c: SlotSpec(slot_id="snack_3", meal_type="snack", order=6, category=c)
    assert not fits_slot(morning, slot("evening_snack"))
    assert fits_slot(morning, slot("morning_snack")) and fits_slot(both, slot("afternoon_snack"))
    assert fits_slot(legacy, slot("evening_snack"))               # legacy test templates: meal type only
    assert not fits_slot(morning, SlotSpec(slot_id="lunch", meal_type="lunch", order=3))


def test_the_slot_mapping_is_configurable_and_never_guessed():
    ts = fx.targets(4)
    cfg = slot_configuration_for(ts, APPROVED_SLOT_CATEGORY_MAPPING)
    assert {s.slot_id: s.category for s in cfg.slots} == {
        "breakfast": "breakfast", "snack_1": "morning_snack", "lunch": "lunch", "snack_2": "afternoon_snack",
        "dinner": "dinner", "snack_3": "evening_snack", "snack_4": "evening_snack"}
    other = SlotCategoryMapping(mapping_id="test-mapping", version="1.0.0", decided_by="SYNTHETIC test",
                                categories={**APPROVED_SLOT_CATEGORY_MAPPING.categories, "snack_1": "afternoon_snack"})
    assert slot_configuration_for(ts, other).slots[1].category == "afternoon_snack"
    partial = SlotCategoryMapping(mapping_id="test-mapping", version="1.0.0", decided_by="SYNTHETIC test",
                                  categories={"breakfast": "breakfast", "lunch": "lunch"})
    with pytest.raises(ValueError):
        slot_configuration_for(ts, partial)                       # dinner / snacks unmapped: refused
    with pytest.raises(ValidationError):
        SlotCategoryMapping(mapping_id="m", version="1.0.0", decided_by="x", categories={"lunch": "morning_snack"})
    assert all(s.category is None for s in slot_configuration_for(ts).slots)    # no mapping: behaviour as before


def test_breakfast_lunch_and_dinner_are_optional_in_the_approved_structure():
    ts = fx.targets(2, per_slot={"lunch": {"energy_kcal": fx.R(350, 650), "carbohydrate_g": fx.R(30, 70)},
                                 "snack_2": {"energy_kcal": fx.R(60, 250), "carbohydrate_g": fx.R(5, 35)}})
    cfg = slot_configuration_for(ts, APPROVED_SLOT_CATEGORY_MAPPING)
    assert [(s.slot_id, s.category) for s in cfg.slots] == [("lunch", "lunch"), ("snack_2", "afternoon_snack")]
    with pytest.raises(ValidationError):
        SlotConfiguration(configuration_id="x", version="1.0.0", slots=())


# ===================================================================================== category-aware generation
MORNING_ONLY, EVENING_ONLY = set(), set()


def _categorised_registry(drop_evening=False):
    """The demo test registry (USDA SR Legacy test-only templates) with SYNTHETIC categories: main meals keep their
    meal type; snacks are split into morning-only, evening-only and morning+afternoon templates."""
    templates = []
    snacks = sorted(t.template_id for t in demo.registry().templates if t.meal_types == ("snack",))
    for t in demo.registry().templates:
        if t.meal_types == ("snack",):
            i = snacks.index(t.template_id)
            cats = ("morning_snack",) if i % 3 == 0 else ("evening_snack",) if i % 3 == 1 else \
                ("morning_snack", "afternoon_snack")
            (MORNING_ONLY if cats == ("morning_snack",) else EVENING_ONLY if cats == ("evening_snack",) else set()
             ).add(t.template_id)
            if drop_evening and "evening_snack" in cats:
                continue
        else:
            cats = t.meal_types
        templates.append(t.model_copy(update={"categories": tuple(
            CategoryAssignment(category=c, reason=f"SYNTHETIC test category {c}", status="synthetic_test")
            for c in cats)}))
    return TemplateRegistry(registry_id="test-categorised", version="1.0.0", data_use="synthetic_test",
                            templates=tuple(templates))


def _plan(duration, per_slot, registry=None):
    ts = fx.targets(4, per_slot=per_slot, daily={"energy_kcal": fx.R(200, 3000), "carbohydrate_g": fx.R(20, 400)})
    cfg = slot_configuration_for(ts, APPROVED_SLOT_CATEGORY_MAPPING)
    req = fx.request(duration, request_id=f"test-p3-{duration:02d}-{len(per_slot)}", slot_configuration=cfg)
    snap = make_snapshot(fx.bundle(target_set=ts), request_id=req.request_id, created_at=fx.NOW)
    reg = registry or _categorised_registry()
    plan = generate_meal_plan(request=req, snapshot=snap, catalogue=demo.catalogue(), registry=reg,
                              policy=fx.policy(), now=fx.NOW, plan_id=f"mp-p3-{duration}")
    return req, snap, reg, plan


SNACK = {"energy_kcal": fx.R(55, 160), "carbohydrate_g": fx.R(4, 30)}
MAIN = demo.TARGETS["standard"]["per_slot"]


@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_generation_respects_slot_categories_on_every_day(duration):
    per_slot = {"breakfast": MAIN["breakfast"], "snack_1": SNACK, "lunch": MAIN["lunch"], "dinner": MAIN["dinner"],
                "snack_3": SNACK}
    req, snap, reg, plan = _plan(duration, per_slot)
    assert isinstance(plan, MealPlan), getattr(plan, "reasons", plan)
    assert len(plan.days) == duration
    for day in plan.days:
        cats = {s.slot_id: s.category for s in day.slots}
        assert cats == {"breakfast": "breakfast", "snack_1": "morning_snack", "lunch": "lunch", "dinner": "dinner",
                        "snack_3": "evening_snack"}
        by_slot = {s.slot_id: s.meal for s in day.slots}
        for sid, bad in (("snack_1", EVENING_ONLY), ("snack_3", MORNING_ONLY)):
            m = by_slot[sid]
            if m.origin == "new":
                assert m.template.template_id not in bad
    report = verify_meal_plan(plan, request=req, snapshot=snap, catalogue=demo.catalogue(), registry=reg,
                              policy=fx.policy(), validated_at=fx.NOW)
    assert report.passed, report.failed


@pytest.mark.parametrize("duration", [7, 14, 30, 90])
def test_a_structure_without_breakfast_and_dinner_is_planned_as_approved(duration):
    req, snap, reg, plan = _plan(duration, {"lunch": MAIN["lunch"], "snack_2": SNACK})
    assert isinstance(plan, MealPlan), getattr(plan, "reasons", plan)
    assert all([(s.slot_id, s.category) for s in d.slots] == [("lunch", "lunch"), ("snack_2", "afternoon_snack")]
               for d in plan.days)


def test_a_slot_whose_category_no_template_has_is_refused_not_filled_with_another_category():
    reg = _categorised_registry(drop_evening=True)               # no evening-snack template at all
    _, _, _, plan = _plan(7, {"lunch": MAIN["lunch"], "snack_3": SNACK}, registry=reg)
    assert isinstance(plan, GenerationRefusal)
    assert any(r.code == "no_candidate_for_slot" for r in plan.reasons)
