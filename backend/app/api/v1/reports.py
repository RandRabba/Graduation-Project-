"""Automatic 14-day health reports: the patient's reports, the doctor's received reports, the job.

The doctor-patient link (made by redeeming a link code) is the only authorization (``app/reports/access.py``):
reports go automatically to the doctors linked when they were made, and a doctor loses every report of a patient
the moment the link ends. Every PDF goes through these endpoints (never a public or signed link), with the
authorization checked on each request and ``Cache-Control: no-store``. A report a caller may not read answers 404,
the same as one that does not exist. Opening a PDF is recorded in the report's audit trail.

Test reports (``testHealthReports``, ids ``test_...``, made only by ``scripts/run_test_reports.py``) are listed
with ``test: true`` under the same rules.

* Patient (patient token):  GET /me/reports, GET /me/reports/{id}/pdf?lang=en|ar
* Doctor (doctor token):    GET /reports (every received report, for the dashboard's notifications),
                            GET /patients/{n}/reports, GET /patients/{n}/reports/{id}/pdf?lang=en|ar
* Job:                      POST /internal/reports/run with header X-Reports-Token (disabled unless
                            REPORTS_JOB_TOKEN is set; scripts/run_reports.py is the usual way to run it)
"""

import hmac
import logging
from datetime import datetime, timezone, tzinfo
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Response, status

from app.access.doctor_access import get_repository, linked_patient_uid
from app.api.v1.doses import get_clinic_zone
from app.auth.deps import require_doctor, require_patient
from app.auth.models import CurrentUser
from app.core.config import settings
from app.core.firebase import get_db
from app.reports import access
from app.reports.job import run_due_reports
from app.reports.store import FirestorePdfStore, PdfIntegrityError, StoredPdf
from app.repositories.doctor_repository import DoctorRepository
from app.repositories.report_repository import REPORTS, TEST_REPORTS, ReportRepository, collection_for
from app.schemas.reports import DoctorReportOut, PatientReportOut

logger = logging.getLogger(__name__)
router = APIRouter(tags=["reports"])

REPORT_ID = Path(min_length=3, max_length=200, pattern=r"^[A-Za-z0-9_-]+$", description="The report id")
LANG = Query("en", description="The PDF's language: en or ar")


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def _seconds(value: Any) -> int | None:
    return int(value.timestamp()) if isinstance(value, datetime) else None


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")


def _repos(db) -> list[ReportRepository]:
    """Real reports, then test reports."""
    return [ReportRepository(db, REPORTS), ReportRepository(db, TEST_REPORTS)]


def _stored(report: dict[str, Any], lang: str) -> tuple[StoredPdf, str]:
    """The stored PDF in ``lang`` (the other language if only that one exists; ``pdf``: before both were kept)."""
    pdfs = report.get("pdfs") if isinstance(report.get("pdfs"), dict) else {}
    for choice in (lang, "en", "ar"):
        if isinstance(pdfs.get(choice), dict):
            return StoredPdf.from_dict(pdfs[choice]), choice
    return StoredPdf.from_dict(report["pdf"]), "en"


def _pdf_response(db, collection: str, report: dict[str, Any], lang: str) -> Response:
    try:
        stored, shown = _stored(report, lang)
        data = FirestorePdfStore(db, collection).load(report["id"], stored)
    except (PdfIntegrityError, KeyError, TypeError, ValueError):
        logger.error("reports: stored PDF of %s failed its integrity check", report.get("id"))
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="The report file is not available")
    prefix = "test-report" if report.get("test") else "health-report"
    name = f"{prefix}-{report.get('firstDay')}-{report.get('lastDay')}-{shown}.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{name}"',
            "Content-Language": shown,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _report(db, report_id: str) -> tuple[ReportRepository, dict[str, Any] | None]:
    repo = ReportRepository(db, collection_for(report_id))
    return repo, repo.get(report_id)


# ---------------------------------------------------------------- the patient's side


@router.get("/me/reports", response_model=list[PatientReportOut])
def my_reports(patient: CurrentUser = Depends(require_patient), db=Depends(get_db)):
    """The patient's reports, newest first. Always the patient's, with or without a linked doctor;
    ``sentToDoctor``: a doctor linked now can open it."""
    out = []
    for repo in _repos(db):
        for report in repo.of_patient(patient.uid):
            if not access.patient_may_read(report, patient.uid):
                continue
            sent = any(
                access.doctor_delivery(repo, db, report, d["doctorUid"], patient.uid) is not None
                for d in repo.deliveries(report["id"])
                if isinstance(d.get("doctorUid"), str)
            )
            out.append(
                PatientReportOut(
                    id=report["id"],
                    firstDay=report["firstDay"],
                    lastDay=report["lastDay"],
                    generatedAt=_seconds(report.get("generatedAt")) or 0,
                    sentToDoctor=sent,
                    test=bool(report.get("test")),
                )
            )
    return sorted(out, key=lambda r: (r.generatedAt, r.id), reverse=True)


@router.get("/me/reports/{report_id}/pdf")
def my_report_pdf(
    report_id: str = REPORT_ID,
    lang: Literal["en", "ar"] = LANG,
    patient: CurrentUser = Depends(require_patient),
    db=Depends(get_db),
    now: datetime = Depends(get_now),
):
    repo, report = _report(db, report_id)
    if not access.patient_may_read(report, patient.uid):
        raise _not_found()
    response = _pdf_response(db, repo.collection, report, lang)
    repo.event(report_id, "viewed", at=now, actor=f"patient:{patient.uid}", lang=lang)
    return response


# ---------------------------------------------------------------- the doctor's side


def _doctor_out(repo: DoctorRepository, doctor_uid: str, seq: int, patient_uid: str, report, delivery) -> DoctorReportOut:
    return DoctorReportOut(
        id=report["id"],
        patientId=seq,
        firstDay=report["firstDay"],
        lastDay=report["lastDay"],
        generatedAt=_seconds(report.get("generatedAt")) or 0,
        deliveredAt=_seconds(delivery.get("deliveredAt")) or 0,
        reviewed=repo.is_acknowledged(doctor_uid, patient_uid, f"report-{report['id']}"),
        test=bool(report.get("test")),
    )


def _doctor_reports(db, repo: DoctorRepository, doctor_uid: str, seq: int, patient_uid: str) -> list[DoctorReportOut]:
    return [
        _doctor_out(repo, doctor_uid, seq, patient_uid, report, delivery)
        for reports in _repos(db)
        for report, delivery in access.doctor_reports(reports, db, doctor_uid, patient_uid)
    ]


@router.get("/reports", response_model=list[DoctorReportOut])
def received_reports(
    doctor: CurrentUser = Depends(require_doctor),
    db=Depends(get_db),
    repo: DoctorRepository = Depends(get_repository),
):
    """Every report the doctor may open now, across their linked patients, newest first."""
    out = []
    for link in repo.linked_patients(doctor.uid):
        out += _doctor_reports(db, repo, doctor.uid, link["seq"], link["id"])
    return sorted(out, key=lambda r: (r.deliveredAt, r.id), reverse=True)


@router.get("/patients/{patient_id}/reports", response_model=list[DoctorReportOut])
def patient_reports(
    patient_id: int,
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    db=Depends(get_db),
    repo: DoctorRepository = Depends(get_repository),
):
    """The reports of one linked patient the doctor may open now, newest first."""
    out = _doctor_reports(db, repo, doctor.uid, patient_id, patient_uid)
    return sorted(out, key=lambda r: (r.deliveredAt, r.id), reverse=True)


@router.get("/patients/{patient_id}/reports/{report_id}/pdf")
def patient_report_pdf(
    report_id: str = REPORT_ID,
    lang: Literal["en", "ar"] = LANG,
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    db=Depends(get_db),
    now: datetime = Depends(get_now),
):
    repo, report = _report(db, report_id)
    if access.doctor_delivery(repo, db, report, doctor.uid, patient_uid) is None:
        raise _not_found()
    response = _pdf_response(db, repo.collection, report, lang)
    repo.event(report_id, "downloaded", at=now, actor=f"doctor:{doctor.uid}", lang=lang)
    return response


# ---------------------------------------------------------------- the job (for a hosted scheduler)


@router.post("/internal/reports/run", include_in_schema=False)
def run_reports(
    x_reports_token: str | None = Header(None),
    db=Depends(get_db),
    zone: tzinfo = Depends(get_clinic_zone),
    now: datetime = Depends(get_now),
):
    """Runs the reporting job. Disabled (404) unless REPORTS_JOB_TOKEN is set; the header must match it."""
    expected = settings.REPORTS_JOB_TOKEN
    if not expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not x_reports_token or not hmac.compare_digest(x_reports_token.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid job token")
    result = run_due_reports(
        db,
        FirestorePdfStore(db),
        now=now,
        zone=zone,
        max_attempts=settings.REPORTS_MAX_ATTEMPTS,
        patient_alerts=settings.REPORTS_PATIENT_ALERTS,
    )
    return result.to_dict()
