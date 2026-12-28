# GMP Decision Workbook — every open decision in one format

**Date:** 27 December 2026 · **Status: CANDIDATE.** Prepared for the doctor and the project lead. No decision is
made, implied or recorded here. A prepared question is not an answer.

**How decisions are recorded:** in the existing tracker / packages, and then technically with
`dms_ml.meal_plan.review_decisions` (policy proposal and category matrix). Each change gets a new version and an
audit entry (who / when / old / new), and approval is a separate, explicit step. Food and template decisions go
through the existing `catalogue_review` lifecycle by the registered reviewer (GOV-1).

**Columns:** Question · Evidence · Options · Safety implication · Technical consequence · If no decision is made.

---

## A. Governance (project lead; needed before any clinical decision can be recorded in the system)

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| GOV-1 | Who is the registered reviewer, and may their identifier be added to `CATALOGUE_REVIEWERS`? | single-doctor system; reviewer list is empty (`catalogue_review.py`) | register the doctor's Firebase uid / another identifier | approvals become attributable to a named person | one-line registration (authorized change), then reviews can be approved | no food / template can ever be approved; production stays refused |
| GOV-2 | May the single doctor approve the nutrition targets they entered (self-approval)? | System Backend `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL = False`, approver list empty | allow self-approval (one doctor) / require a second approver / external approver | without a second person there is no four-eyes check | configuration change on the System Backend | no target set can be approved; no real patient can get a plan |
| GOV-3 | Audit-log retention and access | `gmp.audit` lines exist (pseudonymous ids) | retention period; who may read | traceability vs data minimisation | log-platform configuration | logs exist but retention is undefined |
| GOV-5 | Are breakfast / lunch / dinner optional in a target set? | GMP supports it; System Backend requires all three | keep required / allow optional | fewer main meals is a clinical choice per patient | System Backend validator change (ENG-05) | all three stay mandatory |

## B. Nutrition decisions (doctor) — Doctor Approval Package §A

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| D1 | Which USDA energy value may the catalogue use? | 95 foods with 208, 200 with 958, 80 with 957 | A 208→958→957 · B 208 only · C another order | B excludes most foods; A uses calculated Atwater values | A: none; B / C: small change | catalogue cannot be approved |
| D2 | Confirm targets are doctor-entered per patient | no target method approved (`APPROVED_METHODS` empty) | A confirm · needs discussion | GMP never invents targets | none | — |
| D3 | Carbohydrate basis (205, else 205.2) and negative published values | 10 foods publish negative values (never used) | A 205→205.2 · B 205 only; negative: keep unusable / reject | net carbohydrate not offered | B: small change | — |
| D4 | Confirm the carbohydrate-target project position | package §A D4 | confirm / discuss | — | none | — |
| D5 | Food weight basis | technical rule | no doctor decision | — | — | — |
| D6 | No separate fibre target | missing fibre never excludes a food | confirm / discuss | — | none | — |
| D7 | Value priority measured > calculated > estimated; estimated only after acceptance | no planning value is estimated today | confirm / discuss | estimated values never auto-approved | none | — |

## C. Food catalogue (doctor) — Candidate Catalogue Report, Package §B

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| FOOD-1 | Approve each of the 39 foods (incl. 18 energy-fallback acceptances) | candidate catalogue: 0 validation problems; 177 of 195 values reported; 18 missing (all fibre) | approve / reject / request changes per food | only approved foods reach plans | review lifecycle → publish → pin | no catalogue; production refused |
| FOOD-2 | Dietary attributes (vegetarian / vegan / gluten-free / lactose-free) | no source publishes them | decide per food / leave unknown | unknown = excluded for restricted patients | values into the food reviews | restricted patients get no plan |

## D. Allergens (doctor; AL-4 project lead) — Allergen Data Approval Package

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| AL-0 | May the documented identity of a USDA single-commodity record be a source for ABSENCE statements? | USDA publishes no allergen data | accept / reject | basis of every "does not contain" | source approval in the evidence set | 0 foods usable for allergic patients |
| AL-1 | Approve `single-commodity-absence-v1` (fresh produce, absence incl. cross-contact) | 16 fresh-produce foods; preview: 16 become fully resolved | approve / reject | cross-contact judged negligible for fresh produce | method approval → evidence effective | allergic patients stay without plans |
| AL-2 | Approve `single-commodity-absence-no-cross-contact-v1` (raw / dry commodities) | 8 foods; groups stay unknown without AL-3 | approve / reject | absence only as an ingredient | method approval | — |
| AL-3 | A cross-contact rule for eggs / fish / nuts / dry grains and pulses? | known concerns (e.g. pulses and gluten) | none proposed | decisive for those 8 foods | new method if wanted | those 8 stay unknown |
| AL-4 | Source of product-label data for 15 processed foods (project lead) | label importer ready (`allergen_label_import.py`) | manual capture / licensed dataset | only real labels may be used | capture → import → review | 15 processed foods stay blocked for allergic patients |
| AL-5 | Confirm the 15 presence statements | evidence file | confirm / correct | presence can only exclude foods | none | presence stays effective as candidate (fail-safe) |

## E. Templates and policy (doctor) — Templates & Policy Review, Package §C / §D

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| TPL-1 | Approve each of the 19 templates (29 draft reference amounts, categories) | validation: 0 problems; coverage 5 / 7 / 7 / 7 | approve / reject / change per template | reference amounts are scaled per patient within P01–P04 | publish → pin registry | no registry; production refused |
| POL-1 | P01–P19, P22 (portion limits, variety, preservation, eligibility, conditions, medications, disclaimer); confirm P20–P21 | proposal: all clinical values empty | values per setting | portion limits bound every portion | `review_decisions.apply_policy_decisions` → approve → `to_generation_policy` → register | no policy; production refused |

## F. Category matrix (doctor; optional) — Category Rule Matrix

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| CAT-1 | For each of 30 cross-category cells: permit / prohibit / leave undecided | 6 snack↔snack cells marked high priority | per cell | a permitted cell lets a patient pick a meal of another category (all other checks still apply) | `apply_matrix_decisions` → approve → `rule_set_from_matrix` → pin | every cross-category replacement refused (safe) |

## G. Glucose (doctor; GL-5 / GL-7 project lead) — Glucose Classification Review Package

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| GL-1 | Classification method (normal / controlled / critical) | GMP never classifies; System Backend sends "unclassified" | not proposed | determines when plans regenerate / pause | classifier + ingestion (ENG-06) | the critical workflow never triggers |
| GL-2 | Maximum age of a reading | — | not proposed | stale readings | classifier input | — |
| GL-3 | Should controlled-abnormal readings update plans? | `CONTROLLED_UPDATE_RULE = None` | no (current) / a rule | — | rule registration | plans unchanged (current) |
| GL-4 | Glucose-based meal adjustments? | `APPROVED_ADJUSTMENT_RULES` empty | none (current) / rules | — | rule registration | none (current) |
| GL-6 | What a hold clearance must document | free-text reference required today | format | traceability | none | free text stays |

## H. Per patient (doctor, after GOV-2)

| ID | Question | Evidence | Options | Safety implication | Technical consequence | If no decision |
|---|---|---|---|---|---|---|
| TGT-1 | Approve each real patient's energy / carbohydrate target set | System Backend target workflow (draft → pending → approved) | approve / reject per patient | the plan follows these targets exactly | none | that patient gets no plan |

---

**Score effect (for planning only).** Under the fixed model, each of the 8 clinical / governance groups (D1–D7,
foods, allergen methods, templates, policy, category matrix, glucose rules, governance) is worth 30 / 8 = 3.75
overall points when fully decided. Prepared packages count 0.
