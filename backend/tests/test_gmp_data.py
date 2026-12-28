"""GMP patient-data API: service authentication, Firebase identity, uid matching, bundle completeness, explicit
missing-data statuses, authorization, data minimisation and patient isolation. SYNTHETIC data only."""
import json
from datetime import datetime, timezone
from pathlib import Path

import jwt
import pytest
from pydantic import SecretStr

from app.api.v1 import gmp_data
from app.auth import service_assertions as sa
from app.core.config import settings
from app.main import app
from app.services import gmp_events, gmp_patient_data as gpd
from tests.conftest import auth

SECRET = "synthetic-test-gmp-service-secret-0123456789"
NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)
GOLDEN = Path(__file__).parent / "fixtures" / "gmp" / "patient_data_bundle_golden.json"
BUNDLE = "/api/v1/gmp/patient-data-bundle"
DOCTOR = "/api/v1/gmp/doctor-authorization"


def assertion(sub, purpose="gmp.patient_bundle", *, iss=sa.GMP, aud=sa.SYSTEM, secret=SECRET, lifetime=60):
    t = int(datetime.now(timezone.utc).timestamp())
    return jwt.encode({"iss": iss, "aud": aud, "sub": sub, "purpose": purpose, "iat": t, "exp": t + lifetime,
                       "jti": f"jti-{sub}-{purpose}-{t}-{lifetime}-{iss}-{id(object())}"}, secret, algorithm="HS256")


def meal_doc(rid, *, matched=True, meal_type="lunch", status="confirmed"):
    comp = lambda cid, src, rec, amt: {    # noqa: E731
        "component_id": cid, "nutrition_match": {"status": "matched" if matched else "unknown", "source": src,
                                                 "record_id": rec},
        "portion": {"amount": amt, "unit": "g", "source": "ai_visual_estimate"}}
    return {"id": rid, "status": status,
            "confirmation": {"meal_type": meal_type, "eaten_at": "2026-12-17T12:30:00+03:00", "revision": 2,
                             "components": [comp("c1", "bahrain_fct", "FOOD_0008", 300.0),
                                            comp("c2", "usda_fdc", "9000001", 80.0)]}}


class FakeRepo:
    """SYNTHETIC stand-in for GmpDataRepository (same methods)."""

    def __init__(self):
        self.data = {
            "p1": dict(profile={"role": "patient", "dateOfBirth": "1990-06-15", "diabetesType": "Type 1",
                                "fullName": "Synthetic"},
                       doctors=["doc1"],
                       consultations=[{"id": "c-old", "at": 1_700_000_000, "dx": {"conditions": ["obesity"]}},
                                      {"id": "c-new", "at": 1_760_000_000,
                                       "dx": {"conditions": ["hypertension", "ckd"]}}],
                       prescriptions=[{"drugName": "Synthetic drug A", "status": "active", "endDate": None},
                                      {"drugName": "Synthetic drug B", "status": "stopped"},
                                      {"drugName": "Synthetic drug C", "status": "active", "endDate": "2020-01-01"}],
                       readings=[{"id": "r1", "value": 105, "at": datetime(2026, 12, 17, 7, tzinfo=timezone.utc),
                                  "timing": "fasting"},
                                 {"id": "r2", "value": 250.0, "at": datetime(2026, 12, 17, 13, tzinfo=timezone.utc)},
                                 {"id": "r3", "at": datetime(2026, 12, 16, tzinfo=timezone.utc)}],
                       meals=[meal_doc("m1"), meal_doc("m2", matched=False)]),
            "p2": dict(profile={"role": "patient"}, doctors=[], consultations=[], prescriptions=[], readings=[],
                       meals=[])}

    def profile(self, uid):
        return self.data.get(uid, {}).get("profile")

    def linked_doctors(self, uid):
        return self.data[uid]["doctors"]

    def doctor_linked(self, doctor_uid, uid):
        return doctor_uid in self.data.get(uid, {}).get("doctors", [])

    def consultations(self, doctor_uid, uid):
        return self.data[uid]["consultations"]

    def prescriptions(self, doctor_uid, uid):
        return self.data[uid]["prescriptions"]

    def readings(self, uid, *, since):
        return self.data[uid]["readings"]

    def confirmed_meals(self, uid, *, since):
        return self.data[uid]["meals"]

    def patient_info(self, uid):
        return self.data[uid].get("patient_info", {"sections": {}, "measurements": [], "target_sets": []})


@pytest.fixture
def gmp(client, monkeypatch):
    monkeypatch.setattr(settings, "GMP_SERVICE_SECRET", SecretStr(SECRET))
    repo = FakeRepo()
    app.dependency_overrides[gmp_data.get_gmp_repository] = lambda: repo
    app.dependency_overrides[gmp_data.get_now] = lambda: NOW
    return client


def get_bundle(client, token="patient-token", sub="p1", **kw):
    return client.get(BUNDLE, headers={**auth(token), "X-DMS-Service-Assertion": assertion(sub, **kw)})


def test_bundle_for_the_authenticated_patient(gmp):
    r = get_bundle(gmp)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["patient_id"] == "p1" and b["schema_version"] == "1.0.0"
    assert b["date_of_birth"] == {"status": "provided", "source": "patient_app_registration", "value": "1990-06-15"}
    assert b["diabetes_type"]["value"] == "type1" and b["diabetes_type"]["patient_reported"] is True
    assert [c["code"] for c in b["conditions"]["items"]] == ["ckd", "hypertension"]        # latest consultation
    assert [m["name"] for m in b["medications"]["items"]] == ["Synthetic drug A"]            # active, not ended
    assert [x["reading_id"] for x in b["glucose_readings"]["items"]] == ["r1", "r2"]
    assert {x["classification"] for x in b["glucose_readings"]["items"]} == {"unclassified"}
    assert b["glucose_readings"]["items"][0]["context"] == "fasting"
    meals = b["confirmed_meals"]["items"]
    assert [m["meal_record_id"] for m in meals] == ["m1"]                                    # m2 skipped, not cut
    assert [i["food_ref"] for i in meals[0]["items"]] == ["bahrain_fct:FOOD_0008", "usda_fdc:9000001"]


def test_missing_information_has_an_explicit_status_never_a_default(gmp):
    b = get_bundle(gmp).json()
    for name in ("sex", "height", "weight", "allergies", "dietary_restrictions", "nutrition_targets"):
        assert b[name]["status"] == "not_collected", name
    assert b["allergies"]["confirmed_none"] is False and b["allergies"]["allergens"] == []
    assert b["sex"]["value"] is None and b["height"]["value"] is None
    b2 = get_bundle(gmp, token="patient2-token", sub="p2").json()
    for name in ("date_of_birth", "diabetes_type", "conditions", "medications", "glucose_readings", "confirmed_meals"):
        assert b2[name]["status"] == "not_collected", name


def test_data_minimisation_no_names_emails_or_doses(gmp):
    text = get_bundle(gmp).text
    for forbidden in ("Synthetic\"", "sobhi@example.com", "fullName", "dose", "email"):
        assert forbidden not in text


def test_service_assertion_is_required_and_bound(gmp):
    assert gmp.get(BUNDLE, headers=auth("patient-token")).status_code == 403                     # no assertion
    assert get_bundle(gmp, sub="p2").status_code == 403                                            # other subject
    assert get_bundle(gmp, purpose="gmp.doctor_link_check").status_code == 403                     # other purpose
    assert get_bundle(gmp, secret="x" * 40).status_code == 403                                      # wrong secret
    assert get_bundle(gmp, iss=sa.SYSTEM, aud=sa.GMP).status_code == 403                            # reflected
    assert get_bundle(gmp, lifetime=3600).status_code == 403                                        # too long-lived


def test_a_service_assertion_is_single_use(gmp):
    token = assertion("p1")
    h = {**auth("patient-token"), "X-DMS-Service-Assertion": token}
    assert gmp.get(BUNDLE, headers=h).status_code == 200
    assert gmp.get(BUNDLE, headers=h).status_code == 403


def test_firebase_identity_and_role_are_required(gmp):
    assert gmp.get(BUNDLE, headers={"X-DMS-Service-Assertion": assertion("p1")}).status_code == 401
    assert get_bundle(gmp, token="bad-token").status_code == 401
    assert get_bundle(gmp, token="doctor-token", sub="doc1").status_code == 403                    # not a patient


def test_patient_isolation_uid_must_match(gmp):
    r = get_bundle(gmp, token="patient2-token", sub="p1")       # p2's token with an assertion about p1
    assert r.status_code == 403


def test_replay_protection_is_durable_in_firestore(gmp, db):
    from fastapi.testclient import TestClient
    token = assertion("p1")
    h = {**auth("patient-token"), "X-DMS-Service-Assertion": token}
    assert gmp.get(BUNDLE, headers=h).status_code == 200
    assert len(list(db.collection(sa.REPLAY_COLLECTION).stream())) == 1       # one durable record
    assert gmp.get(BUNDLE, headers=h).status_code == 403
    restarted = TestClient(app)                                               # new client; the record is in the
    assert restarted.get(BUNDLE, headers=h).status_code == 403                # database, not in process memory


def test_a_revoked_session_gets_no_patient_data(gmp, monkeypatch):
    from app.auth import deps
    from app.auth.tokens import InvalidTokenError
    real = deps.verify_token

    def revoking(token, **kw):
        if kw.get("check_revoked"):
            raise InvalidTokenError("revoked")
        return real(token, **kw)
    monkeypatch.setattr(deps, "verify_token", revoking)
    assert get_bundle(gmp).status_code == 401


def test_not_configured_answers_503(gmp, monkeypatch):
    monkeypatch.setattr(settings, "GMP_SERVICE_SECRET", SecretStr(""))
    assert get_bundle(gmp).status_code == 503


def test_doctor_authorization(gmp):
    h = lambda tok, sub="p1": {**auth(tok), "X-DMS-Service-Assertion": assertion(sub, "gmp.doctor_link_check")}  # noqa
    ok = gmp.get(DOCTOR, params={"patient_uid": "p1"}, headers=h("doctor-token"))
    assert ok.status_code == 200 and ok.json() == {"linked": True, "doctor_uid": "doc1"}
    assert gmp.get(DOCTOR, params={"patient_uid": "p1"}, headers=h("doctor2-token")).status_code == 403
    assert gmp.get(DOCTOR, params={"patient_uid": "p1"}, headers=h("patient-token")).status_code == 403
    assert gmp.get(DOCTOR, params={"patient_uid": "p2"}, headers=h("doctor-token", "p1")).status_code == 403


def test_bundle_builder_matches_the_golden_contract_fixture():
    repo = FakeRepo()
    bundle = gpd.collect(repo, "p1", now=NOW, window_days=90)
    assert json.loads(bundle.model_dump_json()) == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_meal_with_any_unmatched_component_is_skipped_whole():
    field, skipped = gpd.confirmed_meals([meal_doc("a"), meal_doc("b", matched=False), meal_doc("c", status="x")])
    assert [m.meal_record_id for m in field.items] == ["a"] and skipped == 2


def test_unrecognised_profile_values_are_unknown_not_guessed():
    assert gpd.diabetes_type({"diabetesType": "type 3c"}).status == "unknown"
    assert gpd.date_of_birth({"dateOfBirth": "15/06/1990"}).status == "unknown"


def test_glucose_event_client_signs_for_the_gmp_backend(monkeypatch):
    monkeypatch.setattr(settings, "GMP_SERVICE_SECRET", SecretStr(SECRET))

    class Http:
        def post(self, url, json, headers):
            self.url, self.json, self.headers = url, json, headers
            return type("R", (), {"status_code": 200, "json": lambda self: {"status": "recorded"}})()
    http = Http()
    status, body = gmp_events.send_glucose_event({"patient_id": "p1", "event_id": "e1"}, None, http=http,
                                                  base_url="http://127.0.0.1:9")
    claims = jwt.decode(http.headers["X-DMS-Service-Assertion"], SECRET, algorithms=["HS256"], audience=sa.GMP,
                        issuer=sa.SYSTEM)
    assert status == 200 and claims["purpose"] == "gmp.glucose_event" and claims["sub"] == "p1"
    with pytest.raises(gmp_events.GmpUnavailable):
        gmp_events.send_glucose_event({"patient_id": "p1"}, None, http=http, base_url="")
