# GMP: D2 Implementation Audit (persistent critical-glucose safety hold)

Date: 2026-12-28. **Read-only audit.** No source, test, configuration, data or repository was changed. Tests ran with `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`.

Measured against the seven confirmed D2 requirements in `GMP_SCOPE_RECONCILIATION_AUDIT.md` §7, where D2 = option (a), selected.

**Code inspected:**

| Component | Location | Commit |
|---|---|---|
| GMP Backend | `Documents\patient_interface` | `c5a1ca9` + working tree |
| ML library | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `59020ae` + working tree |
| System Backend (SB) | `Documents\DMS_System_Backend` | `efd1e25` + working tree |
| Canonical app / dashboard | `Documents\DMS_shared_baseline_candidate` | `b1d2ee2` + working tree |
| Dashboard hold patch v2 | `GMP_audits\patches\GMP_PATCH_dashboard_hold_history_v2.*` | unapplied |

## 1. Verdict

The GMP Backend logic for D2 is implemented and well tested, but **the hold cannot be triggered in the real system today**. The System Backend never sends a glucose classification to GMP:
- `app/services/gmp_events.py` is marked "NOT WIRED";
- no classifier exists;
- the patient-data bundle carries every reading as `"unclassified"`.

GMP treats unclassified readings as ordinary data and keeps generating, so in the integrated system steps 1–5 never occur.

On the doctor side, the backend clearance API is correct. But no doctor interface in the System Backend working tree can show or clear a hold. The only client is an unapplied dashboard patch.

## 2. Requirement table

| Requirement | Status | Evidence (file / function / API) | Gap |
|---|---|---|---|
| **1. Detect critical readings** | **PARTIAL** | **GMP side:** `POST /gmp/internal/glucose-events` (service assertion `gmp.glucose_event`) → `orchestrator.record_glucose_event` → `lifecycle.on_glucose_event`. GMP never classifies; it accepts the SB's authoritative `classification` (`state.GlucoseEvent`). Tested (`test_gmp_meal_plans.py`). **SB side:** sender `services/gmp_events.send_glucose_event` exists and is tested with a fake transport only. | The SB has **no classifier** and **no ingestion point** (readings are written by the app straight to Firestore). `gmp_patient_data.py:119` sets `classification="unclassified"`. ML `glucose.py` takes no safety action on unclassified readings. **No critical event reaches GMP end to end.** Which readings are critical is a clinical rule; this audit does not define one. |
| **2. Exactly one permitted regeneration** | **PASS** (GMP Backend) | `lifecycle.py`: an episode opens with `regeneration="pending"`; `claim_attempt` (atomic, 5-minute lease); `complete_attempt` records the single clinical outcome (`succeeded / refused / not_applicable`); duplicate event ids are ignored; critical events during the attempt are only recorded (`already_regenerating`). `orchestrator.run_pending_regeneration`. Tests: `test_first_critical_event_is_accepted_fast_and_regenerates_once_atomically`, `test_duplicate_delivery_never_causes_another_attempt`, `test_a_redelivered_or_new_event_retries_an_owed_attempt_without_a_hold`. | Technical failures (storage or source down) retry the *same* attempt up to `MAX_TECHNICAL_FAILURES = 5`, then count it as completed (fail-safe). This is not a second clinical regeneration. Depends on requirement 1 for real use. |
| **3. Still critical → suspend generation** | **PASS** (GMP Backend) | `lifecycle.on_glucose_event`: a critical reading measured after `completed_at` creates `GenerationHold(reason="critical_after_regeneration")`. `orchestrator.request_plan` step 2 refuses with `generation_on_hold` (HTTP 409). `lifecycle.activate_plan` raises during a hold. Further critical events → `recorded_during_hold`; the run endpoint returns `nothing_to_run`. Late readings (measured before completion) decide nothing. Test: `test_still_critical_after_the_attempt_sets_a_hold_and_blocks_generation`. | ~~Replacements are also paused while an episode is open, before any hold.~~ **Corrected 2026-12-28 in the backend candidate (§9):** only an active hold blocks replacements, as you decided. The active repository still has the old rule. |
| **4. Patient referred for doctor evaluation** | **PARTIAL** | `GET /gmp/meal-plans/status` returns `hold` and `doctor_evaluation_required: true`. App: `gmp_meal_plan_screen.dart` `_HoldCard`, text `gmp_hold_body` (EN / AR) "Your doctor needs to review your recent glucose readings… contact your care team or emergency services now". The replacement flow shows a blocked state (`GmpReplacementBlocked`). Doctor read view: `GET /gmp/clinician/patients/{uid}/hold`. | **No notification to the doctor.** Nothing tells the linked doctor that a hold exists; they must look. There is no hold view in the SB-tree dashboard. The "referral" is a message to the patient only. |
| **5. Resume only after doctor evaluation and authorisation** | **PARTIAL** | `POST /gmp/meal-plans/holds/clear` → `authority.linked_doctor` → SB `GET /api/v1/gmp/doctor-authorization` (`require_doctor`, revocation check, `repo.doctor_linked`, service assertion `gmp.doctor_link_check`) → `lifecycle.clear_hold`. Records `cleared_by`, `cleared_at`, `decision_reference` (required, 3–200 characters; enforced by `GenerationHold` validation). The patient cannot self-clear (`test_gmp_security_contract.py`). An unlinked doctor gets 403 (`test_doctor_clearance_releases_the_hold_and_generation_resumes`). Clearing twice is refused. | **Backend: correct.** **Gaps:** (a) no usable doctor client in the SB working tree, because the dashboard has no hold UI (see §3); (b) the "evaluation" is recorded only as a free-text reference, with no structured evaluation record; (c) after clearance there is no automatic new plan (the patient requests one). (b) and (c) are consistent with D2 as written; they are noted, not added as requirements. |
| **6. Previous plan preserved in history / audit** | **PASS** | A hold never removes plans (`lifecycle` docstring; `state` invariants). Regeneration supersedes the previous version (`_activated`: `status="superseded"`, `superseded_by`), never deletes it. The hold keeps the current active plan visible. Holds and episodes stay in state after clearance (`status="cleared"`). The event ledger is `processed_events`. Tests: `test_still_critical…` (`len(versions) == 2` and the active plan is kept), `test_replacement_supersedes_and_keeps_history`. Doctor history: `GET /gmp/clinician/patients/{uid}/plans/history`. | `processed_events` is capped at 2,000 entries in the state record; the durable event ledger in `plan_store` is authoritative. Firestore variants were **skipped** here (no emulator). |
| **7. A safety stop, not an approval workflow** | **PASS** (GMP code) | No doctor gate exists in `orchestrator.request_plan`, `replacements.py` or the API. Every "approved" in these paths refers to **pinned release inputs** (catalogue, templates, policy, target protocol), not to a doctor. A doctor's only write action in GMP is `holds/clear`. The other clinician endpoints are read-only. The hold exists only with `reason="critical_after_regeneration"`. | **Outside D2, still open:** generation still depends on SB data that today needs a doctor: doctor-reviewed allergies / restrictions (**D3**) and doctor-entered targets unless GMP calculates them (**D4**). The app's patient-information text (`pi_intro`, `pi_gmp_needs_review`) still says a doctor must review entries. These are not approvals of plans or replacements, so D2 is unaffected. |

## 3. Why the doctor hold-clearing mechanism depends on D1

1. **The API exists in GMP; the screen does not.** The GMP Backend offers `GET /gmp/clinician/patients/{uid}/hold`, `GET …/plans/history` and `POST /gmp/meal-plans/holds/clear`. Any authenticated, linked doctor client can use them. The only doctor client in the project is the **DMS doctor dashboard**, which D1 classifies as a DMS application ("Is the doctor dashboard part of GMP?").
2. **The SB working-tree dashboard has no GMP code.** `doctor_dashboard/js/data/` contains only `api.js`, `auth.js`, `cache.js`, `http.js` and `mock`, and nothing references `holds/clear` or the clinician endpoints.
3. **The hold UI exists only as an unapplied patch** (`GMP_PATCH_dashboard_hold_history_v2.diff`). It adds `js/data/gmp-clinician.js` (hold view, history, clearance with a typed reference and an explicit confirmation) and modifies `js/pages/review.js` and `js/ui/clinical-review-ui.js`.
4. **The patch is built on the "Clinical Review" page.** That page exists only in the shared candidate's uncommitted working tree: `clinical-review.js`, `review.js` and `clinical-review-ui.js` are untracked there. The same page contains the **doctor target creation / submission and allergy-review screens** (`createTargets`, `editTargets`, `submitTargets`, `confirmSection`). These are the approval screens your "no doctor approvals" position excludes. Applying the patch as it stands therefore brings those approval screens into the SB dashboard along with the hold view. This is why D1 offers option (b), "only the hold view / clear".
5. **Configuration that would also be needed** (DMS-side, not done):
   - `CONFIG.gmpBaseUrl` (null in the patch; the views then say "not configured");
   - the dashboard's origin added to the GMP Backend's `DMS_CORS_ORIGINS`, since the default regex allows only localhost.

**So D1 decides:**
- whether the hold view and clearance are placed in the DMS dashboard at all;
- whether they come with or without the approval screens around them;
- whether another doctor client is used instead.

Until D1 is decided, D2 step 5 has a correct backend but **no supported interface** for a doctor.

## 4. Missing work (not authorised by this audit)

**Backend**
- **System Backend:**
  - an authoritative glucose classification (the clinical rule must come from you or a clinician; none is invented here);
  - an ingestion point that sees each new reading;
  - wiring `send_glucose_event` to the GMP endpoint (`GMP_BACKEND_BASE_URL`, service assertion), with retries.
- **GMP Backend (optional):** a doctor notification when a hold is set. This also needs a DMS notification channel.
- **GMP Backend (optional):** a structured clearance record beyond `decision_reference`, only if you require it.

**Frontend**
- **Doctor dashboard:** a hold list or view and a clearance action, without the approval screens if D1 = (b). Needs `gmpBaseUrl` and a CORS origin.
- **Patient app:**
  - the hold card exists;
  - the patient-information texts that still say "must be reviewed by your doctor" depend on D3, not D2;
  - the 429 patch (from the reality audit) is still unapplied.

**Integration**
- An end-to-end run: reading → SB classification → `glucose-events` → one regeneration → second critical → hold → doctor clears through a real client → a new plan.
- Firestore-backed hold persistence verified against the emulator (skipped here).
- Staging: none exists.

## 5. Points for your attention (no decision changed)

1. ~~Replacements during an open episode or hold are paused.~~ **Decided 2026-12-28:** replacements are blocked only while an active Critical Glucose Hold exists. Implemented in the backend candidate (§9).
2. **Unclassified readings are not a safety signal** in GMP (`glucose.py`). That is correct, because GMP must not classify. But it means the safety hold depends entirely on the SB integration in §4.

## 6. Tests executed (read-only)

| Suite | Result |
|---|---|
| GMP Backend: `test_gmp_m1_two_plan_lifecycle`, `test_gmp_meal_plans`, `test_gmp_safety_hardening`, `test_gmp_safety_hardening_p11`, `test_gmp_reading_safety`, `test_gmp_transition_validation`, `test_gmp_meal_replacement`, `test_m22_doctor_links`, `test_gmp_storage` | **1,418 passed, 0 failed** |
| GMP Backend: `test_gmp_security_contract`, `test_gmp_production_engineering`, `test_gmp_meal_plans_firestore` | **25 passed, 0 failed, 70 skipped** (Firestore emulator not running) |
| System Backend: `test_gmp_data.py -k "doctor or authoriz"` (doctor-authorization endpoint) | **1 passed** |
| System Backend: `-k "gmp_event or glucose_event"` (event sender, fake transport) | **1 passed** |

**Not run:**
- the GMP ↔ SB real harness (its script was not located in this audit);
- the Flutter and dashboard JS tests;
- Firestore emulator tests;
- any end-to-end path (it cannot run: no event source).

## 7. Is it safe to proceed to the next development stage?

- **For development: yes.** The GMP Backend's D2 state machine is correct, atomic, idempotent and fail-safe. It needs no change to match D2 steps 2, 3, 6 and 7, so integration work can build on it.
- **For release to real patients: no.** The safety hold cannot currently activate: no classified critical reading ever reaches GMP. A doctor also has no supported way to see or clear a hold. Both must be closed, and verified end to end, before D2 can be called satisfied in practice.

## 8. Untouched-state confirmation

| Repository | HEAD | Status entries (`-uall`) | Staged |
|---|---|---|---|
| GMP Backend | `c5a1ca9` | 113 | 0 |
| ML | `59020ae` | 301 | 0 |
| System Backend | `efd1e25` | 110 | 0 |
| Shared candidate | `b1d2ee2` | 130 | 0 |

All four repositories match their counts from before the audit. The only file created is this report, which is outside every repository.

## 9. Correction (2026-12-28): replacements are blocked only by an active hold

**Your decision:** meal replacements are blocked **only while an active Critical Glucose Hold exists**. An open glucose episode without a hold must not block them.

**Where the correction was made:**
- **Changed:** the GMP Backend candidate only (`Documents\GMP_Backend_candidate`, `c5a1ca9` + working tree).
- **Not changed:**
  - the active GMP Backend repository (`Documents\patient_interface`), which **still has the old rule**;
  - the ML library and the System Backend;
  - the app (`DMS_shared_baseline_candidate`).
- **Backup before editing:** `DMS_backups\2026-12-28_pre_replacement_hold_fix_backend_candidate` (1,658 files, 0 hash mismatches, git bundle verified).
- **Files changed:** exactly 2, confirmed against the backup manifest:
  - `backend/app/gmp/meal_plans/replacements.py`;
  - `backend/tests/test_gmp_meal_replacement.py`.

  CRLF line endings were preserved.

**Every condition that blocks a replacement:**

| Layer | Condition | After the correction |
|---|---|---|
| GMP Backend `replacements._state_problem`: used by assess / options (`_context`) and again inside the atomic commit of confirm | (1) no active plan · (2) not the active plan · (3) active hold · (4) **open episode** | (1)–(3) kept; **(4) removed** |
| GMP Backend `list_meals` | not the active plan | unchanged (it never checked the episode) |
| GMP Backend `_context` / `confirm`, other checks | catalogue / templates / policy configured; plan readable; valid day; no past day; fresh patient data from the SB; target check (`assess_plan_request`); 5-minute assessment; identical binding (allergies, restrictions, conditions, medications, targets, catalogue / rule versions); ML suitability; independent re-validation by `verify_meal_plan`; atomic compare-and-set | **all unchanged** |
| ML `dms_ml.meal_plan.replacement` | allergen / restriction / nutrition / category checks; no glucose or episode condition | unchanged (nothing to change) |
| API router | maps the backend result to `409 on_hold` | unchanged |
| Patient app (`gmp_meal_plan_screen.dart`) | the Replace button is disabled when `doctor_evaluation_required` is true, which the status API sets only for an **active hold** | already correct; unchanged. One code comment (`gmp_meal_plan.dart:450`, "safety hold / glucose episode") is now slightly outdated. |

**Behaviour after the correction:**
- **Open episode, no hold:** assess and confirm work normally, with every check above applied.
- **The episode's owed regeneration attempt** is not lost. It runs once later and supersedes the then-active plan (the replaced plan stays in history). It is never repeated.
- **Active hold:** assess and options answer `409 on_hold`. A confirm of an earlier assessment is refused (`assessment_invalid`, "…until a doctor evaluates and clears the hold"). Nothing is saved.
- **After the linked doctor clears the hold** (authorised through the SB doctor-link check, with a written decision reference): replacements work again. The patient cannot clear the hold (403).

**Regression tests (candidate):**

| Test | Proves |
|---|---|
| `test_an_open_episode_alone_does_not_block_but_an_active_hold_does` (replaces old test 8) | episode open, attempt completed (refused), no hold → confirm 201; then hold → assess 409, confirm refused, versions unchanged |
| `test_an_owed_regeneration_does_not_block_and_still_runs_exactly_once_afterwards` | attempt still **pending** → confirm 201; the attempt then runs once, supersedes the replaced plan (kept as version 2), and a second run does nothing |
| `test_after_the_doctor_clears_the_hold_replacements_are_possible_again` | hold blocks; patient self-clear 403; linked doctor clears (200, `cleared_by` recorded); a new replacement confirms 201 |

**Proof that the tests detect the old rule:** the replacement tests were run with the old `_state_problem` injected from a scratchpad pytest plugin (no candidate file changed). The 2 open-episode tests **fail** (refused "…while a critical glucose episode is open"); the other 28 pass. With the corrected code, all 30 pass.

**Test results (candidate backend with `GMP_ML_candidate` on the path):**

| Run | Result |
|---|---|
| Before the change: `test_gmp_meal_replacement.py` + `test_gmp_meal_plans.py` | 81 passed |
| After: `test_gmp_meal_replacement.py` | **30 passed, 0 failed** |
| After: the **full** candidate backend suite | **1,764 passed, 0 failed, 102 skipped** (Firestore emulator tests skipped: no emulator) |
| Flutter | not run (no app code changed) |

**Behaviour to know (not a new rule):** if a replacement is confirmed while the episode's attempt is still owed, the later regeneration replaces the patient's choice with a newly generated plan. The choice stays in history. This follows from D2 (exactly one regeneration) together with your replacement rule.

**Not done, and why:**
- **Porting to the active repository** (`patient_interface`): you restricted this task to candidate copies. The change is the same 2-line removal in `_state_problem`, plus the tests.
- **The candidate is behind the active repository** (it lacks later work such as target calculation, preflight and rate limiting). The correction is independent of that work.

**Requirement matrix (§2) after the correction:** the status of requirements 1–7 is unchanged. Requirement 3 stays **PASS**: generation is still suspended by an active hold, and replacements are now blocked only by it.

**Update (2026-12-28, later):** the correction was ported onto the **newest code** in `Documents\GMP_Backend_candidate_v2` (a verified copy of the active GMP Backend), together with a 9-step D2 sequence test. Full suite: 1,839 / 0 / 128. `GMP_Backend_candidate` is superseded.

The D1 = (b) doctor hold page now exists and is tested in `Documents\GMP_Dashboard_hold_candidate` (dashboard 407 / 0 / 1). This closes the "no doctor interface" gap of requirements 4 and 5 **in a candidate only**. It is not deployed, and it has not been run in a browser against a running GMP Backend.

See `GMP_80_PERCENT_IMPLEMENTATION_REPORT.md`.
