# Glucose forecast client (Phase 5.1)

The main backend's client for the **independent glucose ML service** (the `ml_service/` of the ML repository).
Only **A1** (next fasting glucose) is supported; A2 (CGM) is deferred (decision D-02).

> **SYNTHETIC TEST DATA ONLY — NOT CLINICAL EVIDENCE.** The ML service serves `data_use: "synthetic_test"` only
> (decision D-01). Never pass real patient readings to this client. It cannot tell real readings from synthetic
> ones, so this rule is the caller's responsibility.

Flow: Patient app → main backend → ML service → main backend → app. The apps never talk to the ML service and
never see its URL or key. The ML service never reads Firestore.

**Not part of this stage:** a route, choosing readings from Firestore, the patient's time zone, storing
predictions, and Flutter. Each needs its own authorisation. The client never computes, adjusts or invents a
prediction or a `not_available`, and it never retries or waits.

## Files

| file | purpose |
|---|---|
| `client.py` | `build_fasting_request`, `GlucoseForecastClient.predict_fasting`, `glucose_forecast_client_from_settings`, `FastingForecastOutcome` |
| `errors.py` | the typed failures (table below) |
| `transport.py` | the replaceable `Transport` interface and the real `HttpxTransport` |
| `schemas.py` | hash check of the vendored schemas and a strict validator for the subset of JSON Schema they use |
| `contract_v1_0/*.schema.json` | the ML contract 1.0 schemas: `FastingForecastRequest`, `FastingForecastResponse`, `ErrorResponse` |
| `tests/ml_client_fakes.py` | the fake transport for tests |
| `tests/fixtures/ml_glucose_a1_responses.json` | real ML answers to synthetic requests |
| `tests/test_glucose_forecast_client.py` | the tests |

## Configuration (`backend/.env`)

| setting | default | meaning |
|---|---|---|
| `ML_SERVICE_ENABLED` | `false` | When off, `glucose_forecast_client_from_settings` returns `None`. |
| `ML_SERVICE_BASE_URL` | empty | `http(s)://host[:port]` with no path. Plain `http` is accepted only for `127.0.0.1`, `localhost` and `::1`; any other host needs `https`. |
| `ML_SERVICE_API_KEY` | empty | The ML service's own `DMS_ML_API_KEY`. It is sent only as the `X-API-Key` header and never appears in logs, errors or `repr`. Never commit it. |
| `ML_SERVICE_CONNECT_TIMEOUT_SECONDS` | `1` (allowed 0.1–10) | A loopback connection opens in microseconds, so 1 s already means the service is down. A short value fails fast, so a patient never waits on a dead service. |
| `ML_SERVICE_READ_TIMEOUT_SECONDS` | `5` (allowed 0.5–60) | A1 inference takes milliseconds, and the ML service's own body timeout is 10 s. A longer value would only hide problems; a much shorter one could cut off a slow but valid answer. |

When the client is enabled, a missing or out-of-range setting raises `ValueError`. Nothing is corrected silently.

The ML service's development port is not chosen here (decision D-09). Pick a port that differs from the backend
(8000) and from the dashboard origins (5500 and 8080), set it in `ml_service/.env`, and use the same port in
`ML_SERVICE_BASE_URL`.

HTTP details:
- explicit connect, read, write and pool timeouts;
- no retries;
- redirects are not followed;
- proxy variables are ignored (`trust_env=False`), so the key never passes through a proxy;
- the answer is capped at 256 KiB.

## Use (a later stage would do this)

```python
from datetime import datetime, timezone
from app.core.config import settings
from app.services.glucose_forecast import FastingReading, build_fasting_request, glucose_forecast_client_from_settings

client = glucose_forecast_client_from_settings(settings)          # None when disabled
request = build_fasting_request(
    request_id="synthetic-req-0001", time_zone="UTC", data_use="synthetic_test",
    requested_at=datetime(2026, 3, 16, 8, 30, tzinfo=timezone.utc),
    readings=[FastingReading(datetime(2026, 3, 1, 6, 30, tzinfo=timezone.utc), 101.0), ...])  # synthetic only
outcome = client.predict_fasting(request)       # FastingForecastOutcome, or raises GlucoseForecastError
```

- **Datetimes:** they must carry a time zone. A naive datetime is refused; an offset is never guessed.
- **Readings:** they are sent unchanged, in the order given. Choosing them is the caller's job, under these rules:
  - fasting readings only;
  - at most one per local day (D-03);
  - values between 40 and 400 mg/dL (D-04);
  - a time zone the patient saved explicitly (D-05).

  The ML service checks them again.

## Choosing readings and building the request (Phase 5.2: `selection.py`, `provenance.py`)

`prepare_fasting_request(patient_uid, profile, readings, requested_at, verifier=...)` is a **pure** function: no
Firestore, no HTTP. It returns one of three results:

| result | meaning |
|---|---|
| `A1Ready` | A valid contract 1.0 request was built by `build_fasting_request`, with `data_use="synthetic_test"`. It has not been sent. |
| `A1NotAvailable` | Fewer than 14 usable fasting readings (`insufficient_history`). |
| `A1NeedsAction` | Typed `reasons`: code, reading ids, local dates. |

Checks, in order:

1. **Synthetic provenance (D-01).** An injected `SyntheticAccountVerifier` decides, and it is given the uid only.
   - The **production default, `NoVerifiedSyntheticAccounts`, verifies nobody**, so in production every call ends in
     `needs_action` until a trusted registry is separately authorised (Option A).
   - Profile flags, reading flags, emails, names and `data_use` values are never proof.
   - A missing or failing verifier, or any answer other than exactly `True`, fails closed.
   - The readings are not looked at until this check passes.
2. **Saved time zone (D-05).** `users/{uid}.timeZone`, checked with `validate_time_zone`. Missing →
   `time_zone_missing`; invalid → `time_zone_invalid`. There is never a default and never the `Asia/Hebron`
   fallback.
3. **Candidates (D-02).** A reading is a candidate only when `timing == "fasting"` and `source == "manual"`.
   - Other app timings (`before_meal`, `after_meal`, `random`) and missing timing mean "not fasting". `note` is never
     read.
   - `dexcom`, `sensor`, `simulator` and `meter` readings are skipped as not manual. Their count is in
     `skipped_not_manual`.
   - A missing, empty or unrecognised `source` on a fasting reading → `ambiguous_source`.
   - An unrecognised `timing` on a manual reading → `ambiguous_timing`.
4. **Each candidate.**
   - The time must carry a time zone; a naive time is never interpreted (`invalid_timestamp`).
   - The value must be a finite number (`invalid_value`) between 40 and 400 mg/dL (`value_out_of_range`). Values are
     never clipped, dropped or converted.
   - It must not be later than `requested_at` (`reading_after_request`).
5. **One reading per local day in the saved zone (D-03).** A day with several → `duplicate_fasting_day`, with that
   date and the reading ids. No reading is chosen.

All problems from steps 3–5 are reported together, and **no request is built when any exists**. Bad readings are
never removed to make a request valid.

With at least 14 candidates, they are sent oldest first. **Over 400 (the contract cap):** all candidates are still
validated, and the newest 400 are sent; `older_readings_not_sent` reports how many older ones were left out. There is
no age or span limit. Logs hold only the outcome and reason codes: never the uid, reading ids, values or zone.

Inputs are the stored document shapes: the `users/{uid}` dictionary and reading dictionaries with their `id`, as
`DoctorRepository.readings` returns them. Reading them from Firestore is a later, separately authorised stage. Tests
are in `tests/test_glucose_forecast_selection.py`. They use a fake verifier that names its synthetic test accounts
explicitly.

## One result for the whole A1 forecast (Phase 5.3: `outcomes.py`)

`run_fasting_forecast(preparation, client)` takes the Phase 5.2 result. Only when it is `A1Ready` does it make
**one** call through the Phase 5.1 client. It always returns exactly one of four results:

| result | when |
|---|---|
| `ForecastReady` | A validated A1 prediction. It keeps the contract version, `prediction_id`, `generated_at`, the method's id, version and kind, `value_mg_dl`, `readings_used` / `history_readings`, `latest_reading_at` and its age, the span, the request's `requested_at` and `time_zone`, the reading ids sent, the synthetic labels and the aggregate `evaluation_reference`. |
| `ForecastNotAvailable` | A documented reason code (`insufficient_history`, `prediction_out_of_supported_range`). `decided_by` is `ml_service`, or `backend` when Phase 5.2 found fewer than 14 readings and nothing was sent. It has no value field: no fallback prediction is possible. |
| `ForecastNeedsAction` | Phase 5.2's reasons (with reading ids and local dates), or `ml_input_rejected` with the ML issue codes and fields when every issue is something the patient can correct. |
| `ForecastTemporarilyUnavailable` | A `cause` (`service_unavailable`, `rate_limited`, `timeout`, `service_unreachable`, `service_error`, `configuration_error`, `integration_defect`, `invalid_response`, `service_disabled`, `unexpected_failure`), with `retry_guidance`, `retry_after_seconds` (429) and `outcome_uncertain`. |

Phase 5.1 already checks every answer against the schema, the contract version, the `request_id`, the
ok/not_available rule and the labels. Phase 5.3 adds the checks a schema cannot make, against the request that was
**sent**:

- an `ok` value must be within the 40–400 mg/dL output range (D6: outside it the service must answer
  `not_available`, so an `ok` outside it is refused, never clipped);
- `history_readings` must equal the number of readings sent, and `readings_used` must not exceed it;
- `latest_reading_at` must be one of the sent readings, and its age must equal `requested_at` minus it;
- the span must fit within the readings sent;
- only A1 reason codes are allowed, with no `missing_at`;
- an `insufficient_history` reason must match the number sent;
- `evaluation_reference` must have no A2 fields.

Any failure gives `invalid_response`.

The A1 contract has no target date/time field, and none is invented. Error mapping is listed in the `outcomes.py`
docstring. Results never contain ML message texts, keys, stack traces or paths. Nothing is stored or retried.
Tests: `tests/test_glucose_forecast_outcomes.py`.

## Patient route (Phase 5.4: `app/api/v1/glucose_forecast.py`)

`POST /api/v1/me/glucose-forecast/fasting`. It takes no body and no patient id, and works on the caller's own data
only. **Off by default:** `GLUCOSE_FORECAST_ROUTE_ENABLED=false`. This is a separate flag from `ML_SERVICE_ENABLED`,
which only configures the client.

1. **Who may call:** `require_patient` (doctors and caregivers get 403; no token, 401). The uid comes only from the
   token; anything in the body or query string is ignored.
2. **Route off:** 503 `"Glucose forecasting is not available"`, before anything is read.
3. **Synthetic provenance:** checked with the injected verifier. Production uses `NoVerifiedSyntheticAccounts`, so
   every call ends in `needs_action` and **nothing of the account is read**. Phase 5.2 asks the same verifier again.
4. **Reading:** the caller's profile and `patients/{uid}/readings`, through the existing `DoctorRepository.readings`
   (the existing reader of that collection).
   - At most `READING_READ_LIMIT` (5000) documents. More gives `needs_action` `reading_history_too_large`; nothing is
     cut silently.
   - All readings are read, not only fasting ones, so that ambiguous ones are reported.
   - If Firestore can't be reached: 503 with a fixed message.
5. **Selection and the call:** Phase 5.2, then Phase 5.3, with **at most one** ML call. The ML client is created only
   when Phase 5.2 is `ready`. A misconfigured client gives `temporarily_unavailable` / `configuration_error`.

The four outcomes are all HTTP 200, with `status` plus that outcome's own parts (`app/schemas/glucose_forecast.py`).
The response never includes: ML message texts, keys, stack traces, paths (including the ML's `evaluation_reference.source`
file path), the uid, or another patient's data. Nothing is stored, and nothing about readings or predictions is
logged. Tests: `tests/test_glucose_forecast_api.py`.

## Stored forecasts (Phase 5.5: `records.py`, `app/repositories/glucose_forecast_repository.py`)

**Where:** `patients/{uid}/glucoseForecasts/{recordId}`, written only by the backend (Admin SDK).

**Rules:** `firestore.rules` is **unchanged** (decision R0). No rule matches the path, so no app can read or write it:
not the owner, a caregiver, a doctor client, another patient or a signed-out user.
`firebase/tests/glucose_forecasts.rules.test.js` checks this on the emulator. History will be served by an
authenticated API route (not built yet).

**What is stored:**
- `ready` results;
- `not_available` results **decided by the ML service** that carry a valid `predictionId`.

**Never stored:** a backend-decided `not_available`, `needs_action` and `temporarily_unavailable`.

**Record id:** `a1-` + sha256(input fingerprint | method id | method version | contract version).
- The **input fingerprint** is a sha256 of the method, contract version, unit, data use and time zone, plus each
  reading sent (id, UTC time and value). It ignores `request_id` and `requested_at`.
- **Same input and same method version → same id.** Records are written with `create()` only, so an identical request
  finds the existing record. Two concurrent identical requests also end with one record.
- **New readings, a corrected or deleted reading, or a new method version → a new record.** Older records are never
  overwritten, updated or deleted, and nothing is recomputed.

**What the API returns:** every stored outcome is rebuilt **from the stored record**. A duplicate therefore returns the
first record's `predictionId`, `generatedAt`, `requestId`, `correlationId` and `requestedAt`, never a new ML id. The
response shape is the unchanged Phase 5.4 one.
- **Saving fails** (Firestore error), or a stored record is invalid, tampered with, not this patient's, or doesn't
  match this input: 503 `"The glucose forecast could not be saved. Try again."`. Nothing is shown as stored when it
  isn't.
- A single `create()` leaves no partial record.

**Fields** (`records.py`):
- **Both statuses:**
  - `recordVersion`, `patientUid`, `method` (`a1`), `status`, `predictionId`, `contractVersion`,
    `methodId`, `methodVersion`, `requestId`, `correlationId`, `requestedAt`, `timeZone`;
  - `dataUse` (`synthetic_test`), `syntheticBasis`, `clinicalUse`;
  - `readingIds`, `inputFingerprint`, `olderReadingsNotSent`, `createdAt` (server time).
- **`ready` adds:** `methodKind`, `generatedAt`, `labelNote`, `valueMgDl`, `unit`, `readingsUsed`, `historyReadings`,
  `latestReadingAt`, `latestReadingAgeHours`, `spanOfReadingsUsedDays`, and `evaluationReference` (aggregate metrics,
  without the ML's internal `source` path).
- **`not_available` adds:** `reasons` (codes with `required`/`provided` only; never ML messages).

**Times** are stored as the contract's exact UTC ISO-8601 strings, so a record rebuilds to the same answer.

**Never stored:** reading values or documents, keys, messages, stack traces, paths.

**Reserved, not written:** `invalidatedAt`, `invalidationReason`.

Tests: `tests/test_glucose_forecast_records.py`, `tests/test_glucose_forecast_persistence_api.py`.

## Results and failures

`ok` and `not_available` are **prediction outcomes** and are returned as a `FastingForecastOutcome`. Everything
else raises an error. The client never turns a service error into an outcome.

| HTTP / event | raises | `retry_guidance` (for a later caller; the client never retries) |
|---|---|---|
| 200 `ok` / `not_available` (validated) | — (returns the outcome) | — |
| 400 / 413 / 415 / 422 | `MlRequestRejected` (`error_code`, `issue_codes`, `issue_fields`) | never |
| 401 | `MlUnauthorized` (backend key wrong: a configuration defect) | never |
| 503 (JSON, or uvicorn's plain-text 503) | `MlModelUnavailable` | later |
| 500 | `MlInternalError` | never |
| 429 | `MlRateLimited` (`retry_after_seconds` from `Retry-After`, `None` if unusable) | after_retry_after |
| 408 | `MlRequestTimeout` | at_most_once |
| 404 / 405 / any other status (3xx, 403, 502, …) | `MlIntegrationError` | never |
| no answer in time | `MlTimeout` (`phase`; `outcome_uncertain` for write and read) | at_most_once |
| service unreachable / connection broke | `MlConnectionError` (`stage`; `outcome_uncertain` for exchange) | at_most_once |
| an answer that can't be used | `MlInvalidResponse` (`reason`) | never |
| request fails the contract before sending | `ForecastRequestError` (`problems`) | never |

An answer that can't be used means any of these: not JSON or too large; a wrong or missing `contract_version`; a
schema mismatch; a `request_id` mismatch; `ok` without a result, or `not_available` without reasons; missing
synthetic-only labels; or an error code that doesn't match the HTTP status.

`not_found`, `method_not_allowed`, `request_timeout` and `rate_limited` are **service-level** codes (ML decision
R-01). They are not prediction-contract codes and are never treated as prediction outcomes. Error messages are fixed
texts. The ML service's own message text is never passed on: only its codes are kept.

## Contract transfer and hash check (decision D-06)

- **Source:** the files in `contract_v1_0/` are byte-for-byte copies of
  `diabetes_ml_dataset/docs/glucose_forecast/schemas/<Name>.schema.json` from the ML repository. They are exported
  there from `dms_ml/glucose_forecast/contracts.py`, contract version 1.0. The two backends share no code.
- **Pinning:** `schemas.APPROVED_SCHEMA_SHA256` pins each file's SHA-256, computed after CRLF→LF conversion. Git may
  convert line endings on Windows, and this repository has no `.gitattributes`. The source files use LF, so the pins
  equal the plain SHA-256 of the ML files.
- **Enforcement:** a changed, missing or unreadable file stops the client from being created
  (`SchemaIntegrityError`).
- **Updating the contract:** copy the new files and update the pins, in one reviewed change.
- **Validation:** the backend has no JSON Schema library, so `schemas.py` validates the subset of keywords the files
  use, and refuses to load a schema with any other keyword. On top of plain JSON Schema it also:
  - asserts `format: date-time` (RFC 3339 with an offset);
  - uses ECMA-262 `pattern` semantics (ASCII classes; `$` means end of text);
  - requires `contract_version: "1.0"` in every answer;
  - checks the contract's ok / not_available rule, which JSON Schema cannot express.

Current pins:

| schema | SHA-256 |
|---|---|
| FastingForecastRequest | `9a8c18830298bc21bcc79b2c9b438e8b96d0500f1e77d64a749175198b1fd4fa` |
| FastingForecastResponse | `a9b6eeaf59782f49a3a42d7327eea833e9039ee5c81fe3d1b8b33cd13cace7f1` |
| ErrorResponse | `282798ace57ba4d7185f1aea28aa0945286ae308be45ee3613165b1ae900b95b` |

## Tests

```
cd backend
.venv\Scripts\python -m pytest tests/test_glucose_forecast_client.py
```

- **No network, server or Firestore:** a module-level guard fails any real socket connection. The HTTP transport is
  tested with `httpx.MockTransport`. A separate check confirms the package imports no Firebase, Google Cloud or
  repository module.
- **Fixtures:** the fake transport replays real answers of the ML service. They were recorded in-process with a
  placeholder key and synthetic requests only.
- **Source comparison (optional):** set `DMS_ML_CONTRACT_SOURCE_DIR=<ML repo>/docs/glucose_forecast/schemas` to also
  check the vendored files byte for byte against the ML repository. Without it, that one test is skipped.
