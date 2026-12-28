# GMP: Meal Generator Connected to the Real Backend Demo Workflow

- **Date:** 2026-12-23
- **Repositories changed:** GMP ML (an export script and demo data) and the GMP Backend (an opt-in demo launcher and
  its tests).
- **Not changed:** the engine, the backend app code, production configuration, the System Backend and the Flutter app.

## 1. Did backend integration already exist?

**Partly.** The GMP Backend's real endpoint `POST /gmp/meal-plans` already runs the whole pipeline in-process:
fetch patient data, snapshot, ML assessment, `generate_meal_plan`, independent `verify_meal_plan`, atomic storage,
JSON response. Every external input arrives through FastAPI dependencies:

| Dependency | What it provides |
|---|---|
| `get_engine_config` | catalogue, templates, policy |
| `get_data_source` | patient bundle |
| `get_token_verifier` | Firebase identity |
| `get_store` | storage |

What was missing:
- **No repo-resident way to run it in test mode.** The only test-mode launcher was the Phase 5 scratchpad server,
  outside every repository.
- **The demo inputs were not loadable at runtime.** The USDA demo catalogue, 41 templates and synthetic profiles
  lived only in the ML repo's `tests/` package.
- **Production** (`production_engine_config`) correctly refuses everything: no pinned catalogue, `registry=None`,
  `policy=None`.

## 2. Changes made (smallest change, correct layers)

| Repository | File | What |
|---|---|---|
| ML | `scripts/export_gmp_demo_inputs.py` (new) | Exports the demo inputs from their single source (`tests/gmp_usda_demo.py`, `tests/meal_plan_fixtures.policy()`) as pinned data files; never overwrites |
| ML | `data/gmp_demo/{catalogue,templates,policy,patients,manifest}.json` (new, generated) | FoodCatalogue (25 USDA SR Legacy records), TemplateRegistry (41 test-only templates), GenerationPolicy (synthetic), 4 SYNTHETIC demo patients (`demo-a-standard`, `demo-b-lower-carb`, `demo-c-higher-energy`, `demo-f-milk-allergy`), and a manifest of canonical SHA-256 hashes. All `synthetic_test`. |
| GMP Backend | `backend/demo/gmp_demo.py` (new, **outside `app/`**) | Opt-in launcher: refuses unless `DMS_GMP_DEMO_MODE=1`; binds 127.0.0.1 only; checks every demo file against the manifest hash and refuses any non-`synthetic_test` document; runs the **real** app with the four dependencies replaced by the demo engine, the demo patients, demo tokens (`demo-token-<uid>`, demo patients only) and a local SQLite store |
| GMP Backend | `backend/tests/test_gmp_demo.py` (new) | 6 tests (§5) |

**Unchanged:**
- the generation engine, the orchestrator, the routes, the response format, `production_engine_config`;
- the Phase 6–8 and 10B work.

No app code imports the demo module (tested).

## 3. Actual backend request and response (real HTTP, demo server on 127.0.0.1:8200)

**Start the server:**
```
DMS_GMP_DEMO_MODE=1 PYTHONPATH=<ML repo> python demo/gmp_demo.py --demo-dir <ML repo>/data/gmp_demo --db <file.sqlite>
```

**Request:**
```
POST /gmp/meal-plans
Authorization: Bearer demo-token-demo-a-standard
{"request_id":"demo-http-0001","duration_days":7,"start_date":"2026-12-23","time_zone":"Asia/Bahrain"}
```

**Response:** `201 {"status": "generated", "plan": {...}}`, about 80 KB. This is the same structure the Flutter
client already parses (Phase 5).

| Level | Keys |
|---|---|
| Plan | `schema_version, plan_id, request_id, patient_id, data_use, created_at, duration_days, start_date, end_date, time_zone, slot_configuration, targets_used, foods, days, metadata, exclusions_summary, missing_information, disclaimers, validation` |
| Day | `day_index, date, slots, totals, target_check` |
| Slot | `slot_id, meal_type, meal` |
| Meal | `meal_id, origin, template, source_meal, change, items, totals, target_check` |
| Validation | `validator_version 1.0.0, passed: true, 22 checks` |

**Other observed responses:**
- `GET /gmp/meal-plans/active` → 200 with the same plan.
- Wrong token (`tok-p1`) → 401.
- Milk-allergy demo patient → 200 `{"status": "refused"}` with reason `no_candidate_for_slot` (`slot.breakfast`);
  `exclusions_summary` shows `food_allergen_data_unreviewed: 25` and `template_allergen_data_unreviewed: 41` (fail
  closed).

## 4. The three plans returned by the backend (7 days, from 2026-12-23)

| Patient (SYNTHETIC) | Plan id | Validation | Distinct meals | Same-day duplicates | Next-day repeats | Daily kcal | Daily carb g |
|---|---|---|---|---|---|---|---|
| demo-a-standard | mp-demo-http-0001-448477946b | passed 22/22 | 28 | 0 | 0 | 1,102–1,238 | 128–173 |
| demo-b-lower-carb | mp-demo-http-0002-84d8e79104 | passed 22/22 | 28 | 0 | 0 | 1,029–1,199 | 124–139 |
| demo-c-higher-energy | mp-demo-http-0003-e4d582eb37 | passed 22/22 | 25 | 0 | 0 | 1,504–1,529 | 166–209 |

**Sample (demo-a-standard, 2026-12-24, 1,238 kcal / 128 g carbohydrate):**
- breakfast: whole-milk yogurt 170 g + banana 101 g;
- snack: whole milk 244 g;
- lunch: roasted chicken 86 g, chickpeas 164 g, lettuce 47 g, tomato 62 g, olive oil 4.5 g;
- dinner: hard-boiled eggs 100 g, boiled potato 167 g, lettuce 47 g, olive oil 13.5 g.

All 21 days of the three plans were printed from the actual responses during the run. The response files were kept
in the scratchpad: `…\scratchpad\usda_audit\e2e\response_demo-*.json`.

## 5. Tests (all executed)

| Suite | Result |
|---|---|
| GMP Backend `tests/test_gmp_demo.py` | **6 passed**: no run without the flag; three patients get validated, different 7-day plans through `POST /gmp/meal-plans` and `GET /active`; idempotent retry; milk allergy fails closed; only demo tokens and demo patients are accepted; tampered inputs are refused; production unchanged (`production_engine_config` with the demo catalogue gives None/None/None; no app module references the demo) |
| GMP Backend, full, with ML | **1,697 passed, 87 skipped** (before: 1,691 / 87; +6 new) |
| GMP Backend, full, without ML | **1,624 passed, 28 skipped** (the 6 demo tests skip correctly) |
| ML related (demo, provenance and architecture guards, improvement registry, recommender architecture, glucose-contract guards) | **712 passed** |

- **Full ML suite:** not rerun, because no shared ML library code changed (last full run: 2,684 passed, 0 failed,
  7 skipped).
- **Wall times:** some runs show long times (for example 67 min for the GMP Backend with ML) because the computer
  slept. The same suite without ML took 93 s.

## 6. Production remains unchanged

- `production_engine_config` is untouched. With the demo catalogue's correct path and hash it still returns
  `catalogue=None, registry=None, policy=None` (tested).
- All production registries are still empty.
- All demo data is `synthetic_test` (the engine refuses to mix it with production).
- The demo launcher is outside `app/`, needs an explicit flag, and listens on localhost only.

## 7. Remaining blockers to a frontend demonstration

1. **Identity.** The Flutter app sends a real Firebase ID token, and the demo server accepts only
   `demo-token-<uid>`. A frontend demo needs either a debug-only way to give the app a demo token (a Flutter change,
   not done), or the existing opt-in Flutter E2E test harness (`test/gmp_e2e_test.dart`, which injects tokens)
   pointed at the demo server. That harness uses `tok-<uid>` tokens and its own expectations, so it needs a small
   adjustment.
2. **Base URL and CORS.** The app must point `GMP_BASE_URL` at `http://127.0.0.1:8200`. The backend's CORS default
   already allows localhost origins (Phase 5).
3. **Display:** USDA foods have no Arabic names, so the Arabic UI shows the English USDA description. Template names
   do have Arabic.
4. **Clinical status unchanged:** synthetic patients and targets, unreviewed allergens and diets, measures rather than
   recommended servings, and no glucose-based personalisation.

## 8. Git status

| Repository | Changed paths | Notes |
|---|---|---|
| ML | 92 → 94 | `scripts/export_gmp_demo_inputs.py`, `data/gmp_demo/` |
| GMP Backend | 58 → 60 | `backend/demo/`, `backend/tests/test_gmp_demo.py` |
| System Backend | 70 | Unchanged |

No commits, pushes, resets, cleaning or discarding.
