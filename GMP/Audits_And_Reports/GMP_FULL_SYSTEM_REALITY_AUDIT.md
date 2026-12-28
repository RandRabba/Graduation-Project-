# GMP — Full-System Reality Audit

Date: 2026-12-28. **Audit only:** no project file was changed and nothing was committed, fetched or deployed.

Repositories (read only; states unchanged):
- ML `integration/gmp-phase3-replacement-readiness` @ `59020ae`;
- GMP Backend `integration/gmp-phase3-replacement` @ `c5a1ca9`;
- System Backend `main` @ `efd1e25`;
- 3 candidates.

Backups `2026-12-28_feature100_*`: verified 0 mismatches.

## 1. Executive verdict

**84.9% is not a trustworthy figure for the whole GMP system. A defensible figure today is about 61%.**

| Measure (section 7 rubric) | Value |
|---|---|
| **Overall GMP completion** | **60.9%** |
| Implementation (code exists and is tested, integrated or not) | 74.8% |
| Verified in real integration | 40.0% |
| Deployed / production | 0% |

**Why 84.9% was too high:**
- **It was scored on synthetic data.** The most important outcomes fail with the project's real data: **every patient with any allergy is refused at 7, 14, 30 and 90 days** with the real foods and meals, under every allergen setting (executed in this audit, section 8).
- **It left out requirements the system cannot meet today:**
  - real patient data arrive **without a doctor's review** (the System Backend marks patient-entered allergies and restrictions "unknown" by default, so every real patient is refused);
  - targets exist only if a doctor enters them, or if the not-yet-written protocol is released;
  - Arabic meal and food names (0 of 39 foods, 0 of 19 meals);
  - an adequate food and meal database;
  - deployment.
- **It gave high credit to inactive code:** the target calculator (75%) and the release mechanism (80%) cannot run until values exist.

## 2. Unified requirements checklist

**Status legend:**
- **INT** — works and is verified across components (API over HTTP, the real System Backend harness, or the app on the emulator);
- **ISO** — implemented and tested in isolation or with synthetic data only;
- **PART** — partly implemented, or implemented but the outcome is not achieved;
- **MISS** — not implemented.

**Priority:** C = critical, H = high, M = medium, L = low.

**Sources:**
- U = your messages (scope statements of 2026-12-28 and earlier campaign instructions);
- P10 = Phase 10A/10B reports;
- MR = meal-replacement specification;
- FC = food-catalogue phases.

| ID | Requirement | Source | Component | Status | Evidence | Remaining work | P |
|---|---|---|---|---|---|---|---|
| R01 | Generate complete plans for 7 / 14 / 30 / 90 days for a real patient | U | ML engine | ISO | `generator.py`; matrix (demo, HTTP, 3 patients × 4 lengths); release test with **synthetic** settings: 7–90 days OK without allergies | A real release (values) + real patient data | C |
| R02 | Refuse other durations | U | API | INT | API 422 for 5 / 365 (matrix) | — | L |
| R03 | Validate every plan independently (nutrition + safety) | U | ML validator | INT | `validator.py` 23 checks; caught a real defect today | — | C |
| R04 | Personal portion sizes within limits | U | ML engine | ISO | `portions.py`; synthetic limits only | 6 portion values (P01–P06) | H |
| R05 | Meal variety over the plan | U | ML engine | ISO | variety rule; synthetic values | P07, P08 | M |
| R06 | Generate for real patients **without any approval** | U (2026-12-28) | Backend | PART | release mechanism + E2E with a synthetic release (`test_gmp_released_configuration.py`) | No real release can be built (16 rule values + 3 choices missing) | C |
| R07 | Retrieve the patient's data from the System Backend via API | P10 | Integration | ISO | Real harness 15 / 15 **executed in this audit** against the local System Backend code. That code is uncommitted, on a base 37 commits behind upstream. | PL-01 / PL-02 integration | C |
| R08 | Use age, sex, height, weight, BMI | U | Nutrition | PART | `target_protocol.py` (calculator) | Inactive without a protocol | H |
| R09 | Use medications | U | Nutrition | PART | Only a gate (`medication_rule`: block / no rule); medications never change meals | Rule never specified (decision) | M |
| R10 | Use glucose readings / patterns | U | Backend | PART | Critical → one regeneration → pause, implemented and tested. **Readings arrive "unclassified"**, so it never triggers. Patterns are not used for meal choice. Clearing the pause needs a doctor (your earlier rule; conflicts with "no doctor"). | Classifier (System Backend); decision on patterns; conflict decision | H |
| R11 | Determine nutritional targets **without a doctor** | U (2026-12-28) | Nutrition | PART | Calculator built; System Backend targets can be created **only by a doctor** (`patient_info.py new_target_record(doctor_uid)`) | Protocol values; activity level not collected | C |
| R12 | Plans respect the targets | U | ML engine | INT | every generated day within targets (matrix, tests) | — | C |
| R13 | Missing values never become zero | U | Validation | INT | nutrient-honesty API tests; candidate validator | — | C |
| R14 | Value classification measured > calculated > estimated | U (D7) | Food data | INT | `nutrient_sources` in released foods; tests | — | M |
| R15 | A food database adequate for real patients | U, FC | Food data | PART | **39 generic USDA foods**: 11 vegetables, 6 fruits, 6 dairy / egg, 4 cereals, 3 legumes, 3 fish, 2 nuts, 2 poultry, 1 bread, 1 sauce. No local dishes. | Many more foods; local foods | C |
| R16 | Meal templates adequate for 90 days and for restricted / allergic patients | U, FC | Food data | PART | **19 meals** (5 breakfast, 7 lunch, 7 dinner, 7 snack options); 29 draft amounts | More meals; confirm amounts | C |
| R17 | Meal and food names in Arabic and English | U (Meal Catalog requirement) | Food data | MISS | 0 / 39 foods and 0 / 19 meals have Arabic names; the app UI is bilingual | Arabic names | H |
| R18 | Bahrain Food Composition Database as a source | U (earlier requirement) | Food data | MISS | Excluded until written permission (licence) | **Conflict:** your requirement vs licence (external) | M |
| R19 | A food known to contain the allergen is never offered | U | Safety | INT | tests, E2E, replacement | — | C |
| R20 | Unknown allergen information is never "safe" | U | Safety | INT | `allergen_verdict`; release never marks processed foods absent | — | C |
| R21 | **Allergic patients actually receive plans** | U | Safety | PART | Per-allergen rule works with synthetic data. **With the real data, 0 plans** for peanut / milk / gluten allergy at all lengths, under both absence settings (executed in this audit): almost every meal has a food whose status is unknown (bread, cheese, yogurt, sauces, chicken, tuna). | Allergen evidence or labels for those foods; more allergen-free meals | C |
| R22 | Dietary restrictions honoured, and restricted patients receive plans | U | Safety | PART | Per-restriction logic correct; **no food has restriction data**, so every restricted patient is refused | Restriction data per food | H |
| R23 | Patient-entered allergies / restrictions are usable **without a doctor's review** | U (2026-12-28) | Integration | MISS | System Backend `GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES = False` and `…RESTRICTIONS = False` (defaults): unreviewed entries are sent as "unknown", so **every real patient is refused** (also with "no allergies") | A System Backend configuration decision (DMS side; not changed) | C |
| R24 | Patient isolation and authentication | P10 | Backend | INT | security contract tests; real harness S07–S09 (tokens, service assertions) | — | C |
| R25 | Replace one meal safely; full re-validation; exactly one meal changes | MR | Backend | INT | HTTP E2E (2026-12-27), backend tests, Android emulator (2026-12-26, demo) | — | C |
| R26 | Concurrent requests: one winner, no corruption | MR | Backend | INT | load S3, HTTP E2E | — | H |
| R27 | Plan history, previous versions preserved | U | Backend | INT | API tests, E2E | — | H |
| R28 | GMP API endpoints | P10 | API | INT | 1,836 backend tests; HTTP E2E | — | C |
| R29 | Patient app shows plans and replacement | U | App | ISO | Canonical app screens; Flutter 588 tests; emulator run **against the demo backend** only. Not in the older active app; adoption pending (PL-05). The real Firebase sign-in → GMP path has never been run end-to-end. | App adoption; a real sign-in E2E | C |
| R30 | App handles "too many requests" | Engineering | App | PART | Patch tested, not applied | PL-09 | L |
| R31 | Persistent storage (Firestore) | P10 | Backend | ISO | 1,941 tests on the **emulator**; no real project | A staging project | C |
| R32 | Backup / restore | Engineering | Ops | ISO | Tool tested on SQLite + emulator | Platform backups | M |
| R33 | Deployment (hosting, URL, secrets) | U | Ops | MISS | none | Hosting decision | H |
| R34 | Logging / monitoring | Engineering | Ops | PART | Logs yes; monitoring no | Platform | M |
| R35 | Configuration checks | Engineering | Ops | INT | preflight (production run: refuses today, correctly) | — | L |
| R36 | Rate limiting | Engineering | Backend | INT | 429 + Retry-After over HTTP | — | M |
| R37 | Automated tests | Engineering | Testing | INT | ML 2,943 / 0 / 20; backend 1,836 / 0 / 128 (today) | — | H |
| R38 | End-to-end tests with real services | Engineering | Testing | PART | Real System Backend harness (local, in-memory); no staging; no real Firebase; no device | Staging E2E | H |

**Conflicts that must be resolved by you (not chosen here):**
1. **"No doctor" vs the glucose rule** you specified earlier: after a critical episode, generation pauses "pending doctor evaluation" and only a linked doctor can clear it (R10).
2. **"No doctor" vs the System Backend's data flow:** patient entries need a doctor review by default (R23), and targets are created only by doctors (R11).
3. **Bahrain food database** (your earlier requirement) vs its licence (R18).
4. **The doctor dashboard** (built in Phase 2 for target entry, reviews and holds): it is not in your current scope statement. Is it still part of GMP? Not scored here.

## 3. Comparison of the scores

| Score | Method | Value | Problem |
|---|---|---|---|
| 66% | 10 features, equal weight, my judgement per feature | 66.5 | No priority weighting; synthetic evidence; food-data adequacy, Arabic, deployment and System Backend doctor dependencies missing |
| 84.9% | 11 weighted features | 84.9 | Same omissions. It **credited inactive code** (target calculator 75, release mechanism 80) and **synthetic results** (allergies 90, although real data give 0 plans). Only one feature (restrictions) reflected a data gap. |
| **60.9%** | 38 requirements, fixed rubric, priority-weighted (section 7) | **60.9** | Every credit traced to evidence. Real-data outcomes are checked. |

**Why the number moved from 66 to 84.9:** real engineering was added (release mechanism, target calculator, per-allergen logic). But the model measured "is there code and a passing test", not "does the patient journey succeed with the real data and the real System Backend".

## 4. Requirements missing from the previous scoring models

- R15 / R16 / R17 adequacy of the food and meal data, and Arabic names (the largest hidden gap);
- R21 the real-data outcome for allergic patients;
- R23 System Backend doctor review of patient entries;
- R11 doctor-only target creation;
- R33 deployment;
- R38 real end-to-end;
- R10 glucose classification never delivered (counted, but as a GMP-internal 50%);
- R09 medications (never part of any score).

## 5. Implemented but not integrated

| Item | Where it stops |
|---|---|
| Release mechanism (R06) | No real release (values missing) |
| Target calculator (R08, R11) | No protocol |
| Per-allergen evaluation (R21) | Real data have too few "absent" foods |
| System Backend GMP data API (R07) | Uncommitted in the active System Backend, on an outdated base |
| Canonical app (R29) | Only in the candidate / monorepo working tree; demo backend only |
| App 429 and dashboard hold / history patches | Not applied |
| Firestore (R31) | Emulator only |

## 6. Documented but not implemented

- **Glucose-pattern-based meal adjustment:** documented as a decision (GL-3 / GL-4), not implemented; no rule exists.
- **Medication rules that change meals:** not implemented (only block / no rule).
- **Monitoring / alerting:** documented in `DEPLOYMENT.md`, no implementation.

## 7. Fixed scoring methodology (the definition of 100%)

- **Denominator:** the 38 requirements in section 2. They are fixed; a new requirement may be added only with a source and your agreement.
- **Weights:** critical 3, high 2, medium 1, low 0.5. Total 82.5.
- **Credit:**
  - **INT 1.0:** verified across components with the real System Backend / app / API, using the real data set where data matter;
  - **ISO 0.6:** implemented and tested, but only in isolation or on synthetic data;
  - **PART 0.3**;
  - **MISS 0**.
- **Critical patient-facing requirements** (R01, R06, R21, R25, R29) reach 1.0 only with real data and a real client.
- **No approval or governance item is a prerequisite** or part of the denominator.
- **100% means:** all 38 at INT, including R31 / R33 on real infrastructure.

| Area | Score |
|---|---|
| **Overall** | **60.9%** |
| GMP Backend (repository-owned requirements) | 76.9% |
| ML (meal-plan library: engine, validator, food tooling) | 58.8% |
| Nutritional engine | 56.0% |
| Food database | 28.0% |
| API / integration | 55.8% |
| Patient application | 55.7% |
| Validation and safety | 79.4% |
| Testing | 65.0% |
| Production readiness | 31.1% |
| Critical requirements verified in integration | 8 of 18 |

## 8. Evidence

**Executed in this audit:**
- **GMP ↔ System Backend harness: 15 passed / 0 failed** (real System Backend code, local in-memory store, random test secret; System Backend working tree byte-identical before and after).
- **Real-data feasibility** (scratch script, synthetic release settings; nothing saved):

  | Patient | Result |
  |---|---|
  | No allergy | 7 / 14 / 30 / 90 days OK |
  | Peanut, milk or gluten allergy | **refused at every length** under both `ingredient_level` and `ingredient_and_cross_contact` |

  Cause: for a milk allergy, every breakfast contains a food that is present or unknown.

**Earlier today (no change since):**
- ML 2,943 / 0 / 20;
- backend 1,836 / 0 / 128;
- generation matrix (demo).

**Earlier campaigns:**
- Firestore emulator 1,941 / 0 / 15;
- Flutter (patched copy) 588 / 0 / 4;
- dashboard 405 / 0;
- Android emulator replacement run (demo backend).

**Synthetic only:** every generation and replacement result. No real patient data.

**Not executable here:**
- a real Firebase / Firestore project;
- hosting;
- a physical device;
- the Android 429 check (launch permission).

## 9. Your decisions still required

1. **The three conflicts** in section 2: glucose-pause clearing, System Backend doctor review / targets, Bahrain database.
2. **The release:** 3 choices + 16 rule values (`GMP_FEATURE_COMPLETION_REPORT.md` §6).
3. **The target protocol:** equation, activity factor or collecting activity level, BMI bands, carbohydrate, meal split, tolerance, age range.
4. **Whether glucose patterns and medications should change meals** (no rule exists; nothing may be invented).
5. **Food scope:** which foods and dishes, local or Bahraini, and who provides Arabic names.
6. **PL-01 / PL-02 / PL-05 / PL-09 and hosting.**

## 10. Remaining technical work (after the decisions)

- Build the real release and pin it.
- Write and release the target protocol.
- **Expand the food and meal data:** more foods, allergen evidence or labels, restriction attributes, Arabic names, many more meals (especially breakfasts and allergen-free options).
- System Backend integration on the upstream base.
- Change the System Backend acceptance flags (DMS-side, needs your authorisation).
- App adoption plus a real sign-in end-to-end test.
- Apply the patches.
- Staging: Firestore, hosting, monitoring, backups; staging E2E.
- A glucose classifier, if wanted.

## 11. Prioritised roadmap

1. **Resolve the three conflicts** and the System Backend acceptance flags. Without this, every real patient is refused.
2. **Release values + target protocol.** R06, R11 and R08 then become testable with real data.
3. **Food and meal data expansion**: the largest real gap (R15–R17, R21, R22). It can be prepared in parallel.
4. Integration: PL-01 / PL-02, app adoption (PL-05) and patches (PL-09).
5. Staging and deployment (R31, R33, R34, R38).
6. Optional: glucose classifier and pattern rules (R10), medication rules (R09).

## 12. What could still lower the percentage

- **Narrow calculated targets** (± a few %) may make the 19 meals infeasible even without allergies. This is untested, because no protocol exists.
- **90-day variety** with real variety values and only 5 breakfasts may refuse.
- **Upstream System Backend changes** (37 commits) may break the GMP data API.
- **Real Firebase or Firestore behaviour** (indexes, latency, security rules) has never been exercised.
- **Arabic or local food requirements** turning out stricter than recorded.
- **New requirements** found in the System Backend or app that are not in this checklist (e.g. the doctor dashboard's role).
