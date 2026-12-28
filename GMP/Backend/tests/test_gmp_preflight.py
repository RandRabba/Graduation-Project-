"""GMP start-up configuration check (app/gmp/meal_plans/preflight.py) and the CORS Retry-After exposure."""
from __future__ import annotations

import hashlib
import json

import pytest

from app.gmp.meal_plans import preflight

SECRET = "s" * 40


def _prod(tmp_path, **over):
    creds = tmp_path / "sa.json"
    creds.write_text("{}", encoding="utf-8")
    env = {"DMS_FIREBASE_PROJECT_ID": "staging-project", "DMS_FIREBASE_CREDENTIALS": str(creds),
           "DMS_SYSTEM_BACKEND_URL": "https://system.example.test", "DMS_GMP_SERVICE_SECRET": SECRET,
           "DMS_CORS_ORIGINS": "https://dashboard.example.test", "DMS_CORS_ORIGIN_REGEX": "",
           "DMS_JWT_SECRET": "j" * 40}
    env.update(over)
    return {k: v for k, v in env.items() if v is not None}


def test_a_complete_production_configuration_passes_but_reports_missing_activation(tmp_path):
    rep = preflight.check(_prod(tmp_path))
    assert rep["ok"] and rep["errors"] == []
    assert set(rep["activation"].values()) == {"not pinned"}
    assert any("every generation request will be refused" in w for w in rep["warnings"])


@pytest.mark.parametrize("over, fragment", [
    ({"DMS_GMP_DEMO_MODE": "1"}, "DEMO_MODE"),
    ({"DMS_FIREBASE_PROJECT_ID": None}, "DMS_FIREBASE_PROJECT_ID"),
    ({"DMS_FIREBASE_CREDENTIALS": None}, "SQLite"),
    ({"DMS_FIREBASE_CREDENTIALS": "C:/nope/missing.json"}, "does not exist"),
    ({"DMS_SYSTEM_BACKEND_URL": None}, "DMS_SYSTEM_BACKEND_URL"),
    ({"DMS_SYSTEM_BACKEND_URL": "http://system.example.test"}, "https"),
    ({"DMS_SYSTEM_BACKEND_URL": "https://localhost:8000"}, "non-local"),
    ({"DMS_GMP_SERVICE_SECRET": "short"}, "32 characters"),
    ({"DMS_GMP_SERVICE_SECRET": "j" * 40}, "must differ"),
    ({"DMS_GMP_RATE_LIMITS": "off"}, "rate limiting must stay on"),
    ({"DMS_GMP_RATE_LIMITS": "generate=x/60"}, "bad entry"),
    ({"DMS_GMP_FIRESTORE_TIMEOUT_SECONDS": "0"}, "(0, 120]"),
    ({"DMS_GMP_FIRESTORE_TIMEOUT_SECONDS": "soon"}, "number of seconds"),
    ({"DMS_CORS_ORIGINS": "*"}, "never '*'"),
    ({"DMS_CORS_ORIGINS": "http://dashboard.example.test"}, "https in production"),
    ({"DMS_CORS_ORIGINS": "https://dashboard.example.test/app"}, "not an origin"),
    ({"DMS_CORS_ORIGIN_REGEX": ".*"}, "every origin"),
    ({"DMS_CORS_ORIGIN_REGEX": "("}, "regular expression"),
])
def test_each_production_misconfiguration_is_an_error(tmp_path, over, fragment):
    rep = preflight.check(_prod(tmp_path, **over))
    assert not rep["ok"] and any(fragment in e for e in rep["errors"]), rep["errors"]


def test_pinned_inputs_must_come_in_pairs_and_match_their_file(tmp_path):
    f = tmp_path / "policy.json"
    f.write_text('{"synthetic": true}', encoding="utf-8")
    good = hashlib.sha256(f.read_bytes()).hexdigest()
    ok = preflight.check(_prod(tmp_path, DMS_GMP_POLICY_PATH=str(f), DMS_GMP_POLICY_SHA256=good))
    assert ok["ok"] and ok["activation"]["policy"].startswith("pinned")
    for over, frag in (({"DMS_GMP_POLICY_PATH": str(f)}, "set together"),
                       ({"DMS_GMP_POLICY_PATH": str(f), "DMS_GMP_POLICY_SHA256": "abc"}, "not a SHA-256"),
                       ({"DMS_GMP_POLICY_PATH": str(f), "DMS_GMP_POLICY_SHA256": "0" * 64}, "does not match"),
                       ({"DMS_GMP_POLICY_PATH": str(tmp_path / "x"), "DMS_GMP_POLICY_SHA256": good}, "does not exist")):
        rep = preflight.check(_prod(tmp_path, **over))
        assert not rep["ok"] and rep["activation"]["policy"] == "invalid"
        assert any(frag in e for e in rep["errors"])


def test_development_mode_accepts_a_local_setup_and_never_prints_secret_values(tmp_path, monkeypatch, capsys):
    rep = preflight.check({"DMS_GMP_RATE_LIMITS": "off"}, production=False)
    assert rep["ok"] and rep["mode"] == "development"
    for k in list(__import__("os").environ):
        if k.startswith("DMS_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", "x" * 10 + "TOPSECRET")
    assert preflight.main([]) == 1
    out = capsys.readouterr().out
    assert "TOPSECRET" not in out and json.loads(out)["ok"] is False


def test_browsers_can_read_retry_after_on_a_cors_response():
    from fastapi.testclient import TestClient

    from app.main import app
    r = TestClient(app).get("/gmp/health", headers={"Origin": "http://localhost:5173"})
    assert "retry-after" in r.headers.get("access-control-expose-headers", "").lower()


def test_a_missing_ml_library_and_a_leftover_sqlite_path_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight, "_ml_available", lambda: False)
    rep = preflight.check(_prod(tmp_path, DMS_SQLITE_PATH="C:/tmp/dms.db"))
    assert not rep["ok"] and any("dms_ml.meal_plan" in e for e in rep["errors"])
    assert any("DMS_SQLITE_PATH" in w for w in rep["warnings"])
    monkeypatch.setattr(preflight, "_ml_available", lambda: True)
    assert preflight.check(_prod(tmp_path))["ok"]
