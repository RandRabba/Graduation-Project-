import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DMS_JWT_SECRET", "test-secret-test-secret-test-secret-123")
# The functional suites send many requests per test user; GMP rate limiting is tested on its own
# (tests/test_gmp_production_engineering.py) with explicit limits, so it is switched off for the rest.
os.environ.setdefault("DMS_GMP_RATE_LIMITS", "off")

from app.accounts import create_user  # noqa: E402
from app.main import app  # noqa: E402
from app.store import SqliteStore, get_store  # noqa: E402


@pytest.fixture
def store(tmp_path):
    s = SqliteStore(str(tmp_path / "test.db"))
    app.dependency_overrides[get_store] = lambda: s
    yield s
    app.dependency_overrides.clear()


@pytest.fixture
def client(store):
    return TestClient(app)


def register(client, email, role="patient", name="Test User", password="secret123", **extra):
    r = client.post("/auth/register", json={"full_name": name, "email": email, "password": password, "role": role, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def auth(session):
    return {"Authorization": f"Bearer {session['token']}"}


@pytest.fixture
def patient(client):
    return register(client, "pat@example.com", name="Pat Patient")


@pytest.fixture
def doctor(client, store):
    from app.security import issue_token

    user = create_user(store, role="doctor", full_name="Dr. Who", email="doc@example.com", password="secret123", specialty="Endocrinology")
    return {"token": issue_token(user), "user": user}


@pytest.fixture
def caregiver(client):
    return register(client, "care@example.com", role="caregiver", name="Carla Giver")
