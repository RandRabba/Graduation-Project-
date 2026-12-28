# GMP Phase 9.5: Backup and Version-Control Report

- **Date:** 2026-12-19. The backups were taken at 13:37 local time.
- **Scope:** protect the current GMP work. No implementation change.
- **Repositories changed:** none. Nothing was committed, pushed, fetched, merged, rebased, stashed, reset, cleaned or
  checked out, and no branch was changed.

## 1. Repository locations

| Role | Root (verified with `git rev-parse --show-toplevel`) |
|---|---|
| GMP ML library (meal-plan engine `dms_ml/meal_plan`) | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` |
| GMP Backend (FastAPI, in `backend/`) | `Documents\patient_interface` |
| System Backend + GMP patient Flutter app (`patient_interface/`) | `Documents\DMS_System_Backend` |

## 2. Git status before backup

| | ML library | GMP Backend | System Backend |
|---|---|---|---|
| Current branch | `ml-improvements` | `gmp-stage1-contracts` | `main` |
| HEAD | `59020ae4f89ed744d1c800491bc9657346516387` (2026-11-23) | `c5a1ca974c64a93b3bcba06058496ac3e030d096` (2026-11-19) | `efd1e25c057231fff1d57ebb56be07674606a2ab` (2026-12-10) |
| Other branches | `main` (c032642, baseline; `ml-improvements` is 1 commit ahead of it) | `main` (cb5c9b8, baseline; the current branch is 3 commits ahead) | none local; `origin/main` = efd1e25 at the last fetch |
| Remote | **none** | **none** | `origin` = `https://github.com/RandRabba/Graduation-Project-.git` (fetch and push) |
| Stashes | 0 | 0 | 0 |
| Modified tracked files | 1 (`dms_ml/nutrition.py`) | 14 | 14 |
| Deleted tracked files | 0 | 8 (see below) | 0 |
| Staged changes | 0 | 0 | 0 |
| Untracked files (expanded) | 240 | 65 | 77 |
| Changed paths (`git status --porcelain`) | 85 | 58 | 63 |

**Where the Phase 6, 7 and 8 GMP work lives (all uncommitted):**
- **ML library:** the whole `dms_ml/meal_plan/` package is untracked. This includes the Phase 8 changes to
  `builder.py`, `generator.py`, `validator.py` and `portions.py`, and the new `evaluation.py`. Also untracked:
  - `tests/test_meal_plan*.py`, `tests/meal_plan_fixtures.py`, `tests/meal_plan_eval_profiles.py`;
  - `scripts/evaluate_meal_plans.py`;
  - `docs/meal_recommendation/` (including `evaluation/gmp_meal_plan_evaluation.md`).
- **GMP Backend:**
  - untracked: `backend/app/gmp/meal_plans/*`, `backend/app/routers/gmp_meal_plans.py`, and the tests
    `test_gmp_meal_plans*.py`, `test_gmp_assessment.py`, `test_gmp_firestore_timeouts.py`, `test_gmp_cors.py`;
  - modified: `backend/app/main.py` and `backend/app/store.py`, plus the other files in the modified list below.
- **System Backend:**
  - untracked: the GMP data API (`backend/app/api/v1/gmp_data.py`, `services/gmp_*`, `schemas/gmp_patient_data.py`,
    `repositories/gmp_data_repository.py`, tests), and the Flutter files `lib/gmp_meal_plan.dart`,
    `lib/gmp_meal_plan_screen.dart`, `test/gmp_*`;
  - modified: `patient_interface/lib/l10n.dart`, `firebase/*` and the others in the list below.

**Modified tracked files:**
- **GMP Backend:**
  - `backend/README.md`, `backend/app/main.py`, `backend/app/routers/chat.py`, `backend/app/store.py`;
  - `backend/app/gmp/contracts/{__init__,common,cycle,examples,plan,safety_config}.py`;
  - `backend/tests/{test_gmp_cycle,test_gmp_reading_safety,test_gmp_schema_drift,test_store}.py`.
- **System Backend:**
  - `backend/.env.example`, `backend/README.md`, `backend/requirements.txt`, `backend/app/core/config.py`;
  - `backend/app/api/v1/{me,patients,router}.py`, `backend/app/repositories/account_repository.py`;
  - `firebase/{README.md,firestore.indexes.json,firestore.rules}`;
  - `patient_interface/lib/{auth,l10n,next_plan}.dart`.

**Deleted tracked files (GMP Backend):** `backend/tests/gmp_schemas/{ClinicalSafetyConfig, MealAnalyzeResponse,
MealCreate, MealPage, MealRecord, PatientSnapshot, Plan, PlanCycleState}.schema.json`.
- These are not new deletions: none of the 12 existing `patient_interface_*` backups contains them, back to
  2026-11-17. The schemas now live in versioned folders `backend/tests/gmp_schemas/1.0.0/` and `2.0.0/`.
- Their committed content is preserved in Git history (HEAD), so it is inside both the new archive (`.git/`) and the
  new bundle.

**Ignored files containing work:** none found. The ignored entries are:
- caches: `__pycache__`, `.pytest_cache`;
- environments: `.venv`;
- build output: `build/`, `.dart_tool/`, `ephemeral/`, `.gradle/`;
- small local or generated files: `.idea/`, local tool folders, `*.iml`, `local.properties`, Flutter-generated registrants
  and xcconfig, Gradle wrapper files.

  The small local or generated files were **included** (see §6).

**Existing backups:** in `Documents\DMS_backups\`. The newest before today were
`ml_workspace_2026-12-18_pre_phase8.zip`, `patient_interface_2026-12-18_pre_phase8.zip` and
`DMS_System_Backend_2026-12-18_post_phase5.zip`. **None of them contains the Phase 8 work**, and the System Backend
backup also predates the Phase 7 Flutter changes. Nothing in that folder was moved, changed or deleted.

## 3. Backup location

New directory, outside all repositories: `Documents\DMS_backups\2026-12-19_phase9_5\`.

Each repository has four files there:

| File | Content |
|---|---|
| `<stem>.zip` | Full working tree, including `.git/` (history, branches, staging area and config), every tracked, modified and untracked file, and small ignored files |
| `<stem>.bundle` | `git bundle create --all`: every branch and HEAD, restorable with `git clone <bundle>` |
| `<stem>.manifest.json` | path → [SHA-256, size] for every archived file |
| `<stem>.report.json` | Machine-readable verification result, exclusions and Git status |

The stems are:
- `gmp_ml_workspace_2026-12-19_1337_phase9_5`;
- `gmp_backend_patient_interface_2026-12-19_1337_phase9_5`;
- `dms_system_backend_2026-12-19_1337_phase9_5`.

The tool is `p95_backup.py`, in the session scratchpad. It refuses to overwrite files and writes only into the
backup directory.

## 4. Verification results

Each backup passed every check below. Two separate runs were made: the backup tool's own checks, and an independent
re-check script.

| Check | ML library | GMP Backend | System Backend |
|---|---|---|---|
| Archive opens; `testzip()` finds no corrupt entry | ✅ | ✅ | ✅ |
| Archive entries = manifest (same set of paths) | ✅ 474 | ✅ 576 | ✅ 643 |
| Every entry re-hashed = manifest | ✅ | ✅ | ✅ |
| Every live file re-hashed after the backup = archive (nothing changed during the backup) | ✅ | ✅ | ✅ |
| Every Git-tracked file (except the deleted ones) present | ✅ 90 tracked | ✅ 200 tracked (8 deleted in the working tree) | ✅ 531 tracked |
| Every modified file present with current bytes | ✅ 1 | ✅ 14 | ✅ 14 |
| Every untracked file present | ✅ 240/240 | ✅ 65/65 | ✅ 77/77 |
| `.git/` included (`.git/HEAD` points at the current branch) | ✅ 144 files, `ml-improvements` | ✅ 301 files, `gmp-stage1-contracts` | ✅ 28 files, `main` |
| Key Phase 7/8 files byte-identical to live (independent check) | ✅ 11 files | ✅ 5 files | ✅ 5 files |
| `git bundle verify` | ✅ main, ml-improvements, HEAD | ✅ gmp-stage1-contracts, main, HEAD | ✅ main, origin/main, origin/HEAD, HEAD |
| Repository unchanged afterwards (branch, HEAD, change count, stash) | ✅ 85 changed, 0 stashes | ✅ 58 changed, 0 stashes | ✅ 63 changed, 0 stashes |

**Each backup represents the current working state**, as of 2026-12-19 13:37.

## 5. SHA-256 checksums

| File | Bytes | SHA-256 |
|---|---|---|
| `gmp_ml_workspace_2026-12-19_1337_phase9_5.zip` | 214,327,177 | `4ba179bf1d77c8f251dae5dcdc0c36272f6daa279c3ddfb8ae95ab93b9988176` |
| `gmp_ml_workspace_2026-12-19_1337_phase9_5.bundle` | 84,848,964 | `b799f6858f115097138bf4cb74a2d7f59635f8ccd74d0cfcb5287e5af8b3614e` |
| `gmp_ml_workspace_…manifest.json` | 60,273 | `5b420edf5066a1fef4534fe477f61ff4e794f284d03225b19abaad9e094a770b` |
| `gmp_backend_patient_interface_2026-12-19_1337_phase9_5.zip` | 1,504,479 | `e00325d51ebd934e2acdd55b9af10eaf1458b68018bad9204b0fd4395dc81dba` |
| `gmp_backend_patient_interface_2026-12-19_1337_phase9_5.bundle` | 473,953 | `d4c0c071e1704f9ae9277837d3b6e006b60b721c94f8c944f81e50bfe3d07cdb` |
| `gmp_backend_patient_interface_…manifest.json` | 75,248 | `507e958aba7dbee5dabae2fe93c897656974aa93e8a2e8023b6fb72911228e0d` |
| `dms_system_backend_2026-12-19_1337_phase9_5.zip` | 3,936,934 | `690b568d8440e123b2623714624a16861156e7c798ba8440ef1da062d053de57` |
| `dms_system_backend_2026-12-19_1337_phase9_5.bundle` | 1,913,704 | `7011511cb6db283f6e6997aad0279cb9765d9006800954500207004054becaee` |
| `dms_system_backend_…manifest.json` | 85,509 | `7297f4dfb7bab2cce88cfc17d28ac0ce4c064750347e40d74b6deb6b7ee09e93` |

The three archive checksums were recomputed independently after creation, and they matched.

## 6. Included and excluded files

**Included:**
- everything in each working tree: all tracked, modified and untracked source, tests, documentation, configuration
  and data (the ML repo's tracked `data/`, `processed_data/` and `models/` account for most of its 554 MB
  uncompressed);
- `.git/`;
- small ignored local files:
  - GMP Backend: local tool settings (`settings.local.json`), `.idea/`, `patient_interface.iml`, `android/local.properties`,
    Gradle wrapper files, Flutter-generated registrants;
  - System Backend: `patient_interface/android/local.properties`, generated iOS files.

**Sensitive files:** the only files that look secret-related are `.env.example` templates (ML `ml_service/`,
System Backend `backend/`), `local.properties` (Android SDK path) and local tool settings (`settings.local.json`) (local tool
permissions). **No real `.env`, key or service-account file exists in the repositories.** The backups still belong
to the team and must not be published.

**Excluded:** only directories that Git reports as ignored **and** whose name is a known cache, environment or build
folder. Everything here can be regenerated (`pip install`, `flutter pub get` / `build`, re-running tests).

| Repository | Excluded (files, size) |
|---|---|
| ML library | `.venv/` (22,059 files); `.pytest_cache/`; 9 `__pycache__/` folders. In total 22,193 files, about 509 MB. |
| GMP Backend | `build/` (1,770 files of old Flutter build output, about 1.6 GB of the total); `.dart_tool/`; `android/.gradle/`; `backend/.pytest_cache/`; 5 `__pycache__/`; 4 Flutter `ephemeral/`. In total 1,877 files. |
| System Backend | `backend/.venv/` (13,806 files); 13 `__pycache__/`; `patient_interface/.dart_tool/`, `patient_interface/build/`, 4 `ephemeral/`. In total 13,933 files, about 253 MB. |

The pinned Python environment of the ML repo can be rebuilt from its tracked `requirements-lock.txt`. The isolated
Flutter SDK and Firestore emulator (session scratchpad tools) are not part of any repository and were not backed up.

## 7. Version-control risks

1. **Loss of uncommitted work (high).** All GMP meal-plan work (Phases 6–8 and the Phase 7 Flutter changes) is
   uncommitted in all three repositories. Before today, Phase 8 existed nowhere else.
2. **No remote for the ML library and the GMP Backend (high).** Their only copies are this machine and the local
   backup folder, which is on the same disk.
3. **The System Backend remote is out of date relative to the local work (medium).** `main` equals `origin/main` as
   of the last fetch. The 14 modified and 77 untracked files are not on GitHub. Whether `origin/main` has moved since
   is **UNVERIFIED** (no fetch was run in this phase, on purpose).
4. **Long-lived branches without commits (medium).** `ml-improvements` (last commit 2026-11-23) and
   `gmp-stage1-contracts` (last commit 2026-11-19) carry weeks of work only in the working tree.
5. **Mixed content in one working tree (medium).** The GMP Backend mixes the older GMP task-plan contracts (modified)
   with the new meal-plan code (untracked). The System Backend mixes GMP integration with other DMS changes. One
   big commit would be hard to review.
6. **Same-disk backups (medium).** `DMS_backups` is on the same drive as the repositories.
7. **Old deletions (low).** The 8 `gmp_schemas/*.json` deletions are uncommitted. They should be committed or
   restored deliberately later (not done here).

## 8. Recommended next steps (none performed; each needs the team's decision)

1. **Copy the backup off this disk:** copy `2026-12-19_phase9_5\` to a second location (external drive or the
   team's cloud storage), and re-check the SHA-256 values above after copying.
2. **Create private remotes** for the ML library and the GMP Backend (for example private GitHub repositories owned
   by the team). Do not reuse the System Backend's public-project remote unless the team intends to.
3. **Commit in small, reviewable steps on the current branches,** for example:
   - (a) the ML `dms_ml/meal_plan` engine with its tests and docs;
   - (b) the Phase 8 evaluation tooling;
   - (c) the GMP Backend meal-plan module, routers and tests;
   - (d) the `store.py` / CORS / main changes;
   - (e) the System Backend GMP data API;
   - (f) the Flutter GMP screens and l10n;
   - (g) the `firebase/` indexes and rules (not deployed).

   Review each `git diff --staged` first, and never commit `.env` files or local tool settings (`settings.local.json`).
4. **Push feature branches, not `main`.** Open pull requests on the System Backend repository rather than pushing to
   `origin/main` directly.
5. **Fetch before integrating:** run `git fetch` on the System Backend before any merge, to check whether
   `origin/main` has moved.
6. **Keep the backup habit:** take a verified backup before each phase, with the same tool and naming.
