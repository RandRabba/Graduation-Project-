"""The doses a patient should have taken and the ones they took (app/services/dose_service.py, app/api/v1/doses.py)."""

import logging
from datetime import datetime, timedelta, timezone

import pytest

from app.api.v1.doses import get_clinic_zone, get_now
from app.main import app
from app.services import dose_service
from tests.conftest import T0, auth

DOC = auth("doctor-token")
ZONE = timezone(timedelta(hours=2))  # fixed, so the tests do not depend on daylight saving rules
AT = int(T0.timestamp())  # 2026-11-27 11:00 in ZONE: the consultation that started the prescription


def local(day, hour, minute=0):
    """A moment in the clinic's zone: local(28, 8) is 2026-11-28 08:00."""
    return datetime(2026, 11, day, hour, minute, tzinfo=ZONE)


def rx(**changes):
    """One stored prescription version (what POST .../prescriptions/sync keeps)."""
    item = {
        "prescriptionId": "rx-a", "versionId": "rx-a@c1", "consultationId": "c1", "drugName": "Metformin",
        "frequency": "twice_daily", "times": ["08:00", "19:00"], "startDate": "2026-11-27", "endDate": None, "status": "active",
    }
    item.update(changes)
    return item


def build(prescriptions, *, now, taken=(), consultations=None, days=30):
    return dose_service.build_doses(
        prescriptions,
        {"c1": AT} if consultations is None else consultations,
        set(taken),
        now=now,
        zone=ZONE,
        days=days,
    )


def times_of(doses):
    return [(datetime.fromtimestamp(d["at"], ZONE).strftime("%d %H:%M"), d["taken"]) for d in doses]


# ---- the schedule -----------------------------------------------------------------------------

def test_doses_start_with_the_consultation_and_a_slot_that_is_not_logged_is_missed():
    doses = build([rx()], now=local(28, 12))
    # 27th 08:00 was before the 11:00 consultation; 28th 19:00 has not come yet
    assert times_of(doses) == [("27 19:00", False), ("28 08:00", False)]
    assert doses[0] == {"rx": "rx-a", "ver": "rx-a@c1", "at": int(local(27, 19).timestamp()), "slot": "with_dinner", "taken": False}
    assert doses[1]["slot"] == "with_breakfast"


def test_a_logged_dose_is_taken_and_matches_by_version_day_and_time():
    taken = {("rx-a@c1", "2026-11-28", "08:00"), ("rx-a@other", "2026-11-27", "19:00")}  # the second one is another version
    assert times_of(build([rx()], now=local(28, 12), taken=taken)) == [("27 19:00", False), ("28 08:00", True)]


def test_a_dose_not_logged_yet_waits_three_hours_before_it_counts_as_missed():
    assert times_of(build([rx()], now=local(28, 9, 30))) == [("27 19:00", False)]
    assert times_of(build([rx()], now=local(28, 11, 0))) == [("27 19:00", False), ("28 08:00", False)]


def test_a_logged_dose_counts_at_once_and_a_dose_still_to_come_never_does():
    taken = {("rx-a@c1", "2026-11-28", "08:00")}
    assert times_of(build([rx()], now=local(28, 8, 5), taken=taken)) == [("27 19:00", False), ("28 08:00", True)]
    assert times_of(build([rx()], now=local(28, 7, 0), taken=taken)) == [("27 19:00", False)]


def test_a_new_version_replaces_the_old_one_from_its_consultation():
    v1 = rx()
    v2 = rx(versionId="rx-a@c2", consultationId="c2", times=["13:00"], frequency="once_daily", startDate="2026-11-28")
    c2 = int(local(28, 10).timestamp())
    doses = build([v2, v1], now=local(29, 17), consultations={"c1": AT, "c2": c2})
    assert [(d["ver"], d["slot"]) for d in doses] == [
        ("rx-a@c1", "with_dinner"),  # 27th 19:00
        ("rx-a@c1", "with_breakfast"),  # 28th 08:00, before c2
        ("rx-a@c2", "with_lunch"),  # 28th 13:00
        ("rx-a@c2", "with_lunch"),  # 29th 13:00
    ]  # nothing of v1 at 28th 19:00, nor on the 29th


def test_a_stopped_medicine_has_no_doses_from_the_consultation_that_stopped_it():
    stop = rx(versionId="rx-a@c2", consultationId="c2", status="stopped", startDate="2026-11-28")
    doses = build([rx(), stop], now=local(30, 12), consultations={"c1": AT, "c2": int(local(28, 10).timestamp())})
    assert times_of(doses) == [("27 19:00", False), ("28 08:00", False)]


def test_an_end_date_ends_the_doses_at_the_start_of_that_day():
    doses = build([rx(endDate="2026-11-28")], now=local(30, 12))
    assert times_of(doses) == [("27 19:00", False)]


def test_as_needed_medicines_and_versions_without_times_have_no_schedule():
    assert build([rx(frequency="as_needed"), rx(versionId="v9", times=[])], now=local(30, 12)) == []


def test_a_weekly_medicine_is_due_on_the_weekday_it_started():
    weekly = rx(frequency="weekly", times=["08:00"], startDate="2026-11-01", versionId="rx-w@c0", prescriptionId="rx-w")
    doses = build([weekly], now=local(30, 12), consultations={})  # no consultation known: it starts at 00:00 of its day
    assert [t for t, _ in times_of(doses)] == ["01 08:00", "08 08:00", "15 08:00", "22 08:00", "29 08:00"]


def test_only_the_last_days_are_listed():
    long_running = rx(startDate="2026-10-01", consultationId="old")
    doses = build([long_running], now=local(30, 12), consultations={}, days=2)
    assert times_of(doses)[0] == ("28 08:00", False) and len(doses) == 5  # 28th x2, 29th x2, 30th 08:00


def test_other_times_are_named_by_their_clock_time_and_the_known_slots_by_their_name():
    custom = rx(times=["07:30", "09:15", "22:00"], startDate="2026-11-28", consultationId="none")
    doses = build([custom], now=local(29, 4), consultations={})
    assert [d["slot"] for d in doses] == ["before_breakfast", "09:15", "bedtime"]


def test_bad_stored_data_is_skipped_and_never_breaks_the_rest():
    bad = [
        {"prescriptionId": "x"},  # no version, no start day
        rx(versionId="bad-day", startDate="yesterday"),
        rx(versionId=7),
        rx(versionId="bad-times", times=["8am", "25:00", 7, None]),
        rx(versionId="ok", times="08:00"),  # not a list
    ]
    assert build([*bad, rx()], now=local(28, 12)) != []
    assert {d["ver"] for d in build(bad, now=local(28, 12))} == set()


def test_taken_keys_only_keep_complete_logs_marked_as_taken():
    logs = [
        {"versionId": "v", "day": "2026-11-28", "time": "08:00", "taken": True},
        {"versionId": "v", "day": "2026-11-28", "time": "19:00", "taken": False},
        {"versionId": "v", "day": "2026-11-29", "time": "08:00"},
        {"versionId": "v", "day": "tomorrow", "time": "08:00", "taken": True},
        {"day": "2026-11-28", "time": "08:00", "taken": True},
        {"versionId": "v", "day": "2026-11-28", "time": "8:00", "taken": True},
    ]
    assert dose_service.taken_keys(logs) == {("v", "2026-11-28", "08:00")}


def test_an_unknown_time_zone_falls_back_to_utc_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert dose_service.load_zone("Mars/Olympus_Mons") is timezone.utc
    assert "tzdata" in caplog.text
    assert dose_service.load_zone("Asia/Hebron").key == "Asia/Hebron"


# ---- the endpoint -----------------------------------------------------------------------------

@pytest.fixture
def seeded(db, client):
    """Metformin twice a day since the consultation of the 27th, and a clinic clock set to 28th 12:00."""
    db.put("doctors", "doc1", "patients", "p1", "consultations", "c1", {"at": AT, "status": "final"})
    db.put("conversations", "doc1_p1", "prescriptions", "rx-a@c1", rx())
    app.dependency_overrides[get_now] = lambda: local(28, 12)
    app.dependency_overrides[get_clinic_zone] = lambda: ZONE
    return db


def log(db, doc_id, **fields):
    db.put("patients", "p1", "doses", doc_id, {"versionId": "rx-a@c1", "taken": True, **fields})


def test_the_doctor_gets_the_scheduled_doses_with_the_ones_the_patient_took(seeded, client):
    log(seeded, "d1", day="2026-11-28", time="08:00")
    r = client.get("/api/v1/patients/1/doses", headers=DOC)
    assert r.status_code == 200
    assert r.json() == [
        {"rx": "rx-a", "ver": "rx-a@c1", "at": int(local(27, 19).timestamp()), "slot": "with_dinner", "taken": False},
        {"rx": "rx-a", "ver": "rx-a@c1", "at": int(local(28, 8).timestamp()), "slot": "with_breakfast", "taken": True},
    ]


def test_a_log_that_says_not_taken_or_belongs_to_another_patient_does_not_count(seeded, client):
    log(seeded, "d1", day="2026-11-28", time="08:00", taken=False)
    seeded.put("patients", "p2", "doses", "d2", {"versionId": "rx-a@c1", "day": "2026-11-27", "time": "19:00", "taken": True})
    r = client.get("/api/v1/patients/1/doses", headers=DOC)
    assert [d["taken"] for d in r.json()] == [False, False]


def test_a_patient_without_prescriptions_has_no_doses(db, client):
    assert client.get("/api/v1/patients/1/doses", headers=DOC).json() == []


def test_the_days_parameter_limits_how_far_back_it_looks(seeded, client):
    seeded.put("conversations", "doc1_p1", "prescriptions", "rx-a@c1", rx(startDate="2026-10-01", consultationId="old"))
    assert len(client.get("/api/v1/patients/1/doses?days=1", headers=DOC).json()) == 3  # 27th 08:00 and 19:00, 28th 08:00
    assert len(client.get("/api/v1/patients/1/doses?days=7", headers=DOC).json()) == 15  # 21st to 27th, twice a day, and the 28th 08:00
    for days in ("0", "91", "x"):
        assert client.get(f"/api/v1/patients/1/doses?days={days}", headers=DOC).status_code == 422


def test_only_the_doctor_of_a_linked_patient_can_read_the_doses(seeded, client):
    assert client.get("/api/v1/patients/2/doses", headers=DOC).status_code == 404  # not this doctor's patient number
    assert client.get("/api/v1/patients/1/doses", headers=auth("doctor2-token")).status_code == 404  # number 1 is not theirs
    for token, expected in ((None, 401), ("patient-token", 403), ("caregiver-token", 403)):
        headers = auth(token) if token else {}
        assert client.get("/api/v1/patients/1/doses", headers=headers).status_code == expected
