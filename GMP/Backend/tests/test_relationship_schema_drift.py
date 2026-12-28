"""Relationship contract family (M2.2, decision A8): its own version line, frozen per released version.

tests/relationship_schemas/<version>/   JSON Schema snapshot of DoctorPatientLinkRevision
tests/relationship_schemas/RELEASED.json  SHA-256 fingerprints (line endings normalised to LF)
A released folder is never edited; a contract change needs a new version (an approved decision, never a test fix).
"""
import hashlib
import json
from pathlib import Path

from app.relationships.contracts import RELATIONSHIP_CONTRACT_VERSION, DoctorPatientLinkRevision

SCHEMAS = Path(__file__).resolve().parent / "relationship_schemas"
RELEASED = json.loads((SCHEMAS / "RELEASED.json").read_text(encoding="utf-8"))
MODELS = {"DoctorPatientLinkRevision": DoctorPatientLinkRevision}


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def test_the_current_version_is_released():
    assert RELATIONSHIP_CONTRACT_VERSION in RELEASED
    assert list(RELEASED) == ["1.0.0"]


def test_released_snapshots_are_unchanged():
    for version, files in RELEASED.items():
        folder = SCHEMAS / version
        assert sorted(p.name for p in folder.iterdir()) == sorted(files)
        for name, expected in files.items():
            assert fingerprint((folder / name).read_bytes()) == expected, f"{version}/{name} was edited"


def test_the_models_match_the_snapshot_of_their_version():
    folder = SCHEMAS / RELATIONSHIP_CONTRACT_VERSION
    assert set(MODELS) == {p.name.removesuffix(".schema.json") for p in folder.iterdir()}
    for name, model in MODELS.items():
        stored = json.loads((folder / f"{name}.schema.json").read_text(encoding="utf-8"))
        assert model.model_json_schema() == stored, f"{name} changed without a new relationship contract version"
