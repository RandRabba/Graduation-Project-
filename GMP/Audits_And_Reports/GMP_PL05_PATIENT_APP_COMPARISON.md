# PL-05 — Patient App Comparison (evidence for the project-lead decision)

Date: 2026-12-27. Read-only inspection: no app file was changed, and no app was selected or replaced.

| | Older app | Canonical candidate |
|---|---|---|
| Location | `Documents\patient_interface\lib` (the GMP Backend repository) | `Documents\DMS_shared_baseline_candidate\patient_interface\lib` |
| Size | 26 Dart files, 11,980 lines | 58 Dart files, 24,013 lines |
| Test files | 3 | 43 (586 tests pass, 4 skipped; scratch copy with the 429 patch) |
| Authentication | Legacy JWT client (`api.dart`, `http`, `kApiBaseUrl`) against the legacy `/auth` routes | Firebase Auth (`firebase_auth`); ID tokens are sent to GMP and to the System Backend |
| Data | Legacy REST routes of the GMP Backend repository | Firestore repositories (`cloud_firestore`) plus System Backend APIs |
| GMP integration | **None.** No file mentions GMP or meal plans. | Full: patient info, plan request, assessment, active plan, history, hold status, meal replacement (assess / options / confirm). Verified on the Android emulator in an earlier campaign. |
| HTTP 429 handling | Not applicable (no GMP calls) | Patch prepared (`patches\GMP_PATCH_patient_app_rate_limit.diff`); not applied |
| Push notifications | No | Yes (`firebase_messaging`) |

## Screens

**In both apps:**
- Caregiver, DoctorChat, GlucoseHistory, Login, SignUp, Meals, NextPlan;
- Notifications, Profile, Reminders, Sensor, Summary.

**Only in the canonical app:**
- ChangePassword, ForgotPassword;
- DoctorLink;
- the GMP screens: GmpMealPlan, GmpMealReplacement, GmpPatientInfo, GmpDemo;
- HealthReports, ReportViewer, Help;
- MyMedications, Scale, WeightHistory.

**Only in the older app: `AiScreen`** (the "AI" tab, `main.dart` line 260).
- Its `_reply()` (`ai_screen.dart` line 44) returns the fixed text "This is a demo reply. Connect your AI backend in _reply() to answer: …".
- No backend, model or service exists behind it.

## What would be lost by adopting the canonical app

- **Only the AiScreen mock-up**: a chat-style UI with two modes that never answers with real content. No data, no stored history and no service is lost.
- The legacy `api.dart` JWT client. It is obsolete once Firebase Auth is used, and nothing in GMP uses it.

## Risks

| Risk | Older app | Canonical app |
|---|---|---|
| Patient-facing confusion | A chat that looks real but answers with a placeholder could mislead a diabetic patient into expecting medical answers | None from this item |
| Maintenance | Two divergent apps; 24 shared files differ (e.g. `common.dart` 2,456 differing lines) | One app, one test suite |
| Migration | — | The canonical app lives inside the System Backend monorepo, so adopting it is coupled to PL-01 (upstream fetch) |

## Recommendation (for the project lead; not a decision)

**Adopt the canonical app (option A).** Keep the older app unchanged in its repository as a reference until the decision is recorded.

The AI chat placeholder has no functionality to migrate. If the team wants a chat assistant later, it should be designed as a separate feature with its own clinical-safety review, not carried over as a mock-up.

## Options

- **A.** Canonical app; the old app is kept as reference only.
- **B.** Canonical app plus re-creating the placeholder tab as "coming soon".
- **C.** Keep both apps (not recommended: double maintenance, and the old app has no GMP).

Who decides: the project lead (PL-05).

Unblocks: applying the 429 patch (PL-09) to the chosen app, and the final app-side GMP verification.
