# GMP — 75% Milestone Campaign: Final Report

Date: 2026-12-28.

**Result:** every decision package needed for the 75% milestone is ready for the doctor and the project lead. The verified score is still **47.2%**, because no decision has been received. With the exact scoring definitions, the doctor's groups B + C + E + D plus GOV-1 / GOV-2 reach **76.2%** once activated. No staging and no integration are needed for that.

## 1. Deliverables (all in `Documents\GMP_audits\`)

| # | Document | Content |
|---|---|---|
| 1 | `GMP_DOCTOR_DECISION_PACKAGE_B_C_E_D.md` | Plain-language package, all tables generated from the actual data files:<br>• **B** — 6 answerable questions with the workbook's options;<br>• **C** — all 39 foods: values per 100 g with measured / calculated marks, missing values, allergens, approve / reject / correct;<br>• **E** — 19 meals with foods and reference amounts (29 drafts marked) and 22 policy settings;<br>• **D** — 3 methods, 39 foods' allergen status, 5 questions. |
| 2 | `GMP_DOCTOR_QUICK_DECISION_FORM.md` | The four groups' questions only, with answer, comment, evidence, date, reviewer identity and signature fields (empty) |
| 3 | `GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md` | Where authority lives (verified in code); GOV-1 proposal; GOV-2 ten-step lifecycle with enforcement per step; dry-run evidence; the remaining governance items |
| 4 | `GMP_SYSTEM_BACKEND_AUTHORIZATION_PACKAGE.md` | PL-01 (exact fetch, what it changes, protection, an offline alternative); PL-02 options A / B / C compared, recommendation A; PL-09 application and rollback |
| 5 | `GMP_STAGING_INFRASTRUCTURE_DECISION.md` | Requirements from the code; 4 hosting options; the 11 items the project lead must provide; no cost claims (no pricing evidence gathered) |
| 6 | `GMP_75_PERCENT_MILESTONE_CALCULATION.md` | The original rules; 11 scenarios; the earnable vs mathematical score; the corrected group mapping |
| 7 | `GMP_PRODUCTION_HARD_GATE_STATUS.md` | 6 scored gates, all BLOCKED, with owner and next action; further readiness items |
| 8 | this report | |
| 9 | `GMP_75_PERCENT_NEXT_ACTIONS.md` | Ranked actions with score effects (sum: 47.2 + 29.0 = 76.2) |

## 2. Findings that change earlier statements

1. **Scoring groups.** The scoring model's 8 groups are:
   - D1–D7;
   - Foods;
   - Allergen methods;
   - Templates;
   - Policy;
   - Category matrix;
   - Glucose rules;
   - Governance.

   The doctor's E covers two of them, so B + C + E + D = **five** scoring groups. The earlier "about 4 groups plus staging and integration" path was an approximation. The verified shortest path needs **no** staging or integration. A correction note was added to `GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md`.
2. **The 60.6% ceiling is correct for "no decision of any kind".** With project-lead governance decisions but no doctor, the maximum is 64.2%.
3. **The food data in numbers:**
   - 177 reported values: 62 measured, 115 calculated, **none estimated**;
   - 18 missing values, all fibre;
   - 18 energy values from an alternative USDA figure, awaiting acceptance;
   - **29** template reference amounts are drafts.
4. **Allergen coverage:**
   - 16 foods could be resolved by method AL-1, 8 by AL-2 (ingredient only), and 15 processed foods need real labels (AL-4);
   - 15 presence statements are already effective.

## 3. Engineering change (approval integrity)

**A genuine defect, fixed:**
- **Before:** the policy / matrix decision recorder and `approve_document` accepted any non-`test-` name for production documents. A made-up name could record and approve a production policy.
- **Now:** they require a reviewer registered in `CATALOGUE_REVIEWERS`, the same registry as the food reviews (empty, so every real decision is refused until GOV-1), and an approval needs a written reference.

| | |
|---|---|
| Files (ML, uncommitted) | `dms_ml/meal_plan/review_decisions.py`, `tests/test_allergen_labels_and_decisions.py` (synthetic registry fixture for the existing tests + 2 new tests) |
| Backup before the change | `DMS_backups\2026-12-28_75pct_milestone_ml` (529 files, 0 mismatches, bundle OK) |
| Focused tests | 12 / 12 |
| Live dry run | The real CLI with the real empty registry: refused "not registered", exit 1, no output file, source file byte-identical |
| Other callers | None in the ML or GMP Backend code |
| Full ML suite | **2,895 passed, 0 failed, 20 skipped** (previous 2,893; +2 new tests), 12 min 36 s |

No other engineering was done, by design: the campaign's subject was the decisions.

## 4. State and safety

- **No PL-09 patch was applied; nothing was fetched, committed, pushed or deployed.** The candidates, the System Backend and the GMP Backend are unchanged in this campaign.
- No approval was recorded. No reviewer was registered. No food, template, allergen method or policy was changed or activated.
- The PC was not shut down and nothing was scheduled.
- Every number in the packages was generated from the files:
  - `data/candidate_catalogue/gmp_candidate_catalogue_v1.json`;
  - `data/candidate_templates/gmp_template_validation_v1.json`;
  - `data/candidate_policy/gmp_policy_proposal_v1.json`;
  - `data/allergen_evidence/gmp_allergen_evidence_candidate_v1.json`.

  Two wording errors I found while checking (D4, AL-1) were corrected against the source documents.

## 5. Score

| | Now | After B + C + E + D + GOV-1 / 2, activated |
|---|---|---|
| E | 86.5 | 86.5 |
| C | 2.1 | 70.8 |
| P | 16.7 | 58.3 |
| **Overall** | **47.2%** | **76.2%** |

The next step belongs to the doctor and the project lead (`GMP_75_PERCENT_NEXT_ACTIONS.md`).
