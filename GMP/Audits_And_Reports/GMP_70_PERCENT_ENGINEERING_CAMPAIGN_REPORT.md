# GMP — Engineering Completion Campaign (target 70%): Report

Date: 2026-12-28.

**Result:**
- **Verified score:** 47.2% → **47.4%** (+0.2 pp).
- **70% is not reachable by engineering alone.** The scoring model makes that certain (section 2).
- **Fixed this campaign:** two real approval-integrity defects, plus two smaller hardening items.

## 1. Independent recalculation of the starting score

| Part | Source of truth | Recomputed | Reported | Discrepancy |
|---|---|---|---|---|
| E | 11 fixed components (`GMP_FINAL_COMPLETION_AUDIT.md` §10.1 weights; status per `GMP_MASTER_COMPLETION_SCORECARD.md`) | 86.53 | 86.5 | none (rounding) |
| C | 8 equal groups, share of decisions made (§10.2): only G6 (1 of 6 governance items) | 0.17 / 8 = 2.08 | 2.1 | none |
| P | 0.5 × hard gates / 6 + 0.5 × checklist / 15 (§10.3): 0 / 6, 5 / 15 | 16.67 | 16.7 | none |
| Overall | 0.5 E + 0.3 C + 0.2 P | 47.22 | 47.2 | none |

Item ownership (by the original definitions):

| Item | Owner | Status |
|---|---|---|
| E: catalogue / allergen machinery, security, production engineering (parts) | Engineering | **worked on now** |
| E: System Backend integration, consolidation, patient app, dashboard | Engineering, **blocked by PL-01 / PL-02 / PL-05 / PL-09** | prepared (patches, packages) |
| E: meal replacement (physical device), realistic E2E (staging) | Engineering, blocked externally | — |
| C: D1–D7, foods, allergen methods, templates, policy, category matrix, glucose rules | Doctor | packages ready, undecided |
| C: governance G1, G2, G4 | Project lead (+ doctor's identifier for G1) | undecided |
| C: G5 / GOV-03 | Project lead | undecided |
| P: 6 hard gates | Shared (doctor decisions + engineering activation) | blocked |
| P: checklist PRD-01 / 02 / 03 / 05 / 07 / 08 | Project lead (staging) then engineering | blocked |
| P: PRD-06 (deployed security review), PRD-09 (device), PRD-13 (data protection), PRD-14 (release process) | Mixed / external | blocked |

## 2. Why 70% cannot be earned by engineering

- **The maximum without any human decision is 60.6%**, and only in theory: it needs E = 100 (impossible while integration is blocked) and the whole checklist (needs staging).
- **Realistically, engineering alone can no longer move E much.** Every E component still below 100% except two small ones is blocked by PL-01 / PL-02 / PL-09 or by staging.
- **The engineering-only ceiling today is about 47.5%.**
- **The shortest legitimate path to ≥ 70% is unchanged** (`GMP_75_PERCENT_MILESTONE_CALCULATION.md`): the doctor's groups B + C + E + D plus GOV-1 / GOV-2, activated. That gives 76.2%.

## 3. Work completed (implemented and tested)

| # | Change | Why it matters | Files | Tests |
|---|---|---|---|---|
| 1 | **Allergen method approval now requires a registered approver (production data).** | **Defect (fail-unsafe):** before, a hand-edited evidence file with `approval: approved` and any `approved_by` name made absence statements effective. A forged approval would have turned a fresh food's 14 unknown allergen groups into "absent". Now such an approval counts only if `approved_by` is in `CATALOGUE_REVIEWERS` (empty). Presence statements are unchanged: they only exclude. | ML `dms_ml/meal_plan/allergen_evidence.py` | `test_an_allergen_method_approved_by_an_unregistered_name_changes_nothing` |
| 2 | **Decision recording integrity:**<br>• every production decision must cite its evidence (signed form + item), stored in the audit entry;<br>• `decided_at` must be a real ISO date and not in the future;<br>• an item decided twice in one batch is refused (no "last one wins");<br>• the CLI audit file records the SHA-256 of the source document, the decision file and the written result (tamper-evident). | Closes the gaps between "a decision exists" and "it can be traced to the signed form" | ML `dms_ml/meal_plan/review_decisions.py`, `scripts/apply_review_decisions.py` | 6 new tests + updated CLI tests (18 / 18 in the module) |
| 3 | **Deployable Firestore index file + guard.** `backend/firestore.indexes.gmp.json` holds the 4 composite indexes. A test scans every GMP `store.query(...)` call (AST) and fails if a needed composite index is missing, or if `FIRESTORE.md` and the file differ. | The emulator does not enforce indexes; a missing one would only fail on a real project | GMP Backend `backend/firestore.indexes.gmp.json`, `backend/tests/test_gmp_firestore_indexes.py`, `FIRESTORE.md` (one paragraph) | 2 / 2 (the scan finds all 5 GMP queries; the 4 needed indexes are present) |
| 4 | **Document defects corrected** (content preserved; notes added) | Governance framework: the allergen row now states what is enforced, plus the new recording rules. Doctor package: an explicit warning that a USDA single-food identity does **not** prove the absence of cross-contact, so D-1 is a clinical judgement; the "reject D-1" alternative stated correctly. | `GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md`, `GMP_DOCTOR_DECISION_PACKAGE_B_C_E_D.md` | — |

Review of the two documents: no other defect found.
- GOV-1 / GOV-2 are presented as proposals.
- Technical validation and clinical approval are kept separate.
- Unknown allergens are "not safe".

Not changed (needs an authorised decision):
- AL-1 / AL-2 meaning;
- any approval status;
- the reviewer registry (still empty, asserted by a test);
- any candidate data.

## 4. Tests

| Suite | Passed | Failed | Skipped | Previous |
|---|---|---|---|---|
| ML (full) | **2,901** | 0 | 20 | 2,895 / 0 / 20 (+6 new tests) |
| GMP Backend, SQLite (full) | **1,830** | 0 | 128 | 1,828 / 0 / 128 (+2 index tests) |
| GMP Backend, Firestore emulator | not re-run | | | 1,941 / 0 / 15 (no storage code changed) |
| Focused: decision / allergen module | 18 | 0 | 0 | |
| Focused: allergen + catalogue suites | 238 | 0 | 0 | (unchanged by the fix; the new test proves the fixed path) |

## 5. Backups (created before the changes; verified)

| Backup | Files | Mismatches | Bundle |
|---|---|---|---|
| `DMS_backups\2026-12-28_70pct_eng_ml` | 529 | 0 | OK |
| `DMS_backups\2026-12-28_70pct_eng_gmp_backend` | 603 | 0 | OK |

## 6. Score after the campaign

| E component | Weight | Before | Now | Evidence |
|---|---|---|---|---|
| Catalogue / allergen / template / policy / category machinery | 16 | 99% | 100% | fix 1 + recording integrity (fix 2) |
| Security, authorization, concurrency | 6 | 99% | 100% | approval integrity: registered approver, evidence, dates, no duplicates |
| Production engineering | 8 | 80% | 82% | deployable index file with guard |
| other 8 components | 70 | unchanged | unchanged | blocked |
| **E total** | 100 | 86.53 | **86.91** | |

**Overall = 0.5 × 86.9 + 0.3 × 2.1 + 0.2 × 16.7 = 43.45 + 0.63 + 3.34 = 47.4%.**

## 7. Remaining decisions (exact; documents ready)

1. **GOV-1 / GOV-2** (project lead + doctor): `GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md` §2–3.
2. **Doctor:** groups B, C, E, D via `GMP_DOCTOR_QUICK_DECISION_FORM.md` (+ the package tables). With (1), activated: **76.2%**.
3. **PL-01 / PL-02 / PL-05 / PL-09:** `GMP_SYSTEM_BACKEND_AUTHORIZATION_PACKAGE.md`. Unblocks the remaining E components.
4. **PL-04 / PL-10:** `GMP_STAGING_INFRASTRUCTURE_DECISION.md`. Unblocks 6 checklist items.
