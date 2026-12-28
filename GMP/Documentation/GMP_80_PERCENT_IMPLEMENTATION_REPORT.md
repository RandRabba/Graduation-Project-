# GMP: 80% Implementation Mission, Fresh-Baseline Reconciliation Report

Date: 2026-12-28. Scope baseline: `GMP_SCOPE_RECONCILIATION_AUDIT.md` (D1 = (b), D2 = (a), and the replacement rule decided; D3–D12 open).

**Candidate copies only.**
- No active repository was modified (each verified byte-identical, see `GMP_BACKUP_AND_INTEGRITY_REPORT.md`).
- Nothing was committed, pushed, merged or deployed.
- No Firebase project was touched.

## 1. Result in one paragraph

The replacement-rule correction now sits on the **newest code**. `GMP_Backend_candidate_v2` is a verified copy of the active GMP Backend; the correction and its regression tests were ported into it, and the old candidate was not copied over it. The complete 9-step D2 sequence is tested and passes. The D1 = (b) doctor interface (Critical Glucose Hold view / history / evaluation / clearance only, no approval screens) is built and tested in a new dashboard candidate.

**Verified project completion stays at 60.9%** on the fixed 38-requirement rubric. Today's work resolved scope decisions and closed the hold-interface and replacement-rule gaps, but none of the 38 requirement statuses can move without an open decision, data, infrastructure or an authorisation (`GMP_REMAINING_BLOCKERS.md`). **80% is not reached**, and it cannot be reached without those inputs.

## 2. Baseline reconciliation

| Item | Old candidate `GMP_Backend_candidate` | New candidate `GMP_Backend_candidate_v2` |
|---|---|---|
| Base | `c5a1ca9` + an **older** working tree (96 entries) | `c5a1ca9` + the **current active working tree** (113 entries, byte-identical diff) |
| Missing in the old one | `preflight.py`, `rate_limit.py`, `backup.py`; target calculation (`with_targets`, `target_protocol` in `library.py` / `orchestrator.py` / `replacements.py`); changes in `plan_store.py`, `service_auth.py`, `main.py`, router, `FIRESTORE.md`; tests `test_gmp_backup`, `test_gmp_calculated_targets`, `test_gmp_firestore_indexes`, `test_gmp_nutrient_honesty`, `test_gmp_preflight`, `test_gmp_production_engineering` (+ firestore), `test_gmp_released_configuration`; changed `conftest.py`, `test_gmp_assessment.py` | all present |
| Status | **superseded, reference only** (not deleted) | **the correct candidate baseline** |

**How v2 was made:**
1. Verified snapshot of the active repository (zip + manifest + git bundle).
2. Extraction into a new directory.
3. 607 / 607 hashes matched; same HEAD; identical `git status` and `git diff`.

**What was ported, and only this:**
- `backend/app/gmp/meal_plans/replacements.py`:
  - the open-episode condition was removed from `_state_problem`;
  - the docstring was updated;
  - the target-calculation lines of the newer code were kept.
- `backend/tests/test_gmp_meal_replacement.py`:
  - the 3 regression tests (installed as the exact verified diff; both bases were byte-identical);
  - plus the new D2 sequence test.

## 3. The replacement rule (fixed)

- **Only an active Critical Glucose Hold blocks a replacement.** Checked at assess / options and again inside the atomic commit of confirm.
- **An open episode alone does not.**
- **All other checks are unchanged:**
  - the active plan; a valid and not-past day;
  - fresh System Backend data; targets;
  - the 5-minute assessment and identical binding (allergies, restrictions, conditions, medications, targets, catalogue / rule versions);
  - ML suitability;
  - independent `verify_meal_plan` re-validation;
  - compare-and-set commit.
- **The patient app** already disabled Replace only for an active hold (`doctor_evaluation_required`), so no change was needed.
- **Proof:** with the old rule injected (a scratchpad plugin; no file changed), the 3 open-episode tests **fail**. With the fix, all 31 pass.

## 4. D2 interaction: the complete sequence (test `test_d2_sequence_replacement_before_the_one_regeneration_then_hold_then_doctor_clearance`, PASS)

| Step | What the test does and checks |
|---|---|
| 1 | The patient requests a plan → **version 1**, active. |
| 2 | A critical event opens an episode. Its one regeneration is held **pending** (background run disabled in the test); status shows `open_episode.regeneration = pending`, `doctor_evaluation_required = false`. |
| 3 | The patient replaces day 2 breakfast → **201**, **version 2** (trigger `patient_meal_replacement`). Not blocked by the episode. |
| 4 | The owed regeneration runs (`/gmp/internal/regenerations/run`) → `regenerated`. |
| 5 | `GET /gmp/meal-plans/active` returns **version 3**, `status = active`, `trigger = critical_glucose_regeneration`. |
| 6 | `GET /gmp/meal-plans/history`: v3 active · v2 **superseded** (`superseded_by` = v3, trigger `patient_meal_replacement`) · v1 superseded. `GET /gmp/meal-plans/{v2}` still returns version 2 with the patient's chosen breakfast and its replacement record (`previous_plan_id` = v1). The doctor's `GET /gmp/clinician/patients/{uid}/plans/history` shows the replacement (day 2, breakfast, new meal). |
| 7 | A second run → `nothing_to_run` (no second regeneration). |
| 8 | A critical reading measured after the attempt → `hold_set`; no regeneration; still 3 versions; `assess` → **409 on_hold**. |
| 9 | An unlinked doctor gets **403**. The linked doctor clears the hold with a reference → 200. A new replacement on v3 → **201** (v4). |

**How the patient's replacement is retained:**
- It becomes plan **version 2**, a complete stored plan.
- When the regeneration activates version 3, version 2 is marked `superseded` (with `superseded_at` and `superseded_by`). It is never deleted or edited.
- It stays readable by id (`GET /gmp/meal-plans/{plan_id}`) and appears in the patient's and the doctor's history. The day / slot / previous meal → new meal record is kept in the plan itself (`meal.replacement`).

**How the new active plan is presented:**
- Version 3 is a **completely new generation** (`generate_meal_plan`, with no preservation of the previous plan), starting on the day of the regeneration, with the same duration.
- It is the only active plan, and its version record carries `trigger = critical_glucose_regeneration` (the dashboard shows "glucose update").
- **The patient's replaced meal is not carried over** into version 3. This follows from D2 (one regeneration, unchanged here); it is not a new rule.

## 5. D1 = (b): the doctor's Critical Glucose Hold page (dashboard candidate)

**Location:** `Documents\GMP_Dashboard_hold_candidate\doctor_dashboard`, a verified copy of the newest dashboard (shared candidate). The source is unchanged.

**New page:** `gmp-hold.html` (sidebar entry "Glucose hold"):
- the patient list;
- then, for one patient:
  1. **view** the active hold (reason, since when) and the glucose episode;
  2. **review** the hold history and the plan / replacement history (read only);
  3. **evaluate**: a required "I have evaluated this patient" confirmation;
  4. **clear**: only while a hold is active, with a 3–200 character decision reference and an explicit confirmation. The GMP Backend checks the doctor-patient link.

**Separate systems:**
- **System Backend:** one read-only `GET /patients/{id}/patient-info` (for the patient's uid).
- **GMP Backend:** its own API (`/gmp/clinician/patients/{uid}/hold`, `…/plans/history`, `POST /gmp/meal-plans/holds/clear`) with the doctor's Firebase token.
- There is no database access between them.

**No approval screens:** the page imports nothing from the clinical-review modules and contains no target / allergy / restriction / plan / replacement approval. A test enforces this.

**Files:**

| | Files |
|---|---|
| New (8) | `gmp-hold.html`, `js/pages/gmp-hold.js`, `js/ui/gmp-hold-ui.js`, `js/data/gmp-clinician.js` (from the reviewed patch v2), `js/data/gmp-hold-patient.js`, `tests/gmp-hold.test.js`, `tests/gmp-hold-contract.test.js`, `tests/fixtures/gmp_clinician_contract.json` |
| Changed (5) | `js/config.js` (`gmpBaseUrl: null`), `js/ui/layout.js` (nav entry), `js/i18n/en.js` / `ar.js` (66 keys each), `package.json` (2 test files) |

**Tests:** 16 new, all pass. Full dashboard suite: 407 passed / 0 failed / 1 skipped.

**Not done:**
- a browser run against a running GMP Backend (no real Firebase sign-in available here);
- deployment: `gmpBaseUrl` stays null, so the page says "not configured".

## 6. Completion measures (correct candidate baseline, evidence only)

Same fixed rubric as `GMP_FULL_SYSTEM_REALITY_AUDIT.md` §7 (38 requirements, weight 82.5). Computed by live formulas in `GMP_REQUIREMENT_COMPLETION_MATRIX.xlsx` and cross-checked independently.

| Measure | Value | Definition |
|---|---|---|
| **Engineering implementation completion** | **74.8%** | Code exists and is tested (INT / ISO 1.0, PART 0.5) |
| **Test verification** | **59.4%** | Weight of requirements with passing automated tests (ISO or INT) |
| **Backend integration readiness** | **68.8%** | Rubric score over the Backend / API / Integration requirements (12) |
| **Real-patient readiness** | **Not ready: 1 of 5** critical patient-facing requirements at INT (20%); **0 real patients** can receive a plan today | R01, R06, R21, R25, R29; real-data run and SB defaults (R23) |
| **Overall verified project completion** | **60.9%** | Rubric score (INT 1.0, ISO 0.6, PART 0.3, MISS 0) |
| Integration-verified (supporting) | 40.0% | INT weight only; critical at INT: 8 of 18 |

**Why today's work does not move a status:**
- **R25** (replacement) was already INT; the rule change keeps it INT.
- **R10** stays PART: D2 is resolved and the hold interface exists, but no System Backend classifier exists, so the hold cannot trigger in reality.
- The hold page is **not one of the 38** (it is R10b in the proposed, **unfrozen** baseline). No percentage was invented for it.

## 7. Remaining independent work assessed

| Item | Can it be done without a decision? | Status |
|---|---|---|
| Port the replacement fix onto the newest code | yes | **done** (v2) |
| D2 sequence verification | yes | **done** |
| D1 = (b) hold-only doctor page | yes | **done** (dashboard candidate) |
| Apply v2 / the hold page to the active repositories | needs your authorisation | not done |
| SB glucose classifier + event wiring (R10) | **no**: clinical rule (GL-1 / D7) + SB authorisation | blocked |
| App 429 handling (R30, 0.42 points) | yes, but needs an app run on the emulator to verify | not started (low priority) |
| Everything else in the 38 | no: D3 / D4 / D5, food data, staging, PL-01 | blocked; see `GMP_REMAINING_BLOCKERS.md` |

## 8. Related reports

- `GMP_REQUIREMENT_COMPLETION_MATRIX.xlsx`
- `GMP_REMAINING_BLOCKERS.md`
- `GMP_FINAL_TEST_RESULTS.md`
- `GMP_BACKUP_AND_INTEGRITY_REPORT.md`
- `GMP_D2_IMPLEMENTATION_AUDIT.md` §9
