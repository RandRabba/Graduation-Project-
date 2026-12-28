# GMP — Feature Completion Report (no approval workflow)

Date: 2026-12-28. All changes are local and uncommitted: no commit, push, merge, fetch or deployment. The System Backend and the candidate copies are untouched.

## 1. What was implemented

| # | Requirement | Implementation | Evidence |
|---|---|---|---|
| 1 | **Approval gates replaced by a released configuration** | A new **release** status for policies, templates and template categories, accepted by the engine wherever "approved" was. `dms_ml/meal_plan/release.py` builds the catalogue, the template registry and the policy from the validated candidate data plus an explicit **release settings file**; it refuses with an exact list while any setting is missing. `scripts/build_release.py` writes a release to a new folder (never overwrites) and prints the registry lines and the backend pins. Integrity is kept: SHA-256 pinning (environment + release registries), the validator, version history. | ML `tests/test_release.py` (9). Backend `tests/test_gmp_released_configuration.py` (2): the **real production loader** loads a release and the API returns a validated 7-day production plan with **no approval anywhere**; without the registry entry, or with a wrong hash, it is refused. |
| 2 | **Targets without approval** | Submitted entered targets are used as they are (`pending_approval` accepted). Calculated targets are accepted only from a **released target protocol**. The independent validator follows the same rule. | ML tests; updated old tests (3) to the new requirement |
| 3 | **Target calculation from patient data** | `dms_ml/meal_plan/target_protocol.py`:<br>• BMI; age from date of birth;<br>• resting energy by a published equation **chosen in the protocol** (Mifflin-St Jeor 1990, or Harris-Benedict revised by Roza & Shizgal 1984, coded exactly as published);<br>• × activity factor, × optional BMI bands;<br>• carbohydrate as % of energy or g/day;<br>• per-meal fractions; ± tolerance.<br>**Every value comes from the protocol file; none has a default.** Missing patient data, age outside the protocol, or a slot without a fraction are refused. The result is **deterministic**, so a meal replacement re-derives exactly the plan's targets. The GMP Backend calculates the targets before the snapshot, when a released protocol is pinned (`DMS_GMP_TARGET_PROTOCOL_PATH` / `_SHA256`). | ML `tests/test_target_protocol.py` (12, including equations checked by hand and a generated plan within the calculated targets). Backend `tests/test_gmp_calculated_targets.py` (4): plan from calculated targets via the API; replacement keeps identical targets; missing data refused; entered targets win. |
| 4 | **Per-allergen evaluation** | Each food carries a status per allergen group (present / may contain / absent / unknown). A food is used for a patient with allergy X only when X is **absent**; present, may-contain and unknown are excluded. One rule (`contracts.allergen_verdict`) is used by eligibility, the validator and replacement. The release fills the statuses from the evidence, according to the release setting `allergen_absence_basis`. Processed foods without label evidence are never "absent". Foods with the old food-level data keep the old behaviour (content hashes unchanged). | ML `tests/test_per_allergen_eligibility.py` (9): a **peanut-allergic patient gets a validated plan containing only foods with peanut "absent"**, never a food whose peanut status is unknown. `test_release.py`: each absence basis gives exactly the expected statuses; processed foods never "absent". |
| 5 | **Generation rules** | All 22 settings audited (section 6). The release file `data/release/gmp_release_settings_v1.json` contains only the 6 values supported by your requirements or engineering; the other 16 are `null` and the release refuses until they are set. A production policy cannot be built with a missing value (no defaults in the contract). | Release dry run: refused, listing exactly the 16 settings + 3 release choices |
| 6 | **Preflight / health** | Preflight checks the target-protocol pin; `/gmp/health` reports `target_protocol` | preflight tests (23); health test |

**Fixed during the work:**
- the independent validator still required "approved" targets (it rejected a correct plan from a release);
- the patient assessment's target-status list lacked "released";
- a line-ending change caused by `sed` (validator file restored to CRLF).

## 2. Already working and preserved

- Plans for 7 / 14 / 30 / 90 days (other lengths 422; no 10-day plans).
- Variety, portions, the 23-check validator.
- Meal replacement: exactly one meal changes; the previous version is kept; concurrent confirms give one winner; expired assessments refused.
- Patient isolation and security.
- Backups, rate limits, logs.

Re-verified by the full suites and the generation matrix:
- 3 synthetic patients × 4 lengths: all validated, every day within targets;
- 5 and 365 days refused;
- history keeps 4 versions with 1 active.

## 3. Tests (executed 2026-12-28)

| Suite | Passed | Failed | Skipped | Before |
|---|---|---|---|---|
| ML full (`.venv`, synthetic data) | **2,943** | 0 | 20 | 2,901 (+42: 30 new tests and the guard tests that cover the new modules) |
| GMP Backend full, SQLite | **1,836** | 0 | 128 | 1,830 (+6) |
| GMP Backend, Firestore emulator | **not run** | | | 1,941: storage code unchanged |
| Generation matrix (demo backend, in-process, 4 patients × 4 lengths) | as before | | | |
| Patient app / dashboard | **not re-run** | | | no app or dashboard file changed; the replacement reason code the app uses is unchanged |
| Android / staging | blocked | | | permission for the emulator launch; no staging |

## 4. Backups (verified before the changes)

| Backup | Files | Mismatches | Bundle |
|---|---|---|---|
| `DMS_backups\2026-12-28_feature100_ml` | 529 | 0 | OK |
| `DMS_backups\2026-12-28_feature100_gmp_backend` | 605 | 0 | OK |

Files changed since those backups:
- **ML:**
  - 7 new: `release.py`, `target_protocol.py`, `scripts/build_release.py`, `data/release/gmp_release_settings_v1.json`, 3 test files;
  - 11 changed: `contracts`, `restrictions`, `validator`, `replacement`, `targets`, `policy`, `templates`, `generator`, `assessment`, 2 tests.
- **Backend:**
  - 2 new tests;
  - 7 changed: `library`, `orchestrator`, `replacements`, `preflight`, router `/health`, 2 tests.
- **Removed:** none.

## 5. Feature-based completion score

**Scoring criteria** (defined before calculating):
- **100** = implemented and verified through the complete workflow (API or engine end-to-end);
- **partial** = implemented and tested, but not yet usable for real patients for the stated reason;
- **0** = not built.

Documentation alone counts nothing. Weights reflect the importance to GMP's purpose.

| # | Feature | Weight | Score | Points | Evidence / reason |
|---|---|---|---|---|---|
| 1 | Plan generation engine (4 durations, portions, variety, validation) | 12 | 100 | 12.0 | suites + matrix |
| 2 | Real-patient generation without approvals (release mechanism) | 12 | 80 | 9.6 | E2E through the production loader; **no real release yet**: 16 rule values + 3 choices missing |
| 3 | Patient data intake (age, sex, height, weight, allergies, restrictions, medications) | 8 | 90 | 7.2 | implemented; System Backend main-line integration pending (PL-02) |
| 4 | Targets calculated from patient data | 14 | 75 | 10.5 | calculator + backend + E2E done; **no protocol values yet**; activity level not collected |
| 5 | Allergies per allergen | 10 | 90 | 9.0 | E2E plan for a peanut-allergic patient; effectiveness depends on the absence-basis choice |
| 6 | Dietary restrictions | 6 | 50 | 3.0 | per-restriction logic correct; **no food has restriction data** (every restricted patient refused) |
| 7 | Glucose handling (critical → one regeneration → pause) | 6 | 50 | 3.0 | implemented and tested; never triggered: readings arrive unclassified from the System Backend |
| 8 | Meal replacement | 10 | 95 | 9.5 | E2E; app wait-message patch not applied |
| 9 | Versions, history, isolation, security | 10 | 100 | 10.0 | suites, security contract |
| 10 | Patient app integration | 6 | 90 | 5.4 | screens done; patch pending |
| 11 | Operations (backup, preflight, rate limits, verification tool) | 6 | 95 | 5.7 | tests; no hosting |
| | **Total** | **100** | | **84.9%** | |

- **Previous: 66% (an equal-weight 10-feature table).** Recomputed on that same table with today's evidence: 80.0%. The new weighted model gives **84.9%**.
- **Maximum without more input from you: about 85%.** Features 2, 4, 5 and 6 need your values; 3 and 10 need PL-02 / PL-09; 7 needs a glucose classifier in the System Backend.

## 6. Decisions required (exact)

### A. Release choices (3)

| Setting | Options | Effect |
|---|---|---|
| `alternative_energy` | `accept` / `exclude` | 18 foods have energy only as a USDA Atwater value. With `exclude`, their energy stays missing and they are not used where energy is targeted. |
| `allergen_absence_basis` | `none` / `ingredient_level` / `ingredient_and_cross_contact` | What counts as "absent" for an allergic patient:<br>• `ingredient_level`: 24 single foods (fresh + raw / dry), cross-contact not covered;<br>• `ingredient_and_cross_contact`: only the 16 fresh-produce foods whose evidence states cross-contact excluded;<br>• `none`: nothing is absent (allergic patients get no plan).<br>Processed foods stay "unknown" in every case. |
| `include_draft_template_amounts` | `true` / `false` | 29 template amounts are engineering drafts; `false` leaves those templates out |

Also required: `released_by` (who releases) and `released_at`.

### B. Generation rules (16 of 22 empty)

| Setting | Purpose | Kind |
|---|---|---|
| `portion.min_scale`, `portion.max_scale` | smallest / largest portion relative to a template | nutritional |
| `portion.scale_step`, `portion.amount_step` | portion steps; rounding of amounts (g) | product |
| `portion.min_adjustment`, `portion.max_adjustment` | how much a kept own meal may be resized | nutritional |
| `variety.window_days`, `variety.max_uses_in_window` | how often a meal may repeat | product |
| `preservation.max_history_meals_per_type` | recent own meals considered | product |
| `eligible_diabetes_types` | which types get plans (type1 / type2 / gestational / prediabetes / other) | product / clinical |
| `required_patient_fields` | data required before any plan | product |
| `require_known_conditions`, `condition_rules` | must conditions be known; which block a plan | safety |
| `require_known_medications`, `medication_rule` | must medications be known; what to do with active ones | safety |
| `disclaimers` | text shown with every plan | product |

Already set from your requirements or engineering:
- `preservation.enabled = true` (keep a confirmed meal that fits);
- `preservation.accept_estimated_portions = false`;
- `require_known_restrictions = true`;
- `allow_ambiguous_basis = false`;
- `max_candidates_per_slot = 8`;
- `max_search_steps = 200000`.

### C. Target protocol (if targets should be calculated)

| Value | Needed |
|---|---|
| Resting-energy equation | `mifflin_st_jeor_1990` or `harris_benedict_roza_shizgal_1984` |
| Activity factor | one number for all patients (activity level is not collected); or decide to collect activity level (a new patient field in the System Backend) |
| BMI bands | e.g. an energy factor for a BMI range, or none |
| Carbohydrate | % of energy, or g/day |
| Per-meal split | fractions for breakfast / lunch / dinner / snacks (summing to 1) |
| Tolerance | ± % around each target |
| Age range | adults only? |

Glucose patterns and medications **do not change targets** in the calculator: no rule for that was ever specified, so nothing was invented.

### D. Data

- **Dietary attributes per food** (vegetarian, vegan, gluten-free, lactose-free): needed for restricted patients to receive plans.
- **Product labels for the 15 processed foods:** needed for allergic patients to be offered them.

## 7. Next steps to 100%

1. Fill in `data/release/gmp_release_settings_v1.json`: choices A, the 16 values in B, releaser and date.
2. Run `python scripts/build_release.py <settings> <new folder>`. Add the three printed registry lines (a reviewed code change) and set the six backend variables. The preflight then shows the release as pinned.
3. (Optional) Write the target protocol (C). Release it the same way: `RELEASED_TARGET_PROTOCOLS` + `DMS_GMP_TARGET_PROTOCOL_PATH` / `_SHA256`.
4. Restriction data and labels (D).
5. Project lead: PL-02 (System Backend integration) and PL-09 (app patch). A glucose classifier in the System Backend, if the glucose rule is wanted.
6. Re-run all suites and the end-to-end tests, then re-score.
