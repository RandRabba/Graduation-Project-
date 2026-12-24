from tests.conftest import T0, T1, T2, auth

DOC = auth("doctor-token")


def test_patients_only_those_linked_to_the_doctor(client):
    r = client.get("/api/v1/patients", headers=DOC)
    assert r.status_code == 200
    body = r.json()
    assert list(body) == ["1"]
    p = body["1"]
    assert p["name"] == "Sobhi"
    assert p["reportedType"] == "Type 1"
    assert isinstance(p["age"], int)
    assert p["sex"] is None
    assert p["linkedAt"] == int(T0.timestamp())


def test_patients_are_listed_by_number(client, db):
    db.put("users", "p3", {"role": "patient", "email": "third@example.com", "fullName": "Third"})
    db.put("doctors", "doc1", "patients", "p3", {"patientUid": "p3", "linkedAt": T1, "seq": 3})
    body = client.get("/api/v1/patients", headers=DOC).json()
    assert list(body) == ["1", "3"]
    assert body["3"]["name"] == "Third"


def test_second_doctor_sees_nobody(client):
    r = client.get("/api/v1/patients", headers=auth("doctor2-token"))
    assert r.status_code == 200
    assert r.json() == {}


def test_patients_need_a_doctor(client):
    assert client.get("/api/v1/patients").status_code == 401
    assert client.get("/api/v1/patients", headers=auth("patient-token")).status_code == 403
    assert client.get("/api/v1/patients", headers=auth("caregiver-token")).status_code == 403


def test_readings_newest_first_and_mapped(client):
    r = client.get("/api/v1/patients/1/readings", headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        {"id": "dexcom-2", "v": 260.0, "at": int(T2.timestamp()), "src": "cgm", "type": "RBS"},
        {"id": "manual-1", "v": 105.0, "at": int(T1.timestamp()), "src": "manual", "type": "FBS"},
    ]  # the document without a value is skipped


def test_simulator_readings_keep_their_own_source(client, db):
    t3 = T2.replace(minute=40)
    db.put("patients", "p1", "readings", "simulator-1", {"value": 47, "at": t3, "source": "simulator"})
    r = client.get("/api/v1/patients/1/readings", headers=DOC)
    assert r.status_code == 200
    assert r.json()[0] == {"id": "simulator-1", "v": 47.0, "at": int(t3.timestamp()), "src": "simulator", "type": "RBS"}
    # the other sources are mapped as before: a simulator reading never turns another one into "simulator"
    assert {x["id"]: x["src"] for x in r.json()} == {"simulator-1": "simulator", "dexcom-2": "cgm", "manual-1": "manual"}


def test_readings_limit_and_since(client):
    r = client.get("/api/v1/patients/1/readings?limit=1", headers=DOC)
    assert [x["id"] for x in r.json()] == ["dexcom-2"]
    r = client.get(f"/api/v1/patients/1/readings?since={int(T2.timestamp())}", headers=DOC)
    assert [x["id"] for x in r.json()] == ["dexcom-2"]


def test_readings_reject_bad_query(client):
    assert client.get("/api/v1/patients/1/readings?limit=0", headers=DOC).status_code == 422
    assert client.get("/api/v1/patients/1/readings?limit=5000", headers=DOC).status_code == 422
    assert client.get("/api/v1/patients/1/readings?since=-1", headers=DOC).status_code == 422


def test_unknown_patient_numbers_are_404(client):
    a = client.get("/api/v1/patients/2/readings", headers=DOC)  # the doctor has no patient 2
    b = client.get("/api/v1/patients/999/readings", headers=DOC)
    assert a.status_code == b.status_code == 404
    assert a.json() == b.json()


def test_patient_ids_must_be_whole_numbers(client):
    for bad in ("p1", "0", "-3", "1.5", "99999999999999999999"):
        assert client.get(f"/api/v1/patients/{bad}/readings", headers=DOC).status_code == 422, bad


def test_other_roles_cannot_read_readings(client):
    for token in ("patient-token", "caregiver-token"):
        assert client.get("/api/v1/patients/1/readings", headers=auth(token)).status_code == 403
    assert client.get("/api/v1/patients/1/readings").status_code == 401


def test_second_doctor_cannot_read_first_doctors_patient(client, db):
    # Patient number 1 of doctor 2 is a different patient, never doctor 1's.
    assert client.get("/api/v1/patients/1/readings", headers=auth("doctor2-token")).status_code == 404
    db.put("doctors", "doc2", "patients", "p2", {"patientUid": "p2", "linkedAt": T0, "seq": 1})
    r = client.get("/api/v1/patients/1/readings", headers=auth("doctor2-token"))
    assert [x["id"] for x in r.json()] == ["manual-9"]  # p2's reading, not p1's
    r = client.get("/api/v1/patients", headers=auth("doctor2-token"))
    assert r.json()["1"]["name"] == "Other"


def _put_sos(db, uid, alert_id, at, message="", notified=True, read=None):
    """An SOS as the patient app stores it, and (when read is not None) the caregiver's notification for it."""
    db.put("patients", uid, "alerts", alert_id,
           {"type": "emergency", "message": message, "at": at, "read": True, "caregiverNotified": notified})
    if read is not None:
        db.put("caregiverNotifications", f"{uid}_{alert_id}", {"kind": "sos", "patientUid": uid, "read": read})


def test_sos_newest_first_with_note_and_seen(client, db):
    _put_sos(db, "p1", "sos-1", T1, message="I feel dizzy", read=True)
    _put_sos(db, "p1", "sos-2", T2, message="  ", read=False)
    r = client.get("/api/v1/patients/1/sos", headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        {"id": "sos-2", "at": int(T2.timestamp()), "note": "", "notified": True, "seen": False},
        {"id": "sos-1", "at": int(T1.timestamp()), "note": "I feel dizzy", "notified": True, "seen": True},
    ]


def test_sos_without_a_caregiver_is_never_seen(client, db):
    # Even a stray notification document does not make a call "seen" when nobody was told.
    _put_sos(db, "p1", "sos-1", T1, notified=False, read=True)
    assert client.get("/api/v1/patients/1/sos", headers=DOC).json() == [
        {"id": "sos-1", "at": int(T1.timestamp()), "note": "", "notified": False, "seen": False}
    ]


def test_sos_notified_but_notification_missing_is_not_seen(client, db):
    _put_sos(db, "p1", "sos-1", T1, message="help")  # no notification document
    body = client.get("/api/v1/patients/1/sos", headers=DOC).json()
    assert body[0]["notified"] is True and body[0]["seen"] is False


def test_sos_ignores_other_alerts_other_patients_and_broken_documents(client, db):
    _put_sos(db, "p1", "sos-1", T1, message="mine")
    db.put("patients", "p1", "alerts", "reading-5", {"type": "critical_low", "message": "45", "at": T2})
    db.put("patients", "p1", "alerts", "sos-broken", {"type": "emergency", "message": "no time"})
    _put_sos(db, "p2", "sos-9", T2, message="not mine")
    body = client.get("/api/v1/patients/1/sos", headers=DOC).json()
    assert [x["id"] for x in body] == ["sos-1"]


def test_sos_seen_is_not_taken_from_another_patients_notification(client, db):
    # The notification id is {patientUid}_{alertId}: p2's notification cannot mark p1's call as seen.
    _put_sos(db, "p1", "sos-1", T1, message="mine", read=False)
    db.put("caregiverNotifications", "p2_sos-1", {"kind": "sos", "patientUid": "p2", "read": True})
    assert client.get("/api/v1/patients/1/sos", headers=DOC).json()[0]["seen"] is False


def test_sos_limit_and_empty(client, db):
    assert client.get("/api/v1/patients/1/sos", headers=DOC).json() == []
    _put_sos(db, "p1", "sos-1", T1)
    _put_sos(db, "p1", "sos-2", T2)
    r = client.get("/api/v1/patients/1/sos?limit=1", headers=DOC)
    assert [x["id"] for x in r.json()] == ["sos-2"]
    assert client.get("/api/v1/patients/1/sos?limit=0", headers=DOC).status_code == 422
    assert client.get("/api/v1/patients/1/sos?limit=500", headers=DOC).status_code == 422


def test_sos_needs_a_linked_doctor(client, db):
    _put_sos(db, "p1", "sos-1", T1)
    assert client.get("/api/v1/patients/2/sos", headers=DOC).status_code == 404
    assert client.get("/api/v1/patients/1/sos", headers=auth("doctor2-token")).status_code == 404
    for token in ("patient-token", "caregiver-token"):
        assert client.get("/api/v1/patients/1/sos", headers=auth(token)).status_code == 403
    assert client.get("/api/v1/patients/1/sos").status_code == 401


def test_not_stored_yet_endpoints_return_empty_lists(client):
    for name in ("meals", "consultations", "doses", "requests", "chat"):
        r = client.get(f"/api/v1/patients/1/{name}", headers=DOC)
        assert r.status_code == 200 and r.json() == [], name
        assert client.get(f"/api/v1/patients/2/{name}", headers=DOC).status_code == 404, name
    # GET /reminders is now stored and tested in test_reminders.py


def test_the_removed_instruction_routes_answer_404(client, db):
    """For the linked doctor too. An old instruction document stays stored, and nothing returns or adds one."""
    old = ("conversations", "doc1_p1", "instructions", "i1")
    db.put(*old, {"doctorUid": "doc1", "text": "Drink more water", "createdAt": T1})
    assert client.get("/api/v1/patients/1/chat", headers=DOC).status_code == 200   # the doctor is linked
    assert client.get("/api/v1/patients/1/instructions", headers=DOC).status_code == 404
    assert client.post("/api/v1/patients/1/instructions", json={"text": "Rest today"}, headers=DOC).status_code == 404
    assert [path for path in db._store if "instructions" in path] == [old]
    assert "ins" not in client.get("/api/v1/dashboard", headers=DOC).json()


def test_cors_allows_the_dashboard_origin_only(client):
    ask = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"}
    ok = client.options("/api/v1/patients", headers={"Origin": "http://127.0.0.1:5500", **ask})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "http://127.0.0.1:5500"
    assert ok.headers["access-control-allow-credentials"] == "true"
    bad = client.options("/api/v1/patients", headers={"Origin": "http://evil.example", **ask})
    assert "access-control-allow-origin" not in bad.headers
