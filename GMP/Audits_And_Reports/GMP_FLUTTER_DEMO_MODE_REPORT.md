# GMP: Debug-Only Demo Mode in the Flutter App

- **Date:** 2026-12-24
- **Repository changed:** System Backend repo, Flutter app `patient_interface/` only.
- **Not changed:** the ML engine, the GMP Backend and the System Backend server.
- **Backup before the change:** `Documents\DMS_backups\2026-12-24_pre_flutter_demo\` (651 files, verified).

## How the app works (inspected)

| Area | Where | What it does |
|---|---|---|
| Authentication | `lib/main.dart`, `lib/auth.dart`, `lib/auth_screen.dart` | Firebase initialises at start-up; the sign-in screen uses Firebase; `AuthSession.idToken` supplies tokens |
| GMP screen | `lib/next_plan.dart` → `GmpMealPlanScreen.forSession` | Uses `GmpMealPlanService(idToken: session.idToken)` |
| Backend address | `kGmpBackendUrl = String.fromEnvironment('GMP_BACKEND_URL')` | Default `http://127.0.0.1:8100` |
| Models and screens | `lib/gmp_meal_plan.dart`, `lib/gmp_meal_plan_screen.dart` | Real plan JSON → `GmpPlan` (days, slots, items, totals, notes, validation) |

## What was added

**New `lib/gmp_demo.dart`:**
- `kGmpDemoEnabled = kDebugMode && bool.fromEnvironment('GMP_DEMO')`, a compile-time constant.
- `GmpDemoScreen`: lists the 4 SYNTHETIC demo patients and opens the **existing** `GmpMealPlanScreen` with:
  - `GmpMealPlanService(idToken: () async => 'demo-token-<uid>', baseUrl: <demo URL>)`;
  - a banner naming the demo patient and profile.
- `gmpDemoBaseUrl()`: `--dart-define=GMP_DEMO_URL`, otherwise:

  | Platform | Address |
  |---|---|
  | Android emulator | `http://10.0.2.2:8200` (the emulator's alias for the host computer) |
  | Web / desktop | `http://127.0.0.1:8200` |
  | Physical Android device | `adb reverse tcp:8200 tcp:8200` + `GMP_DEMO_URL=http://127.0.0.1:8200` (the demo server deliberately listens on localhost only) |

**Changes to existing files:**

| File | Change |
|---|---|
| `lib/auth_screen.dart` | One "GMP demo (debug only)" button, only `if (kGmpDemoEnabled)` |
| `lib/gmp_meal_plan_screen.dart` | Optional `banner`; the plan's explanatory notes shown in friendly words ("Not used for this plan: sex, height, weight."), using the existing field labels |
| `lib/l10n.dart` | `gmp_plan_notes` (English and Arabic) |
| `android/app/src/debug/AndroidManifest.xml` | `usesCleartextTraffic="true"` for **debug builds only** (the demo server is plain http); the main/release manifest is unchanged |

**Tests:**
- `test/gmp_demo_test.dart` (3 tests): compile-time guard, platform addresses, the launcher opening the existing screen with the right demo token and address.
- `test/gmp_demo_e2e_test.dart` (opt-in): real UI against the real demo backend.

## Results (all executed)

| Check | Result |
|---|---|
| `flutter analyze` | No issues |
| `flutter test` (full) | **205 passed, 2 skipped** (before: 202 passed, 1 skipped; the 2 skips are the opt-in E2E files) |
| `test/gmp_demo_e2e_test.dart` against the running demo backend (`GMP_DEMO_E2E_URL=http://127.0.0.1:8200`) | **Passed** (details below) |
| Release web build, no defines | Compiled `main.dart.js` contains `demo-token-`, `demo-a-standard`, `10.0.2.2:8200`, the button text and the button key **0** times |
| Release web build **with** `--dart-define=GMP_DEMO=true` | The same five strings, **0** times |
| Positive control (both release builds) | "Generate my meal plan" and `gmp_plan_notes` are present |

**What the E2E test drove:** the real demo launcher → patient `demo-a-standard` → existing GMP screen → 7 days → assessment "sufficient" → Generate → the plan returned by the backend is displayed. The test checked:
- 7 days (day chips 1 and 7, "Active plan · 7 days");
- each slot of day 1 showing the **actual** ingredient names from the backend's response (fetched independently with `GET /active`);
- "Checked" (validation passed).

Then it went back, did the same for `demo-b-lower-carb`, and confirmed the two plans differ.

**Release builds:** they compile the demo out entirely and keep the unchanged Firebase sign-in, `GmpMealPlanScreen.forSession` and `GMP_BACKEND_URL`.

## Running it

1. **Start the demo backend:**
   ```
   cd Documents\patient_interface\backend
   set DMS_GMP_DEMO_MODE=1
   set PYTHONPATH=<ML repo>
   python demo\gmp_demo.py --demo-dir <ML repo>\data\gmp_demo --db demo.sqlite --port 8200
   ```
2. **Run the app in debug mode** (from `Documents\DMS_System_Backend\patient_interface`):
   - **Chrome:** `flutter run -d chrome --dart-define=GMP_DEMO=true`
   - **Android emulator:** `flutter run -d emulator-5554 --dart-define=GMP_DEMO=true` (address `10.0.2.2` is automatic)
   - **Android phone (USB):** `adb reverse tcp:8200 tcp:8200`, then
     `flutter run --dart-define=GMP_DEMO=true --dart-define=GMP_DEMO_URL=http://127.0.0.1:8200`
3. **In the app:** on the sign-in screen tap **"GMP demo (debug only)"**, choose a patient, then choose 7 days and
   Generate. Use Back to switch patients.

## Honest limitations

- **Not run on a device or emulator, and not opened in a visible browser,** in this environment. Android emulators are
  not set up here (Phase 5: SDK licences not accepted). The full UI flow was verified with the real screens in Flutter's
  widget-test runner, against the real backend over real HTTP.
- **Meal names:** the plan contract carries template ids, not template names, so the screen shows each meal by slot
  and ingredients rather than by a dish name. Showing names would need a small plan-contract addition (ML + backend),
  which was not done.
- **Arabic food names:** USDA foods have none, so the Arabic UI shows the English USDA description.
- **The app still initialises Firebase at start-up** (unchanged). The demo button is on the sign-in screen, so no
  Firebase account is needed to use it.

## Git status (System Backend repo)

- 70 → 75 changed paths: the 5 entries above (the debug manifest, `auth_screen.dart`, `gmp_demo.dart` and 2 tests).
- `gmp_meal_plan_screen.dart` and `l10n.dart` were already uncommitted.
- The 7 desktop registrant files the Flutter tools rewrite were restored byte-for-byte from the backup.
- No commits or pushes.
