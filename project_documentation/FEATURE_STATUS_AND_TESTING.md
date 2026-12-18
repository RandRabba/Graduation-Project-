# Feature Status, Testing and Known Issues

Audit date 2026-12-16. "Evidence" names the code or test. Nothing is marked done without one.

Status labels:
* Implemented and tested
* Implemented but not fully tested
* Partially implemented
* Simulated/demo
* Not implemented
* Unknown / needs verification

## 1. Status table

| Feature | Application | Status | Evidence | Remaining work |
|---|---|---|---|---|
| Email/password sign-up, login, profile | Patient App | Implemented and tested | `auth.dart`, `test/auth_test.dart` | Password reset screen not found |
| Email change through the backend | Patient App + Backend | Implemented and tested | `email_change.dart`, `PUT /me/email`, `tests/test_email_change.py`, `auth_email_change_test.dart` | — |
| Manual glucose entry, history, alerts | Patient App | Implemented and tested | `manual_reading.dart`, `firestore_glucose_test.dart` | — |
| Dexcom G7 pairing / live CGM data | Patient App | Simulated/demo | `SensorSession.pair()` has a `TODO` | Real sensor integration |
| Mi Smart Scale 2 over BLE | Patient App | Implemented and tested (unit); real-device reliability: Unknown / needs verification | `mi_scale_test.dart`, `scale_session_test.dart` | Repeated weigh-ins on the physical phone |
| Manual weight entry, weight history, BMI | Patient App | Implemented and tested | `weight_test.dart`, `weight_screens_test.dart` | Live rules deployment unknown |
| Summary, time in range, glucose curve | Patient App | Implemented and tested | `summary_period_test.dart`, `time_in_range_bar_test.dart`, `glucose_trend_test.dart` | — |
| Health trends (glucose, weight) | Patient App | Implemented and tested | `health_trends_card_test.dart` | Other measures show empty |
| Next plan (AI plan) | Patient App | Simulated/demo | `next_plan.dart` ("UI demo — no AI is called") | — |
| Meal photo analysis | Patient App | Simulated/demo | `meal_analysis.dart` `TODO`, `isDemo` | Real analysis API; storing meals |
| Meal history | Patient App | Partially implemented | `MealLog`, in memory only | Persistence |
| Daily insulin / medication log rows (Summary) | Patient App | Not implemented | `summary_screen.dart` rows without data | — |
| Prescriptions and dose ticking | Patient App + Backend + Dashboard | Implemented and tested | `doses_test.dart`, `firestore_prescriptions_test.dart`, `tests/test_doses.py`, `tests/test_clinical.py` | — |
| Patient reminders + local notifications | Patient App | Implemented and tested | `firestore_reminders_test.dart` | — |
| Doctor reminders reaching the patient | Dashboard + Backend + Patient App | Implemented and tested | `tests/test_reminders.py`, `reminders-api.test.js` | No in-app "new doctor reminder" alert |
| In-app notifications list | Patient App | Implemented but not fully tested | `notifications_screen.dart`, part of `health_reports_test.dart` | — |
| Caregiver invitation, SOS | Patient App | Implemented but not fully tested | `app_state.dart`; no dedicated SOS unit test found | `shareGlucose` toggle missing |
| Doctor link (redeem code) | Patient App + Backend | Implemented and tested | `doctor_link_test.dart`, `tests/test_link_codes.py`, emulator end-to-end | QR scanning not implemented |
| Doctor chat | Patient App + Backend + Dashboard | Implemented and tested | `firestore_chat_test.dart`, `tests/test_chat.py`, `chat-api.test.js` | — |
| Chat paywall / purchase | Patient App | Simulated/demo | `DemoEntitlementRepository` | Real billing |
| Doctor instructions | Patient App + Backend + Dashboard | Implemented and tested | `firestore_instructions_test.dart`, `tests/test_instructions.py` | — |
| Health reports screen + PDF viewer | Patient App | Implemented and tested (widget tests with fakes) | `health_reports_test.dart` (17 tests) | Device check with the real backend |
| Chatbot | Patient App | Removed (not implemented) | `ai_screen.dart` deleted, no references | Commit the removal |
| Language / theme persistence | Patient App | Not implemented | `AppSettings` "in memory only" | — |
| Caregiver register/login (Firebase) | Caregiver App | Implemented and tested (unit) | `test/auth_test.dart` | Real-Firebase manual test |
| Caregiver readings, chart, alerts, read state | Caregiver App | Implemented but not fully tested | `firebase_caregiver_session.dart`, `alerts_read_test.dart` | Real-Firebase manual test |
| Caregiver reminders (read-only) and health reports | Caregiver App | Implemented and tested (unit, fake Firestore) | `reminder_math.dart`, `glucose_math.dart`, `reminders_test.dart`, `reports_test.dart`, `firebase_data_test.dart` | Real-Firebase manual test |
| Caregiver HbA1c, doctor instructions | Caregiver App | Simulated/demo (mock only; empty in Firebase mode) | `firebase_caregiver_repository.dart` returns empty | HbA1c has no data source; instructions need a Firestore rules change and patient consent |
| Caregiver notification preferences | Caregiver App | Partially implemented (stored, unused) | `notification_prefs_test.dart` | Use them |
| Push notifications (any app) | All | Not implemented | no `firebase_messaging` | — |
| Doctor sign-in | Dashboard + Backend | Implemented and tested | `auth.test.js`, `tests/test_auth.py` | — |
| Link-code create/list/cancel | Dashboard + Backend | Implemented and tested | `linkcodes-api.test.js`, `tests/test_link_codes.py` | — |
| Unlink doctor–patient | Backend script only | Partially implemented | `scripts/link_patient.py --remove`, `tests/test_scripts.py` | No UI anywhere |
| Patient list, file, monitoring, statistics | Dashboard | Implemented and tested | `overview.test.js`, `glucose-tab.test.js`, `health-trends.test.js`… | — |
| Weight card | Dashboard + Backend | Implemented and tested | `weights.test.js`, `weights-api.test.js`, `tests/test_weights.py` | — |
| SOS shown to the doctor | Dashboard + Backend | Implemented and tested | `sos-api.test.js` | — |
| Consultations, prescription sync | Dashboard + Backend | Implemented and tested | `consultations-api.test.js`, `tests/test_clinical.py` | — |
| Meals, consultation requests (dashboard) | Dashboard + Backend | Not implemented (backend answers `[]`) | `patients.py` `_NOT_STORED_YET` | Data source |
| Protocols | Dashboard | Simulated/demo (bundled drafts) | `core/protocols.js` | Clinically approved protocols |
| Doctor profile extra fields | Dashboard | Partially implemented (browser storage only) | `pages/profile.js` | Backend storage |
| In-browser weekly reports | Dashboard | Implemented but not fully tested; **suspected bug in API mode** (see §4) | `pages/reports.js` | Fix or remove the `/seen` call |
| Health report PDFs (dashboard section) | Dashboard + Backend | Implemented and tested (unit + emulator API) | `health-reports.test.js`, `tests/test_reports_api.py` | Open in a real browser |
| Report generation, EN/AR PDF | Backend | Implemented and tested | `tests/test_reports_foundation.py`, rendered PDFs inspected visually | — |
| Automatic delivery by link, unlink, relink, multi-doctor | Backend | Implemented and tested (unit + emulator) | `tests/test_reports_job.py`, `test_reports_api.py`, emulator end-to-end (22/22) | Production verification |
| 30-minute test mode | Backend | Implemented and tested | `tests/test_reports_test_runner.py`, emulator run | — |
| Scheduled production report job | Backend | Not implemented (no task, no hosted scheduler) | `schtasks` query found nothing | Create the task or a hosted scheduler |
| Patient "report ready" alert | Backend + Patient App | Implemented, disabled | `REPORTS_PATIENT_ALERTS=false` | Decide whether to enable |
| Hosted backend / production deployment | Backend | Not implemented | no deployment config | Hosting, public URL, HTTPS |
| Firestore rules for weights in the live project | Firebase | Unknown / needs verification | rules not deployed by this work | Check the console / deploy |

## 2. Automated tests (re-run 2026-12-16)

| Suite | Command | Result |
|---|---|---|
| Backend | `backend: .venv\Scripts\python -m pytest -q` | **383 passed** (18 files, fake in-memory Firestore) |
| Patient App | `patient_interface: flutter test` | **279 passed** (18 files) |
| Caregiver App | `caregiver_app: flutter test` | **50 passed** (7 files) |
| Doctor Dashboard | `doctor_dashboard: npm test` | **307 passed** (23 `node:test` files) |
| Static analysis | `flutter analyze` | Patient: no issues (2026-12-15); Caregiver: no issues (2026-12-16) |

Since this run the Caregiver App has 3 more test files (reminders, reports, Firebase data). Re-run
`flutter test` there for the new total.
| Firestore rules | emulator tests (58 checks) | Passed during development, but **kept outside the repo** (temporary folder) |
| Report delivery end-to-end | Firebase emulators + real backend over HTTP | 22/22 passed (2026-12-15), **emulator only** |

## 3. Build status

| App | Build | Notes |
|---|---|---|
| Patient App | Debug APK built 2026-12-15 23:54 (after the chatbot removal) | Installed on the OPPO CPH2219 with `adb install -r` (success). Launch check **inconclusive**: another app (`com.example.diabetes_app`) was in front, and DMS showed a black first frame. **Re-check by hand.** |
| Caregiver App | Debug APK dated 2026-12-09 | Mock or Firebase mode of that build: Unknown |
| Doctor Dashboard | No build step | Serve statically |
| Backend | No build | Run with uvicorn; `/health` answered 200 on 2026-12-15 |

## 4. Known bugs and limitations

1. **Dashboard calls a missing route.** `api.js markReportSeen` POSTs `/patients/{n}/reports/{rid}/seen` in API
   mode, and `reports.js` awaits it before drawing. The backend has no such route, so opening an in-browser
   weekly report (`reports.html?p=&r=`) in API mode is expected to fail. Evidence is from the code; **not
   reproduced in a browser.**
2. **Relinking brings back old clinical data.**
   * Consultations and review "acks" live under `doctors/{d}/patients/{p}/…`. Unlinking deletes only the link
     document, so they reappear when the same doctor links again.
   * The conversation (`conversations/{d}_{p}`) is reused, so the chat history and prescriptions return too.
   * After an unlink the patient can still read the old conversation.

   Health reports are correctly **not** restored.
3. **No unlink UI** in the dashboard or the Patient App; only the admin script.
4. **Backend only on localhost.**
   * The Patient App's `BACKEND_URL` defaults to `http://127.0.0.1:8000/api/v1`.
   * On a phone, link codes, health reports and email change need `adb reverse tcp:8000 tcp:8000` and the
     backend running on the computer.
   * The dashboard's `apiBaseUrl` is hard-coded to the same address.
5. **Live rules deployment unknown**, especially the `weights` rules. If they are not deployed, weight saves
   fail in production.
6. Link-code failure throttling is in memory, per process (it resets on restart).
7. `PatientOut.sex` is always null and gender is never collected. The PDF therefore never shows gender.
8. `doctor_reminder` and (by default) `report_ready` patient alerts are never written by the backend.
9. Caregiver App used to default to **mock data**. The default is now Firebase; invented data needs
   `--dart-define=BACKEND=mock`. An APK built before this change may still be in mock mode: rebuild it.
10. No push notifications. Caregiver alerts arrive only while the app is open.
11. Meals, insulin logs, symptoms and HbA1c records are not stored anywhere.
12. **Stale comments and documentation** (code is correct; text is out of date):
    * `firebase/firestore.rules` header and `firebase/README.md` say there is no server.
    * `doctor_dashboard/README.md` "Not functional yet" lists features that now work.
    * `doctor_dashboard/js/data/http.js` header says reminders are not implemented.
    * `backend/app/core/config.py` says the Patient App has no text for `report_ready` (it now has).
    * `backend/app/reports/enrollment.py` mentions "granting or revoking sharing" (consent was removed).
    * `caregiver_app/lib/caregiver/caregiver_module.dart` mentions a non-existent `ApiCaregiverRepository`.
    * `patient_interface/lib/repositories.dart` header says the app uses example instances "until real ones
      exist".

## 5. Manual tests still required

* On the phone (backend running + `adb reverse`):
  * the four-tab layout after the chatbot removal;
  * Health reports list and PDF (EN and AR);
  * the link-code notice;
  * redeeming a real code.
* Mi Smart Scale 2: several weigh-ins in a row on the OPPO; a saved weight appears in the dashboard.
* Live Firebase rules: confirm the deployed rules match `firebase/firestore.rules`, or deploy deliberately.
* Dashboard in a real browser (API mode):
  * the Health reports (PDF) section: Open, Download, New badge, 404 after an unlink;
  * opening `reports.html?p=&r=` (suspected bug 1).
* Caregiver App built with `BACKEND=firebase`: register with an invited email, see readings, receive a critical
  alert and an SOS, call.
* A real report run against the live project (`run_reports --dry-run` first), only when intended.

## 6. External dependencies

| Feature | Depends on |
|---|---|
| Everything | The Firebase project (Auth + Firestore) and internet |
| Doctor link, email change, health reports, everything on the dashboard | The backend running and reachable |
| Weight by scale | A Mi Smart Scale 2 (XMTZC04HM), a BLE-capable phone, Bluetooth permission |
| Reminder notifications | Notification permission on the phone |
| Calling the patient (caregiver) | A phone dialer |
| Report PDFs | Bundled IBM Plex Sans Arabic font (in the repo) |
