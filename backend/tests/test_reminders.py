"""Reminders the doctor sets for a linked patient (app/api/v1/reminders.py).

They are stored in patients/{uid}/reminders, the collection the Patient App reads
(patient_interface/lib/firestore_reminders.dart), in exactly the shape it expects.
"""

import time
from datetime import datetime, timezone

import pytest

from tests.conftest import T0, auth

DOC = auth("doctor-token")
DOC2 = auth("doctor2-token")
REMS = ("patients", "p1", "reminders")
FUTURE = int(time.time()) + 3 * 86400


def body(**changes):
    b = {"type": "glu", "title": "  Test glucose  ", "at": FUTURE, "rep": "once", "notes": " Before lunch "}
    b.update(changes)
    return b


def stored(db, path=REMS):
    return {p[-1]: d for p, d in db._store.items() if p[: len(path)] == path and len(p) == len(path) + 1}


def link_doc2(db):
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})


# ---- create ---------------------------------------------------------------------------------------

def test_creating_a_reminder_stores_what_the_patient_app_reads_and_answers_in_the_dashboard_shape(client, db):
    r = client.post("/api/v1/patients/1/reminders", json={**body(), "id": "r-client", "src": "x"}, headers=DOC)
    assert r.status_code == 201
    out = r.json()
    assert out == {"id": out["id"], "pid": 1, "type": "glu", "title": "Test glucose", "at": FUTURE, "rep": "once",
                   "src": "doctor", "st": "up", "notes": "Before lunch"}
    docs = stored(db)
    assert list(docs) == [out["id"]] and out["id"] != "r-client"
    doc = docs[out["id"]]
    # exactly the fields the Patient App reads, plus which doctor set it (assignedByUid)
    assert set(doc) == {"title", "description", "category", "dueAt", "repeat", "enabled", "completed", "source",
                        "assignedBy", "assignedByUid", "createdAt", "updatedAt"}
    assert doc["title"] == "Test glucose" and doc["description"] == "Before lunch"
    assert doc["category"] == "glucose" and doc["repeat"] == "none"
    assert doc["dueAt"] == datetime.fromtimestamp(FUTURE, tz=timezone.utc)
    assert doc["enabled"] is True and doc["completed"] is False
    assert doc["source"] == "doctor" and doc["assignedBy"] == "Dr. Roa" and doc["assignedByUid"] == "doc1"
    assert isinstance(doc["createdAt"], datetime) and isinstance(doc["updatedAt"], datetime)


@pytest.mark.parametrize("kind, category", [("glu", "glucose"), ("meal", "meal"), ("appt", "appointment"), ("custom", "general")])
def test_each_type_becomes_a_patient_app_category(client, db, kind, category):
    out = client.post("/api/v1/patients/1/reminders", json=body(type=kind), headers=DOC).json()
    assert stored(db)[out["id"]]["category"] == category and out["type"] == kind


@pytest.mark.parametrize("rep, repeat", [("once", "none"), ("daily", "daily"), ("weekly", "weekly")])
def test_each_repeat_becomes_a_patient_app_repeat(client, db, rep, repeat):
    out = client.post("/api/v1/patients/1/reminders", json=body(rep=rep), headers=DOC).json()
    assert stored(db)[out["id"]]["repeat"] == repeat and out["rep"] == rep


def test_without_notes_the_description_is_empty_and_no_notes_are_returned(client, db):
    b = body(); del b["notes"]
    out = client.post("/api/v1/patients/1/reminders", json=b, headers=DOC).json()
    assert "notes" not in out and stored(db)[out["id"]]["description"] == ""


def test_the_email_is_the_author_when_the_doctor_has_no_name(client, db):
    db.put("users", "doc1", {"role": "doctor", "email": "roa@example.com"})
    out = client.post("/api/v1/patients/1/reminders", json=body(), headers=DOC).json()
    assert stored(db)[out["id"]]["assignedBy"] == "roa@example.com"


@pytest.mark.parametrize("changes", [
    {"at": int(time.time()) - 60},          # past
    {"at": int(time.time())},               # now
    {"at": "tomorrow"}, {"at": 1.5e9}, {"at": None},
    {"at": int(time.time()) + 10 * 366 * 86400},
    {"type": "med"}, {"type": "visit"}, {"type": ""},
    {"title": ""}, {"title": "   "}, {"title": "x" * 121}, {"title": None},
    {"rep": "monthly"}, {"rep": "none"}, {"rep": ""},
    {"notes": "x" * 501},
])
def test_a_bad_reminder_is_refused_and_nothing_is_stored(client, db, changes):
    assert client.post("/api/v1/patients/1/reminders", json=body(**changes), headers=DOC).status_code == 422
    assert not stored(db)


def test_a_title_of_120_characters_is_fine(client, db):
    assert client.post("/api/v1/patients/1/reminders", json=body(title="x" * 120), headers=DOC).status_code == 201


def test_a_patient_that_is_not_linked_is_not_found_and_nothing_is_stored(client, db):
    for number in (2, 99):
        assert client.post(f"/api/v1/patients/{number}/reminders", json=body(), headers=DOC).status_code == 404
    assert client.post("/api/v1/patients/1/reminders", json=body(), headers=DOC2).status_code == 404   # doc2 is not linked
    assert not [p for p in db._store if "reminders" in p]


def test_only_doctors_create_list_and_delete_reminders(client, db):
    for token in ("patient-token", "caregiver-token"):
        h = auth(token)
        assert client.post("/api/v1/patients/1/reminders", json=body(), headers=h).status_code == 403
        assert client.get("/api/v1/reminders", headers=h).status_code == 403
        assert client.delete("/api/v1/patients/1/reminders/x", headers=h).status_code == 403
    assert client.post("/api/v1/patients/1/reminders", json=body()).status_code == 401
    assert not stored(db)


# ---- list -----------------------------------------------------------------------------------------

def put_reminder(db, rid, **fields):
    doc = {"title": "Check", "description": "", "category": "glucose", "dueAt": datetime.fromtimestamp(FUTURE, tz=timezone.utc),
           "repeat": "none", "enabled": True, "completed": False, "source": "doctor", "assignedBy": "Dr. Roa", "assignedByUid": "doc1"}
    doc.update(fields)
    db.put(*REMS, rid, doc)


def test_the_list_has_this_doctors_reminders_in_the_dashboard_shape_with_their_status(client, db):
    past = datetime.fromtimestamp(int(time.time()) - 3600, tz=timezone.utc)
    put_reminder(db, "up", title="Upcoming", category="meal", repeat="daily", description="With food")
    put_reminder(db, "missed", title="Missed", dueAt=past)
    put_reminder(db, "done", title="Done", dueAt=past, completed=True, category="appointment", repeat="weekly")
    put_reminder(db, "odd", title="Odd", category="something", repeat="yearly")
    r = client.get("/api/v1/reminders", headers=DOC)
    assert r.status_code == 200
    by_id = {x["id"]: x for x in r.json()}
    assert by_id["up"] == {"id": "up", "pid": 1, "type": "meal", "title": "Upcoming", "at": FUTURE, "rep": "daily", "src": "doctor", "st": "up", "notes": "With food"}
    assert by_id["missed"]["st"] == "missed" and by_id["done"]["st"] == "done"
    assert (by_id["done"]["type"], by_id["done"]["rep"]) == ("appt", "weekly")
    assert (by_id["odd"]["type"], by_id["odd"]["rep"]) == ("custom", "once")   # unknown values fall back safely
    assert [x["at"] for x in r.json()] == sorted(x["at"] for x in r.json())


def test_the_list_never_has_the_patients_own_or_another_doctors_reminders(client, db):
    put_reminder(db, "mine")
    put_reminder(db, "patients-own", source="patient", assignedBy=None, assignedByUid=None)
    put_reminder(db, "other-doctor", assignedBy="Dr. Second", assignedByUid="doc2")
    put_reminder(db, "broken", title="  ")
    assert [x["id"] for x in client.get("/api/v1/reminders", headers=DOC).json()] == ["mine"]
    link_doc2(db)
    assert [x["id"] for x in client.get("/api/v1/reminders", headers=DOC2).json()] == ["other-doctor"]


def test_a_reminder_for_a_patient_who_is_no_longer_linked_is_not_listed(client, db):
    put_reminder(db, "mine")
    db._store.pop(("doctors", "doc1", "patients", "p1"))
    assert client.get("/api/v1/reminders", headers=DOC).json() == []


def test_a_created_reminder_is_listed(client, db):
    out = client.post("/api/v1/patients/1/reminders", json=body(), headers=DOC).json()
    assert client.get("/api/v1/reminders", headers=DOC).json() == [out]


# ---- delete ---------------------------------------------------------------------------------------

def test_a_doctor_deletes_their_own_reminder(client, db):
    out = client.post("/api/v1/patients/1/reminders", json=body(), headers=DOC).json()
    assert client.delete(f"/api/v1/patients/1/reminders/{out['id']}", headers=DOC).status_code == 204
    assert not stored(db)
    assert client.delete(f"/api/v1/patients/1/reminders/{out['id']}", headers=DOC).status_code == 404


def test_a_doctor_cannot_delete_the_patients_own_or_another_doctors_reminder(client, db):
    put_reminder(db, "patients-own", source="patient", assignedBy=None, assignedByUid=None)
    put_reminder(db, "other-doctor", assignedByUid="doc2")
    for rid in ("patients-own", "other-doctor", "missing"):
        assert client.delete(f"/api/v1/patients/1/reminders/{rid}", headers=DOC).status_code == 404
    assert set(stored(db)) == {"patients-own", "other-doctor"}


def test_deleting_needs_the_patient_to_be_linked(client, db):
    put_reminder(db, "mine")
    assert client.delete("/api/v1/patients/2/reminders/mine", headers=DOC).status_code == 404
    assert client.delete("/api/v1/patients/1/reminders/bad%20id", headers=DOC).status_code == 422
    assert set(stored(db)) == {"mine"}
