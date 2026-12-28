"""The signed-in patient's A1 fasting glucose forecast (Phase 5.4). SYNTHETIC TEST ACCOUNTS ONLY.

    POST /api/v1/me/glucose-forecast/fasting          (no body, no patient id: the caller's own data only)

Flow (each step only when the previous one passed; nothing is stored, nothing is retried):

1. ``require_patient``: a valid Firebase token of a PATIENT account (doctors and caregivers: 403). The uid comes
   only from the token; the request body and query string are ignored.
2. ``GLUCOSE_FORECAST_ROUTE_ENABLED`` (off by default): off -> 503, before any read.
3. Synthetic provenance (D-01): the injected ``SyntheticAccountVerifier``; the production default
   ``NoVerifiedSyntheticAccounts`` verifies nobody. Not verified, missing or failing -> ``needs_action``, and NOTHING
   of the account (profile, readings) is read.
4. The caller's own profile (saved time zone) and readings: ``patients/{uid}/readings``, newest first, at most
   ``READING_READ_LIMIT`` documents. All readings are read (not only ``timing == "fasting"``) so that Phase 5.2 sees
   and reports ambiguous ones instead of a query silently skipping them. More than the limit -> ``needs_action``
   ``reading_history_too_large`` (nothing is cut silently).
5. Phase 5.2 ``prepare_fasting_request`` (selection, D-02..D-05, newest 400 sent oldest first).
6. Phase 5.3 ``run_fasting_forecast``: at most ONE call to the ML service, only when step 5 is ready; the client is
   created only then.
7. Phase 5.5: a ``ready`` result, or an ML-decided ``not_available`` with a ``predictionId``, is stored in
   ``patients/{uid}/glucoseForecasts`` (create-only, deterministic id; app/services/glucose_forecast/records.py).
   The answer is then rebuilt FROM THE STORED RECORD, so it always matches what is persisted: an identical earlier
   (or concurrent) request's record is returned unchanged, with its own ``predictionId`` / ``generatedAt``. Saving
   fails -> 503 (a forecast is never shown as stored when it is not). Nothing else is ever stored.

Every outcome is HTTP 200 with ``status`` ``ready`` / ``not_available`` / ``needs_action`` /
``temporarily_unavailable`` (they are results of the forecast, like the ML service's own 200 ``not_available``).
HTTP errors keep their usual meaning: 401 / 403 (who), 503 (route off, the backend's own Firestore cannot be
reached, or the forecast could not be saved - the existing convention, fixed messages, no details).
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, status
from google.api_core.exceptions import GoogleAPIError, RetryError

from app.auth.deps import require_patient
from app.auth.models import CurrentUser
from app.core.config import settings
from app.core.firebase import get_db
from app.repositories.account_repository import AccountRepository
from app.repositories.doctor_repository import DoctorRepository
from app.repositories.glucose_forecast_repository import GlucoseForecastRepository, StoredForecastMissing
from app.schemas.glucose_forecast import (EvaluationReferenceOut, FastingForecastOut, ForecastMethodOut,
                                          GlucoseForecastOut, LabelsOut, ReasonOut, RetryOut)
from app.services.glucose_forecast.client import GlucoseForecastClient, glucose_forecast_client_from_settings
from app.services.glucose_forecast.outcomes import (ForecastNeedsAction, ForecastNotAvailable, ForecastReady,
                                                    ForecastResult, ForecastTemporarilyUnavailable,
                                                    run_fasting_forecast)
from app.services.glucose_forecast.provenance import SyntheticAccountVerifier, check_synthetic_account
from app.services.glucose_forecast.records import (StoredForecastInvalid, build_record, is_persistable,
                                                   result_from_record)
from app.services.glucose_forecast.selection import PRODUCTION_VERIFIER, A1Ready, prepare_fasting_request

logger = logging.getLogger(__name__)
router = APIRouter(tags=["glucose forecast (synthetic test accounts only)"])

# Enough for years of daily fasting readings plus other manual readings (A1 sends at most 400). A larger history is
# refused with needs_action rather than cut: a cut could hide a duplicate day or an invalid reading.
READING_READ_LIMIT = 5000
_PROVENANCE_CODES = {"unverified": "synthetic_provenance_unverified",
                     "verifier_unavailable": "synthetic_verifier_unavailable"}


# ------------------------------------------------------------------------------------------------ dependencies
def get_route_enabled() -> bool:
    return settings.GLUCOSE_FORECAST_ROUTE_ENABLED


def get_synthetic_verifier() -> SyntheticAccountVerifier:
    """Production: verifies nobody. Only tests replace it (a trusted registry needs its own authorisation)."""
    return PRODUCTION_VERIFIER


def get_reading_repository(db=Depends(get_db)) -> DoctorRepository:
    # DoctorRepository is the existing reader of patients/{uid}/readings (the doctor routes use it too).
    return DoctorRepository(db)


def get_account_repository(db=Depends(get_db)) -> AccountRepository:
    return AccountRepository(db)


def get_forecast_repository(db=Depends(get_db)) -> GlucoseForecastRepository:
    return GlucoseForecastRepository(db)


_client: GlucoseForecastClient | None = None
_client_made = False
_client_lock = threading.Lock()


def _forecast_client() -> GlucoseForecastClient | None:
    """One client per process, made on first use; None when ML_SERVICE_ENABLED is off. Raises when misconfigured."""
    global _client, _client_made
    with _client_lock:
        if not _client_made:
            _client = glucose_forecast_client_from_settings(settings)
            _client_made = True
        return _client


def get_client_provider() -> Callable[[], GlucoseForecastClient | None]:
    return _forecast_client


def get_now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------------------------ helpers
def _storage_unavailable() -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Glucose readings cannot be reached right now")


def _db(call, *args, **kwargs):
    """Run a repository call; Firestore failures become 503 without internal details (as in meal_analyses.py)."""
    try:
        return call(*args, **kwargs)
    except (GoogleAPIError, RetryError, ConnectionError, TimeoutError) as e:
        logger.error("Firestore error in glucose forecast: %s", type(e).__name__)
        raise _storage_unavailable() from None


def _not_saved() -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The glucose forecast could not be saved. Try again.")


def _persist(repo: GlucoseForecastRepository, uid: str, result, preparation: A1Ready):
    """Store the result (or find the identical one already stored) and return the STORED forecast."""
    try:
        record_id, record = build_record(result, preparation, uid)
    except (ValueError, StoredForecastInvalid):
        logger.error("Glucose forecast record could not be built")
        raise _not_saved() from None
    try:
        _, stored = repo.create_or_get(uid, record_id, record)
    except (GoogleAPIError, RetryError, ConnectionError, TimeoutError, StoredForecastMissing) as e:
        logger.error("Firestore error saving glucose forecast: %s", type(e).__name__)
        raise _not_saved() from None
    try:
        return result_from_record(stored, patient_uid=uid, expected=record)
    except StoredForecastInvalid:
        logger.error("Stored glucose forecast record is not valid")
        raise _not_saved() from None


def _labels(synthetic_basis: bool, clinical_use: bool, note: str | None = None) -> LabelsOut:
    return LabelsOut(syntheticBasis=synthetic_basis, clinicalUse=clinical_use, note=note)


def to_response(result: ForecastResult, *, older_readings_not_sent: int = 0) -> GlucoseForecastOut:
    """The normalised result as the app sees it (only the fields listed in app/schemas/glucose_forecast.py)."""
    if isinstance(result, ForecastReady):
        ref = result.evaluation_reference
        forecast = FastingForecastOut(
            valueMgDl=result.value_mg_dl, unit=result.unit, predictionId=result.prediction_id,
            generatedAt=result.generated_at,
            method=ForecastMethodOut(id=result.method_id, version=result.method_version, kind=result.method_kind),
            readingsUsed=result.readings_used, historyReadings=result.history_readings,
            olderReadingsNotSent=older_readings_not_sent, latestReadingAt=result.latest_reading_at,
            latestReadingAgeHours=result.latest_reading_age_hours,
            spanOfReadingsUsedDays=result.span_of_readings_used_days, requestedAt=result.requested_at,
            timeZone=result.time_zone,
            evaluationReference=EvaluationReferenceOut(          # "source" (an internal file path) is left out
                basis=ref["basis"], testPatients=ref["test_patients"], testForecasts=ref["test_forecasts"],
                pooledMaeMgDl=ref["pooled_mae_mg_dl"], pooledRmseMgDl=ref["pooled_rmse_mg_dl"],
                perPatientMaeMedianMgDl=ref["per_patient_mae_median_mg_dl"], note=ref["note"]))
        return GlucoseForecastOut(status="ready", contractVersion=result.contract_version,
                                  requestId=result.request_id, correlationId=result.correlation_id or None,
                                  forecast=forecast,
                                  labels=_labels(result.synthetic_basis, result.clinical_use, result.label_note))
    if isinstance(result, ForecastNotAvailable):
        return GlucoseForecastOut(
            status="not_available", contractVersion=result.contract_version, requestId=result.request_id,
            correlationId=result.correlation_id, decidedBy=result.decided_by,
            labels=_labels(result.synthetic_basis, result.clinical_use),
            reasons=[ReasonOut(code=r.code, required=r.required, provided=r.provided) for r in result.reasons])
    if isinstance(result, ForecastNeedsAction):
        reasons = [ReasonOut(code=r.code, readingIds=list(r.reading_ids) or None,
                             localDates=list(r.local_dates) or None) for r in result.reasons]
        if not reasons:
            reasons = [ReasonOut(code=c) for c in result.codes]
        if result.ml_issue_codes:
            reasons = [ReasonOut(code=c, fields=[f]) for c, f in zip(result.ml_issue_codes, result.ml_issue_fields)]
        return GlucoseForecastOut(status="needs_action", correlationId=result.correlation_id, cause=None,
                                  detail=",".join(result.codes), reasons=reasons)
    if isinstance(result, ForecastTemporarilyUnavailable):
        return GlucoseForecastOut(
            status="temporarily_unavailable", correlationId=result.correlation_id, cause=result.cause,
            detail=result.detail, retry=RetryOut(guidance=result.retry_guidance,
                                                 afterSeconds=result.retry_after_seconds,
                                                 outcomeUncertain=result.outcome_uncertain))
    raise TypeError("unknown forecast result")


# ------------------------------------------------------------------------------------------------ route
@router.post("/me/glucose-forecast/fasting", response_model=GlucoseForecastOut, response_model_exclude_none=True)
def forecast_my_next_fasting_glucose(
    patient: CurrentUser = Depends(require_patient),
    enabled: bool = Depends(get_route_enabled),
    verifier: SyntheticAccountVerifier = Depends(get_synthetic_verifier),
    readings_repo: DoctorRepository = Depends(get_reading_repository),
    accounts: AccountRepository = Depends(get_account_repository),
    forecasts: GlucoseForecastRepository = Depends(get_forecast_repository),
    client_provider: Callable[[], GlucoseForecastClient | None] = Depends(get_client_provider),
    now: datetime = Depends(get_now),
):
    """EXPERIMENTAL, SYNTHETIC TEST ACCOUNTS ONLY: the ML service's estimate of the caller's next fasting glucose
    (mean of the last 7 fasting readings). Not clinical advice, not for insulin, medication or dose decisions."""
    if not enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Glucose forecasting is not available")
    uid = patient.uid                                       # the token's uid: the only identity used below

    provenance = check_synthetic_account(verifier, uid)
    if provenance != "verified":                            # nothing of the account is read
        return to_response(ForecastNeedsAction(codes=(_PROVENANCE_CODES[provenance],)))

    profile = _db(accounts.profile, uid)
    docs = _db(readings_repo.readings, uid, limit=READING_READ_LIMIT + 1)
    if len(docs) > READING_READ_LIMIT:
        return to_response(ForecastNeedsAction(codes=("reading_history_too_large",)))

    preparation = prepare_fasting_request(patient_uid=uid, profile=profile, readings=docs, requested_at=now,
                                          verifier=verifier)
    client = None
    if isinstance(preparation, A1Ready):
        try:
            client = client_provider()
        except Exception as e:                              # misconfigured client: never a guess, never a call
            logger.error("Glucose forecast client could not be created: %s", type(e).__name__)
            return to_response(ForecastTemporarilyUnavailable(cause="configuration_error", retry_guidance="never"))
    result = run_fasting_forecast(preparation, client)
    older = preparation.older_readings_not_sent if isinstance(preparation, A1Ready) else 0
    if isinstance(preparation, A1Ready) and is_persistable(result):
        result, older = _persist(forecasts, uid, result, preparation)
    return to_response(result, older_readings_not_sent=older)
