"""Phase 5.2: A1 reading selection and request building. SYNTHETIC DATA ONLY; no Firestore, no HTTP.

Readings are Firestore-shaped dictionaries (as ``DoctorRepository.readings`` returns them). Synthetic test accounts
are recognised only by the injected FakeSyntheticRegistry, never by anything the account or its readings say.
"""
from __future__ import annotations

import logging
import random
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.repositories.doctor_repository import DoctorRepository
from app.services.glucose_forecast import selection
from app.services.glucose_forecast.client import build_fasting_request
from app.services.glucose_forecast.provenance import NoVerifiedSyntheticAccounts, check_synthetic_account
from app.services.glucose_forecast.schemas import validate
from app.services.glucose_forecast.selection import (A1NeedsAction, A1NotAvailable, A1Ready,
                                                     prepare_fasting_request)
from tests.fake_firestore import FakeFirestore

UTC = timezone.utc
SYNTH_UID = "synthetic-test-patient-01"         # registered in the fake registry below
OTHER_UID = "p1"
NOW = datetime(2028, 6, 1, 9, 0, tzinfo=UTC)    # after every synthetic reading below
DAY0 = datetime(2026, 1, 1, 6, 30, tzinfo=UTC)   # 08:30 in Asia/Hebron (winter, +02:00)


class FakeSyntheticRegistry:
    """Test-only verifier: knows its synthetic test accounts by uid, nothing else."""

    def __init__(self, *uids):
        self.uids = set(uids)
        self.asked = []

    def is_verified_synthetic_account(self, patient_uid):
        self.asked.append(patient_uid)
        return patient_uid in self.uids


VERIFIED = FakeSyntheticRegistry(SYNTH_UID)
PROFILE = {"role": "patient", "timeZone": "Asia/Hebron"}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a real network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def reading(i, value=110.0, *, at=None, source="manual", timing="fasting", **extra):
    at = at if at is not None else DAY0 + timedelta(days=i)
    doc = {"id": f"{source}-{int(at.timestamp()) if isinstance(at, datetime) else i}", "value": value, "at": at,
           "source": source, "createdAt": at, **extra}
    if timing is not None:
        doc["timing"] = timing
    return doc


def fasting_days(n, start=0):
    return [reading(start + i, 100.0 + (i % 7)) for i in range(n)]


def prepare(readings, *, profile=PROFILE, uid=SYNTH_UID, verifier=VERIFIED, **kw):
    return prepare_fasting_request(patient_uid=uid, profile=profile, readings=readings, requested_at=NOW,
                                   verifier=verifier, request_id=kw.pop("request_id", "synthetic-a1-0001"), **kw)


class SpyBuilder:
    def __init__(self):
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return build_fasting_request(**kwargs)


# ============================================================================================ ready
def test_valid_synthetic_account_with_14_readings_is_ready():
    result = prepare(fasting_days(14))
    assert isinstance(result, A1Ready) and result.status == "ready"
    body = result.request
    assert validate("FastingForecastRequest", body) == []                  # a valid contract 1.0 request
    assert body["data_use"] == "synthetic_test" and body["time_zone"] == "Asia/Hebron"
    assert body["request_id"] == result.request_id == "synthetic-a1-0001" and body["unit"] == "mg/dL"
    assert len(body["readings"]) == 14 and result.older_readings_not_sent == 0


def test_more_than_14_readings_are_all_sent():
    result = prepare(fasting_days(30))
    assert isinstance(result, A1Ready) and len(result.request["readings"]) == 30


def test_readings_are_sent_oldest_first_with_values_and_times_unchanged():
    docs = fasting_days(20)
    shuffled = docs[:]
    random.Random(7).shuffle(shuffled)                                      # any order in
    assert shuffled != docs
    result = prepare(shuffled)
    sent = result.request["readings"]
    assert [r["at"] for r in sent] == sorted(r["at"] for r in sent)
    assert sent == [{"at": d["at"].isoformat().replace("+00:00", "Z"), "value": d["value"]} for d in docs]
    assert result.reading_ids == tuple(d["id"] for d in docs)


def test_exactly_400_readings():
    result = prepare(fasting_days(400))
    assert isinstance(result, A1Ready) and len(result.request["readings"]) == 400
    assert result.older_readings_not_sent == 0


def test_more_than_400_readings_sends_the_newest_400_and_says_so():
    docs = fasting_days(405)
    result = prepare(docs)
    assert isinstance(result, A1Ready) and len(result.request["readings"]) == 400
    assert result.older_readings_not_sent == 5
    assert result.reading_ids == tuple(d["id"] for d in docs[5:])          # the newest 400, oldest first


def test_older_readings_beyond_400_are_still_validated():
    docs = fasting_days(405)
    docs[0]["value"] = 25.0                                                 # would not be sent, still refused
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.codes == ("value_out_of_range",)


def test_a_valid_request_is_passed_to_the_phase_5_1_builder():
    spy = SpyBuilder()
    result = prepare(fasting_days(14), build_request=spy)
    (call,) = spy.calls
    assert call["data_use"] == "synthetic_test" and call["time_zone"] == "Asia/Hebron"
    assert call["requested_at"] == NOW and len(call["readings"]) == 14
    assert result.request == build_fasting_request(**call)


def test_generated_request_ids_satisfy_the_contract():
    result = prepare_fasting_request(patient_uid=SYNTH_UID, profile=PROFILE, readings=fasting_days(14),
                                     requested_at=NOW, verifier=VERIFIED)
    assert result.request_id.startswith("a1-") and validate("FastingForecastRequest", result.request) == []


def test_boundary_values_40_and_400_are_accepted():
    docs = fasting_days(14)
    docs[0]["value"], docs[1]["value"] = 40, 400.0
    result = prepare(docs)
    assert isinstance(result, A1Ready)
    assert [r["value"] for r in result.request["readings"][:2]] == [40.0, 400.0]


# ============================================================================================ not available
@pytest.mark.parametrize("n", [0, 1, 13])
def test_fewer_than_14_readings_is_not_available_and_builds_nothing(n):
    spy = SpyBuilder()
    result = prepare(fasting_days(n), build_request=spy)
    assert isinstance(result, A1NotAvailable) and result.status == "not_available"
    assert (result.code, result.required, result.provided) == ("insufficient_history", 14, n)
    assert spy.calls == []


# ============================================================================================ duplicates (D-03)
def test_two_fasting_readings_on_the_same_local_day_need_action():
    docs = fasting_days(20)
    extra = reading(0, 130.0, at=DAY0 + timedelta(days=3, hours=2))        # second reading on day 3
    spy = SpyBuilder()
    result = prepare(docs + [extra], build_request=spy)
    assert isinstance(result, A1NeedsAction) and result.codes == ("duplicate_fasting_day",)
    (reason,) = result.reasons
    assert reason.local_dates == ("2026-01-04",)
    assert set(reason.reading_ids) == {docs[3]["id"], extra["id"]}
    assert spy.calls == []                                                  # nothing chosen, nothing built


def test_duplicate_detection_uses_the_saved_local_day_not_the_utc_day():
    # Asia/Hebron is UTC+2 in January: 22:30Z on Jan 1 is 00:30 on Jan 2 local.
    late = reading(0, at=datetime(2026, 1, 1, 22, 30, tzinfo=UTC))
    morning = reading(0, at=datetime(2026, 1, 2, 5, 0, tzinfo=UTC))
    others = fasting_days(14, start=5)
    result = prepare(others + [late, morning])                              # different UTC days, same local day
    assert isinstance(result, A1NeedsAction) and result.reasons[0].local_dates == ("2026-01-02",)

    evening = reading(0, at=datetime(2026, 1, 1, 21, 30, tzinfo=UTC))       # 23:30 Jan 1 local
    result = prepare(others + [evening, late])                              # same UTC day, different local days
    assert isinstance(result, A1Ready)


def test_duplicate_detection_follows_daylight_saving():
    # Asia/Hebron moves to +03:00 in spring; 21:30Z is then 00:30 the next local day.
    spring = datetime(2026, 6, 10, 21, 30, tzinfo=UTC)
    docs = [reading(0, at=spring), reading(0, at=spring + timedelta(hours=6))] + fasting_days(14)
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.reasons[0].local_dates == ("2026-06-11",)


def test_same_instant_twice_is_a_duplicate_day():
    docs = fasting_days(14)
    twin = dict(docs[2], id="manual-twin")
    result = prepare(docs + [twin])
    assert isinstance(result, A1NeedsAction) and result.codes == ("duplicate_fasting_day",)


# ============================================================================================ time zone (D-05)
@pytest.mark.parametrize("profile", [None, {}, {"timeZone": None}, {"timeZone": ""}, {"role": "patient"}])
def test_missing_time_zone_needs_action_and_never_falls_back(profile):
    result = prepare(fasting_days(14), profile=profile)
    assert isinstance(result, A1NeedsAction) and result.codes == ("time_zone_missing",)


@pytest.mark.parametrize("tz", ["Mars/Olympus", "asia/hebron", "EET", "+03:00", "UTC+3", 3, ["Asia/Hebron"],
                                "Asia/Hebron ", "x" * 70])
def test_invalid_time_zone_needs_action(tz):
    result = prepare(fasting_days(14), profile={"timeZone": tz})
    assert isinstance(result, A1NeedsAction) and result.codes == ("time_zone_invalid",)


def test_other_saved_zones_are_used_as_saved():
    result = prepare(fasting_days(14), profile={"timeZone": "Europe/Berlin"})
    assert isinstance(result, A1Ready) and result.request["time_zone"] == "Europe/Berlin"


def test_time_zone_fallback_name_is_never_substituted():
    result = prepare(fasting_days(14), profile={"timeZone": None, "timeZoneSource": "fallback"})
    assert isinstance(result, A1NeedsAction)


# ============================================================================================ readings (D-02 / D-04)
def test_naive_timestamps_are_never_interpreted():
    docs = fasting_days(14)
    docs[4]["at"] = datetime(2026, 1, 5, 6, 30)                             # naive
    docs[5]["at"] = "2026-01-06T06:30:00Z"                                  # text, not a Firestore timestamp
    del docs[6]["at"]
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.codes == ("invalid_timestamp",)
    assert result.reasons[0].reading_ids == (docs[4]["id"], docs[5]["id"], docs[6]["id"])


@pytest.mark.parametrize("value, code", [(39.9, "value_out_of_range"), (25, "value_out_of_range"),
                                         (400.1, "value_out_of_range"), (600, "value_out_of_range"),
                                         (float("nan"), "invalid_value"), (float("inf"), "invalid_value"),
                                         ("110", "invalid_value"), (True, "invalid_value"), (None, "invalid_value")])
def test_bad_values_need_action_and_are_never_clipped_or_dropped(value, code):
    docs = fasting_days(20)
    docs[7]["value"] = value
    spy = SpyBuilder()
    result = prepare(docs, build_request=spy)
    assert isinstance(result, A1NeedsAction) and result.codes == (code,)
    assert result.reasons[0].reading_ids == (docs[7]["id"],)
    assert spy.calls == []                                                  # 19 good readings are NOT sent


def test_invalid_readings_cannot_be_removed_to_manufacture_a_request():
    """14 good readings + one bad one is never turned into a request from the 14."""
    docs = fasting_days(14) + [reading(30, 500.0)]
    assert isinstance(prepare(docs), A1NeedsAction)
    assert isinstance(prepare(fasting_days(14)), A1Ready)                  # the same 14 alone are fine


def test_a_reading_later_than_the_request_needs_action():
    docs = fasting_days(14) + [reading(0, at=NOW + timedelta(minutes=1))]
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.codes == ("reading_after_request",)


@pytest.mark.parametrize("source", ["dexcom", "sensor", "simulator", "meter"])
def test_cgm_meter_and_simulator_readings_are_excluded_even_when_marked_fasting(source):
    docs = fasting_days(14) + [reading(i, 300.0, source=source) for i in range(40, 45)]
    result = prepare(docs)
    assert isinstance(result, A1Ready) and len(result.request["readings"]) == 14
    assert result.skipped_not_manual == 5
    assert all(rid.startswith("manual-") for rid in result.reading_ids)


def test_non_manual_readings_never_count_towards_the_minimum():
    docs = fasting_days(13) + [reading(20, source="dexcom"), reading(21, source="simulator")]
    assert isinstance(prepare(docs), A1NotAvailable)


@pytest.mark.parametrize("source", [None, "", "Manual", "MANUAL", "glucometer", "unknown", 7])
def test_unknown_or_missing_source_on_a_fasting_reading_needs_action(source):
    docs = fasting_days(14)
    docs[3]["source"] = source
    if source is None:
        del docs[3]["source"]
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.codes == ("ambiguous_source",)


def test_missing_timing_is_not_fasting_and_never_inferred():
    docs = fasting_days(13) + [reading(30, timing=None, note="Fasting"),          # note is never read
                               reading(31, timing=None, at=DAY0 + timedelta(days=31, hours=-1))]
    result = prepare(docs)
    assert isinstance(result, A1NotAvailable) and result.provided == 13


@pytest.mark.parametrize("timing", ["before_meal", "after_meal", "random"])
def test_other_app_timings_are_not_fasting(timing):
    result = prepare(fasting_days(13) + [reading(30, timing=timing)])
    assert isinstance(result, A1NotAvailable) and result.provided == 13


@pytest.mark.parametrize("timing", ["Fasting", "FASTING", "fasting ", "fbs", "maybe_fasting", "", 1, True])
def test_unrecognised_timing_on_a_manual_reading_needs_action(timing):
    docs = fasting_days(14) + [reading(30, timing=timing)]
    result = prepare(docs)
    assert isinstance(result, A1NeedsAction) and result.codes == ("ambiguous_timing",)


def test_non_mapping_records_need_action():
    result = prepare(fasting_days(14) + ["not a document"])
    assert isinstance(result, A1NeedsAction) and result.reasons[0] == selection.ActionReason("invalid_record",
                                                                                            ("#14",))


def test_all_problems_are_reported_together():
    docs = fasting_days(20)
    docs[0]["value"] = 20.0
    docs[1]["timing"] = "Fasting"
    docs[2]["source"] = "unknown"
    docs.append(reading(5, at=DAY0 + timedelta(days=5, hours=1)))
    result = prepare(docs)
    assert set(result.codes) == {"value_out_of_range", "ambiguous_timing", "ambiguous_source",
                                 "duplicate_fasting_day"}


# ============================================================================================ provenance (D-01)
def test_the_production_default_verifies_nobody():
    spy = SpyBuilder()
    result = prepare_fasting_request(patient_uid=SYNTH_UID, profile=PROFILE, readings=fasting_days(14),
                                     requested_at=NOW, build_request=spy)        # verifier not given
    assert isinstance(result, A1NeedsAction) and result.codes == ("synthetic_provenance_unverified",)
    assert selection.PRODUCTION_VERIFIER.__class__ is NoVerifiedSyntheticAccounts and spy.calls == []


def test_an_unverified_account_is_refused():
    result = prepare(fasting_days(14), uid=OTHER_UID)
    assert isinstance(result, A1NeedsAction) and result.codes == ("synthetic_provenance_unverified",)


@pytest.mark.parametrize("profile_flags", [
    {"synthetic": True}, {"syntheticTestAccount": True}, {"isTest": True}, {"data_use": "synthetic_test"},
    {"email": "synthetic-test@example.com", "fullName": "SYNTHETIC TEST PATIENT"},
])
def test_profile_flags_names_and_emails_are_never_proof(profile_flags):
    result = prepare(fasting_days(14), uid=OTHER_UID, profile={**PROFILE, **profile_flags})
    assert isinstance(result, A1NeedsAction) and result.codes == ("synthetic_provenance_unverified",)


def test_readings_labelled_synthetic_on_an_unverified_account_are_refused():
    docs = [dict(d, synthetic=True, data_use="synthetic_test", note="SYNTHETIC") for d in fasting_days(14)]
    result = prepare(docs, uid=OTHER_UID)
    assert isinstance(result, A1NeedsAction) and result.codes == ("synthetic_provenance_unverified",)


class Broken:
    def is_verified_synthetic_account(self, uid):
        raise RuntimeError("registry down")


class Truthy:
    def is_verified_synthetic_account(self, uid):
        return "yes"


@pytest.mark.parametrize("verifier, code", [
    (None, "synthetic_verifier_unavailable"), (object(), "synthetic_verifier_unavailable"),
    (Broken(), "synthetic_verifier_unavailable"), (Truthy(), "synthetic_provenance_unverified"),
])
def test_missing_failing_or_sloppy_verifiers_fail_closed(verifier, code):
    spy = SpyBuilder()
    result = prepare(fasting_days(14), verifier=verifier, build_request=spy)
    assert isinstance(result, A1NeedsAction) and result.codes == (code,) and spy.calls == []


def test_the_verifier_is_asked_about_the_uid_only_and_first():
    registry = FakeSyntheticRegistry(SYNTH_UID)

    class Exploding:                                                      # readings must not be touched before
        def __iter__(self):
            raise AssertionError("readings read before provenance was verified")

    result = prepare(Exploding(), uid=OTHER_UID, verifier=registry)
    assert isinstance(result, A1NeedsAction) and registry.asked == [OTHER_UID]
    assert check_synthetic_account(registry, SYNTH_UID) == "verified"


# ============================================================================================ build failures
def test_no_builder_call_when_any_check_fails():
    spy = SpyBuilder()
    for docs, kw in ((fasting_days(14), {"uid": OTHER_UID}), (fasting_days(14), {"profile": {}}),
                     (fasting_days(13), {}), (fasting_days(14) + [reading(2, at=DAY0 + timedelta(days=2, hours=3))],
                                              {})):
        prepare(docs, build_request=spy, **kw)
    assert spy.calls == []


def test_a_builder_refusal_becomes_needs_action():
    result = prepare(fasting_days(14), request_id="not a valid id")      # the contract pattern refuses spaces
    assert isinstance(result, A1NeedsAction) and result.codes == ("request_not_buildable",)


def test_requested_at_must_be_aware():
    with pytest.raises(ValueError):
        prepare_fasting_request(patient_uid=SYNTH_UID, profile=PROFILE, readings=[],
                                requested_at=datetime(2026, 4, 1), verifier=VERIFIED)


# ============================================================================================ logs, isolation
def test_logs_hold_outcomes_and_codes_only(caplog):
    caplog.set_level(logging.INFO)
    docs = fasting_days(14)
    prepare(docs)
    prepare(docs + [reading(1, at=DAY0 + timedelta(days=1, hours=2))])
    prepare(docs, uid=OTHER_UID)
    assert "outcome=ready" in caplog.text and "duplicate_fasting_day" in caplog.text
    for secret in (SYNTH_UID, OTHER_UID, docs[1]["id"], "Asia/Hebron", "2026-01-0", "101.0"):
        assert secret not in caplog.text


def test_shape_matches_what_the_existing_repository_returns():
    """Synthetic readings stored in the IN-MEMORY FakeFirestore and read back with the existing
    DoctorRepository.readings (newest first) are accepted as they come."""
    db = FakeFirestore()
    for doc in fasting_days(14):
        db.put("patients", SYNTH_UID, "readings", doc.pop("id"), doc)
    docs = DoctorRepository(db).readings(SYNTH_UID, limit=500)
    result = prepare(docs)
    assert isinstance(result, A1Ready) and len(result.request["readings"]) == 14


def test_selection_imports_no_firestore_or_http_client_code_paths():
    code = ("import sys; import app.services.glucose_forecast.selection; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('firebase_admin', 'google') "
            "or m.startswith(('app.core.firebase', 'app.repositories', 'app.api'))); print(bad)")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], check=True)
    assert out.stdout.strip() == "[]"


def test_selection_never_sends_anything():
    text = Path(selection.__file__).read_text(encoding="utf-8")
    assert "predict_fasting" not in text and "Transport" not in text and "httpx" not in text
    assert "cgm" not in text.lower() and "window_hours" not in text                   # A1 only (D-02)
