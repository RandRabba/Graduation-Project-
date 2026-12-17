"""The doctor's real-time inbox (GET /chat/inbox/stream), the patients' devices (PUT /me/devices, POST
/me/devices/remove) and the Android push sent when the doctor writes (app/services/push.py). Firestore's listener and
Firebase Cloud Messaging are replaced by fakes: nothing leaves the test."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from firebase_admin import messaging

from app.api.v1 import chat as chat_api
from app.repositories.chat_repository import ChatRepository
from app.repositories.device_repository import COLLECTION, DeviceRepository, device_key
from app.services import push
from tests.conftest import T1, T2, auth

DOC, PAT, PAT2 = auth("doctor-token"), auth("patient-token"), auth("patient2-token")
TOKEN_A = "fcmTokenA_" + "a" * 40
TOKEN_B = "fcmTokenB_" + "b" * 40


class FakeWatch:
    unsubscribed = False

    def unsubscribe(self):
        self.unsubscribed = True


def events(response):
    out = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if lines.get("event") == "message":
            out.append(json.loads(lines["data"]))
    return out


def message(mid, uid, who="patient", text="hello", at=T1):
    return {"id": mid, "patientUid": uid, "senderRole": who, "senderUid": uid, "text": text, "createdAt": at}


@pytest.fixture
def inbox(monkeypatch):
    """The inbox listener: `emit` lists what it delivers at once; `opened` every listener with its arguments."""
    opened, emit = [], []

    def watch(self, doctor_uid, on_message, since=None):
        w = FakeWatch()
        w.args = (doctor_uid, since)
        opened.append(w)
        for m in emit:
            on_message(m)
        return w

    monkeypatch.setattr(ChatRepository, "check_inbox", lambda self, doctor_uid: None)
    monkeypatch.setattr(ChatRepository, "watch_doctor_inbox", watch)
    monkeypatch.setattr(chat_api, "STREAM_HEARTBEAT", 0.05)
    monkeypatch.setattr(chat_api, "STREAM_MAX_SECONDS", 0.3)
    return opened, emit


# ---- the inbox stream ------------------------------------------------------------------------------------------

def test_new_messages_of_linked_patients_come_with_the_patient_number(client, inbox):
    opened, emit = inbox
    emit += [
        message("m1", "p1", text="my reading is 260"),
        message("m1", "p1", text="my reading is 260"),          # the same message twice: sent once
        message("m2", "p2", text="not this doctor's patient"),  # p2 is not linked to doc1: never sent
        message("m3", "p1", who="doctor", text="please recheck", at=T2),
        {"id": "m4", "patientUid": "p1", "senderRole": "robot", "text": "x", "createdAt": T1},  # broken: skipped
    ]
    r = client.get("/api/v1/chat/inbox/stream?since=1790000000", headers=DOC)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert events(r) == [
        {"pid": 1, "id": "m1", "who": "patient", "text": "my reading is 260", "at": int(T1.timestamp())},
        {"pid": 1, "id": "m3", "who": "doctor", "text": "please recheck", "at": int(T2.timestamp())},
    ]
    assert len(opened) == 1 and opened[0].args == ("doc1", 1790000000.0), "this doctor's inbox, from `since`"
    assert opened[0].unsubscribed, "the Firestore listener is always closed"


def test_only_a_signed_in_doctor_gets_an_inbox(client, inbox):
    opened, _ = inbox
    assert client.get("/api/v1/chat/inbox/stream", headers=PAT).status_code == 403
    assert client.get("/api/v1/chat/inbox/stream").status_code == 401
    assert client.get("/api/v1/chat/inbox/stream?since=-5", headers=DOC).status_code == 422
    assert opened == []


def test_a_patient_unlinked_while_the_stream_is_open_is_not_sent_any_more(client, inbox, db, monkeypatch):
    _, emit = inbox
    emit += [message("m1", "p1", text="first"), message("m2", "p1", text="after the unlink")]
    real, calls = chat_api.DoctorRepository.link_seq, {"n": 0}

    def unlinked_after_first(self, doctor_uid, patient_uid):
        calls["n"] += 1
        return real(self, doctor_uid, patient_uid) if calls["n"] == 1 else None

    monkeypatch.setattr(chat_api.DoctorRepository, "link_seq", unlinked_after_first)
    assert [e["text"] for e in events(client.get("/api/v1/chat/inbox/stream", headers=DOC))] == ["first"]


def test_another_doctor_gets_none_of_these_messages(client, inbox):
    _, emit = inbox
    emit.append(message("m1", "p1"))
    r = client.get("/api/v1/chat/inbox/stream", headers=auth("doctor2-token"))
    assert r.status_code == 200 and events(r) == []


def test_a_database_that_cannot_run_the_inbox_says_so(client, inbox, monkeypatch):
    opened, _ = inbox

    def cannot(self, doctor_uid):
        raise RuntimeError("needs an index")

    monkeypatch.setattr(ChatRepository, "check_inbox", cannot)
    r = client.get("/api/v1/chat/inbox/stream", headers=DOC)
    assert r.status_code == 501 and r.json() == {"detail": "Inbox unavailable"}
    assert opened == []


def test_the_inbox_listener_gives_missed_messages_first_then_new_ones(db):
    """ChatRepository.watch_doctor_inbox with a fake Firestore listener: the first answer (the current state) only
    gives what was stored at or after `since`, oldest first; then every message added; never a message of a
    conversation of another doctor."""
    repo, got, holder = ChatRepository(db), [], {}

    class Query:
        def on_snapshot(self, callback):
            holder["cb"] = callback
            return FakeWatch()

    repo._inbox_query = lambda doctor_uid: Query()

    def snap(cid, mid, at, text="x"):
        conv = SimpleNamespace(id=cid)
        ref = SimpleNamespace(parent=SimpleNamespace(parent=conv))
        return SimpleNamespace(id=mid, reference=ref, to_dict=lambda: {"senderRole": "patient", "text": text, "createdAt": at})

    old = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    repo.watch_doctor_inbox("doc1", got.append, since=old.timestamp())
    holder["cb"]([snap("doc1_p1", "a", old - timedelta(minutes=5)), snap("doc1_p2", "c", old + timedelta(minutes=2)),
                  snap("doc1_p1", "b", old + timedelta(minutes=1))], [], None)
    assert [(m["id"], m["patientUid"]) for m in got] == [("b", "p1"), ("c", "p2")]
    added = SimpleNamespace(type=SimpleNamespace(name="ADDED"), document=snap("doc1_p1", "d", old + timedelta(hours=1)))
    modified = SimpleNamespace(type=SimpleNamespace(name="MODIFIED"), document=snap("doc1_p1", "e", old))
    foreign = SimpleNamespace(type=SimpleNamespace(name="ADDED"), document=snap("doc2_p1", "f", old))
    holder["cb"]([], [added, modified, foreign], None)
    assert [m["id"] for m in got] == ["b", "c", "d"]

    got.clear()
    repo.watch_doctor_inbox("doc1", got.append)   # no `since`: nothing from the first answer
    holder["cb"]([snap("doc1_p1", "a", old)], [], None)
    assert got == []


# ---- devices ---------------------------------------------------------------------------------------------------

def devices(db):
    return {k[-1]: v for k, v in db._store.items() if k[0] == COLLECTION}


def test_a_patient_registers_their_own_device(client, db):
    r = client.put("/api/v1/me/devices", json={"token": TOKEN_A, "lang": "ar"}, headers=PAT)
    assert r.status_code == 204
    stored = devices(db)[device_key(TOKEN_A)]
    assert (stored["uid"], stored["token"], stored["lang"], stored["platform"]) == ("p1", TOKEN_A, "ar", "android")
    # again (a new start of the app): still one device
    client.put("/api/v1/me/devices", json={"token": TOKEN_A, "lang": "en"}, headers=PAT)
    assert len(devices(db)) == 1 and devices(db)[device_key(TOKEN_A)]["lang"] == "en"


def test_only_patients_register_devices_and_only_valid_tokens(client, db):
    assert client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=DOC).status_code == 403
    assert client.put("/api/v1/me/devices", json={"token": TOKEN_A}).status_code == 401
    for bad in [{"token": "short"}, {"token": "x" * 30 + " spaces "}, {"token": TOKEN_A, "lang": "fr"},
                {"token": TOKEN_A, "platform": "ios"}, {}]:
        assert client.put("/api/v1/me/devices", json=bad, headers=PAT).status_code == 422
    assert devices(db) == {}


def test_a_device_belongs_to_the_last_patient_who_signed_in_on_it(client, db):
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT2)
    assert devices(db)[device_key(TOKEN_A)]["uid"] == "p2"
    assert DeviceRepository(db).devices_of("p1") == []


def test_sign_out_removes_only_the_callers_own_device(client, db):
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)
    assert client.post("/api/v1/me/devices/remove", json={"token": TOKEN_A}, headers=PAT2).status_code == 204
    assert device_key(TOKEN_A) in devices(db), "another patient cannot remove it"
    assert client.post("/api/v1/me/devices/remove", json={"token": TOKEN_A}, headers=PAT).status_code == 204
    assert devices(db) == {}


# ---- the push when the doctor writes ---------------------------------------------------------------------------

@pytest.fixture
def fcm(monkeypatch):
    """Firebase Cloud Messaging, faked: `sent` lists every batch; `answers` decides each device's result."""
    sent, answers = [], {}

    def send_each(messages):
        sent.append(messages)
        out = []
        for m in messages:
            exc = answers.get(m.token)
            out.append(SimpleNamespace(success=exc is None, exception=exc))
        return SimpleNamespace(responses=out)

    monkeypatch.setattr(push, "send_each", send_each)
    monkeypatch.setattr(push, "enabled", lambda: True)
    return sent, answers


def chat_messages(db):
    return {k[-1]: v for k, v in db._store.items() if k[:3] == ("conversations", "doc1_p1", "messages")}


def test_the_patients_devices_get_a_private_notification_once_the_message_is_stored(client, db, fcm):
    sent, _ = fcm
    client.put("/api/v1/me/devices", json={"token": TOKEN_A, "lang": "en"}, headers=PAT)
    client.put("/api/v1/me/devices", json={"token": TOKEN_B, "lang": "ar"}, headers=PAT)
    client.put("/api/v1/me/devices", json={"token": "fcmTokenOther_" + "c" * 40}, headers=PAT2)
    r = client.post("/api/v1/patients/1/chat", json={"text": "Your HbA1c is 9.1%, take 4 more units", "id": "M" * 20}, headers=DOC)
    assert r.status_code == 201
    assert "M" * 20 in chat_messages(db), "stored first"
    assert len(sent) == 1
    by_token = {m.token: m for m in sent[0]}
    assert set(by_token) == {TOKEN_A, TOKEN_B}, "only this patient's devices"
    en, ar = by_token[TOKEN_A], by_token[TOKEN_B]
    assert (en.notification.title, en.notification.body) == ("New message from your doctor", "You have received a new message.")
    assert ar.notification.title == "رسالة جديدة من طبيبك"
    for m in sent[0]:
        assert m.data == {"type": "doctor_message", "messageId": "M" * 20}
        assert m.android.priority == "high" and m.android.notification.channel_id == "doctor_messages"
        assert m.android.notification.tag == "doctor-chat" and m.android.notification.visibility == "private"
        assert m.android.notification.click_action is None, "a tap must open the app's launcher activity"
        everything = json.dumps([m.notification.title, m.notification.body, m.data], ensure_ascii=False)
        assert "HbA1c" not in everything and "units" not in everything, "nothing of the message on the lock screen"


def test_sending_the_same_message_again_does_not_notify_twice(client, fcm):
    sent, _ = fcm
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)
    for _ in range(2):
        assert client.post("/api/v1/patients/1/chat", json={"text": "Hello", "id": "R" * 20}, headers=DOC).status_code == 201
    assert len(sent) == 1


def test_no_device_no_push_and_the_message_is_stored(client, db, fcm):
    sent, _ = fcm
    assert client.post("/api/v1/patients/1/chat", json={"text": "Hello"}, headers=DOC).status_code == 201
    assert sent == [] and len(chat_messages(db)) == 1


def test_a_failed_push_never_undoes_the_message(client, db, fcm, monkeypatch):
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)

    def down(messages):
        raise ConnectionError("network down")

    monkeypatch.setattr(push, "send_each", down)
    r = client.post("/api/v1/patients/1/chat", json={"text": "Hello", "id": "F" * 20}, headers=DOC)
    assert r.status_code == 201 and "F" * 20 in chat_messages(db)
    assert device_key(TOKEN_A) in devices(db), "a network failure keeps the device"


def test_a_device_firebase_no_longer_knows_is_forgotten_others_are_kept(client, db, fcm):
    sent, answers = fcm
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)
    client.put("/api/v1/me/devices", json={"token": TOKEN_B}, headers=PAT)
    answers[TOKEN_A] = messaging.UnregisteredError("Requested entity was not found.")
    answers[TOKEN_B] = messaging.QuotaExceededError("try later")
    assert client.post("/api/v1/patients/1/chat", json={"text": "Hello"}, headers=DOC).status_code == 201
    assert set(devices(db)) == {device_key(TOKEN_B)}


def test_the_result_counts_and_an_invalid_token_is_dropped(db, fcm):
    _, answers = fcm
    repo = DeviceRepository(db)
    repo.register("p1", TOKEN_A, "en", "android")
    repo.register("p1", TOKEN_B, "en", "android")
    answers[TOKEN_A] = messaging.exceptions.InvalidArgumentError("The registration token is not a valid FCM registration token")
    assert push.notify_doctor_message(db, "p1", "m1") == {"devices": 2, "sent": 1, "failed": 1, "removed": 1}
    assert push.notify_doctor_message(db, "p9", "m1")["devices"] == 0


def test_push_is_off_against_the_emulator_and_when_switched_off(monkeypatch):
    monkeypatch.setattr(push.settings, "PUSH_NOTIFICATIONS", True)
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8085")
    assert push.enabled() is False
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST")
    assert push.enabled() is True
    monkeypatch.setattr(push.settings, "PUSH_NOTIFICATIONS", False)
    assert push.enabled() is False


def test_a_patient_message_never_triggers_a_push(client, fcm):
    """The patient's messages are written by the Patient App straight into Firestore; the backend's only push is in
    the doctor's send route."""
    sent, _ = fcm
    client.put("/api/v1/me/devices", json={"token": TOKEN_A}, headers=PAT)
    client.get("/api/v1/patients/1/chat", headers=DOC)
    assert sent == []
