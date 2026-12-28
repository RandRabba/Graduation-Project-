#!/usr/bin/env python3
"""Build the pinned USDA FoodData Central FOUNDATION FOODS source file for GMP (Phase 3). Reproducible, offline.

    python scripts/build_usda_foundation_source.py --foundation-zip <FoodData_Central_foundation_food_csv_2026-10-29.zip>
        --sr-legacy-zip <FoodData_Central_sr_legacy_food_csv_2018-04.zip>

Reads the two official USDA zips directly (nothing is extracted), refuses any zip whose SHA-256 differs from the pin,
and writes data/usda_foundation/usda_fdc_foundation_2026-10-29.source.json:
* every Foundation food (foundation_food.csv) with its FDC id, NDB number, description, USDA category, publication date;
* EVERY published nutrient value of that food exactly as published (USDA nutrient id, number, name, unit, amount,
  data points, min / max / median, footnote) and its derivation (code + USDA description). A value USDA does not
  publish is simply absent (missing stays missing; nothing is zero-filled or computed);
* USDA household portions (measure, gram weight) - measures, not recommended servings;
* the source decision for the food (USDA primary for international / generic foods; Bahrain excluded pending written
  permission; no cross-source matching or fallback).
The Foundation zip has no derivation description table; the descriptions come from the SR Legacy zip of the same FDC
system (food_nutrient_derivation.csv, ids shared across FDC). Both datasets: USDA ARS, public domain (CC0 1.0).
"""
import argparse
import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "2026-10-29"
PINS = {
    "foundation": {"file": "FoodData_Central_foundation_food_csv_2026-10-29.zip",
                   "sha256": "c3158a5d1b758f56ef20ec76d93603d2bf872e739d51f5f3079e3ef46181351a",
                   "url": "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_foundation_food_csv_2026-10-29.zip"},
    "sr_legacy": {"file": "FoodData_Central_sr_legacy_food_csv_2018-04.zip",
                  "sha256": "b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0",
                  "url": "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip"},
}
OUT = ROOT / "data" / "usda_foundation" / f"usda_fdc_foundation_{RELEASE}.source.json"
SOURCE_DECISION = {
    "source": "usda_fdc_foundation",
    "rule": "USDA FoodData Central is the primary source for international and generic foods (GMP Phase 3 decision, "
            "2026-12-27)",
    "bahrain_fct": "excluded - not imported or distributed until the Ministry of Health gives written permission",
    "matching": "direct USDA Foundation record; no cross-source matching, fallback, averaging or substitution",
    "regional_use": "not assessed - a USDA record is NOT a verified match for an Arabic / Middle Eastern / regional "
                    "dish; the reviewer decides before such use",
}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rows(z: zipfile.ZipFile, suffix: str):
    name = next(n for n in z.namelist() if n.endswith("/" + suffix) or n == suffix)
    with z.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))


def _num(text: str):
    text = (text or "").strip()
    return float(text) if text else None


def build(foundation_zip: Path, sr_zip: Path) -> dict:
    for key, path in (("foundation", foundation_zip), ("sr_legacy", sr_zip)):
        if _sha(path) != PINS[key]["sha256"]:
            raise SystemExit(f"{path}: SHA-256 differs from the pinned USDA file ({key}); nothing written")
    fz, sz = zipfile.ZipFile(foundation_zip), zipfile.ZipFile(sr_zip)
    derivation = {r["id"]: {"code": r["code"], "description": r["description"]}
                  for r in _rows(sz, "food_nutrient_derivation.csv")}
    nutrient = {r["id"]: r for r in _rows(fz, "nutrient.csv")}
    category = {r["id"]: r["description"] for r in _rows(fz, "food_category.csv")}
    unit = {r["id"]: r["name"] for r in _rows(fz, "measure_unit.csv")}
    foundation = {r["fdc_id"]: r for r in _rows(fz, "foundation_food.csv")}
    food = {r["fdc_id"]: r for r in _rows(fz, "food.csv") if r["fdc_id"] in foundation}
    values: dict[str, list] = {f: [] for f in foundation}
    unknown_ids: set[int] = set()
    for r in _rows(fz, "food_nutrient.csv"):
        if r["fdc_id"] not in foundation:
            continue
        n = nutrient.get(r["nutrient_id"])           # an id missing from USDA's own nutrient.csv: kept, not guessed
        if n is None:
            unknown_ids.add(int(r["nutrient_id"]))
            n = {"nutrient_nbr": None, "name": None, "unit_name": None}
        d = derivation.get(r["derivation_id"] or "")
        values[r["fdc_id"]].append({
            "nutrient_id": int(r["nutrient_id"]), "nutrient_number": n["nutrient_nbr"], "name": n["name"],
            "unit": n["unit_name"], "amount": _num(r["amount"]), "data_points": _num(r["data_points"]),
            "min": _num(r["min"]), "max": _num(r["max"]), "median": _num(r["median"]),
            "footnote": (r["footnote"] or "").strip() or None,
            "derivation_id": int(r["derivation_id"]) if r["derivation_id"] else None,
            "derivation_code": d["code"] if d else None, "derivation_description": d["description"] if d else None})
    portions: dict[str, list] = {f: [] for f in foundation}
    for r in _rows(fz, "food_portion.csv"):
        if r["fdc_id"] in foundation and _num(r["gram_weight"]):
            portions[r["fdc_id"]].append({
                "portion_id": int(r["id"]), "amount": _num(r["amount"]), "measure_unit": unit.get(r["measure_unit_id"]),
                "portion_description": (r["portion_description"] or "").strip(), "modifier": (r["modifier"] or "").strip(),
                "gram_weight": _num(r["gram_weight"]), "data_points": _num(r["data_points"])})
    foods = []
    for fdc in sorted(foundation, key=int):
        f = food[fdc]
        foods.append({
            "fdc_id": int(fdc), "ndb_number": foundation[fdc]["NDB_number"] or None, "description": f["description"],
            "usda_category": category.get(f["food_category_id"]), "publication_date": f["publication_date"],
            "data_type": "Foundation", "basis_amount": 100, "basis_unit": "g",
            "values": sorted(values[fdc], key=lambda v: (v["nutrient_id"], v["derivation_id"] or 0)),
            "portions": sorted(portions[fdc], key=lambda p: p["portion_id"]),
            "source_decision": SOURCE_DECISION})
    return {
        "schema_version": "1.0.0", "source_id": "usda_fdc_foundation", "release": RELEASE,
        "publisher": "U.S. Department of Agriculture, Agricultural Research Service (FoodData Central)",
        "licence": "CC0 1.0 Universal (public domain) - fdc.nal.usda.gov/api-guide (Licensing)",
        "citation": "U.S. Department of Agriculture, Agricultural Research Service. FoodData Central, Foundation Foods "
                    f"({RELEASE}). fdc.nal.usda.gov.",
        "files": PINS, "derivation_descriptions_from": "SR Legacy 2018-04 food_nutrient_derivation.csv (same FDC ids)",
        "nutrient_ids_missing_from_nutrient_table": sorted(unknown_ids),
        "foods": foods}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--foundation-zip", type=Path, required=True)
    ap.add_argument("--sr-legacy-zip", type=Path, required=True)
    a = ap.parse_args(argv)
    doc = build(a.foundation_zip, a.sr_legacy_zip)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(ROOT)}: {len(doc['foods'])} foods, sha256 {hashlib.sha256(text.encode()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
