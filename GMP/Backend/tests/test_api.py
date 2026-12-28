from datetime import datetime, timedelta, timezone

from conftest import auth, register


def ts(minutes_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


# ---------- auth ----------
def test_register_login_me(client):
    s = register(client, "Ann@Example.com ", name="  Ann   Lee ", diabetes_type="type1", date_of_birth="1990-05-01")
    assert s["user"]["email"] == "ann@example.com"
    assert s["user"]["full_name"] == "Ann Lee"
    assert "password_hash" not in s["user"]
    r = client.post("/auth/login", json={"email": "ANN@example.com", "password": "secret123"})
    assert r.status_code == 200
    me = client.get("/auth/me", headers=auth(r.json())).json()
    assert me["diabetes_type"] == "type1" and me["role"] == "patient"


def test_register_validation_and_duplicates(client):
    register(client, "dup@example.com")
    assert client.post("/auth/register", json={"full_name": "X Y", "email": "DUP@example.com", "password": "secret123"}).status_code == 409
    for bad in (
        {"email": "not-an-email"},
        {"password": "short1"},
        {"password": "lettersonly"},
        {"full_name": " "},
        {"role": "doctor"},  # doctors can't self-register
        {"date_of_birth": "2999-01-01"},
    ):
        body = {"full_name": "Valid Name", "email": "new@example.com", "password": "secret123", **bad}
        assert client.post("/auth/register", json=body).status_code == 422, bad


def test_login_failures_and_bad_tokens(client, patient):
    assert client.post("/auth/login", json={"email": "pat@example.com", "password": "wrong123"}).status_code == 401
    assert client.post("/auth/login", json={"email": "nobody@example.com", "password": "secret123"}).status_code == 401
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


# ---------- glucose + alerts ----------
def test_glucose_history_dedup_pagination_and_isolation(client, patient):
    h = auth(patient)
    readings = [{"value": 100 + i, "timestamp": ts(5 * i), "source": "dexcom", "sensor": "G7-1234"} for i in range(7)]
    r = client.post("/glucose/readings", json={"readings": readings}, headers=h)
    assert r.status_code == 201 and len(r.json()["created"]) == 7
    again = client.post("/glucose/readings", json={"readings": readings[:3]}, headers=h).json()
    assert again["duplicates"] == 3 and again["created"] == []

    page1 = client.get("/glucose/readings?limit=4", headers=h).json()
    assert [x["value"] for x in page1["items"]] == [100, 101, 102, 103]  # newest first
    page2 = client.get("/glucose/readings", params={"limit": 4, "before": page1["next_before"]}, headers=h).json()
    ids = [x["id"] for x in page1["items"] + page2["items"]]
    assert len(ids) == len(set(ids)) == 7 and page2["next_before"] is None

    # readings from two sources in the same second never straddle a page boundary
    same = ts(100)
    both = [{"value": 90, "timestamp": same, "source": "dexcom"}, {"value": 91, "timestamp": same, "source": "meter"}]
    client.post("/glucose/readings", json={"readings": both}, headers=h)
    seen, before = [], None
    while True:
        page = client.get("/glucose/readings", params={"limit": 4, **({"before": before} if before else {})}, headers=h).json()
        seen += [x["id"] for x in page["items"]]
        before = page["next_before"]
        if not before:
            break
    assert len(seen) == len(set(seen)) == 9

    other = register(client, "other@example.com")
    assert client.get("/glucose/readings", headers=auth(other)).json()["items"] == []


def test_glucose_validation(client, patient):
    h = auth(patient)
    assert client.post("/glucose/readings", json={"readings": [{"value": 5, "timestamp": ts(0)}]}, headers=h).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    assert client.post("/glucose/readings", json={"readings": [{"value": 100, "timestamp": future}]}, headers=h).status_code == 422


def test_alerts_on_band_changes_read_state(client, patient):
    h = auth(patient)
    values = [120, 65, 60, 50, 110, 200, 300]  # in, low, (still low), very low, in, high, very high
    readings = [{"value": v, "timestamp": ts(60 - i * 5)} for i, v in enumerate(values)]
    client.post("/glucose/readings", json={"readings": readings}, headers=h)
    alerts = client.get("/alerts", headers=h).json()
    assert [a["type"] for a in alerts["items"]] == ["critical_high", "high", "critical_low", "low"]
    assert alerts["unread"] == 4
    first = alerts["items"][0]["id"]
    assert client.patch(f"/alerts/{first}", json={"read": True}, headers=h).json()["read"] is True
    assert client.get("/alerts", headers=h).json()["unread"] == 3
    assert client.post("/alerts/read-all", headers=h).json()["updated"] == 3

    other = register(client, "other@example.com")
    assert client.patch(f"/alerts/{first}", json={"read": False}, headers=auth(other)).status_code == 404


# ---------- reminders ----------
def test_reminders_crud_and_ownership(client, patient, caregiver):
    h = auth(patient)
    body = {"title": " Check glucose ", "category": "glucose", "due_at": "2030-01-01T08:00:00Z", "repeat": "daily"}
    r = client.post("/reminders", json=body, headers=h)
    assert r.status_code == 201
    rem = r.json()
    assert rem["title"] == "Check glucose" and rem["enabled"] is True
    assert client.patch(f"/reminders/{rem['id']}", json={"enabled": False}, headers=h).json()["enabled"] is False
    upd = client.put(f"/reminders/{rem['id']}", json={**body, "title": "Fasting check", "enabled": True}, headers=h).json()
    assert upd["title"] == "Fasting check"
    assert len(client.get("/reminders", headers=h).json()) == 1

    other = register(client, "other@example.com")
    assert client.get("/reminders", headers=auth(other)).json() == []
    assert client.delete(f"/reminders/{rem['id']}", headers=auth(other)).status_code == 404
    assert client.get("/reminders", headers=auth(caregiver)).status_code == 403
    assert client.post("/reminders", json={**body, "title": "  "}, headers=h).status_code == 422
    assert client.delete(f"/reminders/{rem['id']}", headers=h).status_code == 204
    assert client.get("/reminders", headers=h).json() == []


# ---------- chat ----------
def test_doctor_chat_flow_and_access(client, patient, doctor):
    h, d = auth(patient), auth(doctor)
    doctors = client.get("/doctors", headers=h).json()
    assert doctors[0]["full_name"] == "Dr. Who" and "password_hash" not in doctors[0]
    chosen = client.put("/patients/me/doctor", json={"doctor_id": doctor["user"]["id"]}, headers=h).json()
    assert chosen["user"]["doctor_id"] == doctor["user"]["id"]
    cid = chosen["conversation"]["id"]

    client.post(f"/conversations/{cid}/messages", json={"text": "Hello doctor"}, headers=h)
    conv = client.get("/conversations", headers=d).json()[0]
    assert conv["unread"] is True and conv["patient_name"] == "Pat Patient"
    first = client.get(f"/conversations/{cid}/messages", headers=d).json()["items"]
    assert [m["sender_role"] for m in first] == ["patient"]

    client.post(f"/conversations/{cid}/messages", json={"text": "Hi, how are you?"}, headers=d)
    newer = client.get(f"/conversations/{cid}/messages", params={"after": first[-1]["created_at"]}, headers=h).json()["items"]
    assert [m["text"] for m in newer] == ["Hi, how are you?"]
    assert client.get(f"/conversations/{cid}", headers=h).json()["unread"] is True
    assert client.post(f"/conversations/{cid}/read", headers=h).json()["unread"] is False

    intruder = register(client, "intruder@example.com")
    assert client.get(f"/conversations/{cid}/messages", headers=auth(intruder)).status_code == 404
    assert client.post(f"/conversations/{cid}/messages", json={"text": "hi"}, headers=auth(intruder)).status_code == 404
    assert client.post(f"/conversations/{cid}/messages", json={"text": "   "}, headers=h).status_code == 422
    assert client.put("/patients/me/doctor", json={"doctor_id": intruder["user"]["id"]}, headers=h).status_code == 404


# ---------- caregivers + emergency ----------
def test_caregiver_invitation_permissions_and_emergency(client, patient, caregiver):
    h, c = auth(patient), auth(caregiver)
    assert client.get("/caregivers/search", params={"email": "nobody@example.com"}, headers=h).status_code == 404
    assert client.get("/caregivers/search", params={"email": "pat@example.com"}, headers=h).status_code == 404  # not a caregiver
    found = client.get("/caregivers/search", params={"email": "CARE@example.com"}, headers=h).json()
    assert client.get("/caregivers/search", params={"email": "care@example.com"}, headers=c).status_code == 403

    # SOS before anyone accepted: recorded, nobody notified
    assert client.post("/emergency", json={}, headers=h).json()["caregiver_notified"] is False

    link = client.post("/caregiver-link", json={"caregiver_id": found["id"]}, headers=h).json()
    assert link["status"] == "pending" and link["caregiver"]["full_name"] == "Carla Giver"
    pid = patient["user"]["id"]
    assert client.get(f"/caregiver/patients/{pid}/glucose", headers=c).status_code == 403  # pending
    assert client.post(f"/caregiver/patients/{pid}/respond", json={"accept": True}, headers=c).json()["status"] == "active"
    assert client.get(f"/caregiver/patients/{pid}/glucose", headers=c).status_code == 403  # not shared yet
    assert client.patch("/caregiver-link", json={"share_glucose": True}, headers=h).json()["share_glucose"] is True
    client.post("/glucose/readings", json={"readings": [{"value": 45, "timestamp": ts(1)}]}, headers=h)
    assert client.get(f"/caregiver/patients/{pid}/glucose", headers=c).json()["items"][0]["value"] == 45

    sos = client.post("/emergency", json={"message": "Feeling dizzy"}, headers=h).json()
    assert sos["caregiver_notified"] is True and sos["alert"]["glucose"] == 45
    cg_alerts = client.get("/alerts", headers=c).json()["items"]
    assert [a["type"] for a in cg_alerts] == ["emergency", "critical_low"]
    assert cg_alerts[0]["patient_name"] == "Pat Patient"

    # another patient can't see or touch this link; the caregiver can't read unlinked patients
    other = register(client, "other@example.com")
    assert client.get("/caregiver-link", headers=auth(other)).json() is None
    assert client.get(f"/caregiver/patients/{other['user']['id']}/glucose", headers=c).status_code == 404

    assert client.delete("/caregiver-link", headers=h).status_code == 204
    assert client.get(f"/caregiver/patients/{pid}/glucose", headers=c).status_code == 404
    assert client.post("/emergency", json={}, headers=h).json()["caregiver_notified"] is False


def test_portal_and_health(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert "DMS Care Portal" in client.get("/portal").text
