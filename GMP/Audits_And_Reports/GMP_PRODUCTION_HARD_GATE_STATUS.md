# GMP — Production Hard Gate Status

Date: 2026-12-28. A gate stays BLOCKED until its prerequisites actually exist; a document never opens a gate.

## 1. The six scored hard gates (definition: `GMP_FINAL_COMPLETION_AUDIT.md` §10.3)

| Gate | Status | Evidence | Owner | Exact next action |
|---|---|---|---|---|
| HG-1 Approved food catalogue | **BLOCKED** | 39 candidate foods, all `not_approved`, never production-usable. Preflight: catalogue "not pinned". | Doctor (B + C), after GOV-1 | Doctor answers B-1…B-7 and C-1…C-3; reviewer records the reviews; engineering builds, registers and pins the production catalogue |
| HG-2 Approved meal templates | **BLOCKED** | 19 templates `not_approved`; 29 draft amounts | Doctor (E-1) | Template decisions → registry version → registration → pin |
| HG-3 Approved generation policy | **BLOCKED** | 20 of 22 items empty; status `candidate` | Doctor (E-2) | `apply_review_decisions.py policy … --write`, then `approve_document`, registration, pin |
| HG-4 Registered reviewer | **BLOCKED** | `CATALOGUE_REVIEWERS = {}`; `GMP_NUTRITION_TARGET_APPROVER_UIDS = []` | Project lead (GOV-1) | Register the identifier (configuration change with reference) |
| HG-5 Target-approval decision (G4 / GOV-2) | **BLOCKED** | `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL = False`, no approver | Project lead + doctor | Decide self-approval or name a second approver |
| HG-6 Allergen data for allergic patients | **BLOCKED** | 0 effective absence statements; milk-allergic synthetic patient refused at all lengths (2026-12-28) | Doctor (D), project lead (AL-4) | D-0, D-1, D-2 (+ D-3 / D-5); labels for 15 processed foods |

**Hard gates: 0 / 6.**

## 2. Further readiness items (not separate gates in the scoring model; tracked in the PRD checklist)

| Item | Status | Evidence | Owner | Next action |
|---|---|---|---|---|
| Clinical decision approval (all groups) | blocked | 0.17 / 8 groups | Doctor | Decision package B, C, E, D |
| Approved nutrition targets (real patients) | blocked | Target workflow exists; no approver | Doctor after HG-4 / HG-5 | Approve per patient |
| Approved replacement policies (category matrix) | optional, blocked | No rule: cross-category refused | Doctor | CAT-1 |
| Production configuration (PRD-01) | blocked | Preflight exit 1 (4 errors) | Project lead | Staging values |
| Staging environment (PRD-02 / 08) | blocked | None exists | Project lead | `GMP_STAGING_INFRASTRUCTURE_DECISION.md` |
| API connectivity (PRD-04) | **done** (harness) | 15 / 15 | — | Re-verify on staging |
| Authentication | done in code | Firebase verification; service assertions; security contract tests | — | Re-verify on staging |
| Backup and recovery (PRD-07) | logical tool done; platform blocked | Tests on SQLite and emulator | Project lead | PITR / exports |
| Monitoring (PRD-05) | logs done; platform blocked | Pseudonymous logs | Project lead | Alerting tool |
| Operational readiness | documented | RUNBOOK, DEPLOYMENT, preflight, `gmp_verify.py` | — | Operator named (staging item 10) |

## 3. Effect on the production score

P = 0.5 × (gates open / 6) + 0.5 × (checklist done / 15) = 0.5 × 0 + 0.5 × 5/15 = **16.7%**.

Each opened gate adds 8.3 points of P (1.67 overall points). Each checklist item adds 3.3 points of P (0.67 overall).
