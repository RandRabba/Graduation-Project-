"""Phase 3: the GMP Backend's production engine configuration. Only pinned (path + SHA-256), production-REGISTERED
inputs are used; the approved slot-category mapping is applied. Nothing is approved or registered by the service:
the registrations below are TEST-ONLY monkeypatches that prove the accept path; production registries stay empty.
"""
from __future__ import annotations

import json

import pytest

import gmp_meal_plan_fixtures as fx
from dms_ml.meal_plan import policy as ml_policy
from dms_ml.meal_plan import templates as ml_templates
from dms_ml.meal_plan.assessment import APPROVED_SLOT_CATEGORY_MAPPING, assess_plan_request
from dms_ml.meal_plan.contracts import CategoryAssignment
from dms_ml.meal_plan.policy import PolicyApproval
from dms_ml.meal_plan.templates import MealTemplate, ReviewRecord, TemplateComponent, TemplateRegistry

from app.gmp.meal_plans.orchestrator import production_engine_config

ENV = ("DMS_GMP_CATALOGUE_PATH", "DMS_GMP_CATALOGUE_SHA256", "DMS_GMP_TEMPLATE_REGISTRY_PATH",
       "DMS_GMP_TEMPLATE_REGISTRY_SHA256", "DMS_GMP_POLICY_PATH", "DMS_GMP_POLICY_SHA256")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)


def production_registry():
    """A production-SHAPED registry (approved template with reviewed categories). It is NOT a real approval."""
    cats = tuple(CategoryAssignment(category=c, reason=f"TEST-ONLY reviewed category {c}", status="reviewed",
                                    reviewed_by="gmp-doctor", reviewed_at="2026-12-27T10:00:00Z")
                 for c in ("lunch", "dinner"))
    t = MealTemplate(template_id="MT-RCP-0201", version="1.0.0", name_en="TEST-ONLY chicken, rice and broccoli",
                     meal_types=("lunch", "dinner"), categories=cats,
                     components=(TemplateComponent(component_id="c1", food_ref="usda_fdc:331960", reference_amount=100,
                                                   unit="g", scalable=True),),
                     review=ReviewRecord(status="reviewed", reviewed_by="gmp-doctor", reviewed_at="2026-12-27"),
                     approval="approved", source="TEST-ONLY", data_use="production")
    return TemplateRegistry(registry_id="gmp-templates", version="1.0.0", data_use="production", templates=(t,))


def production_policy():
    return fx.policy().model_copy(update={
        "policy_id": "gmp-policy", "data_use": "production",
        "approval": PolicyApproval(status="approved", approved_by="gmp-doctor", approved_at=fx.NOW,
                                   reference="TEST-ONLY approval record")})


def write(tmp_path, name, model):
    p = tmp_path / name
    p.write_text(json.dumps(model.model_dump(mode="json")), encoding="utf-8")
    return str(p)


def test_without_pinned_inputs_production_refuses_everything_but_uses_the_approved_slot_mapping():
    cfg = production_engine_config()
    assert (cfg.catalogue, cfg.registry, cfg.policy) == (None, None, None)
    assert cfg.data_use == "production"
    assert cfg.slot_mapping is APPROVED_SLOT_CATEGORY_MAPPING
    assert cfg.slot_mapping.categories["snack_1"] == "morning_snack"


def test_a_pinned_registry_is_refused_unless_registered_as_production(tmp_path, monkeypatch):
    reg = production_registry()
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_PATH", write(tmp_path, "reg.json", reg))
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_SHA256", reg.sha256)
    assert production_engine_config().registry is None                      # not registered: refused
    monkeypatch.setitem(ml_templates.PRODUCTION_TEMPLATE_REGISTRIES, "gmp-templates", ("1.0.0", reg.sha256))
    loaded = production_engine_config().registry                             # TEST-ONLY registration
    assert loaded is not None and loaded.sha256 == reg.sha256


def test_a_wrong_hash_a_synthetic_registry_or_an_unreadable_file_is_never_used(tmp_path, monkeypatch):
    reg = production_registry()
    monkeypatch.setitem(ml_templates.PRODUCTION_TEMPLATE_REGISTRIES, "gmp-templates", ("1.0.0", reg.sha256))
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_PATH", write(tmp_path, "reg.json", reg))
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_SHA256", "0" * 64)
    assert production_engine_config().registry is None
    synthetic = fx.registry()
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_PATH", write(tmp_path, "syn.json", synthetic))
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_SHA256", synthetic.sha256)
    assert production_engine_config().registry is None
    monkeypatch.setenv("DMS_GMP_TEMPLATE_REGISTRY_PATH", str(tmp_path / "missing.json"))
    assert production_engine_config().registry is None


def test_a_pinned_policy_is_used_only_when_registered_as_production(tmp_path, monkeypatch):
    pol = production_policy()
    monkeypatch.setenv("DMS_GMP_POLICY_PATH", write(tmp_path, "pol.json", pol))
    monkeypatch.setenv("DMS_GMP_POLICY_SHA256", pol.sha256)
    assert production_engine_config().policy is None
    monkeypatch.setitem(ml_policy.PRODUCTION_POLICIES, "gmp-policy", ("1.0.0", pol.sha256))
    assert production_engine_config().policy.sha256 == pol.sha256


def test_a_production_template_without_reviewed_categories_cannot_even_be_built():
    with pytest.raises(ValueError):
        MealTemplate(**{**production_registry().templates[0].model_dump(), "categories": ()})


def test_the_production_request_carries_the_slot_categories():
    cfg = production_engine_config()
    _, request = assess_plan_request(fx.bundle("p-phase3"), request_id="req-phase3-0001", duration_days=7,
                                     start_date=fx.NOW.date(), time_zone="Asia/Bahrain", data_use=cfg.data_use,
                                     policy=cfg.policy, now=fx.NOW, slot_mapping=cfg.slot_mapping)
    cats = {s.slot_id: s.category for s in request.slot_configuration.slots}
    assert cats["breakfast"] == "breakfast" and cats["lunch"] == "lunch" and cats["dinner"] == "dinner"
    assert all(c is not None for c in cats.values())


# ------------------------------------------------------------- end to end through the API (synthetic engine)
def test_categories_reach_the_stored_and_served_plan(store, monkeypatch):
    """The real API with the test doubles of tests/gmp_meal_plan_fixtures.py, a SYNTHETIC engine whose test-only
    templates carry categories, and the approved slot mapping: every day's slots keep their category in the stored
    and served plan."""
    from fastapi.testclient import TestClient

    from app.gmp.meal_plans.orchestrator import EngineConfig
    from app.main import app
    from app.routers import gmp_meal_plans as r

    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", "test-service-secret-test-service-secret-42")
    reg = fx.registry()
    reg = reg.model_copy(update={"templates": tuple(t.model_copy(update={"categories": tuple(
        CategoryAssignment(category=m, reason=f"SYNTHETIC test category {m}", status="synthetic_test")
        for m in t.meal_types)}) for t in reg.templates)})
    engine = EngineConfig(data_use="synthetic_test", catalogue=fx.catalogue(), registry=reg, policy=fx.policy(),
                          slot_mapping=APPROVED_SLOT_CATEGORY_MAPPING)
    source = fx.FakeSource()
    source.bundles = {"patientA": fx.bundle("patientA")}
    app.dependency_overrides.update({
        r.get_token_verifier: lambda: fx.FakeVerifier(), r.get_data_source: lambda: source,
        r.get_doctor_authority: lambda: fx.FakeAuthority({}), r.get_engine_config: lambda: engine,
        r.get_clock: lambda: (lambda: fx.NOW)})
    try:
        c = TestClient(app)
        res = c.post("/gmp/meal-plans", json={"request_id": "req-phase3-api", "duration_days": 14,
                                              "start_date": fx.START.isoformat(), "time_zone": "Asia/Bahrain"},
                     headers={"Authorization": "Bearer tok-patientA"})
        assert res.status_code == 201, res.text
        active = c.get("/gmp/meal-plans/active", headers={"Authorization": "Bearer tok-patientA"}).json()
        days = active["plan"]["days"]
        assert len(days) == 14
        for d in days:
            assert all(s["category"] == s["slot_id"] for s in d["slots"])     # B/L/D keep their own category
    finally:
        app.dependency_overrides.clear()
