"""Meal analysis API + Firestore persistence (Meal Analysis, Phase 3).

MOCKED TESTS ONLY: Firestore is the in-memory FakeFirestore (tests/fake_firestore.py), Firebase tokens are faked
(conftest.py), Claude is FakeAnthropic (tests/meal_fakes.py) and images are generated shapes. USDA is off. The Bahrain
dataset is the real file, read only. There are NO real integration tests against Firebase or Anthropic here.
"""
import base64
from datetime import datetime, timedelta, timezone

import pytest
from google.api_core.exceptions import ServiceUnavailable

from app.api.v1 import meal_analyses as api
from app.core.config import settings
from app.main import app
from app.repositories.meal_analysis_repository import MealAnalysisRepository
from app.services.meal_analysis.service import MealAnalysisService
from app.services.meal_analysis.vision import ClaudeMealRecognizer, VisionUnavailableError
from app.services.nutrition.bahrain import load_bahrain_dataset
from tests.conftest import auth
from tests.meal_fakes import FakeAnthropic, item, response, synthetic_image, vision_payload

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
PAT, PAT2, DOC, DOC2, CARE = (auth("patient-token"), auth("patient2-token"), auth("doctor-token"),
                              auth("doctor2-token"), auth("caregiver-token"))
JPEG = {"Content-Type": "image/jpeg"}
RID = "req-0001-abcdef"

MEAL = vision_payload([
    item("Maqluba", composite=True, parts=["rice", "fried aubergine"], amount=350),       # not in Bahrain -> unknown
    item("Khubz", "khubz tanoor", amount=80),                                           # fat not defined -> partial
    item("Chicken machboos", "machboos dajaj", composite=True, parts=["rice", "chicken"], amount=300),
    item("White dip", "hummus", id_conf=0.4, amount=60),                                # low confidence
])


@pytest.fixture(scope="module")
def bahrain():
    return load_bahrain_dataset(settings.BAHRAIN_FCT_PATH, settings.BAHRAIN_FCT_SHA256)


@pytest.fixture
def claude():
    return FakeAnthropic(response(MEAL))


@pytest.fixture
def api_client(client, bahrain, claude):
    svc = MealAnalysisService(ClaudeMealRecognizer(client=claude), bahrain, None, clock=lambda: NOW)
    app.dependency_overrides[api.get_meal_service] = lambda: svc
    app.dependency_overrides[api.get_now] = lambda: NOW
    return client


def submit(c, rid=RID, headers=PAT, body=None, content=JPEG):
    return c.post(f"/api/v1/meals/analyses?clientRequestId={rid}", headers={**headers, **content},
                  content=synthetic_image() if body is None else body)


def stored(db, uid="p1", rid=RID):
    return db._store.get(("patients", uid, "mealAnalyses", rid))


def confirm(c, rid=RID, headers=PAT, **body):
    return c.put(f"/api/v1/meals/analyses/{rid}/confirmation", headers=headers, json={"meal_type": "lunch", **body})


# ================================================================ authentication / authorization
PATIENT_ROUTES = [("post", f"/api/v1/meals/analyses?clientRequestId={RID}"), ("get", "/api/v1/meals/analyses"),
                  ("get", f"/api/v1/meals/analyses/{RID}"), ("put", f"/api/v1/meals/analyses/{RID}/confirmation"),
                  ("post", f"/api/v1/meals/analyses/{RID}/discard")]
DOCTOR_ROUTES = [("get", "/api/v1/patients/1/meals"), ("get", "/api/v1/patients/1/meal-analyses"),
                 ("get", f"/api/v1/patients/1/meal-analyses/{RID}")]


@pytest.mark.parametrize("method, url", PATIENT_ROUTES + DOCTOR_ROUTES)
def test_requires_token(api_client, claude, method, url):
    assert getattr(api_client, method)(url).status_code == 401
    assert claude.messages.calls == []


@pytest.mark.parametrize("method, url", PATIENT_ROUTES + DOCTOR_ROUTES)
def test_caregivers_have_no_access(api_client, claude, method, url):
    r = getattr(api_client, method)(url, headers=CARE)
    assert r.status_code == 403
    assert claude.messages.calls == []


@pytest.mark.parametrize("method, url", PATIENT_ROUTES)
def test_doctors_cannot_use_patient_routes(api_client, method, url):
    assert getattr(api_client, method)(url, headers=DOC).status_code == 403


@pytest.mark.parametrize("method, url", DOCTOR_ROUTES)
def test_patients_cannot_use_doctor_routes(api_client, method, url):
    assert getattr(api_client, method)(url, headers=PAT).status_code == 403


# ================================================================ analysis and persistence
def test_successful_analysis_is_persisted_pending(api_client, db, claude):
    r = submit(api_client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == RID and body["status"] == "pending_review" and body["confirmation"] is None
    comps = {c["component_id"]: c for c in body["ai_result"]["components"]}
    assert comps["c1"]["nutrition_match"]["status"] == "unknown"                       # maqluba: no invented record
    assert comps["c2"]["nutrition_match"]["record_id"] == "FOOD_0001"
    assert comps["c2"]["nutrition_match"]["source"] == "bahrain_fct"
    assert comps["c3"]["nutrition_match"]["record_id"] == "FOOD_0008"
    assert comps["c4"]["identification_status"] == "low_confidence"
    assert comps["c2"]["portion"]["source"] == "ai_visual_estimate" and comps["c2"]["portion"]["is_measurement"] is False
    assert body["ai_result"]["totals"]["status"] == "partial"
    doc = stored(db)
    assert doc["status"] == "pending_review" and doc["patientUid"] == "p1" and "confirmedEatenAt" not in doc
    assert doc["aiResult"]["model"]["prompt_version"] and doc["aiResult"]["nutrition_sources"][0]["version"] == "1.0.0"
    assert len(claude.messages.calls) == 1


def _walk(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.{k}", k, v
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def test_no_photo_data_or_reference_is_persisted(api_client, db, claude):
    raw = synthetic_image()
    submit(api_client, body=raw)
    sent_b64 = claude.messages.calls[0]["b64_prefix"]
    raw_b64 = base64.standard_b64encode(raw).decode()[:16]
    everything = {k: v for k, v in db._store.items() if k[:3] == ("patients", "p1", "mealAnalyses")}
    assert len(everything) == 1
    for path, key, value in _walk(everything[("patients", "p1", "mealAnalyses", RID)]):
        assert not isinstance(value, (bytes, bytearray, memoryview)), path
        lowered = key.lower()
        assert not any(w in lowered for w in ("photo", "url", "thumbnail", "exif", "sha", "hash", "storage",
                                              "file")) or lowered == "checksum", path
        if "image" in lowered:
            assert key in ("is_food_image", "image_notes"), path
        if isinstance(value, str):
            for needle in (sent_b64, raw_b64, "/9j/", "data:image", "base64", "gs://", "http"):
                assert needle not in value, path
    assert everything[("patients", "p1", "mealAnalyses", RID)]["aiResult"]["image_notes"] is None
    assert not any(k[0] != "patients" and k[0] not in ("users", "doctors") for k in db._store)   # no new collections


def test_retry_with_same_request_id_returns_same_analysis(api_client, db, claude):
    first = submit(api_client)
    second = submit(api_client)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["ai_result"]["analysis_id"] == second.json()["ai_result"]["analysis_id"]
    assert len(claude.messages.calls) == 1                                              # Claude called once
    assert len([k for k in db._store if k[:3] == ("patients", "p1", "mealAnalyses")]) == 1


def test_request_still_processing_is_not_duplicated(api_client, db, claude):
    db.put("patients", "p1", "mealAnalyses", RID, {"status": "processing", "patientUid": "p1",
                                                   "createdAt": NOW - timedelta(minutes=1), "updatedAt": NOW})
    assert submit(api_client).status_code == 409 and claude.messages.calls == []
    db.put("patients", "p1", "mealAnalyses", RID, {"status": "processing", "patientUid": "p1",
                                                   "createdAt": NOW - timedelta(hours=1), "updatedAt": NOW})
    assert submit(api_client).status_code == 201                                        # abandoned -> retried
    assert stored(db)["status"] == "pending_review"


def test_same_request_id_is_per_patient(api_client, db):
    submit(api_client)
    assert submit(api_client, headers=PAT2).status_code == 201
    assert stored(db, "p2")["patientUid"] == "p2"


@pytest.mark.parametrize("body, content, code", [
    (b"", JPEG, 400), (b"not an image", JPEG, 400), (None, {"Content-Type": "text/plain"}, 415),
    (None, {"Content-Type": "application/json"}, 415), (synthetic_image("GIF"), {"Content-Type": "image/png"}, 400),
])
def test_bad_uploads(api_client, db, claude, body, content, code):
    r = submit(api_client, body=body, content=content)
    assert r.status_code == code
    assert stored(db) is None and claude.messages.calls == []


def test_too_large_upload(api_client, db, monkeypatch):
    monkeypatch.setattr(settings, "MEAL_IMAGE_MAX_UPLOAD_BYTES", 100)
    assert submit(api_client).status_code == 413 and stored(db) is None


@pytest.mark.parametrize("rid", ["short", "has space here", "x" * 65, "../../etc"])
def test_invalid_request_ids(api_client, rid):
    assert submit(api_client, rid=rid).status_code in (404, 422)


def test_recognition_failure_releases_placeholder(api_client, db, bahrain):
    import anthropic
    import httpx2
    failing = FakeAnthropic(anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")))
    app.dependency_overrides[api.get_meal_service] = lambda: MealAnalysisService(
        ClaudeMealRecognizer(client=failing), bahrain, None, clock=lambda: NOW)
    r = submit(api_client)
    assert r.status_code == 503 and "anthropic" not in r.text.lower() and stored(db) is None
    ok = FakeAnthropic(response(MEAL))
    app.dependency_overrides[api.get_meal_service] = lambda: MealAnalysisService(
        ClaudeMealRecognizer(client=ok), bahrain, None, clock=lambda: NOW)
    assert submit(api_client).status_code == 201                                       # the retry works


def test_invalid_vision_response(api_client, db, bahrain):
    bad = FakeAnthropic(response(None, text="{broken"))
    app.dependency_overrides[api.get_meal_service] = lambda: MealAnalysisService(
        ClaudeMealRecognizer(client=bad), bahrain, None, clock=lambda: NOW)
    assert submit(api_client).status_code == 502 and stored(db) is None


def test_vision_not_configured(api_client, db, bahrain):
    app.dependency_overrides[api.get_meal_service] = lambda: MealAnalysisService(None, bahrain, None)
    r = submit(api_client)
    assert r.status_code == 503 and stored(db) is None


# ================================================================ Firestore failures
def test_firestore_failures(api_client, db, monkeypatch):
    def down(*a, **k):
        raise ServiceUnavailable("synthetic outage")
    with monkeypatch.context() as m:
        m.setattr(MealAnalysisRepository, "get", down)
        for method, url in [("post", f"/api/v1/meals/analyses?clientRequestId={RID}"),
                            ("get", f"/api/v1/meals/analyses/{RID}")]:
            r = getattr(api_client, method)(url, headers={**PAT, **JPEG}, **({"content": synthetic_image()}
                                                                              if method == "post" else {}))
            assert r.status_code == 503 and "synthetic outage" not in r.text
    monkeypatch.setattr(MealAnalysisRepository, "list_for_patient", down)
    assert api_client.get("/api/v1/meals/analyses", headers=PAT).status_code == 503
    monkeypatch.setattr(MealAnalysisRepository, "confirmed_meals", down)
    assert api_client.get("/api/v1/patients/1/meals", headers=DOC).status_code == 503


def test_save_failure_releases_placeholder(api_client, db, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(MealAnalysisRepository, "save",
                  lambda *a, **k: (_ for _ in ()).throw(ServiceUnavailable("synthetic outage")))
        r = submit(api_client)
        assert r.status_code == 503 and stored(db) is None
    assert submit(api_client).status_code == 201


# ================================================================ patient reading
def test_patient_reads_own_records_only(api_client, db):
    submit(api_client)
    assert api_client.get(f"/api/v1/meals/analyses/{RID}", headers=PAT).status_code == 200
    assert api_client.get(f"/api/v1/meals/analyses/{RID}", headers=PAT2).status_code == 404
    assert api_client.get("/api/v1/meals/analyses", headers=PAT2).json()["items"] == []
    assert confirm(api_client, headers=PAT2).status_code == 404
    assert api_client.post(f"/api/v1/meals/analyses/{RID}/discard", headers=PAT2).status_code == 404
    assert stored(db)["status"] == "pending_review"
    items = api_client.get("/api/v1/meals/analyses", headers=PAT).json()["items"]
    assert [i["id"] for i in items] == [RID]


def test_processing_placeholder_is_not_listed(api_client, db):
    db.put("patients", "p1", "mealAnalyses", RID, {"status": "processing", "patientUid": "p1", "createdAt": NOW,
                                                   "updatedAt": NOW})
    assert api_client.get("/api/v1/meals/analyses", headers=PAT).json()["items"] == []
    assert api_client.get(f"/api/v1/meals/analyses/{RID}", headers=PAT).status_code == 404


# ================================================================ confirmation and correction
def test_confirm_as_is(api_client, db):
    submit(api_client)
    ai_before = stored(db)["aiResult"]
    r = confirm(api_client, meal_type="dinner")
    assert r.status_code == 200, r.text
    c = r.json()["confirmation"]
    assert r.json()["status"] == "confirmed" and c["revision"] == 1 and c["meal_type"] == "dinner"
    assert c["corrected"] is False and c["removed_ai_components"] == []
    assert stored(db)["aiResult"] == ai_before                                           # AI result untouched
    assert stored(db)["confirmedEatenAt"] == NOW
    kept_low = next(x for x in c["components"] if x["component_id"] == "c4")
    # the AI was unsure about c4; keeping it confirms "hummus", which is then matched in the Bahrain database
    assert kept_low["origin"] == "ai_kept" and kept_low["nutrition_match"]["status"] == "matched"
    assert c["totals"]["status"] == "partial"                                            # maqluba still unknown


def test_corrections_never_overwrite_the_ai_result(api_client, db, bahrain):
    submit(api_client)
    ai_before = stored(db)["aiResult"]
    r = confirm(api_client, components=[
        {"action": "correct", "component_id": "c1", "food_identity": "Machboos Dajaj", "portion_amount": 250,
         "portion_unit": "g"},
        {"action": "correct", "component_id": "c2", "portion_amount": 50, "portion_unit": "g"},
        {"action": "remove", "component_id": "c4"},
        {"action": "add", "food_identity": "tabbouleh", "portion_amount": 100, "portion_unit": "g"},
    ])
    assert r.status_code == 200, r.text
    c = r.json()["confirmation"]
    comps = {x["component_id"]: x for x in c["components"]}
    assert set(comps) == {"c1", "c2", "c3", "u1"} and c["removed_ai_components"] == ["c4"] and c["corrected"]
    assert comps["c1"]["origin"] == "user_corrected" and comps["c1"]["nutrition_match"]["record_id"] == "FOOD_0008"
    assert comps["c1"]["portion"] == {"amount": 250.0, "unit": "g", "source": "user_entered", "is_measurement": False,
                                      "confidence": None}
    carbs_per_100 = bahrain.get("FOOD_0001").value("carbohydrate_g").value
    assert abs(comps["c2"]["nutrients"]["carbohydrate_g"]["amount"] - carbs_per_100 * 0.5) < 1e-6
    assert comps["c3"]["origin"] == "ai_kept" and comps["c3"]["portion"]["source"] == "ai_visual_estimate"
    assert comps["u1"]["origin"] == "user_added" and comps["u1"]["nutrition_match"]["source"] == "bahrain_fct"
    doc = stored(db)
    assert doc["aiResult"] == ai_before                                                  # original kept as it was
    assert doc["aiResult"]["components"][0]["food_identity"] == "maqluba"
    # re-confirming is an edit: revision 2, still one record
    r2 = confirm(api_client, meal_type="snack")
    assert r2.json()["confirmation"]["revision"] == 2 and r2.json()["confirmation"]["corrected"] is False


@pytest.mark.parametrize("components, message", [
    ([{"action": "keep", "component_id": "c9"}], "unknown component"),
    ([{"action": "keep", "component_id": "c1"}, {"action": "remove", "component_id": "c1"}], "more than one"),
    ([{"action": "remove", "component_id": f"c{i}"} for i in range(1, 5)], "nothing to confirm"),
])
def test_invalid_confirmations(api_client, db, components, message):
    submit(api_client)
    r = confirm(api_client, components=components)
    assert r.status_code == 422 and message in r.text
    assert stored(db)["status"] == "pending_review"


@pytest.mark.parametrize("decision", [
    {"action": "add", "food_identity": "hummus"},                                     # no portion
    {"action": "keep", "component_id": "c1", "portion_amount": 10, "portion_unit": "g"},
    {"action": "correct", "component_id": "c1"},
    {"action": "correct", "component_id": "c1", "portion_amount": 10},                # no unit
    {"action": "correct", "component_id": "c1", "portion_amount": -5, "portion_unit": "g"},
    {"action": "correct", "component_id": "c1", "preparation": ["magic"]},
    {"action": "correct", "component_id": "c1", "carbohydrate_g": 10},                # users never type nutrients
])
def test_malformed_decisions_rejected(api_client, db, decision):
    submit(api_client)
    assert confirm(api_client, components=[decision]).status_code == 422


def test_eaten_at_rules(api_client, db):
    submit(api_client)
    assert confirm(api_client, eaten_at=(NOW + timedelta(hours=1)).isoformat()).status_code == 422
    assert confirm(api_client, eaten_at=(NOW - timedelta(days=40)).isoformat()).status_code == 422
    assert confirm(api_client, eaten_at="2026-12-11T10:00:00").status_code == 422      # no time zone
    r = confirm(api_client, eaten_at="2026-12-11T09:30:00+03:00")
    assert r.status_code == 200 and stored(db)["confirmedEatenAt"] == datetime(2026, 12, 11, 6, 30, tzinfo=timezone.utc)


# ================================================================ discarding
def test_discard_pending_and_confirmed(api_client, db):
    submit(api_client)
    r = api_client.post(f"/api/v1/meals/analyses/{RID}/discard", headers=PAT)
    assert r.status_code == 200 and r.json()["status"] == "discarded" and r.json()["discarded_at"]
    assert api_client.get("/api/v1/meals/analyses", headers=PAT).json()["items"] == []
    assert [i["id"] for i in api_client.get("/api/v1/meals/analyses?status=discarded",
                                            headers=PAT).json()["items"]] == [RID]
    assert confirm(api_client).status_code == 409
    assert api_client.post(f"/api/v1/meals/analyses/{RID}/discard", headers=PAT).status_code == 200   # idempotent

    submit(api_client, rid="req-0002-abcdef")
    confirm(api_client, rid="req-0002-abcdef")
    assert len(api_client.get("/api/v1/patients/1/meals", headers=DOC).json()) == 1
    api_client.post("/api/v1/meals/analyses/req-0002-abcdef/discard", headers=PAT)
    assert api_client.get("/api/v1/patients/1/meals", headers=DOC).json() == []
    assert "confirmedEatenAt" not in stored(db, rid="req-0002-abcdef")


# ================================================================ doctor access and statistics
def test_doctor_sees_confirmed_meals_only(api_client, db):
    submit(api_client, rid="req-pending-0001")
    submit(api_client, rid="req-confirm-0001")
    confirm(api_client, rid="req-confirm-0001", meal_type="breakfast")
    meals = api_client.get("/api/v1/patients/1/meals", headers=DOC).json()
    assert [m["id"] for m in meals] == ["req-confirm-0001"]
    full = api_client.get("/api/v1/patients/1/meal-analyses", headers=DOC).json()["items"]
    assert [i["id"] for i in full] == ["req-confirm-0001"]
    assert api_client.get("/api/v1/patients/1/meal-analyses/req-pending-0001", headers=DOC).status_code == 404
    assert api_client.get("/api/v1/patients/1/meal-analyses/req-confirm-0001", headers=DOC).status_code == 200


def test_doctor_access_restricted_to_linked_patients(api_client, db):
    submit(api_client)
    confirm(api_client)
    for url in ("/api/v1/patients/1/meals", "/api/v1/patients/1/meal-analyses",
                f"/api/v1/patients/1/meal-analyses/{RID}"):
        assert api_client.get(url, headers=DOC2).status_code == 404                     # not this doctor's patient
        assert api_client.get(url.replace("/1/", "/2/"), headers=DOC).status_code == 404  # unknown number


def test_dashboard_meal_shape_and_partial_values(api_client, db):
    submit(api_client)
    confirm(api_client, meal_type="lunch", components=[{"action": "remove", "component_id": "c1"},
                                                        {"action": "remove", "component_id": "c4"}])
    [meal] = api_client.get("/api/v1/patients/1/meals", headers=DOC).json()
    assert set(meal) >= {"id", "name", "type", "at", "carbs", "kcal", "protein", "fat", "items", "before", "after"}
    assert meal["type"] == "lunch" and meal["at"] == int(NOW.timestamp()) and meal["items"] == ["Khubz",
                                                                                                "Chicken machboos"]
    assert meal["fat"] is None and "fat_g" in meal["missing"]                            # khubz fat "ND": not 0
    assert meal["partial"] is True and meal["totalsStatus"] == "partial"
    assert isinstance(meal["carbs"], float) and meal["before"] is None and meal["after"] is None


def test_complete_meal_on_dashboard(api_client, db):
    submit(api_client)
    confirm(api_client, components=[{"action": "remove", "component_id": c} for c in ("c1", "c2", "c4")])
    [meal] = api_client.get("/api/v1/patients/1/meals", headers=DOC).json()
    assert meal["partial"] is False and meal["missing"] == [] and meal["kcal"] > 0


def test_doctor_meals_since_filter(api_client, db):
    submit(api_client)
    confirm(api_client, eaten_at=(NOW - timedelta(days=2)).isoformat())
    since = int((NOW - timedelta(days=1)).timestamp())
    assert api_client.get(f"/api/v1/patients/1/meals?since={since}", headers=DOC).json() == []
    assert len(api_client.get("/api/v1/patients/1/meals", headers=DOC).json()) == 1


# ================================================================ compatibility
def test_existing_dashboard_endpoints_unchanged(api_client):
    assert api_client.get("/api/v1/patients/1/meals", headers=DOC).json() == []        # no confirmed meals yet
    assert api_client.get("/api/v1/patients/1/requests", headers=DOC).json() == []
    assert api_client.get("/api/v1/patients", headers=DOC).status_code == 200
    assert api_client.get("/api/v1/patients/1/readings", headers=DOC).status_code == 200
