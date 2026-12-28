# GMP Phase 2 — Doctor Clinical Review & Approval Workflow: Final Report

**Date:** 27 December 2026 · **Scope:** shared baseline candidate only (`Documents\DMS_shared_baseline_candidate`, `doctor_dashboard/`) · **Single-doctor system.**
This report completes `GMP_PHASE_2_DOCTOR_APPROVAL_WORKFLOW_REPORT.md` (the partial report, which describes the implementation in full). It covers the continuation work and the final verification.

## 1. Summary

The doctor dashboard now has a working **Clinical review** section, built only on existing backend APIs:
- a review overview;
- per-patient review of allergies and dietary restrictions (confirm);
- the full nutrition-target workflow (draft → submit → approve or reject with a reason);
- a review history;
- the GMP hold status shown as unavailable (backend gap).

All tests pass, and the screenshots confirm the corrected screens. Three capabilities stay **blocked by missing backend APIs** (section 7), and target approval waits on **one governance decision** (section 8). The approver settings were not changed.

## 2. Starting state of this continuation (verified)

| Check | Result |
|---|---|
| Candidate | `candidate/gmp-shared-baseline` @ `b1d2ee2`, 126 status entries (as left by the partial phase) |
| Partial backup `2026-12-27_candidate_phase2_partial_doctor_review` | zip SHA-256 = recorded value (`9c8ffcfc…`), git bundle OK |
| B1 fix | manifest SHA-256 `fdaf3ecf…0d2920`, unchanged |
| Active repositories | ML, GMP Backend and DMS System Backend identical to their earlier fingerprints |

Nothing was restored from backup and nothing completed was redone.

## 3. Files changed during this continuation

| File | Change |
|---|---|
| `doctor_dashboard/README.md` | New **Clinical review (GMP)** section (page, sidebar, tabs, actions, endpoints, the approver-setting decision, unsupported actions, tests and the integration command) and a new row in the Pages table. CRLF kept. |
| `doctor_dashboard/js/data/clinical-review.js`, `js/ui/clinical-review-ui.js`, `js/pages/review.js`, `tests/clinical-review.test.js`, `tests/clinical-review-ar.test.js`, `tests/clinical-review-mock.test.js`, `tests/clinical-review-integration.test.js`, `tests/support/review_test_server.py` | **Line endings only**, LF → CRLF (section 6). Content otherwise byte-identical (checked). |

No other file was changed.
- The 7 desktop plugin registrant files that `flutter test` rewrote were restored from a pre-run snapshot, and their hashes match.
- Total Phase 2 footprint in the candidate: **16 files, all in `doctor_dashboard/`** (7 modified + 9 new). The status count is 126 → 127 because of the README.

## 4. Screenshot evidence

There are 18 screenshots of the corrected screens in `Documents\GMP_audits\phase2_screenshots\`, plus `capture_log.txt` with the visible text of each.
- **How they were made:** headless Chrome against the review **test** backend: the real System Backend app with its in-memory test doubles and test tokens, synthetic data only, and the **default** approver settings.
- **Browser errors:** none (`LOGS []`).

| File | Shows |
|---|---|
| `cr01_overview_en.png` | Overview: counters, patients requiring review with reasons, pending lists, holds "not available", recent decisions |
| `cr02_patient_sections_en.png` | Allergies & restrictions: content, provenance, "Confirm as reviewed", the no-rejection note |
| `cr03_targets_en.png` | A pending target set: ranges, Approve / Reject; reject form hidden; **no** "Used by GMP" on a pending set |
| `cr04_reject_form_en.png` / `cr05_reject_reason_required_en.png` | Rejection form; an empty reason is refused before anything is sent |
| `cr06_approve_refused_403_default_settings_en.png` | Approve under the default settings: **"Not allowed by the backend"** with the backend's exact 403 reason |
| `cr07_after_confirm_allergies_en.png` | Allergy confirmation accepted: "Backend status: Reviewed by clinician" |
| `cr08_form_validation_en.png` / `cr09_backend_refusal_422_en.png` | New target form (empty cells); client check; backend 422 reason shown, form kept |
| `cr10_hold_en.png` | GMP hold tab: unavailable, the missing endpoint named, no clear action |
| `cr11_history_en.png` | History of recorded steps |
| `cr12_not_linked_en.png` | A patient number that is not the doctor's patient: not found / not linked |
| `cr13_overview_ar.png`, `cr14_targets_ar.png`, `cr15_sections_ar.png` | Arabic, right-to-left, ranges kept left-to-right |
| `cr16_overview_820.png`, `cr17_targets_390.png` | 820 px and 390 px layouts (tables become labelled cards) |
| `cr18_demo_mode.png` | Demo data: "Clinical review needs the backend" (nothing made up) |

## 5. Test results (all run in this continuation, on the final files)

| Suite | Result |
|---|---|
| Doctor dashboard, complete (`npm test`) | **392 passed, 0 failed, 0 skipped** (371 existing + 21 clinical review) |
| Clinical review integration test (real System Backend app, test doubles, test tokens, no Firebase) | **11 passed, 0 failed.** Safe defaults (6): unreviewed allergies → GMP `unknown`; confirm → `provided / clinician_reviewed`; changed version refused (409); invalid targets 422 with the backend's reason; approve and reject refused 403 without an approver; patient isolation (404, patient token refused). Test-only process configured for one approver (3): approve, reject with reason, a second approval refused 409. |
| Candidate backend, full suite (original Bahrain file read-only from the active DMS, ML contract paths set; no Firestore emulator) | **1,360 passed, 8 skipped, 0 failed.** 1,368 in total, as in the validated baseline; the 8 skips are the emulator-only Firestore tests. |
| Flutter, complete (`flutter test`, isolated Flutter 3.44.1) | **571 passed, 3 skipped (opt-in end-to-end), 0 failed** (same as after B1) |
| Android builds | **Not rebuilt; not necessary.** The patient app is **identical** to the post-B1 state (fingerprint: 0 differences in `patient_interface/`; all 213 tracked files match), and that state's debug and release builds succeeded. A rebuild would only rewrite the plugin files again. |

## 6. Line-ending findings

- The candidate has `core.autocrlf=true` and no `.gitattributes`. Every tracked working copy in `doctor_dashboard/js/*` (35 files) and `doctor_dashboard/tests` (31 files) is **CRLF**.
- The new Phase 2 files had been written as LF. Git would normalise them anyway, so this was harmless, but inconsistent. The **8 LF files were converted to CRLF**, content verified unchanged; `review.html` was already CRLF.
- All modified files (`http.js`, `layout.js`, `en.js`, `ar.js`, `style.css`, `README.md`) kept CRLF. `package.json` is a single line, so line endings don't apply.

## 7. Remaining backend blockers (exact API requirements; nothing was invented)

| # | Capability | What exists | What is missing (proposed contract, for a separate authorized change) |
|---|---|---|---|
| B-1 | **Reject a patient's allergies / dietary restrictions** | Only `POST /patients/{id}/patient-info/{allergies\|dietary-restrictions}/review` `{supplied_at}` (confirm unchanged) | System Backend: `POST /patients/{id}/patient-info/{section}/reject` `{supplied_at, reason (1–500)}`. Linked doctor only; version-checked like review (409 if changed). Sets a new review status such as `clinician_rejected` with `rejected_by_uid / rejected_at / reject_reason`; keeps the patient's data unchanged; appends to history. **It must map to GMP `unknown`, never to "no allergy".** It also needs a clinical decision on what "rejected" means. |
| B-2 | **Earlier versions of allergy / restriction records** | Stored by `put_section` in `patients/{uid}/gmpPatientInfoHistory`; `PatientInfoRepository.history()` exists but **no route** | System Backend: `GET /patients/{id}/patient-info/history?section=allergies\|dietary_restrictions\|sex`. Linked doctor only; returns the stored versions newest first (data, `supplied_by_role`, `supplied_at`, `review_status`, `reviewed_at`), with nothing derived. |
| B-3 | **Read (and then safely clear) a GMP generation hold** | GMP Backend `POST /gmp/meal-plans/holds/clear` `{patient_uid, decision_reference}` (linked doctor checked through the System Backend); the patient-only `GET /gmp/meal-plans/status` | GMP Backend: `GET /gmp/clinician/patients/{patient_uid}/hold`. Linked doctor (same check as `assessment-preview`); returns `{active_hold, holds[] (opened_at, reason, episode, cleared_at, cleared_by, decision_reference), open_episode}`. Read-only. The dashboard would then show the hold and offer clearance with explicit confirmation and a required decision reference. **The GMP Backend is an active repository: this needs separate authorization.** Holds also can't occur yet, because glucose events are not wired (see the real-patient audit). |
| B-4 | Height / weight approval | Provenance only | A clinical decision first (is approval required?); then an API if yes |

## 8. Single-doctor governance decision required (settings NOT changed)

| Setting (System Backend `.env` / environment) | Default (kept) | Effect today |
|---|---|---|
| `GMP_NUTRITION_TARGET_APPROVER_UIDS` | `[]` (nobody may approve) | Every approval or rejection answers **403 "not an approver"**: screenshot cr06 and integration test |
| `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL` | `false` (an author may not approve their own set) | Even when listed as an approver, the doctor could not approve a set they entered |

**Decision needed:** GMP has exactly one doctor, who both enters and approves targets. For approval to work at all, the team must decide whether to:
1. list that doctor's Firebase uid in `GMP_NUTRITION_TARGET_APPROVER_UIDS`, **and**
2. set `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL=true`. This explicitly gives up the second-reviewer ("four-eyes") check.

The alternative is to keep the defaults, in which case no nutrition targets can be approved and GMP keeps refusing plans. **Neither setting was changed.** The dashboard needs no change either way.

## 9. Backup verification (final)

| Backup | zip SHA-256 vs recorded | git bundle |
|---|---|---|
| `2026-12-26_candidate_pre_phase2_doctor_review` | match (`bdec3d9d…`) | okay |
| `2026-12-27_candidate_phase2_partial_doctor_review` | match (`9c8ffcfc…`) | okay |

No backup was overwritten or deleted.

## 10. Final integrity

| Check | Result |
|---|---|
| ML repository, GMP Backend (`Documents\patient_interface`), DMS System Backend | **identical** to their earlier fingerprints |
| Candidate | `b1d2ee2`, branch `candidate/gmp-shared-baseline`, 127 status entries; differs from the post-B1 state only in the 16 `doctor_dashboard/` files |
| B1 fix | manifest SHA-256 `fdaf3ecf…0d2920`, unchanged |
| Commits, pushes, merges, sync, deploy, production Firebase, Bahrain database | **none** |
| Processes started by this task | all stopped (test backend, static server, headless Chrome, Flutter test run); none left running |

## 11. Completion

| | Status |
|---|---|
| **Phase 2 completion** | **Complete for everything the existing backend supports:** overview, allergy/restriction confirmation, the full nutrition-target workflow, history, EN/AR/RTL, responsive layouts, tests, screenshots, README. **Not complete by design:** allergy/restriction rejection, record history and GMP hold review (blockers B-1…B-3), and approval in practice (governance decision, section 8). |
| **Code completion (GMP overall)** | about **88–90 %** |
| **Overall GMP product readiness** | about **60 %, unchanged.** No clinical approval exists (policy, templates, food catalogue, approver setting); glucose integration and real-patient generation are unchanged; the new workflow has not been used with a real doctor sign-in. |

**Next decisions (outside Phase 2):** the governance decision in section 8; authorization for blockers B-1…B-3; and the open items from the real-patient audit (approved policy, templates and catalogue; glucose classifier and wiring; deployment; a real end-to-end run with a non-production Firebase project).
