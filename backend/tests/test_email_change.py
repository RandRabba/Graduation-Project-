"""PUT /me/email: a patient changes their own sign-in email at once."""

import pytest

from app.auth.accounts import EmailTaken, get_accounts
from app.main import app
from app.repositories.account_repository import AccountRepository
from tests.conftest import auth

URL = "/api/v1/me/email"


class FakeAccounts:
    """Firebase Authentication accounts in memory: uid -> sign-in email."""

    def __init__(self):
        self.emails = {
            "doc1": "roa@example.com",
            "p1": "sobhi@example.com",
            "p2": "other@example.com",
            "care1": "care@example.com",
        }
        self.verified = {}
        self.calls = []
        self.fail_token = False
        self.taken_meanwhile = set()

    def uid_for_email(self, email):
        return next((uid for uid, e in self.emails.items() if e == email), None)

    def set_email(self, uid, email):
        self.calls.append(("set_email", uid, email))
        if email in self.taken_meanwhile:
            raise EmailTaken(email)
        self.emails[uid] = email
        self.verified[uid] = False

    def custom_token(self, uid):
        self.calls.append(("custom_token", uid))
        if self.fail_token:
            raise RuntimeError("cannot sign")
        return f"custom-{uid}"


@pytest.fixture
def accounts(client):
    fake = FakeAccounts()
    app.dependency_overrides[get_accounts] = lambda: fake
    return fake


def change(client, email, token="patient-token"):
    return client.put(URL, json={"email": email}, headers=auth(token))


def test_changes_auth_profile_and_doctor_links_and_answers_a_token(client, db, accounts):
    r = change(client, "  Riham@Example.com ")
    assert r.status_code == 200
    assert r.json() == {"email": "riham@example.com", "token": "custom-p1"}
    assert accounts.emails["p1"] == "riham@example.com"
    assert accounts.verified["p1"] is False
    assert db._store[("users", "p1")]["email"] == "riham@example.com"
    assert db._store[("users", "p1")]["fullName"] == "Sobhi"  # the rest is kept
    assert db._store[("doctors", "doc1", "patients", "p1")]["patientEmail"] == "riham@example.com"
    assert db._store[("doctors", "doc1", "patients", "p1")]["seq"] == 1


def test_only_the_callers_own_account_changes(client, db, accounts):
    change(client, "riham@example.com")
    assert accounts.emails["p2"] == "other@example.com"
    assert db._store[("users", "p2")]["email"] == "other@example.com"


@pytest.mark.parametrize("token,status", [
    (None, 401),
    ("doctor-token", 403),
    ("caregiver-token", 403),
    ("ghost-token", 403),  # a Firebase account without a DMS profile
])
def test_patients_only(client, accounts, token, status):
    headers = auth(token) if token else {}
    r = client.put(URL, json={"email": "riham@example.com"}, headers=headers)
    assert r.status_code == status
    assert all(c[0] != "set_email" for c in accounts.calls)


@pytest.mark.parametrize("email", [
    "", "riham", "riham@", "@example.com", "riham@example", "ri ham@example.com",
    "a/b@example.com", "x" * 250 + "@e.co",
])
def test_an_invalid_email_is_422_and_changes_nothing(client, db, accounts, email):
    r = change(client, email)
    assert r.status_code == 422
    assert accounts.calls == []
    assert db._store[("users", "p1")]["email"] == "sobhi@example.com"


def test_an_email_of_another_account_is_refused(client, db, accounts):
    r = change(client, "Other@example.com")
    assert r.status_code == 409
    assert r.json()["detail"] == "email_in_use"
    assert accounts.emails["p1"] == "sobhi@example.com"
    assert db._store[("users", "p1")]["email"] == "sobhi@example.com"


def test_an_email_taken_meanwhile_is_refused(client, db, accounts):
    accounts.taken_meanwhile.add("riham@example.com")
    r = change(client, "riham@example.com")
    assert r.status_code == 409
    assert r.json()["detail"] == "email_in_use"
    assert db._store[("users", "p1")]["email"] == "sobhi@example.com"


def test_a_caregiver_invitation_or_link_is_refused(client, db, accounts):
    # invited by another patient, the caregiver has not registered yet: no account
    db.put("links", "nour@example.com", {"patientUid": "p2", "caregiverEmail": "nour@example.com",
                                         "status": "pending", "shareGlucose": True})
    r = change(client, "nour@example.com")
    assert r.status_code == 409
    assert r.json()["detail"] == "email_caregiver"
    assert accounts.emails["p1"] == "sobhi@example.com"


def test_a_former_caregiver_email_with_notifications_is_refused(client, db, accounts):
    # the link was removed, the caregiver's notifications are still readable by that email
    db.put("caregiverNotifications", "p2_sos-1", {"patientUid": "p2", "caregiverEmail": "old@example.com",
                                                  "kind": "sos", "read": False})
    r = change(client, "old@example.com")
    assert r.status_code == 409
    assert r.json()["detail"] == "email_caregiver"


def test_the_same_email_changes_nothing_and_keeps_the_session(client, db, accounts):
    r = change(client, "Sobhi@example.com")
    assert r.status_code == 200
    assert r.json() == {"email": "sobhi@example.com", "token": "custom-p1"}
    assert all(c[0] != "set_email" for c in accounts.calls)


def test_no_token_no_change(client, db, accounts):
    accounts.fail_token = True
    with pytest.raises(RuntimeError):
        change(client, "riham@example.com")
    assert accounts.emails["p1"] == "sobhi@example.com"
    assert db._store[("users", "p1")]["email"] == "sobhi@example.com"


def test_a_failed_profile_write_puts_the_sign_in_email_back(client, db, accounts, monkeypatch):
    def boom(self, uid, email):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(AccountRepository, "set_profile_email", boom)
    r = change(client, "riham@example.com")
    assert r.status_code == 503
    assert accounts.emails["p1"] == "sobhi@example.com"
    assert ("set_email", "p1", "sobhi@example.com") in accounts.calls
    assert ("doctors", "doc1", "patients", "p1") in db._store
    assert "patientEmail" not in db._store[("doctors", "doc1", "patients", "p1")]


def test_a_failed_doctor_link_update_still_changes_the_email(client, db, accounts, monkeypatch):
    def boom(self, uid, email):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(AccountRepository, "set_doctor_link_emails", boom)
    r = change(client, "riham@example.com")
    assert r.status_code == 200
    assert accounts.emails["p1"] == "riham@example.com"
    assert db._store[("users", "p1")]["email"] == "riham@example.com"


def test_every_doctor_link_of_the_patient_is_updated(client, db, accounts):
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "patientEmail": "sobhi@example.com", "seq": 4})
    db.put("doctors", "doc2", "patients", "p2", {"patientUid": "p2", "patientEmail": "other@example.com", "seq": 5})
    assert change(client, "riham@example.com").status_code == 200
    assert db._store[("doctors", "doc2", "patients", "p1")]["patientEmail"] == "riham@example.com"
    assert db._store[("doctors", "doc2", "patients", "p2")]["patientEmail"] == "other@example.com"
