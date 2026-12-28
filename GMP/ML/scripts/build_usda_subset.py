"""Build the GMP basic-ingredient USDA subset from the PINNED USDA FoodData Central SR Legacy release (April 2018).

    python scripts/build_usda_subset.py --zip <FoodData_Central_sr_legacy_food_csv_2018-04.zip> \
        --out data/usda_subset/gmp_basic_ingredients_v1.json

* Source: U.S. Department of Agriculture, Agricultural Research Service. FoodData Central (SR Legacy, final release
  April 2018), fdc.nal.usda.gov - public domain, CC0 1.0 ("we request that users list FoodData Central as the
  source"). The zip is read in place (never extracted or changed); its SHA-256 must equal SOURCE_ZIP_SHA256.
* Exactly the 25 FDC IDs approved for the ENGINEERING DEMO (decision D1, 2026-12-23). Values, units, descriptions,
  publication dates, derivation codes and household measures are copied VERBATIM. Nothing is computed, converted,
  rounded or filled in: a nutrient without a value is "not_reported"; a value without a derivation code records
  stated=False.
* The subset is labelled data_use / review_status "synthetic_test": approved for the isolated demo only, NOT for
  patients (allergen and dietary reviews have not been done; allergen_review stays "unreviewed").
* Writes the subset JSON and a sidecar ``<name>.source.json`` (zip SHA-256, files, citation, IDs, subset
  SHA-256). Refuses to overwrite existing files.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from dms_ml.meal_plan.catalogue import UsdaSubset  # noqa: E402

SOURCE_ZIP_SHA256 = "b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0"
SOURCE_URL = "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip"
FOLDER = "FoodData_Central_sr_legacy_food_csv_2018-04/"
CITATION = ("U.S. Department of Agriculture, Agricultural Research Service. FoodData Central (SR Legacy, April 2018). "
            "fdc.nal.usda.gov. Public domain (CC0 1.0).")
# USDA nutrient NUMBER -> key (energy 208 kcal, carbohydrate by difference 205, protein 203, fat 204, fibre 291)
ENGINE_NUMBERS = {"208": "energy_kcal", "205": "carbohydrate_g", "203": "protein_g", "204": "fat_g", "291": "fiber_g"}
EXTRA_NUMBERS = {"269": "sugars_g", "307": "sodium_mg"}
# The 25 records approved for the engineering demo (key -> FDC ID); the description is checked too.
FDC_IDS = {
    "rice_white_raw": (169756, "Rice, white, long-grain, regular, raw, unenriched"),
    "rice_white_cooked": (169757, "Rice, white, long-grain, regular, unenriched, cooked without salt"),
    "chicken_breast_raw": (171077, "Chicken, broiler or fryers, breast, skinless, boneless, meat only, raw"),
    "chicken_breast_roasted": (171477, "Chicken, broilers or fryers, breast, meat only, cooked, roasted"),
    "egg_raw": (171287, "Egg, whole, raw, fresh"),
    "egg_hard_boiled": (173424, "Egg, whole, cooked, hard-boiled"),
    "lentils_raw": (172420, "Lentils, raw"),
    "lentils_boiled": (172421, "Lentils, mature seeds, cooked, boiled, without salt"),
    "chickpeas_raw": (173756, "Chickpeas (garbanzo beans, bengal gram), mature seeds, raw"),
    "chickpeas_boiled": (173757, "Chickpeas (garbanzo beans, bengal gram), mature seeds, cooked, boiled, without salt"),
    "milk_whole": (171265, "Milk, whole, 3.25% milkfat, with added vitamin D"),
    "yogurt_plain_whole": (171284, "Yogurt, plain, whole milk"),
    "yogurt_plain_low_fat": (170886, "Yogurt, plain, low fat"),
    "pita_white": (174915, "Bread, pita, white, enriched"),
    "pita_whole_wheat": (174916, "Bread, pita, whole-wheat"),
    "potato_boiled": (170440, "Potatoes, boiled, cooked without skin, flesh, without salt"),
    "potato_raw": (170026, "Potatoes, flesh and skin, raw"),
    "tomato": (170457, "Tomatoes, red, ripe, raw, year round average"),
    "cucumber": (168409, "Cucumber, with peel, raw"),
    "lettuce_romaine": (169247, "Lettuce, cos or romaine, raw"),
    "onion": (170000, "Onions, raw"),
    "apple": (171688, "Apples, raw, with skin (Includes foods for USDA's Food Distribution Program)"),
    "banana": (173944, "Bananas, raw"),
    "orange": (169097, "Oranges, raw, all commercial varieties"),
    "olive_oil": (171413, "Oil, olive, salad or cooking"),
}


def _rows(z: zipfile.ZipFile, name: str):
    with z.open(FOLDER + name) as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8"))


def _num(text: str) -> float:
    return float(text)               # the CSV text as published (e.g. "28.17" -> 28.17); no rounding


def build(zip_path: Path) -> tuple[UsdaSubset, dict]:
    raw = zip_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SOURCE_ZIP_SHA256:
        raise SystemExit(f"the zip is not the pinned SR Legacy release (sha256 {digest})")
    z = zipfile.ZipFile(io.BytesIO(raw))
    wanted = {str(fid): key for key, (fid, _) in FDC_IDS.items()}
    foods = {r["fdc_id"]: r for r in _rows(z, "food.csv") if r["fdc_id"] in wanted}
    for key, (fid, desc) in FDC_IDS.items():
        if str(fid) not in foods:
            raise SystemExit(f"{key}: FDC ID {fid} is not in the release")
        if foods[str(fid)]["description"] != desc or foods[str(fid)]["data_type"] != "sr_legacy_food":
            raise SystemExit(f"{key}: FDC ID {fid} is {foods[str(fid)]['description']!r}, expected {desc!r}")
    nutrients = {r["id"]: r for r in _rows(z, "nutrient.csv")}
    derivations = {r["id"]: r for r in _rows(z, "food_nutrient_derivation.csv")}
    units = {r["id"]: r["name"] for r in _rows(z, "measure_unit.csv")}
    values: dict[str, dict] = {fid: {} for fid in foods}
    for r in _rows(z, "food_nutrient.csv"):
        if r["fdc_id"] not in foods:
            continue
        n = nutrients.get(r["nutrient_id"])
        if n is None or n["nutrient_nbr"] not in {**ENGINE_NUMBERS, **EXTRA_NUMBERS}:
            continue
        d = derivations.get(r["derivation_id"]) if r["derivation_id"] else None
        if r["amount"] == "":
            continue                                            # no value -> stays not_reported
        values[r["fdc_id"]][n["nutrient_nbr"]] = {
            "state": "reported", "value": _num(r["amount"]), "nutrient_number": n["nutrient_nbr"],
            "unit": n["unit_name"],
            "derivation": ({"stated": True, "code": d["code"], "description": d["description"][:300]} if d
                           else {"stated": False})}
    portions: dict[str, list] = {fid: [] for fid in foods}
    for r in _rows(z, "food_portion.csv"):
        if r["fdc_id"] in foods:
            portions[r["fdc_id"]].append({
                "portion_id": int(r["id"]), "seq_num": int(r["seq_num"]) if r["seq_num"] else None,
                "amount": _num(r["amount"]), "measure_unit": units.get(r["measure_unit_id"], r["measure_unit_id"]),
                "modifier": r["modifier"], "portion_description": r["portion_description"],
                "gram_weight": _num(r["gram_weight"])})
    out_foods = []
    for key, (fid, _) in FDC_IDS.items():
        f, v = foods[str(fid)], values[str(fid)]
        out_foods.append({
            "fdc_id": fid, "description": f["description"], "data_type": "SR Legacy",
            "publication_date": f["publication_date"],
            "nutrients": {k: v.get(num, {"state": "not_reported"}) for num, k in ENGINE_NUMBERS.items()},
            "extra_nutrients": {k: v.get(num, {"state": "not_reported"}) for num, k in EXTRA_NUMBERS.items()},
            "allergen_review": "unreviewed",
            "portions": sorted(portions[str(fid)], key=lambda p: (p["seq_num"] or 0, p["portion_id"]))})
    subset = UsdaSubset.model_validate({
        "subset_id": "gmp-basic-ingredients", "version": "1.0.0",
        "fdc_release": "SR Legacy 2018-04 (zip sha256 b8081729)", "data_use": "synthetic_test",
        "review_status": "synthetic_test", "reviewed_by": None, "foods": out_foods})
    source_record = {
        "subset_id": subset.subset_id, "version": subset.version, "subset_sha256": subset.sha256,
        "label": "ENGINEERING DEMO ONLY (decision D1, 2026-12-23) - not reviewed for patients: allergen and dietary "
                 "reviews not done; household measures are measures, not recommended servings",
        "source": {"url": SOURCE_URL, "zip_sha256": SOURCE_ZIP_SHA256, "folder": FOLDER,
                   "files": ["food.csv", "nutrient.csv", "food_nutrient.csv", "food_nutrient_derivation.csv",
                             "food_portion.csv", "measure_unit.csv"],
                   "release": "SR Legacy, final release April 2018 (not updated)", "licence": "CC0 1.0 / public domain",
                   "citation": CITATION},
        "nutrient_numbers": {"engine": ENGINE_NUMBERS, "extra": EXTRA_NUMBERS},
        "records": {key: fid for key, (fid, _) in FDC_IDS.items()},
        "builder": "scripts/build_usda_subset.py",
    }
    return subset, source_record


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--zip", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=REPO / "data" / "usda_subset" / "gmp_basic_ingredients_v1.json")
    a = ap.parse_args(argv)
    subset, source_record = build(a.zip)
    side = a.out.with_name(a.out.stem + ".source.json")
    for p in (a.out, side):
        if p.exists():
            raise SystemExit(f"{p} exists - never overwritten (write a new version instead)")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(subset.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    side.write_text(json.dumps(source_record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"subset_sha256": subset.sha256, "foods": len(subset.foods), "out": str(a.out)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
