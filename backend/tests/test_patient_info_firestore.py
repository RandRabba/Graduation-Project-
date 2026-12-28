"""GMP patient information (Phase 10B) against a REAL Firestore emulator: the real PatientInfoRepository (batches,
ordered queries, the target-approval TRANSACTION), the real GmpDataRepository (collection-group link query) and the
actual bundle endpoint. Opt-in, LOCAL emulator, "demo-" project, SYNTHETIC data. ID-token verification is a TEST
DOUBLE (as in test_gmp_data_firestore.py).

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8085 .venv/Scripts/python.exe -m pytest tests/test_patient_info_firestore.py
"""
from datetime import timedelta

import pytest

from tests.test_gmp_data_firestore import BUNDLE, H, HOST, NOW, emu  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not HOST, reason="set FIRESTORE_EMULATOR_HOST to a local Firestore emulator")

from app.api.v1 import patient_info as api  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402

P1 = "/api/v1/patients/1"
TARGETS = {"daily": {"energy_kcal": {"minimum": 1500, "maximum": 1900, "unit": "kcal"}},
           "per_slot": {s: {"energy_kcal": {"maximum": 700, "unit": "kcal"}} for s in ("breakfast", "lunch", "dinner")},
           "effective_from": (NOW - timedelta(days=1)).date().isoformat()}


def A(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def real(emu, monkeypatch):  # noqa: F811
    emu["db"].document("doctors/doc2/patients/p1").set({"patientUid": "p1", "seq": 1, "linkedAt": NOW})
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", ["doc2"])
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL", False)
    monkeypatch.setattr(settings, "GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES", False)
    monkeypatch.setattr(settings, "GMP_ACCEPT_UNREVIEWED_PATIENT_RESTRICTIONS", False)
    app.dependency_overrides[api.get_now] = lambda: NOW
    return emu


def test_real_storage_review_lifecycle_and_bundle(real):
    c, db = real["client"], real["db"]
    r = c.put("/api/v1/me/patient-info/allergies", json={"allergens": [{"code": "eggs"}]}, headers=A("p1-token"))
    assert r.status_code == 200, r.text
    assert c.get(BUNDLE, headers=H("p1-token", "p1")).json()["allergies"]["status"] == "unknown"
    rv = c.post(f"{P1}/patient-info/allergies/review", json={"supplied_at": r.json()["supplied_at"]},
                headers=A("doc1-token"))
    assert rv.status_code == 200, rv.text
    c.put(f"{P1}/patient-info/dietary-restrictions", json={"confirmed_none": True}, headers=A("doc1-token"))
    c.post("/api/v1/me/patient-info/measurements", json={"kind": "height", "value": 170, "unit": "cm",
                                                         "measured_on": NOW.date().isoformat()}, headers=A("p1-token"))
    tid = c.post(f"{P1}/nutrition-targets", json=TARGETS, headers=A("doc1-token")).json()["id"]
    assert c.post(f"{P1}/nutrition-targets/{tid}/submit", headers=A("doc1-token")).status_code == 200
    assert c.post(f"{P1}/nutrition-targets/{tid}/approve", headers=A("doc1-token")).status_code == 403   # author
    a = c.post(f"{P1}/nutrition-targets/{tid}/approve", headers=A("doc2-token"))                          # real txn
    assert a.status_code == 200 and a.json()["status"] == "approved", a.text
    stored = db.document(f"patients/p1/gmpNutritionTargets/{tid}").get().to_dict()
    assert stored["approved_by_uid"] == "doc2" and stored["created_by_uid"] == "doc1"
    history = list(db.collection("patients/p1/gmpPatientInfoHistory").stream())
    assert len(history) == 3                                          # patient entry, review, restrictions

    b = c.get(BUNDLE, headers=H("p1-token", "p1")).json()             # real collection-group link query
    assert b["allergies"] == {"status": "provided", "source": "clinician_reviewed", "confirmed_none": False,
                              "allergens": ["eggs"]}
    assert b["dietary_restrictions"] == {"status": "provided", "source": "clinician_entered", "items": []}
    assert b["height"]["value"] == 170.0 and b["height"]["measured_on"] == NOW.date().isoformat()
    ts = b["nutrition_targets"]["target_set"]
    assert ts["provenance"]["approval_status"] == "approved" and ts["provenance"]["approved_by"] == "doc2"
    assert c.get(BUNDLE, headers=H("p2-token", "p2")).json()["allergies"]["status"] == "not_collected"  # isolation


def test_real_unlinked_doctor_and_patient_cannot_write_clinical_records(real):
    c = real["client"]
    assert c.post("/api/v1/patients/1/nutrition-targets", json=TARGETS, headers=A("p1-token")).status_code == 403
    assert c.put("/api/v1/patients/2/patient-info/allergies", json={"confirmed_none": True},
                 headers=A("doc1-token")).status_code == 404
