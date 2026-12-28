"""Phase 5.5: the stored form of an A1 forecast. PURE: no Firestore (the repository writes), no HTTP.

    is_persistable(result) -> bool
    input_fingerprint(request, reading_ids) -> str          sha256 hex
    record_id_for(fingerprint, method_id, method_version, contract_version) -> "a1-<sha256 hex>"
    build_record(result, preparation, patient_uid) -> (record_id, record)
    result_from_record(record, *, patient_uid, expected) -> (ForecastReady | ForecastNotAvailable, older_not_sent)

What is stored (decision of the Phase 5.5 review): ``ready`` results, and ``not_available`` results DECIDED BY THE ML
SERVICE that carry a valid ``predictionId``. Never: a backend-decided ``not_available`` (nothing was predicted),
``needs_action``, ``temporarily_unavailable``.

Where: ``patients/{uid}/glucoseForecasts/{recordId}``, written only by the backend (Admin SDK). The Firestore rules
have NO rule for it (decision R0), so no app can read or write it; a future history route serves it.

Record id = ``a1-`` + sha256(fingerprint | method id | method version | contract version). The same readings with
the same method version always give the same id, so a repeated request finds the existing record (``create()``),
and a new method version or changed readings give a NEW record: history is never overwritten.

Fingerprint = sha256 of canonical JSON of: method ``a1``, contract version, unit, data use, time zone and, for every
reading SENT (oldest first), its id, UTC time and value. ``request_id`` and ``requested_at`` are left out (they
differ on every call). The record keeps the reading ids and the fingerprint, never reading values or documents
(decision: enough for traceability; a later edit or deletion of a reading is detectable, not reconstructable).

Times from the ML answer and the request are stored as the contract's exact ISO-8601 UTC strings, so the response
rebuilt from a record is byte-identical to the stored forecast; ``createdAt`` is the Firestore server timestamp.
Reserved, NOT written in this phase: ``invalidatedAt``, ``invalidationReason``.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from types import MappingProxyType
from typing import Any, Mapping

from .outcomes import ForecastNotAvailable, ForecastReady, NotAvailableReason
from .selection import A1Ready

RECORD_VERSION = 1
COLLECTION = "glucoseForecasts"
PREDICTION_ID_RE = re.compile(r"pred_[0-9a-f]{32}")
RECORD_ID_RE = re.compile(r"a1-[0-9a-f]{64}")
_UTC_TEXT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z")
SERVER_TIMESTAMP_FIELD = "createdAt"           # set by the repository (Firestore server time)
RESERVED_FIELDS = frozenset({"invalidatedAt", "invalidationReason"})

COMMON_FIELDS = frozenset({
    "recordVersion", "patientUid", "method", "status", "predictionId", "contractVersion", "methodId",
    "methodVersion", "requestId", "correlationId", "requestedAt", "timeZone",
    "dataUse", "syntheticBasis", "clinicalUse", "readingIds", "inputFingerprint", "olderReadingsNotSent",
})
# methodKind / generatedAt: only ready results carry them (Phase 5.3 ForecastNotAvailable does not, and 5.3 is
# not changed); a not_available record is dated by its createdAt.
READY_FIELDS = COMMON_FIELDS | {"methodKind", "generatedAt", "labelNote", "valueMgDl", "unit", "readingsUsed",
                                "historyReadings",
                                "latestReadingAt", "latestReadingAgeHours", "spanOfReadingsUsedDays",
                                "evaluationReference"}
NOT_AVAILABLE_FIELDS = COMMON_FIELDS | {"reasons"}
EVALUATION_FIELDS = {"basis": "basis", "test_patients": "testPatients", "test_forecasts": "testForecasts",
                     "pooled_mae_mg_dl": "pooledMaeMgDl", "pooled_rmse_mg_dl": "pooledRmseMgDl",
                     "per_patient_mae_median_mg_dl": "perPatientMaeMedianMgDl", "note": "note"}


class StoredForecastInvalid(ValueError):
    """A stored record is not a valid forecast record of this patient and input (never shown, never repaired)."""


# ================================================================================================ what to store
def is_persistable(result: Any) -> bool:
    if isinstance(result, ForecastReady):
        return bool(PREDICTION_ID_RE.fullmatch(result.prediction_id))
    if isinstance(result, ForecastNotAvailable):
        return result.decided_by == "ml_service" and isinstance(result.prediction_id, str) \
            and bool(PREDICTION_ID_RE.fullmatch(result.prediction_id))
    return False


def input_fingerprint(request: Mapping[str, Any], reading_ids: tuple[str, ...] | list[str]) -> str:
    readings = request["readings"]
    if len(readings) != len(reading_ids):
        raise ValueError("one reading id per reading sent is required")
    canonical = {"method": "a1", "contract_version": request["contract_version"], "unit": request["unit"],
                 "data_use": request["data_use"], "time_zone": request["time_zone"],
                 "readings": [[rid, r["at"], r["value"]] for rid, r in zip(reading_ids, readings)]}
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_id_for(fingerprint: str, method_id: str, method_version: str, contract_version: str) -> str:
    key = "|".join((fingerprint, method_id, method_version, contract_version))
    return "a1-" + hashlib.sha256(key.encode("utf-8")).hexdigest()


# ================================================================================================ build
def build_record(result: ForecastReady | ForecastNotAvailable, preparation: A1Ready,
                 patient_uid: str) -> tuple[str, dict[str, Any]]:
    """The record to store for a persistable result (without ``createdAt``, which the repository adds)."""
    if not is_persistable(result):
        raise ValueError("only ready results and ML-decided not_available results with a predictionId are stored")
    request = preparation.request
    if result.request_id != request["request_id"]:
        raise ValueError("the result does not belong to this request")
    fingerprint = input_fingerprint(request, preparation.reading_ids)
    common = {
        "recordVersion": RECORD_VERSION, "patientUid": patient_uid, "method": "a1", "status": result.status,
        "predictionId": result.prediction_id, "contractVersion": result.contract_version,
        "methodId": result.method_id, "methodVersion": result.method_version,
        "requestId": request["request_id"], "correlationId": result.correlation_id,
        "requestedAt": request["requested_at"], "timeZone": request["time_zone"], "dataUse": request["data_use"],
        "syntheticBasis": result.synthetic_basis, "clinicalUse": result.clinical_use,
        "readingIds": list(preparation.reading_ids), "inputFingerprint": fingerprint,
        "olderReadingsNotSent": preparation.older_readings_not_sent,
    }
    if isinstance(result, ForecastReady):
        ref = result.evaluation_reference
        record = {**common, "methodKind": result.method_kind, "generatedAt": result.generated_at,
                  "labelNote": result.label_note, "valueMgDl": result.value_mg_dl, "unit": result.unit,
                  "readingsUsed": result.readings_used, "historyReadings": result.history_readings,
                  "latestReadingAt": result.latest_reading_at,
                  "latestReadingAgeHours": result.latest_reading_age_hours,
                  "spanOfReadingsUsedDays": result.span_of_readings_used_days,
                  # aggregate synthetic metrics only; "source" (an internal ML file path) is never stored
                  "evaluationReference": {camel: ref[snake] for snake, camel in EVALUATION_FIELDS.items()}}
    else:
        record = {**common, "reasons": [{"code": r.code, "required": r.required, "provided": r.provided}
                              for r in result.reasons]}
    record_id = record_id_for(fingerprint, record["methodId"], record["methodVersion"], record["contractVersion"])
    check_record(record, patient_uid=patient_uid)
    return record_id, record


# ================================================================================================ check / read
def _is_text(value: Any, max_len: int = 300) -> bool:
    return isinstance(value, str) and 0 < len(value) <= max_len


def _is_count(value: Any, minimum: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def check_record(record: Mapping[str, Any], *, patient_uid: str) -> None:
    """Raise StoredForecastInvalid unless ``record`` is exactly a valid record of ``patient_uid``."""
    def fail(why: str):
        raise StoredForecastInvalid(why)

    if not isinstance(record, Mapping):
        fail("not a document")
    keys = set(record) - {SERVER_TIMESTAMP_FIELD}
    status = record.get("status")
    expected = READY_FIELDS if status == "ready" else NOT_AVAILABLE_FIELDS if status == "not_available" else None
    if expected is None:
        fail("status")
    if keys & RESERVED_FIELDS:
        fail("invalidation fields are not written in this phase")
    if keys != expected:
        fail("fields")
    if record["recordVersion"] != RECORD_VERSION or record["method"] != "a1" or record["dataUse"] != "synthetic_test":
        fail("kind")
    if record["patientUid"] != patient_uid:
        fail("owner")
    if record["syntheticBasis"] is not True or record["clinicalUse"] is not False:
        fail("labels")
    if not PREDICTION_ID_RE.fullmatch(str(record["predictionId"])) or record["contractVersion"] != "1.0":
        fail("ids")
    for name in ("methodId", "methodVersion", "requestId", "correlationId", "timeZone"):
        if not _is_text(record[name], 128):
            fail(name)
    times = ("requestedAt", "generatedAt", "latestReadingAt") if status == "ready" else ("requestedAt",)
    for name in times:
        if not isinstance(record[name], str) or not _UTC_TEXT_RE.fullmatch(record[name]):
            fail(name)
    ids = record["readingIds"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 400 or not all(_is_text(i, 200) for i in ids):
        fail("readingIds")
    if not re.fullmatch(r"[0-9a-f]{64}", str(record["inputFingerprint"])) or not _is_count(record["olderReadingsNotSent"]):
        fail("fingerprint")
    if status == "ready":
        if not _is_text(record["methodKind"], 64):
            fail("methodKind")
        if not _is_number(record["valueMgDl"]) or record["unit"] != "mg/dL" or not _is_text(record["labelNote"], 400):
            fail("value")
        if not (_is_count(record["readingsUsed"], 1) and record["historyReadings"] == len(ids)
                and record["readingsUsed"] <= record["historyReadings"]):
            fail("counts")
        if not (_is_number(record["latestReadingAgeHours"]) and _is_number(record["spanOfReadingsUsedDays"])):
            fail("age")
        ref = record["evaluationReference"]
        if not isinstance(ref, Mapping) or set(ref) != set(EVALUATION_FIELDS.values()):
            fail("evaluationReference")
    else:
        reasons = record["reasons"]
        if not isinstance(reasons, list) or not reasons or not all(
                isinstance(r, Mapping) and set(r) == {"code", "required", "provided"}
                and r["code"] in ("insufficient_history", "prediction_out_of_supported_range") for r in reasons):
            fail("reasons")


def result_from_record(record: Mapping[str, Any], *, patient_uid: str,
                       expected: Mapping[str, Any] | None = None) -> tuple[ForecastReady | ForecastNotAvailable, int]:
    """The canonical result of a stored record (what the API returns), and its ``olderReadingsNotSent``.

    ``expected`` (the record this request would have written) must agree on the deduplication key: the same input
    fingerprint, method id / version and contract version; otherwise StoredForecastInvalid."""
    check_record(record, patient_uid=patient_uid)
    if expected is not None:
        for name in ("inputFingerprint", "methodId", "methodVersion", "contractVersion", "patientUid", "readingIds"):
            if record[name] != expected[name]:
                raise StoredForecastInvalid(f"stored record does not match this request ({name})")
    if record["status"] == "ready":
        ref = record["evaluationReference"]
        result = ForecastReady(
            contract_version=record["contractVersion"], request_id=record["requestId"],
            prediction_id=record["predictionId"], generated_at=record["generatedAt"], method_id=record["methodId"],
            method_version=record["methodVersion"], method_kind=record["methodKind"],
            value_mg_dl=float(record["valueMgDl"]), readings_used=record["readingsUsed"],
            history_readings=record["historyReadings"], latest_reading_at=record["latestReadingAt"],
            latest_reading_age_hours=float(record["latestReadingAgeHours"]),
            span_of_readings_used_days=float(record["spanOfReadingsUsedDays"]),
            requested_at=record["requestedAt"], time_zone=record["timeZone"],
            reading_ids=tuple(record["readingIds"]), synthetic_basis=True, clinical_use=False,
            label_note=record["labelNote"],
            evaluation_reference=MappingProxyType({snake: ref[camel] for snake, camel in EVALUATION_FIELDS.items()}),
            correlation_id=record["correlationId"])
    else:
        result = ForecastNotAvailable(
            decided_by="ml_service",
            reasons=tuple(NotAvailableReason(r["code"], r["required"], r["provided"]) for r in record["reasons"]),
            contract_version=record["contractVersion"], request_id=record["requestId"],
            prediction_id=record["predictionId"], method_id=record["methodId"],
            method_version=record["methodVersion"], synthetic_basis=True, clinical_use=False,
            correlation_id=record["correlationId"])
    return result, record["olderReadingsNotSent"]
