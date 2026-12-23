"""GET /patients/{id}/deleted-alerts: critical alerts whose reading the patient deleted (the alert document stays)."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.api.v1 import patients as patients_api
from app.repositories import doctor_repository
from app.repositories.doctor_repository import DoctorRepository
from tests.conftest import auth

DOC = auth("doctor-token")
URL = "/api/v1/patients/1/deleted-alerts"


def ago(**kw):
    return datetime.now(timezone.utc).replace(microsecond=0) - timedelta(**kw)


def put_alert(db, at, /, *, uid="p1", source="manual", type="critical_high", glucose=340, reading=False, **change):
    """An alert as the Patient App stores it: the id of its reading, one minute after it. ``reading``: still there."""
    alert_id = f"{source}-{int(at.timestamp())}"
    data = {"type": type, "message": "Very high glucose", "at": at + timedelta(minutes=1), "read": False,
            "glucose": glucose, "readingAt": at, "caregiverNotified": False, **change}
    db.put("patients", uid, "alerts", alert_id, {k: v for k, v in data.items() if v is not None})
    if reading:
        db.put("patients", uid, "readings", alert_id, {"value": glucose, "at": at, "source": source})
    return alert_id


def ids(client, query=""):
    r = client.get(URL + query, headers=DOC)
    assert r.status_code == 200
    return [a["id"] for a in r.json()]


def test_deleted_critical_readings_newest_first(client, db):
    old, new = ago(days=2), ago(hours=1)
    a = put_alert(db, old, type="critical_low", glucose=48.5)
    b = put_alert(db, new)
    assert client.get(URL, headers=DOC).json() == [
        {"id": b, "v": 340.0, "at": int(new.timestamp()), "type": "critical_high"},
        {"id": a, "v": 48.5, "at": int(old.timestamp()), "type": "critical_low"},
    ]


def test_an_alert_whose_reading_still_exists_is_not_returned(client, db):
    alert = put_alert(db, ago(hours=1), reading=True)
    assert ids(client) == []
    db.collection("patients").document("p1").collection("readings").document(alert).delete()  # the patient deletes it
    assert ids(client) == [alert]
    db.put("patients", "p1", "readings", alert, {"value": 340, "at": ago(hours=1), "source": "manual"})  # typed again
    assert ids(client) == []


@pytest.mark.parametrize("kind", ["low", "high", "emergency", "report_ready", None])
def test_only_critical_glucose_alerts(client, db, kind):
    put_alert(db, ago(hours=1), type=kind)
    assert ids(client) == []


def test_an_sos_call_is_not_returned(client, db):
    db.put("patients", "p1", "alerts", "sos-1790000000000", {"type": "emergency", "message": "help", "at": ago(hours=1)})
    assert ids(client) == []
    assert [s["id"] for s in client.get("/api/v1/patients/1/sos", headers=DOC).json()] == ["sos-1790000000000"]


@pytest.mark.parametrize("source", ["simulator", "dexcom", "unknown", "manualish"])
def test_simulator_and_unknown_origins_are_not_returned(client, db, source):
    put_alert(db, ago(hours=1), source=source)
    assert ids(client) == []


@pytest.mark.parametrize("broken", [
    {"readingAt": None}, {"glucose": None}, {"readingAt": "yesterday"}, {"readingAt": 1790000000},
    {"glucose": "340"}, {"glucose": True}, {"glucose": float("nan")}, {"at": None},
])
def test_an_alert_without_a_reading_time_or_glucose_is_skipped(client, db, broken):
    put_alert(db, ago(hours=1), **broken)
    good = put_alert(db, ago(hours=2))
    assert ids(client) == [good]


def test_only_the_last_ten_days(client, db):
    inside = put_alert(db, ago(days=10) + timedelta(minutes=5))
    put_alert(db, ago(days=10, minutes=5))
    # the alert (one minute later) is inside the window but its reading is not: the reading's time decides
    put_alert(db, ago(days=10, seconds=30))
    assert ids(client) == [inside]


def test_the_period_is_the_dashboards():
    clinical = Path(__file__).parents[2] / "doctor_dashboard" / "js" / "core" / "clinical.js"
    found = re.search(r"export const ALERT_DAYS = (\d+);", clinical.read_text(encoding="utf-8"))
    assert int(found.group(1)) == patients_api.ALERT_DAYS == 10


def test_limit_counts_only_returned_alerts(client, db):
    put_alert(db, ago(hours=1), reading=True)  # newest, but not deleted: it does not use up the limit
    b, c, d = (put_alert(db, ago(hours=h)) for h in (2, 3, 4))
    assert ids(client, "?limit=2") == [b, c]
    assert ids(client) == [b, c, d]
    for bad in (0, 201):
        assert client.get(f"{URL}?limit={bad}", headers=DOC).status_code == 422


def test_one_existence_check_per_candidate_only(client, db, monkeypatch):
    checked = []
    real = DoctorRepository.reading_exists
    monkeypatch.setattr(DoctorRepository, "reading_exists",
                        lambda self, uid, rid: checked.append(rid) or real(self, uid, rid))
    gone, kept = put_alert(db, ago(hours=1)), put_alert(db, ago(hours=2), reading=True)
    put_alert(db, ago(hours=3), type="high")
    put_alert(db, ago(hours=4), source="simulator")
    put_alert(db, ago(hours=5), glucose=None)
    put_alert(db, ago(days=11))
    assert ids(client) == [gone]
    assert checked == [gone, kept]


def test_the_alerts_read_are_capped_to_the_newest(client, db, monkeypatch):
    monkeypatch.setattr(doctor_repository, "ALERTS_READ_MAX", 2)
    a, b, _ = (put_alert(db, ago(hours=h)) for h in (1, 2, 3))
    assert ids(client) == [a, b]


def test_needs_a_linked_doctor(client, db):
    put_alert(db, ago(hours=1))
    put_alert(db, ago(hours=1), uid="p2")
    assert client.get("/api/v1/patients/2/deleted-alerts", headers=DOC).status_code == 404
    assert client.get(URL, headers=auth("doctor2-token")).status_code == 404
    for token in ("patient-token", "caregiver-token"):
        assert client.get(URL, headers=auth(token)).status_code == 403
    assert client.get(URL).status_code == 401


def test_nothing_after_an_unlink(client, db):
    alert = put_alert(db, ago(hours=1))
    assert ids(client) == [alert]
    DoctorRepository(db).unlink("doc1", "p1")
    assert client.get(URL, headers=DOC).status_code == 404
    assert client.get("/api/v1/dashboard", headers=DOC).json()["deletedAlerts"] == {}


def test_another_patients_reading_does_not_hide_the_alert(client, db):
    at = ago(hours=1)
    alert = put_alert(db, at)
    db.put("patients", "p2", "readings", alert, {"value": 340, "at": at, "source": "manual"})
    assert ids(client) == [alert]


def test_a_failed_read_does_not_stop_the_dashboard(client, db, monkeypatch, caplog):
    put_alert(db, ago(hours=1))
    db.put("doctors", "doc1", "patients", "p2", {"patientUid": "p2", "linkedAt": ago(days=1), "seq": 2})
    other = put_alert(db, ago(hours=2), uid="p2")
    real = DoctorRepository.manual_critical_alerts

    def failing(self, uid, *, since):
        if uid == "p1":
            raise RuntimeError("Firestore is down")
        return real(self, uid, since=since)

    monkeypatch.setattr(DoctorRepository, "manual_critical_alerts", failing)
    r = client.get("/api/v1/dashboard", headers=DOC)
    assert r.status_code == 200
    data = r.json()
    assert data["deletedAlerts"]["1"] is None  # not []: unknown, not "none"
    assert [a["id"] for a in data["deletedAlerts"]["2"]] == [other]  # only the patient whose read failed
    assert len(data["readings"]["1"]) == 2
    assert "Could not read a patient's deleted alerts" in caplog.text
    with pytest.raises(RuntimeError):  # the separate route stays strict
        client.get(URL, headers=DOC)


def test_the_bundle_equals_the_separate_route(client, db):
    alert = put_alert(db, ago(hours=1))
    put_alert(db, ago(hours=2), reading=True)
    put_alert(db, ago(hours=1), uid="p2")  # not linked to this doctor
    data = client.get("/api/v1/dashboard", headers=DOC).json()
    assert [a["id"] for a in data["deletedAlerts"]["1"]] == [alert]
    assert data["deletedAlerts"] == {"1": client.get(URL, headers=DOC).json()}
    assert client.get("/api/v1/dashboard", headers=auth("doctor2-token")).json()["deletedAlerts"] == {}
