"""Write the ISOLATED ENGINEERING DEMO inputs as pinned data files a demo server can load at runtime.

    python scripts/export_gmp_demo_inputs.py [--out data/gmp_demo]

Single source: tests/gmp_usda_demo.py (USDA SR Legacy catalogue, 41 test-only templates, synthetic profiles and test
targets) and tests/meal_plan_fixtures.policy() (synthetic test policy). Written files (never overwritten):

  catalogue.json   FoodCatalogue (25 real USDA SR Legacy records, data_use synthetic_test)
  templates.json   TemplateRegistry (41 test-only templates; amounts = USDA household measures)
  policy.json      GenerationPolicy (SYNTHETIC test policy - not a clinical policy)
  patients.json    {uid: PatientDataBundle} for the SYNTHETIC demo patients (made-up people and targets)
  manifest.json    the SHA-256 content hash of every file above (canonical JSON, as the contracts compute it)

Everything is labelled synthetic_test: the engine refuses to mix it with production, and nothing here is pinned in
any production registry. Not clinical data; quantities are measures, not recommended servings.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "tests")]

import gmp_usda_demo as demo  # noqa: E402
import meal_plan_fixtures as fx  # noqa: E402
from dms_ml.meal_plan.contracts import sha256_of  # noqa: E402

DEMO_PATIENTS = {                  # uid -> (demo profile id, description)  - SYNTHETIC demo patients
    "demo-a-standard": "a-standard",
    "demo-b-lower-carb": "b-lower-carb",
    "demo-c-higher-energy": "c-higher-energy",
    "demo-f-milk-allergy": "f-milk-allergy",
}
LABEL = ("ISOLATED ENGINEERING DEMO INPUTS - synthetic_test only; synthetic patients and test targets; test-only "
         "templates (USDA household measures, not recommended servings); real USDA SR Legacy ingredient records "
         "(CC0) NOT reviewed for allergens or dietary suitability. Never for real patients.")


def bundles() -> dict:
    out = {}
    profiles = {p.profile_id: p for p in demo.PROFILES}
    for uid, pid in DEMO_PATIENTS.items():
        p = profiles[pid]
        kw = dict(p.bundle_kwargs)
        t = demo.TARGETS[p.targets]
        per_slot = dict(t["per_slot"])
        snack = per_slot.pop("snack")
        per_slot.update({f"snack_{n}": snack for n in range(1, p.snacks + 1)})
        kw["target_set"] = fx.targets(p.snacks, patient=uid, target_set_id=t["ts_id"], daily=t["daily"],
                                      per_slot=per_slot)
        out[uid] = fx.bundle(patient=uid, snacks=p.snacks, **kw)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=REPO / "data" / "gmp_demo")
    a = ap.parse_args(argv)
    patients = bundles()
    docs = {"catalogue.json": demo.catalogue(), "templates.json": demo.registry(), "policy.json": fx.policy()}
    files = {name: model.model_dump(mode="json") for name, model in docs.items()}
    files["patients.json"] = {uid: b.model_dump(mode="json") for uid, b in patients.items()}
    manifest = {"label": LABEL, "data_use": "synthetic_test",
                "sha256": {name: sha256_of(content) for name, content in files.items()},
                "patients": {uid: pid for uid, pid in DEMO_PATIENTS.items()},
                "generator": "scripts/export_gmp_demo_inputs.py from tests/gmp_usda_demo.py"}
    files["manifest.json"] = manifest
    for name in files:
        if (a.out / name).exists():
            raise SystemExit(f"{a.out / name} exists - never overwritten")
    a.out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (a.out / name).write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(manifest["sha256"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
