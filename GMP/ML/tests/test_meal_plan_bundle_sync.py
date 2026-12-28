"""Cross-repository contract check: the System Backend's PatientDataBundle (its golden fixture, produced by its own
builder from SYNTHETIC data) must validate against the authoritative dms_ml.meal_plan contract.

Runs when DMS_SYSTEM_BACKEND_DIR points at the System Backend's backend/ folder (same convention as
scripts/check_backend_schema_sync.py)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from dms_ml.meal_plan.contracts import PatientDataBundle, make_snapshot

ROOT = os.environ.get("DMS_SYSTEM_BACKEND_DIR")
pytestmark = pytest.mark.skipif(not ROOT, reason="set DMS_SYSTEM_BACKEND_DIR to the System Backend backend/ folder")


def golden() -> dict:
    path = Path(ROOT) / "tests" / "fixtures" / "gmp" / "patient_data_bundle_golden.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_system_backend_bundle_validates_against_the_authoritative_contract():
    bundle = PatientDataBundle.model_validate(golden())
    assert bundle.allergies.status == "not_collected" and bundle.nutrition_targets.status == "not_collected"
    assert all(r.classification == "unclassified" for r in bundle.glucose_readings.items)
    assert all(i.food_ref.startswith(("bahrain_fct:", "usda_fdc:")) for m in bundle.confirmed_meals.items
               for i in m.items)
    make_snapshot(bundle, request_id="sync-check-0001", created_at=bundle.generated_at)


def test_a_bundle_from_the_system_backend_today_is_refused_for_generation():
    """With today's data (no allergies, no targets) generation must refuse - never guess."""
    import meal_plan_fixtures as fx
    from dms_ml.meal_plan.contracts import GenerationRefusal
    from dms_ml.meal_plan.generator import generate_meal_plan
    data = golden()
    data["patient_id"] = fx.PATIENT
    bundle = PatientDataBundle.model_validate(data)
    req = fx.request(7)
    snap = make_snapshot(bundle, request_id=req.request_id, created_at=fx.NOW)
    r = generate_meal_plan(request=req, snapshot=snap, catalogue=fx.catalogue(), registry=fx.registry(),
                           policy=fx.policy(), now=fx.NOW)
    assert isinstance(r, GenerationRefusal)
    assert "allergy_information_missing" in [x.code for x in r.reasons]
