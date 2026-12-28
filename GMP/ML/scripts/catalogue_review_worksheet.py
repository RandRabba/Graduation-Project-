"""BFCT review worksheet + catalogue coverage report (food catalogue Phase 2). READ-ONLY on the frozen BFCT file.

    python scripts/catalogue_review_worksheet.py --bfct <path to bahrain_food_database.json> --out docs/food_data/catalogue

Writes (never overwrites without --force):
  bfct_review_worksheet.json   every record: ids, names, aliases, ALL 38 nutrients (state / value / unit / printed),
                               basis (stored + printed), recipe text VERBATIM, parsed lines marked "unverified",
                               missing quantities, serving / allergen / dietary / nutrition / review status, the
                               human decisions required
  bfct_review_worksheet.md     the same for people (one section per record)
  catalogue_coverage.json/.md  counts per review need + the builder's exclusion reasons (current reviews: none)

The parsed recipe quantities are an automatic reading of the text: UNVERIFIED suggestions for the reviewer, never
data. The BFCT licence is NOT verified: these files are for internal project review only (do not publish).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from dms_ml.meal_plan.catalogue_publish import publish  # noqa: E402
from dms_ml.meal_plan.catalogue_review import REQUIRED_NUTRIENTS  # noqa: E402
from dms_ml.meal_plan.catalogue_source import BFCT_PINNED_SHA256, load_bfct_source  # noqa: E402

ENGINE5 = ("energy_kcal", "carbohydrate_g", "protein_g", "fat_g", "fiber_g")
NOTE = ("INTERNAL REVIEW DOCUMENT - BFCT 2025 licence NOT verified; do not publish. Parsed recipe quantities are "
        "UNVERIFIED automatic readings of the printed text.")


def decisions_for(rec) -> list[str]:
    out = []
    if rec.basis_ambiguous:
        out.append("measurement basis: printed 'per 100 (ml/100, g/100 ...)' - decide whether the stored per 100 g "
                   "basis is correct")
    out += ["serving size(s): none in the source", "allergen review (14 EU codes)",
            "dietary attributes (vegetarian / vegan / gluten-free / lactose-free)"]
    flags = [f for f in rec.quality_flags if f.split(":")[0] in ("medium", "high")]
    if rec.data_status in ("needs_manual_review", "no_nutrient_data") or flags:
        out.append(f"nutritional data: source status {rec.data_status}" + (f"; flags {', '.join(flags)}" if flags
                                                                          else ""))
    else:
        out.append("nutritional data: accept the source values for planning")
    missing = [k for k in REQUIRED_NUTRIENTS if rec.nutrients[k].state != "reported"]
    if missing:
        out.append(f"required nutrients not reported: {', '.join(missing)} (cannot be published)")
    if not rec.name_ar:
        out.append("Arabic name: none in the source")
    if rec.recipe_text is not None and rec.missing_quantities:
        out.append(f"recipe: {len(rec.missing_quantities)} of {len(rec.parsed_items)} lines without a readable "
                   "quantity (only needed if the dish is used as a calculated recipe)")
    return out


def worksheet_entry(rec) -> dict:
    return {
        "food_ref": rec.food_ref, "food_id": rec.food_id, "name_en": rec.name_en, "name_ar": rec.name_ar,
        "aliases": list(rec.aliases), "food_type": rec.food_type, "category": rec.category,
        "basis": {"amount": rec.basis_amount, "unit": rec.basis_unit, "as_printed": rec.basis_as_printed,
                  "ambiguous": rec.basis_ambiguous},
        "source_data_status": rec.data_status, "quality_flags": list(rec.quality_flags),
        "nutrients": {k: {"state": n.state, "value": n.value, "limit": n.limit, "unit": n.unit, "printed": n.printed,
                          "published_for_type": n.published_for_type} for k, n in rec.nutrients.items()},
        "recipe_text_verbatim": rec.recipe_text,
        "recipe_lines": [{"text": p.text, "quantity": p.quantity, "unit": p.unit, "name": p.name,
                          "verification": p.verification, "issue": p.issue} for p in rec.parsed_items],
        "missing_quantities": list(rec.missing_quantities),
        "serving_status": "none_in_source", "allergen_status": "unreviewed", "dietary_status": "unreviewed",
        "review_status": "imported (no review recorded)", "required_decisions": decisions_for(rec),
        "source_record_sha256": rec.record_sha256,
    }


def _fmt(n):
    if n["state"] == "reported":
        return f"{n['value']:g} {n['unit'] or ''}".strip()
    if n["state"] == "below_limit":
        return f"<{n['limit']:g} (below_limit)"
    return n["state"]


def worksheet_md(entries) -> str:
    lines = ["# BFCT 2025 review worksheet (all records)", "", f"> {NOTE}", "",
             f"Source SHA-256 `{BFCT_PINNED_SHA256}`. Status of every record today: **imported, no review**.", ""]
    for e in entries:
        lines += [f"## {e['food_id']} - {e['name_en']}" + (f" / {e['name_ar']}" if e["name_ar"] else ""), "",
                  f"- Type: {e['food_type']} ({e['category']}); aliases: {', '.join(e['aliases']) or 'none'}",
                  f"- Basis: {e['basis']['amount']:g} {e['basis']['unit']} as stored; printed: "
                  f"{e['basis']['as_printed']!s}" + (" - **AMBIGUOUS**" if e["basis"]["ambiguous"] else ""),
                  f"- Source status: {e['source_data_status']}; flags: {', '.join(e['quality_flags']) or 'none'}",
                  "- Engine nutrients: " + "; ".join(f"{k} {_fmt(e['nutrients'][k])}" for k in ENGINE5),
                  "- All source nutrients: " + "; ".join(f"{k} {_fmt(n)}" for k, n in e["nutrients"].items()
                                                         if k not in ENGINE5)]
        if e["recipe_text_verbatim"] is not None:
            lines.append(f"- Recipe text (verbatim): \"{e['recipe_text_verbatim']}\"")
            lines.append("- Recipe lines (parsed, **unverified**): " + "; ".join(
                f"{r['text']!r} -> " + (f"{r['quantity']:g} {r['unit']} {r['name']}" if r["quantity"] is not None
                                        else f"({r['issue']})") for r in e["recipe_lines"]))
        lines.append("- Serving: none in source | Allergens: unreviewed | Dietary: unreviewed | Review: imported")
        lines.append("- Decisions required: " + " / ".join(e["required_decisions"]))
        lines.append("")
    return "\n".join(lines)


def coverage(source, result) -> dict:
    recs = list(source.values())
    complete5 = [r for r in recs if all(r.nutrients[k].state == "reported" for k in ENGINE5)]
    req = [r for r in recs if all(r.nutrients[k].state == "reported" for k in REQUIRED_NUTRIENTS)]
    flagged = [r for r in recs if r.data_status in ("needs_manual_review", "no_nutrient_data")
               or any(f.split(":")[0] in ("medium", "high") for f in r.quality_flags)]
    reasons = Counter(reason for x in result.exclusions for reason in x.reasons)
    return {
        "total_source_records": len(recs),
        "by_type": dict(Counter(r.food_type for r in recs)),
        "complete_records_all_5_engine_nutrients_reported": len(complete5),
        "records_with_energy_and_carbohydrate_reported": len(req),
        "incomplete_records_some_engine_nutrient_not_reported": len(recs) - len(complete5),
        "records_requiring_measurement_basis_review": sum(r.basis_ambiguous for r in recs),
        "records_requiring_serving_size_review": len(recs),
        "records_requiring_allergen_review": len(recs),
        "records_requiring_dietary_review": len(recs),
        "records_with_source_issues_requiring_nutritional_review": len(flagged),
        "records_requiring_nutritional_acceptance_before_approval": len(recs),
        "records_without_arabic_name": sum(not r.name_ar for r in recs),
        "recipes_in_annex": sum(r.recipe_text is not None for r in recs),
        "recipes_with_every_line_quantified_unverified": sum(1 for r in recs if r.recipe_text is not None
                                                             and not r.missing_quantities),
        "approved_records": 0 if result.catalogue is None else len(result.catalogue.foods),
        "published_records": len(result.published_foods),
        "published_templates": len(result.published_templates),
        "exclusion_reasons": dict(reasons),
        "note": NOTE,
    }


def coverage_md(c) -> str:
    rows = [f"| {k.replace('_', ' ')} | {v} |" for k, v in c.items() if not isinstance(v, (dict, str))]
    return "\n".join(["# Food catalogue coverage report (BFCT 2025)", "", f"> {c['note']}", "",
                      "| Measure | Count |", "|---|---|", *rows, "",
                      f"By type: {c['by_type']}", "", "## Builder exclusion reasons (current reviews: none)", "",
                      *[f"- `{k}`: {v}" for k, v in sorted(c["exclusion_reasons"].items())], ""])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bfct", required=True)
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "food_data" / "catalogue")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    source = load_bfct_source(a.bfct)
    entries = [worksheet_entry(r) for _, r in sorted(source.items())]
    result = publish(source, [], [], [], catalogue_id="bfct-reviewed", registry_id="bfct-templates", version="0.0.0",
                     data_use="production")
    cov = coverage(source, result)
    a.out.mkdir(parents=True, exist_ok=True)
    files = {"bfct_review_worksheet.json": json.dumps({"note": NOTE, "source_sha256": BFCT_PINNED_SHA256,
                                                        "records": entries}, ensure_ascii=False, indent=1),
             "bfct_review_worksheet.md": worksheet_md(entries),
             "catalogue_coverage.json": json.dumps(cov, ensure_ascii=False, indent=1),
             "catalogue_coverage.md": coverage_md(cov)}
    for name, text in files.items():
        path = a.out / name
        if path.exists() and not a.force:
            sys.exit(f"{path} exists (use --force to regenerate)")
        path.write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in cov.items() if k != "note"}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
