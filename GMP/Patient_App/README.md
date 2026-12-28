# GMP: Patient app files (Flutter, `patient_interface/`)

These are the GMP files of the canonical DMS patient app.

## Files

| Path | Contents |
|---|---|
| `lib/gmp_meal_plan.dart` | API client and models: plan request, active plan, history, status, replacement. |
| `lib/gmp_meal_plan_screen.dart` | Request a 7 / 14 / 30 / 90-day plan, view it day by day, history, hold card. |
| `lib/gmp_meal_replacement_screen.dart` | Choose a meal, see the calculated nutrition and suitability, confirm. |
| `lib/gmp_patient_info.dart`, `lib/gmp_patient_info_screen.dart` | The information GMP uses (allergies, restrictions, sex, measurements). |
| `lib/gmp_demo.dart` | Demo mode with a local demo backend. |
| `test/gmp_*_test.dart` | Widget and end-to-end tests (fake HTTP clients, synthetic data). |
| `patches/gmp_app_integration_hooks.patch` | The small changes to existing app files: navigation entries in `auth_screen.dart`, `profile_screen.dart`, `next_plan.dart`, and the GMP texts (English / Arabic) in `l10n.dart`. Applies to `main`: `git apply GMP/Patient_App/patches/gmp_app_integration_hooks.patch`. |
| `patches/optional_rate_limit_429.patch` | **Optional, not applied:** friendly handling of "too many requests" (HTTP 429). It was tested on a patched copy but not on a device. |

## Installing

To use the files, copy `lib/` and `test/` into `patient_interface/` and apply the hooks patch.

The app's Firebase configuration is not included here; it stays in `patient_interface/`.
