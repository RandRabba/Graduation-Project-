# GMP — Final Engineering Completion: Real-Environment Verification

Date: 2026-12-24 · Scope: isolated GMP demo environment, synthetic patients only · No commit, push or deploy.

> Engineering demo only. Synthetic patients, synthetic test targets, test-only templates (USDA household
> measures, not recommended servings), real USDA SR Legacy ingredient records (CC0) **not reviewed for allergens
> or dietary suitability**. Nothing here is clinically validated, and GMP does **not** personalise by glucose.

---

## 1. What was inspected (read-only, before any action)

| Repository | Path | Branch / HEAD | Changed paths (before) |
|---|---|---|---|
| ML | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` / `59020ae` | 94 |
| GMP Backend | `Documents\patient_interface` (`backend/`) | `gmp-stage1-contracts` / `c5a1ca9` | 60 |
| System Backend + Flutter app | `Documents\DMS_System_Backend` (`patient_interface/` = app) | `main` / `efd1e25` | 75 |

- **Demo inputs:** ML `data/gmp_demo/`, which holds `catalogue.json`, `templates.json`, `policy.json`, `patients.json` and `manifest.json` (hashes pinned, `data_use = synthetic_test`).
- **Demo backend:** `backend/demo/gmp_demo.py`:
  - starts only with `DMS_GMP_DEMO_MODE=1`;
  - binds 127.0.0.1;
  - uses `demo-token-<uid>` tokens and SQLite storage.
- **Flutter demo mode:**
  - `lib/gmp_demo.dart`, where `kGmpDemoEnabled = kDebugMode && GMP_DEMO`;
  - the debug-only entry on the sign-in screen;
  - the existing `GmpMealPlanScreen`.
- **Earlier work:** the tests and earlier reports in `Documents\GMP_audits\`.
- **Snapshot:** the Git status of every repository was saved before work started (section 9).

## 2. What ran in a real browser (visible rendering, headless Chrome)

**Setup**
- **App:** a debug web build with `GMP_DEMO=true`, served from `127.0.0.1:8300` and driven through the Chrome DevTools Protocol. Every step was captured as a screenshot, and the network traffic was logged.
- **Backend:** the real isolated demo backend on `127.0.0.1:8200`, with a fresh SQLite database.
- **Why not `flutter run -d web-server`:** it failed. The isolated Flutter 3.44.1 SDK is missing `ddc_module_loader.js`, a file the debug web server needs. Building with `flutter build web --debug` produces the same debug-mode app (`kDebugMode` is true).
- **Not available:** no Android emulator or physical device was used. The browser was headless: the app was really rendered and the screenshots were inspected, but no one watched it live on a screen.

| Check | Result |
|---|---|
| Demo button with `GMP_DEMO=true` (debug) | Visible: "GMP demo (debug only)" |
| Demo button in a debug build **without** the flag | Absent (screenshot) |
| Demo button in release builds (with or without the flag) | Absent: 0 occurrences of any demo string (section 6) |
| Patient list | 4 synthetic patients plus an "isolated engineering demo" notice |
| Correct demo token | Every backend request carried `Bearer demo-token-<the selected uid>`; 36 requests across 4 patients |
| First open, no plan | "No meal plan yet" (`GET /active` → 404) |
| Assessment | Choosing 7 days shows "Your information is sufficient…" and enables Generate |
| 7-day generation (patient A) | `POST` → 201. The plan is shown with the "Checked" badge and Day 1–7 chips |
| UI matches the actual response | Day 1 breakfast on screen is egg 100 g, white pita 60 g, lettuce 12 g, cucumber 52 g, 329.8 kcal, 36.8 g carbohydrate. This is identical to `GET /active`; recomputed: 155 + 165 + 2.04 + 7.8 = 329.84 kcal |
| Day total and notes | 1334.7 kcal · 137.8 g; "Not used for this plan: sex, height, weight."; the synthetic disclaimer |
| Switching patients | Patient B starts with no plan (A's plan does not leak across). B's generated plan is different: yogurt and apple breakfast; Day 1 total 1158.1 kcal · 126.2 g |
| Refusal (patient F, milk allergy) | Card titled "A meal plan could not be made yet"; friendly reasons; no plan, no internal details |
| Error state | With the backend stopped: friendly "could not reach the DMS server" message (Arabic) and a Retry button |
| Recovery | After the backend restarted on the same database, Retry loaded normally |
| Loading state | Not captured visually: generation finished faster than the screenshot. It is covered by widget tests |
| Retrieving the active plan | After navigating away, and after a backend restart, A's plan reloads from `GET /active`; the JSON is byte-identical before and after the restart |
| 14-day plan (patient C) | Generated through the UI (24 Dec – 6 Jan); day switching works |
| Generating again with an active plan | Version 2 became active and version 1 was superseded. There is never more than one active plan |
| Arabic | Right-to-left layout, Arabic labels, dates and numbers. Food names stay English (no verified Arabic names exist; nothing was invented) |
| Screen sizes | 500×817 (headless minimum width) and 360×640 small phone: text wraps and there is no overflow in the visible parts. At 360×640 headless Chrome would not scroll to the very bottom (a tooling limitation), so the bottom of the page was checked at 500 px |
| No production authentication or data | All 90 browser requests went to localhost (8200, 8300, 8301) or to Google static file hosts (CanvasKit, fonts, Firebase JS library files). There were **0** calls to Firebase Auth, Firestore, `securetoken`, `identitytoolkit` or `dmsa-d5604`. The demo path never signs in |

## 3. Verified only by automated tests or scripts (not a visible device)

- **Flutter end-to-end test (`test/gmp_demo_e2e_test.dart`):** runs in the Flutter test runner against a real demo backend over HTTP (fresh database, port 8201). 1 passed. This is *not* a visible-device test.
- **Generation matrix (Task 4):** scratch script `verify_generation.py`, calling the engine in-process. Details in section 5.
- **Persistence over HTTP (Task 5):** scratch script `verify_persistence.py` against the real backend. Details in section 5.
- **Production locks and release-build scans:** section 6.

## 4. Bugs found and fixes

| # | Finding | Action |
|---|---|---|
| 1 | In Arabic (right-to-left) mode, the English disclaimer from the server was shown mis-punctuated: ".not replace advice from your care team" | **Fixed.** Each disclaimer now uses the text direction of its own script (Arabic letters → right-to-left; otherwise left-to-right). Small fix, no redesign. A regression widget test was added. Confirmed in the browser after rebuilding |
| 2 | `flutter run -d web-server` fails in the isolated SDK (missing DDC loader) | Environment issue, not app code. Worked around with `flutter build web --debug` |
| 3 | The end-to-end test failed once (expected 7 days, got 30) | Not a bug: my persistence check had just given patient B a 30-day plan in the shared database. It passed against a fresh database |
| 4 | My persistence check expected 401 for a token with a trailing space | Not a bug: HTTP removes trailing spaces from header values, so the valid token arrives. My expectation was wrong |

No backend or engine bugs were found. The engine and backend code are unchanged.

## 5. Exact test counts and verification results

**Regression suites, this phase**

| Suite | Result |
|---|---|
| ML full suite | **2,676 passed, 0 failed, 20 skipped** |
| ML environment-gated files, rerun with the Bahrain-file and System Backend paths set | **118 passed, 0 skipped** (this covers the 13 data-path skips above) |
| GMP Backend, with ML | **1,697 passed, 0 failed, 87 skipped** |
| System Backend | **1,190 passed, 0 failed, 10 skipped** |
| Flutter `flutter test` | **206 passed, 0 failed, 2 skipped** (205 before plus the new test) |
| Flutter `flutter analyze` | No issues found |
| Flutter end-to-end against the real backend (test runner) | **1 passed** |

The remaining 7 ML skips are the same opt-in or extra-dependency cases as before (long evaluations, `hmmlearn`, the service virtual environment).

**Generation matrix (Task 4)**
- Profiles a–h × 7/14/30/90 days = **32 cases; 32 matched their expected outcome.**
- **Valid plans (profiles a, b, c, d, e at every duration, 20 plans), all of them:**
  - deterministic (generated twice, identical JSON);
  - the correct number of days;
  - 0 hard-check violations;
  - passed independent re-validation (V01–V21);
  - totals recomputed independently from USDA values match at item, meal and day level;
  - every slot and daily synthetic test target met;
  - **0 same-day duplicate main meals.**
- **Snacks:** 1 snack slot (a, b, c, e) or 2 (d); always present.
- **Refused:**
  - f (milk allergy) → `no_candidate_for_slot` (fail closed: allergen data is unreviewed);
  - g (vegetarian) → `no_candidate_for_slot`;
  - h (no targets) → `targets_missing` (targets are never defaulted).
- **Profiles differ (7-day plans, meal Jaccard distance):**
  - from 0.24 (a vs d, which share targets) to 0.73 (c vs e);
  - identical slot-days 0–18 %.
  - Food-set distance is 0 between most pairs: the demo has only 25 USDA ingredients.
- **Speed:** a 90-day plan takes under 1 s.

**Consecutive-day repeats of main meals** (avoidability is discussed in section 6)
- a, b, d: **0 at every duration.**
- c (higher energy): 0 at 7 and 14 days; 1 at 30 days; 10 at 90 days. All are dinners: only a few templates reach the higher-energy dinner range within the 1.5× synthetic portion limit.
- e (meal history): repeats are expected, since the patient's own preserved or modified meals are kept on purpose (preservation order). The new dinner `EGGPITASALAD` also appears on days 1–3. The variety cap (3 uses in 7 days) is respected.

**Persistence over the real backend (Task 5): 18 of 18 valid checks passed**
- A 30-day plan for B: 201 → `GET /active` returns the same plan, identical to the `POST` response.
- Repeating the same `request_id` returns the same plan; no new version.
- Reusing a `request_id` with a different body → 409 conflict.
- Exactly one active plan per patient.
- A never sees B's plan (active plan or history).
- F's refusal → 200 `refused`, and `/active` stays 404: refusals are never stored as plans.
- 401 for no token, a malformed token, an unknown demo patient, or an unauthenticated generate.
- Unsupported duration (5 days) → 422.
- The SQLite file holds B's plan (96 documents); a plan survives a backend restart unchanged.

## 6. Remaining engineering blockers and limitations

**Engineering blockers for real (non-demo) use.** These are not blockers for the demo.
1. **No production inputs exist.** `PRODUCTION_CATALOGUES`, `PRODUCTION_TEMPLATE_REGISTRIES` and `PRODUCTION_POLICIES` are empty and `PRODUCTION_USDA_SUBSET = None`. The production engine configuration therefore has no registry and no policy, and refuses. This is verified, and correct.
2. **No meal names in the plan contract.** The contract carries template ids only, so the UI shows the slot name plus ingredients ("Breakfast: egg, pita…"), not a dish name.
3. **No Arabic food names** for the USDA ingredients (`name_ar = null`). The UI correctly falls back to English.

**Meal quality and variety limitations**
4. **Repeats on consecutive days:**
   - **Higher-energy dinners:** profile C repeats dinners on consecutive days at 30 and 90 days. I have not proven that these repeats were unavoidable.
   - **Familiar meals:** the engine deliberately ranks "familiar foods" (meal history) above "recently used" ([builder.py:130-139](../../Downloads/diabetes_ml_dataset/diabetes_ml_dataset/dms_ml/meal_plan/builder.py)). As a result, a patient with history can get the same familiar new meal on up to 3 consecutive days (the variety cap).
   - **Possible fix:** a hard "no consecutive repeat" rule, or ranking recent use above familiarity. Either one changes the engine's ranking design, so it is a team decision. It was **not** changed here.
5. **Same snack in both slots.** With two snacks, the same snack fills both slots on many days.
6. **Same food in two main meals.** On most days the same food (for example egg, chicken or pita) appears in two main meals under different templates. This is expected with only 25 ingredients.
7. **Assessment vs. outcome.** For the milk-allergy patient, the assessment says "information is sufficient", and the generator then refuses. Both are correct (one checks the patient's information, the other checks food safety), but a patient could find the sequence confusing.
8. **No visible target ranges.** Totals are shown, but the patient-facing screen does not show the target ranges. The "Checked" badge reflects validation.
9. **Debug-only demo screens are in English.** The demo screen and banner are not translated.

**Production isolation: verified**
- **Locks:** all approval and registry tables are empty, and `CATALOGUE_REVIEWERS = {}`.
- **Demo catalogue:**
  - `is_production_catalogue(demo catalogue)` → False;
  - pointing `DMS_GMP_CATALOGUE_PATH` at the demo catalogue still gives `catalogue=None, registry=None, policy=None`.
- **Demo app:** `build_demo_app` without `DMS_GMP_DEMO_MODE` → `DemoRefused`.
- **Release web builds (with and without `GMP_DEMO=true`):** 0 occurrences of `gmp_demo_entry`, `demo-token-`, `GMP demo (debug only)`, `demo-a-standard` or `127.0.0.1:8200`. The positive-control strings are present.
- **Debug demo build:** contains the demo strings, as intended.
- **Production data:** no production Firebase, patient data or configuration was touched.

## 7. Non-engineering and clinical limitations (separate)

- All targets, the policy and the templates are **synthetic**. No clinician has reviewed or approved any target, portion, template or rule.
- USDA ingredients are **not reviewed** for allergens or dietary suitability. The engine therefore fails closed for any allergy or restriction.
- USDA household measures are **not recommended servings**.
- **No glucose-based personalisation.** No insulin, medication or dose advice.
- **No clinical validation** of any kind has been done. A clinical review is required before any real-patient use.

## 8. Every modified file (this phase)

| Repository | File | Change |
|---|---|---|
| DMS_System_Backend | `patient_interface/lib/gmp_meal_plan_screen.dart` | Disclaimer text direction follows its own script (`_arabicScript` helper) |
| DMS_System_Backend | `patient_interface/test/gmp_meal_plan_test.dart` | +1 widget test (English disclaimer stays left-to-right in Arabic) |
| Documents\GMP_audits | `GMP_FINAL_ENGINEERING_VERIFICATION_REPORT.md` | This report (new) |

- **ML repository and GMP Backend:** no files modified.
- **Registrant files:** the 7 desktop files that Flutter rewrites during builds and tests (`linux/`, `macos/`, `windows/`) were restored from `DMS_backups\DMS_System_Backend_2026-12-18_pre_flutter_phase.zip`.
- **Scratch only (outside every repository), in `…\scratchpad\final\`:**
  - the browser driver `cdp.mjs`;
  - `verify_generation.py`, `verify_persistence.py`, `prod_locks.py`, `repeats.py`;
  - the builds, demo SQLite files, screenshots `s01`–`s32` and logs.

## 9. Git status before and after

| Repository | Before | After |
|---|---|---|
| ML | `ml-improvements` / `59020ae`, 94 changed paths | same branch and HEAD, 94 paths, **identical list** |
| GMP Backend | `gmp-stage1-contracts` / `c5a1ca9`, 60 | same, 60, **identical list** |
| System Backend | `main` / `efd1e25`, 75 | same, 75, **identical list** (the two edited files were already uncommitted from the Flutter demo phase) |

No stash entries were created, no branch changed, and all existing uncommitted work and backups were preserved.

## 10. Confirmation

No commit, push, deploy, reset, clean, stash, checkout or branch change was made. No dependency was installed or upgraded. Production Firebase (`dmsa-d5604`), production patient data and production configuration were not touched. All background processes started for this verification have been stopped: the demo backends on 8200 and 8201, the static servers on 8300 and 8301, and Chrome.

**Engineering status:** the isolated GMP demo works end to end in a real (headless) browser against the real demo backend, and the automated suites pass. This is **not** a declaration of production readiness. Real use is blocked by the missing reviewed production inputs (section 6, item 1) and by clinical review (section 7).
