"""Isolated engineering demo through the REAL GMP Backend app (demo/gmp_demo.py): synthetic patient -> POST
/gmp/meal-plans -> ML generator on real USDA ingredients -> independent validation -> backend response.

Needs the GMP ML library on PYTHONPATH and its exported demo inputs (data/gmp_demo, from
scripts/export_gmp_demo_inputs.py); skipped otherwise. SYNTHETIC patients and test targets; test-only templates.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

spec = importlib.util.find_spec("dms_ml")
DEMO_DIR = Path(spec.origin).resolve().parents[1] / "data" / "gmp_demo" if spec and spec.origin else None
pytestmark = pytest.mark.skipif(DEMO_DIR is None or not (DEMO_DIR / "manifest.json").exists(),
                                reason="needs the GMP ML library and its data/gmp_demo inputs")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demo"))
import gmp_demo  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

TZ = "Asia/Bahrain"
UIDS = ("demo-a-standard", "demo-b-lower-carb", "demo-c-higher-energy")


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv(gmp_demo.DEMO_FLAG, "1")
    app, uids = gmp_demo.build_demo_app(DEMO_DIR, tmp_path / "demo.sqlite")
    yield TestClient(app), uids
    app.dependency_overrides.clear()


def H(uid):
    return {"Authorization": f"Bearer {gmp_demo.TOKEN_PREFIX}{uid}"}


def body(n=1, days=7):
    return {"request_id": f"demo-req-{n:04d}", "duration_days": days,
            "start_date": datetime.now(ZoneInfo(TZ)).date().isoformat(), "time_zone": TZ}


def test_the_demo_never_runs_without_its_flag(tmp_path, monkeypatch):
    monkeypatch.delenv(gmp_demo.DEMO_FLAG, raising=False)
    with pytest.raises(gmp_demo.DemoRefused):
        gmp_demo.build_demo_app(DEMO_DIR, tmp_path / "x.sqlite")


def test_three_synthetic_patients_get_validated_different_7_day_plans_through_the_backend(demo):
    client, uids = demo
    assert set(UIDS) <= set(uids)
    plans = {}
    for n, uid in enumerate(UIDS, 1):
        r = client.post("/gmp/meal-plans", json=body(n), headers=H(uid))
        assert r.status_code == 201, r.text
        out = r.json()
        assert out["status"] == "generated"
        plan = out["plan"]
        assert plan["patient_id"] == uid and plan["data_use"] == "synthetic_test" and plan["duration_days"] == 7
        assert plan["validation"]["passed"] and len(plan["validation"]["checks"]) == 23   # V01-V23 (V23: patient replacement)
        assert all(ref.startswith("usda_fdc:") for ref in plan["foods"])
        assert len(plan["days"]) == 7 and all(len(d["slots"]) == 4 for d in plan["days"])
        active = client.get("/gmp/meal-plans/active", headers=H(uid))
        assert active.status_code == 200 and active.json()["plan"]["plan_id"] == plan["plan_id"]
        plans[uid] = plan
    meals = {uid: [s["meal"]["template"]["template_id"] for d in p["days"] for s in d["slots"]] for uid, p in plans.items()}
    assert meals[UIDS[0]] != meals[UIDS[1]] != meals[UIDS[2]]
    carbs = {uid: sum(d["totals"]["carbohydrate_g"]["lower"] for d in p["days"]) / 7 for uid, p in plans.items()}
    kcal = {uid: sum(d["totals"]["energy_kcal"]["lower"] for d in p["days"]) / 7 for uid, p in plans.items()}
    assert carbs["demo-b-lower-carb"] < carbs["demo-a-standard"] and kcal["demo-c-higher-energy"] > kcal["demo-a-standard"]


def test_a_retry_is_idempotent_and_unreviewed_allergen_data_fails_closed(demo):
    client, _ = demo
    first = client.post("/gmp/meal-plans", json=body(7), headers=H("demo-a-standard"))
    again = client.post("/gmp/meal-plans", json=body(7), headers=H("demo-a-standard"))
    assert again.status_code == 200 and again.json()["plan"]["plan_id"] == first.json()["plan"]["plan_id"]
    r = client.post("/gmp/meal-plans", json=body(8), headers=H("demo-f-milk-allergy"))
    assert r.json()["status"] == "refused"
    assert r.json()["refusal"]["reasons"][0]["code"] == "no_candidate_for_slot"


def test_only_demo_patients_with_demo_tokens_are_accepted(demo):
    client, _ = demo
    assert client.post("/gmp/meal-plans", json=body(), headers={"Authorization": "Bearer tok-p1"}).status_code == 401
    assert client.post("/gmp/meal-plans", json=body(), headers=H("someone-else")).status_code == 401
    assert client.post("/gmp/meal-plans", json=body()).status_code == 401


def test_tampered_or_non_synthetic_demo_inputs_are_refused(tmp_path, monkeypatch):
    monkeypatch.setenv(gmp_demo.DEMO_FLAG, "1")
    bad = tmp_path / "demo"
    shutil.copytree(DEMO_DIR, bad)
    t = json.loads((bad / "templates.json").read_text(encoding="utf-8"))
    t["templates"][0]["components"][0]["reference_amount"] = 999.0
    (bad / "templates.json").write_text(json.dumps(t), encoding="utf-8")
    with pytest.raises(gmp_demo.DemoRefused):
        gmp_demo.load_demo_inputs(bad)


def test_production_is_unchanged_by_the_demo(tmp_path, monkeypatch):
    from app.gmp.meal_plans import orchestrator
    monkeypatch.setenv("DMS_GMP_CATALOGUE_PATH", str(DEMO_DIR / "catalogue.json"))
    monkeypatch.setenv("DMS_GMP_CATALOGUE_SHA256", json.loads((DEMO_DIR / "manifest.json").read_text(
        encoding="utf-8"))["sha256"]["catalogue.json"])
    e = orchestrator.production_engine_config()
    assert (e.data_use, e.catalogue, e.registry, e.policy) == ("production", None, None, None)
    app_dir = Path(__file__).resolve().parents[1] / "app"
    assert not [p for p in app_dir.rglob("*.py") if "gmp_demo" in p.read_text(encoding="utf-8")]


def test_meal_names_come_from_the_pinned_registry_and_unreviewed_arabic_is_withheld(demo):
    client, _ = demo
    uid = "demo-a-standard"
    r = client.post("/gmp/meal-plans", json=body(40), headers=H(uid))
    assert r.status_code == 201
    names = {n["template_id"]: n for n in r.json()["meal_names"]}
    templates = {t["template_id"]: t for t in json.loads((DEMO_DIR / "templates.json").read_text("utf-8"))["templates"]}
    used = {(s["meal"]["template"]["template_id"], s["meal"]["template"]["version"])
            for d in r.json()["plan"]["days"] for s in d["slots"] if s["meal"]["template"]}
    assert {(k, v["version"]) for k, v in names.items()} == used       # exactly the templates the plan uses
    for tid, n in names.items():
        assert n["name_en"] == templates[tid]["name_en"]               # the registry's own name, nothing derived
        assert templates[tid]["review"]["status"] == "synthetic_test"
        assert n["name_ar"] is None                                    # unreviewed translation never exposed
    active = client.get("/gmp/meal-plans/active", headers=H(uid)).json()
    assert active["meal_names"] == r.json()["meal_names"] and active["plan"] == r.json()["plan"]
    one = client.get(f"/gmp/meal-plans/{active['plan']['plan_id']}", headers=H(uid)).json()
    assert one["meal_names"] == r.json()["meal_names"]


def test_a_reviewed_template_exposes_its_arabic_name_and_production_exposes_none():
    from types import SimpleNamespace as NS
    from app.routers.gmp_meal_plans import _meal_names
    meal = NS(template=NS(template_id="MT-X", version="1.0.0"))
    plan = NS(days=[NS(slots=[NS(meal=meal), NS(meal=NS(template=None))])])
    reviewed = NS(template_id="MT-X", version="1.0.0", name_en="Name", name_ar="اسم", review=NS(status="reviewed"))
    other_version = NS(template_id="MT-X", version="2.0.0", name_en="New", name_ar=None, review=NS(status="reviewed"))
    assert _meal_names(NS(registry=NS(templates=(reviewed,))), plan) == [
        {"template_id": "MT-X", "version": "1.0.0", "name_en": "Name", "name_ar": "اسم"}]
    assert _meal_names(NS(registry=NS(templates=(other_version,))), plan) == []   # version must match exactly
    assert _meal_names(NS(registry=None), plan) == []                             # production today
