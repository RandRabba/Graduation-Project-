# GMP — Completion Scorecard (fixed 50 / 30 / 20 model)

Date: 2026-12-28. The weights, components and counting rules are unchanged from the earlier reports.

## Result

| | Previous (2026-12-27) | **Now** | Change |
|---|---|---|---|
| Engineering (E) | 85.7 | **86.5** | +0.8 |
| Clinical / governance (C) | 2.1 | **2.1** | 0 |
| Production (P) | 16.7 | **16.7** | 0 |
| **Overall** | 46.8% | **0.5 × 86.5 + 0.3 × 2.1 + 0.2 × 16.7 = 43.27 + 0.63 + 3.34 = 47.2%** | **+0.4 pp** |
| Gap to 80% | 33.2 pp | **32.8 pp** | |

**80% was NOT reached.**

## Engineering components (denominator 100 points)

| Component | Weight | Done | Points | Change and evidence |
|---|---|---|---|---|
| Engine + validator | 14 | 100% | 14.0 | — |
| GMP Backend core | 12 | 100% | 12.0 | — |
| Meal replacement | 7 | 97% | 6.79 | — (no physical device) |
| System Backend integration | 9 | 85% | 7.65 | blocked (PL-01 / PL-02); the graph was recomputed, not integrated |
| Patient app | 8 | 97% | 7.76 | patch not applied (PL-09) |
| Doctor dashboard | 8 | 75% | 6.0 | patch not applied (PL-09) |
| Catalogue / allergen / template / policy / category machinery | 16 | 99% | 15.84 | +1%: 4 new catalogue integrity checks with tests |
| Security, authorization, concurrency | 6 | 99% | 5.94 | +1%: security contract tests; **fixed** blank-reference 500 |
| Consolidation into the authoritative repos | 8 | 24% | 1.95 | — (blocked) |
| Production engineering | 8 | 80% | 6.4 | +5%: backup failure handling verified, preflight dependency / storage checks, repeatable verification tool |
| Realistic end-to-end | 4 | 55% | 2.2 | +5%: personalised generation matrix (4 patients × 4 lengths); no staging |
| **Total** | 100 | | **86.53** | |

## Clinical / governance (denominator 8 decision groups)

0.17 of 8 groups decided (the earlier G6 Bahrain exclusion, one governance item) gives **2.1%**. No decision was received in this campaign. Groups A–H: all UNREVIEWED (`GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md`).

## Production (0.5 × hard gates + 0.5 × checklist)

- Hard gates: 0 / 6 = 0%.
- Checklist: 5 / 15 = 33.3% (PRD-04, 10, 11, 12, 15).
- P = **16.7**.

Local work is not counted as staging or production (`GMP_MASTER_PRODUCTION_READINESS.md`).

## What could still move the score

| Kind | Items | Maximum effect |
|---|---|---|
| Autonomous (no approval) | Small further hardening | < +0.5 pp |
| Needs the project lead | PL-09 patches, PL-01 / PL-02 integration, PL-04 / PL-10 staging | about +1.2 + 1.5 + 3.3 pp |
| Needs the doctor (after GOV-1 / 2) | 8 decision groups, at 3.75 pp each, plus the hard gates they unlock (≈ 1.67 pp each) | up to +30 + 10 pp |

**80% is mathematically impossible without clinical decisions:** with C = 2.1 and the hard gates at 0, even E = 100 and the full checklist give 50 + 0.63 + 10 = 60.6%.
