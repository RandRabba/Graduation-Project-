# GMP Phase 2 — Doctor Clinical Review & Approval Workflow (PARTIAL — interrupted)

**Date:** 27 December 2026
**Status:** **PARTIAL.** Work was stopped by the user during the final screenshot capture. This report records exactly what was completed, what was verified, and what remains. No further code changes were made after the interruption.

**Scope:** shared baseline candidate only (`Documents\DMS_shared_baseline_candidate`), doctor dashboard (`doctor_dashboard/`). Single-doctor system: no doctor assignment, selection or multi-doctor workflow was added.

---

## 1. Initial repository status

| Item | Value |
|---|---|
| Branch / HEAD | `candidate/gmp-shared-baseline` @ `b1d2ee2` (local only, 0 commits) |
| Status before Phase 2 | 111 entries (19 modified, 92 untracked), including the B1 fix |
| Backup before Phase 2 | `Documents\DMS_backups\2026-12-26_candidate_pre_phase2_doctor_review` (762 files + git bundle, verified, archive SHA-256 `bdec3d9d…fdbb41f`) |
| **Backup of the partial work (after interruption)** | `Documents\DMS_backups\2026-12-27_candidate_phase2_partial_doctor_review` (771 files + git bundle, verified, archive SHA-256 `9c8ffcfc…a94139b`) |
| Status now | 126 entries = the same 111 entries (unchanged) + the 15 Phase 2 entries below |

## 2. Files changed (all inside `doctor_dashboard/`)

**Modified (6):**

| File | Change |
|---|---|
| `js/data/http.js` | A failed request now carries the backend's own `detail` text (`e.detail`, a new `errorDetail()` helper), so the doctor sees the real reason for a refusal. Backward compatible. |
| `js/ui/layout.js` | New sidebar entry **Clinical review** (`review.html`), plus page routing |
| `js/i18n/en.js`, `js/i18n/ar.js` | 220 `cr.*` / `nav.review` strings each (Arabic labels need native review, like the other Arabic UI text) |
| `assets/css/style.css` | `.cr-*` styles using the existing theme variables (responsive, RTL-safe logical properties) |
| `package.json` | The 3 new unit test files added to `npm test` |

**New (9):**

| File | Purpose |
|---|---|
| `review.html` | Page shell (same pattern as the other pages) |
| `js/data/clinical-review.js` | All API calls and pure helpers (summary, history, form parsing) |
| `js/ui/clinical-review-ui.js` | Pure HTML renderers (overview, patient tabs, target form, hold notice, history) |
| `js/pages/review.js` | Page wiring: confirmations, actions, result and error messages, refresh |
| `tests/clinical-review.test.js` | 17 unit tests (API mode, fake backend) |
| `tests/clinical-review-ar.test.js` | 4 Arabic / RTL tests |
| `tests/clinical-review-mock.test.js` | 1 demo-mode test |
| `tests/clinical-review-integration.test.js` | Opt-in integration test against the real backend app (11 cases) |
| `tests/support/review_test_server.py` | Test server: the **real** System Backend app with its own in-memory test doubles and test tokens (no Firebase) |

**No backend, GMP Backend, ML or Flutter file was changed.** The 9 new files use LF line endings; the rest of the dashboard uses CRLF (see remaining task R3).

## 3. Existing APIs reused (no new API, no direct database access)

| Action | Endpoint (System Backend, `backend/app/api/v1/patient_info.py`) |
|---|---|
| Read a patient's information and what GMP would receive | `GET /patients/{id}/patient-info` |
| Read target sets and the set GMP uses | `GET /patients/{id}/nutrition-targets` |
| Confirm the patient's allergies / restrictions (content unchanged, version-checked) | `POST /patients/{id}/patient-info/allergies/review`, `…/dietary-restrictions/review` `{supplied_at}` |
| Create / edit a draft target set | `POST /patients/{id}/nutrition-targets`, `PUT …/{target_id}` |
| Submit / approve / reject (reason required) | `POST …/{target_id}/submit`, `…/approve`, `…/reject {reason}` |
| Patient list (names) | existing dashboard data (`GET /dashboard`) |

The backend authenticates the doctor (Firebase token), resolves the doctor's own patient number (another number → 404), and validates every change. Its answer is shown as the result.

## 4. Screens implemented

1. **Clinical review overview** (`review.html`, sidebar "Clinical review"):
   - four counters: patients needing review, targets awaiting approval, allergy/restriction reviews, and GMP holds ("Not available");
   - a table of patients requiring review, with the reasons;
   - pending target approvals and pending allergy/restriction reviews;
   - a holds panel explaining why holds can't be shown;
   - recent approvals, rejections and reviews;
   - a per-patient failure message when one patient can't be loaded.
2. **Patient review** (`review.html?id=N`), with "What GMP would receive now" (the backend's `gmp_view`: status and source per field) and four tabs:
   - **Allergies & restrictions**: content, who entered it and when, review status, a "Confirm as reviewed" button (only for unreviewed patient information), and a clear note that rejecting is not supported. Also sex, height, weight and diabetes type with their sources; a patient/consultation diabetes-type conflict is highlighted; and a note that measurements have no approval step.
   - **Nutrition targets**: every target set with its status pill, ranges table (missing shown as "—"), effective dates, notes and provenance. Draft → Edit / Submit (author only); pending → Approve / Reject (reason textarea, required). A "New target set" form starts with every cell empty and nothing suggested.
   - **GMP hold**: an "unavailable" notice naming the missing GMP endpoint. No clear button.
   - **History**: only the steps the backend recorded (entered, reviewed, created, submitted, approved, rejected with reason, superseded), newest first.
3. **States**: loading, empty (no linked patients, no targets), network, server, unavailable, forbidden (with the backend reason), not linked / not found, validation errors (client number check plus the backend's 422 text), success messages that name the backend's returned status, and demo mode ("needs the backend").

## 5. Approval workflows completed

| Workflow | Status | Evidence |
|---|---|---|
| Review a patient's GMP-relevant information | **Done** | unit + integration |
| Confirm patient-reported allergies | **Done** (backend refuses a version changed meanwhile, 409; shown as refused) | integration: confirmed → GMP receives `provided / clinician_reviewed`; changed version → refused, stays unreviewed |
| Confirm patient-reported dietary restrictions | **Done** (same endpoint pattern) | unit |
| Create / edit draft / submit nutrition targets | **Done** | integration: invalid body → 422 with the backend's reason; draft → pending |
| Approve nutrition targets | **Done** | integration: approved by the single doctor when configured; refused with 403 and the backend's reason under the default settings |
| Reject nutrition targets with a required reason | **Done** | integration: no reason → nothing sent; reason recorded; the earlier approved set stays current |
| Approval history | **Done** for target sets and the current section records | unit + integration |
| Overview of patients needing review | **Done** | unit |

## 6. Workflows blocked by missing backend support (not worked around)

| Needed | Missing capability | Effect in the UI |
|---|---|---|
| **Reject** a patient's allergies / dietary restrictions | No reject endpoint in the System Backend (only `…/review` = confirm unchanged) | Not offered. The record stays unreviewed and GMP keeps refusing; it is never treated as "no allergy". |
| Earlier versions of allergy / restriction records | The backend stores them (`gmpPatientInfoHistory`, `PatientInfoRepository.history()`) but **no API reads them** | History shows the current record's steps only, and says so |
| **GMP generation hold** review and clearance | The GMP Backend has `POST /gmp/meal-plans/holds/clear` but **no doctor endpoint to read a hold** (status, reason, glucose episode, history). The GMP Backend is in an active repository, which this phase may not modify. | Hold status shown as unavailable; **no clear button** (clearing a hold the doctor cannot see is unsafe). Holds also cannot occur today, because glucose events are not wired. |
| Height / weight approval | No approval workflow exists; the clinical requirement is undecided | Shown with source only, labelled as having no approval step |

## 7. Security implementation

- Every action goes through the existing backend endpoints with the doctor's Firebase token. The backend does authorization and validation; the dashboard adds none of its own beyond input shape checks.
- **Patient scope:** the doctor's own patient number is used, and another number answers 404, shown as "not found / not linked". A patient token is refused (integration).
- **No automatic decisions:** every confirm, submit, approve and reject needs an explicit click plus a confirmation dialog. A rejection needs a typed reason.
- **No fabricated data:** empty cells stay empty, no default date, and history uses only stored timestamps. Demo mode shows no clinical review data.
- **Failures shown as failures:** the backend's `detail` is displayed (for example the 403 approver message and the 422 validation text). Success messages appear only after a successful response and name the returned status.
- **No logging of patient data:** the new code has no console logging.
- **Single doctor:** the history labels steps "you", "the patient" or "a clinician account". There are no doctor management features.

## 8. Frontend test results

- `npm test` (all dashboard tests): **392 / 392 passed** (371 existing + 21 new). Last run after the interruption, on the preserved state.
- New tests cover:
  - API endpoint usage, patient number and token;
  - the summary of what needs attention;
  - confirming allergies with the exact version;
  - approve, and reject with a required reason;
  - refusals carrying the backend reason (403, 422, 409);
  - not found and network errors;
  - per-patient overview failure, and the empty state;
  - the target form (no defaults, numbers checked);
  - history (only recorded steps, rejection reason, "you");
  - the allergy screen (confirm only, never reject);
  - the target screen (actions per status, "Used by GMP" only for approved sets, reject form hidden until requested);
  - the hold tab (unavailable, no clear action);
  - Arabic (RTL, all 220 strings translated, no raw keys, ranges isolated left-to-right);
  - demo mode (nothing sent).

## 9. Integration test results

- `tests/clinical-review-integration.test.js` against the **real System Backend app** (test doubles, test tokens, no Firebase): **11 / 11 passed**.
  - **Safe defaults (6 cases):** unreviewed allergies → GMP `unknown`; confirm → `provided / clinician_reviewed`; changed version refused; invalid targets 422; approve and reject refused 403 without an approver; patient isolation (404 and a patient token refused).
  - **Configured for the single doctor (3 cases):** approve, reject with reason, second approval refused 409.
- **Caveat:** this last full run happened **before** the three UI fixes described in section 11. Those fixes touched only the renderers and the page script, not `js/data/clinical-review.js`, which is what the integration test exercises. A rerun is still listed as remaining task R2.
- **Bug found by the integration test and fixed:** the history order was unstable when steps happened within the same second. It now sorts by milliseconds, with lifecycle order as the tie-breaker.

## 10. Regression test results

| Suite | Result |
|---|---|
| Existing dashboard tests (371) | pass (within the 392) |
| Candidate backend, Flutter, GMP Backend suites | **not re-run in this phase** (no file there was changed); listed as remaining task R5 |
| Active repositories (ML, GMP Backend, DMS System Backend) | **identical** to their earlier fingerprints |

## 11. Screenshots

- A first full capture (18 screenshots, headless Chrome, synthetic data on the test backend) showed every screen working with **no JavaScript errors**. It revealed three UI bugs, all fixed and covered by new test assertions:
  1. The reject form was visible before Reject was clicked (a CSS `display:grid` overrode `hidden`).
  2. A **pending** current target set was labelled "Used by GMP". GMP refuses pending targets, so the label now appears only for approved sets.
  3. After confirming allergies, the message showed the raw status code instead of the label.
- Those screenshots were deleted to recapture after the fixes. **The recapture was interrupted, so no screenshots are saved now.** Recapture is remaining task R1. The scratch scripts (`scratchpad\phase2\shots.mjs`, `seed.sh`) are ready.

## 12. B1 fix

Intact: `patient_interface/android/app/src/main/AndroidManifest.xml` SHA-256 `fdaf3ecf…0d2920`, identical to the post-B1 state, still containing `firebase_messaging_auto_init_enabled=false`.

## 13–14. Active repositories, commits

- ML repository, GMP Backend and DMS System Backend: **unchanged**.
- **No** commits, pushes, merges, synchronisation or deployment. No production Firebase contact. No production data. No backups overwritten (two new backup folders were created).
- All background processes started for this phase have stopped: the test backend, the static server and headless Chrome.
- **The PC was not shut down:** the phase is incomplete and the latest instruction was to inspect, preserve and report.

## 15. Completion

| | Estimate | Reason |
|---|---|---|
| **Code completion** | about **88–90 %** (was 85–90 %) | The doctor workflow for targets and allergy/restriction confirmation now exists end to end in the dashboard |
| **Overall GMP product readiness** | held at about **60 %** | No clinical approval, approved policy, templates or food data, glucose integration, or real-patient generation has changed. The new workflow has not run with a real doctor sign-in. Counted on its own, the clinician-workflow line would move from 10 % to about 50 % (≈ +4 points), but it can't produce an approved plan until decisions D1–D5 and the earlier clinical items exist. |

## Remaining tasks

**To finish Phase 2 (engineering, small):**

| # | Task |
|---|---|
| R1 | Recapture screenshots: EN overview and patient tabs, after approve / reject / confirm, 422 refusal, hold, history, not linked, Arabic overview and targets, 820 px and 390 px widths, demo mode |
| R2 | Rerun the integration test (11 cases) on the preserved state |
| R3 | Decide whether to convert the 9 new files from LF to CRLF to match the dashboard |
| R4 | Document the Clinical review page and endpoints in `doctor_dashboard/README.md` and in the endpoint list at the top of `js/data/http.js` |
| R5 | Regression run of the candidate backend and Flutter suites (unchanged code; confirmation only) |
| R6 | Final Phase 2 report update and memory update |

**Decisions needed (not code; required before real approvals work):**

| # | Decision |
|---|---|
| D1 | **Single-doctor approval settings.** By default nobody may approve (`GMP_NUTRITION_TARGET_APPROVER_UIDS=[]`), and the author may not approve their own set (`GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL=false`). In a one-doctor system the doctor both enters and approves, so the two settings must be changed: approver = the doctor's uid, and self-approval allowed. That is a governance decision (it removes the second reviewer). |
| D2 | Whether allergies and restrictions need a **rejection** step, and what it means (it must never mean "no allergy"). If yes, it needs a System Backend endpoint. |
| D3 | A read endpoint for the **earlier versions** of allergy and restriction records (the data already exists) |
| D4 | A doctor **hold read endpoint** in the GMP Backend (needs permission to change the GMP Backend repository); then wire safe clearance |
| D5 | Whether height and weight need **approval** |

Still open from the earlier audit: approved policy, templates and catalogue; the glucose classifier and event wiring; deployment configuration; a real end-to-end run with a non-production Firebase project.
