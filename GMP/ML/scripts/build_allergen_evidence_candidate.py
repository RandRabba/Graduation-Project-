#!/usr/bin/env python3
"""Build the CANDIDATE allergen evidence set for the 39 Phase 3 foods (nothing here is approved).

    python scripts/build_allergen_evidence_candidate.py

Writes data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json (deterministic; rerunnable).

What the evidence is (and is not)
* The food source (USDA FoodData Central Foundation Foods 2026-10-29) publishes NO allergen data. No authoritative
  per-food allergen dataset for these generic foods was found (see the approval package for the sources reviewed).
* PRESENCE: where the USDA record's own description documents the food or an ingredient of an Annex II group (egg,
  cheese / milk / yogurt, fish, almonds / walnuts, peanut butter, wheat bread / pasta, oats), a "present" statement
  is recorded. A presence statement can only EXCLUDE a food (fail safe).
* ABSENCE (candidate only): for records that document ONE unprocessed commodity, a candidate "absent" statement is
  recorded for every other group. It becomes effective only if the doctor approves the method. Cross-contact:
  - fresh raw fruit and vegetables: the candidate method also states "cross-contact excluded" (part of the same
    decision);
  - raw eggs, raw fish, raw nuts, dry grains and pulses: cross-contact "not assessed" (known cross-contact concerns
    for some, e.g. pulses / grains with cereals containing gluten) -> these groups stay UNKNOWN even if the absence
    method is approved, until a separate decision.
* Processed and multi-ingredient foods (cheeses, yogurt, cooked / canned / roasted products, bread, pasta, sauce,
  peanut butter): NO absence statement - their ingredients and precautionary labelling are not in the source; they
  stay UNKNOWN for every group not present (product label or manufacturer data required).
The classification below is an explicit per-food table written by the engineering team with its reason; it is never
derived from a name at run time.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dms_ml.meal_plan.allergen_evidence import (ALLERGEN_GROUPS, AllergenEvidence, AllergenEvidenceSet,  # noqa: E402
                                                EvidenceMethod, EvidenceSource, evidence_problems)
from dms_ml.meal_plan.catalogue_source_usda import load_usda_foundation_source  # noqa: E402

OUT = ROOT / "data" / "allergen_evidence" / "gmp_allergen_evidence_candidate_v1.json"
RECORDED = "2026-12-27"
BY = "GMP engineering team (candidate)"

SOURCES = [
    EvidenceSource(source_id="eu-1169-2011-annex-ii", name="Regulation (EU) No 1169/2011, Annex II (14 groups)",
                   url="https://www.legislation.gov.uk/eur/2011/1169/annex/II", licence="public legal text",
                   authority="regulatory_definition", supports=(),
                   limitations="Defines the allergen groups used by GMP; contains no data about individual foods. "
                               "A labelling list, not a complete list of food allergies."),
    EvidenceSource(source_id="fda-falcpa-faster", name="US FALCPA (2004) and FASTER Act (2021): 9 major allergens",
                   url="https://www.fda.gov/food/food-allergies/faster-act-sesame-ninth-major-food-allergen",
                   licence="public information", authority="regulatory_definition", supports=(),
                   limitations="US labelling definition (milk, eggs, fish, crustacean shellfish, tree nuts, wheat, "
                               "peanuts, soybeans, sesame); no per-food data. Used only as a cross-check of groups."),
    EvidenceSource(source_id="usda-fdc-foundation-2026-10-29",
                   name="USDA FoodData Central Foundation Foods 2026-10-29 (record identity: description, category)",
                   url="https://fdc.nal.usda.gov/Foundation_Foods_Documentation", licence="CC0 1.0",
                   authority="documented_food_identity", supports=("present", "absent"),
                   limitations="Publishes no allergen, ingredient-statement or cross-contact data. Only the documented "
                               "identity of the analysed food is used; absence statements from it are candidates "
                               "that need an approved method."),
    EvidenceSource(source_id="usda-fdc-branded", name="USDA FoodData Central Branded Foods (manufacturer data)",
                   url="https://fdc.nal.usda.gov/GBFPD_Documentation", licence="CC0 1.0",
                   authority="manufacturer_declaration", supports=("present", "absent"),
                   limitations="Manufacturer-submitted ingredient lists for specific branded products; no structured "
                               "allergen or precautionary fields; not linked to the generic Foundation records used "
                               "by GMP. NOT USED (no product-level link exists)."),
    EvidenceSource(source_id="product-label", name="Product label / manufacturer allergen declaration",
                   licence="per product", authority="product_label", supports=("present", "may_contain", "absent"),
                   limitations="The only source that can state ingredients and precautionary (may contain) "
                               "labelling for processed foods. NOT AVAILABLE for any catalogue food yet."),
    EvidenceSource(source_id="open-food-facts", name="Open Food Facts", url="https://world.openfoodfacts.org",
                   licence="ODbL 1.0 / DbCL", authority="crowdsourced", supports=("present", "may_contain"),
                   approval="rejected",
                   limitations="Crowdsourced, no independent accuracy validation of allergen fields; never used as "
                               "evidence of absence. NOT USED."),
]
METHODS = [
    EvidenceMethod(method_id="identity-presence-v1", statements=("present",),
                   description="The USDA description documents the food itself or an ingredient that belongs to the "
                               "Annex II group (e.g. 'Eggs', 'Cheese', 'Milk', 'Fish', 'Nuts, almonds', 'Peanut "
                               "butter', '100% whole wheat', 'Oats'). Presence only: it can never make a food "
                               "usable."),
    EvidenceMethod(method_id="single-commodity-absence-v1", statements=("absent",), answers_cross_contact=True,
                   description="CANDIDATE: the USDA Foundation record documents one fresh, raw, unprocessed fruit or "
                               "vegetable (no added ingredient in the description); every Annex II group that is not "
                               "that commodity is absent as an ingredient, and cross-contact is treated as excluded "
                               "for these fresh-produce records. Needs the doctor's approval of BOTH points."),
    EvidenceMethod(method_id="single-commodity-absence-no-cross-contact-v1", statements=("absent",),
                   description="CANDIDATE: the record documents one raw / dry unprocessed commodity that is not fresh "
                               "produce (raw egg, raw fish, raw nuts, dry grains, dry pulses); groups that are not that "
                               "commodity are absent as INGREDIENTS. Cross-contact is NOT assessed, so these groups "
                               "stay unknown even after approval of this method."),
]

PRESENT = {
    748967: (("eggs", "USDA description 'Eggs, Grade A, Large, egg whole' (hen's egg; Annex II point 3)"),),
    328637: (("milk", "USDA description 'Cheese, cheddar' (milk product; Annex II point 7)"),),
    328841: (("milk", "USDA description 'Cheese, cottage, lowfat, 2% milkfat'"),),
    329370: (("milk", "USDA description 'Cheese, mozzarella, low moisture, part-skim'"),),
    746772: (("milk", "USDA description 'Milk, lowfat, fluid, 1% milkfat'"),),
    330137: (("milk", "USDA description 'Yogurt, Greek, plain, nonfat' (milk product)"),),
    333374: (("fish", "USDA description 'Fish, haddock, raw'"),),
    2684440: (("fish", "USDA description 'Fish, salmon, sockeye, wild caught, raw'"),),
    334194: (("fish", "USDA description 'Fish, tuna, light, canned in water'"),),
    323294: (("tree_nuts", "USDA description 'Nuts, almonds, dry roasted' (almonds; Annex II point 8)"),),
    2346394: (("tree_nuts", "USDA description 'Nuts, walnuts, English' (walnuts; Annex II point 8)"),),
    2262072: (("peanuts", "USDA description 'Peanut butter, creamy' (Annex II point 5)"),),
    2758994: (("cereals_containing_gluten", "USDA description 'Bread, 100% whole wheat' (wheat; Annex II point 1)"),),
    2759000: (("cereals_containing_gluten", "USDA description 'Pasta, dry, whole grain, spaghetti' - durum / "
                                            "wheat pasta assumed for PRESENCE only (fail safe); grain not stated"),),
    2346396: (("cereals_containing_gluten", "USDA description 'Oats, whole grain, rolled' (oats are named in Annex II "
                                            "point 1)"),),
}
# fdc_id -> composition class (written per food, with the reason in the approval package)
FRESH_PRODUCE = {1750341, 1105314, 747447, 2258587, 2346406, 746769, 746770, 790646, 325430, 746773, 2346403,
                 1999632, 2685568, 2346409, 2346404, 321360}
RAW_COMMODITY_OTHER = {748967, 333374, 2684440, 2346394, 2644283, 2512380, 2512381, 2346396}
PROCESSED_OR_MULTI = {321611, 2758994, 328637, 328841, 329370, 331960, 2644288, 334194, 746772, 323294, 2759000,
                      2262072, 332282, 746785, 330137}


def build():
    src = load_usda_foundation_source()
    refs = json.loads((ROOT / "data" / "phase3_drafts" / "food_reviews_draft.json").read_text(encoding="utf-8"))
    ids = sorted(int(r["food_ref"].split(":")[1]) for r in refs)
    assert set(ids) == FRESH_PRODUCE | RAW_COMMODITY_OTHER | PROCESSED_OR_MULTI, "every food is classified once"
    assert not (FRESH_PRODUCE & RAW_COMMODITY_OTHER or FRESH_PRODUCE & PROCESSED_OR_MULTI or
                RAW_COMMODITY_OTHER & PROCESSED_OR_MULTI)
    ev = []
    for fid in ids:
        ref = f"usda_fdc:{fid}"
        name = src[ref].name_en
        present = {g for g, _ in PRESENT.get(fid, ())}
        for g, why in PRESENT.get(fid, ()):
            ev.append(AllergenEvidence(evidence_id=f"AE-{fid}-{g.upper().replace('_', '-')}-P", food_ref=ref,
                                       allergen=g, status="present", source_id="usda-fdc-foundation-2026-10-29",
                                       method_id="identity-presence-v1", reference=why, recorded_by=BY,
                                       recorded_at=RECORDED))
        if fid in FRESH_PRODUCE or fid in RAW_COMMODITY_OTHER:
            fresh = fid in FRESH_PRODUCE
            for g in ALLERGEN_GROUPS:
                if g in present:
                    continue
                ev.append(AllergenEvidence(
                    evidence_id=f"AE-{fid}-{g.upper().replace('_', '-')}-A", food_ref=ref, allergen=g, status="absent",
                    cross_contact="excluded" if fresh else "not_assessed", source_id="usda-fdc-foundation-2026-10-29",
                    method_id="single-commodity-absence-v1" if fresh else "single-commodity-absence-no-cross-contact-v1",
                    reference=f"USDA Foundation record '{name}' documents one unprocessed commodity"[:400],
                    recorded_by=BY, recorded_at=RECORDED))
    es = AllergenEvidenceSet(
        evidence_set_id="gmp-allergen-evidence", version="1.0.0", data_use="production", status="candidate",
        sources=tuple(SOURCES), methods=tuple(METHODS), evidence=tuple(ev),
        notes=("CANDIDATE evidence prepared by the engineering team - nothing is approved.",
               "Processed and multi-ingredient foods carry no absence evidence: product label data are required.",
               "Unknown is never treated as absent; a food name alone is never evidence."))
    problems = evidence_problems(es, {f"usda_fdc:{i}" for i in ids})
    assert not problems, problems
    return es


def main():
    es = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(json.loads(es.model_dump_json()), indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                   encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(es.evidence)} candidate statements, sha256 {es.sha256}")


if __name__ == "__main__":
    main()
