# GMP — Master Continuous Execution Campaign: Final Report

Date: 2026-12-28.

**Result: overall 47.2% (from 46.8%). The 80% target was not reached.** The remaining gap is held by clinical decisions, project-lead authorisations and infrastructure that this campaign cannot legitimately provide.

Companion documents in `Documents\GMP_audits\`:
- `GMP_MASTER_REPOSITORY_STATUS.md`
- `GMP_MASTER_TEST_EVIDENCE.md`
- `GMP_MASTER_INTEGRATION_READINESS.md`
- `GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md`
- `GMP_MASTER_PRODUCTION_READINESS.md`
- `GMP_MASTER_COMPLETION_SCORECARD.md`
- `GMP_MASTER_NEXT_ACTIONS.md`

## A. Work completed in this campaign

| # | Area | Work | Evidence |
|---|---|---|---|
| 1 | Backend security | **Defect found and fixed.** A doctor's hold clearance with a blank (whitespace-only) reference passed request validation and crashed at save time (HTTP 500). `HoldClearanceIn` now strips whitespace like the stored contract, so the answer is 422 and the hold is untouched. | `test_gmp_security_contract.py::test_the_linked_doctor_needs_a_real_written_reference[   ]`: failed before the fix, passes after |
| 2 | Backend security | Security contract tests (16):<br>• a patient can never clear a hold, not even their own;<br>• the reference is mandatory (blank, missing, too long);<br>• another patient cannot read or change active or superseded versions, or confirm on someone else's plan;<br>• auth errors never echo the token;<br>• odd time zones and exclusion lists never cause a 5xx. | 16 / 16 |
| 3 | Backup / recovery | Storage failure during export leaves no file; storage failure during restore is recovered by re-running it (no plan visible meanwhile); a restored store re-exports identical documents | `test_gmp_backup.py` 16 / 16, also on the Firestore emulator |
| 4 | Preflight | Detects a missing ML meal-plan library (error) and a leftover SQLite path next to Firestore credentials (warning) | `test_gmp_preflight.py` 23 / 23; real production-mode run: exit 1, 4 errors, no secrets |
| 5 | Nutrition honesty (cross-layer) | API test: a nutrient the catalogue does not report is never presented as an exact value. It appears as an open range (`exact: false`, `upper: null`) in stored plans, meal and day totals, and replacement items and totals. | `test_gmp_nutrient_honesty.py` 2 / 2 |
| 6 | Food data | The candidate-catalogue validator now also detects:<br>• alias / name collisions between foods;<br>• completeness summaries that do not describe their record;<br>• negative values;<br>• physically impossible macronutrient mass.<br>The real 39-food catalogue still validates with 0 problems. Nothing was approved. | ML `test_readiness_workstreams.py` 38 / 38 |
| 7 | Regression tooling | `tools\gmp_verify.py`:<br>• fingerprints all 6 repositories;<br>• flags any change to a candidate or protected repository, staged files and moved HEADs;<br>• re-hashes recent backups;<br>• lists affected suites;<br>• optionally runs suites against baseline counts.<br>No network, no Git writes. | self-test with a doctored baseline: detected, exit 1; final check: ok |
| 8 | Personalised generation | Matrix of 4 synthetic patients × 7 / 14 / 30 / 90 days through the real app | section E |
| 9 | Integration readiness | Upstream gap verified from local objects (ancestor; 37 commits; 242 files). Import graph recomputed and classified A / B / C / C2 / D / E. **Correction:** 27 router-only DMS files, not 20; the 3 direct DMS dependencies confirmed. | `GMP_MASTER_INTEGRATION_READINESS.md` |
| 10 | Clinical package | 8 groups × 12 fields, status vocabulary, recording procedure | `GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md` |

## B. Work verified (previously completed, re-tested)

- Backup consistency, all-or-nothing restore, and interrupted restore, on SQLite and the emulator.
- Rate limiting: 429 + Retry-After, per patient, exposed through CORS.
- Hold view / clear / history and doctor-link checks.
- Patient isolation; replacement safety (server recomputation, refusals, a new version, history).
- Refusal of unapproved inputs.
- The meal-plan library cannot import any glucose model: the architecture guard allows only the package, the standard library and pydantic. The DMS glucose models are outside GMP and are not used for plans.
- ML missing-value tests.
- Both v2 patches still reproduce their tested files exactly.

## C. Work not completed

| Item | Why |
|---|---|
| System Backend integration | PL-01 (fetch / upstream base) and PL-02 (DMS files) not authorised |
| Applying the app and dashboard patches | PL-09 not authorised; the app target also needs PL-05 |
| Android on-device 429 check | The launch command was refused by the session's permission system (not an Android problem); not bypassed |
| Container build | Docker is not installed on this PC (not installed by this campaign) |
| Staging / production | PL-04 / PL-10, EXT-03: no hosting, project, URL or secrets |
| Any clinical decision | None received; none fabricated |
| Glucose model clinical validation | Out of GMP scope; synthetic metrics are not clinical evidence and are not used by GMP |

## D. Repository changes

| Repository | Branch | HEAD start → end | New | Changed | Deleted | Backup |
|---|---|---|---|---|---|---|
| `Documents\patient_interface` | `integration/gmp-phase3-replacement` | `c5a1ca9` → `c5a1ca9` | `backend/tests/test_gmp_security_contract.py`, `backend/tests/test_gmp_nutrient_honesty.py` | `backend/app/routers/gmp_meal_plans.py`, `backend/app/gmp/meal_plans/preflight.py`, `backend/tests/test_gmp_backup.py`, `backend/tests/test_gmp_preflight.py` | none | `DMS_backups\2026-12-28_master_gmp_backend` (601 files, 0 mismatches, bundle OK) |
| `Downloads\…\diabetes_ml_dataset` | `integration/gmp-phase3-replacement-readiness` | `59020ae` → `59020ae` | — | `dms_ml/meal_plan/catalogue_candidate.py`, `tests/test_readiness_workstreams.py` | none | `DMS_backups\2026-12-28_master_ml` (529 files, 0 mismatches, bundle OK) |
| System Backend, 3 candidates | unchanged | unchanged | — | — | — | — |

All changes are uncommitted. Nothing is staged.

## E. Test evidence (summary; details in `GMP_MASTER_TEST_EVIDENCE.md`)

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| ML (full) | 2,893 | 0 | 20 |
| GMP Backend, SQLite | 1,828 | 0 | 128 |
| GMP Backend, Firestore emulator | 1,941 | 0 | 15 |
| Patched app copy (2026-12-27; inputs unchanged) | 588 | 0 | 4 |
| Patched dashboard copy (2026-12-27; inputs unchanged) | 405 | 0 | 0 |

**Generation matrix:**
- Patients A / B / C × 7 / 14 / 30 / 90 days: all 201 and validated; every day within the patient's own targets.
- Patient F (milk allergy): refused at all lengths (fail safe).
- Lengths 5 / 365: 422.
- History: 4 versions, 1 active.

## F. Clinical / governance

| Group | Status |
|---|---|
| A Governance (GOV-1 / 2 / 3 / 5) | UNREVIEWED |
| B Nutrition basis (D1–D7) | UNREVIEWED |
| C Food catalogue (FOOD-1 / 2) | UNREVIEWED |
| D Allergens (AL-0 … AL-5) | UNREVIEWED |
| E Templates / policy (TPL-1, POL-1) | UNREVIEWED |
| F Category matrix (CAT-1) | UNREVIEWED |
| G Glucose (GL-1 / 2 / 3 / 4 / 6) | UNREVIEWED |
| H Patient targets (TGT-1) | UNREVIEWED |

## G. Production

| Level | Status |
|---|---|
| Local readiness | Substantial and verified |
| Staging | None exists |
| Production deployment | None |

Checklist 5 / 15; hard gates 0 / 6.

## H. Completion

**Overall = 0.5 × 86.5 + 0.3 × 2.1 + 0.2 × 16.7 = 47.2%** (+0.4 pp).

80% needs, for example with E 95 and P 70, C ≥ 61.7%, i.e. 5 of the 8 decision groups. Without clinical decisions the maximum is 60.6%.

## I. Remaining blockers (genuine)

1. GOV-1 / GOV-2 and the doctor's decisions for groups B–H.
2. PL-01, PL-02, PL-05, PL-09.
3. PL-04 / PL-10 with a staging Firebase project, hosting, URLs and secrets.
4. Permission to launch the app on the emulator (Android check).
5. Docker on a build machine.

## J. Next actions (ranked)

See `GMP_MASTER_NEXT_ACTIONS.md`.

1. GOV-1 / GOV-2 *(project lead)*.
2. Doctor session for groups B + C *(doctor)*.
3. Group E *(doctor)*.
4. Group D + AL-4 *(doctor, project lead)*.
5. Groups H / G / F *(doctor)*.
6. PL-09 *(project lead)*.
7. PL-01 + PL-02 *(project lead)*.
8. PL-04 / PL-10 *(project lead)*.
9. Android launch permission *(user)*.
10. Docker *(project lead)*.

All require approval. The only approval-free work left is re-running `gmp_verify.py` after future changes.
