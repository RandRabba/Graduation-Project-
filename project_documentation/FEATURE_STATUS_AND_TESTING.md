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
| Email/password sign-up, login, profile, forgot / change password | Patient App | Implemented and tested | `auth.dart`, `auth_screen.dart` (`ForgotPasswordScreen`, `ChangePasswordScreen`), `test/auth_test.dart`, `test/account_and_readings_test.dart` | Try forgot and change password against the real Firebase |
| Email change through the backend | Patient App + Backend | Implemented and tested | `email_change.dart`, `PUT /me/email`, `tests/test_email_change.py`, `auth_email_change_test.dart` | — |
| Manual glucose entry, history, alerts | Patient App | Implemented and tested | `manual_reading.dart`, `firestore_glucose_test.dart`, `reading_delete_alert_test.dart`; deleting a reading with its alert tried by hand in Chrome with the real Firebase and the test patient on 2026-12-24 (one High reading, 200 mg/dL: the badge went 19 → 20 → 19, the alert left the list, the new question text showed; that text has changed again since); Sensor / Manual cards: `sensor_mode_selector_test.dart`, and checked by hand on the phone (OPPO CPH2219) on 2026-12-25 in English at normal text size and in Arabic at normal and at the largest system text size (every word complete) | Limits of deleting a reading: see §4, item 13; large system text: see §4, item 14 |
| Dexcom G7 pairing / live CGM data | Patient App | Simulated/demo | `SensorSession.pair()` has a `TODO` | Real sensor integration |
| Mi Smart Scale 2 over BLE | Patient App | Implemented and tested (unit); real-device reliability: Unknown / needs verification | `mi_scale_test.dart`, `scale_session_test.dart` | Repeated weigh-ins on the physical phone |
| Manual weight entry, weight history, BMI | Patient App | Implemented and tested | `weight_test.dart`, `weight_screens_test.dart` | — (live rules: see §4, item 5) |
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
| Chat paywall / purchase | Patient App | Removed (the chat opens directly) | `doctor_chat_screen.dart`, `doctor_chat_live_test.dart` | — |
| Doctor instructions | Patient App + Caregiver App + Backend + Dashboard | Removed (2026-12-24): the doctor and the patient talk through the chat | `tests/test_patients.py` (`test_the_removed_instruction_routes_answer_404`) | None. Old instruction documents (`conversations/{d}_{p}/instructions`) stay in Firestore; nothing reads or writes them. The Firestore rules block for them was left unchanged on purpose |
| Health reports screen + PDF viewer | Patient App | Implemented and tested (widget tests with fakes) | `health_reports_test.dart` (17 tests) | Device check with the real backend |
| Chatbot | Patient App | Removed (not implemented) | `ai_screen.dart` deleted, no references | None (the removal is committed) |
| Language / theme persistence | Patient App | Not implemented | `AppSettings` "in memory only" | — |
| Caregiver register/login (Firebase) | Caregiver App | Implemented and tested (unit) | `test/auth_test.dart` | Real-Firebase manual test |
| Caregiver readings, chart, alerts, read state | Caregiver App | Implemented but not fully tested | `firebase_caregiver_session.dart`, `alerts_read_test.dart` | Real-Firebase manual test |
| Caregiver reminders (read-only) and health reports | Caregiver App | Implemented and tested (unit, fake Firestore) | `reminder_math.dart`, `glucose_math.dart`, `reminders_test.dart`, `reports_test.dart`, `firebase_data_test.dart` | Real-Firebase manual test |
| Caregiver HbA1c | Caregiver App | Simulated/demo (mock only; empty in Firebase mode) | `firebase_caregiver_repository.dart` returns empty | HbA1c has no data source |
| Caregiver notification preferences | Caregiver App | Partially implemented (stored, unused) | `notification_prefs_test.dart` | Use them |
| Push notification of a new doctor message | Patient App + Backend | Implemented and tested (unit); delivery to a real phone: Unknown / needs verification | `backend/app/services/push.py`, `tests/test_inbox_and_push.py`, `patient_interface/lib/push.dart`, `test/push_test.dart` | Check it on a phone; Android only |
| Push notifications for caregivers (critical glucose, SOS) | Caregiver App | Not implemented | no `firebase_messaging` in `caregiver_app`; alerts arrive through the live listener while the app is open | Needs a sender and the project owner's decision |
| Doctor sign-in | Dashboard + Backend | Implemented and tested | `auth.test.js`, `tests/test_auth.py` | — |
| Link-code create/list/cancel | Dashboard + Backend | Implemented and tested | `linkcodes-api.test.js`, `tests/test_link_codes.py` | — |
| Unlink doctor–patient | Patient App + Backend (+ admin script) | Implemented and tested | `POST /me/doctor/unlink`, `doctor_link_screen.dart`, `doctor_connection.dart`, `tests/test_patient_unlink.py` (20 tests), `test/doctor_unlink_test.dart` (23 tests); tried by hand on a phone with the real Firebase on 2026-12-19 | Wrong-code message, Arabic look and the 409 with a second doctor were not tried by hand; the dashboard has no unlink |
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
| Scheduled production report job | Backend | Partially implemented: an hourly Windows Task Scheduler task on the project owner's laptop (her report, not checked from the repo); no hosted scheduler | `backend/README.md` (Task Scheduler), `scripts/run_reports.cmd` | A hosted scheduler, so it runs without that laptop |
| Patient "report ready" alert | Backend + Patient App | Implemented, disabled | `REPORTS_PATIENT_ALERTS=false` | Decide whether to enable |
| Hosted backend / production deployment | Backend | Not implemented | no deployment config | Hosting, public URL, HTTPS |
| Firestore rules for weights in the live project | Firebase | In the live rules on 2026-12-26 (compared by reading) | §4, item 5 | — |
| Firestore rule: the patient deletes the caregiver's notification with the reading | Firebase | Implemented and tested; published on 2026-12-26 | `firebase/firestore.rules`; emulator tests (§2); tried by hand on a phone with test accounts on 2026-12-26 (§4, item 13) | — |

## 2. Automated tests (re-run 2026-12-24; Patient App 2026-12-26)

| Suite | Command | Result |
|---|---|---|
| Backend | `backend: .venv\Scripts\python -m pytest -q` | **449 passed** (fake in-memory Firestore; 2026-12-24) |
| Patient App | `patient_interface: flutter test` | **497 passed** (2026-12-26: 389 older tests + 79 for large text and layout + 13 for Help & support + 2 for the texts of §4, item 15 + 14 for deleting a reading, §4, item 13) |
| Caregiver App | `caregiver_app: flutter test` | **115 passed** (2026-12-24) |
| Doctor Dashboard | `doctor_dashboard: npm test` | **371 passed** (2026-12-24) |
| Sensor simulator | `sensor_simulator: npm test` | **10 passed** (last reported 2026-12-19) |
| Static analysis | `flutter analyze` | Patient: no issues (2026-12-26); Caregiver: no issues (2026-12-24) |

The simulator was not touched by the latest changes, so its number is the last reported one.
| Firestore rules | emulator tests (58 checks) | Passed during development, but **kept outside the repo** (temporary folder) |
| Firestore rules of `caregiverNotifications` | emulator tests (74 checks: 37, each with the new and the old rules) | 74/74 passed (2026-12-26) on the local emulator with a demo project, **not the live project**; **kept outside the repo** |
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
   * After an unlink the patient can still read the old conversation. The app reads the medicines and today's doses
     through that conversation, so they stay visible too. Whether they should stop after an
     unlink is **not decided** (project owner).

   Health reports are correctly **not** restored.
3. **Unlink exists in the Patient App** (and in the admin script), not in the dashboard.
4. **Backend only on localhost.**
   * The Patient App's `BACKEND_URL` defaults to `http://127.0.0.1:8000/api/v1`.
   * On a phone, link codes, health reports and email change need `adb reverse tcp:8000 tcp:8000` and the
     backend running on the computer.
   * The dashboard's `apiBaseUrl` is hard-coded to the same address.
5. **Live rules.** On 2026-12-26 the Rules tab of the Firebase console was compared with
   `firebase/firestore.rules` by reading it (not with a tool): the same, including the `weights` rules. That was before
   the new delete rule of item 13. That rule was published by hand later the same day, by pasting the file from `main`
   into the Rules tab, after saving a copy of the old live rules. The live rules were **not compared again** after that.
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
13. **Deleting a reading also deletes the caregiver's notification: fixed** (2026-12-26), in the Patient App and in
    `firebase/firestore.rules`. The rule was published to the live Firebase project the same day.
    * **Tried by hand on a phone on 2026-12-26** (real Firebase, test accounts: a test patient and a test caregiver):
      * Before the rule was published: deleting a critical typed reading showed "Something went wrong. Please try
        again." and deleted nothing. The reading stayed in the list.
      * After it was published: deleting a critical typed reading removed the reading and its caregiver notification.
      * With an SOS notification already in the Caregiver App, a critical typed reading (300 mg/dL) was saved and then
        deleted. Its notification went and the SOS notification stayed.
    * **What the patient can delete:** a reading they typed or one the simulator made (Profile › All readings). Sensor
      and meter readings cannot be deleted in the app, so their alerts and notifications stay. This is a product rule.
    * **What goes with it:** the caregiver's notification of that reading (`caregiverNotifications`) and the alert in
      the patient's own list (`patients/{uid}/alerts/{readingId}`). SOS, report alerts and everything about other
      readings stay (`FirestoreGlucoseRepository.delete`, `reading_delete_alert_test.dart`).
    * **Both or nothing:** the reading and the caregiver's notification are deleted together. If one cannot be deleted,
      neither is, and the patient sees an error. If only the patient's own alert cannot be deleted, that alert stays.
    * **The rule:** the patient can delete only their own critical notification of a typed or simulator reading, and only
      together with the reading or after it. Never an SOS.
    * **Doctor dashboard** (unchanged): it works out alerts in the browser from the existing readings, so the alert
      of a deleted reading disappears at the next load.
    * **Same second:** the id of a reading uses the second it was taken (an earlier version of this text said the minute).
      A corrected reading is typed later, so it gets its own id and its own notification.
    * **Known limitations:**
      * The caregiver may have already seen the notification or acted on it. It then disappears from their list without
        an explanation.
      * The patient can also delete the reading of a real emergency. The caregiver then loses that notification.
      * The app must ask the server for the notification first, so deleting a typed or simulator reading fails without
        a connection.
      * In a Firebase project without this rule, deleting a typed critical reading that has a notification shows an
        error and deletes nothing.
      * Old notifications without a `readingId`, and the notifications and alerts of readings deleted before this change,
        stay: real data was not cleaned up.
      * If a notification is deleted at the same moment as the caregiver taps "Mark all as read", that whole change can
        fail, and the others can show as unread again after a restart. This is from reading the code, not seen in use.
    * **Before this fix, checked by hand on 2026-12-25** (OPPO CPH2219, real Firebase, test patient): a manual reading of
      36 mg/dL (critical low) was saved. The caregiver received the notification and the doctor dashboard showed the
      alert. After the reading was deleted in All readings, the doctor's alert disappeared and the caregiver's
      notification stayed.
14. **Large system text: fixed in the Patient App** (2026-12-25), on the screens the layout tests open, in English and
    Arabic, at text ×1.0, ×1.5 and ×2.0 on 320 and 360 dp (`layout_en_test.dart`, `layout_ar_test.dart`; rules in
    `PATIENT_APP.md` §4). Phone checks and what is left:
    * **Checked by hand on the phone on 2026-12-25** (OPPO CPH2219, system text ×1.6, real Firebase, test patient).
      Nothing was cut or split at that size, and no small box was seen inside "mg/dL".
      * In Arabic: Summary (latest-reading card, period tabs, time in range, the four tiles, trend selector with its
        7 measurements and tabs, Daily logs, weight card with the +0.15 sign), the Meals strip, All readings (rows,
        delete dialog, cancel), Weight history and the enter-weight screen, the Mi Smart Scale screen, Sensor (pairing
        step 3, warm-up view, Sensor details), Reminders (list, Add reminder, saving one) and Notifications.
      * In English: the top of Summary and the trend card, and Sensor with a paired sensor.
      * In English and Arabic, dark mode: the Help & support page, every card, opened from its row in Profile. (That
        the row has no "Soon" badge is covered by a test, not by a phone photo.)
      * In Arabic: the top of Profile with a long email address; the email wraps after the "@".
      * Function only, with no photo of the layout: Change email (then signing in with the new email) and Change
        password both worked.
      * In English only, dark mode: Profile › Personal information, Change password and My medications opened and nothing
        was cut. No password was typed on Change password this time (its function: see the bullet above).
      * In English, dark mode: the manual reading field with "256" typed (keyboard open, not saved); the number fits.
      * In English, dark mode: the Help & support card "Reminders and notifications"; "tap +." stays on one line, so the
        no-break space works.
      * In Arabic: the Sensor tab with no sensor paired; on the Dexcom drawing, the word "Dexcom" stays inside the
        device.
    * **Not checked on the phone yet:** see the list in §5.
    * **On purpose:** the words on the Dexcom drawing keep a fixed size, because they are part of the picture. The note
      of a reminder in the list is a two-line preview; a tap opens all of it. The bottom bar labels stop growing at
      ×1.3 and app bar titles at ×1.34. The number on the weight dial shrinks a little at ×2.0 to fit the dial (at
      320 dp from 46 to 38 dp, still drawn at 76 px).
    * **Known limit:** a long email address on the caregiver screen can still break in the middle of a word.
      `caregiver_screen.dart` was left alone because it also holds the SOS code.
    * **Not checked at large text:** the page that opens from the "Next plan" card.
    * **Product decisions, not layout bugs:** some controls only say "This feature isn't available yet": "More" and the
      + buttons of insulin and medication in Daily logs. ("Help & support" in Profile is now a real read-only page:
      fixed text, in English and Arabic.)
15. **Three wrong texts of the Patient App: fixed** (2026-12-25), in English and Arabic (`app_texts_test.dart`).
    * **"About DMS"** (`about_body`) said the app helps you pair the Dexcom G7, analyze your meals and chat about general
      health questions. Pairing is only a demo, the meal analysis is only a sample, and the chatbot was removed. It now
      says the app helps you keep your glucose readings, weight and reminders in one place, and share your glucose
      readings with your doctor.
    * **The Notifications subtitle** (`alerts_subtitle`) promised "reminders and updates from your doctor", but no code
      creates a notification from the doctor in that list. ("Health report ready" comes from the backend's report job
      and is off by default.) It now names only the glucose warnings and the emergency SOS you sent.
    * **The empty Notifications list** (`no_alerts_body`) said a notification appears when "your doctor assigns a
      reminder". No code creates one: the doctor's reminders appear in Reminders. It now names only a reading out of
      range and an SOS you send.
16. **Meals are kept in memory only** (Patient App) and are lost when the app restarts.
17. **Only the Patient App stops a patient from deleting or changing sensor readings** (known limitation, not fixed).
    * The app offers delete only for typed and simulator readings (`GlucoseReading.canDelete`) and has no way to edit a
      reading.
    * The Firestore rules (`patients/{pid}/readings` in `firebase/firestore.rules`) let the owner create, update and
      delete any reading, without checking its source or value. A modified client, signed in as the patient, could
      delete, change or invent a sensor reading.
    * Tightening the rules needs the project owner's approval and a manual deploy. It is not done.

## 5. Manual tests still required

* On the phone (backend running + `adb reverse`):
  * the four-tab layout after the chatbot removal;
  * Health reports list and PDF (EN and AR);
  * the link-code notice;
  * redeeming a real code;
  * unlinking and linking again (done by hand on 2026-12-19: unlink, relink with a new code, same chat). Still to
    try: a wrong code, the Arabic (right-to-left) look of the link screen, and the refusal with a second doctor.
* Patient App with large system text (what was already checked on 2026-12-25 is in §4, item 14). Not checked on the
  phone yet:
  * the meal tile and meal details (needs a real meal analysis);
  * the weigh-in dial with a real scale reading;
  * the sign in, sign up and doctor link screens.
* Mi Smart Scale 2: several weigh-ins in a row on the OPPO; a saved weight appears in the dashboard.
* Dashboard in a real browser (API mode):
  * the Health reports (PDF) section: Open, Download, New badge, 404 after an unlink;
  * opening `reports.html?p=&r=` (suspected bug 1).
* Caregiver App built with `BACKEND=firebase`: register with an invited email, see readings, receive a critical
  alert and an SOS, call.
* A real report run against the live project (`run_reports --dry-run` first), only when intended.

### How to publish the delete rule

It was published on 2026-12-26 (§4, items 5 and 13). To do it again, for example in another Firebase project, use this
order: the rule must be live before the app update is installed.

1. In the Firebase console, open Firestore › Rules and save a copy of the live rules.
2. Compare them with `firebase/firestore.rules`. Only the `allow delete` rule of `caregiverNotifications` and the comment
   above it should be new. If anything else is different, stop and decide about that first.
3. Publish the rules: paste the file in the console, or run `firebase deploy --only firestore:rules` in `firebase/`.
4. Wait a few minutes.
5. Install the new Patient App.
6. With a test patient and a test caregiver:
   * save a critical typed reading and check that the caregiver gets the notification;
   * delete the reading and check that the notification disappears;
   * send an SOS and check that it stays.

## 6. External dependencies

| Feature | Depends on |
|---|---|
| Everything | The Firebase project (Auth + Firestore) and internet |
| Doctor link, email change, health reports, everything on the dashboard | The backend running and reachable |
| Weight by scale | A Mi Smart Scale 2 (XMTZC04HM), a BLE-capable phone, Bluetooth permission |
| Reminder notifications | Notification permission on the phone |
| Calling the patient (caregiver) | A phone dialer |
| Report PDFs | Bundled IBM Plex Sans Arabic font (in the repo) |
