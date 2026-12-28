"""The production-engineering and backup tests again, on a REAL local Firestore emulator (opt-in through
FIRESTORE_EMULATOR_HOST; demo- project only). Verifies the purge query (range + order on expires_at), the doctor
views and the backup round trip with the app's FirestoreStore. SYNTHETIC data only."""
from __future__ import annotations

import os

import pytest

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
pytestmark = pytest.mark.skipif(not HOST, reason="set FIRESTORE_EMULATOR_HOST to a local Firestore emulator")
pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")
pytest.importorskip("google.cloud.firestore", reason="google-cloud-firestore is not installed")

from test_gmp_meal_plans_firestore import _clear, emulator_store  # noqa: E402
from test_gmp_production_engineering import *  # noqa: E402,F401,F403
from test_gmp_backup import *  # noqa: E402,F401,F403
from app.gmp.meal_plans import plan_store as _ps  # noqa: E402
from app.main import app as _app  # noqa: E402
from app.store import FirestoreStore, get_store  # noqa: E402


@pytest.fixture
def store():
    _clear()
    s = emulator_store().with_operation_timeout(_ps.DEFAULT_GMP_TIMEOUT_SECONDS)
    _app.dependency_overrides[get_store] = lambda: s
    yield s
    _app.dependency_overrides.clear()


def test_this_module_really_uses_firestore(store):
    assert isinstance(store, FirestoreStore)
