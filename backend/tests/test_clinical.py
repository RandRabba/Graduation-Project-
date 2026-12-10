"""Consultations (the doctor's private record) and the prescriptions the Patient App shows (app/api/v1/clinical.py)."""

from datetime import datetime

import pytest

from tests.conftest import T0, T1, auth

DOC = auth("doctor-token")
CONSULTATIONS = ("doctors", "doc1", "patients", "p1", "consultations")
PRESCRIPTIONS = ("conversations", "doc1_p1", "prescriptions")
AT = int(T0.timestamp())


def consultation(**changes):
    """What the dashboard's consultation form saves (js/pages/consultation.js), with a start and a change."""
    record = {
        "at": AT, "by": "Typed In The Form", "status": "final", "kind": "initial", "mode": "in_person",
        "complaint": "Thirst and tiredness", "history": "Two years of type 2",
        "exam": {"weight": 82, "height": 171, "sys": 128, "dia": 82, "hr": 74, "notes": ""},
        "dx": {"type": "type2", "since": 2, "conditions": ["hypertension"], "notes": ""},
        "labs": [{"test": "hba1c", "v": 8.1, "at": AT}],
        "protocol": "standard", "targets": None,
        "meds": [
            {"act": "start", "rx": "rx-a-0", "drug": "Metformin", "route": "oral", "dose": 500, "unit": "mg",
             "freq": "twice_daily", "timing": ["with_breakfast", "with_dinner"], "days": None, "notes": "", "reason": "First line"},
            {"act": "stop", "rx": "rx-old", "drug": "Gliclazide", "reason": "Low readings"},
        ],
        "plan": "Review in two weeks", "followUp": {"at": AT + 14 * 86400, "notes": ""}, "notes": "",
    }
    record.update(changes)
    return record


def prescription(**changes):
    """What syncPayload() in js/core/medications.js builds, extra keys included."""
    payload = {
        "patient_id": 1, "prescription_id": "rx-a-0", "version_id": "rx-a-0@c1", "consultation_id": "c1",
        "drug_name": "Metformin", "dose": 500, "unit": "mg", "route": "oral", "frequency": "twice_daily",
        "times": ["08:00", "19:00"], "start_date": "2026-11-27", "end_date": None, "status": "active",
        "reminders": [{"time": "08:00", "slot": "with_breakfast", "title": "Metformin 500 mg"}],
    }
    payload.update(changes)
    return payload


def stored(db, path):
    return {p[-1]: d for p, d in db._store.items() if p[: len(path)] == path and len(p) == len(path) + 1}


# ---- consultations ----------------------------------------------------------------------------

def test_saving_a_consultation_stores_it_for_the_doctor_only_and_returns_it_with_an_id(client, db):
    r = client.post("/api/v1/patients/1/consultations", json=consultation(), headers=DOC)
    assert r.status_code == 201
    body = r.json()
    assert body["id"] and body["complaint"] == "Thirst and tiredness" and body["at"] == AT
    rows = stored(db, CONSULTATIONS)
    assert list(rows) == [body["id"]]
    assert rows[body["id"]]["plan"] == "Review in two weeks" and isinstance(rows[body["id"]]["createdAt"], datetime)
    assert not [p for p in db._store if p[0] == "conversations"]  # nothing the patient could read


def test_the_record_is_kept_exactly_as_sent_except_the_author(client, db):
    sent = consultation()
    got = client.post("/api/v1/patients/1/consultations", json=sent, headers=DOC).json()
    del got["id"]
    assert got == {**sent, "by": "Dr. Roa"}  # nulls, nested objects, and the medication actions with only their own keys
    assert got["meds"][1] == {"act": "stop", "rx": "rx-old", "drug": "Gliclazide", "reason": "Low readings"}


def test_the_author_is_the_signed_in_doctor_whatever_the_form_says(client, db):
    got = client.post("/api/v1/patients/1/consultations", json=consultation(by="Someone Else"), headers=DOC).json()
    assert got["by"] == "Dr. Roa"
    assert stored(db, CONSULTATIONS)[got["id"]]["by"] == "Dr. Roa"


def test_the_author_is_set_when_the_form_sends_none(client, db):
    sent = consultation()
    del sent["by"]
    got = client.post("/api/v1/patients/1/consultations", json=sent, headers=DOC).json()
    assert got["by"] == "Dr. Roa"
    assert stored(db, CONSULTATIONS)[got["id"]]["by"] == "Dr. Roa"


def test_the_author_is_the_email_when_the_doctor_has_no_name(client, db):
    db.put("users", "doc1", {"role": "doctor", "email": "roa@example.com"})
    got = client.post("/api/v1/patients/1/consultations", json=consultation(), headers=DOC).json()
    assert got["by"] == "roa@example.com"
    assert stored(db, CONSULTATIONS)[got["id"]]["by"] == "roa@example.com"


def test_a_second_doctor_is_stored_as_themselves(client, db):
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})
    got = client.post("/api/v1/patients/1/consultations", json=consultation(by="Dr. Roa"), headers=auth("doctor2-token")).json()
    assert got["by"] == "Dr. Second"
    rows = stored(db, ("doctors", "doc2", "patients", "p1", "consultations"))
    assert rows[got["id"]]["by"] == "Dr. Second"
    assert not stored(db, CONSULTATIONS)  # nothing written for the first doctor


def test_a_stored_consultation_is_returned_with_its_author_unchanged(client, db):
    db.put(*CONSULTATIONS, "old", {**consultation(by="Written Before The Rule"), "createdAt": T0})
    got = client.get("/api/v1/patients/1/consultations", headers=DOC).json()
    assert [c["by"] for c in got] == ["Written Before The Rule"]


def test_a_field_the_form_gets_later_is_not_lost(client):
    got = client.post("/api/v1/patients/1/consultations", json=consultation(newField={"a": 1}), headers=DOC).json()
    assert got["newField"] == {"a": 1}
    assert client.get("/api/v1/patients/1/consultations", headers=DOC).json()[0]["newField"] == {"a": 1}


def test_the_server_decides_the_id_and_the_time_it_was_saved(client, db):
    r = client.post("/api/v1/patients/1/consultations", json=consultation(id="mine", createdAt="x", doctorUid="evil"), headers=DOC)
    body = r.json()
    assert body["id"] != "mine" and "createdAt" not in body and "doctorUid" not in body
    assert "id" not in stored(db, CONSULTATIONS)[body["id"]] and "doctorUid" not in stored(db, CONSULTATIONS)[body["id"]]


def test_consultations_come_oldest_first_without_server_fields(client, db):
    for n, at in enumerate([AT + 200, AT, AT + 100]):
        client.post("/api/v1/patients/1/consultations", json=consultation(at=at, complaint=f"visit {n}"), headers=DOC)
    rows = client.get("/api/v1/patients/1/consultations", headers=DOC).json()
    assert [r["at"] for r in rows] == [AT, AT + 100, AT + 200]
    assert all("createdAt" not in r and r["id"] for r in rows)
    assert [r["at"] for r in client.get("/api/v1/patients/1/consultations?limit=2", headers=DOC).json()] == [AT + 100, AT + 200]


def test_a_stored_record_without_a_time_is_skipped(client, db):
    db.put(*CONSULTATIONS, "broken", {"complaint": "no time"})
    db.put(*CONSULTATIONS, "ok", {"at": AT, "kind": "initial"})
    assert [r["id"] for r in client.get("/api/v1/patients/1/consultations", headers=DOC).json()] == ["ok"]


def test_no_consultations_is_an_empty_list(client):
    assert client.get("/api/v1/patients/1/consultations", headers=DOC).json() == []


@pytest.mark.parametrize("changes", [
    {"at": "yesterday"}, {"at": -5}, {"kind": ""}, {"mode": None}, {"status": "draft"},
    {"complaint": "x" * 5001}, {"plan": "y" * 5001},
    {"meds": [{"act": "restart", "rx": "rx-a"}]},
    {"meds": [{"act": "start", "rx": "a/b", "drug": "X"}]},
    {"meds": [{"act": "start", "rx": ".."}]},
    {"meds": [{"act": "start", "rx": "rx-a", "dose": 0}]},
    {"meds": [{"act": "start", "rx": "rx-a", "days": 0}]},
    {"meds": [{"act": "continue", "rx": f"rx-{i}"} for i in range(31)]},
    {"exam": {"grid": [[1, 2], [3]]}},          # a list inside a list cannot be stored
    {"dx": {"notes": "z" * 210_000}},           # far too long as a whole
    {"labs": [{"test": "hba1c", "v": 1}] * 101},
])
def test_a_bad_consultation_is_refused_and_nothing_is_stored(client, db, changes):
    assert client.post("/api/v1/patients/1/consultations", json=consultation(**changes), headers=DOC).status_code == 422
    assert not stored(db, CONSULTATIONS)


def test_consultations_are_never_shared_between_doctors(client, db):
    client.post("/api/v1/patients/1/consultations", json=consultation(), headers=DOC)
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})
    assert client.get("/api/v1/patients/1/consultations", headers=auth("doctor2-token")).json() == []


def test_a_doctor_only_documents_their_own_patients(client, db):
    other = auth("doctor2-token")
    for number in (1, 99):
        assert client.get(f"/api/v1/patients/{number}/consultations", headers=other).status_code == 404
        assert client.post(f"/api/v1/patients/{number}/consultations", json=consultation(), headers=other).status_code == 404
    assert not [p for p in db._store if "consultations" in p]


def test_clinical_routes_need_a_doctor(client):
    for token in (None, "patient-token", "caregiver-token"):
        headers = auth(token) if token else {}
        expected = 401 if token is None else 403
        assert client.get("/api/v1/patients/1/consultations", headers=headers).status_code == expected
        assert client.post("/api/v1/patients/1/consultations", json=consultation(), headers=headers).status_code == expected
        assert client.post("/api/v1/patients/1/prescriptions/sync", json=[prescription()], headers=headers).status_code == expected


# ---- prescriptions for the Patient App -------------------------------------------------------

def test_syncing_stores_every_version_where_the_patient_can_read_it(client, db):
    older = prescription(version_id="rx-b-0@c0", prescription_id="rx-b-0", consultation_id="c0", drug_name="Gliclazide",
                         dose=30, status="stopped", end_date="2026-11-20")
    r = client.post("/api/v1/patients/1/prescriptions/sync", json=[prescription(), older], headers=DOC)
    assert r.status_code == 200 and r.json() == {"synced": 2}
    rows = stored(db, PRESCRIPTIONS)
    assert set(rows) == {"rx-a-0@c1", "rx-b-0@c0"}
    row = rows["rx-a-0@c1"]
    assert {k: v for k, v in row.items() if k != "updatedAt"} == {
        "doctorUid": "doc1", "prescriptionId": "rx-a-0", "versionId": "rx-a-0@c1", "consultationId": "c1",
        "drugName": "Metformin", "dose": 500.0, "unit": "mg", "route": "oral", "frequency": "twice_daily",
        "times": ["08:00", "19:00"], "startDate": "2026-11-27", "endDate": None, "status": "active",
    }
    assert isinstance(row["updatedAt"], datetime)
    assert rows["rx-b-0@c0"]["endDate"] == "2026-11-20" and rows["rx-b-0@c0"]["status"] == "stopped"


def test_a_version_remembers_the_moment_of_the_consultation_that_started_it(client, db):
    cid = client.post("/api/v1/patients/1/consultations", json=consultation(), headers=DOC).json()["id"]
    r = client.post(
        "/api/v1/patients/1/prescriptions/sync",
        json=[prescription(version_id=f"rx-a-0@{cid}", consultation_id=cid), prescription(version_id="rx-x@gone", consultation_id="gone")],
        headers=DOC,
    )
    assert r.json() == {"synced": 2}
    rows = stored(db, PRESCRIPTIONS)
    assert rows[f"rx-a-0@{cid}"]["startAt"].timestamp() == AT
    assert "startAt" not in rows["rx-x@gone"]  # its consultation is not known: only the day is


def test_one_version_alone_is_accepted_too(client, db):
    assert client.post("/api/v1/patients/1/prescriptions/sync", json=prescription(), headers=DOC).json() == {"synced": 1}
    assert list(stored(db, PRESCRIPTIONS)) == ["rx-a-0@c1"]


def test_sending_a_version_again_replaces_it(client, db):
    client.post("/api/v1/patients/1/prescriptions/sync", json=[prescription()], headers=DOC)
    client.post("/api/v1/patients/1/prescriptions/sync", json=[prescription(status="replaced", end_date="2026-12-01")], headers=DOC)
    rows = stored(db, PRESCRIPTIONS)
    assert len(rows) == 1 and rows["rx-a-0@c1"]["status"] == "replaced" and rows["rx-a-0@c1"]["endDate"] == "2026-12-01"


def test_an_empty_sync_changes_nothing(client, db):
    assert client.post("/api/v1/patients/1/prescriptions/sync", json=[], headers=DOC).json() == {"synced": 0}
    assert not stored(db, PRESCRIPTIONS)


def test_syncing_makes_the_conversation_the_patient_app_looks_for(client, db):
    assert ("conversations", "doc1_p1") not in db._store
    client.post("/api/v1/patients/1/prescriptions/sync", json=[prescription()], headers=DOC)
    assert db._store[("conversations", "doc1_p1")]["patientUid"] == "p1"


@pytest.mark.parametrize("changes", [
    {"times": ["7:30"]}, {"times": ["24:00"]}, {"times": ["08:00"] * 11},
    {"status": "paused"}, {"dose": 0}, {"dose": -1}, {"dose": "a lot"},
    {"start_date": "27/11/2026"}, {"start_date": "2026-13-01"}, {"end_date": "soon"},
    {"drug_name": ""}, {"unit": ""}, {"route": ""}, {"frequency": ""}, {"drug_name": "x" * 201},
    {"version_id": "a/b"}, {"version_id": ".."}, {"version_id": "__x__"}, {"version_id": ""}, {"version_id": "a" * 151},
    {"prescription_id": "with space"}, {"consultation_id": "a/b"},
])
def test_a_bad_prescription_is_refused_and_none_of_the_batch_is_stored(client, db, changes):
    good = prescription(version_id="rx-g@c1", prescription_id="rx-g")
    assert client.post("/api/v1/patients/1/prescriptions/sync", json=[good, prescription(**changes)], headers=DOC).status_code == 422
    assert not stored(db, PRESCRIPTIONS)


def test_too_many_prescriptions_at_once_are_refused(client, db):
    many = [prescription(version_id=f"rx-{i}@c1", prescription_id=f"rx-{i}") for i in range(201)]
    assert client.post("/api/v1/patients/1/prescriptions/sync", json=many, headers=DOC).status_code == 422
    assert not stored(db, PRESCRIPTIONS)


def test_a_doctor_only_syncs_their_own_patients(client, db):
    other = auth("doctor2-token")
    for number in (1, 99):
        assert client.post(f"/api/v1/patients/{number}/prescriptions/sync", json=[prescription()], headers=other).status_code == 404
    assert not [p for p in db._store if "prescriptions" in p]
