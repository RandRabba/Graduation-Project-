# GMP Decision Register

**Date:** 27 December 2026 · Every open human decision, in one place. Nothing here is decided by the engineering team.
"Proceed?" says whether technical work can continue while the decision is open.

## Doctor (clinical)

| ID | Question | Why it matters | Evidence / package | Blocks | Proceed? |
|---|---|---|---|---|---|
| D1–D7 | Nutrition decisions (energy selection, targets, carbohydrate basis, D4 / D6 / D7 project positions; D5 technical) | value selection and target meaning for every plan | Doctor Approval Package §A | food approval | yes |
| FOOD-1 | Approve each of the 39 foods (incl. 18 energy-fallback acceptances) | only approved foods can be published | Candidate Catalogue Report, Package §B | catalogue activation | yes |
| FOOD-2 | Dietary attributes (vegetarian / vegan / gluten-free / lactose-free) per food; no source exists | restricted patients are excluded until decided (unknown = excluded) | Package §B | restricted patients | yes |
| AL-0 … AL-3, AL-5 | Allergen source and methods, cross-contact rule, confirmation of the 15 presence statements | allergic patients get no plan until decided | Allergen Data Approval Package | allergic patients | yes |
| TPL-1 | Approve each of the 19 templates (29 draft reference amounts, categories) | only approved templates can be used | Templates & Policy Review, Package §C | template activation | yes |
| POL-1 | P01–P19, P22; confirm P20–P21 | the engine refuses without an approved policy | Templates & Policy Review §2, Package §D | policy activation | yes |
| CAT-1 | 30 cross-category cells (optional; undecided = refused) | cross-category replacement stays refused | Category Rule Matrix | cross-category only | yes |
| GL-1 … GL-4, GL-6 | Glucose classification, stale readings, controlled-reading updates, adjustments, hold documentation | the critical-episode workflow never triggers for real patients | Glucose Classification Review Package | glucose ingestion | yes |
| TGT-1 | Per-patient targets (D2 / D4), after GOV-2 | no real patient can have a plan without approved targets | System Backend workflow | first real plan | yes |

## Project lead

| ID | Question | Why it matters | Blocks | Proceed? |
|---|---|---|---|---|
| GOV-1 | Doctor's reviewer identifier + reviewer-list registration (G1 / G2) | no approval can be recorded in the system | every activation | yes |
| GOV-2 | Single-doctor self-approval of targets (G4) | no target set can be approved | TGT-1 | yes |
| GOV-3 | Audit requirements (retention, who may see audit logs) | `gmp.audit` lines exist; retention not defined | production | yes |
| GOV-5 | Optional breakfast / lunch / dinner in System Backend target sets (G5) | GMP supports it; the System Backend refuses | ENG-05 | yes |
| PL-01 | Authorize `git fetch` of GitHub `main` into the System Backend and an integration branch on `b1d2ee2` | System Backend, dashboard and patient-app integration are blocked without it | S0–S5 | partly (preparation only) |
| PL-02 | Commit the 59 DMS (non-GMP) uncommitted files as separate commits, or leave them | keeps GMP and DMS apart | S1 | yes |
| PL-03 | BFCT database: keep untracked only, or also an ignore rule | licence | S1 | yes |
| PL-04 | Authorize commits of the integration branches (ML, GMP Backend) | the work is uncommitted | release | yes |
| PL-05 | AI chat tab of the older app: port or retire | the canonical app would drop it | app adoption | yes |
| PL-06 | Legacy DMS routes in the GMP Backend repo: keep or retire | duplicate functionality | — | yes |
| PL-07 | Firebase project for GMP and where its indexes live | indexes not deployed anywhere | staging | yes |
| PL-08 | Commit the 7.8 MB USDA source file or keep it outside git | repository size | commit | yes |
| PL-09 | Remotes for the ML and GMP Backend repos | backups are the only off-machine copy | — | yes |
| PL-10 | Hosting platform and staging environment | no deployment exists | deployment, staging E2E | yes |
| PL-11 | Product-label data source for 15 processed foods (AL-4) | processed foods stay blocked for allergic patients | ENG-12 data | yes (importer ready) |
| PL-12 | Glucose ingestion design (GL-5) | events never reach GMP | ENG-06 | yes |
| PL-13 | Data protection, backup / recovery, release / rollback policy | production | release | yes |
| PL-14 | Confirm the engineering rate limits (`generate 10 / assess 30 / confirm 10` per minute per user) | protection vs usability | production | yes |
