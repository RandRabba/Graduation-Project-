# GMP: Remaining Blockers (2026-12-28)

**Where the score stands:**
- **Verified completion:** 60.9% (fixed 38-requirement rubric).
- **Gap to 80%:** 19.1 points.
- **Maximum still available:** 39.1 points, if every open requirement reached INT.

Every open requirement is blocked by one of the items below. **No open requirement can move with engineering alone.**

**Points** = what the requirement adds if it reaches INT (weight × missing credit / 82.5).

## A. Your decisions (D3–D12 open; D1, D2 and the replacement rule are fixed)

| Decision | Blocks | Points |
|---|---|---|
| **D3** May the System Backend send patient-entered allergies / restrictions without a doctor review? (SB flags `GMP_ACCEPT_UNREVIEWED_PATIENT_*`) | R23 (MISS): today **every real patient is refused** | 3.64 |
| **D4** Target protocol (equation, activity, BMI bands, carbohydrate, slot split, tolerance, ages, protein / fat) | R11, R08, R06 (PART) | 6.80 |
| **D5** Bahrain licence / USDA-only; who supplies Arabic names and local dishes | R18 (MISS), R17 (MISS), partly R15 / R16 | 3.63 + |
| **D6** Medication rule | R09 (PART) | 0.85 |
| **D7** + clinical classification (GL-1): which readings are critical; whether patterns change meals | R10 (PART): the hold can never trigger without a classifier | 1.70 |
| D8–D12 | not in the 38 (preferences, retention / PDF, outcomes, duration recommendation, optional main meals) | — |

## B. Data (needs a supplier or evidence, not code)

| Need | Blocks | Points |
|---|---|---|
| More foods, local foods | R15 | 2.55 |
| More meals for 90 days and for allergic / restricted patients; confirmed amounts | R16 | 2.55 |
| Allergen evidence or labels for processed foods (bread, cheese, yogurt, sauces, chicken, tuna) | R21: real data give **0 plans** for allergic patients | 2.55 |
| Restriction attributes per food | R22 | 1.70 |
| 6 portion values and 2 variety values (release settings) | R04, R05 | 1.45 |

## C. Infrastructure (needs a hosting / staging decision)

| Need | Blocks | Points |
|---|---|---|
| A real Firestore project (not production `dmsa-d5604`) | R31 | 1.45 |
| Hosting, URL, secrets | R33 | 2.42 |
| Staging end-to-end with real Firebase sign-in and a device | R38, R29 | 3.15 |
| Platform backups, monitoring | R32, R34 | 1.33 |

## D. Authorisations (engineering is ready; only permission is missing)

| Action | Effect |
|---|---|
| **Apply `GMP_Backend_candidate_v2` to the active GMP Backend** (2 files: `replacements.py`, `test_gmp_meal_replacement.py`) | The active code follows your replacement rule. Today it still blocks replacements during an open episode. |
| **Apply the hold page to the DMS dashboard** (`GMP_Dashboard_hold_candidate`: 8 new, 5 changed files) and set `gmpBaseUrl` + CORS | Doctors get the only GMP interface D1 = (b) allows. Without it, a hold cannot be cleared through any supported screen. |
| **PL-01 GitHub fetch** (System Backend 37 commits behind upstream) | R07 integration on the real upstream code (1.45 points) |
| **System Backend change** to wire `send_glucose_event` (after GL-1 / D7) | R10 end to end |
| App adoption of the canonical app (PL-05) + the 429 patch (PL-09) | R29, R30 (0.42 points) |

## E. What a realistic path to 80% needs

These groups together give about +22 points, which is enough for 80% (19.1 needed). None of them is engineering-only:

| Group | Points |
|---|---|
| D3 + D4 | ~10.4 |
| Allergen / food / meal data (R15, R16, R21) | ~7.7 |
| Staging (R31, R33) | ~3.9 |
| **Total** | **~22.0** |
