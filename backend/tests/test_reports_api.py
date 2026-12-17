"""Health reports: the HTTP endpoints and who may see what (patient, doctor, caregiver, other doctor). The
doctor-patient link (a redeemed link code) is the only authorization.

Fake Firestore from tests/conftest.py: patients p1 (number 1 of doc1) and p2, doctors doc1 and doc2, caregiver care1.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.api.v1 import reports as reports_api
from app.core.config import settings
from app.main import app
from app.reports import collect, periods
from app.reports.job import TestReportJob, run_due_reports
from app.reports.store import FirestorePdfStore, StoredPdf
from app.repositories.report_repository import TEST_REPORTS, ReportRepository
from tests.conftest import auth
from tests.test_link_codes import make_code, redeem

ZONE = ZoneInfo("Asia/Hebron")
ANCHOR = date(2026, 11, 27)
P0, P1 = periods.period(ANCHOR, 0, ZONE), periods.period(ANCHOR, 1, ZONE)
RID0, RID1 = periods.report_id("p1", P0), periods.report_id("p1", P1)
PATIENT, PATIENT2, DOC, DOC2, CARE = (auth(t) for t in
                                      ("patient-token", "patient2-token", "doctor-token", "doctor2-token", "caregiver-token"))


@pytest.fixture
def clock():
    """The time the API sees (audit), set per test."""
    state = {"now": collect.settled_at(P0) - timedelta(days=3)}
    app.dependency_overrides[reports_api.get_now] = lambda: state["now"]
    yield state
    app.dependency_overrides.pop(reports_api.get_now, None)


@pytest.fixture
def world(db, client, clock):
    """doc1 linked to p1 with its conversation; readings in the first two periods."""
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1"})
    db.put("patients", "p1", "readings", "p1-second", {"value": 140, "at": P1.start + timedelta(days=1)})
    return db


def run_job(db, period):
    return run_due_reports(db, FirestorePdfStore(db), now=collect.settled_at(period), zone=ZONE)


def unlink(db, doctor="doc1", patient="p1"):
    db.collection("doctors").document(doctor).collection("patients").document(patient).delete()


def link(db, doctor, patient, at, seq):
    db.put("doctors", doctor, "patients", patient, {"patientUid": patient, "linkedAt": at, "seq": seq})
    db.put("conversations", f"{doctor}_{patient}", {"doctorUid": doctor, "patientUid": patient})


def doctor_ids(client, headers=DOC, path="/api/v1/patients/1/reports"):
    r = client.get(path, headers=headers)
    return r.status_code, [x["id"] for x in r.json()] if r.status_code == 200 else None


# ---------------------------------------------------------------- the patient


def test_the_patient_sees_and_opens_their_reports(client, world, clock):
    run_job(world, P0)
    clock["now"] = collect.settled_at(P0) + timedelta(hours=2)  # opened after it was made
    r = client.get("/api/v1/me/reports", headers=PATIENT)
    assert r.status_code == 200
    [rep] = r.json()
    assert rep == {"id": RID0, "firstDay": "2026-11-27", "lastDay": "2026-12-10",
                   "generatedAt": int(collect.settled_at(P0).timestamp()), "sentToDoctor": True, "test": False}
    pdf = client.get(f"/api/v1/me/reports/{RID0}/pdf", headers=PATIENT)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["cache-control"] == "no-store"
    assert pdf.headers["x-content-type-options"] == "nosniff"
    assert pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-language"] == "en"
    assert pdf.headers["content-disposition"] == 'inline; filename="health-report-2026-11-27-2026-12-10-en.pdf"'
    assert [e["type"] for e in ReportRepository(world).events(RID0)][-1] == "viewed"
    assert ReportRepository(world).events(RID0)[-1]["actor"] == "patient:p1"


def test_nobody_else_can_list_or_open_a_patients_report(client, world):
    run_job(world, P0)
    assert client.get(f"/api/v1/me/reports/{RID0}/pdf", headers=PATIENT2).status_code == 404  # another patient
    assert [x["id"] for x in client.get("/api/v1/me/reports", headers=PATIENT2).json()] == [
        periods.report_id("p2", P0)
    ]
    for headers in (CARE, DOC, DOC2):  # not patients: the patient routes refuse them
        assert client.get(f"/api/v1/me/reports/{RID0}/pdf", headers=headers).status_code == 403
        assert client.get("/api/v1/me/reports", headers=headers).status_code == 403
    assert client.get(f"/api/v1/me/reports/{RID0}/pdf").status_code == 401
    # caregivers cannot use the doctor routes either
    assert client.get("/api/v1/patients/1/reports", headers=CARE).status_code == 403
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=CARE).status_code == 403


def test_report_ids_are_validated(client, world):
    assert client.get("/api/v1/me/reports/..%2F..%2Fsecrets/pdf", headers=PATIENT).status_code in (404, 422)
    assert client.get("/api/v1/me/reports/a b/pdf", headers=PATIENT).status_code == 422


def test_the_pdf_comes_in_the_language_asked_for(client, world):
    run_job(world, P0)
    en = client.get(f"/api/v1/me/reports/{RID0}/pdf?lang=en", headers=PATIENT)
    ar = client.get(f"/api/v1/me/reports/{RID0}/pdf?lang=ar", headers=PATIENT)
    assert (en.status_code, ar.status_code) == (200, 200)
    assert ar.headers["content-language"] == "ar" and en.content != ar.content
    assert client.get(f"/api/v1/me/reports/{RID0}/pdf?lang=fr", headers=PATIENT).status_code == 422
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf?lang=ar", headers=DOC).headers["content-language"] == "ar"


def test_a_report_stored_before_both_languages_were_kept_still_opens(client, world):
    run_job(world, P0)
    rep = ReportRepository(world).get(RID0)
    # an older record: one PDF under "pdf", chunks in plain "pdfChunks"
    data = FirestorePdfStore(world).load(RID0, StoredPdf.from_dict(rep["pdfs"]["en"]))
    old = FirestorePdfStore(world).save(RID0, data)
    ReportRepository(world).update(RID0, {"pdfs": None, "pdf": {k: v for k, v in old.to_dict().items() if k != "part"}})
    r = client.get(f"/api/v1/me/reports/{RID0}/pdf?lang=ar", headers=PATIENT)
    assert r.status_code == 200 and r.content == data


# ---------------------------------------------------------------- the link is the authorization


def test_redeeming_a_link_code_is_enough_for_delivery(client, db, clock):
    """End to end through the real endpoints: the doctor makes a code, patient p2 redeems it, the next report is
    delivered to the doctor without any other step, and the doctor opens it."""
    code = make_code(client)
    assert redeem(client, code["code"]).status_code == 200  # p2 becomes patient number 2 of doc1
    linked_at = db.collection("doctors").document("doc1").collection("patients").document("p2").get().to_dict()["linkedAt"]
    now = max(linked_at, collect.settled_at(P0)) + timedelta(minutes=1)
    run_due_reports(db, FirestorePdfStore(db), now=now, zone=ZONE)
    rid = periods.report_id("p2", P0)
    assert doctor_ids(client, path="/api/v1/patients/2/reports") == (200, [rid])
    clock["now"] = now
    pdf = client.get(f"/api/v1/patients/2/reports/{rid}/pdf", headers=DOC)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get("/api/v1/me/reports", headers=PATIENT2).json()[0]["sentToDoctor"] is True


def test_a_linked_doctor_receives_and_opens_the_report(client, world, clock):
    run_job(world, P0)
    assert doctor_ids(client) == (200, [RID0])
    clock["now"] = collect.settled_at(P0) + timedelta(hours=2)  # opened after it was delivered
    pdf = client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["cache-control"] == "no-store"
    last = ReportRepository(world).events(RID0)[-1]
    assert (last["type"], last["actor"], last["lang"]) == ("downloaded", "doctor:doc1", "en")


def test_several_linked_doctors_each_receive_it(client, world):
    link(world, "doc2", "p1", datetime(2026, 11, 20, tzinfo=timezone.utc), seq=1)  # p1 is doc2's number 1
    run_job(world, P0)
    assert doctor_ids(client) == (200, [RID0])
    assert doctor_ids(client, headers=DOC2) == (200, [RID0])
    # one doctor unlinked: only that doctor loses it
    unlink(world, "doc2")
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC2).status_code == 404
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC).status_code == 200


def test_unlinking_blocks_the_doctor_at_once_and_keeps_everything_for_the_patient(client, world):
    run_job(world, P0)
    run_job(world, P1)
    assert doctor_ids(client) == (200, [RID1, RID0])
    unlink(world)
    # immediately: nothing listed, nothing opens, no "received" reports for notifications
    assert client.get("/api/v1/patients/1/reports", headers=DOC).status_code == 404
    for rid in (RID0, RID1):
        assert client.get(f"/api/v1/patients/1/reports/{rid}/pdf", headers=DOC).status_code == 404
    assert client.get("/api/v1/reports", headers=DOC).json() == []
    # the patient keeps both reports; they are no longer with a doctor
    mine = client.get("/api/v1/me/reports", headers=PATIENT).json()
    assert [(m["id"], m["sentToDoctor"]) for m in mine] == [(RID1, False), (RID0, False)]
    for rid in (RID0, RID1):
        assert client.get(f"/api/v1/me/reports/{rid}/pdf", headers=PATIENT).status_code == 200
    # nothing was deleted, and no later report goes to the unlinked doctor
    assert ReportRepository(world).delivery(RID0, "doc1") is not None
    second = periods.period(ANCHOR, 2, ZONE)
    world.put("patients", "p1", "readings", "p1-third", {"value": 150, "at": second.start + timedelta(days=1)})
    run_job(world, second)
    assert ReportRepository(world).delivery(periods.report_id("p1", second), "doc1") is None


def test_linking_again_does_not_bring_back_earlier_reports(client, world):
    run_job(world, P0)
    unlink(world)
    link(world, "doc1", "p1", collect.settled_at(P0) + timedelta(hours=1), seq=2)  # a new link, a new number
    assert doctor_ids(client, path="/api/v1/patients/2/reports") == (200, [])
    assert client.get(f"/api/v1/patients/2/reports/{RID0}/pdf", headers=DOC).status_code == 404
    run_job(world, P1)
    assert doctor_ids(client, path="/api/v1/patients/2/reports") == (200, [RID1])


def test_a_newly_linked_doctor_does_not_get_earlier_reports(client, world):
    run_job(world, P0)
    link(world, "doc2", "p1", collect.settled_at(P0) + timedelta(hours=1), seq=1)
    run_job(world, P0)  # running again never delivers it to doc2
    assert doctor_ids(client, headers=DOC2) == (200, [])
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC2).status_code == 404
    run_job(world, P1)
    assert doctor_ids(client, headers=DOC2) == (200, [RID1])


def test_another_doctor_never_sees_the_report(client, world):
    run_job(world, P0)
    # doc2 follows another patient as ITS number 1
    world.put("doctors", "doc2", "patients", "p2", {"patientUid": "p2", "linkedAt": datetime(2026, 11, 1, tzinfo=timezone.utc), "seq": 1})
    assert doctor_ids(client, headers=DOC2) == (200, [])
    assert RID0 not in [x["id"] for x in client.get("/api/v1/reports", headers=DOC2).json()]
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC2).status_code == 404
    # the report of patient 1 of doc1 asked as patient 2 of doc1 (not linked): 404
    assert client.get(f"/api/v1/patients/2/reports/{RID0}/pdf", headers=DOC).status_code == 404


def test_a_doctor_cannot_open_another_patients_report_through_a_linked_patient(client, world):
    # doc1 is linked to p1 and p2; asking p1's report through p2's number fails
    world.put("doctors", "doc1", "patients", "p2", {"patientUid": "p2", "seq": 2})
    world.put("conversations", "doc1_p2", {"doctorUid": "doc1", "patientUid": "p2"})
    run_job(world, P0)
    assert client.get(f"/api/v1/patients/2/reports/{RID0}/pdf", headers=DOC).status_code == 404
    assert RID0 not in doctor_ids(client, path="/api/v1/patients/2/reports")[1]


def test_the_doctors_received_reports_and_review_state(client, world):
    run_job(world, P0)
    r = client.get("/api/v1/reports", headers=DOC).json()
    assert [(x["id"], x["patientId"], x["reviewed"], x["test"]) for x in r] == [(RID0, 1, False, False)]
    assert client.post(f"/api/v1/patients/1/notifications/report-{RID0}/ack", headers=DOC).status_code == 204
    assert client.get("/api/v1/reports", headers=DOC).json()[0]["reviewed"] is True
    assert client.get("/api/v1/reports", headers=PATIENT).status_code == 403


def test_the_consent_endpoints_are_gone(client, world):
    assert client.get("/api/v1/me/report-sharing", headers=PATIENT).status_code == 404
    r = client.put("/api/v1/me/report-sharing/doc1", headers=PATIENT, json={"granted": False})
    assert r.status_code in (404, 405)


# ---------------------------------------------------------------- test reports


def test_test_reports_are_listed_flagged_and_follow_the_same_rules(client, world, clock):
    now = datetime(2026, 11, 28, 10, 7, tzinfo=timezone.utc)
    job = TestReportJob(world, FirestorePdfStore(world, TEST_REPORTS), patient_uid="p1", zone=ZONE, now=now)
    job.run()
    rid = job.report_id
    assert rid.startswith("test_")
    [mine] = client.get("/api/v1/me/reports", headers=PATIENT).json()
    assert (mine["id"], mine["test"]) == (rid, True)
    [theirs] = client.get("/api/v1/patients/1/reports", headers=DOC).json()
    assert (theirs["id"], theirs["test"]) == (rid, True)
    pdf = client.get(f"/api/v1/patients/1/reports/{rid}/pdf", headers=DOC)
    assert pdf.status_code == 200 and "test-report-" in pdf.headers["content-disposition"]
    assert client.get(f"/api/v1/me/reports/{rid}/pdf?lang=ar", headers=PATIENT).status_code == 200
    # nobody else, and gone for the doctor after unlinking
    assert client.get(f"/api/v1/me/reports/{rid}/pdf", headers=PATIENT2).status_code == 404
    unlink(world)
    assert client.get(f"/api/v1/patients/1/reports/{rid}/pdf", headers=DOC).status_code == 404
    # never in the real collection
    assert ReportRepository(world).get(rid) is None


def test_a_damaged_pdf_is_never_served(client, world):
    run_job(world, P0)
    world.put("healthReports", RID0, "pdfChunks_en", "000", {"i": 0, "data": b"%PDF tampered"})
    assert client.get(f"/api/v1/me/reports/{RID0}/pdf", headers=PATIENT).status_code == 503
    assert client.get(f"/api/v1/patients/1/reports/{RID0}/pdf", headers=DOC).status_code == 503


# ---------------------------------------------------------------- the internal job endpoint


def test_the_job_endpoint_is_off_without_a_token(client, world, monkeypatch):
    monkeypatch.setattr(settings, "REPORTS_JOB_TOKEN", "")
    assert client.post("/api/v1/internal/reports/run", headers={"X-Reports-Token": "x"}).status_code == 404


def test_the_job_endpoint_needs_the_exact_token(client, world, monkeypatch):
    monkeypatch.setattr(settings, "REPORTS_JOB_TOKEN", "s3cret-token-value")
    assert client.post("/api/v1/internal/reports/run").status_code == 401
    assert client.post("/api/v1/internal/reports/run", headers={"X-Reports-Token": "wrong"}).status_code == 401
    assert client.post("/api/v1/internal/reports/run", headers=DOC).status_code == 401  # a doctor token is not it
    app.dependency_overrides[reports_api.get_now] = lambda: collect.settled_at(P0)
    r = client.post("/api/v1/internal/reports/run", headers={"X-Reports-Token": "s3cret-token-value"})
    assert r.status_code == 200 and r.json()["generated"] == 2
    again = client.post("/api/v1/internal/reports/run", headers={"X-Reports-Token": "s3cret-token-value"})
    assert again.json()["generated"] == 0
