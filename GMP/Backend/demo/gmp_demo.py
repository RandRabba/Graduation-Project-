"""ISOLATED ENGINEERING DEMO launcher for the GMP Backend (opt-in; never imported by app/).

Runs the REAL GMP Backend app - the real routes (POST /gmp/meal-plans, GET /gmp/meal-plans/active, ...), the real
orchestrator (assessment -> ML generation -> independent re-validation -> atomic storage) and the real response
format - with ONLY these four dependencies replaced:

  engine          the demo inputs exported by the ML repository (scripts/export_gmp_demo_inputs.py ->
                  data/gmp_demo/): 25 real USDA SR Legacy ingredients, 41 TEST-ONLY templates (USDA household
                  measures), the SYNTHETIC test policy - all data_use "synthetic_test", every file checked against
                  its pinned SHA-256 (manifest.json)
  patient data    the SYNTHETIC demo patients of patients.json (made-up people and test targets), instead of the
                  System Backend
  identity        a demo token "demo-token-<uid>" for those demo patients only, instead of Firebase
  store           a local SQLite file

Isolation
* Refuses to run unless DMS_GMP_DEMO_MODE=1; binds 127.0.0.1 only; never touches Firebase or the System Backend.
* Every demo document must be data_use "synthetic_test"; the engine refuses to mix it with production, and the
  production configuration (orchestrator.production_engine_config) is not changed - without this launcher the same
  app still refuses every request.
* Nothing here is clinical: no recommendation, no approved portion, no reviewed allergen or dietary data.

    DMS_GMP_DEMO_MODE=1 python demo/gmp_demo.py --demo-dir <ML repo>/data/gmp_demo --db <path.sqlite> [--port 8200]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

DEMO_FLAG = "DMS_GMP_DEMO_MODE"
TOKEN_PREFIX = "demo-token-"
FILES = ("catalogue.json", "templates.json", "policy.json", "patients.json")


class DemoRefused(RuntimeError):
    pass


def _canonical_sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def load_demo_inputs(demo_dir: Path):
    """-> (EngineConfig, {uid: PatientDataBundle}). Refuses anything not pinned or not synthetic_test."""
    from app.gmp.meal_plans.library import ml
    from app.gmp.meal_plans.orchestrator import EngineConfig
    lib = ml()
    manifest = json.loads((demo_dir / "manifest.json").read_text(encoding="utf-8"))
    raw = {}
    for name in FILES:
        raw[name] = json.loads((demo_dir / name).read_text(encoding="utf-8"))
        if _canonical_sha(raw[name]) != manifest["sha256"][name]:
            raise DemoRefused(f"{name} does not match its pinned SHA-256 in manifest.json")
    catalogue = lib.catalogue.FoodCatalogue.model_validate(raw["catalogue.json"])
    registry = lib.templates.TemplateRegistry.model_validate(raw["templates.json"])
    policy = lib.policy.GenerationPolicy.model_validate(raw["policy.json"])
    patients = {uid: lib.contracts.PatientDataBundle.model_validate(b) for uid, b in raw["patients.json"].items()}
    for what, du in (("catalogue", catalogue.data_use), ("templates", registry.data_use), ("policy", policy.data_use),
                     *((f"patient {u}", b.nutrition_targets.target_set.data_use) for u, b in patients.items()
                       if b.nutrition_targets.target_set is not None)):
        if du != "synthetic_test":
            raise DemoRefused(f"the demo {what} is not synthetic_test")
    for uid, b in patients.items():
        if b.patient_id != uid:
            raise DemoRefused(f"patients.json: bundle for {uid} names {b.patient_id}")
    return EngineConfig(data_use="synthetic_test", catalogue=catalogue, registry=registry, policy=policy), patients


class DemoVerifier:
    """Demo identity: 'demo-token-<uid>' for the demo patients only (no Firebase)."""

    def __init__(self, uids):
        self._uids = frozenset(uids)

    def verify(self, token):
        from app.gmp.meal_plans.identity import InvalidIdentity, VerifiedIdentity
        uid = token[len(TOKEN_PREFIX):] if token.startswith(TOKEN_PREFIX) else None
        if uid not in self._uids:
            raise InvalidIdentity("not a demo patient token")
        return VerifiedIdentity(uid=uid, token=token)


class DemoPatients:
    """Demo patient-data source: the SYNTHETIC bundles only (no System Backend)."""

    def __init__(self, bundles):
        self._bundles = dict(bundles)

    def fetch_bundle(self, identity):
        from app.gmp.meal_plans.data_source import SourceRejected
        if identity.uid not in self._bundles:
            raise SourceRejected(404, "not a demo patient")
        return self._bundles[identity.uid]

    def linked_doctor(self, doctor, patient_uid):
        from app.gmp.meal_plans.data_source import SourceRejected
        raise SourceRejected(403, "no doctors in the demo")


def build_demo_app(demo_dir: Path, db_path: Path):
    """The real app with the four demo dependencies (call once per process; the demo process owns the app)."""
    if os.environ.get(DEMO_FLAG) != "1":
        raise DemoRefused(f"set {DEMO_FLAG}=1 to run the isolated demo")
    engine, patients = load_demo_inputs(Path(demo_dir))
    from app.main import app
    from app.routers import gmp_meal_plans as r
    from app.store import SqliteStore, get_store
    store = SqliteStore(str(db_path))
    app.dependency_overrides.update({
        get_store: lambda: store, r.get_engine_config: lambda: engine,
        r.get_data_source: lambda: DemoPatients(patients), r.get_doctor_authority: lambda: DemoPatients(patients),
        r.get_token_verifier: lambda: DemoVerifier(patients)})
    return app, sorted(patients)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Isolated GMP engineering demo server (localhost only)")
    ap.add_argument("--demo-dir", type=Path, required=True)
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--port", type=int, default=8200)
    a = ap.parse_args(argv)
    app, uids = build_demo_app(a.demo_dir, a.db)
    print("GMP ISOLATED DEMO - synthetic patients:", ", ".join(f"{u} (token {TOKEN_PREFIX}{u})" for u in uids))
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
