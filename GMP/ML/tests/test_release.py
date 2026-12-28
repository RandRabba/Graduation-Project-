"""Released configuration (dms_ml/meal_plan/release.py), built from the REAL candidate data with SYNTHETIC release
settings. The settings in this file are test values only - they are not the project's release (which needs the
project owner's values); nothing here is written to the repository's data or registries."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import meal_plan_fixtures as fx
from dms_ml.meal_plan import catalogue as catmod
from dms_ml.meal_plan import policy as polmod
from dms_ml.meal_plan import templates as tplmod
from dms_ml.meal_plan.allergen_evidence import AllergenEvidenceSet
from dms_ml.meal_plan.catalogue_candidate import CandidateCatalogue
from dms_ml.meal_plan.catalogue_recipes import RecipeDefinition
from dms_ml.meal_plan.contracts import (AllergyField, MealPlan, TargetProvenance, TargetSet, make_snapshot)
from dms_ml.meal_plan.generator import generate_meal_plan
from dms_ml.meal_plan.policy_proposal import PolicyProposal
from dms_ml.meal_plan.release import ReleaseRefused, ReleaseSettings, build_release

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)
CAND = CandidateCatalogue.model_validate_json((ROOT / "data/candidate_catalogue/gmp_candidate_catalogue_v1.json")
                                              .read_text(encoding="utf-8"))
EVID = AllergenEvidenceSet.model_validate_json((ROOT / "data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json")
                                               .read_text(encoding="utf-8"))
DEFS = [RecipeDefinition.model_validate(d) for d in json.loads(
    (ROOT / "data/phase3_drafts/template_definitions_draft.json").read_text(encoding="utf-8"))]
PROP = PolicyProposal.model_validate_json((ROOT / "data/candidate_policy/gmp_policy_proposal_v1.json")
                                          .read_text(encoding="utf-8"))
SYNTHETIC_POLICY = {   # SYNTHETIC TEST VALUES - not the project's generation rules
    "portion.min_scale": 0.5, "portion.max_scale": 1.5, "portion.scale_step": 0.1, "portion.amount_step": 5,
    "portion.min_adjustment": 0.5, "portion.max_adjustment": 1.5, "variety.window_days": 7,
    "variety.max_uses_in_window": 4, "preservation.enabled": False, "preservation.accept_estimated_portions": False,
    "preservation.max_history_meals_per_type": 0, "eligible_diabetes_types": ["type2"], "required_patient_fields": [],
    "require_known_conditions": True, "condition_rules": {}, "require_known_medications": True,
    "medication_rule": "approved_no_rule_needed", "require_known_restrictions": True, "allow_ambiguous_basis": False,
    "max_candidates_per_slot": 8, "max_search_steps": 200000,
    "disclaimers": ["SYNTHETIC TEST PLAN. It does not replace advice from your care team."]}


def settings(**over):
    base = dict(release_id="synthetic-release", version="1.0.0", released_by="synthetic-release-owner", released_at=NOW,
                alternative_energy="accept", allergen_absence_basis="ingredient_level",
                include_draft_template_amounts=True, policy=SYNTHETIC_POLICY)
    base.update(over)
    return ReleaseSettings(**base)


def test_the_synthetic_test_policy_covers_exactly_the_real_settings():
    assert set(SYNTHETIC_POLICY) == {i.setting for i in PROP.items}


def test_every_missing_release_setting_is_listed_and_nothing_is_defaulted():
    with pytest.raises(ReleaseRefused) as e:
        build_release(ReleaseSettings(release_id="synthetic-release", version="1.0.0", released_by="synthetic-owner",
                                      released_at=NOW), CAND, EVID, DEFS, PROP)
    text = " | ".join(e.value.problems)
    for fragment in ("alternative_energy", "allergen_absence_basis", "include_draft_template_amounts",
                     "policy settings without a value"):
        assert fragment in text
    with pytest.raises(ReleaseRefused, match="policy values invalid"):
        build_release(settings(policy={**SYNTHETIC_POLICY, "portion.min_scale": 7}), CAND, EVID, DEFS, PROP)


@pytest.mark.parametrize("basis", ["none", "ingredient_level", "ingredient_and_cross_contact"])
def test_allergen_status_follows_only_the_evidence_admitted_by_the_release(basis):
    rel = build_release(settings(allergen_absence_basis=basis), CAND, EVID, DEFS, PROP)
    by_method = {}
    for e in EVID.evidence:
        if e.status == "absent":
            by_method.setdefault(e.food_ref, set()).add(e.method_id)
    presence = {(e.food_ref, e.allergen) for e in EVID.evidence if e.status == "present"}
    for ref, food in rel.catalogue.foods.items():
        for g, st in food.allergen_status.items():
            if (ref, g) in presence:
                assert st == "present"
            elif basis == "none":
                assert st == "unknown"
            elif basis == "ingredient_and_cross_contact":
                fresh = "single-commodity-absence-v1" in by_method.get(ref, set())
                assert st == ("absent" if fresh else "unknown")          # AL-2 / processed: cross-contact unknown
            else:
                assert st == ("absent" if ref in by_method else "unknown")
    processed = [f.canonical_id for f in CAND.foods if f.composition == "processed_or_multi_ingredient"]
    assert processed and all(s in ("present", "unknown") for r in processed
                             for s in rel.catalogue.foods[r].allergen_status.values())   # never "absent"


def test_excluded_alternative_energy_stays_missing_and_drafts_follow_the_setting():
    accept = build_release(settings(), CAND, EVID, DEFS, PROP)
    exclude = build_release(settings(alternative_energy="exclude", include_draft_template_amounts=False),
                            CAND, EVID, DEFS, PROP)
    flagged = [f.canonical_id for f in CAND.foods if f.nutrients["energy_kcal"].needs_acceptance]
    assert len(flagged) == 18
    for ref in flagged:
        assert accept.catalogue.foods[ref].nutrients["energy_kcal"].state == "reported"
        assert exclude.catalogue.foods[ref].nutrients["energy_kcal"].state == "not_reported"   # never 0
    assert any(r == "draft_reference_amounts_not_released" for _, r in exclude.excluded)
    assert len(exclude.registry.templates) < len(accept.registry.templates)
    assert accept.policy.approval.status == "released" and accept.manifest["settings"]["alternative_energy"] == "accept"


def _production_targets(patient):
    R = fx.R
    per_slot = {"breakfast": {"energy_kcal": R(250, 500), "carbohydrate_g": R(20, 70)},
                "lunch": {"energy_kcal": R(300, 750), "carbohydrate_g": R(25, 90)},
                "dinner": {"energy_kcal": R(300, 750), "carbohydrate_g": R(25, 90)},
                "snack_1": {"energy_kcal": R(50, 300), "carbohydrate_g": R(5, 45)}}
    prov = TargetProvenance(kind="clinician_entered", supplied_by="dr-synthetic", supplier_role="clinician",
                            source="SYNTHETIC entered targets", recorded_at=NOW, approval_status="pending_approval")
    return TargetSet(target_set_id="synthetic-prod-targets", version="1.0.0", patient_id=patient,
                     data_use="production", effective_from=date(2026, 12, 1),
                     daily={"energy_kcal": R(1000, 2300), "carbohydrate_g": R(90, 300)}, per_slot=per_slot,
                     provenance=prov)


def test_a_released_configuration_generates_a_production_plan_without_any_approval(monkeypatch):
    rel = build_release(settings(), CAND, EVID, DEFS, PROP)
    cat, reg, pol = rel.catalogue, rel.registry, rel.policy
    monkeypatch.setitem(catmod.PRODUCTION_CATALOGUES, cat.catalogue_id, (cat.version, cat.sha256))
    monkeypatch.setitem(tplmod.PRODUCTION_TEMPLATE_REGISTRIES, reg.registry_id, (reg.version, reg.sha256))
    monkeypatch.setitem(polmod.PRODUCTION_POLICIES, pol.policy_id, (pol.version, pol.sha256))
    patient = "synthetic-prod-patient"
    results = {}
    for allergy in (None, AllergyField(status="provided", allergens=("peanuts",))):
        kw = {"target_set": _production_targets(patient)}
        if allergy:
            kw["allergies"] = allergy
        b = fx.bundle(patient=patient, **kw)
        req = fx.request(7, patient=patient, data_use="production")
        plan = generate_meal_plan(request=req, snapshot=make_snapshot(b, request_id=req.request_id, created_at=fx.NOW),
                                  catalogue=cat, registry=reg, policy=pol, now=fx.NOW)
        results[bool(allergy)] = plan
    plain = results[False]
    assert isinstance(plain, MealPlan), getattr(plain, "reasons", None)
    assert plain.validation.passed and len(plain.days) == 7
    allergic = results[True]
    if isinstance(allergic, MealPlan):              # only foods whose peanut status is "absent"
        used = {it.food_ref for d in allergic.days for s in d.slots for it in s.meal.items}
        assert all(cat.foods[r].allergen_status["peanuts"] == "absent" for r in used)
        assert allergic.validation.passed
    else:                                           # with too few peanut-absent meals the refusal is explicit
        assert allergic.reasons


def test_without_the_release_registry_entry_production_is_still_refused():
    rel = build_release(settings(), CAND, EVID, DEFS, PROP)
    patient = "synthetic-prod-patient"
    b = fx.bundle(patient=patient, target_set=_production_targets(patient))
    req = fx.request(7, patient=patient, data_use="production")
    r = generate_meal_plan(request=req, snapshot=make_snapshot(b, request_id=req.request_id, created_at=fx.NOW),
                           catalogue=rel.catalogue, registry=rel.registry, policy=rel.policy, now=fx.NOW)
    assert not isinstance(r, MealPlan) and r.reasons[0].code == "policy_not_approved"   # (code kept for the API)


def test_the_release_command_refuses_the_repository_settings_and_writes_a_complete_release(tmp_path, capsys):
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "scripts"))
    import build_release as cli
    repo_settings = ROOT / "data/release/gmp_release_settings_v1.json"
    assert cli.main([str(repo_settings), str(tmp_path / "never")]) == 1          # undecided values: refused
    assert not (tmp_path / "never").exists()
    full = json.loads(repo_settings.read_text(encoding="utf-8"))
    full.update(released_by="synthetic-release-owner", released_at="2026-12-28T12:00:00Z",
                alternative_energy="accept", allergen_absence_basis="ingredient_level",
                include_draft_template_amounts=True, policy=SYNTHETIC_POLICY)
    f = tmp_path / "settings.json"
    f.write_text(json.dumps(full), encoding="utf-8")
    capsys.readouterr()
    assert cli.main([str(f), str(tmp_path / "rel")]) == 0
    out = json.loads(capsys.readouterr().out)
    m = json.loads((tmp_path / "rel" / "release_manifest.json").read_text(encoding="utf-8"))
    cat = catmod.FoodCatalogue.model_validate_json((tmp_path / "rel" / "catalogue.json").read_text(encoding="utf-8"))
    assert cat.sha256 == m["catalogue"]["sha256"] == out["backend_environment"]["DMS_GMP_CATALOGUE_SHA256"]
    pol = polmod.GenerationPolicy.model_validate_json((tmp_path / "rel" / "policy.json").read_text(encoding="utf-8"))
    assert pol.sha256 == m["policy"]["sha256"] and pol.approval.status == "released"
    with pytest.raises(FileExistsError):                                          # never overwrite a release
        cli.main([str(f), str(tmp_path / "rel")])
