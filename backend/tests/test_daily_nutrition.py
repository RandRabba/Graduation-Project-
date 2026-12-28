"""D2: GET /meals/daily-nutrition, the consumed nutrition context of one local day.

SYNTHETIC ONLY: mocked Firestore and tokens, fake Claude, generated images, made-up nutrient amounts and SYNTHETIC
test targets injected through a test-only target source. No real patient data, no real targets.
"""
from datetime import date, datetime, timedelta, timezone

import pytest
from google.api_core.exceptions import ServiceUnavailable
from pydantic import ValidationError

from app.api.v1 import meal_analyses as api
from app.main import app
from app.repositories.meal_analysis_repository import MealAnalysisRepository
from app.schemas.daily_nutrition import DAILY_NUTRIENTS, DailyNutrientTarget, DailyNutritionTargets
from app.services.meal_analysis.daily_nutrition import NO_APPROVED_SOURCE, NoApprovedDailyTargetSource
from tests.conftest import auth
from tests.test_meal_analyses_api import (DOC, NOW, PAT, PAT2, api_client, bahrain, claude,  # noqa: F401
                                          confirm, submit)
from tests.test_meal_history import seed, template, utc  # noqa: F401

URL = "/api/v1/meals/daily-nutrition"
CARE, GHOST = auth("caregiver-token"), auth("ghost-token")
UNITS = {"energy_kcal": "kcal", "carbohydrate_g": "g", "protein_g": "g", "fat_g": "g", "fiber_g": "g"}
D9 = "2026-12-09"                       # fully in the past at NOW (2026-12-11 12:00 UTC) in every zone


def values(**v):
    """Meal totals: nutrient -> amount (complete), (amount, False) = partial total, None = missing."""
    return v


def meal(db, template, rid, eaten_at, nutrients, zone="Asia/Hebron", *, uid="p1", unidentified=(), foods=None,
         **kw):
    doc = seed(db, template, rid, eaten_at, zone, uid=uid, foods=foods or [rid], **kw)
    totals = {}
    for k in ("energy_kcal", "carbohydrate_g", "sugars_g", "fiber_g", "protein_g", "fat_g", "sodium_mg"):
        v = nutrients.get(k)
        amount, complete = (v if isinstance(v, tuple) else (v, v is not None))
        totals[k] = {"amount": amount, "unit": None if amount is None else UNITS.get(k, "mg" if k == "sodium_mg"
                                                                                       else "g"),
                     "complete": complete, "components_included": 1 if amount is not None else 0,
                     "missing_from": [] if complete else ["u1"]}
    c = doc["confirmation"]
    c["totals"] = {"status": "complete" if all(t["complete"] for t in totals.values()) else "partial",
                   "components_counted": len(c["components"]), "components_total": len(c["components"]),
                   "nutrients": totals, "note": "SYNTHETIC"}
    doc["aiResult"]["unidentified_items"] = list(unidentified)
    return doc


FULL = dict(energy_kcal=500.0, carbohydrate_g=60.0, protein_g=20.0, fat_g=15.0, fiber_g=6.0, sugars_g=5.0,
            sodium_mg=300.0)


def nutrition(client, d=D9, headers=PAT):
    r = client.get(URL, headers=headers, params={"date": d})
    assert r.status_code == 200, r.text
    return r.json()


class FixedTargets:
    def __init__(self, targets, reason=None):
        self.targets, self.reason, self.calls = targets, reason, []

    def targets_for(self, patient_uid, local_date):
        self.calls.append((patient_uid, local_date))
        return self.targets, self.reason


def synthetic_targets(uid="p1", **nutrients):
    return DailyNutritionTargets(
        patient_uid=uid, status="synthetic_test",
        provenance={"supplier_role": "test", "supplier_id": "test-d2", "source": "SYNTHETIC daily targets for D2"},
        nutrients={k: DailyNutrientTarget(unit=UNITS[k], **v) for k, v in nutrients.items()})


@pytest.fixture
def use_targets():
    def install(source):
        app.dependency_overrides[api.get_daily_target_source] = lambda: source
        return source
    return install


# ================================================================ authorization and input
@pytest.mark.parametrize("headers, code", [({}, 401), ({"Authorization": "Bearer nope"}, 401), (DOC, 403),
                                           (CARE, 403), (GHOST, 403)])
def test_patients_only(api_client, headers, code):
    assert api_client.get(URL, headers=headers, params={"date": D9}).status_code == code


@pytest.mark.parametrize("params", [{}, {"date": "09/12/2026"}, {"date": "2026-13-01"}, {"date": "today"}])
def test_a_valid_local_date_is_required(api_client, params):
    assert api_client.get(URL, headers=PAT, params=params).status_code == 422


def test_only_the_patients_own_meals_count(api_client, db, template):
    meal(db, template, "p1-lunch-0001", utc(2026, 12, 9, 10), FULL)
    meal(db, template, "p2-lunch-0001", utc(2026, 12, 9, 11), FULL, uid="p2")
    assert nutrition(api_client)["meal_record_ids"] == ["p1-lunch-0001"]
    assert nutrition(api_client, headers=PAT2)["meal_record_ids"] == ["p2-lunch-0001"]


# ================================================================ consumed values
def test_a_complete_day_keeps_each_nutrient_separate(api_client, db, template):
    meal(db, template, "breakfast-001", utc(2026, 12, 9, 6), FULL)
    meal(db, template, "dinner-00001", utc(2026, 12, 9, 17), dict(FULL, energy_kcal=700.0, carbohydrate_g=90.5,
                                                                  protein_g=35.0, fat_g=25.25, fiber_g=4.0))
    body = nutrition(api_client)
    assert body["records_status"] == "complete" and body["records_uncertainties"] == []
    got = {k: (v["status"], v["known_amount"], v["unit"]) for k, v in body["consumed"].items()}
    assert got == {"energy_kcal": ("complete", 1200.0, "kcal"), "carbohydrate_g": ("complete", 150.5, "g"),
                   "protein_g": ("complete", 55.0, "g"), "fat_g": ("complete", 40.25, "g"),
                   "fiber_g": ("complete", 10.0, "g")}
    assert set(body["consumed"]) == set(DAILY_NUTRIENTS)                 # sugars / sodium are not D2 nutrients
    assert body["scope"] == "recorded_confirmed_meals_only"


def test_a_missing_value_is_never_zero(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), dict(FULL, fat_g=None))
    meal(db, template, "dinner-00001", utc(2026, 12, 9, 17), dict(FULL, fat_g=None, fiber_g=None))
    meal(db, template, "snack-000001", utc(2026, 12, 9, 13), dict(FULL, fiber_g=None))
    c = nutrition(api_client)["consumed"]
    assert c["fat_g"] == {"status": "partial", "known_amount": 15.0, "unit": "g",
                          "meals_with_complete_value": ["snack-000001"], "meals_with_partial_value": [],
                          "meals_without_value": ["lunch-000001", "dinner-00001"], "from_estimated_portions": True}
    assert c["fiber_g"]["status"] == "partial" and c["fiber_g"]["known_amount"] == 6.0
    assert c["energy_kcal"]["status"] == "complete"


def test_a_nutrient_missing_in_every_meal_is_unknown_not_zero(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), dict(FULL, fiber_g=None))
    f = nutrition(api_client)["consumed"]["fiber_g"]
    assert (f["status"], f["known_amount"], f["from_estimated_portions"]) == ("unknown", None, False)


def test_values_in_an_unexpected_unit_are_never_added(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    doc = meal(db, template, "dinner-000001", utc(2026, 12, 9, 16), FULL, foods=["other"])
    doc["confirmation"]["totals"]["nutrients"]["energy_kcal"]["unit"] = "kJ"
    e = nutrition(api_client)["consumed"]["energy_kcal"]
    assert (e["status"], e["known_amount"], e["unit"]) == ("unknown", None, "kcal")
    assert sorted(e["meals_without_value"]) == ["dinner-000001", "lunch-000001"]


def test_a_meal_with_a_partial_total_makes_the_day_partial(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), dict(FULL, carbohydrate_g=(40.0, False)))
    c = nutrition(api_client)["consumed"]["carbohydrate_g"]
    assert (c["status"], c["known_amount"], c["meals_with_partial_value"]) == ("partial", 40.0, ["lunch-000001"])


def test_unidentified_items_make_the_values_partial(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL, unidentified=["a sauce in a bowl"])
    body = nutrition(api_client)
    assert body["meals_with_unidentified_items"] == ["lunch-000001"]
    assert all(v["status"] == "partial" for v in body["consumed"].values())


def test_a_day_without_recorded_meals_is_unknown_not_zero_and_not_skipped(api_client, db, template):
    meal(db, template, "other-day-001", utc(2026, 12, 7, 10), FULL)
    body = nutrition(api_client)
    assert body["meal_record_ids"] == [] and "no_recorded_meals" in body["records_uncertainties"]
    assert all((v["status"], v["known_amount"]) == ("unknown", None) for v in body["consumed"].values())
    assert "skip" not in str(body).lower()


# ================================================================ which meals count
def test_pending_processing_and_discarded_meals_do_not_count(api_client, db, template):
    meal(db, template, "eaten-000001", utc(2026, 12, 9, 10), FULL)
    submit(api_client, rid="pending-0001")
    db.put("patients", "p1", "mealAnalyses", "processing-01",
           {"status": "processing", "patientUid": "p1", "createdAt": NOW, "updatedAt": NOW})
    submit(api_client, rid="discarded-01")
    confirm(api_client, rid="discarded-01", eaten_at="2026-12-09T09:00:00Z", device_time_zone="Asia/Hebron")
    api_client.post("/api/v1/meals/analyses/discarded-01/discard", headers=PAT)
    body = nutrition(api_client)
    assert body["meal_record_ids"] == ["eaten-000001"] and body["consumed"]["energy_kcal"]["known_amount"] == 500.0


def test_a_reconfirmed_meal_counts_once(api_client, db):
    submit(api_client)
    for meal_type in ("lunch", "dinner", "snack"):
        assert confirm(api_client, eaten_at="2026-12-09T10:00:00Z", meal_type=meal_type,
                       device_time_zone="Asia/Hebron").status_code == 200
    body = nutrition(api_client)
    assert len(body["meal_record_ids"]) == 1


def test_meals_go_to_the_day_of_their_own_zone(api_client, db, template):
    db._store[("users", "p1")]["timeZone"] = "Asia/Tokyo"                # today's zone must not matter
    meal(db, template, "hebron-0030-1", utc(2026, 12, 8, 22, 30), FULL, "Asia/Hebron")       # 00:30 Dec 9
    meal(db, template, "nyc-1730-0001", utc(2026, 12, 8, 22, 30), FULL, "America/New_York")  # 17:30 Dec 8
    meal(db, template, "rome-2330-001", utc(2026, 12, 9, 22, 30), FULL, "Europe/Rome")       # 23:30 Dec 9
    assert nutrition(api_client)["meal_record_ids"] == ["hebron-0030-1", "rome-2330-001"]
    assert nutrition(api_client, "2026-12-08")["meal_record_ids"] == ["nyc-1730-0001"]


def test_a_25_hour_day_in_new_york(api_client, db, template):
    for i, h in enumerate((4, 5, 6)):                                     # 00:30 EDT, 01:30 EDT, 01:30 EST
        meal(db, template, f"nyc-nov1-000{i}", utc(2026, 11, 1, h, 30), FULL, "America/New_York")
    assert len(nutrition(api_client, "2026-11-01")["meal_record_ids"]) == 3
    assert nutrition(api_client, "2026-10-31")["meal_record_ids"] == []


# ================================================================ uncertainty of the records
def test_an_undated_legacy_meal_near_the_day_makes_it_incomplete(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    meal(db, template, "legacy-utc-01", utc(2026, 12, 9, 20), FULL, legacy=True)
    body = nutrition(api_client)
    assert body["undated_meals_possibly_on_this_day"] == ["legacy-utc-01"]
    assert body["meal_record_ids"] == ["lunch-000001"] and body["records_status"] == "incomplete"
    assert body["consumed"]["energy_kcal"] == dict(body["consumed"]["energy_kcal"], status="partial",
                                                   known_amount=500.0)


def test_a_legacy_meal_with_its_original_offset_is_on_its_day(api_client, db, template):
    meal(db, template, "legacy-off-01", datetime(2026, 12, 9, 12, 0, tzinfo=timezone(timedelta(hours=3))), FULL,
         legacy=True)
    body = nutrition(api_client)
    assert body["meal_record_ids"] == ["legacy-off-01"] and body["records_status"] == "complete"


def test_possible_duplicates_are_counted_but_block_completeness(api_client, db, template):
    meal(db, template, "upload-a-0001", utc(2026, 12, 9, 10), FULL, foods=["same"])
    meal(db, template, "upload-b-0001", utc(2026, 12, 9, 10, 15), FULL, foods=["same"])
    body = nutrition(api_client)
    assert body["possible_duplicates"] == [["upload-a-0001", "upload-b-0001"]]
    assert body["consumed"]["energy_kcal"]["known_amount"] == 1000.0           # nothing removed
    assert body["consumed"]["energy_kcal"]["status"] == "partial"
    assert "possible_duplicates" in body["records_uncertainties"]


def test_a_day_still_going_on_somewhere_is_incomplete(api_client, db, template):
    meal(db, template, "today-lunch-1", utc(2026, 12, 11, 10), FULL)           # NOW = Dec 11 12:00 UTC
    body = nutrition(api_client, "2026-12-11")
    assert "records_not_fully_retrieved" in body["records_uncertainties"]
    assert body["consumed"]["energy_kcal"]["status"] == "partial"


def test_an_unreadable_record_in_the_span_is_reported(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    meal(db, template, "broken-00001", utc(2026, 12, 9, 12), FULL, zone="EST")   # unreadable snapshot
    meal(db, template, "broken-later1", utc(2026, 12, 11, 8), FULL, zone="EST")  # another day: not this one
    body = nutrition(api_client)
    assert body["excluded_records"] == ["broken-00001"] and body["records_status"] == "incomplete"


def test_a_meal_data_issue_makes_the_day_incomplete(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    db._store[("patients", "p1", "mealAnalyses", "lunch-000001")]["confirmedEatenAt"] = utc(2026, 12, 9, 11)
    assert "meal_data_issues" in nutrition(api_client)["records_uncertainties"]


# ================================================================ portions
def test_portions_are_counted_by_source_and_none_is_measured(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at="2026-12-09T10:00:00Z", device_time_zone="Asia/Hebron",
            components=[{"action": "correct", "component_id": "c2", "portion_amount": 50, "portion_unit": "g"}])
    body = nutrition(api_client)
    p = body["portion_sources"]
    assert p["measured"] == 0 and p["user_entered"] == 1 and p["ai_visual_estimate"] >= 1
    assert all(v["from_estimated_portions"] for v in body["consumed"].values() if v["known_amount"] is not None)


# ================================================================ targets and remaining
def test_production_has_no_target_source_and_computes_no_remaining(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    assert isinstance(api.get_daily_target_source(), NoApprovedDailyTargetSource)
    body = nutrition(api_client)
    assert (body["targets_status"], body["targets_reason"], body["targets_data_use"]) == (
        "not_available", NO_APPROVED_SOURCE, None)
    for r in body["remaining"].values():
        assert r == {"status": "not_computed", "reasons": [NO_APPROVED_SOURCE], "target": None,
                     "minimum_minus_consumed": None, "maximum_minus_consumed": None, "is_estimate": True}


def test_remaining_with_synthetic_targets_and_a_complete_day(api_client, db, template, use_targets):
    meal(db, template, "breakfast-001", utc(2026, 12, 9, 6), FULL)
    meal(db, template, "dinner-00001", utc(2026, 12, 9, 17), dict(FULL, carbohydrate_g=90.0, energy_kcal=1000.0))
    src = use_targets(FixedTargets(synthetic_targets(carbohydrate_g={"minimum": 130, "maximum": 200},
                                                     energy_kcal={"maximum": 1400},
                                                     fiber_g={"minimum": 25})))
    body = nutrition(api_client)
    assert src.calls == [("p1", date(2026, 12, 9))]
    assert (body["targets_status"], body["targets_data_use"]) == ("available", "synthetic_test")
    r = body["remaining"]
    assert (r["carbohydrate_g"]["status"], r["carbohydrate_g"]["minimum_minus_consumed"],
            r["carbohydrate_g"]["maximum_minus_consumed"]) == ("computed", -20.0, 50.0)    # consumed 150 g
    assert (r["energy_kcal"]["minimum_minus_consumed"], r["energy_kcal"]["maximum_minus_consumed"]) == (None, -100.0)
    assert r["fiber_g"]["minimum_minus_consumed"] == 13.0                                     # consumed 12 g
    assert r["protein_g"] == {"status": "not_computed", "reasons": ["no_target_for_this_nutrient"], "target": None,
                              "minimum_minus_consumed": None, "maximum_minus_consumed": None, "is_estimate": True}
    assert all(x["is_estimate"] for x in r.values())


def test_no_remaining_when_the_consumed_value_is_not_complete(api_client, db, template, use_targets):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), dict(FULL, carbohydrate_g=None))
    use_targets(FixedTargets(synthetic_targets(carbohydrate_g={"maximum": 200}, energy_kcal={"maximum": 1400})))
    r = nutrition(api_client)["remaining"]
    assert (r["carbohydrate_g"]["status"], r["carbohydrate_g"]["reasons"]) == ("not_computed", ["consumed_unknown"])
    assert r["energy_kcal"]["status"] == "computed"


def test_no_remaining_on_an_uncertain_day(api_client, db, template, use_targets):
    meal(db, template, "upload-a-0001", utc(2026, 12, 9, 10), FULL, foods=["same"])
    meal(db, template, "upload-b-0001", utc(2026, 12, 9, 10, 15), FULL, foods=["same"])
    use_targets(FixedTargets(synthetic_targets(energy_kcal={"maximum": 1400})))
    assert nutrition(api_client)["remaining"]["energy_kcal"]["reasons"] == ["consumed_partial"]


def test_no_remaining_without_recorded_meals(api_client, db, use_targets):
    use_targets(FixedTargets(synthetic_targets(energy_kcal={"maximum": 1400})))
    assert nutrition(api_client)["remaining"]["energy_kcal"]["reasons"] == ["consumed_unknown"]


def test_targets_of_another_patient_are_never_used(api_client, db, template, use_targets):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    use_targets(FixedTargets(synthetic_targets(uid="p2", energy_kcal={"maximum": 1400})))
    body = nutrition(api_client)
    assert (body["targets_status"], body["targets_reason"]) == ("not_available", "targets_belong_to_another_patient")
    assert body["remaining"]["energy_kcal"]["status"] == "not_computed"


def test_a_failing_target_source_means_no_targets(api_client, db, template, use_targets):
    class Broken:
        def targets_for(self, uid, d):
            raise RuntimeError("down")

    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    use_targets(Broken())
    body = nutrition(api_client)
    assert (body["targets_status"], body["targets_reason"]) == ("not_available", "target_source_error")


@pytest.mark.parametrize("bad", [
    dict(status="synthetic_test", provenance={"supplier_role": "test", "supplier_id": "test-x", "source": "made up"}),
    dict(status="clinician_provided", provenance={"supplier_role": "test", "supplier_id": "t", "source": "SYNTHETIC"}),
    dict(status="synthetic_test", provenance={"supplier_role": "clinician", "supplier_id": "d", "source": "SYNTHETIC"}),
])
def test_target_provenance_must_be_honest(bad):
    with pytest.raises(ValidationError):
        DailyNutritionTargets(patient_uid="p1", nutrients={}, **bad)


@pytest.mark.parametrize("target", [{"unit": "g"}, {"minimum": 0, "unit": "g"}, {"maximum": -5, "unit": "g"},
                                    {"minimum": 200, "maximum": 100, "unit": "g"}, {"maximum": 50, "unit": "mg"},
                                    {"maximum": float("nan"), "unit": "g"}])
def test_invalid_targets_are_rejected(target):
    with pytest.raises(ValidationError):
        DailyNutrientTarget(**target)


def test_a_target_in_the_wrong_unit_is_rejected():
    with pytest.raises(ValidationError):
        DailyNutritionTargets(patient_uid="p1", status="synthetic_test",
                              provenance={"supplier_role": "test", "supplier_id": "test-x", "source": "SYNTHETIC"},
                              nutrients={"energy_kcal": {"maximum": 100, "unit": "g"}})


# ================================================================ read only and failures
def test_daily_nutrition_never_writes(api_client, db, template, use_targets):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL)
    meal(db, template, "legacy-utc-01", utc(2026, 12, 9, 20), FULL, legacy=True)
    use_targets(FixedTargets(synthetic_targets(energy_kcal={"maximum": 1400})))
    before = repr(sorted(db._store.items(), key=lambda kv: kv[0]))
    for d in (D9, "2026-12-10", "2026-12-11", "2020-01-01"):
        nutrition(api_client, d)
    assert repr(sorted(db._store.items(), key=lambda kv: kv[0])) == before


def test_firestore_failure_is_503(api_client, monkeypatch):
    def down(self, *a, **k):
        raise ServiceUnavailable("down")

    monkeypatch.setattr(MealAnalysisRepository, "eaten_at_documents", down)
    assert api_client.get(URL, headers=PAT, params={"date": D9}).status_code == 503


def test_history_now_reports_unidentified_items(api_client, db, template):
    meal(db, template, "lunch-000001", utc(2026, 12, 9, 10), FULL, unidentified=["a sauce in a bowl"])
    m = api_client.get("/api/v1/meals/history", headers=PAT).json()["days"][0]["meals"][0]
    assert m["unidentified_items"] == ["a sauce in a bowl"]
