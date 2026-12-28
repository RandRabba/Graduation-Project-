"""GMP patient information: allergies, dietary restrictions, sex, height / weight (patient and linked doctor) and
clinician-entered NUTRITION targets (linked doctors only). Rules and what GMP receives: app/services/patient_info.py.

Patient (Firebase patient token; the uid of the token, never a body field)
    GET  /me/patient-info                          own records + what GMP would receive (gmp_view)
    PUT  /me/patient-info/allergies                AllergiesIn          -> review_status patient_reported
    PUT  /me/patient-info/dietary-restrictions     RestrictionsIn       -> patient_reported
    PUT  /me/patient-info/sex                      SexIn
    POST /me/patient-info/measurements             MeasurementIn (height cm / weight kg, measured_on)
    GET  /me/nutrition-targets                     the target set GMP uses (read only)
Doctor (doctor token; the patient must be linked to this doctor - otherwise 404, like the other per-patient routes)
    GET  /patients/{patient_id}/patient-info
    PUT  /patients/{patient_id}/patient-info/allergies | dietary-restrictions | sex   -> clinician_entered
    POST /patients/{patient_id}/patient-info/allergies/review | dietary-restrictions/review
         {"supplied_at": <the version reviewed>}   -> clinician_reviewed (content unchanged)
    POST /patients/{patient_id}/patient-info/measurements
    GET  /patients/{patient_id}/nutrition-targets
    POST /patients/{patient_id}/nutrition-targets                       NutritionTargetsIn -> draft
    PUT  /patients/{patient_id}/nutrition-targets/{target_id}           edit own draft
    POST /patients/{patient_id}/nutrition-targets/{target_id}/submit    draft -> pending_approval
    POST /patients/{patient_id}/nutrition-targets/{target_id}/approve   pending -> approved (configured approvers)
    POST /patients/{patient_id}/nutrition-targets/{target_id}/reject    pending -> rejected {"reason"}
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import AwareDatetime, BaseModel, ConfigDict

from app.access.doctor_access import linked_patient_uid
from app.auth.deps import require_doctor, require_patient
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.gmp_data_repository import GmpDataRepository
from app.repositories.patient_info_repository import PatientInfoRepository
from app.schemas.patient_info import (AllergiesIn, MeasurementIn, NutritionTargetsIn, RejectIn, RestrictionsIn,
                                      SexIn)
from app.services import patient_info as svc

router = APIRouter(tags=["patient-info"])
TARGET_ID = Path(pattern=r"^[A-Za-z0-9]{1,64}$")


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplied_at: AwareDatetime


def get_patient_info_repository(db=Depends(get_db)) -> PatientInfoRepository:
    return PatientInfoRepository(db)


def get_context_repository(db=Depends(get_db)) -> GmpDataRepository:
    return GmpDataRepository(db)


def get_now() -> datetime:
    return datetime.now(timezone.utc)


def _refused(exc: svc.TransitionRefused):
    raise HTTPException(status_code=exc.status, detail=exc.detail)


def _info(repo: PatientInfoRepository, uid: str) -> dict[str, Any]:
    return {"sections": repo.sections(uid), "measurements": repo.measurements(uid), "target_sets": repo.target_sets(uid)}


def _overview(repo, ctx: GmpDataRepository, uid: str) -> dict[str, Any]:
    info = _info(repo, uid)
    consultations = [c for d in ctx.linked_doctors(uid) for c in ctx.consultations(d, uid)]
    return {"patient_uid": uid, **info, "gmp_view": svc.gmp_view(info, ctx.profile(uid) or {}, consultations, uid)}


# ------------------------------------------------------------------------------------------------ patient
@router.get("/me/patient-info")
def my_patient_info(patient: CurrentUser = Depends(require_patient),
                    repo: PatientInfoRepository = Depends(get_patient_info_repository),
                    ctx: GmpDataRepository = Depends(get_context_repository)):
    out = _overview(repo, ctx, patient.uid)
    out.pop("target_sets")                       # the patient sees the set GMP uses, not drafts (GET nutrition-targets)
    return out


@router.put("/me/patient-info/allergies")
def my_allergies(body: AllergiesIn, patient: CurrentUser = Depends(require_patient),
                 repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return repo.put_section(patient.uid, "allergies", svc.section_record(body.model_dump(), uid=patient.uid,
                                                                         role=svc.ROLE_PATIENT, now=now))


@router.put("/me/patient-info/dietary-restrictions")
def my_restrictions(body: RestrictionsIn, patient: CurrentUser = Depends(require_patient),
                    repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return repo.put_section(patient.uid, "dietary_restrictions",
                            svc.section_record(body.model_dump(), uid=patient.uid, role=svc.ROLE_PATIENT, now=now))


@router.put("/me/patient-info/sex")
def my_sex(body: SexIn, patient: CurrentUser = Depends(require_patient),
           repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return repo.put_section(patient.uid, "sex", svc.section_record(body.model_dump(), uid=patient.uid,
                                                                   role=svc.ROLE_PATIENT, now=now))


@router.post("/me/patient-info/measurements", status_code=201)
def my_measurement(body: MeasurementIn, patient: CurrentUser = Depends(require_patient),
                   repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    try:
        record = svc.measurement_record(body, uid=patient.uid, role=svc.ROLE_PATIENT, now=now)
    except svc.TransitionRefused as exc:
        _refused(exc)
    return repo.add_measurement(patient.uid, record)


@router.get("/me/nutrition-targets")
def my_nutrition_targets(patient: CurrentUser = Depends(require_patient),
                         repo: PatientInfoRepository = Depends(get_patient_info_repository)):
    current = svc.current_target_record(repo.target_sets(patient.uid))
    return {"current": current}


# ------------------------------------------------------------------------------------------------- doctor
@router.get("/patients/{patient_id}/patient-info")
def patient_info(patient_uid: str = Depends(linked_patient_uid), doctor: CurrentUser = Depends(require_doctor),
                 repo: PatientInfoRepository = Depends(get_patient_info_repository),
                 ctx: GmpDataRepository = Depends(get_context_repository)):
    return _overview(repo, ctx, patient_uid)


def _doctor_section(name, body, patient_uid, doctor, repo, now):
    return repo.put_section(patient_uid, name, svc.section_record(body.model_dump(), uid=doctor.uid,
                                                                  role=svc.ROLE_CLINICIAN, now=now))


@router.put("/patients/{patient_id}/patient-info/allergies")
def doctor_allergies(body: AllergiesIn, patient_uid: str = Depends(linked_patient_uid),
                     doctor: CurrentUser = Depends(require_doctor),
                     repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _doctor_section("allergies", body, patient_uid, doctor, repo, now)


@router.put("/patients/{patient_id}/patient-info/dietary-restrictions")
def doctor_restrictions(body: RestrictionsIn, patient_uid: str = Depends(linked_patient_uid),
                        doctor: CurrentUser = Depends(require_doctor),
                        repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _doctor_section("dietary_restrictions", body, patient_uid, doctor, repo, now)


@router.put("/patients/{patient_id}/patient-info/sex")
def doctor_sex(body: SexIn, patient_uid: str = Depends(linked_patient_uid),
               doctor: CurrentUser = Depends(require_doctor),
               repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _doctor_section("sex", body, patient_uid, doctor, repo, now)


def _review(name, body: ReviewIn, patient_uid, doctor, repo, now):
    try:
        record = svc.reviewed_record(repo.section(patient_uid, name), expected_supplied_at=body.supplied_at,
                                     doctor_uid=doctor.uid, now=now)
    except svc.TransitionRefused as exc:
        _refused(exc)
    return repo.put_section(patient_uid, name, record)


@router.post("/patients/{patient_id}/patient-info/allergies/review")
def review_allergies(body: ReviewIn, patient_uid: str = Depends(linked_patient_uid),
                     doctor: CurrentUser = Depends(require_doctor),
                     repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _review("allergies", body, patient_uid, doctor, repo, now)


@router.post("/patients/{patient_id}/patient-info/dietary-restrictions/review")
def review_restrictions(body: ReviewIn, patient_uid: str = Depends(linked_patient_uid),
                        doctor: CurrentUser = Depends(require_doctor),
                        repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _review("dietary_restrictions", body, patient_uid, doctor, repo, now)


@router.post("/patients/{patient_id}/patient-info/measurements", status_code=201)
def doctor_measurement(body: MeasurementIn, patient_uid: str = Depends(linked_patient_uid),
                       doctor: CurrentUser = Depends(require_doctor),
                       repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    try:
        record = svc.measurement_record(body, uid=doctor.uid, role=svc.ROLE_CLINICIAN, now=now)
    except svc.TransitionRefused as exc:
        _refused(exc)
    return repo.add_measurement(patient_uid, record)


# --------------------------------------------------------------------------------------- nutrition targets
@router.get("/patients/{patient_id}/nutrition-targets")
def list_targets(patient_uid: str = Depends(linked_patient_uid), doctor: CurrentUser = Depends(require_doctor),
                 repo: PatientInfoRepository = Depends(get_patient_info_repository)):
    sets = repo.target_sets(patient_uid)
    current = svc.current_target_record(sets)
    return {"target_sets": sets, "current_id": current["id"] if current else None}


@router.post("/patients/{patient_id}/nutrition-targets", status_code=201)
def create_targets(body: NutritionTargetsIn, patient_uid: str = Depends(linked_patient_uid),
                   doctor: CurrentUser = Depends(require_doctor),
                   repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return repo.create_target_set(patient_uid, svc.new_target_record(body, doctor_uid=doctor.uid, now=now))


def _transition(repo, patient_uid, target_id, change):
    try:
        out = repo.transition_target_set(patient_uid, target_id, change)
    except svc.TransitionRefused as exc:
        _refused(exc)
    if out is None:
        raise HTTPException(status_code=404, detail="Target set not found")
    return out


@router.put("/patients/{patient_id}/nutrition-targets/{target_id}")
def edit_targets(body: NutritionTargetsIn, target_id: str = TARGET_ID,
                 patient_uid: str = Depends(linked_patient_uid), doctor: CurrentUser = Depends(require_doctor),
                 repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _transition(repo, patient_uid, target_id, svc.edit_draft(body, doctor.uid, now))


@router.post("/patients/{patient_id}/nutrition-targets/{target_id}/submit")
def submit_targets(target_id: str = TARGET_ID, patient_uid: str = Depends(linked_patient_uid),
                   doctor: CurrentUser = Depends(require_doctor),
                   repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _transition(repo, patient_uid, target_id, svc.submit(doctor.uid, now))


@router.post("/patients/{patient_id}/nutrition-targets/{target_id}/approve")
def approve_targets(target_id: str = TARGET_ID, patient_uid: str = Depends(linked_patient_uid),
                    doctor: CurrentUser = Depends(require_doctor),
                    repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _transition(repo, patient_uid, target_id, svc.approve(doctor.uid, now))


@router.post("/patients/{patient_id}/nutrition-targets/{target_id}/reject")
def reject_targets(body: RejectIn, target_id: str = TARGET_ID, patient_uid: str = Depends(linked_patient_uid),
                   doctor: CurrentUser = Depends(require_doctor),
                   repo: PatientInfoRepository = Depends(get_patient_info_repository), now=Depends(get_now)):
    return _transition(repo, patient_uid, target_id, svc.reject(doctor.uid, body.reason, now))
