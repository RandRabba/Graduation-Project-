"""The doctor's own profile (GET / PUT /doctor) and the doctor's reviewed notifications
(GET /notifications/reviewed), which make a review survive closing the browser."""

from tests.conftest import TOKENS, auth


def user(db, uid):
    return db.collection("users").document(uid).get().to_dict()


def test_get_doctor_includes_the_profile_details(client, db):
    db.put("users", "doc1", {"role": "doctor", "email": "roa@example.com", "fullName": "Dr. Roa",
                             "doctorProfile": {"specialty": "Endocrinology", "hospital": "City Clinic", "phone": "+970 59 000",
                                               "location": "Nablus"}})
    r = client.get("/api/v1/doctor", headers=auth("doctor-token"))
    assert r.status_code == 200
    assert r.json() == {"id": "doc1", "name": "Dr. Roa", "email": "roa@example.com", "specialty": "Endocrinology",
                        "hospital": "City Clinic", "phone": "+970 59 000", "location": "Nablus"}


def test_put_doctor_saves_name_and_details_in_the_doctors_own_profile(client, db):
    body = {"name": "  Dr. Roa Saleh ", "specialty": "Endocrinology", "hospital": "City Clinic", "phone": "+970 (59) 123-456",
            "location": "Nablus"}
    r = client.put("/api/v1/doctor", json=body, headers=auth("doctor-token"))
    assert r.status_code == 200
    assert r.json()["name"] == "Dr. Roa Saleh"
    saved = user(db, "doc1")
    assert saved["fullName"] == "Dr. Roa Saleh"
    assert {k: saved["doctorProfile"][k] for k in ("specialty", "hospital", "phone", "location")} == {
        "specialty": "Endocrinology", "hospital": "City Clinic", "phone": "+970 (59) 123-456", "location": "Nablus"}
    # role and email are untouched
    assert saved["role"] == "doctor" and saved["email"] == "roa@example.com"
    # the next GET (a new page, a new sign-in) reads it back
    again = client.get("/api/v1/doctor", headers=auth("doctor-token")).json()
    assert again["name"] == "Dr. Roa Saleh" and again["hospital"] == "City Clinic"


def test_put_doctor_updates_the_name_on_existing_conversations_only(client, db):
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1", "doctorName": "Dr. Roa"})
    client.put("/api/v1/doctor", json={"name": "Dr. Roa Saleh"}, headers=auth("doctor-token"))
    assert db.collection("conversations").document("doc1_p1").get().to_dict()["doctorName"] == "Dr. Roa Saleh"
    assert not db.collection("conversations").document("doc2_p2").get().exists


def test_put_doctor_validates_and_refuses_other_fields(client, db):
    for body in ({"name": ""}, {"name": " "}, {"name": "A"}, {"name": "Dr. X", "phone": "call me"},
                 {"name": "Dr. X", "email": "new@example.com"}, {"name": "Dr. X", "role": "patient"}, {"name": "x" * 121}):
        assert client.put("/api/v1/doctor", json=body, headers=auth("doctor-token")).status_code == 422, body
    assert user(db, "doc1")["fullName"] == "Dr. Roa"


def test_only_doctors_change_a_doctor_profile_and_only_their_own(client, db):
    assert client.put("/api/v1/doctor", json={"name": "Hacker"}, headers=auth("patient-token")).status_code == 403
    assert client.put("/api/v1/doctor", json={"name": "Hacker"}, headers=auth("caregiver-token")).status_code == 403
    assert client.put("/api/v1/doctor", json={"name": "Hacker"}).status_code == 401
    client.put("/api/v1/doctor", json={"name": "Dr. Second Changed"}, headers=auth("doctor2-token"))
    assert user(db, "doc1")["fullName"] == "Dr. Roa"
    assert user(db, "doc2")["fullName"] == "Dr. Second Changed"


def test_get_doctor_brings_the_profile_email_in_line_after_a_verified_change(client, db, monkeypatch):
    monkeypatch.setitem(TOKENS, "doctor-token", {"uid": "doc1", "email": "roa.new@example.com"})
    r = client.get("/api/v1/doctor", headers=auth("doctor-token"))
    assert r.json()["email"] == "roa.new@example.com"
    assert user(db, "doc1")["email"] == "roa.new@example.com"


def test_reviewed_notifications_are_read_back_per_linked_patient(client, db):
    assert client.post("/api/v1/patients/1/notifications/msg-1-1790000000/ack", headers=auth("doctor-token")).status_code == 204
    assert client.post("/api/v1/patients/1/notifications/a-r42/ack", headers=auth("doctor-token")).status_code == 204
    # the same review twice is still one mark
    client.post("/api/v1/patients/1/notifications/a-r42/ack", headers=auth("doctor-token"))
    r = client.get("/api/v1/notifications/reviewed", headers=auth("doctor-token"))
    assert r.status_code == 200
    marks = r.json()
    assert sorted(m["id"] for m in marks["1"]) == ["a-r42", "msg-1-1790000000"]
    assert all(isinstance(m["at"], int) for m in marks["1"])


def test_reviewed_notifications_are_private_to_each_doctor(client, db):
    client.post("/api/v1/patients/1/notifications/a-r42/ack", headers=auth("doctor-token"))
    # another doctor (not linked to p1) sees none of them, and cannot mark p1's notifications
    assert client.get("/api/v1/notifications/reviewed", headers=auth("doctor2-token")).json() == {}
    assert client.post("/api/v1/patients/1/notifications/x/ack", headers=auth("doctor2-token")).status_code == 404
    assert client.get("/api/v1/notifications/reviewed", headers=auth("patient-token")).status_code == 403
