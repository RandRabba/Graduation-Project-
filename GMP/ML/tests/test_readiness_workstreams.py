"""Production-readiness workstreams: allergen evidence, candidate catalogue, candidate templates / policy proposal and
the category-rule matrix. Uses the real pinned USDA Foundation source and the Phase 3 drafts; every approval used in
a test is SYNTHETIC ("test-" / synthetic_test) and none is written to a data file."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_readiness_packages as pkg  # noqa: E402
import meal_plan_fixtures as fx
from dms_ml.meal_plan.allergen_evidence import (ALLERGEN_GROUPS, AllergenEvidence, AllergenEvidenceSet,
                                                EvidenceMethod, EvidenceSource, blocking_groups, conflicts,
                                                evidence_problems, proposed_allergen_values, resolve)
from dms_ml.meal_plan.catalogue_candidate import build_candidate_catalogue, validate_candidate_catalogue
from dms_ml.meal_plan.catalogue_publish import publish
from dms_ml.meal_plan.category_rules import (CategoryRuleMatrix, MatrixEntry, MatrixNotApproved, candidate_matrix,
                                             evaluate, rule_set_from_matrix)
from dms_ml.meal_plan.policy import PolicyApproval, is_production_policy
from dms_ml.meal_plan.policy_proposal import PolicyNotReady, candidate_policy_proposal, to_generation_policy, undecided
from dms_ml.meal_plan.template_candidate import derived_allergens, validate_definitions
from dms_ml.meal_plan.templates import TemplateRegistry

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def built():
    return pkg.build()            # src, reviews, defs, es, cat, tv, proposal, matrix (validated inside)


# ================================================================================================ allergen evidence
def _set(evidence, *, method_approval="synthetic_test", source_approval="synthetic_test", cross=True,
         data_use="synthetic_test"):
    return AllergenEvidenceSet(
        evidence_set_id="test-evidence", version="1.0.0", data_use=data_use,
        sources=(EvidenceSource(source_id="test-label", name="SYNTHETIC label", licence="test",
                                authority="synthetic_test", supports=("present", "may_contain", "absent"),
                                limitations="SYNTHETIC test source", approval=source_approval),
                 EvidenceSource(source_id="test-other", name="SYNTHETIC second source", licence="test",
                                authority="synthetic_test", supports=("present", "absent"),
                                limitations="SYNTHETIC test source", approval=source_approval),
                 EvidenceSource(source_id="test-crowd", name="SYNTHETIC crowd", licence="test",
                                authority="crowdsourced", supports=("present", "may_contain", "absent"),
                                limitations="SYNTHETIC crowdsourced source")),
        methods=(EvidenceMethod(method_id="test-method", description="SYNTHETIC test method for statements",
                                statements=("present", "may_contain", "absent"), answers_cross_contact=cross,
                                approval=method_approval,
                                **({"approved_by": "test-approver", "approved_at": "2026-12-27"}
                                   if method_approval == "approved" else {})),),
        evidence=tuple(evidence))


def _ev(eid, group, status, *, food="usda_fdc:1", cross="excluded", source="test-label"):
    return AllergenEvidence(evidence_id=f"AE-T{eid.upper()}00", food_ref=food, allergen=group, status=status,
                            cross_contact=cross if status == "absent" else "not_assessed", source_id=source,
                            method_id="test-method", reference="SYNTHETIC reference", recorded_by="test",
                            recorded_at="2026-12-27")


def test_allergen_present_is_present_and_blocks():
    st = resolve("usda_fdc:1", _set([_ev("1", "milk", "present")]))
    assert st.groups["milk"].status == "present" and "milk" in blocking_groups(st)


def test_allergen_absent_needs_reliable_evidence_with_cross_contact_answered():
    ok = resolve("usda_fdc:1", _set([_ev("1", "milk", "absent")]))
    assert ok.groups["milk"].status == "absent" and "milk" not in blocking_groups(ok)
    not_assessed = resolve("usda_fdc:1", _set([_ev("1", "milk", "absent", cross="not_assessed")]))
    assert not_assessed.groups["milk"].status == "unknown"
    cannot_answer = resolve("usda_fdc:1", _set([_ev("1", "milk", "absent")], cross=False))
    assert cannot_answer.groups["milk"].status == "unknown"


def test_absence_from_a_candidate_or_unapproved_method_is_not_effective():
    prod = _set([_ev("1", "milk", "absent")], method_approval="candidate", source_approval="candidate",
                data_use="production")
    st = resolve("usda_fdc:1", prod)
    assert st.groups["milk"].status == "unknown" and st.groups["milk"].pending == ("AE-T100",)
    # a presence statement from the same candidate method IS effective (it can only exclude the food)
    prod2 = _set([_ev("2", "milk", "present")], method_approval="candidate", source_approval="candidate",
                 data_use="production")
    assert resolve("usda_fdc:1", prod2).groups["milk"].status == "present"


def test_unknown_allergen_information_stays_unknown_and_blocks():
    st = resolve("usda_fdc:1", _set([]))
    assert all(st.groups[g].status == "unknown" for g in ALLERGEN_GROUPS)
    assert blocking_groups(st) == ALLERGEN_GROUPS
    assert proposed_allergen_values(st) is None                       # never turned into "does not contain"


def test_conflicting_allergen_sources_are_a_conflict_and_block():
    es = _set([_ev("1", "sesame", "present", source="test-label"),
               _ev("2", "sesame", "absent", source="test-other")])
    st = resolve("usda_fdc:1", es)
    assert st.groups["sesame"].status == "conflict" and "sesame" in blocking_groups(st)
    assert conflicts(es) == [("usda_fdc:1", "sesame")]
    assert proposed_allergen_values(st) is None


def test_may_contain_blocks_and_is_kept_separate():
    st = resolve("usda_fdc:1", _set([_ev("1", "peanuts", "may_contain"),
                                     _ev("2", "milk", "absent", cross="possible")]))
    assert st.groups["peanuts"].status == "may_contain"
    assert st.groups["milk"].status == "may_contain"                  # possible cross-contact blocks


def test_proposed_values_only_when_every_group_is_resolved():
    ev = [_ev(str(i), g, "absent") for i, g in enumerate(ALLERGEN_GROUPS)]
    ev[2] = _ev("x", ALLERGEN_GROUPS[2], "present")
    vals = proposed_allergen_values(resolve("usda_fdc:1", _set(ev)))
    assert vals[ALLERGEN_GROUPS[2]] == "contains" and vals[ALLERGEN_GROUPS[0]] == "does_not_contain"
    assert proposed_allergen_values(resolve("usda_fdc:1", _set(ev[:-1]))) is None


def test_crowdsourced_or_definition_sources_are_never_evidence_of_absence():
    es = _set([_ev("1", "milk", "absent", source="test-crowd")])
    assert any("never evidence of absence" in p for p in evidence_problems(es))


def test_evidence_validation_catches_unknown_sources_foods_and_contradictions():
    es = _set([_ev("1", "milk", "present"), _ev("2", "milk", "absent"), _ev("3", "eggs", "present", food="x:9")])
    probs = evidence_problems(es, {"usda_fdc:1"})
    assert any("contradicts" in p for p in probs) and any("not in the catalogue" in p for p in probs)


def test_an_approved_evidence_set_cannot_rely_on_candidate_methods():
    data = _set([_ev("1", "milk", "present")], method_approval="candidate").model_dump()
    with pytest.raises(ValueError):
        AllergenEvidenceSet.model_validate({**data, "status": "approved"})


def test_the_candidate_evidence_file_is_reproducible_and_changes_nothing_in_production(built):
    import build_allergen_evidence_candidate as b
    es = b.build()
    on_disk = AllergenEvidenceSet.model_validate_json(pkg.EVIDENCE.read_text(encoding="utf-8"))
    assert es == on_disk and on_disk.status == "candidate" and on_disk.data_use == "production"
    assert all(m.approval == "candidate" for m in on_disk.methods)
    # today no food has an effective absence: all 39 stay blocked for allergic patients (fail safe)
    _, _, _, _, cat, *_ = built
    assert not any(f.allergens[g].status == "absent" for f in cat.foods for g in ALLERGEN_GROUPS)
    assert sum(1 for f in cat.foods if any(f.allergens[g].status == "present" for g in ALLERGEN_GROUPS)) == 15
    # processed / multi-ingredient foods carry no absence statement at all
    processed = [f.canonical_id for f in cat.foods if f.composition == "processed_or_multi_ingredient"]
    assert processed and not any(e.status == "absent" and e.food_ref in processed for e in on_disk.evidence)


# ================================================================================================ catalogue
def test_candidate_catalogue_is_complete_validated_and_never_production_usable(built):
    src, reviews, _, es, cat, *_ = built
    assert len(cat.foods) == 39 and validate_candidate_catalogue(cat, src, reviews, es) == []
    for f in cat.foods:
        assert set(f.nutrients) == {"energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g"}
        assert f.approval_status == "not_approved" and not f.production_usable
        for k, n in f.nutrients.items():
            if n.state != "reported":
                assert n.value is None and n.source_nutrient is None           # missing stays missing, never 0
    on_disk = json.loads(pkg.OUT["catalogue"].read_text(encoding="utf-8"))
    assert on_disk == json.loads(cat.model_dump_json())                        # artefact matches its sources


def test_catalogue_provenance_is_the_raw_usda_classification(built):
    src, *_rest = built
    cat = _rest[3]
    for f in cat.foods:
        for k, n in f.nutrients.items():
            raw = src[f.canonical_id].raw_engine_source(k)
            assert (None if n.source_nutrient is None else (n.source_nutrient, n.derivation_code, n.basis)) == raw


@pytest.mark.parametrize("tamper,expected", [
    ("duplicate", "duplicate canonical id"), ("unit", "unit"), ("missing_as_zero", "missing value carries"),
    ("provenance", "provenance"), ("approved", "approval status differs"), ("usable", "never production-usable"),
    ("allergen", "allergen status differs"), ("completeness", "does not describe the record"),
    ("negative", "negative value"), ("macros", "physically impossible"), ("alias", "names two foods")])
def test_catalogue_validation_detects_every_kind_of_problem(built, tamper, expected):
    src, reviews, _, es, cat, *_ = built
    idx = next(i for i, x in enumerate(cat.foods) if any(n.state != "reported" for n in x.nutrients.values())) \
        if tamper == "missing_as_zero" else 0
    f = cat.foods[idx]
    k = next(k for k, n in f.nutrients.items() if n.state != "reported") if tamper == "missing_as_zero" else \
        "energy_kcal"
    bad = {"duplicate": lambda: f,
           "unit": lambda: f.model_copy(update={"nutrients": {**f.nutrients, k: f.nutrients[k].model_copy(
               update={"unit": "KJ"})}}),
           "missing_as_zero": lambda: f.model_copy(update={"nutrients": {**f.nutrients, k: f.nutrients[k].model_copy(
               update={"value": 0.0})}}),
           "provenance": lambda: f.model_copy(update={"nutrients": {**f.nutrients, k: f.nutrients[k].model_copy(
               update={"basis": "measured" if f.nutrients[k].basis != "measured" else "estimated"})}}),
           "approved": lambda: f.model_copy(update={"approval_status": "approved"}),
           "usable": lambda: f.model_copy(update={"production_usable": True}),
           "allergen": lambda: f.model_copy(update={"allergens": {**f.allergens, "milk": f.allergens["milk"].model_copy(
               update={"status": "absent"})}}),
           "completeness": lambda: f.model_copy(update={"completeness": {**f.completeness, "household_measures": 99}}),
           "negative": lambda: f.model_copy(update={"nutrients": {**f.nutrients, "fiber_g": f.nutrients["fiber_g"].model_copy(
               update={"value": -1.0, "state": "reported"})}}),
           "macros": lambda: f.model_copy(update={"nutrients": {**f.nutrients, "carbohydrate_g": f.nutrients[
               "carbohydrate_g"].model_copy(update={"value": 150.0, "state": "reported"})}}),
           "alias": lambda: f.model_copy(update={"aliases": (f"{cat.foods[1].name_en} (en)",)})}[tamper]()
    foods = (*cat.foods, bad) if tamper == "duplicate" else (*cat.foods[:idx], bad, *cat.foods[idx + 1:])
    probs = validate_candidate_catalogue(cat.model_copy(update={"foods": foods}), src, reviews, es)
    assert any(expected in p for p in probs), probs


def test_unapproved_foods_are_never_published(built):
    src, reviews, defs, *_ = built
    res = publish({r.food_ref: src[r.food_ref] for r in reviews}, reviews, defs, catalogue_id="c", registry_id="r",
                  version="1.0.0", data_use="production")
    assert res.catalogue is None and res.registry is None
    assert {e.item for e in res.exclusions if e.kind == "food"} == {r.food_ref for r in reviews}


def test_estimated_values_are_flagged_not_approved(built):
    *_, cat, _tv, _p, _m = built
    flagged = [(f.canonical_id, k) for f in cat.foods for k, n in f.nutrients.items() if n.needs_acceptance]
    assert len(flagged) == 18                                                   # all D1 energy fallbacks
    assert all(f.approval_status == "not_approved" for f in cat.foods)


# ================================================================================================ templates / policy
def test_candidate_templates_cover_all_meal_types_and_validate(built):
    *_, tv, _p, _m = built
    assert tv["problems"] == 0 and tv["approved"] == 0 and not tv["duplicate_ids"]
    assert all(tv["coverage_by_meal_type"][m] > 0 for m in ("breakfast", "lunch", "dinner", "snack"))
    for t in tv["templates"]:
        assert t["scalable_components"] > 0 and t["approval"] == "not_approved"
        assert "definition status" in " ".join(t["review_items"])


def test_template_allergens_are_derived_fail_closed():
    assert derived_allergens(["absent", "absent"]) == "absent"
    assert derived_allergens(["absent", "unknown"]) == "unknown"
    assert derived_allergens(["absent", "present"]) == "present"
    assert derived_allergens(["may_contain", "absent"]) == "may_contain"
    assert derived_allergens(["present", "conflict"]) == "conflict"
    assert derived_allergens([]) == "unknown"


def test_a_template_with_any_allergen_ingredient_reports_it(built):
    *_, tv, _p, _m = built
    egg = next(t for t in tv["templates"] if t["recipe_id"] == "RCP-0101")       # boiled eggs with bread
    assert {"eggs", "cereals_containing_gluten"} <= set(egg["allergen_present"])


def test_unapproved_templates_are_rejected_by_the_engine(built):
    from dms_ml.meal_plan.templates import is_production_registry
    reg = TemplateRegistry(registry_id="r", version="1.0.0", data_use="production",
                           templates=(fx._t("MT-T-X", ["breakfast"], [("EGG", 100)]).model_copy(
                               update={"data_use": "production", "approval": "pending",
                                       "review": fx._t("MT-T-X", ["breakfast"], [("EGG", 100)]).review.model_copy(
                                           update={"status": "unreviewed", "reviewed_by": None})}),))
    assert reg.usable_templates() == () and not is_production_registry(reg)


def test_the_policy_proposal_decides_nothing_and_cannot_become_a_policy():
    p = candidate_policy_proposal()
    assert len(undecided(p)) == 22
    clinical = [i for i in p.items if i.kind != "technical"]
    assert all(i.value is None and i.status == "awaiting_decision" for i in clinical)
    with pytest.raises(PolicyNotReady):
        to_generation_policy(p)


def _decided(p, **over):
    base = fx.policy()
    values = {"portion.min_scale": 0.5, "portion.max_scale": 1.5, "portion.scale_step": 0.1, "portion.amount_step": 5,
              "portion.min_adjustment": 0.5, "portion.max_adjustment": 1.5, "variety.window_days": 7,
              "variety.max_uses_in_window": 3, "preservation.enabled": True,
              "preservation.accept_estimated_portions": False, "preservation.max_history_meals_per_type": 5,
              "eligible_diabetes_types": ["type2"], "required_patient_fields": [], "require_known_conditions": True,
              "condition_rules": {}, "require_known_medications": True, "medication_rule": "approved_no_rule_needed",
              "require_known_restrictions": True, "allow_ambiguous_basis": False, "max_candidates_per_slot": 8,
              "max_search_steps": 200000, "disclaimers": list(base.disclaimers)}       # SYNTHETIC test values
    items = tuple(i.model_copy(update={"value": values[i.setting], "status": "decided", "decided_by": "test-doctor",
                                       "decided_at": "2026-12-27"}) for i in p.items)
    return p.model_copy(update={"items": items, "data_use": "synthetic_test", **over})


def test_a_decided_but_unapproved_proposal_is_refused_and_an_approved_one_is_still_not_production():
    p = _decided(candidate_policy_proposal())
    with pytest.raises(PolicyNotReady, match="not approved"):
        to_generation_policy(p)
    ok = _decided(candidate_policy_proposal(), status="approved", approved_by="test-doctor", approved_at=NOW,
                  approval_reference="SYNTHETIC test approval")
    policy = to_generation_policy(ok)
    assert policy.portion.min_scale == 0.5 and policy.data_use == "synthetic_test"
    assert not is_production_policy(policy)                                     # never registered


def test_a_decided_item_must_name_its_decider():
    i = candidate_policy_proposal().items[0]
    with pytest.raises(ValueError):
        type(i).model_validate({**i.model_dump(), "value": 0.5, "status": "decided"})


# ================================================================================================ category matrix
def test_the_candidate_matrix_decides_nothing(built):
    *_, m = built
    assert sum(e.decision == "undecided" for e in m.entries) == 30
    assert sum(e.decision == "same_category" for e in m.entries) == 6
    assert {(e.slot_category, e.meal_category) for e in m.entries if e.review_priority == "high"} == {
        (a, b) for a in ("morning_snack", "afternoon_snack", "evening_snack")
        for b in ("morning_snack", "afternoon_snack", "evening_snack") if a != b}
    with pytest.raises(MatrixNotApproved):
        rule_set_from_matrix(m)


def test_an_approved_matrix_yields_rules_only_for_decided_pairs():
    m = candidate_matrix()
    entries = tuple(e.model_copy(update={"decision": "permitted", "reason": "SYNTHETIC test decision only"})
                    if (e.slot_category, e.meal_category) == ("morning_snack", "afternoon_snack") else
                    e.model_copy(update={"decision": "prohibited", "reason": "SYNTHETIC test decision only"})
                    if (e.slot_category, e.meal_category) == ("breakfast", "dinner") else e for e in m.entries)
    approved = CategoryRuleMatrix.model_validate({**m.model_dump(), "data_use": "synthetic_test", "status": "approved",
                                                  "entries": [e.model_dump() for e in entries],
                                                  "approval": PolicyApproval(status="synthetic_test",
                                                                             approved_by="test-doctor",
                                                                             approved_at=NOW,
                                                                             reference="SYNTHETIC").model_dump()})
    rs = rule_set_from_matrix(approved)
    assert len(rs.rules) == 2
    assert evaluate(rs, "morning_snack", ("afternoon_snack",), data_use="synthetic_test").result == "permitted"
    assert evaluate(rs, "breakfast", ("dinner",), data_use="synthetic_test").result == "prohibited"
    assert evaluate(rs, "lunch", ("dinner",), data_use="synthetic_test").result == "rule_missing"   # undecided


def test_matrix_shape_rules():
    m = candidate_matrix()
    with pytest.raises(ValueError):                                             # a missing pair
        CategoryRuleMatrix.model_validate({**m.model_dump(), "entries": [e.model_dump() for e in m.entries[1:]]})
    with pytest.raises(ValueError):                                             # diagonal must be same_category
        MatrixEntry(slot_category="lunch", meal_category="lunch", decision="permitted", reason="SYNTHETIC reason x")
    with pytest.raises(ValueError):                                             # a decision needs its reason
        MatrixEntry(slot_category="lunch", meal_category="dinner", decision="permitted")


def test_all_artefacts_on_disk_match_a_fresh_build(built):
    _, _, _, _, cat, tv, p, m = built
    for key, obj in (("catalogue", cat), ("policy", p), ("matrix", m)):
        assert json.loads(pkg.OUT[key].read_text(encoding="utf-8")) == json.loads(obj.model_dump_json())
    assert json.loads(pkg.OUT["templates"].read_text(encoding="utf-8")) == json.loads(json.dumps(tv))
    from dms_ml.meal_plan.catalogue import PRODUCTION_CATALOGUES
    from dms_ml.meal_plan.category_rules import PRODUCTION_CATEGORY_RULE_SETS
    from dms_ml.meal_plan.policy import PRODUCTION_POLICIES
    from dms_ml.meal_plan.templates import PRODUCTION_TEMPLATE_REGISTRIES
    assert not (PRODUCTION_CATALOGUES or PRODUCTION_POLICIES or PRODUCTION_TEMPLATE_REGISTRIES or
                PRODUCTION_CATEGORY_RULE_SETS)                                  # nothing activated


# ================================================================================================ integration
def test_evidence_to_review_to_engine_is_one_path_used_by_generation_and_replacement(built):
    """SYNTHETIC approval of the candidate methods (test only): the evidence fills the food review's 14 allergen groups,
    publishing produces ordinary FoodSnapshots, and the SAME restrictions.FoodFilter used by generation and by meal
    replacement then admits / blocks the food. No second catalogue or allergen path exists."""
    from test_food_catalogue import approve, complete_review
    from dms_ml.meal_plan.restrictions import FoodFilter
    from dms_ml.meal_plan.contracts import AllergyField
    src, _reviews, _defs, es, *_ = built
    test_es = es.model_copy(update={
        "data_use": "synthetic_test",
        "methods": tuple(m.model_copy(update={"approval": "synthetic_test"}) for m in es.methods),
        "sources": tuple(s.model_copy(update={"approval": "synthetic_test"}) if s.source_id.startswith("usda-fdc-f")
                         else s for s in es.sources)})
    apple, egg = "usda_fdc:1750341", "usda_fdc:748967"
    vals = proposed_allergen_values(resolve(apple, test_es))
    assert vals is not None and set(vals.values()) == {"does_not_contain"}        # fresh produce: all resolved
    assert proposed_allergen_values(resolve(egg, test_es)) is None                 # cross-contact not assessed
    rv = approve(complete_review(src[apple], allergens=vals,
                                 flags=tuple(f for f in src[apple].quality_flags if f.startswith("medium"))),
                 src[apple])
    res = publish({apple: src[apple]}, [rv], [], catalogue_id="test-c", registry_id="test-r", version="1.0.0",
                  data_use="synthetic_test")
    food = res.catalogue.foods[apple]
    assert food.allergen_data == "reviewed" and food.contains_allergens == ()
    assert food.nutrient_sources["energy_kcal"].basis == src[apple].engine_sources["energy_kcal"].basis   # D7 kept
    allergic = fx.bundle(allergies=AllergyField(status="provided", allergens=("milk",), source="test"))
    ff = FoodFilter(catalogue=res.catalogue, bundle=allergic, policy=fx.policy(), targeted=("energy_kcal",),
                    data_use="synthetic_test")
    assert ff.reason(apple) is None                                                # admitted on approved evidence
    # with the real (candidate, unapproved) evidence the apple's groups stay unresolved: no allergen review can be
    # filled from it, so the food stays blocked for allergic patients in production
    assert proposed_allergen_values(resolve(apple, es)) is None
