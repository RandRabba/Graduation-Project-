import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # make "dms_ml" importable from tests

# Files no test may change: the raw synthetic dataset, the model-ready data and the trained model with its results.
PROTECTED = [ROOT / "data", ROOT / "processed_data", ROOT / "models"]


def _fingerprints() -> dict[str, str]:
    out = {}
    for folder in PROTECTED:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                out[str(p.relative_to(ROOT))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture(scope="session", autouse=True)
def protected_files_unchanged():
    """Fails the test session if any test created, changed or deleted a file under data/, processed_data/ or models/."""
    before = _fingerprints()
    yield
    after = _fingerprints()
    changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
    added, removed = sorted(after.keys() - before.keys()), sorted(before.keys() - after.keys())
    assert not (changed or added or removed), f"protected files modified: changed={changed} added={added} removed={removed}"
