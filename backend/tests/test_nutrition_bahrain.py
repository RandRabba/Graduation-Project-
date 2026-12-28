"""Bahrain Food Composition Database loader (Meal Analysis, Phase 1). Offline; the dataset file is only read.

Tests that need a broken or different file build a tiny SYNTHETIC dataset in pytest's tmp_path (fictional foods,
not Bahrain data)."""
import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from app.core.config import settings
from app.services.nutrition.bahrain import (BahrainDatasetError, bahrain_dataset_from_settings, load_bahrain_dataset,
                                            normalize_phrase)
from app.services.nutrition.models import (BasisUnit, FoodKind, ReviewStatus, Source, USABLE_REVIEW_STATUSES,
                                           ValueStatus)

PATH = Path(settings.BAHRAIN_FCT_PATH)
PINNED = "8d63f77cd2b024f5e296981acd9f23ac07b9b318511dd9afd35896685c7af74a"


@pytest.fixture(scope="module")
def raw():
    return json.loads(PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ds():
    return load_bahrain_dataset(PATH, settings.BAHRAIN_FCT_SHA256)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_pinned_checksum_and_version(ds, raw):
    assert settings.BAHRAIN_FCT_SHA256 == PINNED == ds.sha256 == sha(PATH)
    assert ds.database_version == raw["database_version"] == "1.0.0"
    assert ds.version_label == "1.0.0 (sha256 8d63f77cd2b0)"
    assert all(r.source_version == "1.0.0" and r.source_checksum == PINNED for r in ds.records.values())


def test_loading_never_changes_the_file():
    before = (sha(PATH), PATH.stat().st_size, PATH.stat().st_mtime_ns)
    load_bahrain_dataset(PATH, PINNED)
    assert (sha(PATH), PATH.stat().st_size, PATH.stat().st_mtime_ns) == before


def test_all_ids_preserved_in_order(ds, raw):
    assert list(ds.records) == [f["food_id"] for f in raw["foods"]]
    assert len(ds.records) == 196
    assert Counter(r.food_kind for r in ds.records.values()) == {FoodKind.PACKAGED_PRODUCT: 113,
                                                                 FoodKind.PREPARED_DISH: 83}
    for food_id, rec in ds.records.items():
        assert rec.ref.source == Source.BAHRAIN_FCT and rec.ref.record_id == food_id
        assert str(rec.ref) == f"bahrain_fct:{food_id}"


def test_values_units_and_basis_exactly_as_stored(ds, raw):
    units = {k: d.get("unit") for k, d in raw["nutrient_definitions"].items()}
    for f in raw["foods"]:
        rec = ds.get(f["food_id"])
        assert rec.basis_amount == f["nutritional_basis"]["amount"] == 100
        assert rec.basis_unit == BasisUnit(f["nutritional_basis"]["unit"]) == BasisUnit.GRAM
        assert rec.basis_as_printed == f["nutritional_basis"]["as_printed"]
        assert rec.name == f["canonical_name_en"]
        for k in raw["nutrient_keys"]:
            v = rec.value(k)
            assert v.unit == units[k]
            stored, ann = f["nutrients"].get(k), (f.get("nutrient_annotations") or {}).get(k)
            if stored is not None:
                assert (v.value, v.status) == (stored, ValueStatus.REPORTED)
            elif ann:
                assert v.value is None and v.status.value == ann["status"] and v.printed == ann.get("printed")
            else:
                assert v.value is None and v.status == ValueStatus.NOT_REPORTED


def test_missing_values_are_never_zero(ds):
    statuses = Counter(v.status for r in ds.records.values() for v in r.nutrients.values())
    assert statuses == {ValueStatus.REPORTED: 2679, ValueStatus.NOT_REPORTED: 2707, ValueStatus.NOT_DEFINED: 1201,
                        ValueStatus.BELOW_LIMIT: 548, ValueStatus.EXCLUDED: 206, ValueStatus.TRACE: 107}
    k = ds.get("FOOD_0001")
    assert k.value("fat_g").value is None and k.value("fat_g").status == ValueStatus.NOT_DEFINED
    assert k.value("tfa_g").status == ValueStatus.BELOW_LIMIT and k.value("tfa_g").limit == 0.2
    assert k.value("tfa_g").value is None                   # the limit is not a value
    assert k.value("not_a_nutrient").status == ValueStatus.NOT_REPORTED


def test_review_status_and_quality_flags_preserved(ds, raw):
    assert Counter(r.review_status for r in ds.records.values()) == {
        ReviewStatus.VERIFIED: 82, ReviewStatus.VERIFIED_WITH_WARNINGS: 66, ReviewStatus.NEEDS_MANUAL_REVIEW: 47,
        ReviewStatus.NO_NUTRIENT_DATA: 1}
    for f in raw["foods"]:
        rec = ds.get(f["food_id"])
        assert rec.review_status.value == f["source_information"]["data_status"]
        assert [(q.code, q.severity, q.message, q.nutrient) for q in rec.quality_flags] == \
               [(q.get("code"), q.get("severity"), q.get("message"), q.get("nutrient")) for q in f["quality_flags"]]
        assert rec.usable_for_calculation == (rec.review_status in USABLE_REVIEW_STATUSES)


def test_suspicious_records_identified(ds):
    basis_suspect = sorted(i for i, r in ds.records.items() if r.has_flag("BASIS_SUSPECT"))
    assert basis_suspect == [f"FOOD_{n:04d}" for n in range(159, 167)]
    assert not any(ds.get(i).usable_for_calculation for i in basis_suspect)
    assert not ds.get("FOOD_0150").usable_for_calculation          # no_nutrient_data
    assert "niacin_mg" in ds.get("FOOD_0001").flagged_nutrients()   # IMPLAUSIBLE_VALUE flag kept
    assert ds.get("FOOD_0094").details["duplicate_group"] == "DUP_FOOD_0094"


def test_records_are_read_only(ds):
    rec = ds.get("FOOD_0001")
    with pytest.raises(Exception):
        rec.name = "changed"
    with pytest.raises(TypeError):
        rec.nutrients["energy_kcal"] = None
    copy_ = ds.raw_record("FOOD_0001")
    copy_["nutrients"]["energy_kcal"] = 0
    assert ds.raw_record("FOOD_0001")["nutrients"]["energy_kcal"] == 299


def test_exact_phrase_lookup_only(ds):
    assert ds.ids_for_phrase("Khubz Tanoor") == ("FOOD_0001",)
    assert ds.ids_for_phrase("  KHUBZ   tanoor!! ") == ("FOOD_0001",)
    assert ds.ids_for_phrase("khubz") == ()                   # no partial matching
    assert ds.ids_for_phrase("khubz tanoorr") == ()           # no fuzzy matching
    assert ds.ids_for_phrase("cocktail ring snack") == ("FOOD_0094", "FOOD_0095")
    assert all(normalize_phrase(p) == p for p in ds.phrases)


def test_settings_loader_cached(ds):
    assert bahrain_dataset_from_settings(settings) is bahrain_dataset_from_settings(settings)


# ---------------------------------------------------------------- refusal (synthetic files in tmp_path)
def synthetic_doc():
    """A tiny FICTIONAL dataset in the same structure (not Bahrain data)."""
    return {
        "database_name": "SYNTHETIC TEST DATASET", "database_version": "0.0.0-test",
        "nutrient_keys": ["energy_kcal", "carbohydrate_g"],
        "nutrient_definitions": {"energy_kcal": {"unit": "kcal"}, "carbohydrate_g": {"unit": "g"}},
        "record_counts": {"total": 1, "traditional_dish": 1, "market_product": 0},
        "search_index": {"phrases": {"test dish": ["FOOD_9001"]}},
        "foods": [{"food_id": "FOOD_9001", "food_type": "traditional_dish", "canonical_name_en": "Test dish",
                   "nutritional_basis": {"amount": 100, "unit": "g", "as_printed": "per 100 g"},
                   "nutrients": {"energy_kcal": 100, "carbohydrate_g": 10},
                   "source_information": {"data_status": "verified"}, "quality_flags": []}],
    }


def write(tmp_path, doc=None, text=None):
    p = tmp_path / "synthetic.json"
    p.write_text(text if text is not None else json.dumps(doc), encoding="utf-8")
    return p, sha(p)


def test_synthetic_valid_file_loads(tmp_path):
    p, h = write(tmp_path, synthetic_doc())
    d = load_bahrain_dataset(p, h)
    assert list(d.records) == ["FOOD_9001"] and d.database_version == "0.0.0-test"


def test_checksum_mismatch_refused(tmp_path):
    p, _ = write(tmp_path, synthetic_doc())
    with pytest.raises(BahrainDatasetError, match="checksum"):
        load_bahrain_dataset(p, PINNED)
    with pytest.raises(BahrainDatasetError, match="checksum"):
        load_bahrain_dataset(p, "")


def test_missing_file_refused(tmp_path):
    with pytest.raises(BahrainDatasetError, match="cannot be read"):
        load_bahrain_dataset(tmp_path / "absent.json", PINNED)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["foods"][0].update(nutrient_annotations={"energy_kcal": {"status": "trace"}}),
     "value and an annotation"),
    (lambda d: d["foods"][0].update(food_id="F1"), "invalid food_id"),
    (lambda d: d["foods"][0].update(food_type="ingredient"), "unknown food_type"),
    (lambda d: d["foods"][0]["source_information"].update(data_status="approved"), "unknown data_status"),
    (lambda d: d["foods"][0]["nutritional_basis"].update(unit="serving"), "neither g nor ml"),
    (lambda d: d["foods"][0]["nutrients"].update(energy_kcal="100"), "not a number"),
    (lambda d: d["foods"].append(copy.deepcopy(d["foods"][0])), "duplicate food_id"),
    (lambda d: d["record_counts"].update(total=2), "record_counts"),
    (lambda d: d["search_index"]["phrases"].update({"x": ["FOOD_9999"]}), "unknown food IDs"),
    (lambda d: d.pop("nutrient_keys"), "missing"),
])
def test_structural_problems_refused(tmp_path, mutate, message):
    doc = synthetic_doc()
    mutate(doc)
    p, h = write(tmp_path, doc)
    with pytest.raises(BahrainDatasetError, match=message):
        load_bahrain_dataset(p, h)


@pytest.mark.parametrize("text", ['{"a": 1, "a": 2}', '{"a": NaN}', "not json"])
def test_invalid_json_refused(tmp_path, text):
    p, h = write(tmp_path, text=text)
    with pytest.raises(BahrainDatasetError):
        load_bahrain_dataset(p, h)
