"""The doctor's side of the chat and the medical instructions of a patient, and reviewing notifications.

The conversation lives in Firestore (``conversations/...``, see ``chat_repository.py``). The doctor
reads and writes it here with the doctor's token; the patient reads and writes it from the Patient App
with the patient's own token, under the Firestore rules. Per-patient routes need the patient to be
linked to the calling doctor (otherwise 404).
"""

from fastapi import APIRouter, Depends, Path, Query, status

from app.access.doctor_access import get_repository, linked_patient_uid
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.chat_repository import ChatRepository
from app.repositories.doctor_repository import DoctorRepository
from app.schemas.doctor import ChatEntry, ChatIn, InstructionEntry, InstructionIn
from app.services import doctor_service

router = APIRouter(tags=["doctor"])


def get_chat_repository(db=Depends(get_db)) -> ChatRepository:
    return ChatRepository(db)


@router.get("/patients/{patient_id}/chat", response_model=list[ChatEntry])
def read_chat(
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
    limit: int = Query(200, ge=1, le=1000, description="Newest messages to return"),
):
    """The conversation, oldest first: ``[["doctor" or "patient", text, Unix seconds], ...]``.

    The dashboard asks for this for every patient when it loads, so this is also where the
    conversation of an older link (made before chat existed) gets created.
    """
    chat.ensure_conversation(doctor.uid, patient_uid, doctor.name or doctor.email)
    entries = (doctor_service.chat_entry(m) for m in chat.messages(doctor.uid, patient_uid, limit=limit))
    return [e for e in entries if e is not None]


@router.post("/patients/{patient_id}/chat", response_model=ChatEntry, status_code=status.HTTP_201_CREATED)
def send_chat_message(
    body: ChatIn,
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
):
    """The doctor writes to the patient. Answers with the stored message."""
    chat.ensure_conversation(doctor.uid, patient_uid, doctor.name or doctor.email)
    stored = chat.add_doctor_message(doctor.uid, patient_uid, body.text)
    return doctor_service.chat_entry(stored)


@router.get("/patients/{patient_id}/instructions", response_model=list[InstructionEntry])
def read_instructions(
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
    limit: int = Query(200, ge=1, le=1000, description="Newest instructions to return"),
):
    """This doctor's instructions to the patient, newest first: ``[[text, Unix seconds], ...]``."""
    entries = (doctor_service.instruction_entry(i) for i in chat.instructions(doctor.uid, patient_uid, limit=limit))
    return [e for e in entries if e is not None]


@router.post("/patients/{patient_id}/instructions", response_model=InstructionEntry, status_code=status.HTTP_201_CREATED)
def add_instruction(
    body: InstructionIn,
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
):
    """The doctor gives the patient a medical instruction. The Patient App shows it. Answers with the stored one."""
    chat.ensure_conversation(doctor.uid, patient_uid, doctor.name or doctor.email)
    return doctor_service.instruction_entry(chat.add_instruction(doctor.uid, patient_uid, body.text))


@router.post("/patients/{patient_id}/notifications/{notification_id}/ack", status_code=status.HTTP_204_NO_CONTENT)
def acknowledge_notification(
    notification_id: str = Path(min_length=1, max_length=200, description="The dashboard's notification id"),
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    repo: DoctorRepository = Depends(get_repository),
):
    """The doctor reviewed a notification (opening a conversation reviews its messages)."""
    repo.acknowledge(doctor.uid, patient_uid, notification_id)
