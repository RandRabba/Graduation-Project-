# GMP — Clinical and Governance Decision Package (for the doctor and the project lead)

Date: 2026-12-28.

> **Correction (2026-12-28, later the same day):** the A–H grouping below is a presentation grouping for the doctor. It is **not** the scoring grouping. The scoring model's 8 groups are D1–D7, Foods, Allergen methods, Templates, Policy, Category matrix, Glucose rules and Governance G1–G6 (see `GMP_75_PERCENT_MILESTONE_CALCULATION.md`). In particular, E here contains two scoring groups, and H is not a scoring group. Also since then, policy / matrix decisions require the registered reviewer (`GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md`).

**Status of every group: UNREVIEWED.** No decision has been received, recorded or implied.

Allowed status values:
- UNREVIEWED;
- UNDER DISCUSSION;
- APPROVED;
- REJECTED;
- SUPERSEDED.

Only a real, documented decision by the authorised person changes a status. The detailed per-item questions, evidence and options are in `GMP_DECISION_WORKBOOK.md`. This package adds what each decision blocks, the safe default, and how it is recorded.

**Score effect (fixed model):** each group decided = 12.5 points of Clinical / governance = **3.75 overall points**.

**Design that stays as it is:** the doctor approves targets and general rules. There is **no per-meal or per-replacement doctor approval** unless an approved policy says so.

## How a decision is recorded (all groups)

1. The authorised person states the decision in writing: who, when, item IDs, value / option, any note.
2. The decision is entered:
   - **policy (POL) and category matrix (CAT):** `python scripts/apply_review_decisions.py policy|matrix <document> <decisions.json> --write <new-file>` in the ML repository. This gives a new version (e.g. 1.0.0 → 1.1.0) plus an audit file (old / new / who / when). It never overwrites, and refuses test identities.
   - **foods, templates, allergen methods:** the existing `catalogue_review` lifecycle, by the registered reviewer (needs GOV-1).
   - **patient targets:** the System Backend target workflow (draft → pending → approved).
3. **Approval is a separate explicit step** (`approve_document`). A recorded decision alone never activates anything.
4. Every change is reversible by a new version (SUPERSEDED). Old versions and audit entries are kept.

Tested 2026-12-28 with synthetic decisions: ML `tests/test_allergen_labels_and_decisions.py`, 10 / 10. The status stays `candidate`.

---

## Group A — Governance (GOV-1, GOV-2, GOV-3, GOV-5) · approver: project lead (GOV-2 together with the doctor)

| # | Item | Content |
|---|---|---|
| 1 | Decision | GOV-1: who the registered clinical reviewer is. GOV-2: may the single doctor approve the targets they entered? GOV-3: audit-log retention and access. GOV-5: may breakfast / lunch / dinner be optional? |
| 2 | Reason | No clinical decision can be recorded in the system without a registered reviewer |
| 3 | Current behaviour | Reviewer list empty. Self-approval off (`GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL = False`). Logs pseudonymous. All three main meals required. |
| 4 | Options | GOV-1: name + identifier / defer. GOV-2: allow / second approver. GOV-3: retention period + readers. GOV-5: keep required / allow optional. |
| 5 | Risks | Self-approval removes the second pair of eyes; long log retention raises privacy exposure |
| 6 | Safe default | Nothing can be approved; generation stays refused |
| 7 | Approver | Project lead (GOV-2 with the doctor) |
| 8 | Evidence | Written statement, reviewer identifier |
| 9 | Versioning | Reviewer registry entry with date |
| 10 | Audit | Decision document reference |
| 11 | Reversible | Yes (de-register / change setting) |
| 12 | Blocks | All of groups B–H, ENG-10 / 11 activation |

## Group B — Nutrition basis (D1–D7) · approver: doctor

| # | Item | Content |
|---|---|---|
| 1 | Decision | D1: energy value order (208 → 958 → 957, or 208 only). D3: carbohydrate basis. Confirm D2 (targets doctor-entered), D4, D6 (no separate fibre target), D7 (measured > calculated > estimated; estimated only after acceptance). D5 is technical, no decision. |
| 2 | Reason | Defines which published nutrient values may be used for planning |
| 3 | Current behaviour | Candidate uses D1-A; 18 energy fallbacks flagged `needs_acceptance`. A missing fibre value never excludes a meal. Missing values stay unknown (verified in ML and backend tests). |
| 4 | Options | See workbook §B per item |
| 5 | Risks | D1-B excludes most foods; D1-A relies on calculated Atwater values |
| 6 | Safe default | Catalogue stays unapproved, so no production plan |
| 7 | Approver | Doctor |
| 8 | Evidence | Doctor Approval Package §A |
| 9 | Versioning | Catalogue version bump |
| 10 | Audit | Food-review entries |
| 11 | Reversible | Yes (new catalogue version) |
| 12 | Blocks | FOOD-1 approval and the production catalogue (hard gate) |

## Group C — Food catalogue (FOOD-1, FOOD-2) · approver: doctor (registered reviewer)

| # | Item | Content |
|---|---|---|
| 1 | Decision | Approve / reject each of the 39 candidate foods (incl. the 18 energy-fallback acceptances). Dietary attributes per food. |
| 2 | Reason | Only approved foods may appear in a production plan |
| 3 | Current behaviour | 39 foods, `approval_status = not_approved`, never production-usable. Validation: 0 problems, including the 4 new consistency checks of 2026-12-28. |
| 4 | Options | Approve / reject / change per food. Attributes: decide or leave unknown. |
| 5 | Risks | An unknown attribute excludes the food for restricted patients (fail-safe) |
| 6 | Safe default | No food approved, so every production generation is refused |
| 7 | Approver | Registered reviewer (needs GOV-1) |
| 8 | Evidence | `GMP_CANDIDATE_CATALOGUE_REPORT.md`, review worksheet |
| 9 | Versioning | Catalogue SHA-256 pinned in `DMS_GMP_CATALOGUE_PATH` / `_SHA256` |
| 10 | Audit | `catalogue_review` lifecycle |
| 11 | Reversible | Yes (new version, re-pin) |
| 12 | Blocks | Hard gate "approved catalogue"; the demo-only allergy patient stays refused |

## Group D — Allergen evidence (AL-0 … AL-5) · approver: doctor (AL-4 project lead)

| # | Item | Content |
|---|---|---|
| 1 | Decision | AL-0: USDA single-commodity identity as an absence source. AL-1 / AL-2: approve the methods. AL-3: cross-contact rule. AL-4: label-data source for 15 processed foods. AL-5: confirm 15 presence statements. |
| 2 | Reason | An unknown allergen is never treated as safe, so allergic patients get no plan until absence is evidenced |
| 3 | Current behaviour | 0 foods with an effective absence. The milk-allergic demo patient is refused at 7 / 14 / 30 / 90 days (verified 2026-12-28). |
| 4 | Options | Approve / reject each method; label capture or a licensed dataset |
| 5 | Risks | Accepting absence without cross-contact evidence could miss traces |
| 6 | Safe default | Refusal for any patient with an allergy |
| 7 | Approver | Doctor; AL-4 project lead |
| 8 | Evidence | `GMP_ALLERGEN_DATA_APPROVAL_PACKAGE.md`; real product labels only |
| 9 | Versioning | Evidence-set version and SHA-256 |
| 10 | Audit | Method approval records |
| 11 | Reversible | Yes |
| 12 | Blocks | Hard gate "allergen data"; plans for allergic patients |

## Group E — Templates and generation policy (TPL-1, POL-1) · approver: doctor

| # | Item | Content |
|---|---|---|
| 1 | Decision | Approve each of 19 templates (29 draft reference amounts). Values for P01–P19 and P22; confirm P20–P21. |
| 2 | Reason | Portion limits, variety and eligibility are clinical choices |
| 3 | Current behaviour | Templates and policy are candidates; all clinical policy values are empty |
| 4 | Options | Per template / per setting |
| 5 | Risks | Wrong portion limits affect every plan |
| 6 | Safe default | `policy_not_approved`, `templates_not_approved`: generation refused |
| 7 | Approver | Doctor |
| 8 | Evidence | `GMP_TEMPLATES_AND_POLICY_REVIEW.md` |
| 9 | Versioning | Policy 1.0.0 → 1.x.0 via the CLI; registry SHA-256 |
| 10 | Audit | Audit file per decision batch |
| 11 | Reversible | Yes |
| 12 | Blocks | Hard gates "approved templates" and "approved policy" |

## Group F — Cross-category replacement matrix (CAT-1, optional) · approver: doctor

| # | Item | Content |
|---|---|---|
| 1 | Decision | Permit / prohibit / leave undecided for each of 30 cross-category cells (6 snack↔snack cells marked high priority) |
| 2 | Reason | Lets a patient swap e.g. a morning snack for an afternoon snack |
| 3 | Current behaviour | No rule, so every cross-category replacement is refused `category_rule_missing` (verified in E2E) |
| 4 | Options | Per cell |
| 5 | Risks | A permitted cell changes the meal structure of the day |
| 6 | Safe default | Same-category replacements only |
| 7 | Approver | Doctor |
| 8 | Evidence | `GMP_CATEGORY_RULE_MATRIX.md` |
| 9 | Versioning | Matrix 1.0.0 → 1.x.0 via the CLI |
| 10 | Audit | Audit file |
| 11 | Reversible | Yes |
| 12 | Blocks | Cross-category replacement only (no hard gate) |

## Group G — Glucose (GL-1, GL-2, GL-3, GL-4, GL-6) · approver: doctor (GL-5 / GL-7 project lead)

| # | Item | Content |
|---|---|---|
| 1 | Decision | Classification method (normal / controlled / critical); maximum reading age; whether controlled-abnormal readings update plans; glucose-based meal adjustments; what a hold clearance must document |
| 2 | Reason | Determines regeneration and suspension |
| 3 | Current behaviour | GMP never classifies by itself. Critical → exactly one regeneration, then a hold if still critical. A hold is cleared only by the linked doctor with a written reference (3–200 characters; a blank reference is now refused with 422, fixed 2026-12-28). |
| 4 | Options | Not proposed by engineering |
| 5 | Risks | Thresholds are clinical; none may be invented |
| 6 | Safe default | Readings arrive "unclassified"; controlled readings change nothing; no adjustments |
| 7 | Approver | Doctor |
| 8 | Evidence | `GMP_GLUCOSE_CLASSIFICATION_REVIEW_PACKAGE.md` |
| 9 | Versioning | Classifier / rule registration version |
| 10 | Audit | Rule registry |
| 11 | Reversible | Yes |
| 12 | Blocks | ENG-06 glucose ingestion |

## Group H — Per-patient targets (TGT-1) · approver: doctor (after GOV-2)

| # | Item | Content |
|---|---|---|
| 1 | Decision | Approve each real patient's energy / carbohydrate target set |
| 2 | Reason | The plan follows these targets; GMP never invents targets |
| 3 | Current behaviour | System Backend workflow draft → pending → approved. Only synthetic targets exist. |
| 4 | Options | Approve / reject per patient |
| 5 | Risks | — |
| 6 | Safe default | No approved target, so no plan |
| 7 | Approver | Doctor |
| 8 | Evidence | The target workflow |
| 9 | Versioning | Target-set versions |
| 10 | Audit | System Backend history |
| 11 | Reversible | Yes |
| 12 | Blocks | Any real patient's plan |

## Status register

| Group | Status | Recorded decision |
|---|---|---|
| A Governance | UNREVIEWED | none |
| B Nutrition basis | UNREVIEWED | none |
| C Food catalogue | UNREVIEWED | none |
| D Allergens | UNREVIEWED | none |
| E Templates / policy | UNREVIEWED | none |
| F Category matrix | UNREVIEWED | none |
| G Glucose | UNREVIEWED | none |
| H Patient targets | UNREVIEWED | none |

The earlier campaigns counted 0.17 of 8 groups (G6, the Bahrain exclusion, one governance item), which gives C = 2.1%. Unchanged.
