"""The reporting job: makes every report that is due, and delivers it. Safe to run any number of times.

``run_due_reports`` goes through every patient account (automatic enrollment, no activation step) and every
14-day period that has fully ended and settled (end + 3 h dose grace). For each period:

* no record yet           -> claim it (create-if-absent: exactly once, also with two runs at the same time), then
                             make it: no data -> ``skipped_no_data`` (no PDF, no notification); otherwise summary,
                             PDF, private store -> ``ready``, then deliver
* ``retry`` / stale       -> one more attempt when its wait is over (transaction: one run takes it)
  ``generating``
* ``ready``, delivery     -> finish the delivery (a run that stopped between "ready" and "delivered")
  not finished
* anything else           -> nothing (``ready`` and delivered, ``skipped_no_data``, ``failed``)

So a run after downtime makes every period that was missed, oldest first, and a repeated run makes nothing twice.
A failed attempt waits 5 min, 10, 20, 40, ... (at most 6 h) and the report is marked ``failed`` after
``max_attempts``. Each report is rendered in English and in Arabic (both stored; the reader picks one).

Delivery (``access``): the doctor-patient link made by redeeming a link code is the only authorization. A ready
report goes to every doctor linked to the patient when it was generated; the delivery keeps the link's ``seq``, so
the doctor loses it on unlink (and never gets it back by linking again). A doctor linked after the report was made
does not receive it. Each delivery is a create-if-absent record, and the patient's alert has a fixed id, so nothing
is delivered or notified twice. Logs carry ids and statuses only, never health values.

Test reports (``TestReportJob``, ``scripts/run_test_reports.py``) reuse all of this with a 30-minute cycle, their
own collection (``testHealthReports``) and ids (``test_...``), a TEST REPORT label, and delivery only to doctors
the caller allows (dedicated test accounts).
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from app.reports import access, collect, enrollment, pdf, periods, summary
from app.reports.store import CHUNKS, PdfStore
from app.repositories.report_repository import REPORTS, TEST_REPORTS, ReportRepository

logger = logging.getLogger("app.reports.job")

LEASE = timedelta(minutes=15)  # a claimed report not finished in this time may be taken up again
FIRST_WAIT = timedelta(minutes=5)
MAX_WAIT = timedelta(hours=6)
LANGUAGES = ("en", "ar")  # every report is stored in both; the patient app and the dashboard ask for their own
TEST_CYCLE = timedelta(minutes=30)


def reference(report_id: str) -> str:
    """The short reference printed on the report (never a Firebase id)."""
    return "R-" + hashlib.sha256(report_id.encode()).hexdigest()[:8].upper()


def _name(db, uid: str) -> str:
    snap = db.collection("users").document(uid).get()
    name = (snap.to_dict() or {}).get("fullName") if snap.exists else None
    return name if isinstance(name, str) else ""


def retry_wait(attempt: int) -> timedelta:
    """The wait after the ``attempt``-th failed attempt: 5 min, 10, 20, 40, ..., at most 6 h."""
    return min(MAX_WAIT, FIRST_WAIT * (2 ** max(0, attempt - 1)))


@dataclass
class JobResult:
    patients: int = 0
    enrolled: int = 0  # patients enrolled by this run
    generated: int = 0
    skipped_no_data: int = 0
    retried: int = 0  # attempts after a failed one
    attempt_failures: int = 0
    failed: int = 0  # reports given up in this run
    delivered: int = 0
    patient_alerts: int = 0
    due: list[str] = field(default_factory=list)  # dry run: the report ids that would be made

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class ReportJob:
    def __init__(
        self,
        db,
        store: PdfStore,
        *,
        zone: tzinfo,
        now: datetime,
        max_attempts: int = 5,
        patient_alerts: bool = False,
        dry_run: bool = False,
        collection: str = REPORTS,
        test: bool = False,
        may_deliver: Callable[[str], bool] | None = None,
    ) -> None:
        self.db, self.store, self.zone, self.now = db, store, zone, now
        self.max_attempts, self.patient_alerts, self.dry_run = max_attempts, patient_alerts, dry_run
        self.repo = ReportRepository(db, collection)
        self.test = test
        # test reports: only doctors this allows receive them (dedicated test accounts); real reports: every linked one
        self.may_deliver = may_deliver or (lambda doctor_uid: True)
        self.result = JobResult()

    # ---------------------------------------------------------------- the run

    def run(self) -> JobResult:
        patients = self.db.collection("users").where(filter=FieldFilter("role", "==", "patient")).stream()
        for snap in patients:
            self.result.patients += 1
            try:
                self._patient(snap.id, snap.to_dict() or {})
            except Exception:  # one patient's problem never stops the others
                logger.exception("reports: patient %s could not be processed", snap.id)
        logger.info("reports: run finished %s", {k: v for k, v in self.result.to_dict().items() if k != "due"})
        return self.result

    def _patient(self, uid: str, profile: dict[str, Any]) -> None:
        if self.dry_run:
            stored = self.db.collection(enrollment.ENROLLMENT).document(uid).get()
            anchor = (
                date.fromisoformat((stored.to_dict() or {})["anchorDay"])
                if stored.exists
                else enrollment.earliest_record_day(self.db, uid, self.zone, today=self.now.astimezone(self.zone).date())
            )
        else:
            known = self.db.collection(enrollment.ENROLLMENT).document(uid).get().exists
            anchor = enrollment.anchor_for(self.db, uid, self.zone, now=self.now)
            if anchor and not known:
                self.result.enrolled += 1
                logger.info("reports: patient %s enrolled, anchor %s", uid, anchor)
        if anchor is None:
            return
        for p in periods.completed_periods(anchor, self.now, self.zone):
            if collect.settled_at(p) > self.now:
                continue  # ended less than 3 h ago: doses can still be marked
            self._period(uid, profile, anchor, p)

    def _period(self, uid: str, profile: dict[str, Any], anchor, p: periods.Period) -> None:
        rid = periods.report_id(uid, p)
        record = self.repo.get(rid)
        if self.dry_run:
            if record is None or record.get("status") in ("retry", "generating"):
                self.result.due.append(rid)
            return
        if record is None:
            claimed = self.repo.claim(
                rid,
                {
                    "patientUid": uid,
                    "periodIndex": p.index,
                    "firstDay": p.start_day.isoformat(),
                    "lastDay": p.last_day.isoformat(),
                    "timezone": getattr(self.zone, "key", str(self.zone)),
                    "status": "generating",
                    "attempts": 1,
                    "claimedAt": self.now,
                    "leaseUntil": self.now + LEASE,
                    "deliveryState": None,
                },
            )
            if claimed:
                self.repo.event(rid, "claimed", at=self.now, attempt=1)
                self._attempt(rid, uid, profile, anchor, p, attempt=1)
            return
        status = record.get("status")
        if status in ("retry", "generating"):
            again = self.repo.reclaim(rid, now=self.now, lease_until=self.now + LEASE)
            if again:
                self.result.retried += 1
                self._attempt(rid, uid, profile, anchor, p, attempt=int(again["attempts"]))
        elif status == "ready" and record.get("deliveryState") != "done":
            self._deliver(rid, uid, p, record.get("generatedAt"))

    # ---------------------------------------------------------------- one attempt

    def _attempt(self, rid: str, uid: str, profile: dict[str, Any], anchor, p: periods.Period, *, attempt: int) -> None:
        try:
            data = collect.collect(self.db, uid, p, self.zone, now=self.now, require_settled=not self.test)
            if data.empty:
                self.repo.update(rid, {"status": "skipped_no_data", "finishedAt": self.now, "leaseUntil": None})
                self.repo.event(rid, "skipped_no_data", at=self.now)
                self.result.skipped_no_data += 1
                logger.info("reports: %s skipped (no health data in the period)", rid)
                return
            before = periods.previous(p, anchor) if anchor is not None else None
            previous = collect.collect(self.db, uid, before, self.zone, now=self.now) if before else None
            doctors = [_name(self.db, d) for d, link in self._recipients(uid, self.now)]
            s = summary.summarize(data, previous, doctors=[d for d in doctors if d], reference=reference(rid),
                                  test=self.test)
            name = profile.get("fullName") if isinstance(profile.get("fullName"), str) else ""
            local = self.now.astimezone(self.zone)
            stored = {}
            for lang in LANGUAGES:
                document = pdf.render(s, patient_name=name, generated_at=local, lang=lang)
                stored[lang] = self.store.save(rid, document, part=f"{CHUNKS}_{lang}").to_dict()
            self.repo.update(
                rid,
                {
                    "status": "ready",
                    "generatedAt": self.now,
                    "finishedAt": self.now,
                    "leaseUntil": None,
                    "lastError": None,
                    "pdfs": stored,
                    "summary": s,
                    "templateVersion": summary.TEMPLATE_VERSION,
                    "deliveryState": "pending",
                    "test": self.test,
                },
            )
            size = sum(v["size"] for v in stored.values())
            self.repo.event(rid, "generated", at=self.now, attempt=attempt, size=size,
                            sha256={k: v["sha256"] for k, v in stored.items()})
            self.result.generated += 1
            logger.info("reports: %s generated (%d bytes, %s)", rid, size, "+".join(LANGUAGES))
        except Exception as e:  # noqa: BLE001 - every failure is recorded and retried
            self._failed_attempt(rid, attempt, e)
            return
        self._deliver(rid, uid, p, self.now)

    def _failed_attempt(self, rid: str, attempt: int, error: Exception) -> None:
        kind = type(error).__name__  # the type only: an error text could contain health data
        self.result.attempt_failures += 1
        if attempt >= self.max_attempts:
            self.repo.update(rid, {"status": "failed", "lastError": kind, "leaseUntil": None, "finishedAt": self.now})
            self.repo.event(rid, "failed", at=self.now, attempt=attempt, error=kind)
            self.result.failed += 1
            logger.error("reports: %s failed for good after %d attempts (%s)", rid, attempt, kind)
        else:
            wait = retry_wait(attempt)
            self.repo.update(
                rid, {"status": "retry", "lastError": kind, "leaseUntil": None, "nextAttemptAt": self.now + wait}
            )
            self.repo.event(rid, "attempt_failed", at=self.now, attempt=attempt, error=kind)
            logger.warning("reports: %s attempt %d failed (%s), next in %s", rid, attempt, kind, wait)

    # ---------------------------------------------------------------- delivery

    def _recipients(self, uid: str, generated_at: datetime) -> list[tuple[str, dict[str, Any]]]:
        """(doctorUid, link) of every doctor who receives a report generated at ``generated_at``: linked to the
        patient now and since then (``access.may_receive``), and allowed by ``may_deliver`` (test reports)."""
        return [
            (d, link)
            for d, link in access.linked_doctors(self.db, uid)
            if access.may_receive(link, generated_at) and self.may_deliver(d)
        ]

    def _deliver(self, rid: str, uid: str, p: periods.Period, generated_at: Any) -> None:
        """Delivers a ready report to every doctor linked to the patient (since before it was generated), then the
        patient's alert. Idempotent: a delivery is created once."""
        when = generated_at if isinstance(generated_at, datetime) else self.now
        for doctor_uid, link in access.linked_doctors(self.db, uid):
            if not access.may_receive(link, when):
                # linked after this report was made: it is not theirs
                self.repo.event(rid, "not_delivered", at=self.now, doctorUid=doctor_uid, reason="linked_after_report")
                continue
            if not self.may_deliver(doctor_uid):
                self.repo.event(rid, "not_delivered", at=self.now, doctorUid=doctor_uid, reason="not_a_test_account")
                continue
            made = self.repo.deliver(
                rid,
                doctor_uid,
                {"doctorUid": doctor_uid, "patientUid": uid, "linkSeq": link.get("seq"), "deliveredAt": self.now,
                 "firstDay": p.start_day.isoformat(), "lastDay": p.last_day.isoformat(), "test": self.test},
            )
            if made:
                self.repo.event(rid, "delivered", at=self.now, doctorUid=doctor_uid, linkSeq=link.get("seq"))
                self.result.delivered += 1
                logger.info("reports: %s delivered to doctor %s", rid, doctor_uid)
        if self.patient_alerts and not self.test:
            made = self.repo.patient_alert(
                uid,
                rid,
                {
                    "type": "report_ready",
                    "message": f"Your health report for {p.start_day.isoformat()} to {p.last_day.isoformat()} is ready.",
                    "at": self.now,
                    "read": False,
                    "reportId": rid,
                    "createdAt": self.now,
                },
            )
            if made:
                self.repo.event(rid, "patient_alert", at=self.now)
                self.result.patient_alerts += 1
        self.repo.update(rid, {"deliveryState": "done"})


def run_due_reports(db, store: PdfStore, *, now: datetime, zone: tzinfo, **options: Any) -> JobResult:
    return ReportJob(db, store, zone=zone, now=now, **options).run()


# ---------------------------------------------------------------- test mode (30 minutes, never real data)


def cycle_slot(now: datetime) -> datetime:
    """The start of the 30-minute test cycle ``now`` is in (UTC, at :00 and :30)."""
    utc = now.astimezone(timezone.utc)
    return utc.replace(minute=0 if utc.minute < 30 else 30, second=0, microsecond=0)


def cycle_report_id(patient_uid: str, slot: datetime) -> str:
    return f"test_{patient_uid}_{slot.strftime('%Y%m%dT%H%M')}"


class TestReportJob(ReportJob):
    """One test cycle for one patient: a TEST REPORT of the 14 local days up to now, made once per 30 minutes
    (same claim / retry / delivery code as the real job, in ``testHealthReports``). The caller decides which
    accounts it may touch (``scripts/run_test_reports.py`` only allows the emulator or dedicated test accounts)."""

    __test__ = False  # not a pytest class

    def __init__(self, db, store: PdfStore, *, patient_uid: str, zone: tzinfo, now: datetime, **options: Any) -> None:
        super().__init__(db, store, zone=zone, now=now, collection=TEST_REPORTS, test=True, **options)
        self.patient_uid = patient_uid

    def window(self) -> periods.Period:
        today = self.now.astimezone(self.zone).date()
        end = today + timedelta(days=1)
        return periods.Period(0, end - timedelta(days=periods.PERIOD_DAYS), end, self.zone)

    def run(self) -> JobResult:
        uid = self.patient_uid
        snap = self.db.collection("users").document(uid).get()
        profile = (snap.to_dict() or {}) if snap.exists else {}
        self.result.patients = 1
        p = self.window()
        rid = cycle_report_id(uid, cycle_slot(self.now))
        record = self.repo.get(rid)
        if record is None:
            if self.repo.claim(rid, {
                "patientUid": uid, "periodIndex": 0, "firstDay": p.start_day.isoformat(),
                "lastDay": p.last_day.isoformat(), "timezone": getattr(self.zone, "key", str(self.zone)),
                "status": "generating", "attempts": 1, "claimedAt": self.now, "leaseUntil": self.now + LEASE,
                "deliveryState": None, "test": True,
            }):
                self.repo.event(rid, "claimed", at=self.now, attempt=1)
                self._attempt(rid, uid, profile, None, p, attempt=1)
        elif record.get("status") in ("retry", "generating"):
            again = self.repo.reclaim(rid, now=self.now, lease_until=self.now + LEASE)
            if again:
                self.result.retried += 1
                self._attempt(rid, uid, profile, None, p, attempt=int(again["attempts"]))
        elif record.get("status") == "ready" and record.get("deliveryState") != "done":
            self._deliver(rid, uid, p, record.get("generatedAt"))
        logger.info("reports: test cycle %s %s", rid, {k: v for k, v in self.result.to_dict().items() if k != "due"})
        self.report_id = rid
        return self.result
