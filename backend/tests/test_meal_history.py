"""D1: GET /meals/history, the patient's historical meal records.

SYNTHETIC ONLY (mocked Firestore, fake tokens, fake Claude, generated images). A template record is made through the
real API (analyse + confirm) and copied with synthetic times and zones, so stored documents have the real shape.
"""
import copy
from datetime import date, datetime, timedelta, timezone

import pytest
from google.api_core.exceptions import ServiceUnavailable

from app.repositories.meal_analysis_repository import MealAnalysisRepository
from app.services.meal_analysis.history import DUPLICATE_WINDOW, _covers
from tests.conftest import auth
from tests.test_meal_analyses_api import (DOC, NOW, PAT, PAT2, RID, api_client, bahrain, claude,  # noqa: F401
                                          confirm, stored, submit)

URL = "/api/v1/meals/history"
CARE, GHOST = auth("caregiver-token"), auth("ghost-token")
UTC = timezone.utc


def utc(*a):
    return datetime(*a, tzinfo=UTC)


@pytest.fixture
def template(api_client, db):
    """One real confirmed record (Option A shape), removed from the store; copies of it are seeded per test."""
    submit(api_client)
    assert confirm(api_client, device_time_zone="Asia/Hebron").status_code == 200
    doc = copy.deepcopy(stored(db))
    del db._store[("patients", "p1", "mealAnalyses", RID)]
    return doc


def seed(db, template, rid, eaten_at, zone="Asia/Hebron", source="device", *, uid="p1", foods=None, legacy=False,
         **changes):
    doc = copy.deepcopy(template)
    doc["patientUid"] = uid
    c = doc["confirmation"]
    c["eaten_at"] = eaten_at.isoformat()
    if legacy:
        c.pop("time_zone"), c.pop("time_zone_source")
    else:
        c["time_zone"], c["time_zone_source"] = zone, source
    if foods is not None:                       # a different meal: only its food identities differ
        c["components"] = [dict(c["components"][i % len(c["components"])], food_identity=f, component_id=f"u{i + 1}")
                           for i, f in enumerate(foods)]
    doc["confirmedEatenAt"] = eaten_at.astimezone(UTC)
    doc.update(changes)
    db.put("patients", uid, "mealAnalyses", rid, doc)
    return doc


def history(client, headers=PAT, **params):
    r = client.get(URL, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def day(body, d):
    return next((x for x in body["days"] if x["local_date"] == d), None)


def ids(meals):
    return [m["record_id"] for m in meals]


# ================================================================ authentication and isolation
@pytest.mark.parametrize("headers, code", [({}, 401), ({"Authorization": "Bearer nope"}, 401), (DOC, 403),
                                           (CARE, 403), (GHOST, 403)])
def test_patients_only(api_client, headers, code):
    assert api_client.get(URL, headers=headers).status_code == code


def test_each_patient_sees_only_their_own_meals(api_client, db, template):
    seed(db, template, "meal-p1-0001", utc(2026, 12, 10, 8))
    seed(db, template, "meal-p2-0001", utc(2026, 12, 10, 9), uid="p2")
    assert ids(history(api_client)["days"][0]["meals"]) == ["meal-p1-0001"]
    assert ids(history(api_client, PAT2)["days"][0]["meals"]) == ["meal-p2-0001"]


def test_a_foreign_record_in_the_patients_collection_is_excluded_and_reported(api_client, db, template):
    seed(db, template, "meal-p1-0001", utc(2026, 12, 10, 8))
    seed(db, template, "foreign-0001", utc(2026, 12, 10, 9))
    db._store[("patients", "p1", "mealAnalyses", "foreign-0001")]["patientUid"] = "p2"
    body = history(api_client)
    assert ids(body["days"][0]["meals"]) == ["meal-p1-0001"]
    assert body["excluded_records"] == [{"record_id": "foreign-0001", "reason": "owner_mismatch"}]


# ================================================================ confirmed meals only
def test_pending_processing_and_discarded_are_not_history(api_client, db, template):
    seed(db, template, "eaten-00001", utc(2026, 12, 10, 8))
    submit(api_client, rid="pending-0001")                                    # pending_review, never confirmed
    db.put("patients", "p1", "mealAnalyses", "processing-01",
           {"status": "processing", "patientUid": "p1", "createdAt": NOW, "updatedAt": NOW})
    submit(api_client, rid="discarded-01")
    confirm(api_client, rid="discarded-01")
    assert api_client.post("/api/v1/meals/analyses/discarded-01/discard", headers=PAT).status_code == 200
    body = history(api_client)
    assert [ids(d["meals"]) for d in body["days"]] == [["eaten-00001"]]
    assert body["undated_meals"] == [] and body["excluded_records"] == []


def test_a_confirmed_time_on_an_unconfirmed_record_is_excluded_and_reported(api_client, db, template):
    seed(db, template, "odd-record-01", utc(2026, 12, 10, 8), status="pending_review")
    body = history(api_client)
    assert body["days"] == [] and body["excluded_records"] == [{"record_id": "odd-record-01",
                                                                 "reason": "not_confirmed"}]


def test_an_unreadable_record_is_excluded_and_reported(api_client, db, template):
    seed(db, template, "good-record-1", utc(2026, 12, 10, 8))
    seed(db, template, "bad-record-01", utc(2026, 12, 10, 9), zone="EST")          # corrupt snapshot
    body = history(api_client)
    assert ids(body["days"][0]["meals"]) == ["good-record-1"]
    assert body["excluded_records"] == [{"record_id": "bad-record-01", "reason": "unreadable"}]


# ================================================================ local days
def test_meals_near_utc_midnight_go_to_their_local_day(api_client, db, template):
    seed(db, template, "late-dinner-1", utc(2026, 12, 9, 21, 30))     # 23:30 Dec 9 in Hebron (+02:00)
    seed(db, template, "midnight-snk1", utc(2026, 12, 9, 22, 30))     # 00:30 Dec 10 in Hebron
    body = history(api_client)
    assert [(m["record_id"], m["local_time"]) for m in day(body, "2026-12-09")["meals"]] == [("late-dinner-1", "23:30")]
    m = day(body, "2026-12-10")["meals"][0]
    assert (m["record_id"], m["local_time"], m["local_date_basis"]) == ("midnight-snk1", "00:30", "time_zone")
    assert m["eaten_at_utc"].startswith("2026-12-09T22:30:00")         # UTC moment kept


def test_each_meal_uses_its_own_snapshot_not_the_current_zone(api_client, db, template):
    db._store[("users", "p1")]["timeZone"] = "Asia/Tokyo"              # the patient's zone today
    seed(db, template, "breakfast-heb", utc(2026, 12, 8, 6, 0), "Asia/Hebron")       # 08:00 Dec 8 Hebron
    seed(db, template, "lunch-rome-01", utc(2026, 12, 8, 23, 30), "Europe/Rome")      # 00:30 Dec 9 Rome
    seed(db, template, "dinner-nyc-01", utc(2026, 12, 9, 3, 0), "America/New_York")   # 22:00 Dec 8 New York
    body = history(api_client)
    d8 = day(body, "2026-12-08")["meals"]
    assert [(m["record_id"], m["time_zone"], m["local_time"]) for m in d8] == [
        ("breakfast-heb", "Asia/Hebron", "08:00"), ("dinner-nyc-01", "America/New_York", "22:00")]
    assert [(m["record_id"], m["local_time"]) for m in day(body, "2026-12-09")["meals"]] == [("lunch-rome-01", "00:30")]
    assert all(m["time_zone"] != "Asia/Tokyo" for d in body["days"] for m in d["meals"])


def test_daylight_saving_new_york_fall_back(api_client, db, template):
    # 2026-11-01: 00:30 is still EDT (-04:00); a fixed -05:00 would say Oct 31. 01:30 happens twice, both Nov 1.
    seed(db, template, "nyc-0030-0001", utc(2026, 11, 1, 4, 30), "America/New_York")
    seed(db, template, "nyc-0130-edt1", utc(2026, 11, 1, 5, 30), "America/New_York", foods=["tea"])
    seed(db, template, "nyc-0130-est1", utc(2026, 11, 1, 6, 30), "America/New_York", foods=["dates"])
    body = history(api_client)
    assert day(body, "2026-10-31") is None
    assert [(m["record_id"], m["local_time"]) for m in day(body, "2026-11-01")["meals"]] == [
        ("nyc-0030-0001", "00:30"), ("nyc-0130-edt1", "01:30"), ("nyc-0130-est1", "01:30")]


def test_daylight_saving_new_york_spring_forward(api_client, db, template):
    # 2026-03-08 02:00 EST -> 03:00 EDT
    seed(db, template, "nyc-0159-0001", utc(2026, 3, 8, 6, 59), "America/New_York")
    seed(db, template, "nyc-0300-0001", utc(2026, 3, 8, 7, 0), "America/New_York", foods=["tea"])
    assert [(m["record_id"], m["local_time"]) for m in day(history(api_client), "2026-03-08")["meals"]] == [
        ("nyc-0159-0001", "01:59"), ("nyc-0300-0001", "03:00")]


def test_asia_hebron_winter_and_summer_offsets(api_client, db, template):
    seed(db, template, "heb-winter-01", utc(2026, 1, 15, 22, 30))                    # +02:00 -> 00:30 Jan 16
    seed(db, template, "heb-summer-01", utc(2026, 7, 15, 21, 30), foods=["tea"])    # +03:00 -> 00:30 Jul 16
    body = history(api_client)
    assert day(body, "2026-01-16")["meals"][0]["local_time"] == "00:30"
    assert day(body, "2026-07-16")["meals"][0]["local_time"] == "00:30"


# ================================================================ legacy meals
def test_legacy_meal_without_offset_is_undated_never_guessed(api_client, db, template):
    db._store[("users", "p1")]["timeZone"] = "Asia/Hebron"
    seed(db, template, "legacy-utc-01", utc(2026, 12, 9, 22, 30), legacy=True)
    body = history(api_client)
    assert body["days"] == []
    m = body["undated_meals"][0]
    assert (m["record_id"], m["local_date"], m["local_time"], m["local_date_basis"]) == (
        "legacy-utc-01", None, None, "unknown")
    assert (m["time_zone"], m["time_zone_source"]) == (None, "zone_unknown")


def test_legacy_meal_with_original_offset_uses_it_without_a_zone(api_client, db, template):
    tz_m5 = timezone(timedelta(hours=-5))
    seed(db, template, "legacy-off-01", datetime(2026, 12, 9, 23, 30, tzinfo=tz_m5), legacy=True)  # 04:30Z Dec 10
    m = day(history(api_client), "2026-12-09")["meals"][0]
    assert (m["local_date_basis"], m["local_time"], m["time_zone"], m["time_zone_source"]) == (
        "original_offset", "23:30", None, "zone_unknown")
    assert m["confirmation"]["eaten_at"] == "2026-12-09T23:30:00-05:00"       # stored text unchanged


def test_new_and_legacy_meals_together(api_client, db, template):
    seed(db, template, "new-meal-0001", utc(2026, 12, 10, 6))
    seed(db, template, "legacy-utc-01", utc(2026, 12, 10, 7), legacy=True, foods=["tea"])
    body = history(api_client)
    assert ids(day(body, "2026-12-10")["meals"]) == ["new-meal-0001"]
    assert ids(body["undated_meals"]) == ["legacy-utc-01"]


# ================================================================ revisions and duplicates
def test_a_reconfirmed_meal_is_counted_once_with_its_latest_revision(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z", device_time_zone="Asia/Hebron")
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z", meal_type="breakfast", device_time_zone="Europe/Rome")
    confirm(api_client, eaten_at="2026-12-11T06:00:00Z", meal_type="snack")
    body = history(api_client)
    meals = [m for d in body["days"] for m in d["meals"]] + body["undated_meals"]
    assert len(meals) == 1
    m = meals[0]
    assert (m["revision"], m["confirmation"]["meal_type"], m["time_zone"]) == (3, "snack", "Asia/Hebron")


def test_possible_duplicates_are_flagged_not_removed(api_client, db, template):
    seed(db, template, "upload-a-0001", utc(2026, 12, 10, 12, 0))
    seed(db, template, "upload-b-0001", utc(2026, 12, 10, 12, 20))       # same foods, 20 min later
    seed(db, template, "upload-c-0001", utc(2026, 12, 10, 13, 10))       # 50 min after b: chained
    seed(db, template, "later-meal-01", utc(2026, 12, 10, 16, 0))        # same foods, hours later: a new meal
    seed(db, template, "other-food-01", utc(2026, 12, 10, 12, 5), foods=["tea"])
    body = history(api_client)
    assert len(day(body, "2026-12-10")["meals"]) == 5                    # nothing removed or merged
    assert body["possible_duplicates"] == [{"record_ids": ["upload-a-0001", "upload-b-0001", "upload-c-0001"],
                                            "rule": "same_foods_within_window", "window_minutes": 60}]
    flags = {m["record_id"]: m["possible_duplicate_of"] for m in day(body, "2026-12-10")["meals"]}
    assert flags["upload-a-0001"] == ["upload-b-0001", "upload-c-0001"]
    assert flags["later-meal-01"] == [] and flags["other-food-01"] == []
    assert DUPLICATE_WINDOW == timedelta(minutes=60)


def test_duplicates_across_local_midnight_are_still_flagged(api_client, db, template):
    seed(db, template, "upload-a-0001", utc(2026, 12, 9, 21, 50))        # 23:50 Dec 9 Hebron
    seed(db, template, "upload-b-0001", utc(2026, 12, 9, 22, 10))        # 00:10 Dec 10 Hebron
    assert history(api_client)["possible_duplicates"][0]["record_ids"] == ["upload-a-0001", "upload-b-0001"]


# ================================================================ nutrition stays as stored
def test_missing_nutrition_stays_missing(api_client, db):
    submit(api_client)
    stored_c = confirm(api_client).json()["confirmation"]
    m = history(api_client)["days"][0]["meals"][0]
    assert m["confirmation"] == stored_c                                   # the meal exactly as confirmed
    totals = m["confirmation"]["totals"]
    assert totals["status"] == "partial"
    assert any(n["amount"] is None or n["complete"] is False for n in totals["nutrients"].values())
    unknown = next(c for c in m["confirmation"]["components"] if c["nutrition_match"]["status"] == "unknown")
    assert all(v["amount"] is None for v in unknown["nutrients"].values()) and unknown["contributes_to_totals"] is False


def test_no_day_totals_and_no_empty_days(api_client, db, template):
    seed(db, template, "meal-dec-0001", utc(2026, 12, 1, 8))
    seed(db, template, "meal-dec-0005", utc(2026, 12, 5, 8))
    body = history(api_client)
    assert [d["local_date"] for d in body["days"]] == ["2026-12-05", "2026-12-01"]   # Dec 2-4 not invented
    assert set(body["days"][0]) == {"local_date", "all_records_retrieved", "meals"}     # no totals (D2)


# ================================================================ window and completeness
def test_coverage_rule_boundaries():
    d = date(2026, 12, 10)
    now = utc(2026, 12, 20)
    assert _covers(d, since=None, now=now, oldest_if_cut=None)
    assert _covers(d, since=utc(2026, 12, 9, 10), now=now, oldest_if_cut=None)          # D 00:00Z - 14 h
    assert not _covers(d, since=utc(2026, 12, 9, 10, 0, 1), now=now, oldest_if_cut=None)
    assert _covers(d, since=None, now=utc(2026, 12, 11, 12), oldest_if_cut=None)         # D+1 00:00Z + 12 h
    assert not _covers(d, since=None, now=utc(2026, 12, 11, 11, 59), oldest_if_cut=None)
    assert _covers(d, since=None, now=now, oldest_if_cut=utc(2026, 12, 9, 9, 59))
    assert not _covers(d, since=None, now=now, oldest_if_cut=utc(2026, 12, 9, 10))


def test_days_at_the_window_edges_are_marked_incomplete(api_client, db, template):
    for i, d in enumerate([5, 7, 9, 11]):
        seed(db, template, f"meal-dec-{d:04d}", utc(2026, 12, d, 8), foods=[f"food{i}"])
    since = int(utc(2026, 12, 7, 0).timestamp())
    body = history(api_client, since=since)
    flags = {x["local_date"]: x["all_records_retrieved"] for x in body["days"]}
    # Dec 5 is outside; Dec 7 may have started before 'since'; Dec 11 is still going on at NOW (Dec 11 12:00Z)
    assert flags == {"2026-12-07": False, "2026-12-09": True, "2026-12-11": False}
    assert body["limit_reached"] is False and body["since"].startswith("2026-12-07T00:00:00")


def test_limit_reached_marks_the_cut_day(api_client, db, template):
    for i, d in enumerate([3, 5, 7, 9]):
        seed(db, template, f"meal-dec-{d:04d}", utc(2026, 12, d, 8), foods=[f"food{i}"])
    body = history(api_client, limit=3)
    assert body["limit_reached"] is True and body["record_limit"] == 3
    flags = {x["local_date"]: x["all_records_retrieved"] for x in body["days"]}
    assert flags == {"2026-12-05": False, "2026-12-07": True, "2026-12-09": True}


def test_ordering(api_client, db, template):
    seed(db, template, "b-later-0001", utc(2026, 12, 10, 12), foods=["tea"])
    seed(db, template, "a-early-0001", utc(2026, 12, 10, 6))
    seed(db, template, "c-prevday-01", utc(2026, 12, 9, 6), foods=["dates"])
    body = history(api_client)
    assert [d["local_date"] for d in body["days"]] == ["2026-12-10", "2026-12-09"]       # newest day first
    assert ids(body["days"][0]["meals"]) == ["a-early-0001", "b-later-0001"]             # oldest first in a day


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 2001}, {"since": -1}])
def test_bad_parameters(api_client, params):
    assert api_client.get(URL, headers=PAT, params=params).status_code == 422


# ================================================================ read only, data issues, failures
def test_history_never_writes(api_client, db, template):
    seed(db, template, "meal-0001-aaaa", utc(2026, 12, 10, 8))
    seed(db, template, "legacy-0001-aa", utc(2026, 12, 10, 9), legacy=True, foods=["tea"])
    before = repr(sorted(db._store.items(), key=lambda kv: kv[0]))
    history(api_client)
    history(api_client, since=0, limit=1)
    assert repr(sorted(db._store.items(), key=lambda kv: kv[0])) == before


def test_mismatched_indexed_time_is_flagged_and_kept(api_client, db, template):
    seed(db, template, "mismatch-0001", utc(2026, 12, 10, 8))
    db._store[("patients", "p1", "mealAnalyses", "mismatch-0001")]["confirmedEatenAt"] = utc(2026, 12, 10, 9)
    m = history(api_client)["days"][0]["meals"][0]
    assert m["data_issues"] == ["eaten_at_mismatch"] and m["eaten_at_utc"].startswith("2026-12-10T08:00:00")


def test_firestore_failure_is_503(api_client, monkeypatch):
    def down(self, *a, **k):
        raise ServiceUnavailable("down")

    monkeypatch.setattr(MealAnalysisRepository, "eaten_at_documents", down)
    assert api_client.get(URL, headers=PAT).status_code == 503


def test_existing_endpoints_unchanged_by_the_refactor(api_client, db, template):
    seed(db, template, "meal-0001-aaaa", utc(2026, 12, 10, 8))
    seed(db, template, "odd-record-01", utc(2026, 12, 10, 9), status="pending_review", foods=["tea"])
    assert [m["id"] for m in api_client.get("/api/v1/patients/1/meals", headers=DOC).json()] == ["meal-0001-aaaa"]
