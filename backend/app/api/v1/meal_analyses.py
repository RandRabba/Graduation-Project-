"""Meal analysis API (Meal Analysis, Phase 3).

Patient (own records only; the uid comes from the token, never from the URL):
    POST /meals/analyses?clientRequestId=...       analyse a meal photo (raw image body, image/jpeg|png|webp)
    GET  /meals/analyses                           own analyses (pending and confirmed; discarded on request)
    GET  /meals/analyses/{id}                      one own analysis
    PUT  /meals/analyses/{id}/confirmation         confirm, optionally with corrections (again = edit)
    POST /meals/analyses/{id}/discard              discard
    GET  /meals/history                            own confirmed meals by local day (D1, read only)
    GET  /meals/daily-nutrition?date=YYYY-MM-DD    one local day's consumed nutrition context (D2, read only)

Doctor (only patients linked to the doctor, by the doctor's patient number; otherwise 404; confirmed meals only):
    GET  /patients/{patient_id}/meals              confirmed meals in the dashboard's shape
    GET  /patients/{patient_id}/meal-analyses      confirmed analyses in full
    GET  /patients/{patient_id}/meal-analyses/{id}

Caregivers get 403 on all of them (require_patient / require_doctor).

PHOTO PRIVACY: the photo is read from the request body into memory, analysed, and dropped. It is never stored
(Firestore, Storage, disk), cached, logged or returned; stored records contain only the analysis.
"""
from __future__ import annotations

import logging
import threading
from datetime import date as Date
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from google.api_core.exceptions import GoogleAPIError, RetryError

from app.access.doctor_access import linked_patient_uid
from app.auth.deps import require_patient
from app.auth.models import CurrentUser
from app.core.config import settings
from app.core.firebase import get_db
from app.repositories.account_repository import AccountRepository
from app.repositories.meal_analysis_repository import PROCESSING, MealAnalysisRepository
from app.schemas.meal_analysis import (CLIENT_REQUEST_ID_PATTERN, ConfirmationIn, DashboardMealOut,
                                       MealAnalysisListOut, MealAnalysisRecordOut)
from app.schemas.daily_nutrition import DailyNutritionOut
from app.schemas.meal_history import MealHistoryOut
from app.services.meal_analysis.daily_nutrition import (DailyTargetSource, NoApprovedDailyTargetSource,
                                                        build_daily_nutrition, day_span)
from app.services.meal_analysis.history import build_history, records_retrieved_for
from app.services.meal_analysis.image import ImageProcessingError
from app.services.meal_analysis.records import (ConfirmationError, StoredRecordError, build_confirmation,
                                                dashboard_meal, new_record, record_out)
from app.services.meal_analysis.service import MealAnalysisService, meal_analysis_service_from_settings
from app.services.meal_analysis.vision import VisionServiceError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["meal analysis"])

ACCEPTED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
STALE_PROCESSING = timedelta(minutes=10)     # a placeholder older than this belongs to an abandoned analysis
RecordId = Path(pattern=CLIENT_REQUEST_ID_PATTERN, description="The analysis id (the upload's clientRequestId)")


# ------------------------------------------------------------------------------------------------ dependencies
def get_meal_repository(db=Depends(get_db)) -> MealAnalysisRepository:
    return MealAnalysisRepository(db)


def get_account_repository(db=Depends(get_db)) -> AccountRepository:
    return AccountRepository(db)


_service: MealAnalysisService | None = None
_service_lock = threading.Lock()


def get_meal_service() -> MealAnalysisService:
    """One service per process (the Bahrain dataset is loaded once). Tests replace this dependency."""
    global _service
    with _service_lock:
        if _service is None:
            try:
                _service = meal_analysis_service_from_settings(settings)
            except Exception:
                logger.exception("Meal analysis service could not be started")
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Meal analysis is not available")
        return _service


def get_now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------------------ helpers
def _unavailable() -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Meal analyses cannot be reached right now")


def _db(call, *args, **kwargs):
    """Run a repository call; Firestore failures become 503 without internal details."""
    try:
        return call(*args, **kwargs)
    except (GoogleAPIError, RetryError, ConnectionError, TimeoutError) as e:
        logger.error("Firestore error in meal analysis: %s", type(e).__name__)
        raise _unavailable() from None


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Meal analysis not found")


def _out(doc) -> MealAnalysisRecordOut:
    try:
        return record_out(doc)
    except StoredRecordError:
        logger.error("Unreadable meal analysis document %s", doc.get("id"))
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The stored meal analysis cannot be read")


def _own(repo, uid: str, record_id: str) -> dict:
    doc = _db(repo.get, uid, record_id)
    if doc is None or doc.get("status") == PROCESSING or doc.get("patientUid") != uid:
        raise _not_found()
    return doc


async def _read_photo(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, "The image file is too large")
    buffer = bytearray()
    async for chunk in request.stream():
        buffer += chunk
        if len(buffer) > limit:
            buffer.clear()
            raise HTTPException(413, "The image file is too large")
    if not buffer:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The request has no image")
    photo = bytes(buffer)
    buffer[:] = b"\0" * len(buffer)
    return photo


# ------------------------------------------------------------------------------------------------ patient
@router.post("/meals/analyses", response_model=MealAnalysisRecordOut, status_code=status.HTTP_201_CREATED,
             openapi_extra={"requestBody": {"required": True, "content": {
                 t: {"schema": {"type": "string", "format": "binary"}} for t in sorted(ACCEPTED_CONTENT_TYPES)}}})
async def submit_meal_photo(
    request: Request,
    response: Response,
    client_request_id: str = Query(alias="clientRequestId", pattern=CLIENT_REQUEST_ID_PATTERN,
                                   description="A new random id per photo (8-64 letters, digits, - or _). Sending "
                                               "the same id again returns the same analysis instead of a new one."),
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    service: MealAnalysisService = Depends(get_meal_service),
    now: datetime = Depends(get_now),
):
    """Analyse a meal photo sent as the raw request body. The photo is processed in memory and never stored;
    the stored analysis waits for the patient's confirmation (``pending_review``). 201 for a new analysis, 200 when
    ``clientRequestId`` was already used (the earlier analysis is returned and the photo is not analysed again)."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in ACCEPTED_CONTENT_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send the photo as image/jpeg, image/png or "
                                                                    "image/webp")
    uid = patient.uid

    def existing_or_reserve():
        doc = repo.get(uid, client_request_id)
        if doc is None:
            return None if repo.reserve(uid, client_request_id, now) else repo.get(uid, client_request_id)
        if doc.get("status") == PROCESSING:
            created = doc.get("createdAt")
            if isinstance(created, datetime) and created < now - STALE_PROCESSING:
                repo.take_over_stale(uid, client_request_id, now)
                return None
        return doc

    doc = await run_in_threadpool(_db, existing_or_reserve)
    if doc is not None:
        if doc.get("status") == PROCESSING or doc.get("patientUid") != uid:
            raise HTTPException(status.HTTP_409_CONFLICT, "This photo is still being analysed")
        response.status_code = status.HTTP_200_OK
        return _out(doc)

    try:
        photo = await _read_photo(request, settings.MEAL_IMAGE_MAX_UPLOAD_BYTES)
        try:
            result = await run_in_threadpool(service.analyze, photo)
        finally:
            del photo                                  # drop the only reference to the upload
    except BaseException as exc:
        await run_in_threadpool(_release_quietly, repo, uid, client_request_id)
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, ImageProcessingError):
            code = 413 if exc.too_large else status.HTTP_400_BAD_REQUEST
            raise HTTPException(code, exc.message) from None
        if isinstance(exc, VisionServiceError):
            raise HTTPException(exc.http_status, exc.message) from None
        if isinstance(exc, Exception):
            logger.error("Meal analysis failed: %s", type(exc).__name__)
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The meal could not be analysed") from None
        raise

    data = new_record(uid, result, now)
    try:
        await run_in_threadpool(_db, repo.save, uid, client_request_id, data)
    except HTTPException:
        await run_in_threadpool(_release_quietly, repo, uid, client_request_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The analysis could not be saved. Try again.")
    return _out({"id": client_request_id, **data})


def _release_quietly(repo, uid, record_id):
    try:
        repo.release(uid, record_id)
    except Exception as e:      # the placeholder then expires after STALE_PROCESSING
        logger.error("Could not release a meal analysis placeholder: %s", type(e).__name__)


@router.get("/meals/analyses", response_model=MealAnalysisListOut)
def list_my_analyses(
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    status_filter: str | None = Query(None, alias="status", pattern="^(pending_review|confirmed|discarded)$"),
    limit: int = Query(50, ge=1, le=200),
):
    """The patient's own analyses, newest first. Discarded ones only with ``status=discarded``."""
    docs = _db(repo.list_for_patient, patient.uid, limit=limit if status_filter is None else 500)
    items = []
    for doc in docs:
        state = doc.get("status")
        if state == PROCESSING or doc.get("patientUid") != patient.uid:
            continue
        if (status_filter and state != status_filter) or (status_filter is None and state == "discarded"):
            continue
        try:
            items.append(record_out(doc))
        except StoredRecordError:
            logger.error("Skipping unreadable meal analysis document %s", doc.get("id"))
        if len(items) >= limit:
            break
    return MealAnalysisListOut(items=tuple(items))


@router.get("/meals/analyses/{record_id}", response_model=MealAnalysisRecordOut)
def get_my_analysis(
    record_id: str = RecordId,
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
):
    return _out(_own(repo, patient.uid, record_id))


@router.get("/meals/history", response_model=MealHistoryOut)
def my_meal_history(
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    now: datetime = Depends(get_now),
    since: int | None = Query(None, ge=0, description="Only meals eaten at or after this Unix time (seconds)"),
    limit: int = Query(500, ge=1, le=2000),
):
    """The signed-in patient's own CONFIRMED meals, on the local day of each meal's own time zone snapshot (D1).

    Read only. Pending, processing and discarded analyses are never history. One record is one meal (its latest
    revision). Meals whose local date is not known are in ``undated_meals``; possible duplicates are only flagged;
    unexpected documents are listed in ``excluded_records``. No day totals (D2)."""
    since_time = datetime.fromtimestamp(since, tz=timezone.utc) if since is not None else None
    docs = _db(repo.eaten_at_documents, patient.uid, limit=limit, since=since_time)
    return build_history(docs, patient_uid=patient.uid, since=since_time, now=now, limit=limit)


DAILY_QUERY_LIMIT = 2000


def get_daily_target_source() -> DailyTargetSource:
    """No daily target source is approved yet: never targets, never defaults. Tests replace this dependency."""
    return NoApprovedDailyTargetSource()


@router.get("/meals/daily-nutrition", response_model=DailyNutritionOut)
def my_daily_nutrition(
    day: Date = Query(alias="date", description="The local date (YYYY-MM-DD); each meal is on its own zone's day"),
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    targets_source: DailyTargetSource = Depends(get_daily_target_source),
    now: datetime = Depends(get_now),
):
    """The signed-in patient's consumed nutrition for one local day, from their recorded CONFIRMED meals (D2).

    Read only. Missing values are never 0: each nutrient is ``complete``, ``partial`` (only the known part) or
    ``unknown``. Remaining is computed only from an approved daily target (none is approved yet) and a complete
    consumed value. No advice."""
    start, end = day_span(day)
    docs = _db(repo.eaten_at_documents, patient.uid, limit=DAILY_QUERY_LIMIT, since=start)
    history = build_history(docs, patient_uid=patient.uid, since=start, now=now, limit=DAILY_QUERY_LIMIT)
    excluded = {x.record_id for x in history.excluded_records}
    in_span = []
    for d in docs:
        if str(d.get("id")) in excluded:
            t = d.get("confirmedEatenAt")
            if not isinstance(t, datetime) or t.tzinfo is None or start <= t < end:
                in_span.append(str(d.get("id")))
    try:
        targets, reason = targets_source.targets_for(patient.uid, day)
    except Exception:
        logger.exception("Daily target source failed")
        targets, reason = None, "target_source_error"
    return build_daily_nutrition(
        history, day, patient_uid=patient.uid, now=now,
        records_retrieved=records_retrieved_for(day, docs, since=start, now=now, limit=DAILY_QUERY_LIMIT),
        excluded_in_span=tuple(in_span), targets=targets, targets_reason=reason)


@router.put("/meals/analyses/{record_id}/confirmation", response_model=MealAnalysisRecordOut)
def confirm_analysis(
    body: ConfirmationIn = Body(...),
    record_id: str = RecordId,
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    service: MealAnalysisService = Depends(get_meal_service),
    accounts: AccountRepository = Depends(get_account_repository),
    now: datetime = Depends(get_now),
):
    """Confirm the meal, optionally with corrections. Confirming again replaces the previous confirmation
    (``revision`` + 1); the AI result itself is never changed. A discarded analysis cannot be confirmed (409).

    ``device_time_zone`` (optional) is the phone's IANA zone; the backend decides and stores the meal's time zone
    snapshot (``time_zone``, ``time_zone_source``). The same ``eaten_at`` keeps the earlier snapshot."""
    doc = _own(repo, patient.uid, record_id)
    if doc.get("status") == "discarded":
        raise HTTPException(status.HTTP_409_CONFLICT, "A discarded meal analysis cannot be confirmed")
    record = _out(doc)
    previous = record.confirmation.revision if record.confirmation else 0
    # The caller's own profile (uid from the token), for the profile time zone of the snapshot.
    profile = _db(accounts.profile, patient.uid)
    try:
        confirmation = build_confirmation(service, record.ai_result, body, previous_revision=previous, now=now,
                                          previous=record.confirmation, profile=profile)
    except ConfirmationError as e:
        raise HTTPException(422, str(e)) from None
    updated = {k: v for k, v in doc.items() if k not in ("id", "confirmedEatenAt")}
    updated.update({"status": "confirmed", "updatedAt": now, "confirmation": confirmation.model_dump(mode="json"),
                    "confirmedEatenAt": confirmation.eaten_at, "discardedAt": None})
    _db(repo.save, patient.uid, record_id, updated)
    return _out({"id": record_id, **updated})


@router.post("/meals/analyses/{record_id}/discard", response_model=MealAnalysisRecordOut)
def discard_analysis(
    record_id: str = RecordId,
    patient: CurrentUser = Depends(require_patient),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    now: datetime = Depends(get_now),
):
    """Discard an analysis (pending or confirmed). It leaves the patient's list and the doctor's meals at once;
    discarding again changes nothing."""
    doc = _own(repo, patient.uid, record_id)
    if doc.get("status") == "discarded":
        return _out(doc)
    updated = {k: v for k, v in doc.items() if k not in ("id", "confirmedEatenAt")}
    updated.update({"status": "discarded", "updatedAt": now, "discardedAt": now})
    _db(repo.save, patient.uid, record_id, updated)
    return _out({"id": record_id, **updated})


# ------------------------------------------------------------------------------------------------ doctor
@router.get("/patients/{patient_id}/meals", response_model=list[DashboardMealOut], tags=["doctor"])
def patient_meals(
    patient_uid: str = Depends(linked_patient_uid),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    limit: int = Query(500, ge=1, le=2000),
    since: int | None = Query(None, ge=0, description="Only meals eaten at or after this Unix time (seconds)"),
):
    """The patient's CONFIRMED meals, newest first, in the dashboard's meal shape. Pending and discarded analyses
    are never included."""
    since_time = datetime.fromtimestamp(since, tz=timezone.utc) if since is not None else None
    out = []
    for doc in _db(repo.confirmed_meals, patient_uid, limit=limit, since=since_time):
        try:
            out.append(dashboard_meal(doc))
        except StoredRecordError:
            logger.error("Skipping unreadable meal analysis document %s", doc.get("id"))
    return out


@router.get("/patients/{patient_id}/meal-analyses", response_model=MealAnalysisListOut, tags=["doctor"])
def patient_meal_analyses(
    patient_uid: str = Depends(linked_patient_uid),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
    limit: int = Query(100, ge=1, le=500),
):
    """The patient's confirmed analyses in full (AI result, corrections, sources), newest meal first."""
    items = []
    for doc in _db(repo.confirmed_meals, patient_uid, limit=limit):
        try:
            items.append(record_out(doc))
        except StoredRecordError:
            logger.error("Skipping unreadable meal analysis document %s", doc.get("id"))
    return MealAnalysisListOut(items=tuple(items))


@router.get("/patients/{patient_id}/meal-analyses/{record_id}", response_model=MealAnalysisRecordOut,
            tags=["doctor"])
def patient_meal_analysis(
    record_id: str = RecordId,
    patient_uid: str = Depends(linked_patient_uid),
    repo: MealAnalysisRepository = Depends(get_meal_repository),
):
    doc = _db(repo.get, patient_uid, record_id)
    if doc is None or doc.get("status") != "confirmed" or doc.get("patientUid") != patient_uid:
        raise _not_found()
    return _out(doc)
