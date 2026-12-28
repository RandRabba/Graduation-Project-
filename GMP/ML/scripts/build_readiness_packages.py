#!/usr/bin/env python3
"""Build the CANDIDATE production-readiness artefacts and their review documents (nothing is approved here).

    python scripts/build_readiness_packages.py [--docs <dir>]

Reads the single sources of truth (pinned USDA Foundation source, Phase 3 food reviews and template definitions, the
candidate allergen evidence set) and writes (deterministic):
  data/candidate_catalogue/gmp_candidate_catalogue_v1.json    review view of every food (catalogue_candidate.py)
  data/candidate_templates/gmp_template_validation_v1.json    template validation (template_candidate.py)
  data/candidate_policy/gmp_policy_proposal_v1.json           P01-P22 with every clinical value EMPTY
  data/category_rules/gmp_category_matrix_candidate_v1.json   6 x 6 matrix, every cross pair undecided
and, with --docs, four Markdown review documents. Every artefact is validated; the script stops on any problem.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dms_ml.meal_plan.allergen_evidence import (ALLERGEN_GROUPS, AllergenEvidenceSet, conflicts,  # noqa: E402
                                                evidence_problems, resolve)
from dms_ml.meal_plan.catalogue_candidate import build_candidate_catalogue, validate_candidate_catalogue  # noqa: E402
from dms_ml.meal_plan.catalogue_recipes import RecipeDefinition  # noqa: E402
from dms_ml.meal_plan.catalogue_review import FoodReview  # noqa: E402
from dms_ml.meal_plan.catalogue_source_usda import load_usda_foundation_source  # noqa: E402
from dms_ml.meal_plan.category_rules import PRODUCTION_CATEGORY_RULE_SETS, candidate_matrix  # noqa: E402
from dms_ml.meal_plan.contracts import MEAL_CATEGORIES, NUTRIENT_KEYS  # noqa: E402
from dms_ml.meal_plan.policy_proposal import candidate_policy_proposal, undecided  # noqa: E402
from dms_ml.meal_plan.template_candidate import validate_definitions  # noqa: E402

EVIDENCE = ROOT / "data" / "allergen_evidence" / "gmp_allergen_evidence_candidate_v1.json"
OUT = {"catalogue": ROOT / "data" / "candidate_catalogue" / "gmp_candidate_catalogue_v1.json",
       "templates": ROOT / "data" / "candidate_templates" / "gmp_template_validation_v1.json",
       "policy": ROOT / "data" / "candidate_policy" / "gmp_policy_proposal_v1.json",
       "matrix": ROOT / "data" / "category_rules" / "gmp_category_matrix_candidate_v1.json"}
HEAD = ("**Status: CANDIDATE - prepared by the GMP engineering team for review. Nothing in this document is "
        "clinically reviewed, approved or validated, and no doctor approval is recorded or implied.**")
SHORT = {"cereals_containing_gluten": "gluten", "crustaceans": "crust", "eggs": "egg", "fish": "fish",
         "peanuts": "peanut", "soybeans": "soy", "milk": "milk", "tree_nuts": "nuts", "celery": "celery",
         "mustard": "mustard", "sesame": "sesame", "sulphites": "SO2", "lupin": "lupin", "molluscs": "moll"}
MARK = {"present": "P", "may_contain": "M", "absent": "A", "unknown": "?", "conflict": "X"}


def dump(obj, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(obj.model_dump_json()) if hasattr(obj, "model_dump_json") else obj
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8",
                    newline="\n")


def load():
    src = load_usda_foundation_source()
    reviews = [FoodReview.model_validate(r) for r in
               json.loads((ROOT / "data/phase3_drafts/food_reviews_draft.json").read_text(encoding="utf-8"))]
    defs = [RecipeDefinition.model_validate(d) for d in
            json.loads((ROOT / "data/phase3_drafts/template_definitions_draft.json").read_text(encoding="utf-8"))]
    es = AllergenEvidenceSet.model_validate_json(EVIDENCE.read_text(encoding="utf-8"))
    return src, reviews, defs, es


def build():
    src, reviews, defs, es = load()
    cat = build_candidate_catalogue(src, reviews, es, catalogue_id="gmp-candidate-catalogue", version="1.0.0")
    problems = validate_candidate_catalogue(cat, src, reviews, es) + evidence_problems(es, {f.canonical_id
                                                                                            for f in cat.foods})
    if problems:
        raise SystemExit("candidate catalogue problems:\n" + "\n".join(problems))
    tv = validate_definitions(defs, cat)
    if tv["problems"] or tv["duplicate_ids"]:
        raise SystemExit("template problems: " + json.dumps([t["problems"] for t in tv["templates"]]))
    return src, reviews, defs, es, cat, tv, candidate_policy_proposal(), candidate_matrix()


# ---------------------------------------------------------------------------------------------------- documents
def doc_allergen(es, cat):
    L = ["# GMP Allergen Data - Approval Package (candidate)", "", HEAD, "",
         f"Evidence set: `{es.evidence_set_id}` v{es.version} (sha256 `{es.sha256[:16]}...`), "
         f"{len(es.evidence)} candidate statements for {len(cat.foods)} foods. Groups: the 14 groups of Regulation "
         "(EU) No 1169/2011 Annex II (as already used by GMP and the System Backend).", "",
         "## 1. Sources reviewed", "", "| Source | Kind | Licence | Can support | Used | Limitations |",
         "|---|---|---|---|---|---|"]
    used = {e.source_id for e in es.evidence}
    for s in es.sources:
        L.append(f"| {s.name}{f' ({s.url})' if s.url else ''} | {s.authority} | {s.licence} | "
                 f"{', '.join(s.supports) or 'no per-food statement'} | {'yes' if s.source_id in used else 'no'}"
                 f"{' (rejected)' if s.approval == 'rejected' else ''} | {s.limitations} |")
    L += ["", "**Finding:** no authoritative per-food allergen dataset exists for these generic foods. The catalogue "
          "source (USDA Foundation Foods) publishes no allergen, ingredient-statement or cross-contact data. "
          "Allergen statements can therefore come only from (a) the documented identity of a single-commodity "
          "record, or (b) the actual product label / manufacturer declaration for processed foods (not available).", "",
          "## 2. Methods (each needs a decision)", "", "| Method | Statements | Cross-contact | Status | Description |",
          "|---|---|---|---|---|"]
    for m in es.methods:
        L.append(f"| `{m.method_id}` | {', '.join(m.statements)} | {'answers' if m.answers_cross_contact else 'not assessed'} "
                 f"| {m.approval} | {m.description} |")
    L += ["", "Presence statements (they can only exclude a food) are effective already as candidates. Absence "
          "statements become effective only after the method is approved; for `single-commodity-absence-no-cross-"
          "contact-v1` the groups stay UNKNOWN even then, because cross-contact is not assessed.", "",
          "## 3. Status per food today (candidate, before any approval)", "",
          "Legend: P present · M may contain · A absent (effective) · ? unknown · X conflict. Columns: "
          + ", ".join(f"{SHORT[g]} = {g}" for g in ALLERGEN_GROUPS) + ".", "",
          "| Food | Composition | " + " | ".join(SHORT[g] for g in ALLERGEN_GROUPS) + " | Pending absence statements |",
          "|---|---|" + "---|" * len(ALLERGEN_GROUPS) + "---|"]
    for f in cat.foods:
        pend = sum(len(f.allergens[g].pending_evidence_ids) for g in ALLERGEN_GROUPS)
        L.append(f"| {f.name_en} (`{f.canonical_id}`) | {f.composition} | "
                 + " | ".join(MARK[f.allergens[g].status] for g in ALLERGEN_GROUPS) + f" | {pend} |")
    # what approval would change
    # PREVIEW ONLY (never written): what the decisions AL-0 + AL-1 + AL-2 would change
    approved = es.model_copy(update={
        "methods": tuple(m.model_copy(update={"approval": "approved", "approved_by": "decision-preview",
                                              "approved_at": "preview"}) for m in es.methods),
        "sources": tuple(s.model_copy(update={"approval": "approved"}) if s.source_id in used else s
                         for s in es.sources)})
    complete_after = [f.name_en for f in cat.foods if resolve(f.canonical_id, approved).complete]
    L += ["", "## 4. Coverage", "",
          f"- Foods with at least one PRESENT group: {sum(1 for f in cat.foods if any(f.allergens[g].status == 'present' for g in ALLERGEN_GROUPS))} of {len(cat.foods)}.",
          f"- Foods with all 14 groups resolved TODAY: {sum(1 for f in cat.foods if all(f.allergens[g].status in ('present','may_contain','absent') for g in ALLERGEN_GROUPS))} "
          "(so every food is still blocked for patients with any allergy, as before).",
          f"- PREVIEW - IF the USDA identity source (AL-0) and both absence methods (AL-1, AL-2) were approved: "
          f"{len(complete_after)} foods would have all 14 groups resolved: {', '.join(complete_after) or 'none'}. "
          "All other foods keep unknown groups (cross-contact not assessed, or no ingredient data).",
          f"- Conflicting statements: {len(conflicts(es))}.", "",
          "## 5. Ambiguous items and records requiring review", "",
          "- **Pasta, dry, whole grain, spaghetti**: the grain is not stated; 'cereals containing gluten' is "
          "recorded as PRESENT only as a fail-safe assumption.",
          "- **Oats**: Annex II names oats under cereals containing gluten; recorded as present.",
          "- **Dry lentils / dry rice / rolled oats / raw nuts**: known cross-contact concerns (e.g. with cereals "
          "containing gluten) - absence only as an ingredient, cross-contact not assessed.",
          "- **All processed and multi-ingredient foods** (canned beans, chickpeas, tuna; cheeses, yogurt, milk; "
          "cooked chicken, ground turkey; almonds roasted; bread; pasta; marinara sauce; peanut butter): no "
          "absence statement possible without the product label.", "",
          "## 6. Decisions needed", "",
          "| # | Decision | Responsible |", "|---|---|---|",
          "| AL-0 | Accept the documented identity of a USDA Foundation single-commodity record as a source for "
          "absence statements (it is already used for presence statements) | Doctor |",
          "| AL-1 | Approve or reject method `single-commodity-absence-v1` (fresh raw fruit / vegetables: absence as "
          "ingredient AND cross-contact treated as excluded) | Doctor |",
          "| AL-2 | Approve or reject method `single-commodity-absence-no-cross-contact-v1` (raw / dry commodities: "
          "absence as ingredient only; groups stay unknown until a cross-contact decision) | Doctor |",
          "| AL-3 | Whether a cross-contact rule for raw eggs / raw fish / raw nuts / dry grains and pulses is wanted, "
          "and what it says (not proposed here) | Doctor |",
          "| AL-4 | Source of label data for processed foods (product labels or a manufacturer dataset) | Project lead |",
          "| AL-5 | Confirm the presence statements (section 3, P) | Doctor |", "",
          "Approving a method does not by itself publish anything: the food reviews (14/14 groups) are then filled "
          "from the evidence by `proposed_allergen_values` and still go through the existing review lifecycle.", ""]
    return "\n".join(L)


def doc_catalogue(cat):
    n = len(cat.foods)
    missing = sum(len(f.completeness["missing_nutrients"]) for f in cat.foods)
    acc = sum(f.completeness["values_needing_acceptance"] for f in cat.foods)
    L = ["# GMP Candidate Food Catalogue - Validation and Approval Report", "", HEAD, "",
         f"Catalogue `{cat.catalogue_id}` v{cat.version}: {n} foods, sha256 `{cat.sha256[:16]}...`; allergen "
         f"evidence {cat.allergen_evidence[:60]}...", "",
         "This is a REVIEW VIEW built from the single sources of truth (pinned USDA source + food reviews + allergen "
         "evidence). It is not an engine input: production generation and replacement read only a catalogue "
         "published from APPROVED food reviews and pinned in `PRODUCTION_CATALOGUES` (empty).", "",
         "## 1. Validation result", "",
         "All checks passed: no duplicate canonical ids, no duplicate source records or names, basis 100 g for every "
         "food, every nutrient unit as expected (kcal / g), every value and its source attribution equal to the raw USDA "
         "record, missing values kept as missing (never 0), allergen statuses equal to the evidence, no food marked "
         "approved without an approved review, no candidate food production-usable.", "",
         "## 2. Completeness", "",
         f"- Engine nutrients reported: {5 * n - missing} of {5 * n}; missing: {missing} (all fibre - fibre has no "
         "target under D6, so a missing value never excludes a food on its own).",
         f"- Values needing explicit acceptance (D1 / D3 / D7 flags): {acc}.",
         f"- Foods with a USDA household measure: {sum(1 for f in cat.foods if f.portions)} of {n}.",
         f"- Approved foods: {sum(1 for f in cat.foods if f.approval_status == 'approved')} of {n} (review status of "
         f"all: {sorted({f.review_status for f in cat.foods})}).", "",
         "## 3. Foods", "",
         "| Food | Id | Composition | Energy kcal | Carbs g | Protein g | Fat g | Fibre g | Basis (E/C/P/F/Fi) | "
         "Measures | Allergen P/?/A | Needs acceptance | Status |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in cat.foods:
        vals = ["not available" if f.nutrients[k].value is None else f"{f.nutrients[k].value:g}" for k in NUTRIENT_KEYS]
        bases = "/".join((f.nutrients[k].basis or "-")[:4] for k in NUTRIENT_KEYS)
        st = [f.allergens[g].status for g in ALLERGEN_GROUPS]
        L.append(f"| {f.name_en} | `{f.canonical_id}` | {f.composition} | " + " | ".join(vals)
                 + f" | {bases} | {len(f.portions)} | {st.count('present')}/{st.count('unknown')}/{st.count('absent')} "
                 f"| {f.completeness['values_needing_acceptance']} | {f.review_status} / {f.approval_status} |")
    L += ["", "## 4. Items requiring approval (per food, unchanged from the Doctor Approval Package unless noted)", "",
          "- Per-food acceptance of flagged values (D1 / D3 / D7) - see 'Needs acceptance'.",
          "- Allergen data: see the Allergen Data Approval Package (methods AL-1 ... AL-5).",
          "- Dietary attributes (vegetarian / vegan / gluten-free / lactose-free): no evidence source - all unknown.",
          "- Measurement basis: USDA records are unambiguous (100 g as analysed: raw / dry / cooked as described).",
          "- Food approval itself (existing review lifecycle).", ""]
    return "\n".join(L)


def doc_templates(tv, proposal):
    L = ["# GMP Meal Templates and Generation Policy - Doctor Review (candidate)", "", HEAD, "",
         "## 1. Templates", "",
         f"{len(tv['templates'])} candidate templates; coverage by meal type: "
         + ", ".join(f"{k} {v}" for k, v in tv["coverage_by_meal_type"].items())
         + "; by category: " + ", ".join(f"{k} {v}" for k, v in tv["coverage_by_category"].items())
         + f". Approved: {tv['approved']}. Validation problems: {tv['problems']}.", "",
         "**Personalised portions:** the amounts below are REFERENCE amounts. GMP scales every scalable ingredient "
         "per patient to that patient's APPROVED per-meal and daily targets within the approved portion rules "
         "(P01-P04). No template fixes a patient's quantity.", "",
         "| Template | Name | Categories (status) | Reference kcal | Carbs g | Fibre g | Allergens present | Allergen "
         "groups unknown | Items to review |", "|---|---|---|---|---|---|---|---|---|"]
    for t in tv["templates"]:
        rt = t["reference_totals"]
        cats = ", ".join(f"{c['category']} ({c['status']})" for c in t["categories"])
        L.append(f"| `{t['template_id']}` | {t['name_en']} | {cats} | {rt['energy_kcal']} | {rt['carbohydrate_g']} | "
                 f"{'not available' if rt['fiber_g'] is None else rt['fiber_g']} | "
                 f"{', '.join(t['allergen_present']) or '-'} | {len(t['allergen_unknown'])} | {len(t['review_items'])} |")
    L += ["", "Every template's full item list (draft amounts, values needing acceptance, categories) is in "
          "`data/candidate_templates/gmp_template_validation_v1.json`.", "",
          "## 2. Generation policy (P01-P22)", "",
          "No value below is decided. Clinical / product / text settings are EMPTY; only the two technical search "
          "settings carry an engineering proposal. The engine refuses to build a policy until every setting is "
          "decided and the proposal is approved, and even then it is not production-active until registered.", "",
          "| Id | Setting | Kind | Value | Status |", "|---|---|---|---|---|"]
    for i in proposal.items:
        L.append(f"| {i.item_id} | `{i.setting}` | {i.kind} | {'-' if i.value is None else i.value} | {i.status} |")
    L += ["", f"Undecided: {len(undecided(proposal))} of {len(proposal.items)}.", "",
          "## 3. Not part of the policy (patient-specific, never invented)", "",
          "Daily and per-meal energy, carbohydrate, protein, fat and fibre targets are entered and approved PER "
          "PATIENT (D2 / D4); no default or generic target exists in GMP. Fibre has no separate target unless one is "
          "approved (D6). Value selection follows D1 / D3 / D7 (measured > calculated > estimated; estimated values "
          "are never treated as approved).", ""]
    return "\n".join(L)


def doc_matrix(matrix):
    L = ["# GMP Meal-Category Replacement Rules - Matrix for Doctor Review (candidate)", "", HEAD, "",
         "Rows: the slot being filled. Columns: an approved category of the requested meal. 'same' = a meal of the "
         "slot's own category: always governed by the template's approved categories (Doctor Approval Package, "
         "Section C), not by this matrix. Every other cell is UNDECIDED = no rule = the replacement is REFUSED "
         "(fail safe). The patient can never override a cell.", "",
         "| Slot \\ Meal | " + " | ".join(MEAL_CATEGORIES) + " |", "|---|" + "---|" * len(MEAL_CATEGORIES)]
    cell = {(e.slot_category, e.meal_category): e for e in matrix.entries}
    for s in MEAL_CATEGORIES:
        row = []
        for m in MEAL_CATEGORIES:
            e = cell[(s, m)]
            row.append("same" if e.decision == "same_category" else
                       ("undecided (high priority)" if e.review_priority == "high" else "undecided"))
        L.append(f"| **{s}** | " + " | ".join(row) + " |")
    L += ["", "## How to decide a cell", "",
          "For each cell: **Permit** (with a reason), **Prohibit** (with a reason) or leave **Undecided** (refused). "
          "High priority = the three snack categories with each other (morning / afternoon / evening), the most "
          "likely interchanges. Nothing is proposed.", "",
          "## Technical behaviour (implemented and tested)", "",
          "- Same category: allowed when the template carries the slot's approved category.",
          "- Permitted cell: allowed, recorded with the rule id; the independent validator re-checks the rule.",
          "- Prohibited cell: refused with the reason 'not allowed at this meal time'.",
          "- Undecided cell, no rule set, or an unapproved rule set: refused ('no approved rule').",
          f"- An unapproved matrix never produces a rule set; production rule sets registered today: "
          f"{len(PRODUCTION_CATEGORY_RULE_SETS)}.", ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", type=Path)
    a = ap.parse_args()
    src, reviews, defs, es, cat, tv, proposal, matrix = build()
    dump(cat, OUT["catalogue"])
    dump(tv, OUT["templates"])
    dump(proposal, OUT["policy"])
    dump(matrix, OUT["matrix"])
    if a.docs:
        a.docs.mkdir(parents=True, exist_ok=True)
        for name, text in (("GMP_ALLERGEN_DATA_APPROVAL_PACKAGE.md", doc_allergen(es, cat)),
                           ("GMP_CANDIDATE_CATALOGUE_REPORT.md", doc_catalogue(cat)),
                           ("GMP_TEMPLATES_AND_POLICY_REVIEW.md", doc_templates(tv, proposal)),
                           ("GMP_CATEGORY_RULE_MATRIX.md", doc_matrix(matrix))):
            (a.docs / name).write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps({"foods": len(cat.foods), "templates": len(tv["templates"]),
                      "policy_undecided": len(undecided(proposal)),
                      "matrix_undecided": sum(e.decision == "undecided" for e in matrix.entries),
                      "catalogue_sha256": cat.sha256}, indent=1))


if __name__ == "__main__":
    main()
