"""GET /dashboard and GET /sos: the same answers as the separate routes, in one request, for this doctor only."""

from tests.conftest import T0, T1, T2, auth
from tests.test_chat import msg

PER = {"readings": "readings", "meals": "meals", "consultations": "consultations", "doses": "doses", "requests": "requests",
       "ins": "instructions", "chat": "chat", "sos": "sos", "weights": "weights"}


def seed(db):
    msg(db, "m1", "patient", "I had a low of 51 last night", T0)
    msg(db, "m2", "doctor", "Take 2 units less in the evening", T1)
    db.put("patients", "p1", "weights", "w1", {"kg": 70.5, "heightCm": 172, "at": T2, "source": "manual"})
    db.put("patients", "p1", "sos", "s1", {"at": T1, "note": "help", "caregiverNotified": True})
    return db


def test_the_bundle_equals_the_separate_routes(client, db):
    seed(db)
    h = auth("doctor-token")
    b = client.get("/api/v1/dashboard", headers=h)
    assert b.status_code == 200
    data = b.json()
    assert data["doctor"] == client.get("/api/v1/doctor", headers=h).json()
    assert data["patients"] == client.get("/api/v1/patients", headers=h).json()
    assert data["reminders"] == client.get("/api/v1/reminders", headers=h).json()
    assert data["reviewed"] == client.get("/api/v1/notifications/reviewed", headers=h).json()
    for key, route in PER.items():
        assert data[key] == {"1": client.get(f"/api/v1/patients/1/{route}", headers=h).json()}, key
    assert len(data["readings"]["1"]) == 2 and len(data["chat"]["1"]) == 2 and len(data["weights"]["1"]) == 1


def test_the_bundle_carries_the_simulator_source_too(client, db):
    db.put("patients", "p1", "readings", "simulator-1", {"value": 47, "at": T2.replace(minute=40), "source": "simulator"})
    h = auth("doctor-token")
    data = client.get("/api/v1/dashboard", headers=h).json()
    assert data["readings"]["1"][0]["src"] == "simulator"
    assert data["readings"] == {"1": client.get("/api/v1/patients/1/readings", headers=h).json()}


def test_the_bundle_holds_only_this_doctors_patients(client, db):
    seed(db)
    data = client.get("/api/v1/dashboard", headers=auth("doctor2-token")).json()
    assert data["patients"] == {} and all(data[k] == {} for k in PER)
    assert client.get("/api/v1/sos", headers=auth("doctor2-token")).json() == {}


def test_only_doctors_get_the_bundle(client, db):
    for tok in ("patient-token", "caregiver-token"):
        assert client.get("/api/v1/dashboard", headers=auth(tok)).status_code == 403
        assert client.get("/api/v1/sos", headers=auth(tok)).status_code == 403
    assert client.get("/api/v1/dashboard").status_code == 401


def test_all_sos_equals_each_patients_sos(client, db):
    seed(db)
    h = auth("doctor-token")
    assert client.get("/api/v1/sos", headers=h).json() == {"1": client.get("/api/v1/patients/1/sos", headers=h).json()}
