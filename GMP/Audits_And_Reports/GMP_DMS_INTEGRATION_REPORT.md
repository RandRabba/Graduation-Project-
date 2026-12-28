# GMP ↔ DMS System Backend Integration — Implementation Report (Option A)

Date: 2026-12-26 · Local working copies only · Synthetic data only · No commit, push or deploy.

## 1. Result

**The two independent backends are now proven to work together over HTTP**, using the real code of both:
- the real GMP app, its real `SystemBackendClient`, its production engine configuration, and ML engine 1.3.0;
- the real DMS app with its in-memory test database and test-token checker.

**Scenario matrix:** all 11 investigation scenarios plus a latency scenario pass (15 tests).

**Safe refusal:** every request with real DMS data ends in a refusal, exactly as production requires. Successful generation stays in the existing synthetic demo (Option A); no target label or clinical rule was changed.

**One GMP defect found and fixed:** a missing GMP service secret crashed meal-plan requests with **500**. They now answer **503 "retry later"**, as the module's documentation already promised (section 4).

## 2. Files (GMP Backend repository only; DMS and ML untouched)

| File | Status | Purpose |
|---|---|---|
| `backend/tests/test_gmp_system_backend_client.py` | **new** | 28 unit tests of the real client (`httpx.MockTransport`) |
| `backend/integration/dms_test_server.py` | **new** | Local DMS test instance (run with the DMS `.venv`) |
| `backend/integration/run_dms_integration.py` | **new** | Runner: path checks, random secret, starts and stops DMS, runs the test |
| `backend/tests/test_gmp_dms_integration.py` | **new** | Opt-in integration test (15 tests; skipped unless `DMS_INTEGRATION_URL`) |
| `backend/app/gmp/meal_plans/data_source.py` | modified (already untracked work) | +12 / −4: a missing secret becomes `SourceUnavailable` (503); nothing is sent |

- **Line endings:** LF, as before.
- **Not touched:** no `.env`, Firestore rule, ML, DMS or Flutter file was created or changed.
- **Pre-existing work:** all 60 earlier GMP status entries, and the DMS and ML working trees, are unchanged (content fingerprints).

## 3. Local working copies, enforced

| Check | Evidence |
|---|---|
| DMS | the runner refuses unless `<dms>/app/api/v1/gmp_data.py` and `<dms>/.venv` exist. The DMS instance refuses if any `app.*` or `tests.*` module comes from outside `--dms-dir`, if a `.env` exists there, or if the secret did not come from the process environment. Banner: `dms_dir=Documents\DMS_System_Backend\backend`, `gmp_data=…\backend\app\api\v1\gmp_data.py` |
| GMP | the test module fails at import unless `data_source.py` comes from `Documents\patient_interface\backend` and `dms_ml` comes from the ML folder; engine **1.3.0** |
| Secret | `secrets.token_urlsafe(48)` per run, passed only in process environment variables (`DMS_GMP_SERVICE_SECRET` / `GMP_SERVICE_SECRET`); never written to disk |
| No Firebase | DMS lifespan off; `initialize_firebase` and `get_firestore_client` replaced by functions that raise; `firebase_admin` apps = 0; storage = DMS's own `FakeFirestore`; tokens = test checker. Binds 127.0.0.1 only |

## 4. Defect found and fixed (GMP Backend; not ML)

- **What happened:** `SystemBackendClient.fetch_bundle` raised `ServiceAuthNotConfigured` when `DMS_GMP_SERVICE_SECRET` was missing. The meal-plan route doesn't catch it (other routes do), so `POST /gmp/meal-plans` returned **500 Internal Server Error**.
- **How it was shown:** the new test failed first, with 500 instead of 503.
- **Fix:** a small `_assertion()` helper maps the missing secret to `SourceUnavailable`, so the response is **503 `retry_later`** and nothing is sent. The behaviour with a valid secret is unchanged.

## 5. Tests and results (exact)

| Run | Result |
|---|---|
| `python -m pytest tests/test_gmp_system_backend_client.py` (GMP, with ML) | **28 passed** (2 failed before the fix, as described) |
| `python integration/run_dms_integration.py --dms-dir Documents/DMS_System_Backend/backend --ml-dir Downloads/diabetes_ml_dataset/diabetes_ml_dataset --out <scratch>` | **15 passed, 0 failed** (55 s) |
| GMP full suite, with ML | **1,727 passed, 0 failed, 102 skipped** (87 emulator opt-ins + 15 integration opt-ins) |
| GMP full suite, without ML | **1,624 passed, 0 failed, 46 skipped** |
| DMS full suite | **1,190 passed, 0 failed, 10 skipped** (unchanged) |
| ML: bundle sync + variety + USDA demo (`DMS_SYSTEM_BACKEND_DIR` set) | **66 passed** |

**Scenario outcomes** (bundle statuses read through GMP's real client from the live DMS instance)

| # | Scenario | Bundle from DMS | GMP result |
|---|---|---|---|
| 1 | Complete patient | allergies provided (`confirmed_none`, `clinician_reviewed`), restrictions provided, sex female, height 172 cm, weight 78.5 kg, diabetes type2 (doctor-confirmed), targets provided (`approved`, `data_use: production`) | **refused**: `policy_not_approved` only; nothing stored |
| 2 | No allergy confirmation | allergies `not_collected` | refused: `policy_not_approved`, `allergy_information_missing` |
| 3 | Unreviewed allergies and restrictions | both `unknown` / `patient_reported_unreviewed`; no allergens leaked | refused: `allergy_information_missing` |
| 4 | No height or weight | `not_collected` (cm/kg), no value | refused (policy); listed as missing in the refusal notes |
| 5a | No targets | `not_collected` | refused: `targets_missing` |
| 5b | Pending targets | provided, `pending_approval` | refused: `targets_not_approved` |
| 5c | Rejected targets | `unknown` / `nutrition_targets_rejected` | refused: `targets_missing` |
| 6 | Diabetes-type disagreement | `unknown` / `conflict_patient_vs_doctor`, no value | refused: `diabetes_type_missing` |
| 7 | Unauthorized | doctor account → DMS 403; assertion for another patient, wrong purpose or no assertion → DMS 403 | GMP **403**; nothing stored |
| 8 | Invalid / expired / revoked token | invalid or expired: refused by GMP (nothing sent); revoked: DMS revocation check → 401 | GMP **401** / **403** |
| 9 | Wrong / missing / replayed assertion | wrong secret → DMS 403; replay → second use 403 | GMP **403** / **503** (missing secret, after the fix) |
| 10 | DMS down / too slow | closed port; `it-slow` delayed 6 s | GMP **503 `retry_later`** in 5.66 s; nothing stored |
| 11 | Malformed or foreign answer (stub DMS) | non-JSON, not a bundle, extra field, another patient's bundle | GMP **502**; nothing used or stored |
| 12 | Latency | see section 6 | all well under 5 s |

## 6. Latency and timeout

| Measurement | Result |
|---|---|
| DMS bundle through GMP's client, **new client per call** (20 calls) | median 1.07 s, max 1.10 s. Of this, **0.4–0.8 s is only creating an `httpx.Client`** on this machine, measured separately |
| GMP request end to end, **long-lived client** as in production (`get_data_source()` keeps one per process; 5 calls) | first 1.14 s (cold), then median **0.054 s** |
| GMP timeout | **5.0 s**: a DMS answer delayed 6 s gives `503 retry_later` after **5.66 s** |

**Not measured:** a real deployment adds DMS's Firebase revocation call and real Firestore reads, which the test instance replaces with in-memory doubles. Measure that headroom against the 5 s limit in a real test project.

## 7. Proven versus not yet proven

**Proven (local, real code of both backends, synthetic data):**
- **The real connection:** GMP → DMS over HTTP with dual authentication (patient token + single-use, purpose-bound assertion). Replay, wrong-subject, wrong-purpose and missing-assertion refusals all work.
- **Data reaches GMP intact:** each Phase 10B state reaches GMP with the right status, and nothing is defaulted. This covers unreviewed information, pending or rejected targets, conflicts and missing measurements.
- **Identity:** the patient's uid binds the token, the assertion and the bundle; a foreign bundle is refused.
- **Error mapping:** 401/403 → 403, unavailable or timeout → 503, malformed → 502. Nothing is stored on any failure.
- **Production refusal is preserved for every data state.**

**Still requires real Firebase credentials** (a test project, not production):
- real Firebase ID tokens and revocation;
- real Firestore reads and the durable replay store;
- the shared secret deployed on both servers;
- latency under real network conditions.

**Still requires clinical approvals:** an approved policy, catalogue and templates, and approved per-patient targets. Until then production correctly refuses, and successful plans exist only in the synthetic demo.

**Outside this milestone:** DMS → GMP glucose events are not wired.

## 8. Backup

**Location:** `Documents\DMS_backups\2026-12-26_GMP_DMS_integration_snapshot\` (22 files, 7.9 MB).

| Archive | Files | Verification |
|---|---|---|
| `gmp_backend_patient_interface_2026-12-26.zip` | 582 | tool `verified: true`; extraction: 0 mismatches, `git status` reproduced (93 lines), `fsck` OK |
| `dms_system_backend_2026-12-26.zip` | 658 (includes the 24 Dec patient-information UI) | same: 0 mismatches, `git status` reproduced (110 lines), `fsck` OK |

- **ML:** identical to the 24 December backup (every file compared), so already covered.
- **Earlier backups:** all 120 files untouched; the 24 December snapshot was not overwritten.
- **No Git operations:** no commit, push, deploy, pull, checkout, reset, clean or stash. Branches and HEADs are unchanged.
