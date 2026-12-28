"""Time zone snapshot of a confirmed meal (Option A).

SYNTHETIC ONLY: the same mocked setup as test_meal_analyses_api.py (in-memory Firestore, fake tokens, fake Claude,
generated images). No real patient data.
"""
from datetime import datetime, timezone

import pytest

from app.services.patient_time_zone import (ZONE_UNKNOWN, MealTimeZone, is_valid_time_zone,
                                            resolve_meal_time_zone)
from tests.conftest import auth
from tests.test_meal_analyses_api import (DOC, NOW, PAT, PAT2, RID, api_client, bahrain, claude,  # noqa: F401
                                          confirm, stored, submit)

CARE = auth("caregiver-token")
URL = f"/api/v1/meals/analyses/{RID}"


def snapshot(body):
    c = body["confirmation"]
    return c["time_zone"], c["time_zone_source"]


def set_profile_zone(db, value, uid="p1"):
    db._store[("users", uid)]["timeZone"] = value


def make_legacy(db, uid="p1", rid=RID):
    """Turns a stored confirmation into one written before snapshots existed (no time zone fields)."""
    c = stored(db, uid, rid)["confirmation"]
    c.pop("time_zone")
    c.pop("time_zone_source")


# ================================================================ resolution priority
@pytest.mark.parametrize("device", ["Europe/Rome", "Asia/Hebron", "America/New_York", "UTC"])
def test_a_valid_device_zone_is_used(device):
    assert resolve_meal_time_zone(device, {"timeZone": "Europe/Berlin"}) == MealTimeZone(device, "device")


@pytest.mark.parametrize("device", ["+03:00", "UTC+3", "GMT+3", "EST", "EET", "CET", "GMT", "Zulu", "Egypt",
                                    "asia/hebron", "Mars/Olympus_Mons", "", " Asia/Hebron", 3, ["Asia/Hebron"]])
def test_an_invalid_device_zone_is_not_used(device):
    assert resolve_meal_time_zone(device, {"timeZone": "Europe/Berlin"}) == MealTimeZone("Europe/Berlin", "profile")
    assert resolve_meal_time_zone(device, None) == MealTimeZone("Asia/Hebron", "fallback")


def test_no_device_zone_uses_the_valid_profile_zone():
    assert resolve_meal_time_zone(None, {"timeZone": "Asia/Tokyo"}) == MealTimeZone("Asia/Tokyo", "profile")


@pytest.mark.parametrize("profile", [None, {}, {"role": "patient"}, {"timeZone": None}, {"timeZone": ""}])
def test_no_device_and_no_profile_zone_is_the_explicit_fallback(profile):
    assert resolve_meal_time_zone(None, profile) == MealTimeZone("Asia/Hebron", "fallback")


@pytest.mark.parametrize("saved", ["EST", "+03:00", "asia/hebron", "Mars/Olympus_Mons", 7])
def test_an_invalid_saved_profile_zone_is_the_fallback(saved):
    assert resolve_meal_time_zone(None, {"timeZone": saved}) == MealTimeZone("Asia/Hebron", "fallback")


def test_a_saved_asia_hebron_is_reported_as_profile_not_fallback():
    assert resolve_meal_time_zone(None, {"timeZone": "Asia/Hebron"}).source == "profile"


@pytest.mark.parametrize("name, valid", [("Asia/Hebron", True), ("Etc/GMT+3", True), ("UTC", True),
                                         ("EST", False), ("EET", False), ("CET", False), ("WET", False),
                                         ("MST", False), ("GMT", False), ("Zulu", False), ("Egypt", False)])
def test_one_word_aliases_are_not_accepted_as_zones(name, valid):
    assert is_valid_time_zone(name) is valid


# ================================================================ persistence and retrieval
def test_new_confirmation_stores_the_device_snapshot(api_client, db):
    submit(api_client)
    r = confirm(api_client, device_time_zone="Europe/Rome")
    assert r.status_code == 200, r.text
    assert snapshot(r.json()) == ("Europe/Rome", "device")
    doc = stored(db)
    assert (doc["confirmation"]["time_zone"], doc["confirmation"]["time_zone_source"]) == ("Europe/Rome", "device")
    assert doc["confirmedEatenAt"] == NOW                                    # UTC moment unchanged
    assert doc["confirmation"]["eaten_at"] == r.json()["confirmation"]["eaten_at"]
    assert "device_time_zone" not in doc["confirmation"]                    # the candidate itself is not stored


def test_snapshot_survives_retrieval_for_patient_and_doctor(api_client, db):
    submit(api_client)
    confirm(api_client, device_time_zone="Europe/Rome")
    mine = api_client.get(URL, headers=PAT).json()
    listed = api_client.get("/api/v1/meals/analyses", headers=PAT).json()["items"][0]
    doctor = api_client.get(f"/api/v1/patients/1/meal-analyses/{RID}", headers=DOC).json()
    for body in (mine, listed, doctor):
        assert snapshot(body) == ("Europe/Rome", "device")
        assert body["eaten_local_date"] == "2026-12-11" and body["eaten_local_date_basis"] == "time_zone"


@pytest.mark.parametrize("device, local", [
    ("Asia/Hebron", "2026-12-11"),        # 22:30 UTC = 00:30 the next day in Hebron (+02:00 in December)
    ("Europe/Rome", "2026-12-10"),        # 23:30 in Rome (+01:00)
    ("America/New_York", "2026-12-10"),   # 17:30 in New York
])
def test_local_date_near_midnight_follows_the_snapshot_and_utc_is_kept(api_client, db, device, local):
    submit(api_client)
    r = confirm(api_client, eaten_at="2026-12-10T22:30:00Z", device_time_zone=device)
    assert r.status_code == 200, r.text
    assert r.json()["eaten_local_date"] == local
    assert stored(db)["confirmedEatenAt"] == datetime(2026, 12, 10, 22, 30, tzinfo=timezone.utc)


def test_profile_zone_when_no_device_zone(api_client, db):
    set_profile_zone(db, "Europe/Berlin")
    submit(api_client)
    assert snapshot(confirm(api_client).json()) == ("Europe/Berlin", "profile")


def test_invalid_device_zone_falls_to_profile_then_fallback(api_client, db):
    submit(api_client)
    set_profile_zone(db, "Europe/Berlin")
    assert snapshot(confirm(api_client, device_time_zone="+03:00").json()) == ("Europe/Berlin", "profile")


def test_no_zone_anywhere_is_the_explicit_fallback(api_client, db):
    submit(api_client)
    assert "timeZone" not in db._store[("users", "p1")]
    r = confirm(api_client, device_time_zone="EST")
    assert snapshot(r.json()) == ("Asia/Hebron", "fallback")


def test_invalid_saved_profile_zone_is_not_used(api_client, db):
    set_profile_zone(db, "Mars/Olympus_Mons")
    submit(api_client)
    assert snapshot(confirm(api_client).json()) == ("Asia/Hebron", "fallback")


@pytest.mark.parametrize("extra", [{"time_zone": "Europe/Rome"}, {"time_zone_source": "device"},
                                   {"time_zone": "Europe/Rome", "time_zone_source": "device"},
                                   {"device_time_zone": "x" * 201}, {"device_time_zone": 5},
                                   {"patient_uid": "p2"}])
def test_the_client_cannot_choose_the_snapshot(api_client, db, extra):
    submit(api_client)
    r = confirm(api_client, **extra)
    assert r.status_code == 422
    assert stored(db)["status"] == "pending_review" and stored(db)["confirmation"] is None


# ================================================================ legacy meals
def test_legacy_meal_is_zone_unknown_and_not_rewritten(api_client, db):
    set_profile_zone(db, "Asia/Tokyo")                  # the current zone must not be applied to the old meal
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-10T22:30:00Z")
    make_legacy(db)
    before = repr(stored(db))
    body = api_client.get(URL, headers=PAT).json()
    assert snapshot(body) == (None, ZONE_UNKNOWN)
    assert body["eaten_local_date"] is None and body["eaten_local_date_basis"] == "unknown"
    assert body["confirmation"]["eaten_at"].startswith("2026-12-10T22:30:00")
    assert repr(stored(db)) == before                   # reading never writes
    doctor = api_client.get(f"/api/v1/patients/1/meal-analyses/{RID}", headers=DOC).json()
    assert snapshot(doctor) == (None, ZONE_UNKNOWN)


@pytest.mark.parametrize("sent, utc, local", [
    ("2026-12-11T01:30:00+03:00", datetime(2026, 12, 10, 22, 30, tzinfo=timezone.utc), "2026-12-11"),
    # -05:00: its own date is Dec 10, while Hebron (the fallback) would say Dec 11 and UTC would say Dec 11
    ("2026-12-10T23:30:00-05:00", datetime(2026, 12, 11, 4, 30, tzinfo=timezone.utc), "2026-12-10"),
])
def test_legacy_meal_with_original_offset_gets_a_local_date_but_no_zone(api_client, db, sent, utc, local):
    submit(api_client)
    confirm(api_client, eaten_at=sent)
    make_legacy(db)
    body = api_client.get(URL, headers=PAT).json()
    assert snapshot(body) == (None, ZONE_UNKNOWN)                  # no IANA zone invented from the offset
    assert body["eaten_local_date"] == local and body["eaten_local_date_basis"] == "original_offset"
    assert stored(db)["confirmedEatenAt"] == utc


def test_legacy_meal_with_utc_offset_is_unknown_not_fallback(api_client, db):
    submit(api_client)
    confirm(api_client)                                             # eaten_at defaults to the analysis time (UTC)
    make_legacy(db)
    body = api_client.get(URL, headers=PAT).json()
    assert body["eaten_local_date_basis"] == "unknown" and body["eaten_local_date"] is None


def test_pending_record_has_no_local_date(api_client, db):
    body = submit(api_client).json()
    assert body["eaten_local_date"] is None and body["eaten_local_date_basis"] == "not_confirmed"


def test_legacy_reconfirmed_with_same_eaten_at_stays_zone_unknown(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-10T22:30:00Z")
    make_legacy(db)
    r = confirm(api_client, eaten_at="2026-12-10T22:30:00Z", device_time_zone="Europe/Rome", meal_type="dinner")
    assert r.status_code == 200, r.text
    assert snapshot(r.json()) == (None, ZONE_UNKNOWN) and r.json()["confirmation"]["revision"] == 2
    assert "time_zone" in stored(db)["confirmation"] and stored(db)["confirmation"]["time_zone"] is None


def test_legacy_reconfirmed_with_new_eaten_at_gets_a_snapshot(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-10T22:30:00Z")
    make_legacy(db)
    r = confirm(api_client, eaten_at="2026-12-11T08:00:00Z", device_time_zone="Europe/Rome")
    assert snapshot(r.json()) == ("Europe/Rome", "device") and r.json()["confirmation"]["revision"] == 2


# ================================================================ re-confirmation
def test_same_eaten_at_keeps_the_original_snapshot(api_client, db):
    submit(api_client)
    first = confirm(api_client, eaten_at="2026-12-11T06:00:00Z", device_time_zone="Asia/Hebron").json()
    # the patient travelled: the phone is now in Rome and the profile says Rome too
    set_profile_zone(db, "Europe/Rome")
    second = confirm(api_client, eaten_at="2026-12-11T08:00:00+02:00", meal_type="breakfast",   # same moment
                     device_time_zone="Europe/Rome").json()
    assert snapshot(first) == snapshot(second) == ("Asia/Hebron", "device")
    assert (first["confirmation"]["revision"], second["confirmation"]["revision"]) == (1, 2)
    assert second["confirmation"]["meal_type"] == "breakfast"
    assert second["eaten_local_date"] == "2026-12-11"
    assert stored(db)["confirmedEatenAt"] == datetime(2026, 12, 11, 6, 0, tzinfo=timezone.utc)


def test_same_eaten_at_keeps_a_fallback_snapshot_as_fallback(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z")
    r = confirm(api_client, eaten_at="2026-12-11T06:00:00Z", device_time_zone="Europe/Rome")
    assert snapshot(r.json()) == ("Asia/Hebron", "fallback")


def test_changed_eaten_at_takes_a_new_snapshot(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z", device_time_zone="Asia/Hebron")
    r = confirm(api_client, eaten_at="2026-12-11T11:00:00Z", device_time_zone="Europe/Rome")
    assert snapshot(r.json()) == ("Europe/Rome", "device") and r.json()["confirmation"]["revision"] == 2
    set_profile_zone(db, "Europe/Berlin")
    r3 = confirm(api_client, eaten_at="2026-12-11T10:00:00Z")
    assert snapshot(r3.json()) == ("Europe/Berlin", "profile") and r3.json()["confirmation"]["revision"] == 3


def test_leaving_out_eaten_at_after_an_explicit_one_is_a_change(api_client, db):
    # existing behaviour kept: no eaten_at means the analysis time, so this moves the meal and re-snapshots
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z", device_time_zone="Asia/Hebron")
    r = confirm(api_client, device_time_zone="Europe/Rome")
    assert snapshot(r.json()) == ("Europe/Rome", "device")
    assert stored(db)["confirmedEatenAt"] == NOW


def test_discard_keeps_the_snapshot_and_blocks_reconfirmation(api_client, db):
    submit(api_client)
    confirm(api_client, device_time_zone="Europe/Rome")
    api_client.post(f"{URL}/discard", headers=PAT)
    assert (stored(db)["confirmation"]["time_zone"], stored(db)["confirmation"]["time_zone_source"]) == (
        "Europe/Rome", "device")
    assert confirm(api_client, device_time_zone="Asia/Hebron").status_code == 409


# ================================================================ ownership
def test_another_patient_cannot_confirm_or_reconfirm(api_client, db):
    submit(api_client)
    confirm(api_client, device_time_zone="Asia/Hebron")
    before = repr(stored(db))
    assert confirm(api_client, headers=PAT2, device_time_zone="Europe/Rome").status_code == 404
    assert repr(stored(db)) == before
    assert db._store.get(("patients", "p2", "mealAnalyses", RID)) is None


@pytest.mark.parametrize("headers, code", [({}, 401), (DOC, 403), (CARE, 403)])
def test_only_the_patient_can_confirm(api_client, db, headers, code):
    submit(api_client)
    assert confirm(api_client, headers=headers, device_time_zone="Europe/Rome").status_code == code
    assert stored(db)["confirmation"] is None


def test_profile_zone_comes_from_the_callers_own_profile(api_client, db):
    set_profile_zone(db, "Asia/Tokyo", uid="p2")       # another patient's zone must never be used
    submit(api_client)
    assert snapshot(confirm(api_client).json()) == ("Asia/Hebron", "fallback")


def test_profile_read_failure_is_503_and_nothing_changes(api_client, db, monkeypatch):
    from google.api_core.exceptions import ServiceUnavailable

    from app.repositories.account_repository import AccountRepository

    def down(self, uid):
        raise ServiceUnavailable("down")

    submit(api_client)
    monkeypatch.setattr(AccountRepository, "profile", down)
    assert confirm(api_client, device_time_zone="Europe/Rome").status_code == 503
    assert stored(db)["confirmation"] is None


# ================================================================ stored-contract guard
def test_a_stored_snapshot_must_be_consistent(api_client, db):
    submit(api_client)
    confirm(api_client, device_time_zone="Europe/Rome")
    stored(db)["confirmation"]["time_zone_source"] = ZONE_UNKNOWN        # zone present but "unknown": corrupt
    assert api_client.get(URL, headers=PAT).status_code == 500
    stored(db)["confirmation"].update(time_zone="EST", time_zone_source="device")
    assert api_client.get(URL, headers=PAT).status_code == 500
