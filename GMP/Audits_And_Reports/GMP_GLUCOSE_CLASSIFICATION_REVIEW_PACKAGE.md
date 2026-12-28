# GMP Glucose Classification and Plan-Update Rules — Review Package (candidate)

**Status: CANDIDATE - prepared by the GMP engineering team for the doctor's and project lead's review. No
threshold, classification method or update rule is proposed or approved here, and no doctor approval is recorded or
implied.**

## 1. What GMP does today (implemented and tested; no clinical rule inside)

**GMP never classifies a glucose reading.** It accepts a classification only from an authoritative source:
- per reading in the patient-data bundle: `GlucoseReadingEntry.classification`, with `classification_source`;
- as an event: `POST /gmp/internal/glucose-events`, System Backend only, with a single-use service assertion.

| Classification | GMP behaviour (lifecycle, `lifecycle.py`) |
|---|---|
| `normal` | normal operation; a normal reading measured after a completed critical attempt resolves the episode |
| `abnormal_controlled` | normal operation; plans are **not** changed (`CONTROLLED_UPDATE_RULE = None`) |
| `critical` | opens an episode with **exactly one** regeneration attempt. Still critical after that attempt → temporary **generation hold** until a documented doctor clearance. The previous plan is superseded only by a validated new plan and stays in history |
| `unclassified` | no effect on the lifecycle (it is not "normal") |

**Further behaviour:**
- Readings are judged by when they were **measured**, not when they arrived.
- Duplicate event ids change nothing.
- After 5 technical failures the attempt is treated as completed (fail-safe), so a persisting critical state still leads to a hold.
- Meal-adjustment rules: `APPROVED_ADJUSTMENT_RULES` is empty, so plans follow the approved targets only, and the plan says so.

**Today in the System Backend:**
- readings are written by the patient app directly to Firestore;
- the bundle sends them as `unclassified` ("no authoritative classifier in the System Backend");
- the event client `app/services/gmp_events.py` exists but is **not wired** (no ingestion point, no approved classifier).

So the critical-episode workflow is implemented and tested, but it **never triggers for real patients**.

**Doctor tools now available in the GMP Backend** (this campaign):
- `GET /gmp/clinician/patients/{uid}/hold` (read-only; linked doctor only);
- the existing `POST /gmp/meal-plans/holds/clear` (documented reference required).

## 2. Data contract (already fixed in code)

| Field | Type / unit | Notes |
|---|---|---|
| `value_mg_dl` | number, 20–600 mg/dL | the unit is fixed; any conversion from mmol/L happens before GMP |
| `measured_at` | UTC timestamp | the measurement time decides the lifecycle |
| `context` | fasting / pre_meal / post_meal / random / unknown | available to a classifier |
| `classification` | normal / abnormal_controlled / critical / unclassified | from the authoritative classifier only |
| `classification_source` | text | names the classifier and its version |

## 3. Decisions required

| ID | Question | Who | Blocks | Can engineering proceed without it? |
|---|---|---|---|---|
| GL-1 | Which method classifies a reading as normal / abnormal-but-controlled / critical (thresholds, use of measurement context, patient-specific ranges)? **Not proposed here** | Doctor | wiring of glucose events (ENG-06); any real critical episode | Yes: interfaces and tests exist; the classifier stays absent |
| GL-2 | Maximum age of a reading for it to count (stale readings) | Doctor | GL-1 implementation | Yes |
| GL-3 | Should "abnormal but controlled" readings ever update a plan (`CONTROLLED_UPDATE_RULE`)? Current answer: no rule, plans unchanged | Doctor | — | Yes (the safe default is in place) |
| GL-4 | Glucose-based meal adjustments (`APPROVED_ADJUSTMENT_RULES`): none approved; any wanted? | Doctor | — | Yes |
| GL-5 | Where classification runs and where readings enter (System Backend endpoint, Cloud Function, sensor pipeline) | Project lead | ENG-06 | Yes (design only) |
| GL-6 | What the doctor must document when clearing a hold (decision reference format) | Doctor + project lead | — | Yes (free-text reference required today) |
| GL-7 | Response time expectation for a hold (who is notified, how) | Project lead | notifications | Yes |

## 4. Verification evidence

The backend suite covers the full lifecycle with synthetic classifications (labelled TEST):
- episode open, one attempt, hold, clearance;
- late readings and duplicate events;
- technical-failure retries and claim leases;
- concurrency.

The replacement work adds: a hold blocks meal replacement and revokes any pending assessment (tests 8 and 10 of the replacement report). *(2026-12-28: an open episode without a hold no longer blocks replacement in the backend candidate, per your scope decision.)* The test fixtures are not clinical classifications.
