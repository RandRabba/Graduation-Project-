from datetime import date, datetime, timezone

from app.repositories.doctor_repository import DoctorRepository
from app.services import doctor_service as s
from tests.fake_firestore import FakeFirestore


def test_age_from_birth_date():
    today = date(2026, 11, 27)
    assert s.age_from_birth_date("1990-11-27", today) == 36  # birthday today
    assert s.age_from_birth_date("1990-11-28", today) == 35  # birthday tomorrow
    assert s.age_from_birth_date("2026-11-27", today) == 0


def test_age_from_birth_date_unknown_values():
    today = date(2026, 11, 27)
    for bad in (None, "", "15/06/1990", "not a date", 1990, "2030-01-01", "1800-01-01"):
        assert s.age_from_birth_date(bad, today) is None, bad


def test_reported_type_uses_dashboard_names():
    assert s.reported_type("type1") == "Type 1"
    assert s.reported_type("type2") == "Type 2"
    assert s.reported_type(" TYPE2 ") == "Type 2"
    assert s.reported_type("gestational") == "Gestational"
    assert s.reported_type("Type 1") == "Type 1"  # already a dashboard name
    assert s.reported_type("something else") == "something else"
    assert s.reported_type("") is None and s.reported_type(None) is None and s.reported_type(5) is None


def test_patient_out_converts_the_type_code():
    assert s.patient_out({"diabetesType": "type2"}, {}).reportedType == "Type 2"


def test_reading_type_and_source():
    assert s.reading_type("fasting") == "FBS"
    assert s.reading_type("after_meal") == "PPBS"
    assert s.reading_type("before_meal") == "RBS"
    assert s.reading_type("random") == "RBS"
    assert s.reading_type(None) == "RBS"
    assert s.reading_source("manual") == "manual"
    assert s.reading_source(None) == "manual"
    for sensor in ("dexcom", "sensor"):
        assert s.reading_source(sensor) == "cgm"
    # the sensor simulator is test data: it keeps its own source and is never counted as CGM
    assert s.reading_source("simulator") == "simulator"


def test_reading_out_skips_incomplete_documents():
    at = datetime(2026, 11, 27, tzinfo=timezone.utc)
    assert s.reading_out({"id": "a", "at": at}) is None
    assert s.reading_out({"id": "a", "value": 100}) is None
    assert s.reading_out({"id": "a", "value": True, "at": at}) is None
    assert s.reading_out({"id": "a", "value": "100", "at": at}) is None
    assert s.reading_out({"id": "a", "value": 100, "at": at}).v == 100.0


def test_sos_out_reads_note_and_seen():
    at = datetime(2026, 11, 27, 16, 25, tzinfo=timezone.utc)
    sos = s.sos_out({"id": "sos-1", "at": at, "message": "  dizzy ", "caregiverNotified": True}, {"read": True})
    assert (sos.id, sos.at, sos.note, sos.notified, sos.seen) == ("sos-1", int(at.timestamp()), "dizzy", True, True)
    unread = s.sos_out({"id": "sos-1", "at": at, "caregiverNotified": True}, {"read": False})
    assert (unread.note, unread.notified, unread.seen) == ("", True, False)


def test_sos_out_is_not_seen_without_a_caregiver_or_a_notification():
    at = datetime(2026, 11, 27, 16, 25, tzinfo=timezone.utc)
    assert s.sos_out({"id": "a", "at": at, "caregiverNotified": False}, {"read": True}).seen is False
    assert s.sos_out({"id": "a", "at": at}, {"read": True}).notified is False  # flag missing: nobody was told
    assert s.sos_out({"id": "a", "at": at, "caregiverNotified": True}, None).seen is False
    assert s.sos_out({"id": "a", "at": at, "caregiverNotified": True}, {"read": "yes"}).seen is False


def test_sos_out_skips_documents_without_a_time():
    assert s.sos_out({"id": "a", "message": "help", "caregiverNotified": True}) is None
    assert s.sos_out({"id": "a", "at": 1700000000}) is None  # not a Firestore timestamp


def test_sos_note_that_is_not_text_becomes_empty():
    at = datetime(2026, 11, 27, tzinfo=timezone.utc)
    assert s.sos_out({"id": "a", "at": at, "message": 5}).note == ""


def test_patient_out_without_profile_fields():
    p = s.patient_out({"email": "x@example.com"}, {})
    assert p.name == "x@example.com"
    assert p.age is None and p.reportedType is None and p.linkedAt is None
    assert s.patient_out(None, {}).name == "Patient"


def test_link_numbers_patients_and_never_reuses_a_number():
    repo = DoctorRepository(FakeFirestore())
    assert repo.link("d", "a", "a@example.com")[0] == 1
    assert repo.link("d", "b", "b@example.com")[0] == 2
    assert repo.link("d", "a", "a@example.com") == (1, False)  # already linked: unchanged
    repo.unlink("d", "b")
    assert repo.link("d", "c", "c@example.com") == (3, True)  # 2 is not handed out again
    assert repo.link("other", "a", "a@example.com") == (1, True)  # numbers are per doctor


def test_patient_uid_for_and_unlink():
    repo = DoctorRepository(FakeFirestore())
    repo.link("d", "p", "p@example.com")
    assert repo.patient_uid_for("d", 1) == "p"
    assert repo.patient_uid_for("d", 2) is None
    assert repo.patient_uid_for("someone-else", 1) is None
    [link] = repo.linked_patients("d")
    assert link["id"] == "p" and link["patientEmail"] == "p@example.com" and link["seq"] == 1
    assert isinstance(link["linkedAt"], datetime)
    repo.unlink("d", "p")
    assert repo.patient_uid_for("d", 1) is None


def test_old_links_without_a_number_get_one_oldest_first():
    db = FakeFirestore()
    early = datetime(2026, 11, 1, tzinfo=timezone.utc)
    late = datetime(2026, 11, 20, tzinfo=timezone.utc)
    db.put("doctors", "d", "patients", "later", {"linkedAt": late})
    db.put("doctors", "d", "patients", "earlier", {"linkedAt": early})
    repo = DoctorRepository(db)
    assert repo.patient_uid_for("d", 1) == "earlier"  # looked up by number: numbers are given out first
    assert repo.patient_uid_for("d", 2) == "later"
    # and they stay: asking again changes nothing
    assert {l["id"]: l["seq"] for l in repo.linked_patients("d")} == {"earlier": 1, "later": 2}
    assert repo.link("d", "new", "n@example.com")[0] == 3
