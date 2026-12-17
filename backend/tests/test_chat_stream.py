"""GET /patients/{id}/chat/stream: new messages of one conversation, pushed as server-sent events, with the same
doctor / linked-patient checks as the other chat routes. Firestore's real-time listener is replaced by a fake."""

import json

import pytest

from app.api.v1 import chat as chat_api
from app.repositories.chat_repository import ChatRepository
from tests.conftest import T1, auth


class FakeWatch:
    def __init__(self):
        self.unsubscribed = False

    def unsubscribe(self):
        self.unsubscribed = True


@pytest.fixture
def watches(monkeypatch):
    """Every listener opened; `emit` lists the messages each new listener delivers at once."""
    opened, emit = [], []

    def watch_messages(self, doctor_uid, patient_uid, on_message):
        w = FakeWatch()
        w.args = (doctor_uid, patient_uid)
        opened.append(w)
        for m in emit:
            on_message(m)
        return w

    monkeypatch.setattr(ChatRepository, "watch_messages", watch_messages)
    monkeypatch.setattr(chat_api, "STREAM_HEARTBEAT", 0.05)
    monkeypatch.setattr(chat_api, "STREAM_MAX_SECONDS", 0.3)
    return opened, emit


def events(response):
    out = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if lines.get("event") == "message":
            out.append(json.loads(lines["data"]))
        elif lines.get("event") == "end":
            out.append("END")
    return out


def test_a_new_message_is_pushed_once_with_its_id(client, watches):
    opened, emit = watches
    emit.append({"id": "m9", "senderRole": "patient", "senderUid": "p1", "text": "my reading is 260", "createdAt": T1})
    emit.append({"id": "bad", "senderRole": "robot", "text": "x", "createdAt": T1})   # not a valid message: skipped
    r = client.get("/api/v1/patients/1/chat/stream", headers=auth("doctor-token"))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-store"
    assert events(r) == [{"id": "m9", "who": "patient", "text": "my reading is 260", "at": int(T1.timestamp())}]
    assert len(opened) == 1 and opened[0].args == ("doc1", "p1"), "only this doctor's conversation with this patient"
    assert opened[0].unsubscribed, "the Firestore listener is always closed"


def test_only_the_doctor_of_a_linked_patient_gets_the_stream(client, watches):
    opened, _ = watches
    assert client.get("/api/v1/patients/1/chat/stream", headers=auth("doctor2-token")).status_code == 404
    assert client.get("/api/v1/patients/9/chat/stream", headers=auth("doctor-token")).status_code == 404
    assert client.get("/api/v1/patients/1/chat/stream", headers=auth("patient-token")).status_code == 403
    assert client.get("/api/v1/patients/1/chat/stream").status_code == 401
    assert opened == [], "no listener is opened for a refused request"


def test_an_unlinked_patient_ends_the_stream(client, watches, db):
    opened, _ = watches
    db.collection("doctors").document("doc1").collection("patients").document("p1").delete()
    # the link is checked when the stream opens (404 now) ...
    assert client.get("/api/v1/patients/1/chat/stream", headers=auth("doctor-token")).status_code == 404


def test_an_unlink_during_the_stream_ends_it_at_the_next_heartbeat(client, watches, db, monkeypatch):
    opened, _ = watches
    calls = {"n": 0}
    real = chat_api.DoctorRepository.patient_uid_for

    def unlinked_after_open(self, doctor_uid, seq):
        calls["n"] += 1
        return None if calls["n"] > 1 else real(self, doctor_uid, seq)   # linked when opened, gone afterwards

    monkeypatch.setattr(chat_api.DoctorRepository, "patient_uid_for", unlinked_after_open)
    r = client.get("/api/v1/patients/1/chat/stream", headers=auth("doctor-token"))
    assert events(r) == ["END"]
    assert opened[0].unsubscribed
