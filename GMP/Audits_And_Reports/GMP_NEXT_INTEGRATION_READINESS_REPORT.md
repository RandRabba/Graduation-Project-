# GMP — Next Integration Readiness Report

**Date:** 27 December 2026 · **Type:** inspection and planning only · **Status:** waiting for Rand's review

No GitHub network operation, commit, stash, reset, clean, checkout, branch change, merge or deployment was
performed. No application, backend or candidate file was modified. Only this report was written.

---

## 1. Repository state (inspected read-only with `git --no-optional-locks`)

| Repository | Path | Branch | HEAD | Status entries | Staged / stash | Matches the campaign report? |
|---|---|---|---|---|---|---|
| GMP ML (authoritative) | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `integration/gmp-phase3-replacement-readiness` | `59020ae` | 293 | 0 / 0 | **yes**; the 34 integrated files re-hashed: 33 identical to the candidate, 1 (`dms_ml/meal_plan/__init__.py`) differs only by the 3-line module list added in the campaign (documented there, section 4) |
| GMP Backend (authoritative) | `Documents\patient_interface` | `integration/gmp-phase3-replacement` | `c5a1ca9` | 102 | 0 / 0 | **yes** |
| System Backend monorepo (backend, doctor dashboard, patient app, Firebase) | `Documents\DMS_System_Backend` | `main` (only branch) | `efd1e25` | 110 | 0 / 0 | **yes** (unchanged since the audit) |
| ML candidate | `Documents\GMP_ML_candidate` | `ml-improvements` | `59020ae` | 289 | 0 / 0 | **yes** |
| GMP Backend candidate | `Documents\GMP_Backend_candidate` | `gmp-stage1-contracts` | `c5a1ca9` | 96 | 0 / 0 | **yes** |
| Shared baseline candidate | `Documents\DMS_shared_baseline_candidate` | `candidate/gmp-shared-baseline` | `b1d2ee2` | 130 | 0 / 0 | **yes** |

- **Unchanged refs:** ML `main` `c032642`, `ml-improvements` `59020ae`; GMP Backend `main` `cb5c9b8`, `gmp-stage1-contracts` `c5a1ca9`.
- **Unexpected changes:** a scan of every working-tree file (excluding `.git`, `.venv`, caches and build output) found **0 files modified after the campaign report** (20:28:25) in the ML, GMP Backend, System Backend, ML candidate and GMP Backend candidate. Shared candidate: also **0 files**.
- **Uncommitted work:**
  - **ML:** the 34 integrated files, plus 5 campaign files, plus the repo's earlier uncommitted work.
  - **GMP Backend:** the 8 B1–B3 files, plus 9 campaign files, plus the earlier uncommitted work.
  - **System Backend:** its 110 earlier uncommitted entries, unchanged.
  - No work is committed.

## 2. System Backend integration review (no file integrated or modified)

### 2.1 The 71 GMP-related files (destination = the same path in `DMS_System_Backend`)

| Group | Files | Origin | Destination status |
|---|---|---|---|
| S2 GMP System Backend (patient-data API, patient info, service assertions, `gmp_events` client, config, tests) | 25 | 17 already present uncommitted in the active repo (identical); 8 hand-merged onto GitHub `main` | the active copies are older or identical; nothing in the active repo is newer |
| S3 Firebase rules / indexes / rules tests | 6 | 4 identical, 2 merged | as above |
| S4 Doctor dashboard (Phase 2 clinical review) | 16 | 9 new, 7 merged | new files absent in the active repo |
| S5 Patient app (GMP screens, patient info, replacement, B1 FCM fix, time-zone sync) | 24 | 12 identical, 8 merged, 4 new | as above |

### 2.2 The 59 DMS-related files (kept separate)

Glucose forecasting (25), meal analysis / nutrition (30), time zone (4).
- All 59 are **byte-identical to files already uncommitted in the active repo**.
- None was touched.

### 2.3 New finding: the groups are NOT independent

Some GMP files import DMS files (verified by reading the imports; Dart / JS name matches were false positives and were discarded):

| GMP file | Imports (DMS group) | Meaning |
|---|---|---|
| `backend/app/repositories/gmp_data_repository.py` | `app.repositories.meal_analysis_repository` | the GMP patient-data bundle reads confirmed meals from DMS meal analyses |
| `backend/app/api/v1/me.py` | `app.schemas.time_zone`, `app.services.patient_time_zone` | the patient's time zone (used by GMP plans) |
| `backend/app/repositories/account_repository.py` | `app.services.patient_time_zone` | same |
| `backend/app/api/v1/router.py` (shared) | registers `glucose_forecast` and `meal_analyses` routers next to `gmp_data` / `patient_info` | one router file for both |

**Consequence:**
- The GMP System Backend group (S2) cannot be integrated, or tested, without these DMS modules: at least `meal_analysis_repository` and its meal-analysis dependencies, `patient_time_zone` and `time_zone`.
- PL-02 is therefore not a free choice between "with" and "without" DMS. The options are:
  - integrate the DMS uncommitted work too, as **separate, earlier commits** on the same integration branch; or
  - keep it uncommitted but present in the working tree, accepting that the GMP commit then depends on uncommitted files; or
  - refactor the dependency, which would be a DMS code change and is not authorized.

### 2.4 The 17 hand-merged files

Re-reviewed in the campaign, and unchanged since (0 files modified):
- 15 keep every line of the active local change;
- `router.py`: the import is a superset (adds the upstream `dashboard`, `devices`, `reports` modules);
- `gmp_meal_plan_screen.dart`: the 5 differing lines are the intended meal-replacement extensions.

**17 / 17 preserve the active work.**

### 2.5 Other readiness points

| Point | Finding |
|---|---|
| Overwriting active work | none: the active repo has not changed since the 26 Dec snapshot; every candidate file is identical to, or a reviewed merge of, the active version |
| BFCT database | not in the candidate (licence decision); it must stay untracked and untouched in the active repo |
| Upstream catch-up | the active `main` lacks GitHub `b1d2ee2` (37 commits, 242 files); **this needs a fetch (not authorized)** |
| Missing dependencies | none beyond 2.3; `requirements.txt` additions are part of the merged files (reportlab / arabic-reshaper / python-bidi come from upstream) |
| Duplicated functionality | the GMP Backend repo still hosts legacy DMS routes (auth, alerts, caregivers, chat, reminders, glucose) duplicating System Backend functions (PL-06; unchanged) |
| Firestore | the GMP collection indexes are not in the monorepo `firestore.indexes.json` (PL-07); clients have no access to `gmp_*` collections |

## 3. Patient app and doctor dashboard review (no file modified)

### 3.1 Patient app (canonical candidate: `DMS_shared_baseline_candidate\patient_interface`)

| Item | Status |
|---|---|
| GMP APIs integrated in the app | plan request, assessment, active plan, history, status / hold, patient information, replacement meals / assess / options / confirm |
| Replacement workflow vs the verified backend | **matches**: verified on the Android emulator against the authoritative backend (campaign): assess, cross-category refusal, alternatives, confirm, exactly one meal changed, history |
| **Contract gap (new):** HTTP 429 from the new rate limiter | the app has no 429 branch in the GMP service (`gmp_meal_plan.dart`: 401 → session, ≥ 500 → server, otherwise "generic error"). A rate-limited patient sees a generic error, not "please wait". Small app change needed (ENG-13) |
| Older app (`Documents\patient_interface\lib`) AI chat tab | **a placeholder**: `ai_screen.dart` `_reply()` returns "This is a demo reply. Connect your AI backend…" after a fixed delay; no backend exists. Adopting the canonical app loses only this mock-up UI (PL-05 still decides) |
| Older app's legacy JWT client (`api.dart`) | obsolete with Firebase; no GMP use |
| Where the canonical app lives | inside the System Backend monorepo, so its integration is blocked by the same fetch (PL-01) |

### 3.2 Doctor dashboard (`doctor_dashboard`, System Backend monorepo)

| Item | Status |
|---|---|
| Clinical review page (targets, allergy / restriction review, measurements) | integrated in the candidate (Phase 2) |
| Glucose hold view | **not integrated.** The dashboard still declares `HOLD_REVIEW = { available: false, missing: 'GET /gmp/clinician/patients/{patient_uid}/hold' }`; that endpoint **now exists** in the authoritative GMP Backend (campaign), with exactly this path |
| Hold clear action | not in the UI (the backend `POST /gmp/meal-plans/holds/clear` exists) |
| Plan / replacement history view | not in the UI (`GET /gmp/clinician/patients/{patient_uid}/plans/history` exists) |
| Patient identity | the dashboard uses the System Backend's per-doctor patient number, and the patient-info response already carries `patient_uid` (`clinical-review.js` line 71), so the GMP endpoints can be called by uid without a contract change |
| Still needed for the dashboard to call GMP | a GMP Backend base URL in the dashboard configuration; the dashboard's origin in the GMP Backend CORS settings (`DMS_CORS_ORIGINS`); a doctor Firebase ID token (the dashboard already uses Firebase sign-in) |
| Allergy reject / section history APIs | missing (System Backend; blocked by PL-01) |

## 4. Outstanding blockers

### 4.1 Engineering tasks remaining

| ID | Task | Blocked by |
|---|---|---|
| ENG-S | System Backend integration S0–S5 (with the S1 / S2 coupling of 2.3) | PL-01, PL-02 |
| ENG-02b | Dashboard hold view + clear action + plan / replacement history (UI) | PL-01 (the dashboard lives in the monorepo) |
| ENG-03 / 04 | Allergy-reject and section-history APIs + UI | PL-01 |
| ENG-13 (new) | App: handle HTTP 429 ("please wait and try again") in the GMP service and screens | PL-01 (the app lives in the monorepo) |
| ENG-05 | Optional main meals in the System Backend | GOV-5, PL-01 |
| ENG-06 | Glucose ingestion | GL-1, PL-12 |
| ENG-10 / 11 | Activation: pin approved inputs, register the reviewer, fill food reviews from approved evidence | clinical decisions, GOV-1 |
| ENG-14 | Container build check, shared rate limiter, monitoring and alerting wiring | PL-10 (hosting) |
| ENG-15 | GMP index deployment and a staging end-to-end run | PL-07, PL-10, EXT staging |

### 4.2 Doctor decisions required

D1–D7, FOOD-1 / FOOD-2, AL-0 … AL-3 and AL-5, TPL-1, POL-1, CAT-1, GL-1 … GL-4 and GL-6, TGT-1. Packages are prepared for all 8 groups (`GMP_DECISION_REGISTER.md`).

### 4.3 Project-lead decisions required

GOV-1, GOV-2, GOV-3, GOV-5, PL-01 … PL-14. **PL-02 is now constrained by 2.3.**

### 4.4 External dependencies

- Product-label data (15 processed foods).
- A staging Firebase project and credentials.
- A hosting platform.
- A physical Android device.
- The doctor's review time.

### 4.5 Deployment and security requirements

- Secret distribution: the service secret on both backends; Firebase credentials.
- The CORS origins of the dashboard and the web app.
- A gateway-level rate limit for multiple instances.
- Firestore index deployment, backups / point-in-time recovery.
- Log retention and access (GOV-3).
- A dependency audit and a security review on deployed infrastructure (PRD-06).

## 5. Completion assessment (unchanged: no new implementation evidence since the campaign)

This inspection added findings (the S1 / S2 coupling, the app's 429 gap), not completed work. So the scores stay:

| Measure | Value | Basis |
|---|---|---|
| Engineering completion | **≈ 83.7%** | weighted component model of the campaign report §17.1 (unchanged inputs) |
| Clinical / governance completion | **≈ 2.1%** | 0.17 of 8 decision groups decided (only G6); packages are not counted |
| Production readiness | **13.5%** | 0.5 × (0 of 6 hard gates) + 0.5 × (4 of 15 checklist items = 26.7%) |

**Overall** = 0.50 × 83.7 + 0.30 × 2.1 + 0.20 × 13.5 = 41.8 + 0.6 + 2.7 = **≈ 45%** (unchanged).

The new ENG-13 item does not lower the engineering score: it sits inside the "Patient app" component, which was already scored 97% rather than 100%.

## 6. Exact next recommended actions

| # | Action | Who |
|---|---|---|
| 1 | **Decide PL-01** (fetch GitHub `main` into the System Backend clone and create an integration branch / worktree on `b1d2ee2`) and **PL-02 under the 2.3 constraint** (recommended: S1 DMS work as separate, earlier commits on the same integration branch, clearly labelled DMS) | project lead |
| 2 | **Then:** S0 catch-up on a separate worktree, S1 (DMS, separate), S2 GMP backend, S3 Firebase, S4 dashboard, S5 app, with backups and the test plan of the integration plan §9 | engineering, after authorization |
| 3 | **Within S4 / S5:** dashboard hold view / clear / history using the existing GMP endpoints, and the app's 429 handling (ENG-02b, ENG-13) | engineering |
| 4 | **In parallel:** GOV-1 / GOV-2, then the first clinical session (D1–D7, policy, allergen methods) | doctor + project lead |
| 5 | **Decide PL-04** (when the ML and GMP Backend integration branches may be committed) and **PL-09** (remotes); the uncommitted work has backups as its only off-machine copy | project lead |

## 7. Every action that requires explicit authorization

| Action | Decision |
|---|---|
| `git fetch` from GitHub into `DMS_System_Backend` | PL-01 |
| Creating a branch / worktree in `DMS_System_Backend` | PL-01 |
| Committing anything (ML, GMP Backend, System Backend), including the DMS S1 commits | PL-04, PL-02 |
| Pushing, opening a pull request, or creating / changing a remote | PL-09 + separate approval |
| Merging into `main` / `ml-improvements` / `gmp-stage1-contracts` | separate approval |
| Replacing the canonical patient app or removing the older app's AI chat tab | PL-05 |
| Retiring the legacy DMS routes in the GMP Backend repo | PL-06 |
| Adding GMP indexes to a Firebase project / deploying anything | PL-07, PL-10 |
| Changing rate-limit values for production | PL-14 |
| Registering a reviewer, pinning approved inputs, recording any clinical decision | GOV-1 + the doctor's decisions |
