"""GET / PUT /me/time-zone: a patient saves and reads their own IANA time zone."""

import pytest

from app.repositories.account_repository import AccountRepository
from tests.conftest import auth

URL = "/api/v1/me/time-zone"


def put(client, value, token="patient-token"):
    return client.put(URL, json={"timeZone": value}, headers=auth(token))


def get(client, token="patient-token"):
    return client.get(URL, headers=auth(token))


def test_an_existing_profile_without_a_zone_gets_the_explicit_fallback(client, db):
    assert "timeZone" not in db._store[("users", "p1")]   # made before time zones existed
    r = get(client)
    assert r.status_code == 200
    assert r.json() == {"timeZone": "Asia/Hebron", "source": "fallback", "fallbackReason": "not_set"}
    assert "timeZone" not in db._store[("users", "p1")]   # reading never writes


def test_saving_asia_hebron(client, db):
    r = put(client, "Asia/Hebron")
    assert r.status_code == 200
    assert r.json() == {"timeZone": "Asia/Hebron", "source": "saved", "fallbackReason": None}
    stored = db._store[("users", "p1")]
    assert stored["timeZone"] == "Asia/Hebron"
    assert stored["timeZoneUpdatedAt"] is not None
    assert get(client).json() == {"timeZone": "Asia/Hebron", "source": "saved", "fallbackReason": None}


def test_saving_another_zone_and_changing_it(client, db):
    assert put(client, "Europe/Berlin").json()["timeZone"] == "Europe/Berlin"
    assert get(client).json()["timeZone"] == "Europe/Berlin"
    assert put(client, "America/New_York").status_code == 200
    assert get(client).json() == {"timeZone": "America/New_York", "source": "saved", "fallbackReason": None}


def test_the_rest_of_the_profile_is_kept(client, db):
    before = dict(db._store[("users", "p1")])
    put(client, "Europe/Berlin")
    after = db._store[("users", "p1")]
    assert {k: v for k, v in after.items() if k not in ("timeZone", "timeZoneUpdatedAt")} == before


@pytest.mark.parametrize("value", ["asia/hebron", "Mars/Olympus_Mons", "", " Asia/Hebron", "+03:00",
                                   "../../etc/passwd", "Asia/" + "x" * 70, None, 3, ["Asia/Hebron"]])
def test_invalid_zones_are_422_and_nothing_is_stored(client, db, value):
    put(client, "Europe/Berlin")
    r = put(client, value)
    assert r.status_code == 422
    assert db._store[("users", "p1")]["timeZone"] == "Europe/Berlin"


def test_missing_body_or_field_is_422(client, db):
    assert client.put(URL, headers=auth("patient-token")).status_code == 422
    assert client.put(URL, json={}, headers=auth("patient-token")).status_code == 422
    assert "timeZone" not in db._store[("users", "p1")]


def test_another_patient_cannot_be_targeted(client, db):
    # No patient id in the path, and unknown fields are refused: the caller can only change their own profile.
    r = client.put(URL, json={"timeZone": "Europe/Berlin", "uid": "p2"}, headers=auth("patient-token"))
    assert r.status_code == 422
    assert "timeZone" not in db._store[("users", "p2")]
    assert "timeZone" not in db._store[("users", "p1")]


def test_each_patient_changes_only_their_own_zone(client, db):
    put(client, "Europe/Berlin", token="patient-token")
    put(client, "Asia/Tokyo", token="patient2-token")
    assert db._store[("users", "p1")]["timeZone"] == "Europe/Berlin"
    assert db._store[("users", "p2")]["timeZone"] == "Asia/Tokyo"
    assert get(client, "patient-token").json()["timeZone"] == "Europe/Berlin"
    assert get(client, "patient2-token").json()["timeZone"] == "Asia/Tokyo"


@pytest.mark.parametrize("token,status", [
    (None, 401),
    ("not-a-token", 401),
    ("doctor-token", 403),
    ("caregiver-token", 403),
    ("ghost-token", 403),  # a Firebase account without a DMS profile
])
def test_patients_only(client, db, token, status):
    headers = auth(token) if token else {}
    assert client.put(URL, json={"timeZone": "Europe/Berlin"}, headers=headers).status_code == status
    assert client.get(URL, headers=headers).status_code == status
    assert all("timeZone" not in data for path, data in db._store.items() if path[0] == "users")


def test_an_invalid_value_written_straight_to_firestore_is_not_used(client, db):
    # The app could write users/{uid}.timeZone without the endpoint; the backend checks it again when reading.
    db._store[("users", "p1")]["timeZone"] = "Mars/Olympus_Mons"
    assert get(client).json() == {"timeZone": "Asia/Hebron", "source": "fallback", "fallbackReason": "invalid_saved"}


def test_a_storage_failure_is_503(client, db, monkeypatch):
    def broken(self, uid, name):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(AccountRepository, "set_time_zone", broken)
    r = put(client, "Europe/Berlin")
    assert r.status_code == 503
    assert "timeZone" not in db._store[("users", "p1")]
