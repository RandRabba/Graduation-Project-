# GitHub branches vs the local DMS / GMP working copies — read-only comparison

Date: 2026-12-26 · Source: `git ls-remote` and a **separate bare clone in the session scratch folder** of `https://github.com/RandRabba/Graduation-Project-`. The local repositories were not fetched, pulled or modified: status lists and content fingerprints are identical before and after, and the local `origin/main` ref is still `efd1e25`.

## 1. Baselines

| | Committed | Uncommitted |
|---|---|---|
| **Local DMS** `Documents\DMS_System_Backend` | `main` @ `efd1e25` (2026-12-10) | **110** entries (`-uall`): 18 modified + 92 untracked files (backend 83, Flutter app 19, firebase 8) |
| **Local GMP Backend** `Documents\patient_interface` | `gmp-stage1-contracts` @ `c5a1ca9`; **no remote** | 63 entries |
| **GitHub** | 18 branches (17 heads; no tags); `main` @ `b1d2ee2` (2026-12-26) | — |

**`efd1e25` is in GitHub's history, and every GitHub branch descends from it** (0 commits behind). So the local DMS is the 10 December commit plus local uncommitted work, and GitHub continued independently from the same commit.

## 2. Branch-by-branch comparison (committed GitHub code only)

| Branch | Tip / date | Commits after local base | Commits not in `main` | Backend files changed vs base | GMP / Phase 10B files (of 19 checked) | `GMP_SERVICE_SECRET` in config | GMP routes in router |
|---|---|---|---|---|---|---|---|
| **main** | `b1d2ee2` 26 Dec | 37 | 0 | 57 | **0** | no | no |
| feature/docs-delete-rule-published | `02be45c` 26 Dec | 36 | 0 | 57 | 0 | no | no |
| feature/delete-caregiver-notification | `606611f` 26 Dec | 34 | 0 | 57 | 0 | no | no |
| feature/docs-cleanup | `3135306` 26 Dec | 32 | 0 | 57 | 0 | no | no |
| feature/fix-wrong-texts | `d3012dd` 26 Dec | 30 | 0 | 57 | 0 | no | no |
| feature/help-and-support | `edaa978` 25 Dec | 28 | 0 | 57 | 0 | no | no |
| feature/large-text-layout | `5896d4d` 25 Dec | 26 | 0 | 57 | 0 | no | no |
| feature/sensor-mode-selector-text | `7e67476` 25 Dec | 24 | 0 | 57 | 0 | no | no |
| feature/delete-manual-reading-alerts | `1670131` 24 Dec | 22 | 0 | 57 | 0 | no | no |
| feature/remove-doctor-instructions | `372d871` 24 Dec | 20 | 0 | 57 | 0 | no | no |
| **feature/doctor-sees-deleted-alerts** | `7040630` 23 Dec | 18 | **1** | 57 | 0 | no | no |
| feature/open-doctor-chat-directly | `d9e329f` 24 Dec | 18 | 0 | 56 | 0 | no | no |
| fix/report-mean-rounding | `490585b` 19 Dec | 15 | 0 | 56 | 0 | no | no |
| feature/patient-unlink | `efa214e` 19 Dec | 13 | 0 | 56 | 0 | no | no |
| feature/caregiver-data | `dbf149c` 18 Dec | 8 | 0 | 50 | 0 | no | no |
| feature/patient-account-fixes | `9175842` 18 Dec | 6 | 0 | 50 | 0 | no | no |
| feature/glucose-simulator | `d2d87f8` 18 Dec | 5 | 0 | 50 | 0 | no | no |

- **All branches contain the DMS backend** (`backend/app/main.py`).
- **`main` contains every other branch,** except one commit on `feature/doctor-sees-deleted-alerts`.
- **No branch, and no commit anywhere in the history, contains any GMP or Phase 10B code:**
  - the bundle endpoint `gmp_data.py`, service assertions, bundle schema and builder;
  - `patient_info` API, schemas, services and repositories;
  - GMP configuration and router wiring;
  - tests and the rules test;
  - the Flutter GMP screens (`gmp_meal_plan*`, `gmp_demo`, `gmp_patient_info*`).

  The only name match is an unrelated caregiver screen.
- **The GMP Backend repository is not on GitHub at all.**

## 3. Which branch is closest to the local DMS

- **By common history**, every branch is equally related: same base, no local commits.
- **The closest *useful* branch is `main`.** It contains all other GitHub work (except 1 commit), and any shared baseline must include that work anyway.
- **What GitHub `main` changed since the base** (242 files, about +6,500 / −196 lines in the backend):
  - reports, dashboard bundle, devices, doctor profile, inbox and push, patient unlink, weights;
  - removal of doctor instructions;
  - caregiver app, doctor dashboard, sensor simulator, docs.
- **Overlap with local uncommitted work:** 15 files changed on both sides. A three-way merge simulation (in scratch, with `git merge-file`) gives:

| File (changed locally AND on GitHub `main`) | Merge simulation |
|---|---|
| backend/README.md, backend/app/api/v1/patients.py, backend/tests/fake_firestore.py, firebase/firestore.rules, patient_interface/lib/auth.dart, patient_interface/lib/auth_screen.dart, patient_interface/lib/next_plan.dart | **clean** (7) |
| backend/app/api/v1/router.py (2), patient_interface/lib/l10n.dart (2), backend/app/core/config.py, backend/app/api/v1/me.py, backend/.env.example, backend/requirements.txt, firebase/README.md, patient_interface/lib/profile_screen.dart | **conflicts** (8 files, 10 blocks) |

- **The conflicts are additive, not logic clashes.** Example: `router.py`, where local adds `gmp_data`, `patient_info`, `meal_analyses` and `glucose_forecast`, and GitHub adds `reports`, `dashboard` and `devices`. Likewise new settings in `config.py` and new imports in `me.py`. Resolving means keeping both sides, then running the full suites.
- **No add/add collisions:** no new local file has the same path as a new GitHub file.

## 4. Local uncommitted DMS work (not on any GitHub branch)

| Feature | Local files | On GitHub |
|---|---|---|
| **GMP integration**: bundle endpoint, service assertions, Phase 10B patient info, GMP events, tests, rules test, Flutter GMP + patient-info screens | 29 | **none** |
| Meal analysis / nutrition sources (Bahrain FCT, USDA, photo analysis) | 31 | none |
| Glucose forecast client (ML service contract) | 23 | none |
| Patient time zone | 6 | none |
| Shared files modified (router, config, `me.py`, rules, indexes, `l10n`, auth, profile, …) and test helpers | 21 | partly changed differently on GitHub (section 3) |

## 5. GitHub versus the locally tested GMP integration contracts

| Contract element (tested locally on 26 Dec, 15/15) | Local DMS (uncommitted) | Any GitHub branch |
|---|---|---|
| `GET /api/v1/gmp/patient-data-bundle` | ✅ | ❌ absent (would answer 404) |
| `GET /api/v1/gmp/doctor-authorization` | ✅ | ❌ |
| Service assertions (`GMP_SERVICE_SECRET`, single use, durable replay store) | ✅ | ❌ |
| `PatientDataBundle 1.0.0` schema and builder (mirror of the ML contract) | ✅ | ❌ |
| Phase 10B patient-info API and statuses | ✅ | ❌ |
| Flutter GMP screens / patient-info UI | ✅ | ❌ |

**Conclusion:** the GMP Backend cannot integrate with any GitHub branch today. The tested integration exists only in the local working copies, which are protected by the verified backups of 24 and 26 December.

## 6. Can a branch become the shared project baseline?

- **No GitHub branch can be used as-is:** none has the GMP integration, meal analysis, glucose-forecast client or time-zone work.
- **Recommended baseline: GitHub `main` + the local work**, done on a **new branch**, for example `integration/gmp-baseline`, created from `main`. Prerequisites: a fresh verified backup, then your explicit approval of each step. Never on the existing local checkout's `main` without a backup.

**Work needed**
1. Fresh verified backup of the local DMS (the 26 Dec backup already holds today's exact state).
2. In a **separate working copy**, never the current one, branch from GitHub `main`.
3. Copy in the 92 local-only new files.
4. Resolve the 8 conflicting files by keeping both additions.
5. Decide whether `feature/doctor-sees-deleted-alerts` (1 commit not in `main`) belongs in the baseline.
6. Run the full DMS suites, the Flutter suites, the rules tests, and the GMP ↔ DMS integration harness against that new working copy.
7. Review, then commit and push **only with your approval**.
8. Separately, decide where the **GMP Backend** repository (no remote) and the **ML repository** should be hosted.

**Effort estimate:** the file work is small, since the conflicts are additive (about half a day including tests). The main risk is behavioural: GitHub's changes to `fake_firestore.py`, the rules, and the doctor-instructions removal must be re-tested together with the local features.

**Recommendation:** keep the local working copies as the source of truth for the GMP milestone. After it, build the shared baseline as described above, on a new branch, with tests and your approval at each step.

## Confirmation

- **Read-only for the project:** nothing was fetched or pulled into the local repositories, no branch was switched, and nothing was committed, pushed, reset, stashed or cleaned.
- **No changes:** no file or Git configuration was modified (status lists and content fingerprints identical); backups untouched.
- **Scratch only:** the GitHub clone and merge simulations live only in the session scratch folder.
