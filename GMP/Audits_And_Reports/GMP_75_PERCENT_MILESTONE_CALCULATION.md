# GMP — 75% Milestone Calculation (verified against the original scoring definitions)

Date: 2026-12-28. The model is unchanged.

## 1. The scoring rules, as originally defined (`GMP_FINAL_COMPLETION_AUDIT.md` §10)

- **Overall** = 0.5 × E + 0.3 × C + 0.2 × P.
- **E (engineering):** 11 weighted components, 100 points (`GMP_MASTER_COMPLETION_SCORECARD.md`). Today 86.5.
- **C (clinical / governance):** "Eight decision groups, weighted equally; a group counts by the share of its decisions actually made by the responsible person."
  - **The 8 scoring groups:**
    1. D1–D7 (6 decisions);
    2. Foods (39);
    3. Allergen methods (5);
    4. Templates (19);
    5. Policy (22);
    6. Category matrix (30, optional);
    7. Glucose rules (2);
    8. Governance G1–G6 (6).
  - **Today:** only G6 decided, so 0.17 / 8 = **2.1%**.
  - **So:** yes, every group contributes equally (12.5 points of C = 3.75 overall points when fully decided), and a partly decided group counts by its share.
- **P (production)** = 0.5 × (hard gates open / 6) + 0.5 × (checklist items done / 15). Today 0.5 × 0 + 0.5 × 5/15 = **16.7%**.

**Correction to the earlier documents.** `GMP_MASTER_CLINICAL_DECISION_BLOCKERS.md` grouped the decisions as A–H for the doctor. That grouping is not the scoring grouping:
- the doctor's group **E contains two scoring groups** (Templates and Policy);
- "patient targets" is not a scoring group (it is covered by HG-5 and TGT-1);
- governance is one scoring group.

The doctor's groups B, C, E, D are therefore **five** scoring groups, not four.

## 2. Today

| Part | Score | Weighted |
|---|---|---|
| E | 86.5 | 43.25 |
| C | 2.1 | 0.63 |
| P | 16.7 | 3.34 |
| **Overall** | | **47.2** |

Reaching 75% by one part alone is impossible:
- C would need 94.7%;
- P would need 155.6%;
- E would need 142.1%.

## 3. Scenarios (each "decided" means every item of the group has a written decision; a rejection is a decision)

| Scenario | E | C | P | Overall |
|---|---|---|---|---|
| S0 Today | 86.5 | 2.1 | 16.7 | **47.2** |
| S1 B+C+E+D fully decided; GOV-1 (G1,G2) + GOV-2 (G4); gates HG-1..5 open, HG-6 not | 86.5 | 70.8 | 58.3 | **76.2** |
| S2 = S1 + HG-6 open (labels for processed foods, or those foods rejected) | 86.5 | 70.8 | 66.7 | **77.8** |
| S3 = S2 + PL-09 / PL-01 / PL-02 done (E about 89) | 89.0 | 70.8 | 66.7 | **79.1** |
| S4 B+C+E without D (4 groups: D1-D7, foods, templates, policy) + GOV-1/2; HG-1..5 | 86.5 | 58.3 | 58.3 | **72.4** |
| S5 B+C+D without E (3 groups) + GOV-1/2; HG-1,4,5,6 | 86.5 | 45.8 | 50.0 | **67.0** |
| S6 All 8 groups fully decided, 6 gates, no staging | 86.5 | 100.0 | 66.7 | **86.6** |
| S7 All 8 groups, 6 gates, staging done (checklist 11/15), E 95 | 95.0 | 100.0 | 86.7 | **94.8** |
| S8 No doctor: project lead decides G3,G4,G5 (G6 done); gate HG-5 only; E 86.5 | 86.5 | 8.3 | 25.0 | **50.8** |
| S9 Theoretical max without doctor: E 100, governance 4/6, HG-5, checklist 15/15 | 100.0 | 8.3 | 58.3 | **64.2** |
| S10 Earlier ceiling: E 100, C 2.1, gates 0, checklist 15/15 | 100.0 | 2.1 | 50.0 | **60.6** |

## 4. What this means

- **Mathematical result:** 75% is reachable **without staging and without integration** if the doctor fully decides **B + C + E + D**, and the project lead decides **GOV-1** (approver identity and registration: G1, G2) and **GOV-2** (G4). That is scenario S1, 76.2%. S4 (without D) gives only 72.4%, so **D is required**.
- **Mathematical maximum vs earnable score:** S1 counts the five hard gates as open. In reality a gate opens only after the engineering team:
  - **records** the decisions;
  - **builds and registers** the approved catalogue, registry and policy in the ML production registry;
  - **pins** them by path and SHA-256;
  - and the preflight shows them as pinned.

  These are engineering steps, done only after the approvals. Until then the same decisions give C = 70.8 but P = 16.7, so the overall is 43.25 + 21.25 + 3.34 = **67.8%**.
- **The earlier "60.6%" ceiling** (S10) assumed **no decision of any kind**: neither doctor nor project lead. It is consistent with the formula. With project-lead governance decisions only (no doctor), the theoretical maximum is 64.2% (S9).
- **The earlier "4 groups ≈ 75%" estimate** was an approximation that also assumed E 95 and P 70. With the exact definitions, the doctor's B + C + E + D (five scoring groups) plus GOV-1 / GOV-2 is the shortest verified path.

## 5. Required to earn 75% (S1), in order

1. GOV-1: register the approver. GOV-2: self-approval rule. *(Project lead + doctor.)*
2. Doctor: every item of B (6 decisions: D1–D4, D6, D7; D5 needs none), C (39 foods), E (19 templates + 22 policy settings), D (5 allergen methods).
3. Engineering:
   - record each decision with an audit trail;
   - approve explicitly;
   - build, register and pin the catalogue, registry and policy;
   - preflight shows "pinned";
   - run all suites.
4. Recalculate. With HG-6 also open (labels for the 15 processed foods, or those foods rejected), the result is 77.8% (S2).
