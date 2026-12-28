#!/usr/bin/env python3
"""Allergen vocabulary + ingredient allergen data layer (R1): create, re-fingerprint, check.

    python scripts/build_allergen_data.py --init    # create ingredient_allergens.json (every ingredient UNREVIEWED);
                                                    # refuses to overwrite an existing file
    python scripts/build_allergen_data.py           # after a reviewed edit: recompute both fingerprints, validate,
                                                    # write the JSON schemas
    python scripts/build_allergen_data.py --check   # validate only (exit 1 if anything is stale or inconsistent,
                                                    # or if the files are not the APPROVED, pinned versions)

Recomputing a checksum does NOT approve anything (R1 audit M3): production code accepts the files only when their
version and checksum are pinned in dms_ml/recommend/allergen_approvals.py. After a reviewed edit, bump the version,
run this script (it prints the checksums) and add the pin - and the new PRODUCTION_APPROVALS_SHA256 - in a
reviewed code change.

Files: dms_ml/recommend/allergen_vocabulary.json (hand-maintained), dms_ml/recommend/ingredient_allergens.json
(hand-reviewed records), docs/meal_recommendation/schemas/{AllergenVocabulary,IngredientAllergenData}.schema.json.
Reads data/food_nutrition.csv (never writes it). Allergen values are NEVER generated here: --init writes only
"unreviewed" records without values; reviewed values must be entered by a reviewer.
"""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dms_ml.recommend.allergens import (ALLERGEN_DATA_PATH, VOCABULARY_PATH,  # noqa: E402
                                        AllergenPolicyError, AllergenVocabulary, IngredientAllergenData,
                                        approvals_fingerprint,
                                        build_ingredient_allergen_data, catalog_composition_sha256, data_fingerprint,
                                        parse_allergen_vocabulary, parse_ingredient_allergen_data, strict_json_loads,
                                        trusted_allergen_context, vocabulary_fingerprint)
from dms_ml.recommend.catalog import load_dish_catalog  # noqa: E402

TABLE = ROOT / "data" / "food_nutrition.csv"
SCHEMA_DIR = ROOT / "docs" / "meal_recommendation" / "schemas"
SCHEMAS = {"AllergenVocabulary": AllergenVocabulary, "IngredientAllergenData": IngredientAllergenData}


def table_sha() -> str:
    return hashlib.sha256(TABLE.read_bytes()).hexdigest()


def table_rows() -> list[tuple[str, str]]:
    with TABLE.open(encoding="utf-8", newline="") as f:
        return [(r["ingredient_id"], r["ingredient_name"]) for r in csv.DictReader(f)]


def dump(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def refingerprinted() -> dict[Path, str]:
    vocab = strict_json_loads(VOCABULARY_PATH.read_bytes())          # duplicate keys rejected (R1 audit L1)
    vocab["entries_sha256"] = vocabulary_fingerprint(vocab)
    data = strict_json_loads(ALLERGEN_DATA_PATH.read_bytes())
    data["entries_sha256"] = data_fingerprint(data["ingredients"])
    out = {VOCABULARY_PATH: dump(vocab), ALLERGEN_DATA_PATH: dump(data)}
    out.update({SCHEMA_DIR / f"{n}.schema.json": json.dumps(m.model_json_schema(), indent=1) + "\n"
                for n, m in SCHEMAS.items()})
    return out


def validate(texts: dict[Path, str]) -> list[str]:
    problems = []
    vocab = parse_allergen_vocabulary(texts[VOCABULARY_PATH])
    data = parse_ingredient_allergen_data(texts[ALLERGEN_DATA_PATH])
    if data.vocabulary_version != vocab.vocabulary_version:
        problems.append("ingredient_allergens.json refers to another vocabulary version")
    if data.ingredient_table_sha256 != table_sha():
        problems.append("ingredient_allergens.json was built for a different data/food_nutrition.csv")
    if [(r.ingredient_id, r.ingredient_name) for r in data.ingredients] != sorted(table_rows()):
        problems.append("ingredient IDs / names differ from data/food_nutrition.csv")
    return problems


def approval_problems() -> list[str]:
    """The files on disk must be exactly the pinned, approved versions (same check as production)."""
    try:
        trusted_allergen_context(load_dish_catalog())
    except AllergenPolicyError as e:
        return [f"not approved: {e}"]
    return []


def print_checksums(texts: dict[Path, str]) -> None:
    vocab = parse_allergen_vocabulary(texts[VOCABULARY_PATH])
    data = parse_ingredient_allergen_data(texts[ALLERGEN_DATA_PATH])
    catalog = load_dish_catalog()
    print("checksums to pin in dms_ml/recommend/allergen_approvals.py (only after review):")
    print(f"  vocabularies   {vocab.vocabulary_version}  {vocab.entries_sha256}")
    print(f"  allergen_data  {data.data_version}  {data.entries_sha256}")
    print(f"  catalogs       {catalog.catalog_version}  {catalog_composition_sha256(catalog)}")
    from dms_ml.recommend import allergen_approvals
    print("after editing PRODUCTION_APPROVALS, set PRODUCTION_APPROVALS_SHA256 to:",
          approvals_fingerprint(allergen_approvals.PRODUCTION_APPROVALS))


def init() -> None:
    if ALLERGEN_DATA_PATH.exists():
        sys.exit(f"{ALLERGEN_DATA_PATH.relative_to(ROOT)} exists; --init never overwrites reviewed data")
    version = strict_json_loads(VOCABULARY_PATH.read_bytes())["vocabulary_version"]   # checked by the build
    records = [{"ingredient_id": i, "ingredient_name": n, "review_status": "unreviewed"} for i, n in table_rows()]
    data = build_ingredient_allergen_data(records, data_version="1.0.0", vocabulary_version=version,
                                          ingredient_table_sha256=table_sha())
    ALLERGEN_DATA_PATH.write_text(dump(data.model_dump(mode="json")), encoding="utf-8", newline="\n")
    print("wrote", ALLERGEN_DATA_PATH.relative_to(ROOT), f"({len(records)} unreviewed records)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate only; do not write")
    ap.add_argument("--init", action="store_true", help="create the all-unreviewed data layer if it does not exist")
    args = ap.parse_args()
    if args.init:
        init()
        return
    outputs = refingerprinted()
    problems = validate(outputs)
    if args.check:
        stale = [str(p.relative_to(ROOT)) for p, text in outputs.items()
                 if not p.exists() or p.read_text(encoding="utf-8") != text]
        problems += [f"out of date: {stale}"] if stale else []
        problems += approval_problems() if not problems else []
        print("up to date" if not problems else "\n".join(problems))
        sys.exit(1 if problems else 0)
    if problems:
        sys.exit("\n".join(problems))
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print("wrote", path.relative_to(ROOT))
    print_checksums(outputs)
    for problem in approval_problems():
        print(problem, "- production will refuse these files until a reviewed pin is added")


if __name__ == "__main__":
    main()
