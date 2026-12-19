"""One doctor per patient, and the patient's "Unlink Doctor" (POST /me/doctor/unlink, scripts/link_patient.py).

Fake Firestore from tests/conftest.py: p1 (patient-token) is doc1's patient number 1, p2 (patient2-token) has no
doctor, doc2 (doctor2-token) is a second doctor.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from firebase_admin import auth as firebase_auth

from app.core.throttle import redeem_limiter
from app.repositories.chat_repository import ChatRepository, is_unlinked
from scripts import link_patient
from tests.conftest import T0, auth
from tests.test_link_codes import make_code, redeem

UNLINK = "/api/v1/me/doctor/unlink"
PATIENT = auth("patient-token")
CONV = ("conversations", "doc1_p1")


def conversation(db, doctor="doc1", patient="p1", **extra):
    """The conversation of a link, with one message and one prescription in it."""
    db.put("conversations", f"{doctor}_{patient}",
           {"doctorUid": doctor, "patientUid": patient, "doctorName": "Dr. Roa", "createdAt": T0, **extra})
    db.put("conversations", f"{doctor}_{patient}", "messages", "m1",
           {"senderRole": "doctor", "senderUid": doctor, "text": "Hello", "createdAt": T0})
    db.put("conversations", f"{doctor}_{patient}", "prescriptions", "rx@c1",
           {"doctorUid": doctor, "versionId": "rx@c1", "drugName": "Metformin", "status": "active"})


def link_doc2(db, patient="p2", seq=1):
    db.put("doctors", "doc2", {"lastSeq": seq})
    db.put("doctors", "doc2", "patients", patient, {"patientUid": patient, "linkedAt": T0, "seq": seq})


# ---- POST /me/doctor/unlink ----------------------------------------------------------------------------------------


def test_unlink_removes_the_link_and_keeps_the_history(client, db):
    conversation(db)
    r = client.post(UNLINK, headers=PATIENT)
    assert r.status_code == 200 and r.json() == {"unlinked": 1}

    assert ("doctors", "doc1", "patients", "p1") not in db._store
    stored = db._store[CONV]
    assert isinstance(stored["unlinkedAt"], datetime)
    assert stored["doctorUid"] == "doc1" and stored["patientUid"] == "p1" and stored["createdAt"] == T0
    assert (*CONV, "messages", "m1") in db._store
    assert (*CONV, "prescriptions", "rx@c1") in db._store


def test_after_unlink_the_doctor_gets_404_for_that_patient(client, db):
    conversation(db)
    assert client.post(UNLINK, headers=PATIENT).status_code == 200
    doctor = auth("doctor-token")
    assert client.get("/api/v1/patients/1/readings", headers=doctor).status_code == 404
    assert client.get("/api/v1/patients/1/chat", headers=doctor).status_code == 404
    assert client.post("/api/v1/patients/1/chat", json={"text": "Hi"}, headers=doctor).status_code == 404
    assert client.get("/api/v1/patients", headers=doctor).json() == {}
    # the doctor's refused calls did not mark the conversation linked again
    assert is_unlinked(db._store[CONV])


def test_unlink_twice_changes_nothing_the_second_time(client, db):
    conversation(db)
    client.post(UNLINK, headers=PATIENT)
    first = dict(db._store[CONV])
    r = client.post(UNLINK, headers=PATIENT)
    assert r.status_code == 200 and r.json() == {"unlinked": 0}
    assert db._store[CONV] == first  # the same unlinkedAt, nothing rewritten


def test_unlink_without_a_doctor_is_200_and_changes_nothing(client, db):
    before = {k: dict(v) for k, v in db._store.items()}
    r = client.post(UNLINK, headers=auth("patient2-token"))
    assert r.status_code == 200 and r.json() == {"unlinked": 0}
    assert {k: dict(v) for k, v in db._store.items()} == before


def test_unlink_finishes_what_an_earlier_call_left_undone(client, db):
    """The link was deleted but the conversation was never marked (a call that stopped half way)."""
    conversation(db)
    db._store.pop(("doctors", "doc1", "patients", "p1"))
    r = client.post(UNLINK, headers=PATIENT)
    assert r.status_code == 200 and r.json() == {"unlinked": 0}
    assert is_unlinked(db._store[CONV])


def test_unlinked_at_none_counts_as_linked(client, db):
    conversation(db, unlinkedAt=None)
    assert client.post(UNLINK, headers=PATIENT).json() == {"unlinked": 1}
    assert isinstance(db._store[CONV]["unlinkedAt"], datetime)


def test_unlink_ends_every_link_of_a_patient_linked_twice(client, db):
    """Data from before the one-doctor rule: p1 is linked to doc1 and doc2. The unlink ends both."""
    conversation(db)
    link_doc2(db, patient="p1")
    conversation(db, doctor="doc2")
    assert client.post(UNLINK, headers=PATIENT).json() == {"unlinked": 2}
    for doctor in ("doc1", "doc2"):
        assert ("doctors", doctor, "patients", "p1") not in db._store
        assert is_unlinked(db._store[("conversations", f"{doctor}_p1")])


def test_unlink_leaves_other_patients_alone(client, db):
    conversation(db)
    link_doc2(db)  # p2 is doc2's patient
    conversation(db, doctor="doc2", patient="p2")
    client.post(UNLINK, headers=PATIENT)
    assert ("doctors", "doc2", "patients", "p2") in db._store
    assert not is_unlinked(db._store[("conversations", "doc2_p2")])


def test_only_a_signed_in_patient_may_unlink(client, db):
    assert client.post(UNLINK).status_code == 401
    assert client.post(UNLINK, headers=auth("doctor-token")).status_code == 403
    assert client.post(UNLINK, headers=auth("caregiver-token")).status_code == 403
    assert ("doctors", "doc1", "patients", "p1") in db._store


# ---- linking again --------------------------------------------------------------------------------------------------


def test_relinking_reuses_the_same_conversation_and_clears_unlinked_at(client, db):
    conversation(db)
    client.post(UNLINK, headers=PATIENT)
    r = redeem(client, make_code(client)["code"], token="patient-token")
    assert r.status_code == 200 and r.json()["alreadyLinked"] is False

    stored = db._store[CONV]
    assert stored["unlinkedAt"] is None and not is_unlinked(stored)
    assert stored["createdAt"] == T0  # the same conversation, not a new one
    assert (*CONV, "messages", "m1") in db._store and (*CONV, "prescriptions", "rx@c1") in db._store
    assert [p for p in db._store if p[0] == "conversations" and len(p) == 2] == [CONV]
    assert ("doctors", "doc1", "patients", "p1") in db._store


def test_ensure_conversation_clears_unlinked_at_and_adds_nothing_otherwise(db):
    chat = ChatRepository(db)
    conversation(db, unlinkedAt=T0)
    chat.ensure_conversation("doc1", "p1", "Dr. Roa")
    assert db._store[CONV]["unlinkedAt"] is None

    conversation(db, doctor="doc2")  # never unlinked: no unlinkedAt field is added
    chat.ensure_conversation("doc2", "p1", "Dr. Roa")
    assert "unlinkedAt" not in db._store[("conversations", "doc2_p1")]


# ---- one doctor per patient: redeem ---------------------------------------------------------------------------------


def test_redeem_is_409_when_the_patient_has_another_doctor(client, db):
    link_doc2(db)  # p2 is already doc2's patient
    c = make_code(client)  # a valid code of doc1
    r = redeem(client, c["code"])  # patient2-token
    assert r.status_code == 409
    assert r.json() == {"detail": "already_linked_to_another_doctor"}
    assert db._store[("linkCodes", c["code"])]["status"] == "pending"  # not used up
    assert ("doctors", "doc1", "patients", "p2") not in db._store
    assert ("conversations", "doc1_p2") not in db._store


def test_the_409_is_not_counted_as_a_wrong_code(client, db):
    link_doc2(db)
    c = make_code(client)
    for _ in range(redeem_limiter._max + 2):
        assert redeem(client, c["code"]).status_code == 409
    assert redeem(client, "DMS-2222-2222-22").status_code == 404  # still not blocked (429)


def test_a_wrong_code_is_still_404_for_a_patient_with_another_doctor(client, db):
    link_doc2(db)
    assert redeem(client, "DMS-2222-2222-22").status_code == 404


def test_redeeming_the_same_doctor_again_is_still_already_linked(client, db):
    link_doc2(db)  # another patient of doc2 changes nothing for p1
    r = redeem(client, make_code(client)["code"], token="patient-token")  # p1 is doc1's patient
    assert r.status_code == 200 and r.json()["alreadyLinked"] is True
    assert db._store[("doctors", "doc1", "patients", "p1")]["seq"] == 1


def test_after_unlink_a_code_of_another_doctor_works(client, db):
    conversation(db)
    client.post(UNLINK, headers=PATIENT)
    r = redeem(client, make_code(client, token="doctor2-token")["code"], token="patient-token")
    assert r.status_code == 200 and r.json() == {"alreadyLinked": False, "doctorName": "Dr. Second"}
    assert ("doctors", "doc2", "patients", "p1") in db._store
    assert not is_unlinked(db._store[("conversations", "doc2_p1")])
    assert is_unlinked(db._store[CONV])  # the old doctor's conversation stays history


# ---- one doctor per patient: scripts/link_patient.py ----------------------------------------------------------------

ACCOUNTS = {"roa@example.com": "doc1", "second@example.com": "doc2", "sobhi@example.com": "p1"}


@pytest.fixture
def accounts(db, monkeypatch):
    def get_user_by_email(email):
        if email not in ACCOUNTS:
            raise firebase_auth.UserNotFoundError("nope")
        return SimpleNamespace(uid=ACCOUNTS[email])

    monkeypatch.setattr(link_patient, "get_firestore_client", lambda: db)
    monkeypatch.setattr(firebase_auth, "get_user_by_email", get_user_by_email)


def test_the_script_refuses_a_second_doctor(db, accounts, capsys):
    assert link_patient.main(["second@example.com", "sobhi@example.com"]) == 1
    out = capsys.readouterr().out
    assert "already linked to another doctor (roa@example.com)" in out and "--remove" in out
    assert ("doctors", "doc2", "patients", "p1") not in db._store
    assert ("conversations", "doc2_p1") not in db._store


def test_the_script_links_the_second_doctor_after_remove(db, accounts, capsys):
    conversation(db)
    assert link_patient.main(["roa@example.com", "sobhi@example.com", "--remove"]) == 0
    assert ("doctors", "doc1", "patients", "p1") not in db._store
    assert is_unlinked(db._store[CONV])  # the same state as the app's unlink
    assert (*CONV, "messages", "m1") in db._store

    assert link_patient.main(["second@example.com", "sobhi@example.com"]) == 0
    assert "is now linked to second@example.com" in capsys.readouterr().out
    assert ("doctors", "doc2", "patients", "p1") in db._store
    assert db._store[("conversations", "doc2_p1")]["doctorName"] == "Dr. Second"


def test_the_script_remove_touches_only_that_doctor(db, accounts):
    """Data from before the one-doctor rule: removing doc2 leaves the link and conversation of doc1."""
    conversation(db)
    link_doc2(db, patient="p1")
    conversation(db, doctor="doc2")
    assert link_patient.main(["second@example.com", "sobhi@example.com", "--remove"]) == 0
    assert ("doctors", "doc2", "patients", "p1") not in db._store
    assert is_unlinked(db._store[("conversations", "doc2_p1")])
    assert ("doctors", "doc1", "patients", "p1") in db._store
    assert not is_unlinked(db._store[CONV])


def test_the_script_relinks_the_same_doctor_and_clears_unlinked_at(db, accounts, capsys):
    conversation(db)
    link_patient.main(["roa@example.com", "sobhi@example.com", "--remove"])
    assert link_patient.main(["roa@example.com", "sobhi@example.com"]) == 0
    assert db._store[CONV]["unlinkedAt"] is None
    assert link_patient.main(["roa@example.com", "sobhi@example.com"]) == 0  # again: idempotent
    assert "was already linked" in capsys.readouterr().out
