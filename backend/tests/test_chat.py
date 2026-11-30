"""The doctor's chat with a patient, and reviewing notifications (app/api/v1/chat.py)."""

from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import T0, T1, T2, auth
from tests.test_link_codes import make_code, redeem

DOC = auth("doctor-token")
CONV = ("conversations", "doc1_p1")


def msg(db, mid, who, text, at):
    db.put(*CONV, "messages", mid, {"senderRole": who, "senderUid": "x", "text": text, "createdAt": at})


@pytest.fixture
def chat_db(db):
    msg(db, "m2", "doctor", "Take 2 units less in the evening", T1)
    msg(db, "m1", "patient", "I had a low of 51 last night", T0)
    msg(db, "m3", "patient", "OK, I will", T2)
    return db


def test_the_conversation_comes_oldest_first_in_the_dashboard_shape(client, chat_db):
    r = client.get("/api/v1/patients/1/chat", headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        ["patient", "I had a low of 51 last night", int(T0.timestamp())],
        ["doctor", "Take 2 units less in the evening", int(T1.timestamp())],
        ["patient", "OK, I will", int(T2.timestamp())],
    ]


def test_limit_keeps_the_newest_messages(client, chat_db):
    r = client.get("/api/v1/patients/1/chat?limit=2", headers=DOC)
    assert [m[1] for m in r.json()] == ["Take 2 units less in the evening", "OK, I will"]
    assert client.get("/api/v1/patients/1/chat?limit=0", headers=DOC).status_code == 422
    assert client.get("/api/v1/patients/1/chat?limit=5000", headers=DOC).status_code == 422


def test_broken_messages_are_skipped(client, chat_db):
    db = chat_db
    db.put(*CONV, "messages", "b1", {"senderRole": "robot", "text": "hi", "createdAt": T0})
    db.put(*CONV, "messages", "b2", {"senderRole": "patient", "text": "   ", "createdAt": T0})
    db.put(*CONV, "messages", "b3", {"senderRole": "patient", "text": "no time"})
    db.put(*CONV, "messages", "b4", {"senderRole": "patient", "createdAt": T0})
    r = client.get("/api/v1/patients/1/chat", headers=DOC)
    assert len(r.json()) == 3


def test_reading_makes_the_conversation_the_patient_app_looks_for(client, db):
    assert CONV not in db._store
    assert client.get("/api/v1/patients/1/chat", headers=DOC).json() == []
    stored = db._store[CONV]
    assert stored["doctorUid"] == "doc1" and stored["patientUid"] == "p1"
    assert stored["doctorName"] == "Dr. Roa"
    assert stored["createdAt"] is not None


def test_the_doctors_name_is_kept_up_to_date_and_the_patients_read_time_is_kept(client, db):
    read_at = datetime(2026, 11, 28, tzinfo=timezone.utc)
    db.put(*CONV[:2], {"doctorUid": "doc1", "patientUid": "p1", "doctorName": "Old name", "patientReadAt": read_at})
    client.get("/api/v1/patients/1/chat", headers=DOC)
    stored = db._store[CONV]
    assert stored["doctorName"] == "Dr. Roa"
    assert stored["patientReadAt"] == read_at


def test_sending_stores_the_message_and_returns_it(client, chat_db):
    r = client.post("/api/v1/patients/1/chat", json={"text": "  Please send me this week's readings  "}, headers=DOC)
    assert r.status_code == 201
    who, text, at = r.json()
    assert (who, text) == ("doctor", "Please send me this week's readings")
    assert abs(at - datetime.now(timezone.utc).timestamp()) < 60

    stored = [d for path, d in chat_db._store.items() if path[:3] == (*CONV, "messages") and d["text"] == text]
    assert len(stored) == 1
    assert stored[0]["senderRole"] == "doctor" and stored[0]["senderUid"] == "doc1"
    assert isinstance(stored[0]["createdAt"], datetime)

    again = client.get("/api/v1/patients/1/chat", headers=DOC).json()
    assert again[-1] == [who, text, at]
    assert len(again) == 4


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "   \n "}, {"text": "x" * 2001}, {}, {"text": 5}, {"text": None}])
def test_a_bad_message_is_refused(client, db, body):
    r = client.post("/api/v1/patients/1/chat", json=body, headers=DOC)
    assert r.status_code == 422
    assert not [p for p in db._store if p[:3] == (*CONV, "messages")]


def test_the_longest_message_is_accepted(client):
    assert client.post("/api/v1/patients/1/chat", json={"text": "x" * 2000}, headers=DOC).status_code == 201


def test_a_doctor_only_chats_with_their_own_patients(client, db):
    other = auth("doctor2-token")
    for number in (1, 99):
        assert client.get(f"/api/v1/patients/{number}/chat", headers=other).status_code == 404
        assert client.post(f"/api/v1/patients/{number}/chat", json={"text": "hi"}, headers=other).status_code == 404
    assert client.get("/api/v1/patients/99/chat", headers=DOC).status_code == 404
    assert not [p for p in db._store if p[0] == "conversations"]


def test_two_doctors_never_share_a_conversation(client, db):
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})
    msg(db, "m1", "patient", "for doctor 1 only", T0)
    assert client.get("/api/v1/patients/1/chat", headers=auth("doctor2-token")).json() == []
    assert ("conversations", "doc2_p1") in db._store
    assert len(client.get("/api/v1/patients/1/chat", headers=DOC).json()) == 1


def test_chat_needs_a_doctor(client):
    for token in (None, "patient-token", "caregiver-token"):
        headers = auth(token) if token else {}
        expected = 401 if token is None else 403
        assert client.get("/api/v1/patients/1/chat", headers=headers).status_code == expected
        assert client.post("/api/v1/patients/1/chat", json={"text": "hi"}, headers=headers).status_code == expected


# ---- reviewing notifications ------------------------------------------------


def test_ack_is_stored_once_per_notification(client, db):
    url = "/api/v1/patients/1/notifications/msg-1-1790000000/ack"
    assert client.post(url, headers=DOC).status_code == 204
    assert client.post(url, headers=DOC).status_code == 204
    assert client.post("/api/v1/patients/1/notifications/tx-c1/ack", headers=DOC).status_code == 204
    acks = [d for path, d in db._store.items() if path[:4] == ("doctors", "doc1", "patients", "p1") and path[4:5] == ("acks",)]
    assert sorted(a["id"] for a in acks) == ["msg-1-1790000000", "tx-c1"]
    assert all(isinstance(a["at"], datetime) for a in acks)


def test_ack_needs_the_doctors_own_patient(client, db):
    url = "/api/v1/patients/1/notifications/n1/ack"
    assert client.post(url, headers=auth("doctor2-token")).status_code == 404
    assert client.post("/api/v1/patients/9/notifications/n1/ack", headers=DOC).status_code == 404
    assert client.post(url).status_code == 401
    assert client.post(url, headers=auth("patient-token")).status_code == 403
    assert not [p for p in db._store if "acks" in p]


def test_ack_refuses_an_id_that_is_too_long(client):
    assert client.post(f"/api/v1/patients/1/notifications/{'a' * 201}/ack", headers=DOC).status_code == 422


# ---- the conversation is made when the patient is linked --------------------


def test_redeeming_a_code_makes_the_conversation(client, db):
    c = make_code(client)
    assert redeem(client, c["code"]).status_code == 200  # p2 gets linked to doc1
    stored = db._store[("conversations", "doc1_p2")]
    assert stored["doctorUid"] == "doc1" and stored["patientUid"] == "p2" and stored["doctorName"] == "Dr. Roa"


def test_a_failing_conversation_does_not_undo_the_link(client, db, monkeypatch):
    from app.repositories.chat_repository import ChatRepository

    def boom(*a, **k):
        raise RuntimeError("Firestore is down")

    monkeypatch.setattr(ChatRepository, "ensure_conversation", boom)
    c = make_code(client)
    r = redeem(client, c["code"])
    assert r.status_code == 200 and r.json()["alreadyLinked"] is False
    assert ("doctors", "doc1", "patients", "p2") in db._store
    # the code stays used: the doctor's dashboard makes the conversation when it loads
    assert db._store[("linkCodes", c["code"])]["status"] == "used"
