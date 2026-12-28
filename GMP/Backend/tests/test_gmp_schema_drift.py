"""Contract structure is frozen per released version; any change needs an explicit versioning decision.

tests/gmp_schemas/<version>/   JSON Schema snapshots of every contract, one folder per released version
tests/gmp_schemas/RELEASED.json  SHA-256 fingerprints of every released snapshot (line endings normalised to LF)

1.0.0 = the contracts copied from the ML workspace (dms_ml/plan, commit c032642); AdherenceEvidence.schema.json was
exported from the same, unchanged contract before 1.0.0 was frozen.

To change a contract (an approved decision, never a test fix):
  1. bump SCHEMA_VERSION in app/gmp/contracts/common.py AND in the ML copy (the copies stay identical),
  2. add tests/gmp_schemas/<new version>/ with every snapshot, and its fingerprints to RELEASED.json,
  3. for every stored contract, register an upgrade step or an explicit rejection for each older released version
     in app/gmp/storage.py (UPGRADES / REJECTED_VERSIONS).
Released folders are never edited: test_released_snapshots_are_unchanged fails if they are.
"""
import hashlib
import json
from pathlib import Path

import pytest

from app.gmp import storage
from app.gmp.contracts.common import SCHEMA_VERSION
from app.gmp.contracts.cycle import PlanCycleState
from app.gmp.contracts.meal_contract import MealAnalyzeResponse, MealCreate, MealPage, MealRecord
from app.gmp.contracts.plan import Plan
from app.gmp.contracts.safety_config import ClinicalSafetyConfig
from app.gmp.contracts.snapshot import AdherenceEvidence, PatientSnapshot

SCHEMAS = Path(__file__).resolve().parent / "gmp_schemas"
RELEASED: dict[str, dict[str, str]] = json.loads((SCHEMAS / "RELEASED.json").read_text(encoding="utf-8"))

MODELS = {
    "PatientSnapshot": PatientSnapshot,
    "Plan": Plan,
    "PlanCycleState": PlanCycleState,
    "ClinicalSafetyConfig": ClinicalSafetyConfig,
    "MealRecord": MealRecord,
    "MealCreate": MealCreate,
    "MealAnalyzeResponse": MealAnalyzeResponse,
    "MealPage": MealPage,
    "AdherenceEvidence": AdherenceEvidence,
}
STORED = {"Plan", "PlanCycleState", "MealRecord", "AdherenceEvidence"}   # contracts persisted by app/gmp/storage.py


def fingerprint(data: bytes) -> str:
    """SHA-256 of the content with CRLF normalised to LF (Git may check text files out either way)."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def released_folder_problems(folder: Path, expected: dict[str, str]) -> list[str]:
    found = {p.name: fingerprint(p.read_bytes()) for p in folder.glob("*.schema.json")}
    problems = [f"{folder.name}/{n}: missing" for n in sorted(set(expected) - set(found))]
    problems += [f"{folder.name}/{n}: not in RELEASED.json" for n in sorted(set(found) - set(expected))]
    problems += [f"{folder.name}/{n}: changed after release" for n in sorted(set(found) & set(expected))
                 if found[n] != expected[n]]
    return problems


def version_registry_problems(released: set[str], current: str, upgrades: dict, rejected: dict, legacy: dict) -> list[str]:
    """Every older released version needs exactly one decision per stored contract; upgrade chains must reach current."""
    problems = []
    for registry_name, registry in (("UPGRADES", upgrades), ("REJECTED_VERSIONS", rejected), ("LEGACY_FORMATS", legacy)):
        if set(registry) != STORED:
            problems.append(f"{registry_name} must list exactly the stored contracts {sorted(STORED)}")
    for c in sorted(STORED):
        ups, rej, leg = upgrades.get(c, {}), rejected.get(c, set()), legacy.get(c, [])
        older = released - {current}
        for v in sorted(older):
            if (v in ups) == (v in rej):
                problems.append(f"{c}: released version {v} needs exactly one decision: an upgrade step or a rejection")
        for v in sorted(set(ups) | set(rej)):
            if v not in older:
                problems.append(f"{c}: {v} is registered but is not an older released version")
        for start in sorted(ups):
            seen, v = set(), start
            while v != current:
                if v in seen:
                    problems.append(f"{c}: upgrade chain from {start} loops at {v}")
                    break
                seen.add(v)
                if v in rej:
                    problems.append(f"{c}: upgrade chain from {start} passes rejected version {v}")
                    break
                if v not in ups:
                    problems.append(f"{c}: upgrade chain from {start} dead-ends at {v}")
                    break
                v = ups[v][0]
                if v not in released:
                    problems.append(f"{c}: upgrade chain from {start} leads to unreleased version {v}")
                    break
        for label, _, target, _ in leg:
            if target not in released:
                problems.append(f"{c}: legacy format '{label}' maps to unreleased version {target}")
            elif target != current and target not in ups:
                problems.append(f"{c}: legacy format '{label}' maps to {target}, which has no upgrade path")
    return problems


# ---------------------------------------------------------------- released versions are frozen
def test_current_version_is_released():
    assert SCHEMA_VERSION in RELEASED, (
        f"SCHEMA_VERSION {SCHEMA_VERSION} is not in RELEASED.json: add tests/gmp_schemas/{SCHEMA_VERSION}/ and its fingerprints")


def test_every_version_folder_is_released():
    folders = {p.name for p in SCHEMAS.iterdir() if p.is_dir()}
    assert folders == set(RELEASED), "every snapshot folder must be listed in RELEASED.json, and vice versa"


@pytest.mark.parametrize("version", sorted(RELEASED))
def test_released_snapshots_are_unchanged(version):
    assert released_folder_problems(SCHEMAS / version, RELEASED[version]) == []


@pytest.mark.parametrize("version", sorted(RELEASED))
def test_stored_contracts_have_a_snapshot_in_every_release(version):
    assert {f"{c}.schema.json" for c in STORED} <= set(RELEASED[version])


# ---------------------------------------------------------------- the code matches the current release
def test_every_model_has_a_current_snapshot():
    assert {n.removesuffix(".schema.json") for n in RELEASED[SCHEMA_VERSION]} == set(MODELS)


@pytest.mark.parametrize("name", sorted(MODELS))
def test_schema_matches_current_snapshot(name):
    snapshot = json.loads((SCHEMAS / SCHEMA_VERSION / f"{name}.schema.json").read_text(encoding="utf-8"))
    assert MODELS[name].model_json_schema() == snapshot, (
        f"{name} no longer matches the released {SCHEMA_VERSION} snapshot. Do NOT edit tests/gmp_schemas/{SCHEMA_VERSION}/. "
        "A contract change needs a new SCHEMA_VERSION (both copies), a new snapshot folder + RELEASED.json entry, and an "
        "upgrade step or explicit rejection for every stored contract in app/gmp/storage.py.")


# ---------------------------------------------------------------- every older version has an explicit decision
def test_version_registry_is_complete():
    assert version_registry_problems(set(RELEASED), SCHEMA_VERSION, storage.UPGRADES, storage.REJECTED_VERSIONS,
                                     storage.LEGACY_FORMATS) == []


# ---------------------------------------------------------------- the checks themselves catch violations
def _empty():
    return {c: {} for c in STORED}, {c: set() for c in STORED}, {c: [] for c in STORED}


def _step(to):
    return (to, lambda d: d)


def test_registry_check_requires_a_decision_for_each_older_version():
    ups, rej, leg = _empty()
    problems = version_registry_problems({"1.0.0", "1.1.0"}, "1.1.0", ups, rej, leg)
    assert len(problems) == 4 and all("1.0.0 needs exactly one decision" in p for p in problems)
    for c in STORED:
        rej[c] = {"1.0.0"}
    assert version_registry_problems({"1.0.0", "1.1.0"}, "1.1.0", ups, rej, leg) == []
    ups["Plan"]["1.0.0"] = _step("1.1.0")                       # both an upgrade and a rejection: ambiguous
    assert version_registry_problems({"1.0.0", "1.1.0"}, "1.1.0", ups, rej, leg) == [
        "Plan: released version 1.0.0 needs exactly one decision: an upgrade step or a rejection",
        "Plan: upgrade chain from 1.0.0 passes rejected version 1.0.0"]


def test_registry_check_accepts_a_chain_that_reaches_current():
    ups, rej, leg = _empty()
    for c in STORED:
        ups[c] = {"1.0.0": _step("1.1.0"), "1.1.0": _step("1.2.0")}
    assert version_registry_problems({"1.0.0", "1.1.0", "1.2.0"}, "1.2.0", ups, rej, leg) == []


@pytest.mark.parametrize("plan_upgrades, expected", [
    ({"1.0.0": _step("1.1.0"), "1.1.0": _step("1.0.0")}, "loops at 1.0.0"),
    ({"1.0.0": _step("1.1.0"), "1.1.0": _step("1.5.0")}, "leads to unreleased version 1.5.0"),
    ({"1.0.0": _step("1.1.0")}, "1.1.0 needs exactly one decision"),
])
def test_registry_check_rejects_broken_chains(plan_upgrades, expected):
    ups, rej, leg = _empty()
    for c in STORED - {"Plan"}:
        ups[c] = {"1.0.0": _step("1.2.0"), "1.1.0": _step("1.2.0")}
    ups["Plan"] = plan_upgrades
    problems = version_registry_problems({"1.0.0", "1.1.0", "1.2.0"}, "1.2.0", ups, rej, leg)
    assert any(expected in p and p.startswith("Plan:") for p in problems), problems


def test_registry_check_rejects_dead_ends_rejected_hops_and_unreleased_entries():
    ups, rej, leg = _empty()
    for c in STORED:
        ups[c] = {"1.0.0": _step("1.1.0")}
        rej[c] = {"1.1.0"}
    ups["Plan"]["0.5.0"] = _step("1.2.0")
    problems = version_registry_problems({"1.0.0", "1.1.0", "1.2.0"}, "1.2.0", ups, rej, leg)
    assert "Plan: upgrade chain from 1.0.0 passes rejected version 1.1.0" in problems
    assert "Plan: 0.5.0 is registered but is not an older released version" in problems
    ups, rej, leg = _empty()
    leg["MealRecord"] = [("old format", lambda d: True, "1.0.0", lambda d: d)]
    for c in STORED:
        rej[c] = {"1.0.0"}
    assert "MealRecord: legacy format 'old format' maps to 1.0.0, which has no upgrade path" in \
        version_registry_problems({"1.0.0", "1.1.0"}, "1.1.0", ups, rej, leg)


def test_registry_check_requires_all_stored_contracts():
    ups, rej, leg = _empty()
    del ups["AdherenceEvidence"]
    assert "UPGRADES must list exactly the stored contracts" in version_registry_problems({"1.0.0"}, "1.0.0", ups, rej, leg)[0]


def test_released_folder_check_detects_edits_and_ignores_line_endings(tmp_path):
    folder = tmp_path / "1.0.0"
    folder.mkdir()
    (folder / "A.schema.json").write_bytes(b'{\r\n "x": 1\r\n}\r\n')
    manifest = {"A.schema.json": fingerprint(b'{\n "x": 1\n}\n')}
    assert released_folder_problems(folder, manifest) == []                    # CRLF vs LF: same fingerprint
    (folder / "A.schema.json").write_bytes(b'{\n "x": 2\n}\n')
    assert released_folder_problems(folder, manifest) == ["1.0.0/A.schema.json: changed after release"]
    (folder / "B.schema.json").write_bytes(b"{}")
    (folder / "A.schema.json").unlink()
    assert released_folder_problems(folder, manifest) == ["1.0.0/A.schema.json: missing",
                                                          "1.0.0/B.schema.json: not in RELEASED.json"]
