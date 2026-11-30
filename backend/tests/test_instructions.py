"""The doctor's medical instructions to a patient (app/api/v1/chat.py)."""

from datetime import datetime, timezone

import pytest

from tests.conftest import T0, T1, T2, auth

DOC = auth("doctor-token")
CONV = ("conversations", "doc1_p1")


def instruction(db, iid, text, at, doctor="doc1"):
    db.put(*CONV, "instructions", iid, {"doctorUid": doctor, "text": text, "createdAt": at})


@pytest.fixture
def stored(db):
    instruction(db, "i2", "Check your glucose before every meal this week", T1)
    instruction(db, "i1", "Drink more water", T0)
    instruction(db, "i3", "Bring your glucose log to the next visit", T2)
    return db


def test_instructions_come_newest_first_in_the_dashboard_shape(client, stored):
    r = client.get("/api/v1/patients/1/instructions", headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        ["Bring your glucose log to the next visit", int(T2.timestamp())],
        ["Check your glucose before every meal this week", int(T1.timestamp())],
        ["Drink more water", int(T0.timestamp())],
    ]


def test_limit_keeps_the_newest(client, stored):
    r = client.get("/api/v1/patients/1/instructions?limit=2", headers=DOC)
    assert [i[0] for i in r.json()] == ["Bring your glucose log to the next visit", "Check your glucose before every meal this week"]
    assert client.get("/api/v1/patients/1/instructions?limit=0", headers=DOC).status_code == 422


def test_broken_instructions_are_skipped(client, stored):
    stored.put(*CONV, "instructions", "b1", {"doctorUid": "doc1", "text": "  ", "createdAt": T0})
    stored.put(*CONV, "instructions", "b2", {"doctorUid": "doc1", "text": 7, "createdAt": T0})
    stored.put(*CONV, "instructions", "b3", {"doctorUid": "doc1", "text": "no time"})
    assert len(client.get("/api/v1/patients/1/instructions", headers=DOC).json()) == 3


def test_a_patient_without_instructions_has_an_empty_list(client, db):
    assert client.get("/api/v1/patients/1/instructions", headers=DOC).json() == []


def test_adding_stores_the_instruction_and_returns_it(client, stored):
    r = client.post("/api/v1/patients/1/instructions", json={"text": "  Take your insulin 15 minutes before eating  "}, headers=DOC)
    assert r.status_code == 201
    text, at = r.json()
    assert text == "Take your insulin 15 minutes before eating"
    assert abs(at - datetime.now(timezone.utc).timestamp()) < 60

    rows = [d for path, d in stored._store.items() if path[:3] == (*CONV, "instructions") and d["text"] == text]
    assert len(rows) == 1 and rows[0]["doctorUid"] == "doc1" and isinstance(rows[0]["createdAt"], datetime)
    assert client.get("/api/v1/patients/1/instructions", headers=DOC).json()[0] == [text, at]


def test_adding_makes_the_conversation_the_patient_app_looks_for(client, db):
    assert CONV not in db._store
    client.post("/api/v1/patients/1/instructions", json={"text": "Rest today"}, headers=DOC)
    assert db._store[CONV]["patientUid"] == "p1" and db._store[CONV]["doctorName"] == "Dr. Roa"


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "  \n"}, {"text": "x" * 2001}, {}, {"text": 5}])
def test_a_bad_instruction_is_refused(client, db, body):
    assert client.post("/api/v1/patients/1/instructions", json=body, headers=DOC).status_code == 422
    assert not [p for p in db._store if p[:3] == (*CONV, "instructions")]


def test_a_doctor_only_instructs_their_own_patients(client, db):
    other = auth("doctor2-token")
    for number in (1, 99):
        assert client.get(f"/api/v1/patients/{number}/instructions", headers=other).status_code == 404
        assert client.post(f"/api/v1/patients/{number}/instructions", json={"text": "hi"}, headers=other).status_code == 404
    assert not [p for p in db._store if p[0] == "conversations"]


def test_two_doctors_never_share_instructions(client, db):
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})
    instruction(db, "i1", "for doctor 1's conversation only", T0)
    assert client.get("/api/v1/patients/1/instructions", headers=auth("doctor2-token")).json() == []
    assert len(client.get("/api/v1/patients/1/instructions", headers=DOC).json()) == 1


def test_instructions_need_a_doctor(client):
    for token in (None, "patient-token", "caregiver-token"):
        headers = auth(token) if token else {}
        expected = 401 if token is None else 403
        assert client.get("/api/v1/patients/1/instructions", headers=headers).status_code == expected
        assert client.post("/api/v1/patients/1/instructions", json={"text": "hi"}, headers=headers).status_code == expected
