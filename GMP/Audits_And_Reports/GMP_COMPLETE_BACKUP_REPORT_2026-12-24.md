# GMP complete engineering snapshot — 2026-12-24

A complete, independently verified backup of the three GMP repositories in their exact working state, including every uncommitted change. Nothing in them is committed, and GitHub is not current.

| Repository | Path | Branch / HEAD | Files archived | Archive |
|---|---|---|---|---|
| ML | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` / `59020ae` | 499 | `gmp_ml_repo_2026-12-24_complete.zip` (214,503,471 B) |
| GMP Backend | `Documents\patient_interface` | `gmp-stage1-contracts` / `c5a1ca9` | 578 | `gmp_backend_patient_interface_2026-12-24_complete.zip` (1,510,524 B) |
| System Backend + Flutter app | `Documents\DMS_System_Backend` | `main` / `efd1e25` | 654 | `dms_system_backend_2026-12-24_complete.zip` (3,970,973 B) |

## Files per repository (`<stem>` = the archive name without `.zip`)

| File | Contents |
|---|---|
| `<stem>.zip` | Full working tree **including `.git/`** (objects, refs, index), so a restored copy reproduces the branch, HEAD, staged state and the modified, untracked and **deleted** files |
| `<stem>.manifest.json` | `{path: [sha256, size]}` for every archived file |
| `<stem>.bundle` | `git bundle --all` (every commit and ref), verified with `git bundle verify` |
| `<stem>.git_status_porcelain.txt`, `.git_status_long.txt` | The original `git status -uall`, recorded before archiving |
| `<stem>.git_ignored.txt` | `git status --ignored=matching` |
| `<stem>.git_head.txt` | Branch, HEAD, last commit, branches, remotes, stash count |
| `<stem>.inventory.json` | Modified/staged, untracked, deleted-in-worktree and ignored lists, plus every exclusion with file count and size |
| `<stem>.report.json` | The backup tool's verification (all `verified: true`), with the archive, manifest and bundle SHA-256 |

## Excluded (git-ignored caches, environments and build output; all can be regenerated)

| Excluded | Why |
|---|---|
| ML `.venv/` (22,059 files); System Backend `backend/.venv/` (13,806 files) | Python virtual environments, rebuilt from `requirements*.txt` / `pyproject.toml` |
| Every `__pycache__/` and `.pytest_cache/` | Python bytecode and test caches |
| `.dart_tool/`, `build/` (GMP Backend Flutter shell: 1,770 files; System Backend app: 15 files), `android/.gradle/`, `*/Flutter/ephemeral/` | Flutter and Gradle tool caches and build output |

- **Included:** every other ignored file, for example IDE files, `local.properties`, generated iOS config and the Gradle wrapper. No `.env` or secret files exist in these repositories.
- **Not in the repositories, so not in this backup:**
  - demo SQLite databases (generated per run in the session scratch folder);
  - the isolated Flutter 3.44.1 SDK and the Firestore emulator tools (session scratch);
  - the pinned USDA source zip in `Documents\GMP_sources\` (unchanged and outside the repositories). The derived subset and demo inputs **are** included (ML `data/usda_subset/`, `data/gmp_demo/`).

## Verification performed

1. **At backup time:** zip `testzip`; every entry re-hashed against the manifest; every live file re-hashed (unchanged during the backup); every tracked, modified and untracked path present; `git bundle verify` OK.
2. **Independently:** each archive SHA-256 recalculated, then extracted into a new scratch folder:
   - every extracted file matches the manifest **and** the original working-tree file (0 mismatches);
   - 0 original files missing outside the exclusions;
   - `git status` **inside each extracted copy** equals the recorded original status (ML 266, GMP Backend 89, System Backend 105 lines);
   - HEAD and branch match, and `git fsck` passes.
3. **Original repositories unchanged:** content fingerprints of every modified and untracked file, status lists, branches, HEADs and stash counts are identical before and after. Git was always run with `--no-optional-locks`.
4. **Existing backups untouched:** all 87 earlier files in `DMS_backups` have the same path, size and modification time.

## Restore (into a NEW folder; never over a working repository)

```
mkdir C:\restore\<name>
tar -xf <stem>.zip -C C:\restore\<name>        (or Expand-Archive)
cd C:\restore\<name> && git status              -> must equal <stem>.git_status_porcelain.txt
```

The Git history alone can also be recovered with `git clone <stem>.bundle`. Then recreate the virtual environments and run `flutter pub get --enforce-lockfile`.
