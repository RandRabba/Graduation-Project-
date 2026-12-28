# GMP meal plans on Firestore: queries, required indexes, verification status

**Status (2026-12-18): verified against a LOCAL Firestore emulator. Not verified on a real Firestore project.**

- **Emulator:** v1.22.0, pinned by firebase-tools 15.40.0 (JAR SHA-256 checked), running on Android Studio's
  OpenJDK 21.0.7 on 127.0.0.1, with `demo-` projects and synthetic data only.
- **Tests:** `tests/test_gmp_meal_plans_firestore.py` (opt-in through `FIRESTORE_EMULATOR_HOST`). It re-runs every
  meal-plan backend test with the app's real `FirestoreStore`, plus Firestore-specific scenarios: failures at every
  storage stage, threaded races, restarts, outages, document sizes and 7/14/30/90-day round trips. **70 passed.**
- **Not covered by the emulator:** it does **not** enforce composite indexes, so the indexes below are still
  unverified until they are deployed to a non-production project.

Defects found on the emulator and fixed:
- `FirestoreStore` leaked `google.api_core` errors. They are now translated into the `StoreError` family:
  `StoreReadFailed`, `CreateOutcomeUnknown` and `StoreWriteOutcomeUnknown`.
- The read routes answered 500 when the store couldn't be read. They now answer 503.

## Operation timeouts (opt-in, GMP uses 10 s)

- **Default:** `FirestoreStore` without a timeout passes **no** retry or timeout arguments, so every other feature
  keeps the SDK's default behaviour. Unit tests check the exact arguments.
- **Opting in:** `store.with_operation_timeout(seconds)` returns a view on the **same** client.
  GMP's routes use `plan_store.for_gmp(store)`. The value is `DMS_GMP_FIRESTORE_TIMEOUT_SECONDS`, default 10,
  valid range (0, 600]. SQLite stores are used as they are.
- **Reads** (`get`, query `stream`): the SDK retries transient errors, but the retry window and each attempt are
  capped by **one** deadline fixed when the call starts (api-core `TimeToDeadlineTimeout`), so retries cannot extend
  it.
- **Writes** (`create`, `set`, `update`, `delete`): one attempt with that deadline and **no** SDK re-send.
  - A timed-out or failed write is reported as outcome-unknown (`CreateOutcomeUnknown`, `StoreWriteOutcomeUnknown`),
    never as "not applied".
  - No automatic re-send can turn our own applied write into a misleading `AlreadyExists`.
- **Measured** with a 2 s timeout against a black-holed host (real transport): get 2.01 s, query 2.02 s, create
  2.01 s, set 2.01 s, update 2.01 s. Without a timeout, about 170 s per call.
- **Opting in for other features later:** depend on a view such as `get_store().with_operation_timeout(...)` in
  that feature's routes, exactly as `routers/gmp_meal_plans.get_gmp_store` does. Never change the shared default.

## Queries issued by `plan_store.py`

| Collection | Filter | Order | Composite index needed |
|---|---|---|---|
| `gmp_mealplan_states` | `patient_id ==` | `revision` (asc and desc, `limit 1`) | **yes** (`patient_id` ASC, `revision` ASC) and (`patient_id` ASC, `revision` DESC) |
| `gmp_mealplan_days` | `plan_id ==` | `day_index` ASC | **yes** (`plan_id` ASC, `day_index` ASC) |
| `gmp_mealplan_snapshots` | `patient_id ==` | `created_at` DESC, `limit 1` (clinician assessment preview) | **yes** (`patient_id` ASC, `created_at` DESC) |
| every other collection | get / create by document id only | — | no |

Deployable file: `backend/firestore.indexes.gmp.json` (same four entries; `tests/test_gmp_firestore_indexes.py` fails
if a GMP query needs a composite index that is missing there, or if this list and the file differ).

Proposed `firestore.indexes.json` entries for the project the GMP Backend uses (not deployed):

```json
{"collectionGroup": "gmp_mealplan_states", "queryScope": "COLLECTION",
 "fields": [{"fieldPath": "patient_id", "order": "ASCENDING"}, {"fieldPath": "revision", "order": "ASCENDING"}]},
{"collectionGroup": "gmp_mealplan_states", "queryScope": "COLLECTION",
 "fields": [{"fieldPath": "patient_id", "order": "ASCENDING"}, {"fieldPath": "revision", "order": "DESCENDING"}]},
{"collectionGroup": "gmp_mealplan_days", "queryScope": "COLLECTION",
 "fields": [{"fieldPath": "plan_id", "order": "ASCENDING"}, {"fieldPath": "day_index", "order": "ASCENDING"}]},
{"collectionGroup": "gmp_mealplan_snapshots", "queryScope": "COLLECTION",
 "fields": [{"fieldPath": "patient_id", "order": "ASCENDING"}, {"fieldPath": "created_at", "order": "DESCENDING"}]}
```

The System Backend's `GmpDataRepository.linked_doctors` runs a **collection-group** query on `patients` filtered by
`patientUid`. That needs a collection-group single-field index (a `fieldOverrides` entry for `patients.patientUid`
with `queryScope` `COLLECTION_GROUP`) in that project's `firebase/firestore.indexes.json`. It is not added there
yet: it changes deployed configuration and needs the team's decision.

## Atomicity relied on

- **Commit point:** `store.create` refuses an existing document id. In `FirestoreStore` this is
  `DocumentReference.create`, which is atomic and raises `AlreadyExists`. Creating the next state revision is
  therefore the commit point (compare-and-set).
- **Durable single-use records:** service assertions (`gmp_mealplan_assertions`) and the glucose-event ledger
  (`gmp_mealplan_events`) use the same `create`.
- **Document size:** a 90-day plan is a header plus 90 day documents. Each is far below the 1 MiB document limit.
  On the emulator, every header and day document of 7/14/30/90-day synthetic plans was read back and checked to be
  under 256 KiB (a quarter of the limit). Real-data plans with larger food tables have not been measured.

## Patient meal replacement and retention (added 2026-12-27)

**Re-verified 2026-12-27** on the same local emulator: the whole backend suite with `FIRESTORE_EMULATOR_HOST` set,
1,849 passed (including the meal-replacement tests running on the real `FirestoreStore`), 15 skipped.

| Collection | Document id | Content | Queries | Index |
|---|---|---|---|---|
| `gmp_mealplan_replacement_assessments` | `ra-<32 hex>` (random, unguessable) | owner uid, plan id, day, slot, template id, requested kind, binding SHA-256, `created_at`, `expires_at` (ISO-8601 UTC strings) | by id (confirm); `expires_at <` now, ordered by `expires_at`, limit (purge) | single-field only (automatic) |

- **Lifetime:** 5 minutes (approved). Validity is enforced at confirmation (expiry + identical recomputed binding +
  active plan / no hold / no open episode inside the commit). The record is never a plan.
- **Retention:** `POST /gmp/internal/assessments/purge` (service assertion, purpose `gmp.assessment_purge`, subject
  `gmp-maintenance`) deletes expired records in bounded batches. Schedule it (e.g. every 15 minutes) from the
  scheduler that already calls `/gmp/internal/regenerations/run`. A Firestore TTL policy is NOT used: it needs a
  Timestamp-typed field (the store writes ISO strings) and deletes only "typically within 24 hours".
- **Security rules:** clients have no access to any `gmp_*` collection (no rule matches them: default deny). Only
  the GMP Backend (Admin SDK) reads and writes them.

## Still to verify before production

1. Deploy the indexes above to a NON-production project.
2. Repeat the query tests there; the emulator does not enforce indexes.
3. Measure real-project latency to confirm the 10 s GMP timeout; the emulator and a black-holed host are not a real
   network.
