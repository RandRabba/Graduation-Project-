"""The doctor's side of the chat and the medical instructions of a patient, and reviewing notifications.

The conversation lives in Firestore (``conversations/...``, see ``chat_repository.py``). The doctor
reads and writes it here with the doctor's token; the patient reads and writes it from the Patient App
with the patient's own token, under the Firestore rules. Per-patient routes need the patient to be
linked to the calling doctor (otherwise 404).
"""

import asyncio
import json
import logging
import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.access.doctor_access import get_repository, linked_patient_uid
from app.auth.deps import require_doctor
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.chat_repository import ChatRepository, MessageIdTaken
from app.repositories.doctor_repository import DoctorRepository
from app.schemas.doctor import ChatEntry, ChatMessageIn, InstructionEntry, InstructionIn, ReviewedOut
from app.services import doctor_service, push

logger = logging.getLogger(__name__)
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


# ---- Real time: new messages of ONE conversation, pushed as they are stored ----------------------------
# The dashboard keeps this stream open while a conversation is on screen (js/data/chatstream.js). It uses
# Firestore's real-time listener on the server (Admin SDK), so the Firestore rules stay as they are (doctors
# never read conversations from the browser) and the same checks as every other route apply: a doctor's
# token, and a patient linked to that doctor. The link is checked again at every heartbeat, so an unlinked
# patient's stream ends within STREAM_HEARTBEAT seconds; a stream ends after STREAM_MAX_SECONDS so that a
# token is never used much longer than it is valid (the dashboard reconnects with a fresh one).
STREAM_HEARTBEAT = 15
STREAM_MAX_SECONDS = 25 * 60


@router.get("/patients/{patient_id}/chat/stream")
async def stream_chat(
    request: Request,
    patient_id: int = Path(ge=1, le=2**31 - 1),
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
    repo: DoctorRepository = Depends(get_repository),
):
    """Server-sent events: ``event: message`` with ``{"id", "who", "text", "at"}`` for every new message of
    this conversation (the patient's and the doctor's own), and a comment line every STREAM_HEARTBEAT
    seconds. Messages already stored are not repeated: the dashboard reads them with GET .../chat."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def on_message(doc):
        entry = doctor_service.chat_entry(doc)
        if entry is not None:
            who, text, at = entry
            loop.call_soon_threadsafe(queue.put_nowait, {"id": str(doc.get("id", "")), "who": who, "text": text, "at": at})

    watch = await run_in_threadpool(chat.watch_messages, doctor.uid, patient_uid, on_message)

    async def events():
        started = time.monotonic()
        try:
            yield "retry: 3000\n\n"
            while time.monotonic() - started < STREAM_MAX_SECONDS:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=STREAM_HEARTBEAT)
                    yield f"event: message\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    # still this doctor's patient? (an unlink ends the stream)
                    if await run_in_threadpool(repo.patient_uid_for, doctor.uid, patient_id) != patient_uid:
                        yield "event: end\ndata: {}\n\n"
                        break
                    yield ": ping\n\n"
        finally:
            try:
                watch.unsubscribe()
            except Exception:  # the listener is already closed
                pass

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---- Real time: the doctor's inbox, new messages of ALL the doctor's linked patients, one stream -----------------
# The dashboard keeps this stream open on every page (js/ui/layout.js): the Chat badge, the conversation list (last
# message, unread count, order) and a short notice follow each new patient message at once. One Firestore listener
# serves all conversations of the doctor (ChatRepository.watch_doctor_inbox); each message is checked against the
# doctor's CURRENT links before it is sent, so an unlinked patient's messages never come through.


@router.get("/chat/inbox/stream")
async def stream_inbox(
    request: Request,
    since: float | None = Query(default=None, ge=0, le=2**40),
    doctor: CurrentUser = Depends(require_doctor),
    chat: ChatRepository = Depends(get_chat_repository),
    repo: DoctorRepository = Depends(get_repository),
):
    """Server-sent events: ``event: message`` with ``{"pid", "id", "who", "text", "at"}`` for every new message in a
    conversation with one of this doctor's linked patients (the patient's and the doctor's own, so other tabs follow
    too), and a comment line every STREAM_HEARTBEAT seconds. ``since`` (Unix seconds): the messages stored from then
    on are sent first (what the dashboard missed while connecting). 501 when the database cannot run the inbox query:
    the dashboard then refreshes its list periodically instead."""
    try:
        await run_in_threadpool(chat.check_inbox, doctor.uid)
    except Exception:  # e.g. a database that would need an index for it
        logger.exception("The doctor inbox query cannot run")
        return JSONResponse(status_code=status.HTTP_501_NOT_IMPLEMENTED, content={"detail": "Inbox unavailable"})
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    watch = await run_in_threadpool(
        chat.watch_doctor_inbox, doctor.uid, lambda doc: loop.call_soon_threadsafe(queue.put_nowait, doc), since
    )

    async def events():
        started, sent = time.monotonic(), set()
        try:
            yield "retry: 3000\n\n"
            while time.monotonic() - started < STREAM_MAX_SECONDS:
                if await request.is_disconnected():
                    break
                try:
                    doc = await asyncio.wait_for(queue.get(), timeout=STREAM_HEARTBEAT)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                entry = doctor_service.chat_entry(doc)
                if entry is None or doc["id"] in sent:
                    continue
                # still this doctor's patient? (checked for every message: links can change while the stream is open)
                pid = await run_in_threadpool(repo.link_seq, doctor.uid, doc["patientUid"])
                if pid is None:
                    continue
                sent.add(doc["id"])
                who, text, at = entry
                item = {"pid": pid, "id": doc["id"], "who": who, "text": text, "at": at}
                yield f"event: message\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            try:
                watch.unsubscribe()
            except Exception:  # the listener is already closed
                pass

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/patients/{patient_id}/chat", response_model=ChatEntry, status_code=status.HTTP_201_CREATED)
def send_chat_message(
    body: ChatMessageIn,
    background: BackgroundTasks,
    doctor: CurrentUser = Depends(require_doctor),
    patient_uid: str = Depends(linked_patient_uid),
    chat: ChatRepository = Depends(get_chat_repository),
    db=Depends(get_db),
):
    """The doctor writes to the patient. Answers with the stored message. With the dashboard's own message
    ``id``, sending the same message again stores nothing new (409 if that id is another message).

    Once stored, the patient's Android devices get a push notification ("new message from your doctor", no
    content), after the answer is sent: the doctor never waits for it, and a failed push never undoes the
    message. Only for a message stored by this call, so a repeated send never notifies twice."""
    chat.ensure_conversation(doctor.uid, patient_uid, doctor.name or doctor.email)
    try:
        stored = chat.add_doctor_message(doctor.uid, patient_uid, body.text, body.id)
    except MessageIdTaken:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This message id is already used") from None
    if stored.get("created"):
        background.add_task(push.notify_doctor_message, db, patient_uid, stored["id"])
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


@router.get("/notifications/reviewed", response_model=dict[str, list[ReviewedOut]])
def reviewed_notifications(
    doctor: CurrentUser = Depends(require_doctor),
    repo: DoctorRepository = Depends(get_repository),
):
    """Every notification this doctor has reviewed, per linked patient number:
    ``{"1": [{id, at}], ...}`` (``at``: Unix seconds). Read from the marks that
    ``POST .../notifications/{id}/ack`` stores, so a review survives closing the browser.
    Only this doctor's marks and only for patients linked to this doctor."""
    out: dict[str, list[ReviewedOut]] = {}
    for link in repo.linked_patients(doctor.uid):
        marks = []
        for a in repo.acknowledgements(doctor.uid, link["id"]):
            at = a.get("at")
            marks.append(ReviewedOut(id=a["id"], at=int(at.timestamp()) if hasattr(at, "timestamp") else None))
        out[str(link["seq"])] = marks
    return out

