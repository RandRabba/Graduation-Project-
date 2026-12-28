"""Response of POST /api/v1/me/glucose-forecast/fasting (Phase 5.4). SYNTHETIC TEST DATA ONLY.

One shape for the four outcomes of app/services/glucose_forecast/outcomes.py; ``status`` says which parts are set:

* ``ready``: ``forecast`` (the ML service's synthetic-only estimate and its metadata) and ``labels``;
* ``not_available``: ``reasons`` (contract codes with ``required`` / ``provided``) and ``decidedBy``;
* ``needs_action``: ``reasons`` (codes; the patient's own reading ids / local dates / ML field paths);
* ``temporarily_unavailable``: ``cause`` and ``retry``.

Only fields of the normalised results are exposed, plus ``olderReadingsNotSent`` from the Phase 5.2 preparation
(how many older, validated readings were not sent because of the 400-reading cap). Never: ML messages, keys, stack
traces, paths, the uid, or anything of another patient. Field names are camelCase like the other app-facing schemas.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ForecastMethodOut(_Out):
    id: str
    version: str
    kind: str


class EvaluationReferenceOut(_Out):
    """Aggregate results on SYNTHETIC held-out test data (D5): not an interval or confidence for this forecast."""
    basis: str
    testPatients: int
    testForecasts: int
    pooledMaeMgDl: float
    pooledRmseMgDl: float
    perPatientMaeMedianMgDl: float
    note: str


class FastingForecastOut(_Out):
    valueMgDl: float
    unit: Literal["mg/dL"]
    predictionId: str
    generatedAt: str
    method: ForecastMethodOut
    readingsUsed: int
    historyReadings: int
    olderReadingsNotSent: int
    latestReadingAt: str
    latestReadingAgeHours: float
    spanOfReadingsUsedDays: float
    requestedAt: str
    timeZone: str
    evaluationReference: EvaluationReferenceOut


class LabelsOut(_Out):
    syntheticBasis: bool
    clinicalUse: bool
    note: str | None = None


class ReasonOut(_Out):
    code: str
    required: int | None = None
    provided: int | None = None
    readingIds: list[str] | None = None
    localDates: list[str] | None = None
    fields: list[str | None] | None = None


class RetryOut(_Out):
    guidance: Literal["never", "later", "after_retry_after", "at_most_once"]
    afterSeconds: int | None = None
    outcomeUncertain: bool = False


class GlucoseForecastOut(_Out):
    status: Literal["ready", "not_available", "needs_action", "temporarily_unavailable"]
    contractVersion: str | None = None
    requestId: str | None = None
    correlationId: str | None = None
    forecast: FastingForecastOut | None = None
    labels: LabelsOut | None = None
    decidedBy: Literal["ml_service", "backend"] | None = None
    reasons: list[ReasonOut] = []
    cause: str | None = None
    detail: str | None = None
    retry: RetryOut | None = None
