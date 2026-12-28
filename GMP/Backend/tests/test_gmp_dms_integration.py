"""OPT-IN integration test: the REAL GMP Backend app and its REAL SystemBackendClient against a LOCAL test instance of
the REAL DMS System Backend over HTTP (integration/dms_test_server.py: in-memory store, test tokens, no Firebase).
Run it through integration/run_dms_integration.py, which starts that instance and sets:
    DMS_INTEGRATION_URL, DMS_GMP_SERVICE_SECRET (random, test-only), DMS_INTEGRATION_EXPECTED_ML_DIR,
    DMS_INTEGRATION_REPORT (latency report path, outside the repositories)
Skipped otherwise. SYNTHETIC patients only. The GMP engine configuration is the PRODUCTION one (no approved policy,
catalogue or templates), so every request must end in a refusal - successful generation is shown by the separate
synthetic demo (tests/test_gmp_demo.py), not here.
"""
from __future__ import annotations

import http.server
import json
import os
import socket
import statistics
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

URL = os.environ.get("DMS_INTEGRATION_URL")
pytestmark = pytest.mark.skipif(not URL, reason="run through integration/run_dms_integration.py (DMS_INTEGRATION_URL)")

if URL:
    pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.gmp.meal_plans import service_auth  # noqa: E402
from app.gmp.meal_plans.data_source import BUNDLE_PATH, SystemBackendClient  # noqa: E402
from app.gmp.meal_plans.identity import InvalidIdentity, VerifiedIdentity  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import gmp_meal_plans as r  # noqa: E402

GMP_DIR = Path(__file__).resolve().parents[1]
TZ = "Asia/Bahrain"
LATENCY: dict = {}


# ----------------------------------------------------------------------------------------- local copies only
def _check_paths() -> dict:
    import dms_ml
    import app.gmp.meal_plans.data_source as ds
    from dms_ml.meal_plan.generator import ENGINE_VERSION
    expected_ml = Path(os.environ["DMS_INTEGRATION_EXPECTED_ML_DIR"]).resolve()
    found = {"gmp_client": Path(ds.__file__).resolve(), "dms_ml": Path(dms_ml.__file__).resolve()}
    if not found["gmp_client"].is_relative_to(GMP_DIR):
        raise RuntimeError(f"GMP code imported from {found['gmp_client']}, not {GMP_DIR}")
    if not found["dms_ml"].is_relative_to(expected_ml):
        raise RuntimeError(f"dms_ml imported from {found['dms_ml']}, not {expected_ml}")
    if ENGINE_VERSION != "1.3.0":
        raise RuntimeError(f"ML engine {ENGINE_VERSION}, expected 1.3.0")
    return {k: str(v) for k, v in found.items()} | {"engine": ENGINE_VERSION}


PATHS = _check_paths() if URL else {}


class ItVerifier:
    """TEST DOUBLE for GMP's Firebase check, matching the DMS test instance's tokens: 'it-<uid>' and
    'it-revoked-<uid>' are valid here (GMP cannot see revocation; the System Backend re-checks it); anything else -
    including 'it-expired-<uid>' - is refused like an invalid / expired Firebase token."""

    def verify(self, token):
        if not token.startswith("it-") or token.startswith("it-expired-"):
            raise InvalidIdentity("invalid or expired token")
        uid = token[len("it-revoked-"):] if token.startswith("it-revoked-") else token[3:]
        return VerifiedIdentity(uid=uid, token=token)


@pytest.fixture
def gmp(store, monkeypatch):
    """The real GMP app: real SystemBackendClient -> the DMS instance; production engine config; test tokens."""
    for var in ("DMS_GMP_CATALOGUE_PATH", "DMS_GMP_CATALOGUE_SHA256", "DMS_SYSTEM_BACKEND_URL"):
        monkeypatch.delenv(var, raising=False)
    holder = {"source": SystemBackendClient(URL)}
    app.dependency_overrides.update({r.get_token_verifier: lambda: ItVerifier(),
                                     r.get_data_source: lambda: holder["source"]})
    c = TestClient(app, raise_server_exceptions=False)
    c.holder = holder
    yield c
    app.dependency_overrides.pop(r.get_token_verifier, None)
    app.dependency_overrides.pop(r.get_data_source, None)


def H(token):
    return {"Authorization": f"Bearer {token}"}


_n = {"i": 0}


def request_plan(c, token, duration=7):
    _n["i"] += 1
    body = {"request_id": f"it-req-{_n['i']:05d}-{int(time.time() * 1000) % 100000:05d}", "duration_days": duration,
            "start_date": datetime.now(ZoneInfo(TZ)).date().isoformat(), "time_zone": TZ}
    return c.post("/gmp/meal-plans", json=body, headers=H(token))


def codes(res) -> list[str]:
    return [x["code"] for x in res.json()["refusal"]["reasons"]]


def bundle(uid):
    """The bundle exactly as GMP's real client receives and validates it."""
    return SystemBackendClient(URL).fetch_bundle(VerifiedIdentity(uid=uid, token=f"it-{uid}"))


def nothing_stored(c, token):
    assert c.get("/gmp/meal-plans/active", headers=H(token)).status_code == 404
    assert c.get("/gmp/meal-plans/history", headers=H(token)).json()["versions"] == []


def assert_refused(c, token, must=(), never=("allergy_information_missing", "diabetes_type_missing")):
    res = request_plan(c, token)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "refused"                       # production lock: never a plan
    got = codes(res)
    assert "policy_not_approved" in got
    for code in must:
        assert code in got, (code, got)
    for code in never:
        if code not in must:
            assert code not in got, (code, got)
    nothing_stored(c, token)
    return res


def test_00_the_intended_local_working_copies_are_used():
    assert PATHS["gmp_client"].startswith(str(GMP_DIR))
    assert PATHS["engine"] == "1.3.0"
    assert URL.startswith("http://127.0.0.1:")


# ------------------------------------------------------------------------- scenario 1: complete, approved data
def test_s01_complete_patient_bundle_crosses_the_real_connection_and_production_still_refuses(gmp):
    b = bundle("it-complete")
    assert b.patient_id == "it-complete" and b.source == "dms-system-backend"
    assert b.allergies.status == "provided" and b.allergies.confirmed_none and b.allergies.source == "clinician_reviewed"
    assert b.dietary_restrictions.status == "provided" and b.dietary_restrictions.source == "clinician_reviewed"
    assert (b.sex.status, b.sex.value) == ("provided", "female")
    assert (b.height.status, b.height.value, b.height.unit) == ("provided", 172.0, "cm")
    assert (b.weight.status, b.weight.value, b.weight.unit) == ("provided", 78.5, "kg")
    assert (b.diabetes_type.status, b.diabetes_type.value, b.diabetes_type.patient_reported) == \
        ("provided", "type2", False)
    assert b.nutrition_targets.status == "provided"
    assert b.nutrition_targets.target_set.provenance.approval_status == "approved"
    assert b.nutrition_targets.target_set.data_use == "production"
    assert_refused(gmp, "it-it-complete", never=("allergy_information_missing", "diabetes_type_missing",
                                                 "targets_missing", "targets_not_approved"))


# ----------------------------------------------------------------------------- scenarios 2-6: data states
def test_s02_missing_allergy_confirmation(gmp):
    assert bundle("it-noallergy").allergies.status == "not_collected"
    assert_refused(gmp, "it-it-noallergy", must=("allergy_information_missing",))


def test_s03_unreviewed_allergies_and_restrictions_are_never_sent_as_confirmed(gmp):
    b = bundle("it-unreviewed")
    assert (b.allergies.status, b.allergies.source) == ("unknown", "patient_reported_unreviewed")
    assert not b.allergies.confirmed_none and b.allergies.allergens == ()
    assert (b.dietary_restrictions.status, b.dietary_restrictions.source) == ("unknown", "patient_reported_unreviewed")
    assert_refused(gmp, "it-it-unreviewed", must=("allergy_information_missing",))


def test_s04_missing_height_and_weight_stay_missing(gmp):
    b = bundle("it-nomeasure")
    assert (b.height.status, b.height.value, b.height.unit) == ("not_collected", None, "cm")
    assert (b.weight.status, b.weight.value, b.weight.unit) == ("not_collected", None, "kg")
    res = assert_refused(gmp, "it-it-nomeasure")
    notes = json.dumps(res.json()["refusal"].get("missing_information", []))
    assert "height" in notes and "weight" in notes                 # reported as missing, never defaulted


@pytest.mark.parametrize("uid,status,source", [("it-notargets", "not_collected", None),
                                               ("it-pending", "provided", None),
                                               ("it-rejected", "unknown", "nutrition_targets_rejected")])
def test_s05_no_approved_nutrition_targets(gmp, uid, status, source):
    t = bundle(uid).nutrition_targets
    assert t.status == status
    if uid == "it-pending":
        assert t.target_set.provenance.approval_status == "pending_approval"
    else:
        assert t.target_set is None and t.source == source
    res = request_plan(gmp, f"it-{uid}")
    assert res.status_code == 200 and res.json()["status"] == "refused", res.text
    nothing_stored(gmp, f"it-{uid}")
    LATENCY.setdefault("refusal_codes", {})[uid] = codes(res)


def test_s06_diabetes_type_disagreement_is_unknown_and_refused(gmp):
    b = bundle("it-conflict")
    assert (b.diabetes_type.status, b.diabetes_type.source, b.diabetes_type.value) == \
        ("unknown", "conflict_patient_vs_doctor", None)
    assert_refused(gmp, "it-it-conflict", must=("diabetes_type_missing",))


# ---------------------------------------------------------------------------- scenarios 7-9: identity and auth
def test_s07_unauthorized_requests(gmp):
    # a doctor account asking for a patient plan: the System Backend refuses the patient-data read
    res = request_plan(gmp, "it-doc1")
    assert res.status_code == 403, res.text
    nothing_stored(gmp, "it-doc1")
    # a valid patient token with an assertion about ANOTHER patient: refused by the System Backend
    raw = httpx.get(f"{URL}{BUNDLE_PATH}", headers={
        **H("it-it-complete"),
        "X-DMS-Service-Assertion": service_auth.encode_assertion(issuer=service_auth.GMP, audience=service_auth.SYSTEM,
                                                                 subject="it-conflict", purpose="gmp.patient_bundle")})
    assert raw.status_code == 403
    # an assertion for the wrong purpose
    raw = httpx.get(f"{URL}{BUNDLE_PATH}", headers={
        **H("it-it-complete"),
        "X-DMS-Service-Assertion": service_auth.encode_assertion(
            issuer=service_auth.GMP, audience=service_auth.SYSTEM, subject="it-complete",
            purpose="gmp.doctor_link_check")})
    assert raw.status_code == 403
    # no assertion at all (e.g. a patient calling the System Backend's GMP endpoint directly)
    assert httpx.get(f"{URL}{BUNDLE_PATH}", headers=H("it-it-complete")).status_code == 403


def test_s08_invalid_expired_and_revoked_tokens(gmp):
    for token in ("not-a-token", "it-expired-it-complete"):
        res = request_plan(gmp, token)
        assert res.status_code == 401, (token, res.text)          # refused by GMP itself, nothing sent
    res = request_plan(gmp, "it-revoked-it-complete")             # GMP accepts it; the System Backend re-checks
    assert res.status_code == 403, res.text
    nothing_stored(gmp, "it-it-complete")
    raw = httpx.get(f"{URL}{BUNDLE_PATH}", headers={
        **H("it-revoked-it-complete"),
        "X-DMS-Service-Assertion": service_auth.encode_assertion(issuer=service_auth.GMP, audience=service_auth.SYSTEM,
                                                                 subject="it-complete", purpose="gmp.patient_bundle")})
    assert raw.status_code == 401


def test_s09_wrong_missing_or_replayed_service_assertion(gmp, monkeypatch):
    real = os.environ["DMS_GMP_SERVICE_SECRET"]
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", "x" * 48)        # GMP configured with the wrong secret
    res = request_plan(gmp, "it-it-complete")
    assert res.status_code == 403, res.text
    monkeypatch.delenv("DMS_GMP_SERVICE_SECRET")                   # GMP not configured
    res = request_plan(gmp, "it-it-complete")
    assert res.status_code == 503, res.text
    monkeypatch.setenv("DMS_GMP_SERVICE_SECRET", real)
    token = service_auth.encode_assertion(issuer=service_auth.GMP, audience=service_auth.SYSTEM,
                                          subject="it-complete", purpose="gmp.patient_bundle")
    headers = {**H("it-it-complete"), "X-DMS-Service-Assertion": token}
    assert httpx.get(f"{URL}{BUNDLE_PATH}", headers=headers).status_code == 200
    assert httpx.get(f"{URL}{BUNDLE_PATH}", headers=headers).status_code == 403     # single use: replay refused
    nothing_stored(gmp, "it-it-complete")


# ------------------------------------------------------------------------ scenario 10: unavailable / timeout
def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_s10_dms_unavailable_or_slower_than_the_timeout(gmp):
    gmp.holder["source"] = SystemBackendClient(f"http://127.0.0.1:{_closed_port()}")
    res = request_plan(gmp, "it-it-complete")
    assert res.status_code == 503 and res.json()["status"] == "retry_later", res.text
    gmp.holder["source"] = SystemBackendClient(URL)
    t0 = time.perf_counter()
    res = request_plan(gmp, "it-it-slow")                           # the instance delays this bundle beyond 5 s
    elapsed = time.perf_counter() - t0
    assert res.status_code == 503 and res.json()["status"] == "retry_later", res.text
    assert 4.5 <= elapsed < 9, elapsed
    LATENCY["slow_patient_gmp_response_s"] = round(elapsed, 3)
    nothing_stored(gmp, "it-it-slow")
    nothing_stored(gmp, "it-it-complete")


# ------------------------------------------------------------------------------ scenario 11: malformed answers
class _Stub(http.server.BaseHTTPRequestHandler):
    body: bytes = b""
    ctype = "application/json"

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", self.ctype)
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):
        pass


def _stub_serving(body: bytes, ctype="application/json"):
    handler = type("Stub", (_Stub,), {"body": body, "ctype": ctype})
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_s11_malformed_or_foreign_answers_are_never_used(gmp):
    real = json.loads(bundle("it-complete").model_dump_json())
    cases = {"not json": (b"<html>oops</html>", "text/html"),
             "not a bundle": (b'{"hello": "world"}', "application/json"),
             "extra field": (json.dumps({**real, "unexpected": True}).encode(), "application/json"),
             "another patient's bundle": (json.dumps(real).encode(), "application/json")}
    for name, (body, ctype) in cases.items():
        server = _stub_serving(body, ctype)
        try:
            gmp.holder["source"] = SystemBackendClient(f"http://127.0.0.1:{server.server_port}")
            res = request_plan(gmp, "it-it-conflict")              # it-complete's real bundle != it-conflict
            assert res.status_code == 502, (name, res.text)
            nothing_stored(gmp, "it-it-conflict")
        finally:
            server.shutdown()


# -------------------------------------------------------------------------------------- latency vs timeout
def test_s12_latency_of_the_real_connection_against_the_five_second_timeout(gmp):
    direct, end_to_end = [], []
    for _ in range(20):
        t0 = time.perf_counter()
        bundle("it-complete")
        direct.append(time.perf_counter() - t0)
    for _ in range(5):
        t0 = time.perf_counter()
        res = request_plan(gmp, "it-it-complete")
        end_to_end.append(time.perf_counter() - t0)
        assert res.status_code == 200 and res.json()["status"] == "refused"

    def stats(xs):
        xs = sorted(xs)
        return {"n": len(xs), "min_s": round(xs[0], 4), "median_s": round(statistics.median(xs), 4),
                "p95_s": round(xs[max(0, int(len(xs) * 0.95) - 1)], 4), "max_s": round(xs[-1], 4)}

    LATENCY.update(dms_bundle_via_gmp_client=stats(direct), gmp_request_end_to_end=stats(end_to_end),
                   gmp_timeout_s=SystemBackendClient(URL)._timeout, paths=PATHS)
    assert max(direct) < 5.0 and max(end_to_end) < 5.0
    report = os.environ.get("DMS_INTEGRATION_REPORT")
    if report:
        Path(report).write_text(json.dumps(LATENCY, indent=1), encoding="utf-8")
