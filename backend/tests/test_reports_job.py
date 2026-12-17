"""Health reports, phase 2: the scheduled job (enrollment, exactly-once generation, recovery after downtime,
retries, delivery to linked doctors, notifications, dry run, the 30-minute test mode). Uses the shared fake
Firestore (tests/conftest.py): patients p1 and p2 with readings on 27 Nov 2026, doctor doc1 linked to p1 as
patient number 1 (since 27 Nov 09:00 UTC).
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.reports import access, collect, enrollment, periods
from app.reports.job import TestReportJob, reference, retry_wait, run_due_reports, cycle_report_id, cycle_slot
from app.reports.store import FirestorePdfStore, StoredPdf
from app.repositories.report_repository import TEST_REPORTS, ReportRepository

ZONE = ZoneInfo("Asia/Hebron")
ANCHOR = date(2026, 11, 27)  # the day of the earliest reading in conftest
P0 = periods.period(ANCHOR, 0, ZONE)  # 27 Nov - 10 Dec
SETTLED = collect.settled_at(P0)  # 11 Dec 03:00 local
RID = periods.report_id("p1", P0)


def run(db, now, **kw):
    return run_due_reports(db, FirestorePdfStore(db), now=now, zone=ZONE, **kw)


def reports(db, uid="p1"):
    return {r["id"]: r for r in ReportRepository(db).of_patient(uid)}


def events(db, rid=RID):
    return [e["type"] for e in ReportRepository(db).events(rid)]


@pytest.fixture
def linked(db):
    """doc1 follows p1 (link in conftest) and has the conversation every link makes."""
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1"})
    return db


def link(db, doctor, patient, at, seq):
    """What redeeming a link code writes: the link (with a new number) and the conversation."""
    db.put("doctors", doctor, {"lastSeq": seq})
    db.put("doctors", doctor, "patients", patient, {"patientUid": patient, "linkedAt": at, "seq": seq})
    db.put("conversations", f"{doctor}_{patient}", {"doctorUid": doctor, "patientUid": patient})


def unlink(db, doctor, patient):
    db.collection("doctors").document(doctor).collection("patients").document(patient).delete()


# ---------------------------------------------------------------- generation and exactly-once


def test_nothing_before_the_period_has_settled(db):
    for now in (P0.end - timedelta(minutes=1), P0.end, SETTLED - timedelta(seconds=1)):
        r = run(db, now)
        assert r.generated == 0
    assert reports(db) == {}
    # but the patients were enrolled automatically at the first run, without any action
    assert db.collection("reportEnrollment").document("p1").get().to_dict()["anchorDay"] == "2026-11-27"


def test_the_first_report_comes_once_the_period_settles(db):
    r = run(db, SETTLED)
    assert r.generated == 2  # p1 and p2 (both have readings on 27 Nov)
    rep = reports(db)[RID]
    assert rep["status"] == "ready"
    assert (rep["firstDay"], rep["lastDay"]) == ("2026-11-27", "2026-12-10")
    for lang in ("en", "ar"):  # both languages are stored, each in its own chunks
        stored = StoredPdf.from_dict(rep["pdfs"][lang])
        assert stored.part == f"pdfChunks_{lang}"
        assert FirestorePdfStore(db).load(RID, stored).startswith(b"%PDF")
    assert rep["test"] is False and rep["summary"]["test"] is False
    assert rep["summary"]["reference"] == reference(RID) and "p1" not in rep["summary"]["reference"]
    assert rep["summary"]["glucose"]["count"] == 2
    assert events(db) == ["claimed", "generated"]


def test_running_again_makes_nothing_twice(db, linked):
    first = run(db, SETTLED)
    assert (first.generated, first.delivered) == (2, 1)
    before = (events(db), ReportRepository(db).deliveries(RID))
    for later in (SETTLED, SETTLED + timedelta(hours=1), SETTLED + timedelta(days=3)):
        again = run(db, later)
        assert (again.generated, again.delivered, again.retried) == (0, 0, 0)
    assert (events(db), ReportRepository(db).deliveries(RID)) == before


def test_downtime_is_recovered_oldest_first_without_duplicates(db):
    # the scheduler was off for two months: one run makes every missed period
    now = periods.period(ANCHOR, 4, ZONE).end + timedelta(hours=5)
    r = run(db, now)
    rs = reports(db)
    assert sorted(rs) == [periods.report_id("p1", periods.period(ANCHOR, i, ZONE)) for i in range(4)] + [
        periods.report_id("p1", periods.period(ANCHOR, 4, ZONE))
    ]
    statuses = [rs[k]["status"] for k in sorted(rs)]
    assert statuses == ["ready", "skipped_no_data", "skipped_no_data", "skipped_no_data", "skipped_no_data"]
    assert r.generated == 2 and r.skipped_no_data == 8  # p1 and p2: 1 report and 4 empty periods each
    assert run(db, now).generated == 0 and run(db, now).skipped_no_data == 0


def test_an_empty_period_gets_no_pdf_and_no_alert(db):
    later = periods.period(ANCHOR, 1, ZONE)
    run(db, collect.settled_at(later), patient_alerts=True)
    rid = periods.report_id("p1", later)
    assert reports(db)[rid]["status"] == "skipped_no_data"
    assert "pdfs" not in reports(db)[rid]
    for lang in ("en", "ar"):
        assert db.collection("healthReports").document(rid).collection(f"pdfChunks_{lang}").document("000").get().exists is False
    assert db.collection("patients").document("p1").collection("alerts").document(f"report-{rid}").get().exists is False


def test_a_patient_without_data_is_not_enrolled_and_gets_nothing(db):
    db.put("users", "p3", {"role": "patient", "email": "p3@example.com", "fullName": "Three"})
    run(db, SETTLED + timedelta(days=60))
    assert db.collection("reportEnrollment").document("p3").get().exists is False
    assert reports(db, "p3") == {}


def test_two_runs_at_once_claim_a_period_once(db):
    # another run claimed the period a moment ago and is still making it
    ReportRepository(db).claim(RID, {"patientUid": "p1", "status": "generating", "attempts": 1,
                                      "leaseUntil": SETTLED + timedelta(minutes=10), "firstDay": "2026-11-27",
                                      "lastDay": "2026-12-10"})
    r = run(db, SETTLED)
    assert reports(db)[RID]["status"] == "generating"  # untouched
    assert r.generated == 1  # only p2's
    # the other run died: after its lease, the next run takes the period up again
    r = run(db, SETTLED + timedelta(minutes=16))
    assert (r.retried, r.generated) == (1, 1)
    assert reports(db)[RID]["status"] == "ready" and reports(db)[RID]["attempts"] == 2


# ---------------------------------------------------------------- retries


class FlakyStore(FirestorePdfStore):
    def __init__(self, db, failures):
        super().__init__(db)
        self.failures = failures

    def save(self, report_id, pdf, **kw):
        if report_id == RID and self.failures > 0:
            self.failures -= 1
            raise ConnectionError("temporary")
        return super().save(report_id, pdf, **kw)


def test_a_temporary_failure_is_retried_after_its_wait(db):
    store = FlakyStore(db, failures=1)
    r = run_due_reports(db, store, now=SETTLED, zone=ZONE)
    rep = reports(db)[RID]
    assert (r.attempt_failures, rep["status"], rep["lastError"]) == (1, "retry", "ConnectionError")
    assert rep["nextAttemptAt"] == SETTLED + timedelta(minutes=5)
    # too early: waits
    r = run_due_reports(db, store, now=SETTLED + timedelta(minutes=4), zone=ZONE)
    assert r.retried == 0 and reports(db)[RID]["status"] == "retry"
    r = run_due_reports(db, store, now=SETTLED + timedelta(minutes=5), zone=ZONE)
    assert (r.retried, r.generated) == (1, 1)
    rep = reports(db)[RID]
    assert (rep["status"], rep["attempts"], rep["lastError"]) == ("ready", 2, None)
    assert events(db) == ["claimed", "attempt_failed", "generated"]


def test_after_the_last_attempt_the_report_is_marked_failed(db):
    store = FlakyStore(db, failures=99)
    now = SETTLED
    for attempt in range(1, 4):
        run_due_reports(db, store, now=now, zone=ZONE, max_attempts=3)
        now += retry_wait(attempt)
    rep = reports(db)[RID]
    assert (rep["status"], rep["attempts"]) == ("failed", 3)
    assert events(db)[-1] == "failed"
    r = run_due_reports(db, store, now=now + timedelta(days=1), zone=ZONE, max_attempts=3)
    assert r.retried == 0 and reports(db)[RID]["status"] == "failed"


def test_retry_waits_grow_and_are_capped():
    assert [retry_wait(i) for i in (1, 2, 3, 4)] == [timedelta(minutes=m) for m in (5, 10, 20, 40)]
    assert retry_wait(20) == timedelta(hours=6)


def test_an_error_message_is_never_stored(db):
    class Leaky(FirestorePdfStore):
        def save(self, report_id, pdf, **kw):
            raise ValueError("glucose 312 mg/dL for patient Sobhi")

    run_due_reports(db, Leaky(db), now=SETTLED, zone=ZONE)
    rep = reports(db)[RID]
    assert rep["lastError"] == "ValueError"
    assert all("312" not in str(e) for e in ReportRepository(db).events(RID))


# ---------------------------------------------------------------- delivery: the link is the authorization


def test_a_linked_doctor_receives_the_report_automatically(db, linked):
    r = run(db, SETTLED)
    d = ReportRepository(db).delivery(RID, "doc1")
    assert r.delivered == 1
    assert (d["linkSeq"], d["patientUid"], d["deliveredAt"], d["test"]) == (1, "p1", SETTLED, False)
    assert events(db)[-1] == "delivered"
    assert reports(db)[RID]["summary"]["patient"]["doctors"] == ["Dr. Roa"]
    # and it is the doctor's to open, by the access rules
    assert access.doctor_delivery(ReportRepository(db), db, reports(db)[RID], "doc1", "p1") == d


def test_every_linked_doctor_receives_it_once(db, linked):
    link(db, "doc2", "p1", SETTLED - timedelta(days=3), seq=7)
    r = run(db, SETTLED)
    assert r.delivered == 2
    got = {d["doctorUid"]: d["linkSeq"] for d in ReportRepository(db).deliveries(RID)}
    assert got == {"doc1": 1, "doc2": 7}
    assert sorted(reports(db)[RID]["summary"]["patient"]["doctors"]) == ["Dr. Roa", "Dr. Second"]
    assert run(db, SETTLED + timedelta(days=1)).delivered == 0


def test_a_patient_without_a_linked_doctor_still_gets_the_report(db):
    db.put("users", "p2", {"role": "patient", "email": "other@example.com", "fullName": "Other"})
    run(db, SETTLED)
    rid = periods.report_id("p2", P0)
    assert reports(db, "p2")[rid]["status"] == "ready"
    assert ReportRepository(db).deliveries(rid) == []


def test_an_unlinked_doctor_gets_nothing(db, linked):
    unlink(db, "doc1", "p1")
    run(db, SETTLED)
    assert ReportRepository(db).deliveries(RID) == []


def test_a_doctor_linked_after_the_report_was_made_does_not_receive_it(db, linked):
    run(db, SETTLED)
    link(db, "doc2", "p1", SETTLED + timedelta(hours=2), seq=1)
    # a later run (also one finishing an interrupted delivery) never gives doc2 the older report
    ReportRepository(db).update(RID, {"deliveryState": "pending"})
    r = run(db, SETTLED + timedelta(days=1))
    assert r.delivered == 0
    assert ReportRepository(db).delivery(RID, "doc2") is None
    assert ReportRepository(db).events(RID)[-1] == {
        "type": "not_delivered", "at": SETTLED + timedelta(days=1), "actor": "system", "doctorUid": "doc2",
        "reason": "linked_after_report",
    }
    # but receives the next one
    second = periods.period(ANCHOR, 1, ZONE)
    db.put("patients", "p1", "readings", "x", {"value": 140, "at": second.start + timedelta(days=2)})
    run(db, collect.settled_at(second))
    assert ReportRepository(db).delivery(periods.report_id("p1", second), "doc2")["linkSeq"] == 1


def test_relinking_gives_a_new_number_so_old_deliveries_stay_closed(db, linked):
    run(db, SETTLED)
    unlink(db, "doc1", "p1")
    link(db, "doc1", "p1", SETTLED + timedelta(days=1), seq=2)
    report = reports(db)[RID]
    assert ReportRepository(db).delivery(RID, "doc1")["linkSeq"] == 1  # kept, but under the old link
    assert access.doctor_delivery(ReportRepository(db), db, report, "doc1", "p1") is None


def test_a_link_without_a_number_gets_one_before_delivery(db, linked):
    db.put("doctors", "doc1", "patients", "p1", {"patientUid": "p1", "linkedAt": SETTLED - timedelta(days=30)})
    run(db, SETTLED)
    seq = ReportRepository(db).delivery(RID, "doc1")["linkSeq"]
    assert isinstance(seq, int)
    link_now = db.collection("doctors").document("doc1").collection("patients").document("p1").get().to_dict()
    assert link_now["seq"] == seq


# ---------------------------------------------------------------- notifications


def test_the_patient_alert_is_written_once_and_only_when_enabled(db):
    run(db, SETTLED)  # off by default (the Patient App has no text for it yet)
    alerts = db.collection("patients").document("p1").collection("alerts")
    assert alerts.document(f"report-{RID}").get().exists is False

    db2_rid = periods.report_id("p1", periods.period(ANCHOR, 1, ZONE))
    db.put("patients", "p1", "readings", "y", {"value": 150, "at": periods.period(ANCHOR, 1, ZONE).start + timedelta(hours=9)})
    later = collect.settled_at(periods.period(ANCHOR, 1, ZONE))
    r = run(db, later, patient_alerts=True)
    assert r.patient_alerts == 1
    alert = alerts.document(f"report-{db2_rid}").get().to_dict()
    assert (alert["type"], alert["read"], alert["reportId"]) == ("report_ready", False, db2_rid)
    assert run(db, later, patient_alerts=True).patient_alerts == 0


def test_a_run_that_stopped_before_delivering_finishes_the_delivery(db, linked):
    run(db, SETTLED)
    # simulate a crash between "ready" and the end of the delivery
    ReportRepository(db).update(RID, {"deliveryState": "pending"})
    db.collection("healthReports").document(RID).collection("deliveries").document("doc1").delete()
    r = run(db, SETTLED + timedelta(hours=1), patient_alerts=True)
    assert (r.generated, r.delivered, r.patient_alerts) == (0, 1, 1)
    assert reports(db)[RID]["deliveryState"] == "done"


# ---------------------------------------------------------------- dry run


def test_a_dry_run_writes_nothing(db):
    r = run(db, SETTLED + timedelta(days=15), dry_run=True)
    assert RID in r.due and r.generated == 0
    assert reports(db) == {}
    assert db.collection("reportEnrollment").document("p1").get().exists is False


def test_enrollment_survives_everything_the_job_does(db, linked):
    run(db, SETTLED)
    unlink(db, "doc1", "p1")
    run(db, SETTLED + timedelta(days=30))
    assert enrollment.anchor_for(db, "p1", ZONE, now=SETTLED + timedelta(days=90)) == ANCHOR



# ---------------------------------------------------------------- the 30-minute test mode

NOW = datetime(2026, 11, 28, 10, 7, tzinfo=timezone.utc)


def cycle(db, now=NOW, **kw):
    job = TestReportJob(db, FirestorePdfStore(db, TEST_REPORTS), patient_uid="p1", zone=ZONE, now=now, **kw)
    return job, job.run()


def test_test_cycles_are_30_minutes_long():
    assert cycle_slot(NOW) == datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    assert cycle_slot(NOW + timedelta(minutes=23)) == datetime(2026, 11, 28, 10, 30, tzinfo=timezone.utc)
    assert cycle_report_id("p1", cycle_slot(NOW)) == "test_p1_20261128T1000"


def test_a_test_report_is_made_once_per_cycle_and_kept_apart(db, linked):
    job, r = cycle(db, may_deliver=lambda d: True)
    assert (r.generated, r.delivered) == (1, 1)
    rid = job.report_id
    rep = ReportRepository(db, TEST_REPORTS).get(rid)
    assert rep["test"] is True and rep["summary"]["test"] is True and rep["status"] == "ready"
    # the last 14 local days up to now (not a settled production period)
    assert (rep["firstDay"], rep["lastDay"]) == ("2026-11-15", "2026-11-28")
    assert ReportRepository(db, TEST_REPORTS).delivery(rid, "doc1")["test"] is True
    # never in the real collection, never a patient alert
    assert ReportRepository(db).of_patient("p1") == []
    assert db.collection("patients").document("p1").collection("alerts").document(f"report-{rid}").get().exists is False
    # the same cycle again: nothing new; the next cycle: a new report
    assert cycle(db, NOW + timedelta(minutes=20), may_deliver=lambda d: True)[1].generated == 0
    job2, r2 = cycle(db, NOW + timedelta(minutes=30), may_deliver=lambda d: True)
    assert r2.generated == 1 and job2.report_id == "test_p1_20261128T1030"
    for lang in ("en", "ar"):
        stored = StoredPdf.from_dict(rep["pdfs"][lang])
        assert FirestorePdfStore(db, TEST_REPORTS).load(rid, stored).startswith(b"%PDF")


def test_test_reports_go_only_to_doctors_the_runner_allows(db, linked):
    link(db, "doc2", "p1", NOW - timedelta(days=1), seq=3)
    job, r = cycle(db, may_deliver=lambda d: d == "doc2")
    assert r.delivered == 1
    repo = ReportRepository(db, TEST_REPORTS)
    assert repo.delivery(job.report_id, "doc1") is None
    assert any(e.get("reason") == "not_a_test_account" for e in repo.events(job.report_id))


def test_a_failed_test_report_is_retried_in_its_cycle(db, linked):
    class Flaky(FirestorePdfStore):
        failures = 1

        def save(self, report_id, pdf, **kw):
            if Flaky.failures:
                Flaky.failures -= 1
                raise ConnectionError("temporary")
            return super().save(report_id, pdf, **kw)

    store = Flaky(db, TEST_REPORTS)
    first = TestReportJob(db, store, patient_uid="p1", zone=ZONE, now=NOW)
    assert first.run().attempt_failures == 1
    assert ReportRepository(db, TEST_REPORTS).get(first.report_id)["status"] == "retry"
    later = TestReportJob(db, store, patient_uid="p1", zone=ZONE, now=NOW + timedelta(minutes=5))
    r = later.run()
    assert (r.retried, r.generated) == (1, 1) and later.report_id == first.report_id


def test_production_periods_stay_14_days(db):
    run(db, SETTLED)
    rep = reports(db)[RID]
    first, last = date.fromisoformat(rep["firstDay"]), date.fromisoformat(rep["lastDay"])
    assert (last - first).days + 1 == periods.PERIOD_DAYS == 14
