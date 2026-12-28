# GMP — Final Completion Audit and Closure Plan

**Date:** 27 December 2026 · **Type:** audit and planning only · **Status:** waiting for Rand's review

No source code, configuration, database record, clinical data or earlier report was changed. Nothing was approved,
committed, pushed or deployed. This is the only new file.

**Scope.** GMP (Generate My Plan) means the personalised multi-day **meal-plan** generator:
- the ML library `dms_ml.meal_plan`;
- the GMP Backend;
- the GMP screens of the patient app;
- the GMP-related APIs of the System Backend.

**Out of scope (DMS, not GMP):** DMS glucose forecasting (`backend/app/services/glucose_forecast`, `/api/v1/glucose_forecast`), DMS Phase 5.5, meal photo analysis and the other DMS features. GMP stays a separate backend and talks to the System Backend only through its APIs.

---

## 1. Executive summary

- **The engineering of GMP is largely built and tested, but it lives only in three uncommitted candidate copies.** The canonical repositories (the "active" ones) do not contain Phase 3, meal replacement or the readiness work.
- **No clinical decision has been made yet.** No food, template or policy setting is approved, and no category rule is decided. The allergen methods and the governance items (reviewer registration, single-doctor target approval) are also open. Every decision package is prepared.
- **Production does not exist yet:** no deployment configuration, monitoring, rate limiting or staging environment, and no glucose-event ingestion (that one needs an approved classifier first).
- **The engine is safe by construction today:** production refuses every plan until the approvals exist.

| Measurement | Result | Section |
|---|---|---|
| Engineering completion (incl. consolidation and production engineering) | **about 77%** | 10.1 |
| Clinical and governance completion (decisions actually made) | **about 2%** (1 of 8 decision groups partly decided); decision packages prepared: 7 of 8 groups | 10.2 |
| Production readiness | **0 of 6 hard gates; 2 of 15 production checklist items done (13%)** | 10.3 |

The engineering figure is lower than the "about 90%" in the workstreams report. That figure covered only the GMP functional components; this audit also counts the consolidation of the candidates and the production engineering (sections 3A and 3E), as this audit requires.

---

## 2. Verified repository state (read with `git --no-optional-locks`, 27 Dec 2026)

| Repository / copy | Location | Branch @ HEAD (last commit) | Working tree | Role |
|---|---|---|---|---|
| ML (active) | `Downloads\diabetes_ml_dataset\diabetes_ml_dataset` | `ml-improvements` @ `59020ae` (2026-11-23) | 266 entries | canonical ML repo; **lacks** Phase 3, replacement and readiness work |
| GMP Backend (active) | `Documents\patient_interface` | `gmp-stage1-contracts` @ `c5a1ca9` (2026-11-19) | 93 entries | canonical GMP Backend repo; **lacks** Phase 3 config and replacement |
| System Backend (active) | `Documents\DMS_System_Backend` | `main` @ `efd1e25` (2026-12-10) | 110 entries | canonical DMS repo; **lacks** the shared-baseline merge, B1, Phase 2 dashboard and replacement UI |
| ML candidate | `Documents\GMP_ML_candidate` | copy of `ml-improvements` @ `59020ae` | 289 entries | Phase 3, replacement, readiness modules and data |
| GMP Backend candidate | `Documents\GMP_Backend_candidate` | copy of `gmp-stage1-contracts` @ `c5a1ca9` | 96 entries | Phase 3 config, replacement API |
| Shared baseline candidate | `Documents\DMS_shared_baseline_candidate` | `candidate/gmp-shared-baseline` @ `b1d2ee2` (GitHub main, 2026-12-26) | 130 entries | System Backend + doctor dashboard + **the patient app with the real GMP screens** |

All candidate work is **uncommitted**. Backups exist for every step (`Documents\DMS_backups\…`, latest `2026-12-27_pre_readiness_workstreams`, verified).

**Topology risk:**
- The patient app with the real GMP screens is in the shared candidate (GitHub main lineage).
- The GMP Backend candidate is a copy of `patient_interface`, which also contains an **older** Flutter app (`lib/next_plan.dart` there is a static demo).
- Two Flutter apps therefore exist; which one is canonical is a project-lead decision (PL-01).

**Test suites actually executed (most recent runs):**

| Suite | Where | Result | When | Notes |
|---|---|---|---|---|
| ML full | ML candidate (ML `.venv`) | 2,867 passed, 0 failed, 20 skipped | 27 Dec (after readiness work) | |
| GMP Backend full | Backend candidate + ML candidate | 1,762 passed, 0 failed, 102 skipped | 27 Dec | the 102 skips include the opt-in Firestore-emulator suite |
| GMP Firestore emulator | Backend | 100 passed | **18 Dec** | **not re-run** after Phase 3 / replacement (V-03) |
| Flutter full | shared candidate, Flutter 3.44.1 | 580 passed, 0 failed, 3 skipped (opt-in) | 27 Dec | |
| End-to-end, real HTTP | demo backend 127.0.0.1 | all replacement steps passed | 27 Dec | synthetic data, SQLite |
| System Backend | shared candidate | 1,360 passed, 8 skipped (emulator) | 27 Dec (Phase 2) | no System Backend code changed since |
| Doctor dashboard | shared candidate | npm 392 / 392, integration 11 / 11 | 27 Dec (Phase 2) | |
| Android | emulator only (no physical device) | 12 areas passed | **26 Dec** | **before** the replacement screen existed (V-01) |
| Active repositories | — | not run against the candidate work | — | the work is not in them |

---

## 3. Completed work with evidence (COMPLETED = implemented + tested; NOT production-ready)

| ID | Item | Evidence |
|---|---|---|
| C-01 | Meal-plan engine 1.3.0 (7/14/30/90 days, preservation, variety, backtracking, refusals) | ML suite; evaluation profiles |
| C-02 | Independent validator V01–V23 (own Fraction arithmetic) | `test_meal_plan_validator.py`, replacement tests |
| C-03 | Patient assessment, missing / invalid / unapproved data refusals | `test_meal_plan_generation.py`, backend assessment tests |
| C-04 | Allergen / restriction hard filter, fail-closed, every ingredient | ML tests; E2E milk-allergy refusal |
| C-05 | GMP Backend: Firebase token auth, service assertions, idempotency, CAS storage, history, holds, regeneration lifecycle | backend suite; Firestore emulator (18 Dec) |
| C-06 | System Backend bundle API, patient info, nutrition-target lifecycle (draft → pending → approved / rejected) | System Backend suite |
| C-07 | Patient app GMP screens (request, assessment, plan, history, hold, patient info, Arabic RTL) | Flutter suite; Android emulator 26 Dec |
| C-08 | Doctor dashboard clinical review page (targets, allergy / restriction review, measurements) | npm + integration tests |
| C-09 | Meal replacement (assess / options / confirm, 5-min binding, cross-category rules, V23, app screen) | 36 ML + 28 backend + 9 Flutter tests, E2E |
| C-10 | USDA Foundation source layer, value basis, D1/D3/D7 provenance, catalogue review / publish / independent checker | ML suite |
| C-11 | Allergen evidence model + 39-food candidate evidence; candidate catalogue + validator; template validation; policy proposal; category matrix | `test_readiness_workstreams.py` (34) |
| C-12 | Production-config loaders accept only pinned + registered inputs (catalogue, registry, policy, category rules) | `test_gmp_phase3_production_config.py`, replacement production test |
| C-13 | B1 FCM auto-init security fix (Android) | Flutter test + emulator evidence |
| C-14 | Firestore rules: clients cannot read / write GMP collections (no rule matches `gmp_*`; default deny) | rules suite 35 / 35 (Phase 2) + reading `firestore.rules` |

---

## 4. Every remaining task

Statuses: COMPLETED · IMPLEMENTATION REQUIRED (IMPL) · DOCTOR DECISION REQUIRED (DOC) · PROJECT LEAD DECISION REQUIRED (PL) · EXTERNAL DEPENDENCY (EXT) · VERIFICATION REQUIRED (VER) · BLOCKED.

Columns:
- **Engineering only?** = can the engineering team do it alone once authorized;
- **Approval** = whose approval is needed;
- **P** = priority (P1 critical path … P3).

### 4A. Engineering

| ID | Task | Status | Why | Component | Depends on | Exact action | Engineering only? | Approval | Acceptance / evidence | P |
|---|---|---|---|---|---|---|---|---|---|---|
| ENG-01 | Consolidate the three candidates into the canonical repositories (integration branches, no merge to main yet) | PL → then IMPL | All work exists only in uncommitted copies; every later change multiplies risk | ML, GMP Backend, System Backend / app | PL-01, PL-02 | Create integration branches from the active HEADs, apply candidate trees, review diffs, commit only when authorized | yes, after authorization | Project lead (commit / push) | All suites green in the canonical repos; candidate vs repo file hashes identical | P1 |
| ENG-02 | GMP hold read endpoint for doctors (`GET /gmp/clinician/patients/{uid}/hold`) + dashboard hold view and clear action | IMPL | The doctor cannot see or clear a hold from the dashboard (B-3); the dashboard shows "not available" | GMP Backend, dashboard | ENG-01 | Endpoint (linked-doctor check as in assessment-preview), dashboard UI wired to the existing `holds/clear` | yes | none | Backend + dashboard tests; a doctor clears a hold end-to-end | P1 |
| ENG-03 | Allergy / restriction **reject** API + dashboard action | IMPL | The doctor can mark an entry reviewed but not rejected (B-1) | System Backend, dashboard | ENG-01 | `POST …/allergies/reject` with reason, audit field; UI button | yes | none | Tests; rejected data reach GMP as not-confirmed (plan refused) | P2 |
| ENG-04 | Section history read API + dashboard view | IMPL | Doctors cannot see earlier versions (B-2); needed for an audit trail | System Backend, dashboard | ENG-01 | Read-only history endpoint over the existing versioned storage | yes | none | Tests | P2 |
| ENG-05 | Optional breakfast / lunch / dinner in System Backend target sets | BLOCKED (by GOV-05) → IMPL | GMP supports it; the System Backend still requires all three (`patient_info.py` line 145) | System Backend, dashboard | GOV-05 | Relax the validator per the decision; contract test with the GMP bundle | yes | Project lead decision | Tests; a target set without dinner produces a validated plan | P2 |
| ENG-06 | Glucose-event ingestion into GMP (`gmp_events.py` is NOT WIRED) | BLOCKED (by CLN-10) → IMPL | Readings stay "unclassified"; the critical-episode regeneration never triggers in reality | System Backend, GMP Backend | CLN-10, PL-05 | Ingestion point (backend reading endpoint or Cloud Function) calling the existing client with an approved classification | yes, after the decisions | Doctor (classifier), project lead (ingestion design) | Integration test: critical reading → episode → one regeneration → hold | P2 |
| ENG-07 | Expiry clean-up of replacement assessments | IMPL | `gmp_mealplan_replacement_assessments` records are never deleted (validity is enforced, storage grows) | GMP Backend, Firestore | ENG-01 | Firestore TTL policy on `expires_at` (or a periodic delete) + FIRESTORE.md entry | yes | none (infra change: project lead) | Emulator test; documented TTL | P3 |
| ENG-08 | Request rate limiting on the GMP endpoints (generation, assess, options) | IMPL | Assess and options run full-plan validations; nothing limits abuse | GMP Backend | ENG-01 | Per-user limits (middleware) with 429 answers | yes | Project lead (limits) | Tests for 429 and normal use | P3 |
| ENG-09 | Structured logging, metrics and alerting (refusal reasons, latency, storage failures) | IMPL | Only `logger.warning` today; no monitoring | GMP Backend | PRD-02 | Structured log fields (no patient data), metrics endpoint or platform metrics | yes | Project lead (platform) | Log / metric samples; no PHI in logs (test) | P2 |
| ENG-10 | Production-activation tooling: register reviewer, pin approved catalogue / registry / policy / rules (env + `PRODUCTION_*` registries) | BLOCKED (by GOV-01, CLN-01 … CLN-06) | The engine refuses production until registries are pinned | ML, GMP Backend | GOV-01, CLN-01 … CLN-06 | One-line registrations with hashes after approval; regression | yes, after approvals | Project lead | `production_engine_config()` returns all inputs; a real-data plan validates | P1 (on the critical path) |
| ENG-11 | Fill food reviews from approved allergen evidence (`proposed_allergen_values` → review lifecycle) | BLOCKED (by ALG-01, ALG-02, GOV-01) | Connects approved evidence to the published catalogue | ML | ALG decisions, GOV-01 | Script recording the doctor's decisions through `catalogue_review.transition` | yes | Doctor (decisions) | Publish + checker pass; allergic test patient gets a plan from approved foods | P1 |
| ENG-12 | Product-label data importer for processed foods | BLOCKED (by EXT-01, PL-04) | 15 processed foods can never be allergen-resolved without label data | ML | EXT-01 | Importer into `AllergenEvidence` with source `product-label` | yes | Project lead (source) | Tests; label evidence resolves groups; conflicts flagged | P2 |

### 4B. Clinical approval (all DOCTOR DECISION REQUIRED; none is a programming task)

| ID | Decision | Package | Depends on | Acceptance |
|---|---|---|---|---|
| CLN-01 | D1–D7 nutrition decisions (D4 / D6 / D7 project positions to confirm; D5 technical) | Doctor Approval Package A | — | Decisions recorded in the tracker, signed |
| CLN-02 | Food approval (39 foods): 18 value acceptances (D1 fallbacks), measurement basis confirmed, approval per food | Package B + Candidate Catalogue Report | CLN-01, GOV-01 | Approved reviews pass the checker |
| CLN-03 | Dietary attributes (vegetarian / vegan / gluten-free / lactose-free) for 39 foods: no source exists | Package B | CLN-02; EXT-01 for processed foods | Each attribute decided or left unknown (unknown = excluded for restricted patients) |
| CLN-04 | Template approval (19): 29 draft reference amounts, categories keep / remove, approval | Package C + Templates & Policy Review | CLN-02 | Approved definitions publish; checker passes |
| CLN-05 | Generation policy P01–P19, P22; confirm P20–P21 | Package D + Policy Review | — | Proposal fully decided and approved; `to_generation_policy` succeeds |
| CLN-06 | Category matrix: 30 cross-category cells (optional; undecided = refused, safe) | Category Rule Matrix | CLN-04 | Approved matrix → rule set pinned (or explicitly "none") |
| CLN-07 | Fibre: confirm D6 (no separate target) | Package A (D6) | — | Recorded |
| CLN-08 | Patient targets: per-patient energy / carbohydrate ranges entered and approved (D2 / D4) | System Backend workflow | GOV-02 | First approved target set for a real patient |
| CLN-09 | Condition and medication rules (P14–P17) | Package D | — | Recorded |
| CLN-10 | Glucose: approved classification of readings (normal / controlled / critical) and whether controlled abnormal readings ever update plans (`CONTROLLED_UPDATE_RULE` = None, adjustment registry empty) | not yet packaged (new) | — | Written rule set; then ENG-06 |

### 4C. Allergen readiness

| ID | Item | Status | Notes |
|---|---|---|---|
| ALG-00 | 39-food candidate evidence: 15 present, 531 unknown, 0 absent, 0 conflicts | COMPLETED (candidate) | `gmp_allergen_evidence_candidate_v1.json` |
| ALG-01 | AL-0: accept the USDA documented identity as a source for absence statements | DOC | |
| ALG-02 | AL-1 / AL-2: approve or reject the two absence methods | DOC | if approved, 16 fresh-produce foods are fully resolved |
| ALG-03 | AL-3: cross-contact rule for raw / dry commodities (eggs, fish, nuts, grains, pulses) | DOC | without it these 8 foods keep unknown groups |
| ALG-04 | AL-5: confirm the 15 presence statements | DOC | |
| ALG-05 | Label data for the 15 processed foods | EXT (EXT-01) + PL (PL-04) | |
| ALG-06 | Which foods are usable for allergic patients | BLOCKED | Today 0 of 39; best case after ALG-01 + ALG-02: 16 (fresh produce); with ALG-03: up to 24; processed foods need ALG-05 |

### 4D. Governance

| ID | Item | Status | Action |
|---|---|---|---|
| GOV-01 | Doctor's reviewer identifier (G1) + reviewer-list registration (G2) | PL + DOC | Obtain the identifier privately; authorize the one-line change; then IMPL |
| GOV-02 | Single-doctor self-approval of nutrition targets (G4) | PL | Decide whether to allow it (it changes `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL` / approver uids); today no target can be approved |
| GOV-03 | Audit requirements: who approved what, when, retention (food / template decisions already record decided_by / at; targets record approver) | PL | Confirm that the existing records are sufficient, or specify more |
| GOV-04 | Authorization model for the doctor dashboard (single doctor, linked-patient checks exist) | COMPLETED / VER | Verified in Phase 2 integration tests; re-verify on staging (V-04) |
| GOV-05 | Optional main meals (G5) | PL | Unblocks ENG-05 |
| GOV-06 | Bahrain food tables (G6): excluded until written Ministry permission | decided (excluded) | Revisit only with permission (EXT-02) |

### 4E. Production readiness

| ID | Item | Status | Notes |
|---|---|---|---|
| PRD-01 | Production configuration (env: Firebase project, service secret, pinned paths / hashes, CORS) | IMPL (documented, no production values) | after ENG-10 |
| PRD-02 | Hosting / deployment of the GMP Backend (none exists: no Dockerfile, no service definition) | PL → IMPL | choose a platform (PL-03) |
| PRD-03 | Database: Firestore indexes (documented in FIRESTORE.md, **not deployed**); no migrations (schemaless); new assessment collection undocumented | IMPL + VER | deploy indexes to a staging project |
| PRD-04 | API communication GMP ↔ System Backend | COMPLETED (harness, 15/15) / VER on staging | |
| PRD-05 | Logging and monitoring | IMPL (ENG-09) | |
| PRD-06 | Security checks: token verification, service assertions, CORS, no PHI in logs, dependency audit, penetration-style review | VER | code-level tests exist; no security review on deployed infrastructure |
| PRD-07 | Backup and recovery for production Firestore (point-in-time recovery / scheduled exports) | PL + EXT | outside the code |
| PRD-08 | Realistic end-to-end on staging (real Firebase auth emulator or staging project, System Backend + GMP Backend + app + dashboard) | VER (V-02) | only demo / harness so far |
| PRD-09 | Android verification of the replacement screen (+ physical device) | VER (V-01) | emulator only so far; no physical device available |
| PRD-10 | Firestore-emulator re-run of the GMP suite (incl. replacement collections) | VER (V-03) | last run 18 Dec |
| PRD-11 | Load / latency check of assess and options (each runs whole-plan validations; 90-day plans) | VER | not measured |
| PRD-12 | Rate limiting | IMPL (ENG-08) | |
| PRD-13 | Data-protection review (patient data handling, consent, retention) | PL | |
| PRD-14 | Release process (version pins of engine / catalogue hashes, rollback) | PL + IMPL | |
| PRD-15 | Production engine refuses unapproved inputs | COMPLETED | C-12 |

---

## 5. Clinical decisions required from the doctor (summary)

| Group | Items |
|---|---|
| Nutrition decisions | D1–D7 (CLN-01, CLN-07) |
| Foods | 39 approvals, 18 value acceptances, dietary attributes (CLN-02, CLN-03) |
| Allergens | AL-0, AL-1, AL-2, AL-3, AL-5 (ALG-01 … ALG-04) |
| Templates | 19 approvals, 29 reference amounts, categories (CLN-04) |
| Policy | P01–P19, P22; confirm P20–P21 (CLN-05, CLN-09) |
| Category matrix | 30 cells, optional (CLN-06) |
| Glucose | reading classification and update rules (CLN-10, new) |
| Per patient | targets (CLN-08), after GOV-02 |

---

## 6. Project-lead decisions required

| ID | Decision |
|---|---|
| PL-01 | Canonical repository layout: which Flutter app ships (the shared candidate's GMP screens vs `patient_interface/lib`); where the GMP Backend lives |
| PL-02 | Authorization to commit the candidate work to integration branches (and later to push / merge) |
| PL-03 | Hosting platform for the GMP Backend; staging environment |
| PL-04 | Source of product-label data (manual label capture vs a licensed dataset) |
| PL-05 | Glucose ingestion design (backend reading endpoint vs Cloud Function) |
| PL-06 | Governance G1, G2, G4, G5 (with the doctor where clinical) |
| PL-07 | Data protection, backup / recovery, release and rollback policy |

---

## 7. External dependencies

| ID | Dependency | For |
|---|---|---|
| EXT-01 | Product labels / manufacturer allergen and ingredient data for the 15 processed foods | ALG-05, ENG-12, CLN-03 |
| EXT-02 | Bahrain Ministry of Health written permission (only if Bahrain tables are wanted) | GOV-06 |
| EXT-03 | Production / staging Firebase project access and credentials (never used so far; `dmsa-d5604` untouched) | PRD-01, PRD-07, PRD-08 |
| EXT-04 | A physical Android device | PRD-09 |
| EXT-05 | The doctor's availability for the review sessions | all DOC items |

---

## 8. Dependency-ordered execution roadmap

The clinical track (**T2**) is the critical path. The engineering tracks (**T1**, **T3**) can run in parallel without waiting for it, except where marked.

| Stage | Track | Tasks | Unblocks |
|---|---|---|---|
| 0 | Decisions to start | PL-01, PL-02 (repository layout and commit authorization); GOV-01 (reviewer identifier) and GOV-02 (self-approval) | everything |
| 1 | T1 engineering (no clinical dependency) | ENG-01 consolidation → ENG-02 hold endpoint and UI, ENG-03, ENG-04, ENG-07, ENG-08, ENG-09; V-03 emulator re-run; PRD-09 Android | staging |
| 1 | T2 clinical, session 1 | CLN-01 (D1–D7), CLN-05 / CLN-09 (policy), ALG-01, ALG-02, ALG-04 | food approvals |
| 2 | T2 clinical, session 2 | CLN-02 (foods), CLN-03 (dietary), ALG-03 | templates |
| 2 | T3 production (parallel) | PL-03 hosting, PRD-01, PRD-03 indexes on staging, PRD-07 backups | staging |
| 3 | T2 clinical, session 3 | CLN-04 (templates), CLN-06 (matrix, optional), CLN-10 (glucose rules) | activation |
| 3 | T1 | ENG-11 (evidence → reviews), ENG-05 (after GOV-05), ENG-06 (after CLN-10, PL-05), ENG-12 (after EXT-01) | |
| 4 | Activation | ENG-10: pin approved catalogue / registry / policy / rules; register the reviewer | first real plan |
| 5 | Validation | PRD-08 staging end-to-end with a consenting test patient and an approved target set (CLN-08); PRD-06 security review; PRD-11 load check | release |
| 6 | Release | PRD-14 release process, monitoring live, go / no-go by the project lead and the doctor | production |

---

## 9. Testing and acceptance criteria (overall)

1. **Canonical repositories:** ML, GMP Backend, System Backend, dashboard and Flutter suites green **in the canonical repositories** (not only in the candidates), with the Firestore-emulator suites re-run.
2. **Approved inputs:** catalogue, registry and policy published from **approved** reviews; the independent checker returns no problems; the production config returns all inputs; hashes are recorded.
3. **Allergens:** an allergic test patient on staging receives a plan only from foods with approved allergen evidence; unknown or processed foods are excluded (V13 passes; refusal otherwise).
4. **Staging end-to-end:** target entry → approval → bundle → plan → replacement → glucose critical event → one regeneration → hold → doctor clears the hold, with real auth (emulator or staging project).
5. **Android:** a physical device covers plan, replacement, Arabic RTL and offline behaviour.
6. **Production basics:** monitoring shows refusals and errors without patient data; rate limits return 429; a backup restore is tested once.
7. **Sign-off:** written go / no-go by the doctor (clinical content) and the project lead (release).

---

## 10. Completion percentages (method and evidence)

### 10.1 Engineering completion: **about 77%**

Weighted components. The weights are my judgement, chosen before scoring. "Done" counts only implemented and tested work; untested or undeployed work scores lower.

| Component | Weight | Done | Points | Evidence / reason |
|---|---|---|---|---|
| Engine + validator | 14 | 100% | 14.0 | ML suite |
| GMP Backend core (API, lifecycle, storage, holds) | 12 | 100% | 12.0 | backend suite, emulator (18 Dec) |
| Meal replacement | 7 | 95% | 6.65 | tests + E2E; Android pending |
| System Backend integration | 9 | 85% | 7.65 | B/L/D mandatory; glucose ingestion not wired; history / reject APIs missing |
| Patient app | 8 | 95% | 7.6 | Flutter suite; Android replacement pending |
| Doctor dashboard | 8 | 70% | 5.6 | hold view / clear, reject, history missing |
| Catalogue / allergen / template / policy / category machinery | 16 | 95% | 15.2 | 34 + earlier tests; label importer impossible without a source |
| Security, authorization, concurrency | 6 | 90% | 5.4 | tests; no rate limiting |
| Consolidation into the canonical repositories | 8 | 0% | 0.0 | everything uncommitted in copies |
| Production engineering (deploy, monitoring, TTL, indexes) | 8 | 25% | 2.0 | loaders and docs only |
| Realistic end-to-end on real infrastructure | 4 | 30% | 1.2 | demo / harness / emulator only |
| **Total** | **100** | | **77.3** | |

### 10.2 Clinical and governance completion: **about 2%**

Eight decision groups, weighted equally; a group counts by the share of its decisions actually made by the responsible person.

| Group | Decided | Share |
|---|---|---|
| D1–D7 | 0 of 6 (D4 / D6 / D7 are project positions awaiting confirmation) | 0 |
| Foods | 0 of 39 | 0 |
| Allergen methods | 0 of 5 | 0 |
| Templates | 0 of 19 | 0 |
| Policy | 0 of 22 | 0 |
| Category matrix | 0 of 30 (optional) | 0 |
| Glucose rules | 0 of 2 | 0 |
| Governance G1–G6 | 1 of 6 (G6: Bahrain excluded) | 0.17 |

Result: 0.17 / 8 = **2%**.

Separately, the decision packages are **prepared for 7 of 8 groups** (glucose rules not yet packaged). Preparation is not completion.

### 10.3 Production readiness

- **Hard gates: 0 of 6** (approved catalogue, approved templates, approved policy, registered reviewer, the G4 target-approval decision, allergen data for allergic patients). No real patient can receive a plan.
- **Production checklist (PRD-01 … PRD-15): 2 of 15 completed (13%)**: PRD-04 (API communication, verified in the harness) and PRD-15 (refusal of unapproved inputs). PRD-06 (security) has code-level tests but stays VERIFICATION REQUIRED until reviewed on deployed infrastructure. The rest is implementation, verification or decisions.

None of these figures counts candidate data or documentation as approved functionality.

---

## 11. Recommended next task

**Two things in parallel:**

1. **Project lead: decide PL-01 and PL-02, then authorize ENG-01 (consolidation into integration branches).**
   - *Reason:* every remaining engineering task (ENG-02 … ENG-09, ENG-11) changes files that exist only in three uncommitted copies.
   - Two Flutter apps and two backend lineages make every further change riskier and every test result less meaningful until the work sits in the canonical repositories.
   - It depends on no clinical decision, and it is the largest unscored engineering item (8 points).

2. **Doctor and project lead: GOV-01 / GOV-02, then clinical session 1** (D1–D7, policy, allergen methods).
   - *Reason:* this is the critical path. No approval can be recorded in the system without a registered reviewer, and no real patient target can be approved without the self-approval decision.
   - The food, template and activation steps all wait for it.

Engineering can do (1) once authorized. (2) requires people, not code.
