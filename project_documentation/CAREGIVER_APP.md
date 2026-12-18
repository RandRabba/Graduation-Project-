# Caregiver App (`caregiver_app/`)

A Flutter app for a family member or caregiver whom the patient invited. Everything the caregiver sees is
**read-only**: they never add or edit health data. Languages: English and Arabic (RTL)
(`lib/caregiver/l10n/app_strings.dart`). It has the same visual style as the Patient App.

Dependencies: `firebase_core`, `firebase_auth`, `cloud_firestore`, `flutter_svg`, `url_launcher` (phone dialer).
There is **no** `http` (the app never calls the backend) and **no** push notifications.

## 1. Two data modes (important)

`lib/main.dart` chooses the data source at compile time:

| Run with | Data | Sign-in |
|---|---|---|
| default (`BACKEND` not set → `firebase`) | `FirebaseCaregiverRepository` + `FirebaseCaregiverSession`: the real Firebase project | Firebase Authentication |
| `--dart-define=BACKEND=mock` | `MockCaregiverRepository`: built-in demo data, nothing leaves the app | `MockCaregiverAuth` (nothing is checked against a server) |

`--dart-define=DEMO=true` also shows prototype controls (theme, language, data states).

**Only `BACKEND=mock` shows demo data.** Any other value counts as Firebase, so a typo cannot show invented
data by accident. The existing debug APK (`build/app/outputs/flutter-apk/app-debug.apk`, built 2026-12-09)
was made before Firebase became the default; which mode it was built with is **Unknown**, so rebuild it before
showing it.

The module (`CaregiverModule`) is self-contained and could be pushed from another app. A doc comment mentions an
`ApiCaregiverRepository`, but **no such class exists**.

## 2. Screens and navigation

`CaregiverShell` has four tabs. Each tab has its own navigator, so the bottom bar stays visible on sub-screens.

| Tab | Screen | Content |
|---|---|---|
| Home | `home/home_screen.dart` | Greeting, latest reading, latest alerts, quick access (Instructions, Reminders, Reports, Patient info), time in range and glucose curve with range tabs |
| Readings | `readings/readings_screen.dart` | Glucose history (read-only) |
| Alerts | `alerts/alerts_screen.dart` (+ `alert_detail_screen.dart`) | New alerts first, then history; the tab shows the unread count. Opening marks the alert seen, never "resolved". "Mark all as read" |
| Profile | `profile/profile_screen.dart` | Caregiver's own name and phone (editable), the connection to the patient, notification preferences, change password, privacy, help, disconnect, sign out |

Other screens:
* Auth: `login_screen.dart`, `register_screen.dart`.
* Patient: `patient_info_screen.dart`, `instructions_screen.dart`.
* `reminders_screen.dart`.
* Reports: `reports_screen.dart`, `report_detail_screen.dart`.

## 3. Behaviour in Firebase mode (verified in `firebase_caregiver_session.dart` / `firebase_caregiver_repository.dart`)

### Authentication and account

* **Register** with the email the patient invited. The app creates the Auth user, then
  `users/{uid}` = `{role:'caregiver', email, …}`.
  * The rules allow a caregiver profile only if `links/{thatEmail}` exists.
  * Without an invitation the profile write fails, and the Auth user is deleted.
* **Sign in**: if the account's role is not `caregiver`, the outcome is `patientAccount` and the caregiver
  dashboard is not opened.
* Password reset email (`sendPasswordResetEmail`) and change password (re-authenticate, then
  `updatePassword`) are implemented.
* The caregiver's name and phone are saved in their own `users/{uid}`.

### Patient linking and relationship

* The relationship is the patient's invitation `links/{caregiverEmail}`. The app listens to it live.
  * `pending` → the app claims it: `status:'active'`, `caregiverUid`, `claimedAt`.
  * Document deleted (the patient removed the caregiver, or the caregiver pressed Disconnect) → the
    "no linked patient" state.
* There is one patient per caregiver email, and one caregiver per patient.
* The caregiver cannot choose what they see. Glucose visibility follows the patient's `shareGlucose` flag (always
  `true` today, see `PATIENT_APP.md`).

### Data displayed

| Data | Firebase mode | Source |
|---|---|---|
| Patient profile (name, diabetes type, phone…) | Yes | `users/{patientUid}` (rule: linked caregiver may read) |
| Latest reading, history, chart, time in range, summary | Yes, only while `shareGlucose` is true | live listener on `patients/{pid}/readings` (newest 500) |
| Alerts | Yes: critical glucose + SOS only | live listener on `caregiverNotifications where caregiverEmail == me` (newest 100) |
| Mark alerts read | Yes (`read:true`, the only field the rules let a caregiver change) | `caregiverNotifications/{id}` |
| Notification preferences (high, low, repeated, reminder updates) | Stored only (`users/{uid}.notificationPrefs`); **nothing reads them** | own profile |
| Reminders (read-only) | Yes, only while `shareGlucose` is true (the app shows them only then, although the rules would let any linked caregiver read them) | live listener on `patients/{pid}/reminders` (up to 200); mapped in `services/reminder_math.dart`. Status: done / off come from the patient's own flags, missed is a one-time reminder whose time passed, and a daily or weekly one always shows as upcoming at its next time (the patient app stores no "done today") |
| Health reports (daily 7, weekly 4, monthly 3) | Yes, only while `shareGlucose` is true | worked out in the app from the same readings as the chart (`buildReports` in `services/glucose_math.dart`), not read from anywhere. A day, week or month without readings has no report. There is no PDF download (the PDF reports are the doctor's document). Simulator readings count, like they do in the chart. When the patient has more than 500 readings, a report that would start before the oldest loaded reading is left out. Not linked to the backend's PDF reports |
| HbA1c | **Not connected** (always null): no lab value is stored anywhere, and an estimate from a few finger-prick readings would mislead | — |
| Doctor instructions | **Not connected** (always empty): the rules let only the patient read `conversations/*/instructions`. Showing them needs a rules change (deployed by hand to the live project) and a patient consent choice | — |
| Weights | No access (the rules deny it) | — |

### Emergency / SOS

* The patient's SOS arrives as a `caregiverNotifications` document with `kind:'sos'` and the patient's note.
* **"Call now"** opens the phone dialer (`tel:`) with the emergency contact. In Firebase mode that is the
  patient's own phone number from their profile.
* Alerts appear only while the app is running (Firestore listener). There are **no push notifications** when
  the app is closed.

### Permissions and authorization

All enforcement is done by `firebase/firestore.rules` (see `BACKEND_AND_FIREBASE.md`). The app itself also
filters. The `AccessLevel` enum (`basic`/`extended`) is a leftover: the controller always uses `extended`, and the
UI no longer branches on it.

## 4. Mock mode

`MockCaregiverRepository` / `MockCaregiverAuth` contain a full demo patient, including reports, reminders, HbA1c,
instructions and "repeated abnormal" alerts. **Those features exist only as demo data.**

## 5. Tests and build

* 7 test files, **50 tests, all passing** (re-run 2026-12-16): alerts read, strings, auth, formatters, glucose
  maths, notification preferences, and a widget test that the app opens on sign-in.
* 3 test files were added with the reminders and reports: `reminders_test.dart` (status, order, texts),
  `reports_test.dart` (windows, counts, trends, charts) and `firebase_data_test.dart` (the session and repository
  against a fake Firestore). Re-run `flutter test` for the new total.
* `flutter analyze`: no issues (2026-12-16).
* A debug APK dated 2026-12-09 exists. No new caregiver build was made in the latest work.
* Real-device and real-Firebase testing of the Caregiver App during this audit: **not done. Needs manual
  verification.**

## 6. Implemented / partial / not implemented

* **Implemented (Firebase mode):**
  * register with an invited email, sign in, role check;
  * password reset and change;
  * live link state, disconnect;
  * readings, chart and statistics (when shared);
  * critical glucose and SOS alerts with read state;
  * the patient's reminders (read-only) and the daily, weekly and monthly health reports (when shared);
  * call the patient;
  * own profile, notification preferences (stored only).
* **Partially implemented:** notification preferences (stored, not used); emergency contact (patient's own phone
  only).
* **Simulated / demo only:** HbA1c, instructions, repeated-abnormal alerts, everything in the mock mode.
* **Not implemented:** push notifications; access to the backend's health-report PDFs; choosing between
  several patients.
