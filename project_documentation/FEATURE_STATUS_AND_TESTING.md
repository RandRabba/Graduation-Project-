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
| Email/password sign-up, login, profile, forgot / change password | Patient App | Implemented and tested | `auth.dart`, `auth_screen.dart` (`ForgotPasswordScreen`, `ChangePasswordScreen`), `test/auth_test.dart`, `test/account_and_readings_test.dart`; forgot password (2026-12-19) and change password (2026-12-23) tried by hand on the real Firebase | — |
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
| Doctor link (redeem code; one doctor per patient) | Patient App + Backend | Implemented and tested | `doctor_link_test.dart`, `tests/test_link_codes.py`, `tests/test_patient_unlink.py` (409 for a second doctor), emulator end-to-end | QR scanning not implemented |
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
| Push notification of a new doctor message | Patient App + Backend | Implemented and tested (unit); delivery to a real phone: Unknown / needs verification | `backend/app/services/push.py`, `tests/test_inbox_and_push.py`, `patient_interface/lib/push.dart`, `test/push_test.dart` | Check it on a phone; Android only |
| Push notifications for caregivers (critical glucose, SOS) | Caregiver App | Not implemented | no `firebase_messaging` in `caregiver_app`; alerts arrive through the live listener while the app is open | Needs a sender and the project owner's decision |
| Doctor sign-in | Dashboard + Backend | Implemented and tested | `auth.test.js`, `tests/test_auth.py` | — |
| Link-code create/list/cancel | Dashboard + Backend | Implemented and tested | `linkcodes-api.test.js`, `tests/test_link_codes.py` | — |
| Unlink doctor–patient | Patient App + Backend (+ admin script) | Implemented and tested | `POST /me/doctor/unlink`, `doctor_link_screen.dart`, `doctor_connection.dart`, `tests/test_patient_unlink.py` (20 tests), `test/doctor_unlink_test.dart` (23 tests); tried by hand on a phone with the real Firebase on 2026-12-19 | Wrong-code message, Arabic look and the 409 with a second doctor were not tried by hand; the dashboard has no unlink |
| Patient list, file, monitoring, statistics | Dashboard | Implemented and tested | `overview.test.js`, `glucose-tab.test.js`, `health-trends.test.js`… | — |
| Weight card | Dashboard + Backend | Implemented and tested | `weights.test.js`, `weights-api.test.js`, `tests/test_weights.py` | — |
| SOS shown to the doctor | Dashboard + Backend | Implemented and tested | `sos-api.test.js` | — |
| Critical alert of a deleted reading shown to the doctor | Dashboard + Backend | Implemented and tested | `GET /patients/{n}/deleted-alerts`, `tests/test_deleted_alerts.py`, `deleted-alerts.test.js`; tried by hand on the real Firebase on 2026-12-23 | Limits: see §4, issue 13 |
| Consultations, prescription sync | Dashboard + Backend | Implemented and tested | `consultations-api.test.js`, `tests/test_clinical.py` | — |
| Meals, consultation requests (dashboard) | Dashboard + Backend | Not implemented (backend answers `[]`) | `patients.py` `_NOT_STORED_YET` | Data source |
| Protocols | Dashboard | Simulated/demo (bundled drafts) | `core/protocols.js` | Clinically approved protocols |
| Doctor profile extra fields | Dashboard | Partially implemented (browser storage only) | `pages/profile.js` | Backend storage |
| In-browser weekly reports | Dashboard | Implemented but not fully tested; **suspected bug in API mode** (see §4) | `pages/reports.js` | Fix or remove the `/seen` call |
| Health report PDFs (dashboard section) | Dashboard + Backend | Implemented and tested (unit + emulator API) | `health-reports.test.js`, `tests/test_reports_api.py` | Open in a real browser |
| Report generation, EN/AR PDF | Backend | Implemented and tested | `tests/test_reports_foundation.py`, rendered PDFs inspected visually | — |
| Automatic delivery by link, unlink, relink, multi-doctor | Backend | Implemented and tested (unit + emulator) | `tests/test_reports_job.py`, `test_reports_api.py`, emulator end-to-end (22/22) | Production verification |
| 30-minute test mode | Backend | Implemented and tested | `tests/test_reports_test_runner.py`, emulator run | — |
| Scheduled production report job | Backend | Partially implemented: an hourly Windows Task Scheduler task on the project owner's laptop (her report, not checked from the repo); no hosted scheduler | `backend/README.md` (Task Scheduler), `scripts/run_reports.cmd` | A hosted scheduler, so it runs without that laptop |
| Patient "report ready" alert | Backend + Patient App | Implemented, disabled | `REPORTS_PATIENT_ALERTS=false` | Decide whether to enable |
| Hosted backend / production deployment | Backend | Not implemented | no deployment config | Hosting, public URL, HTTPS |
| Firestore rules for weights in the live project | Firebase | Unknown / needs verification | rules not deployed by this work | Check the console / deploy |

## 2. Automated tests (backend and dashboard re-run 2026-12-23)

| Suite | Command | Result |
|---|---|---|
| Backend | `backend: .venv\Scripts\python -m pytest -q` | **492 passed** (fake in-memory Firestore; 2026-12-23) |
| Patient App | `patient_interface: flutter test` | **352 passed** (2026-12-19) |
| Caregiver App | `caregiver_app: flutter test` | **115 passed** (last reported 2026-12-19) |
| Doctor Dashboard | `doctor_dashboard: npm test` | **384 passed** (2026-12-23) |
| Sensor simulator | `sensor_simulator: npm test` | **10 passed** (last reported 2026-12-19) |
| Static analysis | `flutter analyze` | Patient: no issues (2026-12-19); Caregiver: no issues (2026-12-16) |

The Patient App, the Caregiver App and the simulator were not touched by the deleted-alerts change, so their numbers
are the last reported ones.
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
   * After an unlink the patient can still read the old conversation. The app reads the medicines, today's doses
     and the instructions through that conversation, so they stay visible too. Whether they should stop after an
     unlink is **not decided** (project owner).

   Health reports are correctly **not** restored.
3. **Unlink exists in the Patient App** (and in the admin script), not in the dashboard.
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
10. The caregiver gets no push notification: caregiver alerts arrive only while the Caregiver App is open. (The
    patient does get a push when the doctor writes in the chat.)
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
13. **A deleted reading keeps its alerts.** The patient can delete a reading they typed (Profile › All readings).
    Only the reading document is removed (`GlucoseHistoryScreen._delete`, `FirestoreGlucoseRepository.delete`).
    The alert it raised in `patients/{uid}/alerts` and a critical caregiver notification stay, so a caregiver may
    still see an alert whose reading is gone from the list. Keeping these two is on purpose (decided with the project
    owner). No automatic test for this part: the Patient App has no Firestore fake that could prove it, so it is read
    from the code.

    The doctor also sees the **critical** ones, labelled "Patient deleted this reading": in Notifications, in the
    patient file and in the in-browser report (`GET /patients/{n}/deleted-alerts`; `tests/test_deleted_alerts.py`,
    `deleted-alerts.test.js`). The deleted reading is in no average, chart or patient status. Limits:
    * Only `critical_low` and `critical_high`. A deleted Low or High (not critical) reading still takes its alert
      away from the doctor.
    * Only readings the patient typed in (ids starting with `manual-`). Simulator readings and unknown origins are
      never shown.
    * Only readings of the last 10 days, the same period as the dashboard's other glucose alerts.
    * A mistyped reading that the patient deletes also shows to the doctor as a critical alert, with the label.

## 5. Manual tests still required

* On the phone (backend running + `adb reverse`):
  * the four-tab layout after the chatbot removal;
  * Health reports list and PDF (EN and AR);
  * the link-code notice;
  * redeeming a real code;
  * unlinking and linking again (done by hand on 2026-12-19: unlink, relink with a new code, same chat). Still to
    try: a wrong code, the Arabic (right-to-left) look of the link screen, and the refusal with a second doctor.
* Mi Smart Scale 2: several weigh-ins in a row on the OPPO; a saved weight appears in the dashboard.
* Live Firebase rules: confirm the deployed rules match `firebase/firestore.rules`, or deploy deliberately.
* Dashboard in a real browser (API mode):
  * the Health reports (PDF) section: Open, Download, New badge, 404 after an unlink;
  * opening `reports.html?p=&r=` (suspected bug 1).
* Caregiver App built with `BACKEND=firebase`: register with an invited email, see readings, receive a critical
  alert and an SOS, call.
* A real report run against the live project (`run_reports --dry-run` first), only when intended.

### Done by hand on the real Firebase

| Date | Test |
|---|---|
| 2026-12-19 | Patient App: forgot password |
| 2026-12-23 | Patient App: change password |
| 2026-12-23 | Patient App: delete a reading |
| 2026-12-23 | Doctor Dashboard: a deleted critical manual reading shows as a "Critical glucose" notification labelled "Patient deleted this reading"; its review page shows a sentence instead of an empty table; the patient's status stayed Normal |

## 6. External dependencies

| Feature | Depends on |
|---|---|
| Everything | The Firebase project (Auth + Firestore) and internet |
| Doctor link, email change, health reports, everything on the dashboard | The backend running and reachable |
| Weight by scale | A Mi Smart Scale 2 (XMTZC04HM), a BLE-capable phone, Bluetooth permission |
| Reminder notifications | Notification permission on the phone |
| Calling the patient (caregiver) | A phone dialer |
| Report PDFs | Bundled IBM Plex Sans Arabic font (in the repo) |
