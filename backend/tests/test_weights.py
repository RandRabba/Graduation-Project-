"""GET /patients/{id}/weights: the patient's body weights, for their linked doctor only."""

from datetime import datetime, timezone

import pytest

from app.services import doctor_service
from tests.conftest import T0, T1, T2, auth

DOC = auth("doctor-token")
URL = "/api/v1/patients/1/weights"


@pytest.fixture
def weights(db):
    """As the Patient App stores them (patients/{uid}/weights)."""
    db.put("patients", "p1", "weights", "manual-1",
           {"kg": 70.5, "heightCm": 172, "at": T1, "source": "manual", "createdAt": T1})
    db.put("patients", "p1", "weights", "mi_scale_2-2",
           {"kg": 56.35, "heightCm": 165, "at": T2, "source": "mi_scale_2", "steady": True,
            "raw": "22062cb2070101010f21", "createdAt": T2})
    db.put("patients", "p1", "weights", "manual-0", {"kg": 71, "at": T0, "source": "manual"})  # no height
    db.put("patients", "p1", "weights", "broken-1", {"at": T0, "source": "manual"})  # no weight
    db.put("patients", "p2", "weights", "manual-9", {"kg": 90, "at": T1, "source": "manual"})
    return db


def test_weights_newest_first_with_height_and_bmi(client, weights):
    r = client.get(URL, headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        {"id": "mi_scale_2-2", "kg": 56.35, "heightCm": 165.0, "bmi": 20.7, "at": int(T2.timestamp()), "src": "mi_scale_2"},
        {"id": "manual-1", "kg": 70.5, "heightCm": 172.0, "bmi": 23.8, "at": int(T1.timestamp()), "src": "manual"},
        {"id": "manual-0", "kg": 71.0, "heightCm": None, "bmi": None, "at": int(T0.timestamp()), "src": "manual"},
    ]  # the document without a weight is skipped; p2's weight is not here


def test_weights_limit_and_since(client, weights):
    assert [w["id"] for w in client.get(f"{URL}?limit=1", headers=DOC).json()] == ["mi_scale_2-2"]
    r = client.get(f"{URL}?since={int(T1.timestamp())}", headers=DOC)
    assert [w["id"] for w in r.json()] == ["mi_scale_2-2", "manual-1"]


def test_weights_reject_bad_query(client, weights):
    for q in ("limit=0", "limit=5000", "since=-1"):
        assert client.get(f"{URL}?{q}", headers=DOC).status_code == 422, q


def test_no_weights_is_an_empty_list(client):
    r = client.get(URL, headers=DOC)
    assert r.status_code == 200
    assert r.json() == []


def test_only_doctors_read_weights(client, weights):
    assert client.get(URL).status_code == 401
    for token in ("patient-token", "patient2-token", "caregiver-token"):
        assert client.get(URL, headers=auth(token)).status_code == 403, token


def test_a_doctor_reads_only_their_linked_patients(client, weights, db):
    # not linked: the same 404 as a patient that does not exist
    assert client.get(URL, headers=auth("doctor2-token")).status_code == 404
    assert client.get("/api/v1/patients/2/weights", headers=DOC).status_code == 404
    # doctor 2's patient number 1 is p2: p2's weight, never p1's
    db.put("doctors", "doc2", "patients", "p2", {"patientUid": "p2", "linkedAt": T0, "seq": 1})
    r = client.get(URL, headers=auth("doctor2-token"))
    assert [w["id"] for w in r.json()] == ["manual-9"]


def test_weight_out_checks_every_field():
    at = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
    ok = doctor_service.weight_out({"id": "x", "kg": 80, "heightCm": 180, "at": at, "source": "manual"})
    assert ok is not None and ok.bmi == 24.7
    # out of range or the wrong type: skipped (weight, time) or left out (height)
    assert doctor_service.weight_out({"id": "x", "kg": 1, "at": at}) is None
    assert doctor_service.weight_out({"id": "x", "kg": 301, "at": at}) is None
    assert doctor_service.weight_out({"id": "x", "kg": True, "at": at}) is None
    assert doctor_service.weight_out({"id": "x", "kg": "70", "at": at}) is None
    assert doctor_service.weight_out({"id": "x", "kg": 70, "at": "yesterday"}) is None
    no_height = doctor_service.weight_out({"id": "x", "kg": 70, "heightCm": 0, "at": at})
    assert no_height.heightCm is None and no_height.bmi is None
    # an unknown source is reported as manual, never as the scale
    assert doctor_service.weight_out({"id": "x", "kg": 70, "at": at, "source": "other"}).src == "manual"


def test_bmi_rounds_like_the_apps():
    assert doctor_service.bmi(70, 175) == 22.9
    assert doctor_service.bmi(56.35, 165) == 20.7
    assert doctor_service.bmi(100, 200) == 25.0
    assert doctor_service.bmi(70, None) is None
