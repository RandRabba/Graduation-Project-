# Shared baseline candidate — GitHub `main` + local DMS work (for review)

Date: 2026-12-26 · Nothing committed, pushed or deployed · Active repositories untouched.

## 1. Result

**Candidate working copy:** `Documents\DMS_shared_baseline_candidate`
- a fresh clone of `https://github.com/RandRabba/Graduation-Project-`;
- local-only branch `candidate/gmp-shared-baseline`, **0 commits**, sitting exactly on GitHub `main` `b1d2ee2` (2026-12-26);
- working tree: **18 modified + 92 new files**.

**What it contains**
- all of GitHub `main`: reports, dashboard, devices, weights, doctor profile, inbox and push, patient unlink, help and support, deleted-alert rules, and the removal of doctor instructions and the AI tab;
- **all local DMS work**: GMP integration, Phase 10B patient info, meal analysis and nutrition sources, glucose-forecast client, patient time zone, the Flutter GMP and patient-information screens.

**Verdict: a tested candidate, with two open items that need your permission** (section 7). The Python PDF libraries and the Flutter packages that GitHub `main` added are not installed here, so GitHub's PDF report tests and the Flutter suite could not run.

## 2. Protection

| Item | Result |
|---|---|
| Fresh backup **before** integration | `DMS_backups\2026-12-26_pre_shared_baseline\` (local DMS, 658 files): tool `verified: true`; extraction 0 mismatches, `git status` reproduced, `fsck` OK |
| Active DMS / GMP Backend / ML repositories | status lists and content fingerprints **identical** before and after; branches and HEADs unchanged (`main`/`efd1e25`, `gmp-stage1-contracts`/`c5a1ca9`, `ml-improvements`/`59020ae`) |
| Earlier backups | 143 files untouched |
| Candidate | no commit and no push (it has a push URL to GitHub; nothing was pushed) |

## 3. How the local work was brought in

| Group | Files | Method | Verification |
|---|---|---|---|
| A — new local files | 92 | copied | byte-identical to the local working copy (92/92); none existed in `main` |
| B — modified locally, unchanged on GitHub | 3 (`account_repository.py`, `firestore.indexes.json`, debug `AndroidManifest.xml`) | copied | the clone's version equals the shared base (`efd1e25`) before copying; result identical to local |
| C — changed on both sides | 15 | three-way merge (base `efd1e25`, local, GitHub `main`), **each file reviewed** | see section 4 |

**Afterwards, every candidate file that differs from the local working copy is accounted for:**
- 220 GitHub-only changes;
- 15 reviewed merges;
- 7 files GitHub deleted (`test_instructions.py`, `ai_screen.dart`, `doctor_instructions_screen.dart`, `firestore_instructions.dart` and its test, the caregiver `instructions_screen.dart`, the dashboard `patient-card.js`);
- **0 unexplained.**

## 4. Conflict resolutions and clean-merge review

| File | Conflict | What each side did | Resolution |
|---|---|---|---|
| `backend/app/api/v1/router.py` | 2 | local: `meal_analyses`, `glucose_forecast`, `gmp_data`, `patient_info`; GitHub: `reports`, `dashboard`, `devices` | all 7 routers, one sorted import. **71 routes across 14 routers, no duplicate method + path** (checked per router) |
| `backend/app/core/config.py` | 1 | local: meal-analysis, glucose-forecast, GMP settings; GitHub: reports and push-notification settings (inserted at the same spot) | both blocks; no setting name added on both sides |
| `backend/app/api/v1/me.py` | 1 | local: time-zone imports; GitHub: `DoctorProfileIn` import | GitHub's extended `doctor` import + both local imports (both sides' route code merged cleanly) |
| `backend/requirements.txt` | 1 | local: a chat-service client, `Pillow`, `PyJWT`; GitHub: `reportlab`, `arabic-reshaper`, `python-bidi` | all six |
| `backend/.env.example` | 1 | local: meal / forecast example settings; GitHub: reports example settings | both sections |
| `firebase/README.md` | 1 | local: **new** `glucoseForecasts` row above the `caregiverNotifications` row (unchanged); GitHub: **extended** the `caregiverNotifications` row (deletion rule) | local's new row + **GitHub's updated row**. Keeping only one side would have lost GitHub's text |
| `patient_interface/lib/l10n.dart` | 2 | local: 162 GMP / patient-info keys; GitHub: 147 help-and-support keys (English and Arabic tables) | both, in each table. **0 keys added on both sides**; none of the 36 keys GitHub removed is used by local code |
| `patient_interface/lib/profile_screen.dart` | 1 | local: `gmp_patient_info_screen` import; GitHub: `health_reports_screen`, `help_screen` | all three. The "Information for meal plans" tile sits correctly in GitHub's new Health group; GitHub's removal of the instructions tile is kept |
| **`patient_interface/lib/auth_screen.dart`** | 0 (clean) — **but wrong** | local: debug-only GMP demo button on the sign-in screen; GitHub: about 510 lines rewritten (new screens) | git placed the button inside GitHub's new **`ChangePasswordScreen`**. **Corrected by hand:** moved into `LoginScreen`, after the "Create account" link. The result is exactly GitHub's file + local's 9 lines |
| `firebase/firestore.rules` | 0 | local: backend-only `timeZone` profile fields (`users/{uid}`); GitHub: `weights` collection, deleting caregiver notifications | independent sections; merged file = GitHub + exactly the local delta (19 lines) |
| `backend/tests/fake_firestore.py`, `patient_interface/lib/auth.dart`, `patient_interface/lib/next_plan.dart`, `backend/app/api/v1/patients.py`, `backend/README.md` | 0 | — | each merged file = GitHub + exactly the local delta (verified line by line) |

All files keep CRLF line endings, as checked out. 0 conflict markers remain.

## 5. Tests

| Run (candidate unless stated) | Result |
|---|---|
| Backend app import + routes (existing DMS `.venv`, scratch PDF shim) | imports from the candidate; **66 API paths**: GMP bundle, patient info (12), nutrition targets (6), reports (5), dashboard, devices (2), weights, doctor (5), time zone, meal analyses (2), glucose forecast |
| DMS backend suite (`DMS_ML_DIR`, `DMS_ML_CONTRACT_SOURCE_DIR` set) | **1,344 passed, 16 failed, 8 skipped** (emulator) |
| … the 16 failures | all in `test_reports_api.py` (4), `test_reports_foundation.py` (10), `test_reports_job.py` (2): PDF generation, which needs `reportlab` / `arabic-reshaper` / `python-bidi` (section 7). **Pure GitHub `main` (no local changes) fails the identical 16** under the same shim, so they are environmental, not merge defects |
| Comparison by test ID | **every test passing on GitHub `main` passes on the candidate.** Every test passing on the active local DMS passes, **except the 14 `test_instructions` tests that GitHub deliberately deleted** with the feature |
| Emulator tests (`test_gmp_data_firestore`, `test_patient_info_firestore`) | **8 passed** |
| Firestore rules tests (emulator) | **35 passed, 0 failed** (5 local suites; GitHub has no rules tests for its new `weights` and notification-deletion rules) |
| **GMP ↔ DMS harness against the candidate** (real GMP app and client → DMS test instance started from **the candidate folder**; in-memory store, test tokens, no Firebase, random secret in process memory only) | **15 passed** (all scenarios). Latency: end to end median 0.059 s; slow DMS → 503 after 5.71 s |
| Flutter `flutter test` / `analyze` | **not run.** GitHub added `flutter_blue_plus`, `printing`, `firebase_messaging`; 23 locked packages are not in the isolated pub cache and would have to be downloaded (section 7). The Dart merges were reviewed by hand (section 4) |

**About the PDF shim:** `scratchpad\baseline\shims\sitecustomize.py`, scratch-only, used only on the test processes' `PYTHONPATH`. It provides inert placeholders for the three missing PDF libraries so the app can import; every report-PDF result is treated as **not validly tested**. Nothing was installed.

## 6. Remaining issues and observations

1. **Missing Python packages** for GitHub's reports: `reportlab`, `arabic-reshaper`, `python-bidi`. They are not installed in any interpreter here, so GitHub's 16 PDF tests cannot be validated.
2. **Missing Flutter packages** (23, from GitHub's 3 new dependencies). The Flutter suite and analysis cannot run.
3. **`backend/data/bahrain_food_database.json` (1.3 MB)** was never committed locally, and its **licence is not verified**. It is in the candidate as an untracked file. Decide before any commit or push whether it may go to GitHub.
4. **Two weight sources:** GitHub stores weigh-ins in `patients/{pid}/weights` (scale or manual), while GMP's bundle reads weight from Phase 10B `gmpMeasurements`. This is a product decision; nothing was changed.
5. **`feature/doctor-sees-deleted-alerts`** has 1 commit not in `main`. It is not included; decide whether it belongs in the baseline.
6. **GitHub's new rules** (`weights`, notification deletion) have no emulator tests on GitHub.
7. **`PUSH_NOTIFICATIONS` defaults to `True`** in GitHub's config. Not relevant to GMP; noted for deployment review.
8. **The GMP harness runner** requires a `.venv` inside the DMS folder. For the candidate, its two steps were run by hand with the same scripts; the GMP repository was not modified.

## 7. Decisions needed before the candidate is complete

1. **Permission to install** the three Python packages into a **new, separate virtual environment** for the candidate (not the active DMS `.venv`). Then re-run the full backend suite with no shim.
2. **Permission to download** the 23 Flutter packages into the isolated pub cache, then run `flutter test` and `flutter analyze` on the candidate.
3. Decisions on the Bahrain database file, the weight sources, and the extra branch commit.
4. Afterwards: your review, then (only with your approval) a commit on `candidate/gmp-shared-baseline` and a push or pull request.

## 8. Files changed in the candidate (relative to GitHub `main`)

**Modified (18):**
- `backend/.env.example`, `backend/README.md`, `backend/app/api/v1/me.py`, `backend/app/api/v1/patients.py`, `backend/app/api/v1/router.py`, `backend/app/core/config.py`, `backend/app/repositories/account_repository.py`, `backend/requirements.txt`, `backend/tests/fake_firestore.py`;
- `firebase/README.md`, `firebase/firestore.indexes.json`, `firebase/firestore.rules`;
- `patient_interface/android/app/src/debug/AndroidManifest.xml`, `patient_interface/lib/auth.dart`, `patient_interface/lib/auth_screen.dart`, `patient_interface/lib/l10n.dart`, `patient_interface/lib/next_plan.dart`, `patient_interface/lib/profile_screen.dart`.

**New (92):** the local untracked files, unchanged, grouped as:
- GMP integration and Phase 10B, 29;
- meal analysis and nutrition, 31;
- glucose forecast, 23;
- patient time zone, 6;
- test helpers and rules test, 3.

The list is reproducible with `git -C Documents\DMS_shared_baseline_candidate status --porcelain -uall`.

**Deleted:** none by the integration. GitHub's own deletions are part of `main`.
