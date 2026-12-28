# Generate My Plan (GMP) backend — progress handoff

Checkpoint written **2026-11-22**, updated the same day after U1 Steps 2 and 3. GMP development is **paused**. This file is the single source of truth for
resuming: it records the code as it is on disk, every decision already taken, the audit findings, the test status
and the exact next action. Read it fully before changing anything.

> **Exact stopping point:** U1 **Steps 1, 2 and 3 are complete** (Steps 2 and 3 reviewed and approved).
> **Step 4 (structural transition validation) is IN PROGRESS, done as mini-tasks:** mini-task **4.1 (T0 genesis
> validation) with its W1/W2 follow-ups is approved; mini-task **4.2 (T1 plan-start validation) with its F1/F2
> and G1/G2/G3 review follow-ups is implemented and awaiting review**; mini-task 4.3 and later (T6–T9 validation, H4 enforcement of T2–T5, the revision-only rule,
> the five compatibility-test rewrites, any general `validate_transition`) have NOT been started and must not start
> without explicit approval. The authorization registry (Step 5) and Firestore verification are also not started.

Nothing is committed. All GMP work is **uncommitted** in the working tree on branch `gmp-stage1-contracts`
(HEAD `c5a1ca9`). Never run `git reset`, `git checkout`, `git restore`, `git clean` or `git stash` on it.

---

## 1. Working rules (apply to every future step)

* One approved step per task; stop and report after each step. Never start the next step unprompted.
* Do not commit, stage, reset, revert or discard anything unless explicitly asked.
* Do not change: Flutter `lib/`, the ML workspace (`dms_ml`), the released schemas `tests/gmp_schemas/1.0.0/` and
  their hashes in `tests/gmp_schemas/RELEASED.json`.
* Do not invent clinical thresholds, success criteria, adherence rules, medication rules, escalation rules, patient
  data or reading context. Anything clinical is a clinician decision; anything product-level is a user decision.
* Do not modify the finished hardening items H1, H2, H3, M1, L1 (section 4) or the H4 evaluation policy (section 5).
* Report exact commands and test counts, including failures and warnings. H4 is **partially hardened**, never
  "complete".

---

## 2. Project overview

`patient_interface` is a diabetes-management app: Flutter client (`lib/`) and a FastAPI backend (`backend/`).
Generate My Plan (GMP) creates time-boxed self-management plans (7 days / 1 month / 3 months) for a patient, tracks
them through a plan cycle (initial plan → one adapted plan → medical escalation after two unsuccessful plans), and
escalates critical glucose readings to the doctor and caregiver.

The backend GMP code is **contracts + pure cycle rules + storage**. There are **no GMP API endpoints, no scheduler,
no plan engine and no outcome calculation yet**; no router imports any GMP module.

## 3. Architecture

### 3.1 Modules (`backend/app/gmp/`)

| File | Responsibility |
|---|---|
| `contracts/common.py` | Shared enums (`DataStatus`, `GlucoseMetric`, `Recipient`, `PlanDuration` …), durations, `Contract` base (Pydantic v2, `extra="forbid"`, `validate_assignment=True`). |
| `contracts/plan.py` | `Plan`, `ExpectedOutcome` (success criteria; model predictions / HbA1c can never be success criteria), `OutcomeEvaluation`, `OutcomeCheck`, `AdherenceEvaluation`, `check_outcome_against_plan()`. Screens every text field (`check_model_text`). |
| `contracts/cycle.py` | `PlanCycleState` and ALL pure cycle-rule functions (see 3.3). `classify_reading()` for glucose readings. |
| `contracts/safety_config.py` + `contracts/config/clinical_safety_config.json` | Clinical safety configuration (thresholds 54/70/180/250 mg/dL are existing app values "requiring clinical validation"; all data-sufficiency, outcome and HbA1c rules are `null` = not configured). `trusted_config()`, `checked_config()`, `weakening_problems()`. |
| `contracts/text_safety.py` | Conservative medication/insulin text screen (English + Arabic) used by plan validation. |
| `contracts/trust.py` | Token-issued trusted objects: `TrustedCareTeam`, `VerifiedEpisode`, `VerifiedPlanEvaluation`, their `_issue_*` functions (module-private `_ISSUER`). Prevents ACCIDENTAL construction; not a defence against malicious in-process code. |
| `contracts/snapshot.py`, `meal_contract.py`, `examples.py` | Patient snapshot and meal contracts; example plan used by tests. |
| `trusted.py` | Trusted resolvers reading the backend's own records: `resolve_care_team(store, patient_id)` (users.doctor_id, caregiver_links), `assess_stored_reading(store, patient_id, reading_id, now)` (classifies a STORED reading, derives its episode from stored readings). |
| `storage.py` | GMP persistence on the `Store` API: plans, cycle states, check-ins, meals (details 3.2). |
| `evaluation.py` | Server-side plan-evaluation flow: plan binding only; currently **always refuses** (section 5). |

`backend/app/store.py` provides `SqliteStore` (dev/tests) and `FirestoreStore` (production) with the same API
(`get`, `create` (atomic, `AlreadyExists`), `set`, `update`, `delete`, `query`).

### 3.2 Storage (`app/gmp/storage.py`)

| Collection | Content | Record id | Write rule |
|---|---|---|---|
| `gmp_plans` | `Plan` | `plan_` + 24 hex of sha256(`patient_id|request_id`) | Created once by `start_plan`; never changed. |
| `gmp_cycle_states` | `PlanCycleState` | `<patient_id>_<revision:08d>` | Append-only: one record per revision; highest revision = current state. Written only by `get_or_create_cycle_state` (revision 0) and `save_cycle_state` (revision N+1), both via atomic `store.create`. |
| `gmp_checkins` | `AdherenceEvidence` | `chk_<hex>` | Append-only. |
| `meals` | `MealRecord` | meal id | Normal CRUD. |

Key functions: `load_cycle_state` (read-only query, newest revision), `get_or_create_cycle_state`,
`save_cycle_state(store, previous, new)` (same patient, `revision == previous+1`, idempotent replay, and since U1
Step 2 `previous` must be exactly the stored revision — `_require_persisted`, else `StoredRecordMismatch`; it still
accepts ANY successor of a genuine stored state — **see U1**), `start_plan` (deterministic plan id, plan create then cycle-state revision as commit point, retries on
`RevisionConflict`), `get_plan` (committed plans only; owner check; version check; full revalidation; **inner
`plan_id`/`patient_id` must equal the requested record → else `StoredRecordMismatch`**).

### 3.3 Cycle-state transitions (all in `contracts/cycle.py`; every change goes through `_next()`)

| # | Transition | Function | Persisted by today |
|---|---|---|---|
| T0 | Genesis (revision 0) | `new_cycle_state` | `get_or_create_cycle_state` |
| T1 | Plan start | `register_plan_start` | `start_plan` → `save_cycle_state` |
| T2 | Evaluation `met` (counter 0, new cycle) | `record_plan_evaluation` → `_apply_plan_evaluation` | nothing (H4 refusal) |
| T3 | Evaluation `insufficient_data` / `not_evaluated` | same | nothing |
| T4 | `not_met`, counter 0→1 | same | nothing |
| T5 | `not_met`, counter 1→2 + consecutive-plans escalation | same | nothing |
| T6 | New critical escalation (interrupts an active plan as `not_evaluated`) | `record_critical_event` | nothing yet |
| T7 | Critical reading attached to an open escalation (evidence grows) — **only with a `verified_episode`** (from `trusted.assess_stored_reading`); without one, the same call raises a new escalation (T6) instead | `record_critical_event` | nothing yet |
| T8 | Alert delivery result (retries; each attempt overwrites `detail` and `external_alert_id`) | `record_alert_delivery` | nothing yet |
| T9 | Doctor follow-up (escalation → history; consecutive reason resets counter, new cycle) | `acknowledge_medical_follow_up` | nothing yet |

Public entry points require trusted objects: `record_plan_evaluation(state, *, evaluation: VerifiedPlanEvaluation,
care_team: TrustedCareTeam, now)`; `record_critical_event(..., care_team: TrustedCareTeam, verified_episode=None)`;
`acknowledge_medical_follow_up(..., care_team: TrustedCareTeam)`.

---

## 4. Completed work: Phase 1.1 safety hardening (H1, H2, H3, M1, L1 done; H4 partial)

| Item | Status | What exists |
|---|---|---|
| **H1** medication text | Fixed | `text_safety.py` normalisation + rules (EN/AR). Phase 1.1 audit fixes: time/rest vocabulary (false positives); **identifier fields (`*_id`, `*_ids`, `*_version`) are not screened** — random uuid ids such as `cyc_7dca94dd9b0d` were rejected and caused the intermittent test failure. Known gap: a bare medication name without an action verb ("Go without your metformin") passes — no medication-name list exists. |
| **H2** trusted thresholds | Fixed | `checked_config()` / `weakening_problems()`: caller configs may not change trusted thresholds or rules; audit fix: an extra rule may not run before or tie with a trusted rule of its kind. A trusted threshold set to `null` gives `unclassified` (Phase 1 design; nothing downstream handles `unclassified` yet). |
| **H3** trusted care team | Verified | `TrustedCareTeam` only from `trusted.resolve_care_team`; exact assigned-doctor id for follow-up. Open: patient chooses own doctor (product decision); caller identity needs API auth. |
| **M1** episode ids | Fixed | Unverified episode ids never suppress alerts (open or closed escalation); `flag_id` must match the reading; unverified claims get their own dedupe keys. |
| **L1** invalid numbers | Verified | All entry points raise domain errors (`InvalidReading`, `ValidationError`, `NotFound`). |
| **H4** plan evaluation | **Partially hardened** | Section 5. |

## 5. H4 — plan evaluation integrity and the **option (a)** decision

### 5.1 Decisions (do not reinterpret)

* No clinician-approved outcome rules exist. No trusted server-side outcome calculation exists.
* **`evaluate_plan()` must refuse with `OutcomeCalculationUnavailable`.**
* **No evaluation history and no cycle-state change may be recorded** by a refused evaluation.
* **Plans remain active** (option (a), chosen by the user) until approved rules and a trusted calculation exist.
* **Never use `insufficient_data` or `not_evaluated` as substitutes for an unavailable evaluator.**
  `insufficient_data` is reserved for future genuine, rule-based evaluations.
* No `pending_evaluation` state, no schema change, no cancellation transition.
* Callers may never supply plans, outcome values, verdicts, adherence levels or success criteria.
* **Storage must reject evaluation transitions T2–T5** (`met`, `insufficient_data` / `not_evaluated` evaluation,
  `not_met`, consecutive `not_met` escalation) **until an approved evaluator exists** (decided at the Step 4 design
  review, 2026-11-22; to be enforced by Step 4's transition validation). This is defence in depth against U2:
  the private `_apply_plan_evaluation` output must not be persistable. T6's `not_evaluated` interruption record is
  NOT an evaluation and stays allowed.

### 5.2 Implementation

* `storage.get_plan()` loads the original committed plan and rejects record/content id mismatches
  (`StoredRecordMismatch`).
* `trust.VerifiedPlanEvaluation`: frozen, token-issued, holds immutable JSON snapshots of plan / outcome /
  adherence (each property re-parses and re-validates). Issuer `_issue_plan_evaluation` — only `evaluation.py` may
  reference it (test-enforced).
* `cycle.record_plan_evaluation()` accepts ONLY a `VerifiedPlanEvaluation` (patient-bound); the unchanged rules live
  in private `cycle._apply_plan_evaluation()` (tests call it directly to exercise business rules; no other app module
  may reference it — test-enforced).
* `evaluation.py` (current behaviour):
  * `evaluable_from(plan)` — timing guard: `end_date + 1 day, 12:00 UTC` (the last plan day has ended in every
    timezone; patients have no stored timezone). Temporary conservative fallback; can only delay. Replace with
    patient-local midnight once timezones exist.
  * `evaluable_plan(store, state, plan_id, now)` — checks: aware `now`; plan not already closed; plan is the
    active plan; `get_plan` (id-checked); timing guard. Raises `EvaluationError`.
  * `verified_evaluation(...)` — runs `evaluable_plan`, then **raises `OutcomeCalculationUnavailable`** (issues
    nothing).
  * `evaluate_plan(store, patient_id, plan_id, now)` — loads state, calls `verified_evaluation`; **always raises
    before any write**. It contains no save / record / issue / store-write calls (test-enforced).
  * A future approved evaluator would issue the `VerifiedPlanEvaluation` in `evaluation.py` and apply it via
    `record_plan_evaluation` + `storage.save_cycle_state`.

### 5.3 What H4 still lacks (why "partial")

Clinician rules (data sufficiency ×5, minimum meaningful change ×3, in-range definition and whether meter data
qualifies, post-meal pairing window, whether manual readings count, baseline window, adherence levels); patient
timezone; reading context (fasting / post-meal); HbA1c records; API endpoints and authentication; plan versioning
(stored plan `status` stays `active` forever because plans are write-once).

---

## 6. Storage / evaluation-flow audit findings

### 6.1 Confirmed safe
* `get_plan` returns the original committed plan; id collisions cannot return another patient's plan (96-bit hash;
  user ids are `uuid4().hex`).
* `load_cycle_state` is read-only; `_load` works on a copy.
* `SqliteStore.get/query` are SELECT-only (measured: 0 `total_changes`, no open transaction); `FirestoreStore.get/
  query` are reads.
* The refusal holds: no app module issues `VerifiedPlanEvaluation`; no router touches GMP collections.

### 6.2 Security findings U1–U4
| Id | Where | Finding | Status |
|---|---|---|---|
| **U1** | `storage.save_cycle_state` | Originally accepted any hand-built state (only patient + revision+1 checked) and trusted the caller-supplied `previous`. **Since Step 2, `previous` must be exactly the stored revision** (`_require_persisted`; forged / missing / other-patient `previous` → `StoredRecordMismatch`, stale → `RevisionConflict`). **Still accepted: any arbitrary successor `new` of a genuine stored state** — in-process code can still close a plan, append `evaluated_plan_ids` or reset the counter by saving a hand-built successor of the real current state. (`get_or_create_cycle_state` always builds a fresh `new_cycle_state` itself; a forged revision 0 is only possible by a direct `store.create`, which the Step 1 tripwire now flags.) | **Partly fixed:** Step 1 (who may write) and Step 2 (`previous` must be the stored record) done; Step 3 (tests) done. **Still open:** any successor of a genuine stored state is accepted (Steps 4–5). |
| **U2** | `cycle._apply_plan_evaluation` | Private but importable; accepts any outcome. Guarded only by a text-search test confined to `app/`. Combined with U1, any code can record met / not met. | Open (documented in-process limitation; narrowed by U1). |
| **U3** | `cycle.record_critical_event` | Closes the active plan (`not_evaluated`) and adds it to `evaluated_plan_ids`; `verified_episode` is optional and `classify_reading` takes the value from the caller → a made-up critical reading closes a plan (fail-safe direction: it also escalates; never success/failure). | Open — **separate investigation** (reading authenticity). Do not fix inside U1. |
| **U4** | `tests/test_gmp_h4_bypasses.py::WriteCounter` | Only intercepts Store write methods; raw `_db` writes / commits through the proxy go undetected. | Open for the H4 tests (Step 1 added row reconciliation only in `test_gmp_storage.py`). |

### 6.3 Potential risks R1–R5 (no impact while `evaluate_plan` always refuses)
* **R1** `verified_evaluation` / `evaluable_plan` take a caller-supplied `state`; active/closed checks use it. Fix
  later: load the state inside the flow.
* **R2** `now` is caller-supplied → a future time defeats the timing guard. Fix later: server clock in production.
* **R3** `plan_id=None` with no active plan passes `!= active_plan_id` and fails later with `NotFound` (fail-closed,
  wrong error). Fix later: reject non-string/empty ids.
* **R4** Stored plans that no longer validate (stricter rules) raise `ValidationError` / `UnsupportedContractVersion`
  from `get_plan`, not `EvaluationError`; untested; needs a migration decision.
* **R5** Firestore path untested (only `SqliteStore`); reads are separate non-transactional calls; verify the
  composite index for `load_cycle_state`.

### 6.4 Missing tests identified by the audit
1. No raw writes/commits during refusal (`total_changes` / `in_transaction`) in the H4 tests (U4).
2. Refusal for a plan interrupted by a **real** `record_critical_event`.
3. A hand-built closing state saved via `save_cycle_state` (demonstrates U1; must fail once fixed).
4. `verified_evaluation` with a forged `state` (R1) and with a far-future `now` (R2).
5. `plan_id=None` / empty / non-string (R3).
6. A stored plan that fails revalidation / has an unknown version, through `evaluate_plan` (R4).
7. A write check on the `verified_evaluation` route.

---

## 7. U1 — cycle-state integrity: approved design and requirements

### 7.1 Principles (approved)
* Only authorized GMP transition functions may persist legitimate transitions.
* Historical records are protected.
* **Both** structural transition validation **and** authorization are required: structure alone cannot tell a
  forged correctly-shaped "met" closure from a real one.
* Critical-event interruption (T6) must keep working.
* Glucose-reading authenticity is a separate item (U3) — a public function call is not proof a reading is real.

### 7.2 Proposed field invariants (previous P → new N) — to be enforced in Step 4
* `patient_id`, `schema_version`: immutable. `revision`: P+1 and P must equal the **stored** revision.
* `processed_request_ids`: append-only; exactly one new entry only in T1, value == `N.active_plan_id`, unused before.
* `plan_history`: P is an exact prefix; ≤1 new record, only when the active plan closes (T2–T6); record plan / kind /
  duration = P's active plan; `counted_as_unsuccessful` ⇔ `not_met`; T6 records `not_evaluated`, not counted.
* `evaluated_plan_ids`: append-only; grows exactly with `plan_history`, same plan id.
* `active_plan_id` (+ kind/duration): None→X only in T1; X→None only with the matching history + evaluated entry;
  never X→Y; kind/duration constant while active.
* `escalation_history`: append-only; additions only by moving one open escalation (same id/content +
  `acknowledged_by/at`) in T9.
* `open_escalations`: per id immutable identity fields (id, reason, rule, episode, triggered_at, dedupe_key);
  evidence lists only grow (T7); deliveries only progress (pending/failed → sent/failed; sent / not_applicable
  terminal; attempts non-decreasing) (T8); removal only into history (T9); ≤1 new escalation per transition
  (critical in T6; consecutive in T5 only with counter reaching 2 and a counted record).
* `consecutive_unsuccessful_plans`: +1 only with a new counted record; reset to 0 only in T2 or T9 (consecutive).
* `cycle_id` / `cycle_number`: change together (+1, new id) only in T2 or T9 (consecutive).
* `data_collection_focus`: **not merely derived** — set to false in T1, T2, T4, T5 and T9 (consecutive-plans
  escalation); set to (result is `insufficient_data`) in T3; otherwise unchanged (in particular unchanged by T6, T7,
  T8 and T9 for a critical escalation).
* `status`, `adapted_second_plan_available`: the value the transition kind prescribes (see the transition functions;
  e.g. T6 sets `ESCALATION_REQUIRED` even when other escalations were already awaiting follow-up; T9 may set
  `adapted_second_plan_available` back to true after an interrupted adapted plan — existing rules, encoded not
  changed).
* T8 deliveries: exactly one delivery changes per T8; `attempts` +1, `last_attempt_at` = now, `sent_at` = now or None,
  and **`detail` and `external_alert_id` are overwritten on every attempt (retries included)**.
* Timestamps: every **new timestamp created by a transition** (`plan_history[].recorded_at`, `triggered_at`,
  `last_attempt_at`, `sent_at`, `acknowledged_at`) **equals the new `updated_at`** — each transition function uses
  one `now`. `updated_at` must be set and timezone-aware; monotonicity only after a clock review (Step 6).
* **Limits of structural validation:** it recognises which transition kind a change is and rejects shapes no
  legitimate function produces. It does **not** authenticate the doctor (`acknowledged_by` really being the
  assigned doctor), the glucose reading (U3), the episode (T7's `verified_episode`), the outcome (T2–T5), or the
  actual alert delivery (T8 success). Those need the authorization mechanism (7.3, Step 5) or separate work (U3).
* Genesis: empty collections, counter 0, cycle_number 1, no active plan, revision 0 (defence in depth: today revision
  0 is only ever built by `new_cycle_state` inside `get_or_create_cycle_state`).

### 7.3 Authorization mechanism requirements (Step 5)
* One-time authorization, bound to the **exact previous and new state**.
* **Atomic consumption**; **no replay / reuse**.
* **Safe handling of persistence failures** (a failed save must not leave a reusable or lost-forever token in an
  unsafe way — define and test).
* **Thread-safe**; **bounded memory** (no unbounded registry growth).
* Registered by the **public** transition functions (T1–T9 entry points), **not** `_next()` (otherwise
  `_apply_plan_evaluation` output would be authorized — U2).
* Kept **outside** the Pydantic model: verified that Pydantic `==` compares private attributes and `model_copy`
  carries them, so a model-attached token would break state equality and survive forged copies.
* Tests for **stale, forged, replayed and concurrent** tokens.

### 7.4 Firestore requirements
* Verify the **actual** `FirestoreStore.create` implementation (`document.create()` → `google.api_core`
  `AlreadyExists` → `store.AlreadyExists`).
* Verify concurrency and that **stale writers cannot produce an accepted latest revision**; confirm conflict
  handling and atomicity with the real adapter semantics.
* **Do not assume SQLite results prove Firestore safety.**
* Design premise to verify: revision records are immutable (Step 1 tripwire), so read-P-then-create-(P+1) is a
  compare-and-set without a transaction; a transaction would be needed only if records could ever be updated.

### 7.5 Validation requirement (Step 4)
Before enforcing, **demonstrate that every legitimate existing transition (T0–T9) satisfies the invariants**,
explicitly including alert retries, evidence updates, doctor follow-up (both reasons), consecutive-plan escalation,
and critical events with and without an active plan.

### 7.6 Step plan and status
| Step | Content | Status |
|---|---|---|
| 1 | Cycle-state write tripwire (tests only) | **COMPLETE** (section 8) |
| 2 | Stored-previous verification in `save_cycle_state()` (load stored revision P, require equality with `previous`) | **COMPLETE and reviewed** (section 8.2) |
| 3 | Rewrite incompatible hand-built storage tests with legitimate transitions | **COMPLETE — reviewed and approved** (section 8.3) |
| 4 | Structural transition validation (`validate_transition(P, N)` + genesis check), including rejecting T2–T5 until an approved evaluator exists (5.1) | **IN PROGRESS** — 4.1 genesis (+ W1/W2) approved (8.4); 4.2 T1 plan start + F1/F2 + G1–G3 follow-ups done, awaiting review (8.5); 4.3+ not started |
| 5 | One-time transition authorization mechanism (7.3) | Pending |
| 6 | Optional `updated_at` monotonicity, after reviewing clock behaviour | Pending (optional) |
| — | Separately: U3 (reading authenticity), Firestore verification (7.4, **still unverified**), U2, U4, R1–R5, missing tests 6.4 | Pending |

**Step-3 compatibility work — DONE** (section 8.3): the three tests that saved hand-built states now use
legitimate transitions.

**Known Step-4 compatibility work** (tests that save a hand-built successor `_successor(...)` / `model_copy` of a
genuine stored state and expect it to be SAVED or to hit a `RevisionConflict`; validation runs before the atomic
create, so Step 4 would reject them first — rewrite them with legitimate transitions as part of Step 4). Five tests in
`tests/test_gmp_storage.py` (Step 2 tests):
`test_save_rejects_a_previous_state_of_another_patient` (P2 revision 1 set-up → `start_plan` for P2),
`test_a_stale_previous_revision_cannot_overwrite_or_skip` (the stale writer's successor, expected
`RevisionConflict` → a real T6 from the stale revision 0),
`test_two_writers_from_the_same_previous_revision_one_wins` (winner and rival → two different real T6 events),
`test_concurrent_writers_from_the_same_previous_revision_exactly_one_wins` (the 10 writers → 10 real T6 events),
`test_legitimate_saves_from_an_in_memory_previous_still_work` (the revision-2 save → a real T6 at `now` + 1 µs).
Inputs that earlier checks already reject (forged / missing / relabelled `previous`, wrong revision, other patient,
replays) are unaffected.

Also affected by the H4 decision in 5.1 (storage rejects T2–T5): `tests/test_gmp_h4_bypasses.py::
test_h4_a_later_approved_evaluation_is_still_possible` saves a stand-in T3 evaluation via `record_plan_evaluation` +
`save_cycle_state`; Step 4 must adapt it (the refusal and "nothing recorded" assertions stay) without weakening it.

---

## 8. U1 Steps 1–4

### 8.1 Step 1 — cycle-state write tripwire (complete)

Only file changed in Step 1: `backend/tests/test_gmp_storage.py` (no production code).

* **Runtime tripwire** — `RecordingStore`: a `gmp_cycle_states` write is authorized only as `create()` called
  directly by `get_or_create_cycle_state` or `save_cycle_state` (`CYCLE_STATE_WRITERS`); no test exemption
  (`direct_plan_writes()` stays plan-only). Authorized creates are recorded with their exact content
  (`cycle_state_docs`).
* **Row reconciliation** — `assert_cycle_states_match_authorized_writes(db, *stores)` compares every
  `gmp_cycle_states` row in the database with the authorized creates (no unknown, changed or deleted rows). Detects
  writes around the Store API (raw SQL on the same or a second connection, unwrapped `Store.set`). Runs in the `store`
  fixture teardown and both concurrency tests.
* **Static guard** — `cycle_state_write_violations(source)` (deny by default, never raises): exactly one
  `store.create(CYCLE_STATES)` in each creator; no set/update/delete; `CYCLE_STATES` / `CYCLE` only in allowed
  forms; no `gmp_cycle_states` string outside its definition; no database-driver import and no SQL write statement in
  `storage.py`. `storage_write_violations()` = plan guard + cycle guard.
* **Foreign-module guard** — `foreign_cycle_state_violations(source, filename)`: no other app module may reference
  cycle-state storage names (direct, import, `getattr`); outside `store.py` no driver import or SQL write string.
* **Tests added** (49): `test_only_the_cycle_state_functions_write_cycle_states` (inventory + clean scans);
  `test_cycle_state_guard_catches_bypass_attempt` ×21 (C01–C21, each detected by the cycle guard on its own);
  `test_cycle_state_guard_reports_unparseable_source_instead_of_crashing`;
  `test_foreign_cycle_state_guard_catches` ×10; `test_foreign_cycle_state_guard_allows_legitimate_use` ×7;
  `test_store_implementation_itself_may_use_its_driver`;
  `test_tripwire_flags_unauthorized_cycle_state_writes_at_runtime`;
  `test_cycle_state_writes_that_bypass_the_store_api_are_detected` ×6;
  `test_legitimate_cycle_state_flows_reconcile_cleanly`.

### 8.2 Step 2 — stored-previous verification (complete, reviewed)

Files: `backend/app/gmp/storage.py` (production) and `backend/tests/test_gmp_storage.py`.

* `storage._require_persisted(store, state)`: `store.get(CYCLE_STATES, _state_id(patient, revision))`; missing →
  `StoredRecordMismatch("… is not stored")`; `_load(CYCLE, doc) != state` → `StoredRecordMismatch("… differs from
  the stored record")`. Reuses the existing `StoredRecordMismatch(StorageError, ValueError)` (docstring widened);
  no new exception.
* `save_cycle_state`: existing checks first (patient; same revision → `new != previous` → `ValueError`); then
  `_require_persisted(previous)` on BOTH the idempotent-replay path (a look-alike replay is now refused; a genuine
  replay is unchanged, no write) and the normal path; then the atomic `store.create` of revision N+1
  (`AlreadyExists` → `RevisionConflict`). A stale but genuine `previous` → `RevisionConflict`.
* Equality is a full field comparison; aware datetimes compare by instant (`iso()` stores UTC with microseconds),
  so legitimate in-memory states (e.g. `get_or_create_cycle_state`'s `fresh`) still match; a 1-µs change is
  detected. A corrupt / unknown-version stored record raises from `_load` (fails closed, nothing written).
* Only app caller: `start_plan` (its state comes from `get_or_create_cycle_state`: loaded, or just created).
* 14 tests: `test_save_rejects_a_forged_previous_with_the_right_revision` ×5, `…_with_fabricated_history`,
  `…_a_previous_state_of_another_patient`, `…_a_previous_revision_that_is_not_stored` ×2,
  `test_a_stale_previous_revision_cannot_overwrite_or_skip`, `test_two_writers_from_the_same_previous_revision_one_wins`,
  `test_concurrent_writers_from_the_same_previous_revision_exactly_one_wins` (10 threads, separate connections),
  `test_idempotent_replay_is_unchanged_for_the_stored_state_only`,
  `test_legitimate_saves_from_an_in_memory_previous_still_work`. With `_require_persisted` disabled the 10 forgery
  tests fail; the 4 behaviour-preservation tests pass either way.
* Firestore: adapter source read only; **behaviour unverified**.

### 8.3 Step 3 — hand-built storage tests rewritten (complete — reviewed and approved)

File: `backend/tests/test_gmp_storage.py` only. New test helpers: `CRITICAL_LOW_VALUE` (the trusted config's
critical-low threshold − 1; no new clinical value), `_care_team` (seeds users + caregiver link, then
`resolve_care_team`), `_critical_event` (T6 via `classify_reading` + `record_critical_event`),
`_interrupt_and_follow_up` (T6 then T9 `acknowledge_medical_follow_up`, each saved from the stored state),
`_built_at(created_at)` (test plan builder with a chosen `created_at`).

* `test_cycle_state_revisions_are_append_only_and_checked`: revision 1 = a real critical event; the rival second
  writer = a different real critical event from revision 0 (`RevisionConflict`); the "next revision must be 2" and
  "without a new revision" inputs are derived from a real revision-2 successor (`record_alert_delivery`). All
  original assertions kept.
* `test_cycle_state_history_is_complete_and_oldest_first`: 10 × (start_plan T1 + critical T6 + follow-up T9) = 30
  revisions; all original assertions kept (revisions 0–30 oldest first, latest 30, raw index order, other patient
  excluded).
* `test_list_plans_is_newest_first_with_ties_by_id`: the 5 plans are started (committed) by `start_plan` with the
  original `created_at` values, each closed by T6 + T9 before the next; original order and no-orphan assertions
  kept, plus a check that `processed_request_ids` holds exactly the five.

### 8.4 Step 4, mini-task 4.1 — T0 genesis validation (implemented with W1/W2 follow-up, awaiting review)

Files: `backend/app/gmp/contracts/cycle.py`, `backend/app/gmp/storage.py` (one import + one call),
new `backend/tests/test_gmp_transition_validation.py`. No transition function, `save_cycle_state` or
`validate_transition` change.

* `cycle.InvalidGenesis(CycleError)` with `problems: list[str]` (each `"<field>: <reason>"`).
* `cycle.validate_genesis(state)`: must be a `PlanCycleState`; `schema_version == SCHEMA_VERSION`; non-empty
  `patient_id`; `cycle_id` fully matches `cyc_` + 12 lowercase hex (the generated format; `fullmatch`, so no trailing
  newline); revision 0; cycle_number 1; status `READY_FOR_INITIAL_PLAN`; no active plan / kind / duration; counter 0;
  adapted false; focus false; open escalations, escalation history, plan history, request ids, evaluated ids all
  empty (type-exact: e.g. `False` ≠ `0`, `()` ≠ `[]`); `updated_at` timezone-aware. Field by field, because
  `model_copy` / `model_construct` skip the model validators. All violations are reported.
* `storage.get_or_create_cycle_state`: `validate_genesis(fresh)` right after `new_cycle_state(...)` and BEFORE the
  revision-0 `store.create`; an existing state is loaded as before (not re-validated).
* Note: `examples.py`'s demo cycle state uses `cyc_demo_0001` (not the generated format); it is never created
  through `get_or_create_cycle_state`, so it is unaffected.
* 50 tests in `test_gmp_transition_validation.py`: valid genesis ×4 (+200 generated ids); one mutated field ×17
  (each must report exactly that field); non-generated cycle ids ×11; wrong-type look-alike defaults ×5; naive
  timestamp; several violations reported together; non-state values ×3; `model_construct` state;
  `get_or_create` stores a valid genesis; `get_or_create` refuses an invalid genesis before writing ×4 (nothing
  stored); an existing state is returned unchanged. With the storage call disabled, exactly the 4 refusal tests
  fail. The tests found one bug during development (a `$`-anchored regex accepted a trailing newline), fixed.

**Follow-up (from the 4.1 review):**

* **W1 — requested vs stored patient id.** The model strips whitespace, so `get_or_create_cycle_state(store,
  "patA ", …)` used to create a state of patient `"patA"` under the record id `"patA _00000000"`; a second call
  returned `None` and every later save failed (`StoredRecordMismatch`). Now:
  `validate_genesis(state, patient_id=None)` — when `patient_id` is given, the state's `patient_id` must be EXACTLY
  that `str` (else an `InvalidGenesis` problem `patient_id: … is not exactly the requested id …`); and
  `get_or_create_cycle_state` calls `validate_genesis(fresh, patient_id)` before `store.create`, and first refuses a
  requested id that is not exactly a `str` (`InvalidGenesis`, before the lookup query — a `list` id used to crash
  inside SQLite with `ProgrammingError`). No id format is imposed (internal spaces, hyphens, non-Latin ids stay
  accepted); only exact consistency.
* **W2 — incomplete `model_construct()` state.** Fields are read with a `_MISSING` default; an absent field is
  reported as `"<field>: missing"` in `InvalidGenesis.problems` instead of leaking `AttributeError`.
* 28 more tests (78 in the file): requested-id comparison ×1, str-subclass requested id ×1, non-canonical ids
  rejected before any write ×8 (trailing / leading / tab / newline / both / CRLF / NBSP / ideographic space; retry
  also refused, nothing stored), a non-canonical id cannot disturb the canonical patient ×3, empty ids ×2,
  non-`str` ids ×6 (`None`, int, float, list, bytes, str subclass), canonical ids still accepted ×5, incomplete
  `model_construct` ×2. Against the pre-follow-up behaviour (in memory) all 17 W1 rejection tests fail.
* **Final test-only follow-up** (no production change): `test_a_non_string_patient_id_is_rejected_before_any_store_call`
  ×4 (`None`, int, list, bytes; a spy recording EVERY store attribute access must record nothing) and
  `test_storage_passes_the_exact_requested_patient_id_to_validate_genesis` ×2 (a spy wrapping the real validator
  receives the very same requested object; canonical id still created, padded id still refused). Against
  in-memory broken variants (type check after the lookup / requested id not passed) exactly these tests fail.
* **Residual W3 (low severity, recorded, NOT fixed):** `validate_genesis` can still leak exceptions other than
  `InvalidGenesis` for pathological `model_construct()` values with hostile methods — e.g. a `schema_version`
  object whose `__ne__` raises, a `tzinfo` whose `utcoffset()` raises, or a `str` subclass whose `strip()` raises
  (exact-type checks already make fields like `revision` safe). It fails closed (nothing is written). The production
  storage path never exposes it: `get_or_create_cycle_state` only validates `fresh`, built by `new_cycle_state()`,
  which runs the model's own validators. Possible later fix: exact `str` / `datetime` type checks before comparing,
  or report any per-field error as an `InvalidGenesis` problem.

### 8.5 Step 4, mini-task 4.2 — T1 plan-start validation (implemented with F1/F2 and G1–G3 review follow-ups, awaiting review)

Files: `backend/app/gmp/contracts/cycle.py`, `backend/app/gmp/storage.py`, `backend/tests/test_gmp_transition_validation.py`.
No change to `start_plan`, `register_plan_start`, T2–T9 functions, `evaluation.py`, the replay path of
`save_cycle_state`, or any existing test. Structural only — NOT authorization (Step 5).

Approved decisions: **D1** broad detection trigger; **D2** dedicated `InvalidPlanStart(CycleError)`; **D3** the
plan id must equal `plan_id_for(patient_id, request_id)`; **D4** the general revision-only-successor restriction is
DEFERRED (not implemented; the compatibility test `…two_writers…` is unchanged); **D5** the stored plan must be
`ACTIVE`.

* `cycle.is_plan_start(P, N)` (D1): request ids changed, OR N has an active plan whose (id, kind, duration) differs
  from P's (start, X→Y swap, kind / duration change while active). A plan closing (active → none) is not T1.
* `cycle.validate_plan_start(P, N) -> (request_id, plan_id)`: P eligible (no active plan, not escalated); exactly
  one new request id, none removed or changed; its plan id == `N.active_plan_id` and not already used by another
  request; kind a `PlanKind`, duration a `PlanDuration`, `updated_at` aware; then the real `register_plan_start(P,
  plan_id, request_id, kind, duration, now=N.updated_at)` is REPLAYED and must equal N field by field (exact types,
  plus a JSON-dump backstop). No transition rule is duplicated. `InvalidPlanStart.problems` = `"<field>: <reason>"`.
* `storage._require_plan_for_start(store, P, N, request_id, plan_id)`: reads the plan record directly (it is created
  before the cycle state and is not committed yet, so `get_plan` cannot be used): `plan_id == plan_id_for(...)`;
  record exists and is owned (`_owned`); loads through the versioned `_load(PLAN, …)`; `plan_id`, `patient_id`,
  `generation.request_id`, `cycle_id` (P's), kind / duration (N's), `sequence_in_cycle` (the T1 decision) match;
  `status == ACTIVE`; finally the existing `_fits` rule. Problems are reported as `plan.<field>`.
* `save_cycle_state`: after `_require_persisted(previous)` and before the atomic create —
  `if is_plan_start(P, N): validate_plan_start(...); _require_plan_for_start(...)`. Successors that are not plan
  starts are NOT validated yet (later mini-tasks).
* 49 tests (section "Mini-task 4.2" of `test_gmp_transition_validation.py`): detection ×2; legitimate starts ×6
  (first plan, direct save with stored plan, after T6 + T9, reused leftover record, 10 concurrent copies of one
  request → 1 started / 9 duplicates, aware +03:00 timestamp); stored-plan record ×10 (missing, another patient's,
  plan_id / request / cycle / duration / status mismatch, kind + sequence mismatch, unknown version, non-
  deterministic plan id); request ids ×6 (legit second start, removed / changed / extra entries, plan id already
  used, entry ≠ active plan); T1 + one unrelated field change ×12 (each must report exactly that field); invalid
  active plan / timestamp ×5; wrong-type look-alike; X→Y swap and kind / duration change while active ×3; second
  start while active; start while medical follow-up is required; PURE-ONLY ×2 (adapted second plan after a
  `not_met`, start after a data-collection result — those previous states come from T3 / T4, kept out of storage
  by the H4 decision). Every storage rejection also asserts that no cycle-state row was written. With T1 detection
  disabled in memory, all 15 storage rejection tests fail; with only the stored-plan check disabled, exactly the 10
  plan-record tests fail; the 6 legitimate-start tests pass in every variant.
* Remaining risks: all non-T1 successors (T6–T9, and evaluation results T2–T5) are still unvalidated by storage until
  later mini-tasks; the revision-only-successor rule is deferred (D4); a loadable plan can only have a wrong
  sequence together with a wrong kind (the Plan validator ties them), so a sequence-only mismatch is untestable
  through storage; Firestore read-after-create consistency for the plan record is unverified;
  `check_plan_request` treats an active plan id by truthiness (an empty-string id would count as "no plan") —
  unreachable through storage because D3 forces `plan_…` ids; residual W3-style exception leaks are possible in
  `validate_plan_start` for hostile `model_construct()` objects (fails closed).

**Review follow-up (F1, F2 — implemented, awaiting review).** The independent 4.2 review found two required
fixes; F3–F5 were recorded, not fixed.

* **F1 — the successor is re-validated before storage.** `storage._require_valid_successor(new)`, called in
  `save_cycle_state` after the stored-previous check and the T1 checks, immediately before the atomic create:
  `new.model_dump(mode="json", warnings="error")` → `PlanCycleState.model_validate(...)`; any failure (a model
  rule such as `status plan_active` without a plan, a wrongly typed field) raises the new
  `cycle.InvalidCycleState(CycleError)` with `problems`; the re-validated state must also serialise exactly like
  `new` (else a value would be normalised on reload, e.g. a padded `cycle_id` → `<field>: would be stored in a
  non-canonical form`). Before F1, such a state was saved and `load_cycle_state` then raised `ValidationError`
  for that patient forever. Placed AFTER the T1 checks so T1 forgeries keep their specific `InvalidPlanStart`
  diagnosis; nothing invalid can reach `store.create` either way. `warnings="error"` keeps a rejected input from
  emitting a Pydantic `UserWarning`.
* **F2 — T1 detection no longer trusts `__eq__`.** `cycle.is_plan_start` first requires exact plain types
  (request ids: `dict` of `str` → `str`; active plan: `str` / `PlanKind` / `PlanDuration` / `None`); anything else
  counts as a plan start and is validated (fail-safe); plain request-id dicts are compared with `dict.__eq__`
  itself. `validate_plan_start` also requires a plain `dict` of `str` → `str` (`processed_request_ids: must be a
  plain dict of str -> str …`). Before F2, a `dict` subclass whose `__eq__` always returns True carried a forged
  request entry past detection and was saved; so could always-equal `str` subclasses in the active-plan fields.
* 15 tests (section "4.2 review follow-up: F1 and F2"): F1 inconsistent successors ×6 (plan_active without a plan,
  escalation status without escalation, adapted plan with counter 0, two unsuccessful plans without escalation,
  wrong field type, value normalised on reload) — rejected, no row written or modified, stored state still
  loadable and unchanged; F1 reports the normalised field; legitimate T1 and T6 still saved; F2 always-equal dict
  (new forged entry, and rewriting an existing entry), always-equal active-plan values, non-plain request-id
  mappings ×3, a plain-string kind on an unchanged plan. Mutation probes (in memory): with F1 disabled all 7 F1
  rejection tests fail; with storage given the pre-F2 `is_plan_start` all 4 storage-level F2 tests fail (the 3
  pure F2 unit tests call `cycle` directly).
* Still open from the review: **F3** (low) closing a plan without a history record, and an active kind / duration
  without a plan id, are still accepted (not T1; later mini-tasks); **F4** (low, needs a decision) the stored
  adapted plan's `previous_plan_id` is not bound to the cycle's last unsuccessful plan — reachable only because
  T2–T5 results can still be saved (H4 storage enforcement pending); **F5** (low) W3-style exception leaks for
  hostile objects (fail closed).

**Second review follow-up (G1, G2, G3 — implemented, awaiting review).** An independent review of 4.2 + F1/F2
found three bypasses with one root cause: caller objects were trusted after a check on a different
representation.

* **G1 — the stored previous state is authoritative.** `storage._require_persisted` now also compares the
  CANONICAL storage payload (`_state_payload` / `_canonical`: `json.dumps(_dump(CYCLE, …), sort_keys=True)`; JSON
  encoding reads the underlying str / int data, so a field value with its own `__eq__` cannot fake equality) and
  RETURNS THE STORED STATE. `save_cycle_state` then uses that stored state for T1 detection, `validate_plan_start`,
  `_require_plan_for_start`, the revision check and the record id. The replay path additionally compares `new`
  canonically with the stored state and returns the STORED state (never the caller's object). Before G1 a
  `previous` whose `cycle_id` was an "equals-everything" str subclass passed, and a genuine-looking T1 built on it
  was saved with `cycle_id='cyc_attacker0000'`.
* **G2 — exactly what is written is validated.** `storage._require_valid_successor` (F1 step unchanged) now also
  builds the ACTUAL payload `_dump(CYCLE, new)` (top-level timestamps via `iso()`), round-trips it through JSON as
  the store does, loads it back with `_load`, and requires the reloaded record to re-serialise identically
  (`InvalidCycleState`: `… cannot be loaded back` / `… payload is not canonical`). It returns (payload, reloaded):
  that payload is what `store.create` writes, and `save_cycle_state` returns the reloaded state. Before G2 an
  `updated_at` `datetime` subclass whose `strftime` returned garbage passed F1, was written, and the state no
  longer loaded.
* **G3 — exact identity types.** `storage._require_exact_identity`: `patient_id` must be exactly `str` and `revision`
  exactly `int`, for both `previous` and `new`, before any comparison (`ValueError: <previous|new>.<field> must be
  …`). After G2 the reloaded successor's revision must equal the STORED revision + 1 and its patient the stored
  patient (plain values) — a second layer. Before G3 a revision whose `==` and `!=` both returned False was written
  as record `patA_00000099`.
* Error ordering and messages of all earlier checks are unchanged. One existing test helper constant changed:
  `tests/test_gmp_storage.py::_SAVE_CYCLE_CREATE`, the text anchor the Step 1 bypass mutations C19 / C20 inject
  after, now names the new create line (`store.create(CYCLE_STATES, _state_id(successor.patient_id,
  successor.revision), payload)`); the injected mutations and their assertions are unchanged.
* 13 tests (section "4.2 review follow-up: G1, G2, G3"): G1 hostile `cycle_id` cannot smuggle a change through a
  T1, `_require_persisted` returns the stored state, a same-content look-alike only yields stored values; replay
  with a hostile `new` of identical content returns the stored state and writes nothing, replay with a hostile
  `new` that only claims equality is rejected and writes nothing; G2 garbage-iso `updated_at` rejected before any
  write (stored state still loadable), the written record is exactly the validated payload; G3 lying revision
  rejected before any write, exact str / int identity ×4, successor revision checked against the stored revision.
  Mutation probes (in memory): G1 off (old `_require_persisted`) → both G1 stored-state tests fail; G2 off (F1 only)
  → the garbage-timestamp test fails; G3 off (no exact-type check) → all 5 exact-type tests fail (the continuity
  check still blocks the lying revision's write, with a different message). The two replay tests are guarded by
  the replay branch's own canonical comparison, which the G1 probe does not disable.
* Still open: F3, F4, F5 (above); every non-T1 successor is only checked to be a valid, canonical, loadable state.

---

## 9. Tests

### 9.1 Test files
| File | Tests | Purpose |
|---|---|---|
| `test_api.py`, `test_store.py` | 10, 2 | Pre-GMP app API and store. |
| `test_gmp_contracts.py`, `test_gmp_schema_drift.py`, `test_gmp_backend_alignment.py` | 25, 23, 27 | Contracts, frozen released schemas/hashes, alignment with backend values. |
| `test_gmp_cycle.py`, `test_gmp_reading_safety.py` | 26, 27 | Plan-cycle business rules; reading classification and escalation. |
| `test_gmp_safety_hardening.py`, `test_gmp_safety_hardening_p11.py` | 174, 207 | Phase 1 / 1.1 regressions (H1–H4, M1, L1, identifier screening). |
| `test_gmp_h4_bypasses.py` | 15 | H4: the three bypasses (substitute plan, forged met, forged not met), option (a) refusal with no write and no state change, later evaluation still possible, plan-id mismatch, refusal cases, trusted-object forgery, issuer/applier guards. |
| `test_gmp_storage.py` | 147 | GMP storage incl. plan-write guard, the Step 1 cycle-state tripwire and the Step 2 stored-previous tests. |
| `test_gmp_transition_validation.py` | 161 | U1 Step 4: 4.1 T0 genesis (+ follow-ups, 84), 4.2 T1 plan start (49), F1/F2 (15) and G1–G3 (13) follow-ups; T2–T9 not yet. |
| `gmp_trust_helpers.py` | — | Helpers: seeding relationships, `trusted_team`, `close`, `plan_for`. |

### 9.2 Results at this checkpoint (after Step 3, run from `backend/`)
| Command | Result |
|---|---|
| `python -m pytest tests -q` | **844 passed**, no warnings (669 after Step 1; +14 in Step 2; Step 3 added none; +84 in mini-task 4.1 and its follow-ups; +49 in mini-task 4.2; +15 F1/F2; +13 G1–G3) |
| `python -m pytest tests/test_gmp_*.py -q` | **832 passed** |
| `python -m pytest tests/test_gmp_transition_validation.py -q` (also with strict warnings) | **161 passed** |
| `python -m pytest tests/test_gmp_storage.py tests/test_store.py -q` | **149 passed** |
| the three Step 3 tests (individually and together, also with strict warnings) | **3 passed** |
| new Step 1 / relevant guard tests without the old fixture (`-k "(guard or bypass_the_store_api or legitimate_cycle or tripwire_flags_unauthorized_cycle or store_implementation or only_the_cycle_state) and not revisions and not history"`) with strict warnings | **103 passed** |
| `python -m pytest tests -q -W error::UserWarning -W error::ResourceWarning -W error::pytest.PytestUnraisableExceptionWarning` | **2–4 failed** (varies run to run; after the G1–G3 follow-up: 4 failed / 840 passed, each passing when run individually) — all `ResourceWarning`, known issue below; the GC-timed warning can also land in a test's setup (reported as an *error*) or in an unrelated test such as `test_gmp_schema_drift.py::…[MealPage]` (which passes alone; schemas unchanged) |

**Known strict-warning failures (pre-existing, not Phase 1.1 / Step 1):** the conftest `store` fixture
(`tests/conftest.py`) and older tests (`test_store.py`, parts of `test_gmp_storage.py`) never close SQLite
connections (`SqliteStore` has no `close()`). The `ResourceWarning` is raised at garbage collection and attributed to
whichever test is running then (seen: `test_only_start_plan_writes_plan_documents`, the `C05` / `C08` bypass tests,
`test_only_the_cycle_state_functions_write_cycle_states`, `test_concurrent_plan_requests_start_exactly_one_plan[shared]`);
the number of affected tests varies with GC timing. Each passes alone. No Pydantic warnings remain.
Under `PYTHONTRACEMALLOC` (≈80× slower) `test_concurrent_plan_requests_start_exactly_one_plan[separate]` can fail with
`database is locked` (timing only).

---

## 10. Uncommitted changes (complete list, all under `backend/`)

Earlier GMP storage work (2026-11-19) + Phase 1.1 (2026-11-21) + H4 and U1 Steps 1–3 + mini-task 4.1 (2026-11-22;
Step 2 and 4.1 changed `app/gmp/storage.py`, 4.1 changed `app/gmp/contracts/cycle.py`, Steps 1–3 changed
`tests/test_gmp_storage.py`, 4.1 added `tests/test_gmp_transition_validation.py`):

* Modified: `README.md` (GMP storage section), `app/gmp/contracts/__init__.py`, `app/gmp/contracts/cycle.py`,
  `app/gmp/contracts/plan.py`, `app/gmp/contracts/safety_config.py`, `tests/test_gmp_cycle.py`,
  `tests/test_gmp_reading_safety.py`, `tests/test_gmp_schema_drift.py`.
* Added (untracked): `app/gmp/contracts/text_safety.py`, `app/gmp/contracts/trust.py`, `app/gmp/evaluation.py`,
  `app/gmp/storage.py`, `app/gmp/trusted.py`, `tests/gmp_schemas/1.0.0/` (9 schemas), `tests/gmp_schemas/RELEASED.json`,
  `tests/gmp_trust_helpers.py`, `tests/test_gmp_h4_bypasses.py`, `tests/test_gmp_safety_hardening.py`,
  `tests/test_gmp_safety_hardening_p11.py`, `tests/test_gmp_storage.py`, `tests/test_gmp_transition_validation.py`,
  `GMP_PROGRESS_HANDOFF.md` (this file).
* Deleted: the 8 old flat `tests/gmp_schemas/*.schema.json` (moved into `tests/gmp_schemas/1.0.0/`).

No database was modified at any point: the app database path `backend/dms.db` does not exist on the development
machine; all tests use temporary files or `:memory:`.

## 11. Known limitations and unresolved questions

* All clinician items in 5.3; product items: timing-guard replacement (timezone source), plan versioning, who
  triggers evaluation (scheduler vs patient), late readings after evaluation, doctor assignment confirmation,
  handling of `unclassified` readings, patients without doctor/caregiver (never "fully delivered").
* Trust tokens and private functions stop accidental misuse only; no in-process security boundary (U2).
* Storage is trusted: a direct writer to `gmp_plans` could replace a plan's content under the same id.
* Residual W3 (low): `validate_genesis` may leak non-`InvalidGenesis` exceptions for hostile `model_construct()`
  values; fails closed; not reachable from the production storage path (section 8.4).
* After mini-task 4.2 only T0 (genesis) and T1 (plan start) are structurally validated by storage; every other
  successor is only checked to be a valid, canonical PlanCycleState that loads back identically (F1, G2) until
  later mini-tasks (section 8.5). The stored previous state is authoritative (G1); identity fields are exact
  types (G3).
* No GMP API endpoints or authentication yet (patient / doctor `actor_id` must come from the JWT; service identity
  for a scheduler).

## 12. How to resume

1. `git status` must show the list in section 10 (nothing lost, nothing staged).
2. Run `cd backend && python -m pytest tests -q` → expect **844 passed**.
3. Wait for review of mini-task 4.2 and explicit approval of the next Step 4 mini-task, then implement ONLY that
   mini-task (sections 7.2, 7.5, 7.6): demonstrate that every legitimate transition T1–T9 satisfies the invariants
   before enforcing them; include the Step-4 compatibility tests listed under 7.6. Do not start Step 5
   (authorization registry) or Firestore work. Stop after each mini-task.
