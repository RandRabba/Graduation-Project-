# GMP — System Backend Authorization Package (PL-01, PL-02, PL-09)

**For:** the project lead.

**Date:** 2026-12-28.

**Status:** nothing below has been executed. Every count was verified from local files and local Git objects; nothing was fetched.

## 1. Verified facts

| Fact | Value | Verification |
|---|---|---|
| Repository | `Documents\DMS_System_Backend` | — |
| Branch / HEAD | `main` @ `efd1e25`, 110 uncommitted entries (DMS + GMP work, identical to the shared candidate), 0 staged | `git status`, `rev-parse` |
| Remote | `origin` = the team's GitHub repository (unchanged; not contacted) | `git remote` |
| Upstream reference | `b1d2ee2` (GitHub `main` when the shared candidate was made) | present as an object in `DMS_shared_baseline_candidate` |
| Relationship | `efd1e25` is an ancestor of `b1d2ee2`: fast-forward | `merge-base --is-ancestor` |
| Gap | 37 commits, 242 files (+29,684 / −3,689) | `rev-list --count`, `diff --stat` |
| Changed files to integrate | 130 = **71 GMP + 59 DMS** | `GMP_REPOSITORY_INTEGRATION_PLAN.md` §4.3 table, re-parsed |
| DMS files GMP code needs | **3**, all leaf modules (import only the standard library / Firestore SDK; 312 lines in total) | AST import graph |
| DMS files needed only by the shared router | **27** (the earlier "20" missed 7 transitive modules) | AST transitive closure |
| DMS files optional for GMP | 29 (tests, fixtures, JSON schemas, docs, DMS rules tests) | same |
| Unresolved imports | 0 | same |

What GMP uses from the 3 files:

| DMS file | Used by (GMP) | For |
|---|---|---|
| `repositories/meal_analysis_repository.py` | `gmp_data_repository.py` (`confirmed_meals`) | The patient's confirmed meals, which the plan may keep (policy P09 "preservation") |
| `schemas/time_zone.py`, `services/patient_time_zone.py` | `api/v1/me.py`, `repositories/account_repository.py` | The patient's time zone (plan dates, "past days cannot be replaced") |

## 2. PL-01 — read-only upstream fetch

| Item | Exactly |
|---|---|
| Repository | `Documents\DMS_System_Backend` |
| Command | `git fetch origin main` (no `pull`, no merge) |
| What it changes | Downloads objects and moves the remote-tracking ref `refs/remotes/origin/main` to the current GitHub `main` |
| What it does not change | `main`, every local branch, the index, the working tree (the 110 uncommitted entries), stashes, remotes, GitHub |
| Inspection afterwards | `git rev-parse origin/main` (is it still `b1d2ee2`? If not, the graph is recomputed); `git log --oneline efd1e25..origin/main`; `git diff --stat efd1e25 origin/main`; then re-run the dependency graph against `origin/main` |
| Protection first | `snap.py` backup of the whole working tree (zip + manifest + git bundle), verified; `gmp_verify.py baseline` |
| Alternative without the network | Read the object `b1d2ee2` that already exists in the shared candidate (`git fetch <local path to the candidate> b1d2ee2`). Still a fetch into the repository, so it needs the same approval, but it contacts nothing. |

**Answers (project lead):**
- ☐ Authorise `git fetch origin main`
- ☐ Authorise the local-object alternative
- ☐ Not yet

## 3. PL-02 — how to handle the DMS dependencies

| | A. Integrate the needed DMS files explicitly | B. Refactor GMP to drop them | C. A shared interface / service boundary |
|---|---|---|---|
| What | Add the 3 leaf files as a separately labelled DMS commit, before GMP. The router registers GMP routes only, until the DMS work (27 router-only + 29) lands in its own commits. | Remove the meal-history read and the time-zone resolution from GMP's System Backend code | Put meal history and time zone behind a narrow internal module or API both projects call |
| Files | 3 (+ the 27 / 29 later, as DMS work) | about 4 GMP files changed; 0 DMS files | 3 moved plus a new module; callers changed in both projects |
| Risk | Low: leaf modules, already identical in the active repo and the candidate | **High: removes features.** Plans could no longer keep the patient's own meals (P09), and dates would lose the patient's time zone. | Medium: touches DMS code paths (meal analysis, forecasting) |
| Effort | Small | Medium | Medium–large |
| Regression scope | System Backend GMP tests + DMS meal-analysis / time-zone tests | GMP + app (time-zone behaviour) | Both projects fully |
| API impact | None | Patient-data bundle loses meal history | Internal only |
| Maintainability | Good: DMS files stay DMS-owned; GMP depends on 3 stable modules | Worse for the product | Good long-term, but premature |
| Rollback | Revert the DMS commit / delete the integration branch | Revert | Revert in both projects |

**Recommendation (not a decision): option A**, with the DMS work in its own commits. The dependency is small, one-way and on leaf modules. B would remove clinical-product features, and C changes DMS code that GMP does not own.

**Answers (project lead):**
- ☐ A
- ☐ B
- ☐ C
- ☐ Other: ________
- Also decide: should the DMS work (27 + 29 files) land now as separate commits? ☐ Yes ☐ Later

## 4. Integration sequence after PL-01 + PL-02 (A)

Summary of `GMP_MASTER_INTEGRATION_READINESS.md` §4:
1. Backup.
2. Integration branch from `origin/main` (a fast-forward; `main` untouched).
3. DMS commit: the 3 files.
4. Shared infrastructure (10 reviewed merges).
5. GMP backend files.
6. Router (GMP routes).
7. Configuration names (no values).
8. Firestore rules / index tests in the emulator.
9. Harness (15 checks).
10. Security tests.
11. E2E later, on staging.

Commits, pushes and pull requests stay separate authorisations, and any GitHub-facing text stays neutral.

## 5. PL-09 — applying the two tested patches

| | Patient app | Doctor dashboard |
|---|---|---|
| Patch | `patches\GMP_PATCH_patient_app_rate_limit_v2.diff` (6 files; sha256 starts `113905d3`) | `patches\GMP_PATCH_dashboard_hold_history_v2.diff` (12 files; sha256 starts `b3c33330`) |
| Base it was made against | `DMS_shared_baseline_candidate\patient_interface` (b1d2ee2 + its working tree) | `DMS_shared_baseline_candidate\doctor_dashboard` |
| Compatibility | `git apply --check` clean on the pristine base; after applying, all files equal the tested copy (line endings aside: this PC's Git has `core.autocrlf=true`) | same |
| Tested | 588 / 0 / 4, analyze clean | 405 / 0 (including the contract test on real backend answers) |
| Target in the active repositories | **Depends on PL-05 + PL-01:** the canonical app and the dashboard live in the System Backend monorepo, so they need the upstream base first. The older app in `Documents\patient_interface\lib` has no GMP code and is **not** a target. | the System Backend monorepo `doctor_dashboard\` |
| Behaviour preserved | 429 → wait message with seconds (or a 10 s default), Generate / Replace disabled until then, other errors unchanged | Hold view; clear only for an active hold, with a written reference + confirmation; history; 403 for non-linked doctors |

Commands, from the target repository root, after its backup:

1. `git apply --check --ignore-whitespace <patch>`
2. `git apply --ignore-whitespace <patch>`
3. App: `flutter analyze` and `flutter test`. Dashboard: `npm test`.

**Rollback:** `git apply -R --ignore-whitespace <patch>` or restore the backup.

**Answers (project lead):**
- ☐ Authorise PL-09 (after PL-01 / PL-05)
- ☐ Not yet
