"""Product-label allergen import and the decision recorder (versioning + audit history). SYNTHETIC captures and
"test-" decision makers only - no real label and no real decision is used or created."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dms_ml.meal_plan.allergen_evidence import ALLERGEN_GROUPS, AllergenEvidenceSet, conflicts, resolve
from dms_ml.meal_plan.allergen_label_import import LABEL_METHOD, import_label_captures
from dms_ml.meal_plan.category_rules import candidate_matrix, rule_set_from_matrix, evaluate
from dms_ml.meal_plan.policy_proposal import candidate_policy_proposal, to_generation_policy, undecided
from dms_ml.meal_plan.review_decisions import (DecisionRefused, apply_matrix_decisions, apply_policy_decisions,
                                               approve_document)

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
BREAD = "usda_fdc:2758994"


def _capture(**kw):
    base = {"capture_id": "LBL-0001", "food_ref": BREAD, "product": "SYNTHETIC test bread", "brand": "TEST",
            "label_version": "SYNTHETIC 500 g", "captured_by": "test-capturer", "captured_at": "2026-12-27",
            "photo_reference": "SYNTHETIC/none", "contains": ["cereals_containing_gluten"],
            "may_contain": ["sesame"], "free_from": [], "ingredients_text": "SYNTHETIC wholemeal WHEAT flour, water"}
    base.update(kw)
    return base


def _set(evidence, approved=False):
    es = AllergenEvidenceSet.model_validate_json(
        (ROOT / "data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json").read_text(encoding="utf-8"))
    m = LABEL_METHOD.model_copy(update={"approval": "synthetic_test"}) if approved else LABEL_METHOD
    sources = tuple(s.model_copy(update={"approval": "synthetic_test"}) if approved and s.source_id == "product-label"
                    else s for s in es.sources)
    return es.model_copy(update={"data_use": "synthetic_test" if approved else es.data_use, "sources": sources,
                                 "methods": es.methods + (m,), "evidence": es.evidence + tuple(evidence)})


def test_a_label_capture_becomes_source_attributed_evidence():
    ev, probs = import_label_captures([_capture()], {BREAD})
    assert probs == [] and len(ev) == 14
    st = resolve(BREAD, _set(ev, approved=True))
    assert st.groups["cereals_containing_gluten"].status == "present"
    assert st.groups["sesame"].status == "may_contain"
    # groups not mentioned on a label are not ingredients, but cross-contact is not assessed -> still unknown
    assert st.groups["milk"].status == "unknown"


def test_only_an_explicit_free_from_claim_resolves_absence_and_only_with_an_approved_method():
    ev, _ = import_label_captures([_capture(free_from=["milk"])], {BREAD})
    assert resolve(BREAD, _set(ev, approved=True)).groups["milk"].status == "absent"
    assert resolve(BREAD, _set(ev, approved=False)).groups["milk"].status == "unknown"     # candidate method


def test_invalid_or_unknown_captures_are_reported_never_guessed():
    raw = [_capture(capture_id="LBL-0002", contains=["gluten"]),                  # not an Annex II code
           _capture(capture_id="LBL-0003", contains=["milk"], free_from=["milk"]),  # contradictory capture
           _capture(capture_id="LBL-0004", food_ref="usda_fdc:999"),              # not in the catalogue
           _capture(capture_id="LBL-0001"), _capture(capture_id="LBL-0001")]      # duplicate id
    ev, probs = import_label_captures(raw, {BREAD})
    assert len(ev) == 14 and len(probs) == 4


def test_two_labels_that_disagree_are_a_listed_conflict():
    ev, _ = import_label_captures([_capture(capture_id="LBL-0005", contains=["milk"]),
                                   _capture(capture_id="LBL-0006", free_from=["milk"])], {BREAD})
    es = _set(ev, approved=True)
    assert (BREAD, "milk") in conflicts(es)
    assert resolve(BREAD, es).groups["milk"].status == "conflict"


def test_the_capture_template_is_not_importable_data():
    raw = json.loads((ROOT / "data/allergen_evidence/LABEL_CAPTURE_TEMPLATE.json").read_text(encoding="utf-8"))
    ev, probs = import_label_captures(raw, {BREAD})
    assert ev == [] and len(probs) == 1


# ------------------------------------------------------------------------------------------ decision recorder
@pytest.fixture
def registered_reviewer(monkeypatch):
    """SYNTHETIC registry entry for the tests only (the real CATALOGUE_REVIEWERS stays empty until GOV-1)."""
    from dms_ml.meal_plan import catalogue_review
    monkeypatch.setitem(catalogue_review.CATALOGUE_REVIEWERS, "gmp-doctor-x", "SYNTHETIC test reviewer")


def test_policy_decisions_are_recorded_with_versions_and_audit_history(registered_reviewer):
    p = candidate_policy_proposal()
    new, hist = apply_policy_decisions(p, [{"item_id": "P07", "value": 7, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1",
                                            "decided_at": "2026-12-28", "note": "SYNTHETIC test only"}])
    assert new.version == "1.1.0" and new.item("variety.window_days").status == "decided"
    assert hist[0].old is None and hist[0].new == 7 and hist[0].from_version == "1.0.0"
    assert len(undecided(new)) == 21 and new.status == "candidate"           # nothing else changes, no approval
    with pytest.raises(DecisionRefused):
        approve_document(new, approved_by="gmp-doctor-x", approved_at=NOW, reference="SYNTHETIC ref")   # still undecided
    with pytest.raises(DecisionRefused):                                     # test identities in production
        apply_policy_decisions(p, [{"item_id": "P07", "value": 7, "decided_by": "test-doctor",
                                    "decided_at": "2026-12-28"}])
    with pytest.raises(DecisionRefused):                                     # no value = not a decision
        apply_policy_decisions(p, [{"item_id": "P07", "value": None, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1",
                                    "decided_at": "2026-12-28"}])
    with pytest.raises(DecisionRefused):
        apply_policy_decisions(p, [{"item_id": "P99", "value": 1, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1",
                                    "decided_at": "2026-12-28"}])


def test_matrix_decisions_are_recorded_and_only_an_explicit_approval_activates_them():
    m = candidate_matrix().model_copy(update={"data_use": "synthetic_test"})
    new, hist = apply_matrix_decisions(m, [{"slot_category": "morning_snack", "meal_category": "afternoon_snack",
                                            "decision": "permitted", "reason": "SYNTHETIC test decision only",
                                            "decided_by": "test-doctor", "decided_at": "2026-12-28"}])
    assert new.version == "1.1.0" and hist[0].old == "undecided" and hist[0].new == "permitted"
    with pytest.raises(Exception):
        rule_set_from_matrix(new)                                            # not approved yet
    approved = approve_document(new, approved_by="test-doctor", approved_at=NOW, reference="SYNTHETIC")
    rs = rule_set_from_matrix(approved)
    assert evaluate(rs, "morning_snack", ("afternoon_snack",), data_use="synthetic_test").result == "permitted"
    assert evaluate(rs, "evening_snack", ("afternoon_snack",), data_use="synthetic_test").result == "rule_missing"
    with pytest.raises(DecisionRefused):
        apply_matrix_decisions(approved, [])                                 # approved documents are frozen
    with pytest.raises(DecisionRefused):
        apply_matrix_decisions(m, [{"slot_category": "lunch", "meal_category": "lunch", "decision": "permitted",
                                    "reason": "x" * 12, "decided_by": "test-d", "decided_at": "2026-12-28"}])
    with pytest.raises(Exception):                                           # a decided cell needs its reason
        apply_matrix_decisions(m, [{"slot_category": "lunch", "meal_category": "dinner", "decision": "permitted",
                                    "decided_by": "test-d", "decided_at": "2026-12-28"}])


def test_a_fully_decided_and_approved_policy_still_needs_registration(registered_reviewer):
    from dms_ml.meal_plan.policy import is_production_policy
    p = candidate_policy_proposal()
    values = {"P01": 0.5, "P02": 1.5, "P03": 0.1, "P04": 5, "P05": 0.5, "P06": 1.5, "P07": 7, "P08": 3, "P09": True,
              "P10": False, "P11": 5, "P12": ["type2"], "P13": [], "P14": True, "P15": {}, "P16": True,
              "P17": "approved_no_rule_needed", "P18": True, "P19": False, "P20": 8, "P21": 200000,
              "P22": ["SYNTHETIC TEST PLAN. It does not replace advice from your care team."]}     # SYNTHETIC
    new, hist = apply_policy_decisions(p, [{"item_id": k, "value": v, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1",
                                            "decided_at": "2026-12-28"} for k, v in values.items()])
    assert len(hist) == 22 and undecided(new) == []
    approved = approve_document(new, approved_by="gmp-doctor-x", approved_at=NOW, reference="SYNTHETIC test")
    policy = to_generation_policy(approved)
    assert not is_production_policy(policy)                                  # registration is a separate step


def test_the_decision_cli_is_a_dry_run_unless_told_otherwise_and_never_overwrites(tmp_path, capsys, registered_reviewer):
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "scripts"))
    import apply_review_decisions as cli
    matrix = ROOT / "data/category_rules/gmp_category_matrix_candidate_v1.json"
    before = matrix.read_bytes()
    dec = tmp_path / "d.json"
    dec.write_text(json.dumps([{"slot_category": "morning_snack", "meal_category": "afternoon_snack",
                                "decision": "permitted", "reason": "SYNTHETIC test decision only",
                                "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1", "decided_at": "2026-12-28"}]), encoding="utf-8")
    assert cli.main(["matrix", str(matrix), str(dec)]) == 0
    assert '"to_version": "1.1.0"' in capsys.readouterr().out
    assert matrix.read_bytes() == before                                   # dry run: nothing written
    out = tmp_path / "m.json"
    assert cli.main(["matrix", str(matrix), str(dec), "--write", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "candidate"   # recorded, NOT approved
    assert (tmp_path / "m.audit.json").exists()
    with pytest.raises(FileExistsError):
        cli.main(["matrix", str(matrix), str(dec), "--write", str(out)])
    assert matrix.read_bytes() == before
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"slot_category": "lunch", "meal_category": "lunch", "decision": "permitted",
                                "reason": "x" * 12, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1", "decided_at": "2026-12-28"}]),
                   encoding="utf-8")
    assert cli.main(["matrix", str(matrix), str(bad)]) == 1


def test_the_decision_cli_records_a_policy_decision_with_its_audit_entry_and_refuses_test_identities(tmp_path, capsys, registered_reviewer):
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "scripts"))
    import apply_review_decisions as cli
    doc = ROOT / "data/candidate_policy/gmp_policy_proposal_v1.json"
    before = doc.read_bytes()
    dec = tmp_path / "p.json"
    dec.write_text(json.dumps([{"item_id": "P07", "value": 7, "decided_by": "gmp-doctor-x", "evidence": "SYNTHETIC form T-1", "decided_at": "2026-12-28",
                                "note": "SYNTHETIC test only"}]), encoding="utf-8")
    out = tmp_path / "policy_next.json"
    assert cli.main(["policy", str(doc), str(dec), "--write", str(out)]) == 0
    printed = capsys.readouterr().out
    assert '"from_version": "1.0.0"' in printed and '"to_version": "1.1.0"' in printed
    new = json.loads(out.read_text(encoding="utf-8"))
    assert new["status"] == "candidate" and new["version"] == "1.1.0"            # recorded, never approved
    audit = json.loads((tmp_path / "policy_next.audit.json").read_text(encoding="utf-8"))
    assert len(audit["entries"]) == 1 and audit["entries"][0]["new"] == 7 and audit["entries"][0]["old"] is None
    assert audit["entries"][0]["evidence"] == "SYNTHETIC form T-1"
    import hashlib as _h
    assert audit["source_sha256"] == _h.sha256(doc.read_bytes()).hexdigest()
    assert audit["decisions_sha256"] == _h.sha256(dec.read_bytes()).hexdigest()
    assert audit["result_sha256"] == _h.sha256(out.read_bytes()).hexdigest()           # tamper-evident
    assert doc.read_bytes() == before
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"item_id": "P07", "value": 7, "decided_by": "test-doctor",
                                "decided_at": "2026-12-28"}]), encoding="utf-8")
    assert cli.main(["policy", str(doc), str(bad)]) == 1                       # test identities are refused
    assert cli.main(["nonsense"]) == 2


def test_without_a_registered_reviewer_no_production_decision_or_approval_is_accepted(tmp_path):
    from dms_ml.meal_plan import catalogue_review
    assert catalogue_review.CATALOGUE_REVIEWERS == {}                      # nobody registered today (GOV-1 open)
    p = candidate_policy_proposal()
    for who in ("gmp-doctor-x", "dr-anyone", "project-lead"):
        with pytest.raises(DecisionRefused, match="not registered"):
            apply_policy_decisions(p, [{"item_id": "P07", "value": 7, "decided_by": who, "decided_at": "2026-12-28"}])
    m = candidate_matrix()
    with pytest.raises(DecisionRefused, match="not registered"):
        apply_matrix_decisions(m, [{"slot_category": "morning_snack", "meal_category": "afternoon_snack",
                                    "decision": "permitted", "reason": "SYNTHETIC test decision only",
                                    "decided_by": "dr-anyone", "decided_at": "2026-12-28"}])
    with pytest.raises(DecisionRefused, match="not registered"):
        approve_document(p, approved_by="dr-anyone", approved_at=NOW, reference="meeting 2026-12-28")


def test_an_approval_needs_a_written_reference(registered_reviewer):
    m = candidate_matrix().model_copy(update={"data_use": "synthetic_test"})
    for ref in ("", "  ", "x"):
        with pytest.raises(DecisionRefused, match="reference"):
            approve_document(m, approved_by="test-doctor", approved_at=NOW, reference=ref)


@pytest.mark.parametrize("change, fragment", [
    ({"evidence": ""}, "cites its evidence"),
    ({"evidence": None}, "cites its evidence"),
    ({"decided_at": "yesterday"}, "not an ISO date"),
    ({"decided_at": "2999-01-01"}, "in the future"),
])
def test_a_production_decision_needs_evidence_and_a_real_past_date(registered_reviewer, change, fragment):
    d = {"item_id": "P07", "value": 7, "decided_by": "gmp-doctor-x", "decided_at": "2026-12-28",
         "evidence": "SYNTHETIC form T-1", **change}
    with pytest.raises(DecisionRefused, match=fragment):
        apply_policy_decisions(candidate_policy_proposal(), [d])


def test_an_item_cannot_be_decided_twice_in_one_batch(registered_reviewer):
    d = {"item_id": "P07", "value": 7, "decided_by": "gmp-doctor-x", "decided_at": "2026-12-28",
         "evidence": "SYNTHETIC form T-1"}
    with pytest.raises(DecisionRefused, match="decided twice"):
        apply_policy_decisions(candidate_policy_proposal(), [d, {**d, "value": 9}])
    m = candidate_matrix().model_copy(update={"data_use": "synthetic_test"})
    cell = {"slot_category": "morning_snack", "meal_category": "afternoon_snack", "decision": "permitted",
            "reason": "SYNTHETIC test decision only", "decided_by": "test-doctor", "decided_at": "2026-12-28"}
    with pytest.raises(DecisionRefused, match="decided twice"):
        apply_matrix_decisions(m, [cell, {**cell, "decision": "prohibited"}])


def _with_al1_approved_by(who):
    es = AllergenEvidenceSet.model_validate_json(
        (ROOT / "data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json").read_text(encoding="utf-8"))
    assert es.data_use == "production"
    methods = tuple(m.model_copy(update={"approval": "approved", "approved_by": who, "approved_at": "2026-12-28"})
                    if m.method_id == "single-commodity-absence-v1" else m for m in es.methods)
    sources = tuple(s.model_copy(update={"approval": "approved"}) for s in es.sources)
    return es.model_copy(update={"methods": methods, "sources": sources})


def test_an_allergen_method_approved_by_an_unregistered_name_changes_nothing(monkeypatch):
    from dms_ml.meal_plan import catalogue_review
    from dms_ml.meal_plan.allergen_evidence import resolve
    tomato = "usda_fdc:321360"                                            # a fresh single food (AL-1)
    forged = _with_al1_approved_by("dr-anyone")                          # hand-edited file, nobody registered
    st = resolve(tomato, forged)
    assert all(st.groups[g].status == "unknown" for g in ALLERGEN_GROUPS)  # still NOT safe
    monkeypatch.setitem(catalogue_review.CATALOGUE_REVIEWERS, "dr-anyone", "SYNTHETIC test reviewer")
    st = resolve(tomato, forged)                                         # only a registered approver counts
    assert sum(st.groups[g].status == "absent" for g in ALLERGEN_GROUPS) > 0
    # presence statements stay effective either way (they can only exclude a food)
    monkeypatch.setitem(catalogue_review.CATALOGUE_REVIEWERS, "dr-anyone", "x")
    on_disk = AllergenEvidenceSet.model_validate_json(
        (ROOT / "data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json").read_text(encoding="utf-8"))
    bread = "usda_fdc:2758994"
    assert resolve(bread, on_disk).groups["cereals_containing_gluten"].status == "present"
