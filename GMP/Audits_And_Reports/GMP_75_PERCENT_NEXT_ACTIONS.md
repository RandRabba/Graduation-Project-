# GMP — Next Actions to the 75% Milestone

Date: 2026-12-28. Ranked by effect on the verified score (`GMP_75_PERCENT_MILESTONE_CALCULATION.md`). Every step needs a human decision.

| Rank | Who | Action | Document to use | What engineering does next | Score effect |
|---|---|---|---|---|---|
| 1 | Project lead + doctor | **GOV-1:** give the approver identifier and authorise its registration. **GOV-2:** self-approval rule. | `GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md` §2–3 | Add the entry to `CATALOGUE_REVIEWERS` (and the System Backend approver uid) as a reviewed configuration change; re-run the suites | Governance 1/6 → 4/6: +1.9 overall; HG-4 + HG-5 when active: +3.3 |
| 2 | Doctor | **Groups B and C:** nutrition basis (6 questions) and the 39 foods | `GMP_DOCTOR_DECISION_PACKAGE_B_C_E_D.md`, `GMP_DOCTOR_QUICK_DECISION_FORM.md` | Record the food reviews; build, register and pin the production catalogue; preflight | +7.5 (C) + 1.67 (HG-1) |
| 3 | Doctor | **Group E:** 19 meals (29 draft amounts) and 22 policy settings | same | `apply_review_decisions.py policy … --write`, `approve_document`, registry, pin | +7.5 (C) + 3.3 (HG-2, HG-3) |
| 4 | Doctor (+ project lead for AL-4) | **Group D:** allergen methods D-0 … D-5; label source for the 15 processed foods | same | Approve methods; import real labels only | +3.75 (C); + 1.67 (HG-6) once the processed foods are covered |
| — | | **After 1–4 and activation: 76.2% (77.8% with HG-6).** | | | |
| 5 | Project lead | **PL-01** fetch (or the local-object alternative), **PL-02** option A / B / C | `GMP_SYSTEM_BACKEND_AUTHORIZATION_PACKAGE.md` §2–3 | Backup → integration branch → DMS commit (3 files) → GMP → tests | E up to about +1.5 |
| 6 | Project lead | **PL-05** canonical app, **PL-09** apply the two patches | `GMP_PL05_PATIENT_APP_COMPARISON.md`, authorisation package §5 | `git apply` → app / dashboard suites → Android check | E about +1.2 |
| 7 | Project lead | **PL-04 / PL-10:** staging (11 items) | `GMP_STAGING_INFRASTRUCTURE_DECISION.md` §3 | Image, secrets, preflight exit 0, indexes, scheduler, backups, staging E2E | Up to 6 checklist items: +4 |
| 8 | Doctor | Remaining groups: category matrix, glucose rules | `GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md` F, G | Matrix CLI; rule registration | +3.75 each |
| 9 | User | Permission to launch the app on the emulator | — | Android 429 check | PRD-09 partial |

## What the engineering team needs to receive, literally

1. A filled `GMP_DOCTOR_QUICK_DECISION_FORM.md`, with the package tables ticked, signed and dated.
2. The project lead's written answers (filled lines) in:
   - `GMP_GOVERNANCE_APPROVAL_FRAMEWORK.md`;
   - `GMP_SYSTEM_BACKEND_AUTHORIZATION_PACKAGE.md`;
   - `GMP_STAGING_INFRASTRUCTURE_DECISION.md`.

Nothing is recorded or activated from a recommendation, a draft, or this list.
