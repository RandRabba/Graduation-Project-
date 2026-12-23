"""Everything a Doctor Dashboard page shows, in ONE request (read only).

Before, a page asked ~9 routes per linked patient plus a few shared ones (58 requests for 6 patients), and every one of
them verified the token, read the doctor's role and looked up the doctor's links again; most of the ~3.5 s page load
was that repeated work. ``GET /dashboard`` checks the doctor once, lists the doctor's linked patients once, and runs
the SAME route functions as before for each of them (same data, same shapes, same limits, same doctor-patient scoping),
in a small thread pool. Nothing is cached: every call reads Firestore again.

``GET /sos`` does the same for the SOS calls alone, which the dashboard always reads fresh.

The per-patient routes stay as they are (the dashboard falls back to them with an older backend, and other pages use
them); nothing here writes, except what those routes already did (``read_chat`` makes a missing conversation, and
``linked_patients`` numbers a link made before numbers existed).
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder

from app.access.doctor_access import get_repository
from app.api.v1 import chat as chat_api
from app.api.v1 import clinical as clinical_api
from app.api.v1 import doses as doses_api
from app.api.v1 import me as me_api
from app.api.v1 import patients as patients_api
from app.api.v1 import reminders as reminders_api
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.repositories.chat_repository import ChatRepository
from app.repositories.clinical_repository import ClinicalRepository
from app.repositories.doctor_repository import DoctorRepository
from app.repositories.reminder_repository import ReminderRepository
from app.services import doctor_service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["doctor"])

# Per patient: the dashboard's key → the same route function as GET /patients/{id}/<route>, with the same defaults
_PER_PATIENT = ("readings", "meals", "consultations", "doses", "requests", "ins", "chat", "sos", "weights", "deletedAlerts")
_WORKERS = 8


def _links(doctor: CurrentUser, repo: DoctorRepository) -> list[dict]:
    return sorted(repo.linked_patients(doctor.uid), key=lambda link: link["seq"])


@router.get("/dashboard")
def dashboard_data(
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
    chat: ChatRepository = Depends(chat_api.get_chat_repository),
    clinical: ClinicalRepository = Depends(clinical_api.get_clinical_repository),
    reminders: ReminderRepository = Depends(reminders_api.get_reminder_repository),
):
    """``{doctor, patients, readings, meals, consultations, doses, requests, ins, chat, sos, weights,
    deletedAlerts, reminders, reviewed}``: per-patient parts are ``{patientNumber: [...]}``, exactly what the separate routes answer
    (doctor_dashboard/js/data/http.js loadFromApi). A patient whose weights or deleted alerts cannot be read gets
    ``null`` there (as the dashboard already handles); any other failure fails the request, like a failed page load before."""
    links = _links(doctor, repo)
    now, zone = doses_api.get_now(), doses_api.get_clinic_zone()

    def one(kind: str, uid: str):
        if kind == "readings":
            return patients_api.patient_readings(patient_uid=uid, repo=repo, limit=500, since=None)
        if kind in ("meals", "requests"):
            return []   # not stored yet: the same empty list as their routes
        if kind == "consultations":
            return clinical_api.read_consultations(patient_uid=uid, doctor=doctor, clinical=clinical, limit=500)
        if kind == "doses":
            return doses_api.read_doses(doctor=doctor, patient_uid=uid, repo=repo, clinical=clinical, now=now, zone=zone, days=30)
        if kind == "ins":
            return chat_api.read_instructions(doctor=doctor, patient_uid=uid, chat=chat, limit=200)
        if kind == "chat":
            return chat_api.read_chat(doctor=doctor, patient_uid=uid, chat=chat, limit=200)
        if kind == "sos":
            return patients_api.patient_sos(patient_uid=uid, repo=repo, limit=50)
        if kind == "deletedAlerts":
            try:
                return patients_api.patient_deleted_alerts(patient_uid=uid, repo=repo, limit=50)
            except Exception:
                logger.exception("Could not read a patient's deleted alerts")
                return None
        if kind == "weights":
            try:
                return patients_api.patient_weights(patient_uid=uid, repo=repo, limit=200, since=None)
            except Exception:
                logger.exception("Could not read a patient's weights")
                return None
        raise ValueError(kind)

    jobs = [(kind, str(link["seq"]), link["id"]) for link in links for kind in _PER_PATIENT]
    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        shared = {
            "patients": pool.submit(lambda: {str(link["seq"]): doctor_service.patient_out(repo.user_profile(link["id"]), link) for link in links}),
            "reminders": pool.submit(reminders_api.list_reminders, doctor=doctor, links=repo, reminders=reminders),
            "reviewed": pool.submit(chat_api.reviewed_notifications, doctor=doctor, repo=repo),
            "doctor": pool.submit(me_api.doctor_profile, doctor=doctor, repo=repo),
        }
        futures = [(kind, seq, pool.submit(one, kind, uid)) for kind, seq, uid in jobs]
        out = {kind: {} for kind in _PER_PATIENT}
        for kind, seq, future in futures:
            out[kind][seq] = future.result()
        out.update({k: f.result() for k, f in shared.items()})
    return jsonable_encoder(out)


@router.get("/sos")
def all_sos(
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
):
    """The SOS calls of every patient linked to this doctor, ``{patientNumber: [...]}``, read fresh (the same answer as
    ``GET /patients/{id}/sos`` for each)."""
    links = _links(doctor, repo)
    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        futures = {str(link["seq"]): pool.submit(patients_api.patient_sos, patient_uid=link["id"], repo=repo, limit=50) for link in links}
        return jsonable_encoder({seq: f.result() for seq, f in futures.items()})
