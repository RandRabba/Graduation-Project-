"""GMP patient-data API against a REAL Firestore emulator (the real repositories, queries and durable replay records).

Opt-in: runs only when FIRESTORE_EMULATOR_HOST points at a LOCAL emulator; the project is a "demo-" project (never a
real one). SYNTHETIC data only. Firebase ID-token verification is still a TEST DOUBLE here (there is no Auth
emulator in this setup); token checks are covered by tests/test_gmp_data.py and tests/test_auth.py.

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 .venv/Scripts/python.exe -m pytest tests/test_gmp_data_firestore.py
"""
import os
import urllib.request
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from pydantic import SecretStr

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
PROJECT = "demo-dms-gmp"
pytestmark = pytest.mark.skipif(not HOST, reason="set FIRESTORE_EMULATOR_HOST to a local Firestore emulator")
if HOST and HOST.split(":")[0] not in ("127.0.0.1", "localhost"):
    raise RuntimeError("these tests run only against a LOCAL Firestore emulator")

from fastapi.testclient import TestClient  # noqa: E402

from app.api.v1 import gmp_data  # noqa: E402
from app.auth import deps  # noqa: E402
from app.auth import service_assertions as sa  # noqa: E402
from app.auth.tokens import InvalidTokenError  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.firebase import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.chat_repository import conversation_id  # noqa: E402

SECRET = "synthetic-test-gmp-service-secret-0123456789"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TOKENS = {"p1-token": "p1", "p2-token": "p2", "doc1-token": "doc1", "doc2-token": "doc2"}
BUNDLE, DOCTOR = "/api/v1/gmp/patient-data-bundle", "/api/v1/gmp/doctor-authorization"


def _client():
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore
    return firestore.Client(project=PROJECT, credentials=AnonymousCredentials())


def _clear():
    url = f"http://{HOST}/emulator/v1/projects/{PROJECT}/databases/(default)/documents"
    urllib.request.urlopen(urllib.request.Request(url, method="DELETE"), timeout=10).read()


def _seed(db):
    db.document("users/p1").set({"role": "patient", "email": "p1@example.com", "dateOfBirth": "1980-02-03",
                                 "diabetesType": "type2", "fullName": "Synthetic One"})
    db.document("users/p2").set({"role": "patient", "email": "p2@example.com"})
    db.document("users/doc1").set({"role": "doctor", "email": "doc1@example.com"})
    db.document("users/doc2").set({"role": "doctor", "email": "doc2@example.com"})
    db.document("doctors/doc1/patients/p1").set({"patientUid": "p1", "seq": 1, "linkedAt": NOW})
    db.document("doctors/doc1/patients/p1/consultations/c1").set(
        {"at": int((NOW - timedelta(days=3)).timestamp()), "dx": {"conditions": ["hypertension"]}})
    db.document(f"conversations/{conversation_id('doc1', 'p1')}/prescriptions/v1").set(
        {"drugName": "Synthetic drug A", "status": "active", "endDate": None, "dose": 5})
    db.document("patients/p1/readings/r1").set({"value": 112, "at": NOW - timedelta(days=1), "timing": "fasting"})
    db.document("patients/p1/readings/r-old").set({"value": 90, "at": NOW - timedelta(days=200)})
    db.document("patients/p2/readings/r9").set({"value": 140, "at": NOW - timedelta(hours=5)})
    comp = lambda cid, src, rec, g: {"component_id": cid,  # noqa: E731
                                     "nutrition_match": {"status": "matched", "source": src, "record_id": rec},
                                     "portion": {"amount": g, "unit": "g", "source": "ai_visual_estimate"}}
    db.document("patients/p1/mealAnalyses/m1").set({
        "status": "confirmed", "confirmedEatenAt": NOW - timedelta(days=2),
        "confirmation": {"meal_type": "lunch", "eaten_at": (NOW - timedelta(days=2)).isoformat(), "revision": 1,
                         "components": [comp("c1", "bahrain_fct", "FOOD_0008", 300.0)]}})


@pytest.fixture
def emu(monkeypatch):
    _clear()
    db = _client()
    _seed(db)

    def fake_verify(token, **_):                 # TEST DOUBLE for Firebase ID-token verification
        if token not in TOKENS:
            raise InvalidTokenError("bad token")
        return {"uid": TOKENS[token], "email": f"{TOKENS[token]}@example.com"}
    monkeypatch.setattr(deps, "verify_token", fake_verify)
    monkeypatch.setattr(settings, "GMP_SERVICE_SECRET", SecretStr(SECRET))
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[gmp_data.get_now] = lambda: NOW
    yield {"client": TestClient(app), "db": db}
    app.dependency_overrides.clear()


def assertion(sub, purpose="gmp.patient_bundle"):
    t = int(datetime.now(timezone.utc).timestamp())
    return jwt.encode({"iss": sa.GMP, "aud": sa.SYSTEM, "sub": sub, "purpose": purpose, "iat": t, "exp": t + 60,
                       "jti": os.urandom(12).hex()}, SECRET, algorithm="HS256")


def H(token, sub, purpose="gmp.patient_bundle", value=None):
    return {"Authorization": f"Bearer {token}", "X-DMS-Service-Assertion": value or assertion(sub, purpose)}


def test_bundle_from_real_firestore_queries(emu):
    r = emu["client"].get(BUNDLE, headers=H("p1-token", "p1"))
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["patient_id"] == "p1" and b["date_of_birth"]["value"] == "1980-02-03"
    assert b["diabetes_type"]["value"] == "type2"
    assert [c["code"] for c in b["conditions"]["items"]] == ["hypertension"]       # via the collection-group query
    assert [m["name"] for m in b["medications"]["items"]] == ["Synthetic drug A"]
    assert [x["reading_id"] for x in b["glucose_readings"]["items"]] == ["r1"]      # 90-day window applied
    assert [m["meal_record_id"] for m in b["confirmed_meals"]["items"]] == ["m1"]
    assert b["confirmed_meals"]["items"][0]["items"][0]["food_ref"] == "bahrain_fct:FOOD_0008"
    for name in ("sex", "height", "weight", "allergies", "dietary_restrictions", "nutrition_targets"):
        assert b[name]["status"] == "not_collected"                                # never a default
    assert b["allergies"]["confirmed_none"] is False and "dose" not in r.text and "Synthetic One" not in r.text


def test_patient_isolation_on_real_data(emu):
    c = emu["client"]
    assert c.get(BUNDLE, headers=H("p2-token", "p1")).status_code == 403            # p2 token, assertion for p1
    b2 = c.get(BUNDLE, headers=H("p2-token", "p2")).json()
    assert b2["patient_id"] == "p2" and [x["reading_id"] for x in b2["glucose_readings"]["items"]] == ["r9"]
    assert b2["conditions"]["status"] == "not_collected" and b2["confirmed_meals"]["status"] == "not_collected"


def test_durable_single_use_assertions_in_firestore_survive_a_restart(emu):
    token = assertion("p1")
    c = emu["client"]
    assert c.get(BUNDLE, headers=H("p1-token", "p1", value=token)).status_code == 200
    records = list(emu["db"].collection(sa.REPLAY_COLLECTION).stream())
    assert len(records) == 1
    assert c.get(BUNDLE, headers=H("p1-token", "p1", value=token)).status_code == 403
    restarted = _client()                                                         # new process / new client
    app.dependency_overrides[get_db] = lambda: restarted
    assert TestClient(app).get(BUNDLE, headers=H("p1-token", "p1", value=token)).status_code == 403


def test_concurrent_reuse_of_one_assertion_is_accepted_once(emu):
    import threading
    token, codes = assertion("p1"), []
    barrier = threading.Barrier(5)

    def call():
        barrier.wait()
        codes.append(TestClient(app).get(BUNDLE, headers=H("p1-token", "p1", value=token)).status_code)
    threads = [threading.Thread(target=call) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(codes) == [200, 403, 403, 403, 403]


def test_doctor_authorization_uses_the_real_link_documents(emu):
    c = emu["client"]
    ok = c.get(DOCTOR, params={"patient_uid": "p1"}, headers=H("doc1-token", "p1", "gmp.doctor_link_check"))
    assert ok.status_code == 200 and ok.json() == {"linked": True, "doctor_uid": "doc1"}
    assert c.get(DOCTOR, params={"patient_uid": "p1"},
                 headers=H("doc2-token", "p1", "gmp.doctor_link_check")).status_code == 403
    assert c.get(DOCTOR, params={"patient_uid": "p1"},
                 headers=H("p1-token", "p1", "gmp.doctor_link_check")).status_code == 403      # not a doctor


def test_revoked_session_is_refused(emu, monkeypatch):
    real = deps.verify_token

    def revoking(token, **kw):
        if kw.get("check_revoked"):
            raise InvalidTokenError("revoked")
        return real(token, **kw)
    monkeypatch.setattr(deps, "verify_token", revoking)
    assert emu["client"].get(BUNDLE, headers=H("p1-token", "p1")).status_code == 401
