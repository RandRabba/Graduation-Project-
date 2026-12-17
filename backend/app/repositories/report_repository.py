"""Firestore access for the automatic health reports (backend only; no Firestore rule matches these paths).

* ``healthReports/{patientUid}_{firstDay}``    one report per patient and period (the id makes it exactly-once)
    {patientUid, periodIndex, firstDay, lastDay, timezone, status, attempts, leaseUntil, nextAttemptAt,
     lastError, claimedAt, generatedAt, finishedAt, pdf {size, chunks, sha256}, summary, templateVersion,
     deliveryState}
    status: "generating" (claimed, being made) -> "ready" | "skipped_no_data" | "retry" (failed, waits for
    ``nextAttemptAt``) -> ... -> "failed" (gave up after the last attempt)
* ``.../pdfChunks/{000..}``                    the PDF (app/reports/store.py)
* ``.../deliveries/{doctorUid}``               the report was delivered to this doctor under ``grantId`` (exactly once)
* ``.../events/{auto}``                        audit trail: claimed, generated, skipped_no_data, attempt_failed,
                                               failed, delivered, not_shared, patient_alert, viewed, downloaded
* ``patients/{uid}/alerts/report-{reportId}``  the patient's in-app "report ready" alert (one per report)
"""

from datetime import datetime
from typing import Any

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

REPORTS = "healthReports"
# Test reports (scripts/run_test_reports.py) live apart, so they are never mixed with real ones
TEST_REPORTS = "testHealthReports"


def run_transaction(db, work):
    """Runs ``work(transaction)`` in a Firestore transaction (swapped for the fake in tests)."""
    return firestore.transactional(work)(db.transaction())


def _after(value: Any, now: datetime) -> bool:
    return isinstance(value, datetime) and value > now


def collection_for(report_id: str) -> str:
    """Test report ids start with ``test_``; every other id is a real report."""
    return TEST_REPORTS if report_id.startswith("test_") else REPORTS


class ReportRepository:
    def __init__(self, db, collection: str = REPORTS) -> None:
        self._db = db
        self.collection = collection

    def _ref(self, report_id: str):
        return self._db.collection(self.collection).document(report_id)

    def get(self, report_id: str) -> dict[str, Any] | None:
        snap = self._ref(report_id).get()
        return {"id": report_id, **(snap.to_dict() or {})} if snap.exists else None

    def claim(self, report_id: str, record: dict[str, Any]) -> bool:
        """Creates the report record; False when it exists already (another run has it): exactly once."""
        try:
            self._ref(report_id).create(record)
            return True
        except AlreadyExists:
            return False

    def reclaim(self, report_id: str, *, now: datetime, lease_until: datetime) -> dict[str, Any] | None:
        """Takes a report up again for one more attempt, when its retry time has come or a run that was making it
        stopped (lease expired). Done in a transaction, so two runs never take the same attempt. None otherwise."""
        ref = self._ref(report_id)

        def work(transaction):
            snap = ref.get(transaction=transaction)
            d = snap.to_dict() if snap.exists else None
            if not d:
                return None
            status = d.get("status")
            due = (status == "retry" and not _after(d.get("nextAttemptAt"), now)) or (
                status == "generating" and not _after(d.get("leaseUntil"), now)
            )
            if not due:
                return None
            change = {"status": "generating", "attempts": int(d.get("attempts", 0)) + 1, "leaseUntil": lease_until}
            transaction.update(ref, change)
            return {"id": report_id, **d, **change}

        return run_transaction(self._db, work)

    def update(self, report_id: str, change: dict[str, Any]) -> None:
        self._ref(report_id).update(change)

    def event(self, report_id: str, kind: str, *, at: datetime, actor: str = "system", **detail: Any) -> None:
        self._ref(report_id).collection("events").document().set({"type": kind, "at": at, "actor": actor, **detail})

    def events(self, report_id: str) -> list[dict[str, Any]]:
        return [s.to_dict() or {} for s in self._ref(report_id).collection("events").order_by("at").stream()]

    def deliver(self, report_id: str, doctor_uid: str, record: dict[str, Any]) -> bool:
        """Records the delivery to this doctor; False when it exists already: a report is delivered once."""
        try:
            self._ref(report_id).collection("deliveries").document(doctor_uid).create(record)
            return True
        except AlreadyExists:
            return False

    def delivery(self, report_id: str, doctor_uid: str) -> dict[str, Any] | None:
        snap = self._ref(report_id).collection("deliveries").document(doctor_uid).get()
        return snap.to_dict() if snap.exists else None

    def deliveries(self, report_id: str) -> list[dict[str, Any]]:
        return [s.to_dict() or {} for s in self._ref(report_id).collection("deliveries").stream()]

    def of_patient(self, patient_uid: str) -> list[dict[str, Any]]:
        """Every report record of the patient, newest period first (single-field query: no extra index)."""
        query = self._db.collection(self.collection).where(filter=FieldFilter("patientUid", "==", patient_uid))
        rows = [{"id": s.id, **(s.to_dict() or {})} for s in query.stream()]
        return sorted(rows, key=lambda r: str(r.get("firstDay", "")), reverse=True)

    def patient_alert(self, patient_uid: str, report_id: str, record: dict[str, Any]) -> bool:
        """The patient's in-app alert for the report; False when it exists already: one alert per report."""
        ref = self._db.collection("patients").document(patient_uid).collection("alerts").document(f"report-{report_id}")
        try:
            ref.create(record)
            return True
        except AlreadyExists:
            return False
