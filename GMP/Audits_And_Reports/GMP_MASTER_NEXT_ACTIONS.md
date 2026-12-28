# GMP — Next Actions (ranked by impact on verified completion)

Date: 2026-12-28.

Overall points use the fixed model:
- 1 clinical decision group = 3.75 overall points;
- 1 PRD checklist item = 0.67;
- 1 hard gate ≈ 1.67;
- engineering 1% = 0.5.

| Rank | Action | Needs approval from | Exact operation after approval | Repository | Backup first | Tests | Rollback | Overall effect |
|---|---|---|---|---|---|---|---|---|
| 1 | **GOV-1 / GOV-2**: name the clinical reviewer and the approval process | Project lead (+ doctor) | Register the reviewer identifier (`CATALOGUE_REVIEWERS`), set the self-approval rule | ML + System Backend config | `snap.py` | ML suite | de-register | enables 2–8 |
| 2 | **Doctor session 1: groups B + C** (nutrition basis, 39 foods) | Doctor | Food reviews via `catalogue_review`; catalogue version bump; pin path + SHA-256 | ML | `snap.py` | ML suite + preflight | previous version | +7.5 (+ hard gate) |
| 3 | **Doctor session 2: group E** (19 templates, policy P01–P22) | Doctor | `apply_review_decisions.py policy … --write`, then `approve_document` | ML | `snap.py` | ML suite | SUPERSEDED version | +3.75 (+ 2 hard gates) |
| 4 | **Doctor session 3: group D** (allergen methods) + **AL-4** label source | Doctor; project lead | Method approvals; `allergen_label_import` of real labels only | ML | `snap.py` | ML suite | previous evidence set | +3.75 (+ hard gate) |
| 5 | **Group H** patient targets, **group G** glucose, **group F** matrix | Doctor | Target workflow; rule registration; matrix CLI | System Backend / ML | `snap.py` | both suites | new version | +3.75 each |
| 6 | **PL-09**: apply both v2 patches | Project lead | `git apply` of the two v2 diffs (procedure in `GMP_MASTER_INTEGRATION_READINESS.md` §5–6) | Canonical app + dashboard (inside the System Backend tree, so it also needs PL-01) | `snap.py` | `flutter test`, `npm test` | `git apply -R` | ≈ +1.2 (E) |
| 7 | **PL-01 + PL-02**: fetch upstream; choose (a) / (b) / (c) | Project lead | Fast-forward to `b1d2ee2`; integration steps 1–9 | System Backend | `snap.py` | all suites | delete the integration branch | ≈ +1.5 (E: integration + consolidation) |
| 8 | **PL-04 / PL-10**: hosting, staging Firebase, URLs, secrets | Project lead | Deploy the image, preflight exit 0, indexes, scheduler, PITR | none (platform) | platform | staging E2E | previous tag | PRD-01/02/03/07/08 = +3.3 |
| 9 | **Android 429 check** | User (permission for the `adb shell monkey` launch) | Launch the installed debug APK against the demo backend `generate=1/60` | none | — | manual on-device evidence | uninstall | PRD-09 partial |
| 10 | **Docker** on a build machine | Project lead | `docker build -f backend/Dockerfile --build-context ml=… backend` | none | — | container health check | — | PRD-02 partial |

## Still possible without any approval (small)

- Re-run `Documents\GMP_audits\tools\gmp_verify.py check --run ml,backend` after every change.
- Keep the patches in step if the canonical app or dashboard changes. They are unchanged today.

## Why 80% needs the decisions (arithmetic)

- **Today:** 0.5 × 86.5 + 0.3 × 2.1 + 0.2 × 16.7 = **47.2%**.
- **Upper bound without any clinical decision or staging, even if engineering were 100%** (which itself needs PL-01, PL-02 and PL-09): 50 + 0.63 + 3.34 = **54.0%**, still short of 80.
- **With E 95 and P 70** (staging plus hard gates, which need clinical approvals anyway), 80% needs C ≥ (80 − 47.5 − 14) / 0.3 = **61.7%**, i.e. **5 of the 8 groups** decided.
