"""GMP patient information (Phase 10B): allergies, dietary restrictions, sex, height / weight, diabetes-type sources
and clinician-entered NUTRITION targets - storage with provenance, authorization, lifecycle and what the GMP
patient-data bundle actually serialises.

SYNTHETIC data only, on the in-memory FakeFirestore (NOT real Firestore - the real queries are covered by the opt-in
emulator tests in test_gmp_data_firestore.py). The repositories, services, routes and the bundle endpoint are the
real code; only the link lookup (a collection-group query the fake lacks) is replaced.
"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from pydantic import SecretStr

from app.api.v1 import gmp_data
from app.api.v1 import patient_info as api
from app.auth import service_assertions as sa
from app.core.config import settings
from app.main import app
from app.repositories import patient_info_repository
from app.repositories.gmp_data_repository import GmpDataRepository
from app.services import gmp_patient_data as gpd
from tests.conftest import T0, auth
from tests.test_gmp_data import SECRET

NOW = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
ME = "/api/v1/me"
P1 = "/api/v1/patients/1"               # doc1's (and, below, doc2's) patient number 1 = p1
BUNDLE = "/api/v1/gmp/patient-data-bundle"
GOLDEN_COMPLETE = Path(__file__).parent / "fixtures" / "gmp" / "patient_data_bundle_complete_golden.json"


def assertion(sub, purpose="gmp.patient_bundle"):
    """A single-use service assertion with a unique id (several bundle requests per test are expected)."""
    t = int(datetime.now(timezone.utc).timestamp())
    return jwt.encode({"iss": sa.GMP, "aud": sa.SYSTEM, "sub": sub, "purpose": purpose, "iat": t, "exp": t + 60,
                       "jti": f"jti-{uuid.uuid4().hex}"}, SECRET, algorithm="HS256")


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t

    def tick(self, minutes=1):
        self.t += timedelta(minutes=minutes)


class LinkedRepo(GmpDataRepository):
    """The real repository on the fake; only the collection-group link query is replaced."""
    def linked_doctors(self, patient_uid):
        return sorted(d for d in ("doc1", "doc2") if self._db.collection("doctors").document(d)
                      .collection("patients").document(patient_uid).get().exists)


@pytest.fixture
def env(client, db, monkeypatch):
    monkeypatch.setattr(patient_info_repository, "run_transaction", lambda d, work: work(d.transaction()))
    monkeypatch.setattr(settings, "GMP_SERVICE_SECRET", SecretStr(SECRET))
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", [])
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL", False)
    monkeypatch.setattr(settings, "GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES", False)
    monkeypatch.setattr(settings, "GMP_ACCEPT_UNREVIEWED_PATIENT_RESTRICTIONS", False)
    db.put("doctors", "doc2", {"lastSeq": 1})
    db.put("doctors", "doc2", "patients", "p1", {"patientUid": "p1", "linkedAt": T0, "seq": 1})
    clock = Clock()
    app.dependency_overrides[api.get_now] = clock
    app.dependency_overrides[api.get_context_repository] = lambda: LinkedRepo(db)
    app.dependency_overrides[gmp_data.get_gmp_repository] = lambda: LinkedRepo(db)
    app.dependency_overrides[gmp_data.get_now] = clock
    client.clock = clock
    client.db = db
    return client


def bundle(c, token="patient-token", sub="p1"):
    r = c.get(BUNDLE, headers={**auth(token), "X-DMS-Service-Assertion": assertion(sub)})
    assert r.status_code == 200, r.text
    return r.json()


TARGETS = {
    "daily": {"energy_kcal": {"minimum": 1500, "maximum": 1900, "unit": "kcal"},
              "carbohydrate_g": {"minimum": 150, "maximum": 220, "unit": "g"}},
    "per_slot": {"breakfast": {"energy_kcal": {"minimum": 300, "maximum": 500, "unit": "kcal"}},
                 "lunch": {"energy_kcal": {"minimum": 450, "maximum": 700, "unit": "kcal"},
                           "carbohydrate_g": {"maximum": 80, "unit": "g"}},
                 "dinner": {"energy_kcal": {"minimum": 400, "maximum": 650, "unit": "kcal"},
                            "fiber_g": {"minimum": 5, "unit": "g"}},
                 "snack_1": {"energy_kcal": {"maximum": 250, "unit": "kcal"}}},
    "effective_from": "2026-12-20", "notes": "SYNTHETIC test targets - not clinical values"}


# ------------------------------------------------------------------------------------------------ allergies
def test_known_allergies_are_stored_with_provenance_and_unreviewed_ones_are_not_sent_as_confirmed(env):
    body = {"allergens": [{"code": "peanuts", "details": "SYNTHETIC: hives"}, {"code": "milk"}]}
    r = env.put(f"{ME}/patient-info/allergies", json=body, headers=auth("patient-token"))
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["supplied_by_uid"] == "p1" and rec["supplied_by_role"] == "patient"
    assert rec["review_status"] == "patient_reported" and rec["reviewed_by_uid"] is None
    assert rec["data"]["allergens"][0]["details"] == "SYNTHETIC: hives"
    a = bundle(env)["allergies"]
    assert a == {"status": "unknown", "source": "patient_reported_unreviewed", "confirmed_none": False,
                 "allergens": []}                                               # never silently "approved"


def test_unreviewed_patient_allergies_are_used_only_when_explicitly_accepted(env, monkeypatch):
    env.put(f"{ME}/patient-info/allergies", json={"allergens": [{"code": "sesame"}]}, headers=auth("patient-token"))
    monkeypatch.setattr(settings, "GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES", True)
    assert bundle(env)["allergies"] == {"status": "provided", "source": "patient_reported", "confirmed_none": False,
                                        "allergens": ["sesame"]}


def test_confirmed_absence_after_clinician_review(env):
    r = env.put(f"{ME}/patient-info/allergies", json={"confirmed_none": True}, headers=auth("patient-token"))
    supplied_at = r.json()["supplied_at"]
    env.clock.tick()
    rv = env.post(f"{P1}/patient-info/allergies/review", json={"supplied_at": supplied_at},
                  headers=auth("doctor-token"))
    assert rv.status_code == 200, rv.text
    assert rv.json()["review_status"] == "clinician_reviewed" and rv.json()["reviewed_by_uid"] == "doc1"
    assert rv.json()["supplied_by_uid"] == "p1"                                # the original author is kept
    assert bundle(env)["allergies"] == {"status": "provided", "source": "clinician_reviewed",
                                        "confirmed_none": True, "allergens": []}
    history = patient_info_repository.PatientInfoRepository(env.db).history("p1")
    assert [h["review_status"] for h in history] == ["patient_reported", "clinician_reviewed"]


def test_an_empty_list_is_not_no_allergies_and_missing_stays_not_collected(env):
    for body in ({}, {"allergens": []}, {"confirmed_none": True, "allergens": [{"code": "eggs"}]},
                 {"allergens": [{"code": "kiwi"}]}, {"allergens": [{"code": "eggs"}, {"code": "eggs"}]}):
        r = env.put(f"{ME}/patient-info/allergies", json=body, headers=auth("patient-token"))
        assert r.status_code == 422, body
    assert bundle(env)["allergies"]["status"] == "not_collected"


def test_an_allergy_outside_the_supported_groups_makes_gmp_refuse_even_when_clinician_entered(env):
    r = env.put(f"{P1}/patient-info/allergies", json={"allergens": [{"code": "fish"}], "other_allergies": ["kiwi"]},
                headers=auth("doctor-token"))
    assert r.status_code == 200 and r.json()["review_status"] == "clinician_entered"
    a = bundle(env)["allergies"]
    assert a["status"] == "unknown" and a["source"] == "allergy_outside_supported_codes"


def test_unauthorized_allergy_changes_are_refused(env):
    body = {"allergens": [{"code": "milk"}]}
    assert env.put(f"{P1}/patient-info/allergies", json=body, headers=auth("patient-token")).status_code == 403
    assert env.put(f"{ME}/patient-info/allergies", json=body, headers=auth("doctor-token")).status_code == 403
    assert env.put(f"{ME}/patient-info/allergies", json=body, headers=auth("caregiver-token")).status_code == 403
    assert env.put(f"{ME}/patient-info/allergies", json=body).status_code == 401
    env.db.put("doctors", "doc3", {"lastSeq": 0})
    assert env.put("/api/v1/patients/2/patient-info/allergies", json=body,
                   headers=auth("doctor-token")).status_code == 404               # not this doctor's patient
    forged = {**body, "supplied_by_uid": "doc1", "review_status": "clinician_reviewed"}
    assert env.put(f"{ME}/patient-info/allergies", json=forged, headers=auth("patient-token")).status_code == 422
    r = env.put(f"{ME}/patient-info/allergies", json=body, headers=auth("patient-token"))
    assert env.post(f"{P1}/patient-info/allergies/review", json={"supplied_at": r.json()["supplied_at"]},
                    headers=auth("patient-token")).status_code == 403             # a patient cannot review


def test_a_review_never_confirms_a_version_the_doctor_did_not_see(env):
    first = env.put(f"{ME}/patient-info/allergies", json={"confirmed_none": True}, headers=auth("patient-token"))
    env.clock.tick()
    env.put(f"{ME}/patient-info/allergies", json={"allergens": [{"code": "eggs"}]}, headers=auth("patient-token"))
    stale = env.post(f"{P1}/patient-info/allergies/review", json={"supplied_at": first.json()["supplied_at"]},
                     headers=auth("doctor-token"))
    assert stale.status_code == 409
    assert bundle(env)["allergies"]["source"] == "patient_reported_unreviewed"
    env.put(f"{P1}/patient-info/allergies", json={"confirmed_none": True}, headers=auth("doctor-token"))
    cur = env.get(f"{P1}/patient-info", headers=auth("doctor-token")).json()["sections"]["allergies"]
    again = env.post(f"{P1}/patient-info/allergies/review", json={"supplied_at": cur["supplied_at"]},
                     headers=auth("doctor-token"))
    assert again.status_code == 409                                             # clinician entries need no review


# ----------------------------------------------------------------------------------------- dietary restrictions
def test_patient_preferences_and_clinician_medical_restrictions(env):
    r = env.put(f"{ME}/patient-info/dietary-restrictions",
                json={"restrictions": [{"code": "vegetarian", "kind": "preference"}]}, headers=auth("patient-token"))
    assert r.status_code == 200 and r.json()["data"]["restrictions"][0]["kind"] == "preference"
    assert bundle(env)["dietary_restrictions"] == {"status": "unknown", "source": "patient_reported_unreviewed",
                                                   "items": []}
    r = env.put(f"{P1}/patient-info/dietary-restrictions",
                json={"restrictions": [{"code": "gluten_free", "kind": "medical", "details": "SYNTHETIC"},
                                       {"code": "vegetarian", "kind": "preference"}]}, headers=auth("doctor-token"))
    assert r.status_code == 200 and r.json()["supplied_by_role"] == "clinician"
    assert bundle(env)["dietary_restrictions"] == {"status": "provided", "source": "clinician_entered",
                                                   "items": ["gluten_free", "vegetarian"]}


def test_explicit_absence_missing_and_authorization_of_restrictions(env):
    assert bundle(env)["dietary_restrictions"]["status"] == "not_collected"
    assert env.put(f"{ME}/patient-info/dietary-restrictions", json={"restrictions": []},
                   headers=auth("patient-token")).status_code == 422
    assert env.put(f"{ME}/patient-info/dietary-restrictions", json={"restrictions": [{"code": "halal",
                   "kind": "preference"}]}, headers=auth("patient-token")).status_code == 422
    assert env.put(f"{ME}/patient-info/dietary-restrictions", json={"restrictions": [{"code": "vegan"}]},
                   headers=auth("patient-token")).status_code == 422              # the kind is never inferred
    r = env.put(f"{ME}/patient-info/dietary-restrictions", json={"confirmed_none": True},
                headers=auth("patient-token"))
    env.post(f"{P1}/patient-info/dietary-restrictions/review", json={"supplied_at": r.json()["supplied_at"]},
             headers=auth("doctor-token"))
    assert bundle(env)["dietary_restrictions"] == {"status": "provided", "source": "clinician_reviewed", "items": []}
    assert env.put(f"{P1}/patient-info/dietary-restrictions", json={"confirmed_none": True},
                   headers=auth("patient-token")).status_code == 403
    assert env.put(f"{P1}/patient-info/dietary-restrictions", json={"confirmed_none": True},
                   headers=auth("caregiver-token")).status_code == 403


# ---------------------------------------------------------------------------------------- nutrition targets
def _create(env, token="doctor-token", body=TARGETS):
    return env.post(f"{P1}/nutrition-targets", json=body, headers=auth(token))


def test_valid_targets_start_as_a_draft_and_are_not_sent_until_submitted(env):
    r = _create(env)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["status"] == "draft" and t["created_by_uid"] == "doc1" and t["approved_by_uid"] is None
    assert t["daily"]["energy_kcal"] == {"minimum": 1500.0, "maximum": 1900.0, "unit": "kcal"}
    assert t["per_slot"]["lunch"]["carbohydrate_g"] == {"minimum": None, "maximum": 80.0, "unit": "g"}  # not 0
    nt = bundle(env)["nutrition_targets"]
    assert nt == {"status": "unknown", "source": "nutrition_targets_not_submitted", "target_set": None}


def test_draft_pending_and_approved_states_in_the_bundle(env, monkeypatch):
    tid = _create(env).json()["id"]
    env.clock.tick()
    s = env.post(f"{P1}/nutrition-targets/{tid}/submit", headers=auth("doctor-token"))
    assert s.status_code == 200 and s.json()["status"] == "pending_approval"
    ts = bundle(env)["nutrition_targets"]["target_set"]
    assert ts["provenance"]["approval_status"] == "pending_approval" and ts["provenance"]["approved_by"] is None
    assert ts["provenance"]["supplied_by"] == "doc1" and ts["provenance"]["kind"] == "clinician_entered"
    assert ts["data_use"] == "production" and ts["patient_id"] == "p1"
    assert "unit" not in json.dumps(ts)                                         # units are not part of the contract
    # nobody can approve until approvers are configured
    assert env.post(f"{P1}/nutrition-targets/{tid}/approve", headers=auth("doctor2-token")).status_code == 403
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", ["doc1", "doc2"])
    assert env.post(f"{P1}/nutrition-targets/{tid}/approve", headers=auth("doctor-token")).status_code == 403  # self
    env.clock.tick()
    a = env.post(f"{P1}/nutrition-targets/{tid}/approve", headers=auth("doctor2-token"))
    assert a.status_code == 200 and a.json()["status"] == "approved" and a.json()["approved_by_uid"] == "doc2"
    ts = bundle(env)["nutrition_targets"]["target_set"]
    assert ts["provenance"]["approval_status"] == "approved" and ts["provenance"]["approved_by"] == "doc2"
    assert ts["provenance"]["approved_at"] == "2026-12-23T09:02:00Z"
    assert env.post(f"{P1}/nutrition-targets/{tid}/approve", headers=auth("doctor2-token")).status_code == 409


def test_self_approval_only_when_explicitly_allowed_and_a_new_approval_supersedes(env, monkeypatch):
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", ["doc1"])
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL", True)
    first = _create(env).json()["id"]
    env.post(f"{P1}/nutrition-targets/{first}/submit", headers=auth("doctor-token"))
    assert env.post(f"{P1}/nutrition-targets/{first}/approve", headers=auth("doctor-token")).status_code == 200
    env.clock.tick()
    second = _create(env).json()["id"]
    env.post(f"{P1}/nutrition-targets/{second}/submit", headers=auth("doctor-token"))
    assert bundle(env)["nutrition_targets"]["target_set"]["target_set_id"] == f"nt-{first}"   # approved wins
    env.post(f"{P1}/nutrition-targets/{second}/approve", headers=auth("doctor-token"))
    listing = env.get(f"{P1}/nutrition-targets", headers=auth("doctor-token")).json()
    status = {t["id"]: t["status"] for t in listing["target_sets"]}
    assert status == {first: "superseded", second: "approved"} and listing["current_id"] == second


def test_rejection_editing_and_lifecycle_guards(env, monkeypatch):
    tid = _create(env).json()["id"]
    edited = {**TARGETS, "notes": "SYNTHETIC edited"}
    assert env.put(f"{P1}/nutrition-targets/{tid}", json=edited, headers=auth("doctor2-token")).status_code == 403
    assert env.put(f"{P1}/nutrition-targets/{tid}", json=edited, headers=auth("doctor-token")).json()["notes"] == \
        "SYNTHETIC edited"
    env.post(f"{P1}/nutrition-targets/{tid}/submit", headers=auth("doctor-token"))
    assert env.put(f"{P1}/nutrition-targets/{tid}", json=TARGETS, headers=auth("doctor-token")).status_code == 409
    assert env.post(f"{P1}/nutrition-targets/{tid}/submit", headers=auth("doctor-token")).status_code == 409
    assert env.post(f"{P1}/nutrition-targets/{tid}/reject", json={"reason": "x"},
                    headers=auth("doctor2-token")).status_code == 403              # not an approver
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", ["doc2"])
    r = env.post(f"{P1}/nutrition-targets/{tid}/reject", json={"reason": "SYNTHETIC: check fibre"},
                 headers=auth("doctor2-token"))
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["reject_reason"]
    assert bundle(env)["nutrition_targets"]["source"] == "nutrition_targets_rejected"
    assert env.post(f"{P1}/nutrition-targets/nope/submit", headers=auth("doctor-token")).status_code == 404


def test_invalid_units_and_inconsistent_targets_are_refused(env):
    bad_unit = json.loads(json.dumps(TARGETS))
    bad_unit["daily"]["carbohydrate_g"]["unit"] = "mg"
    no_lunch = json.loads(json.dumps(TARGETS))
    del no_lunch["per_slot"]["lunch"]
    min_over_max = json.loads(json.dumps(TARGETS))
    min_over_max["daily"]["energy_kcal"] = {"minimum": 2000, "maximum": 1500, "unit": "kcal"}
    no_bound = json.loads(json.dumps(TARGETS))
    no_bound["daily"]["energy_kcal"] = {"unit": "kcal"}
    zero = json.loads(json.dumps(TARGETS))
    zero["daily"]["energy_kcal"] = {"minimum": 0, "unit": "kcal"}
    contradiction = json.loads(json.dumps(TARGETS))
    contradiction["daily"]["energy_kcal"] = {"minimum": 1500, "maximum": 1000, "unit": "kcal"}
    unknown_nutrient = json.loads(json.dumps(TARGETS))
    unknown_nutrient["daily"]["sodium_mg"] = {"maximum": 2000, "unit": "mg"}
    for body in (bad_unit, no_lunch, min_over_max, no_bound, zero, contradiction, unknown_nutrient):
        assert _create(env, body=body).status_code == 422
    assert bundle(env)["nutrition_targets"]["status"] == "not_collected"


def test_only_linked_doctors_enter_targets_and_patients_are_isolated(env):
    assert _create(env, token="patient-token").status_code == 403
    assert _create(env, token="caregiver-token").status_code == 403
    assert env.post("/api/v1/patients/9/nutrition-targets", json=TARGETS,
                    headers=auth("doctor-token")).status_code == 404
    tid = _create(env).json()["id"]
    env.post(f"{P1}/nutrition-targets/{tid}/submit", headers=auth("doctor-token"))
    assert bundle(env, token="patient2-token", sub="p2")["nutrition_targets"]["status"] == "not_collected"
    mine = env.get(f"{ME}/nutrition-targets", headers=auth("patient-token")).json()["current"]
    assert mine["id"] == tid and mine["status"] == "pending_approval"
    assert env.get(f"{ME}/nutrition-targets", headers=auth("patient2-token")).json()["current"] is None


def test_targets_are_never_generated_and_glucose_targets_are_untouched(env):
    env.db.put("doctors", "doc1", "patients", "p1", "consultations", "c1",
               {"at": 1_766_000_000, "dx": {"type": "Type 1", "conditions": []},
                "targets": {"low": 80, "high": 160, "tir": 70, "tbr": 4}, "protocol": "t1-default"})
    env.post(f"{ME}/patient-info/measurements", json={"kind": "weight", "value": 70, "unit": "kg",
                                                      "measured_on": "2026-12-20"}, headers=auth("patient-token"))
    b = bundle(env)
    assert b["nutrition_targets"] == {"status": "not_collected", "source": None, "target_set": None}
    stored = env.db.collection("doctors").document("doc1").collection("patients").document("p1") \
        .collection("consultations").document("c1").get().to_dict()
    assert stored["targets"] == {"low": 80, "high": 160, "tir": 70, "tbr": 4}       # glucose targets unchanged


# ------------------------------------------------------------------------------------------- measurements
def test_height_and_weight_with_units_dates_and_recorder(env):
    r = env.post(f"{ME}/patient-info/measurements", json={"kind": "height", "value": 172.5, "unit": "cm",
                                                          "measured_on": "2026-12-01"}, headers=auth("patient-token"))
    assert r.status_code == 201 and r.json()["recorded_by_role"] == "patient"
    env.clock.tick()
    env.post(f"{P1}/patient-info/measurements", json={"kind": "weight", "value": 81.2, "unit": "kg",
                                                      "measured_on": "2026-12-22"}, headers=auth("doctor-token"))
    b = bundle(env)
    assert b["height"] == {"status": "provided", "source": "patient_reported", "value": 172.5, "unit": "cm",
                           "measured_on": "2026-12-01"}
    assert b["weight"] == {"status": "provided", "source": "clinician_recorded", "value": 81.2, "unit": "kg",
                           "measured_on": "2026-12-22"}


def test_an_old_measurement_keeps_its_date_and_never_replaces_a_newer_one(env):
    env.post(f"{ME}/patient-info/measurements", json={"kind": "weight", "value": 80, "unit": "kg",
                                                      "measured_on": "2026-11-01"}, headers=auth("patient-token"))
    env.clock.tick()
    env.post(f"{ME}/patient-info/measurements", json={"kind": "weight", "value": 95, "unit": "kg",
                                                      "measured_on": "2019-03-03"}, headers=auth("patient-token"))
    w = bundle(env)["weight"]
    assert (w["value"], w["measured_on"]) == (80.0, "2026-11-01")              # the newest MEASUREMENT, its own date
    stale_only = gpd.build_bundle(patient_uid="p2", profile={}, consultations=[], prescriptions=[], reading_docs=[],
                                  meal_docs=[], now=NOW, window_days=90,
                                  patient_info={"sections": {}, "target_sets": [], "measurements": [
                                      {"id": "m", "kind": "height", "value": 150.0, "unit": "cm",
                                       "measured_on": "2001-01-01", "recorded_by_role": "patient",
                                       "recorded_at": NOW}]})
    assert stale_only.height.measured_on.isoformat() == "2001-01-01"            # stale is visible, never re-dated


def test_invalid_measurements_are_refused_and_missing_ones_are_not_collected(env):
    for body in ({"kind": "height", "value": 5.6, "unit": "ft", "measured_on": "2026-12-01"},
                 {"kind": "weight", "value": 180, "unit": "lb", "measured_on": "2026-12-01"},
                 {"kind": "weight", "value": 0, "unit": "kg", "measured_on": "2026-12-01"},
                 {"kind": "weight", "value": -3, "unit": "kg", "measured_on": "2026-12-01"},
                 {"kind": "weight", "value": 70, "unit": "kg", "measured_on": "2027-01-30"},
                 {"kind": "bmi", "value": 22, "unit": "kg/m2", "measured_on": "2026-12-01"}):
        assert env.post(f"{ME}/patient-info/measurements", json=body,
                        headers=auth("patient-token")).status_code == 422, body
    b = bundle(env)
    assert b["height"]["status"] == "not_collected" and b["weight"]["status"] == "not_collected"


# ---------------------------------------------------------------------------------------------------- sex
def test_sex_is_optional_recorded_with_provenance_and_never_inferred(env):
    assert bundle(env)["sex"]["status"] == "not_collected"
    env.put(f"{ME}/patient-info/sex", json={"value": "declined"}, headers=auth("patient-token"))
    assert bundle(env)["sex"] == {"status": "unknown", "source": "declined", "value": None}
    env.put(f"{ME}/patient-info/sex", json={"value": "female"}, headers=auth("patient-token"))
    assert bundle(env)["sex"] == {"status": "provided", "source": "patient_reported", "value": "female"}
    assert env.put(f"{ME}/patient-info/sex", json={"value": "f"}, headers=auth("patient-token")).status_code == 422


# ------------------------------------------------------------------------------------------- diabetes type
def _dx(env, value, at=1_766_000_000):
    env.db.put("doctors", "doc1", "patients", "p1", "consultations", f"c{at}", {"at": at, "dx": {"type": value}})


def test_diabetes_type_sources_conflicts_and_missing(env):
    d = bundle(env)["diabetes_type"]                                            # conftest: p1 reported "Type 1"
    assert d == {"status": "provided", "source": "patient_app_registration", "value": "type1",
                 "patient_reported": True}
    _dx(env, "Type 1")
    assert bundle(env)["diabetes_type"] == {"status": "provided", "source": "doctor_consultation", "value": "type1",
                                            "patient_reported": False}
    _dx(env, "Type 2", at=1_766_100_000)                                        # the newer diagnosis disagrees
    assert bundle(env)["diabetes_type"] == {"status": "unknown", "source": "conflict_patient_vs_doctor",
                                            "value": None, "patient_reported": False}
    view = env.get(f"{P1}/patient-info", headers=auth("doctor-token")).json()["gmp_view"]["diabetes_type"]
    assert view["sources"]["patient_reported"] == "Type 1" and view["sources"]["doctor_confirmed"] == "Type 2"
    profile = env.db.collection("users").document("p1").get().to_dict()
    assert profile["diabetesType"] == "Type 1"                                  # never overwritten
    assert bundle(env, token="patient2-token", sub="p2")["diabetes_type"]["status"] == "not_collected"


def test_doctor_only_and_unrecognised_doctor_diagnosis(env):
    env.db.put("users", "p2", {"role": "patient"})
    env.db.put("doctors", "doc1", "patients", "p2", {"patientUid": "p2", "seq": 2})
    env.db.put("doctors", "doc1", "patients", "p2", "consultations", "c", {"at": 1, "dx": {"type": "Type 2"}})
    d = bundle(env, token="patient2-token", sub="p2")["diabetes_type"]
    assert d["status"] == "provided" and d["value"] == "type2" and d["patient_reported"] is False
    env.db.put("doctors", "doc1", "patients", "p2", "consultations", "c2", {"at": 2, "dx": {"type": "MODY"}})
    d = bundle(env, token="patient2-token", sub="p2")["diabetes_type"]
    assert d["status"] == "unknown" and d["source"] == "doctor_consultation_unrecognised"


# -------------------------------------------------------------------------------------------- integration
def _complete(env, monkeypatch):
    monkeypatch.setattr(settings, "GMP_NUTRITION_TARGET_APPROVER_UIDS", ["doc2"])
    env.put(f"{P1}/patient-info/allergies", json={"allergens": [{"code": "peanuts"}, {"code": "milk"}]},
            headers=auth("doctor-token"))
    env.put(f"{P1}/patient-info/dietary-restrictions",
            json={"restrictions": [{"code": "vegetarian", "kind": "preference"}]}, headers=auth("doctor-token"))
    env.put(f"{ME}/patient-info/sex", json={"value": "male"}, headers=auth("patient-token"))
    env.post(f"{ME}/patient-info/measurements", json={"kind": "height", "value": 175, "unit": "cm",
                                                      "measured_on": "2026-12-10"}, headers=auth("patient-token"))
    env.post(f"{P1}/patient-info/measurements", json={"kind": "weight", "value": 78.4, "unit": "kg",
                                                      "measured_on": "2026-12-21"}, headers=auth("doctor-token"))
    tid = _create(env).json()["id"]
    env.post(f"{P1}/nutrition-targets/{tid}/submit", headers=auth("doctor-token"))
    env.post(f"{P1}/nutrition-targets/{tid}/approve", headers=auth("doctor2-token"))
    return tid


def test_the_actual_bundle_response_carries_every_new_field(env, monkeypatch):
    tid = _complete(env, monkeypatch)
    r = env.get(BUNDLE, headers={**auth("patient-token"), "X-DMS-Service-Assertion": assertion("p1")})
    assert r.status_code == 200
    b = r.json()
    assert b["schema_version"] == "1.0.0" and b["patient_id"] == "p1"
    assert b["allergies"]["allergens"] == ["milk", "peanuts"] and b["allergies"]["source"] == "clinician_entered"
    assert b["dietary_restrictions"]["items"] == ["vegetarian"]
    assert b["sex"]["value"] == "male" and b["height"]["value"] == 175.0 and b["weight"]["measured_on"] == \
        "2026-12-21"
    ts = b["nutrition_targets"]["target_set"]
    assert ts["target_set_id"] == f"nt-{tid}" and set(ts["per_slot"]) == {"breakfast", "lunch", "dinner", "snack_1"}
    assert ts["per_slot"]["dinner"]["fiber_g"] == {"minimum": 5.0, "maximum": None}
    text = r.text
    for forbidden in ("notes", "SYNTHETIC test targets", "details", "fullName", "email", "dose"):
        assert forbidden not in text                                           # data minimisation kept


def _normalised(b: dict, tid: str) -> dict:
    return json.loads(json.dumps(b).replace(tid, "TARGET_ID"))


def test_complete_bundle_matches_its_golden_contract_fixture(env, monkeypatch):
    """The fixture is the contract example for the new fields; the ML repository can validate it against the
    authoritative contract (test below, opt-in)."""
    tid = _complete(env, monkeypatch)
    got = _normalised(bundle(env), tid)
    if os.environ.get("DMS_WRITE_GOLDEN") == "1":                              # regenerate deliberately only
        GOLDEN_COMPLETE.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert got == json.loads(GOLDEN_COMPLETE.read_text(encoding="utf-8"))


@pytest.mark.skipif(not os.environ.get("DMS_ML_DIR"), reason="set DMS_ML_DIR to the ML repository to validate the "
                                                              "bundle against the authoritative GMP contract")
def test_complete_bundle_validates_against_the_authoritative_gmp_contract(env, monkeypatch):
    sys.path.insert(0, os.environ["DMS_ML_DIR"])
    try:
        from dms_ml.meal_plan.contracts import PatientDataBundle
        from dms_ml.meal_plan.assessment import assess_plan_request
    finally:
        sys.path.pop(0)
    _complete(env, monkeypatch)
    parsed = PatientDataBundle.model_validate(bundle(env))
    assert parsed.nutrition_targets.target_set.provenance.approval_status == "approved"
    assert parsed.allergies.allergens == ("milk", "peanuts")
    # the GMP assessment builds its request slots from these targets (read-only use of the ML library)
    assessment, request = assess_plan_request(parsed, request_id="test-req-10b-0001", duration_days=7,
                                              start_date=NOW.date(), time_zone="Asia/Bahrain", data_use="production",
                                              policy=None, now=NOW)
    assert request.slot_configuration.slot_ids == ("breakfast", "snack_1", "lunch", "dinner")
    status = {i.field: i.status for i in assessment.items}
    assert status["allergies"] == "available" and status["nutrition_targets"] == "available"
    assert not assessment.proceed and assessment.blocking_issues[0].code == "policy_not_approved"   # still blocked
