# Patient App (`patient_interface/`)

Flutter app for patients. Package name `com.example.patient_interface`. Languages: English and Arabic (RTL), in
`lib/l10n.dart`. Light and dark theme in `lib/theme.dart`.

Dependencies (`pubspec.yaml`): `firebase_core`, `firebase_auth`, `cloud_firestore`, `firebase_messaging` (Android push when the doctor writes), `http`, `image_picker`,
`flutter_local_notifications`, `timezone`, `flutter_timezone`, `flutter_blue_plus` (BLE scale), `printing`
(PDF preview and share). There is **no** QR scanner and **no**
`shared_preferences`.

## 1. App structure and navigation

* `main.dart`: `CgmApp` initialises Firebase and creates the shared state objects. It shows a splash screen
  while the saved session is checked, then `LoginScreen` when signed out or `AppShell` when signed in.
* State is shared with small `ChangeNotifier`s through `AppScope<T>` (`app_state.dart`): `AppSettings`,
  `SensorSession`, `GlucoseTrendData`, `WeightData`, `MealLog`, `AuthSession`, `AlertInbox`, `ReminderList`
  and `CaregiverAssignment`.
* Data access goes through interfaces in `repositories.dart`. The real implementations are in
  `firestore_*.dart` and `firebaseRepositories()`. Demo implementations in `demo_data.dart` are used by tests.

### Bottom navigation (verified in `main.dart`, `_tabs`)

| Index | Tab | Screen |
|---|---|---|
| 0 | Sensor | `SensorScreen` |
| 1 | Summary | `SummaryScreen` |
| 2 | Meals | `MealsScreen` |
| 3 | Profile | `ProfileScreen` |

The tab bar is a floating rounded bar (`_NavBar`). Each tab gets an equal width (`Expanded`). The tabs are kept
alive in an `IndexedStack`. Screens switch tabs by index through an `onNavigate(int)` callback. A one-time guided
tour walks through the four tabs right after sign-up.

**Chatbot status: removed.** The removal is committed, and `lib/ai_screen.dart` is not in the repository.
There is no reference to `AiScreen`, `ai_screen`, `tab_ai` or `ask_chatbot` left in `lib/` or `test/`. The
chatbot-only strings were removed from `l10n.dart`; `ai_send` was kept because the doctor chat uses it.

Secondary screens are opened with `Navigator.push(MaterialPageRoute(...))`, mainly from Profile and Summary.

## 2. Features

### Authentication and account (`auth.dart`, `auth_screen.dart`, `email_change.dart`, `profile_screen.dart`)

* Email and password with Firebase Authentication. Sign-up creates the Firebase user, then the profile
  `users/{uid}` = `{role:'patient', email, fullName, phone, diabetesType, dateOfBirth ('YYYY-MM-DD' or ''),
  createdAt}`. If the profile cannot be written, the new Auth user is deleted.
* Sign-in loads the profile. A missing profile is created. An account whose role is not `patient` is signed out
  with an error.
* The profile (name, phone, date of birth, diabetes type) is edited in Profile › Personal information.
  **Gender is not collected anywhere.**
* Email change goes through the backend (`PUT /me/email`). The backend changes Auth and the profile together,
  then answers with a custom token, and the app signs in again.
* Password reset and change (`auth_screen.dart`): `ForgotPasswordScreen` (from the sign-in screen) sends Firebase's
  reset email, and `ChangePasswordScreen` changes the password after asking for the current one. Tests:
  `test/account_and_readings_test.dart`.

### Sensor and glucose (`sensor_screen.dart`, `manual_reading.dart`, `app_state.dart`, `firestore_repositories.dart`)

* The Sensor tab has two modes: "read from the sensor" and "type it in". The two cards at the top wrap their text, and
  go one under the other only when a word would not fit in half the width (measured, so it also holds for large system
  text). The sensor card's subtitle reads "From your sensor" / "من مستشعرك" and does not name Dexcom, because sensor
  pairing is a demo.
* **Dexcom G7 pairing is simulated.** The pairing sheet asks for a 4-digit code, and `SensorSession.pair()`
  stores the code and starts a 30-minute warm-up countdown. The code says
  `// TODO: hand code to your real Dexcom pairing logic (BLE / API)`. No CGM data is received from any device.
  The "live" view shows today's **stored** readings.
* **Manual glucose entry is real.** It saves to `patients/{uid}/readings/{source}-{unixSeconds}` with
  `{value, at, source:'manual', note?, timing?, createdAt}`. A reading that already exists counts as a duplicate.
* **Alerts** (`alert_rules.dart`): below 54 → `critical_low`; below 70 → `low`; above 180 → `high`;
  above 250 → `critical_high`. Each out-of-range reading writes `patients/{uid}/alerts/{readingId}`. A
  critical reading taken within the last 3 hours also writes `caregiverNotifications/{uid}_{readingId}`, if an
  active caregiver link exists. The glucose value is left out when the patient does not share glucose.
* Glucose history screen: every stored reading, page by page (Profile › All readings).
* A reading the patient typed (or the simulator made) can be deleted there, after a question. The alert it
  raised is removed from the patient's own notifications too, and the badge refreshes
  (`GlucoseHistoryScreen._delete`, `FirestoreGlucoseRepository.delete`). SOS alerts, report alerts and the alerts of
  other readings stay. Sensor and meter readings cannot be deleted here.
* If the caregiver was notified about that reading, their notification is deleted together with it: both or nothing. If
  that fails, nothing is deleted and an error shows. The app asks the server first, so deleting needs a connection. The
  caregiver may have already seen the notification. An SOS is never deleted. The Firestore rule for
  this was published on 2026-12-26, and deleting a typed reading was tried by hand on a phone that day with test accounts
  (details and limits: `FEATURE_STATUS_AND_TESTING.md` §4, item 13).

### Weight and the Xiaomi Mi Smart Scale 2 (`mi_scale.dart`, `scale_scanner.dart`, `scale_screen.dart`, `weight.dart`, `weight_history_screen.dart`, `firestore_weights.dart`)

* Model XMTZC04HM. The app **never connects** to the scale: it scans BLE advertisements for service data
  `0x181D` (10 bytes).
  * Bytes 1–2 are the weight in 1/200 kg. This was verified against the scale's display.
  * The flag byte and the scale's clock bytes are not trusted.
  * "Steady" is decided by the app from repeated identical values.
  * The patient must confirm before anything is saved.
* `ScaleSession` restarts a scan that hears nothing (an Android 13 OPPO workaround), spaces scan starts (at most
  4 per 30 s) and logs `[Scale] …` lines in debug builds.
* Android permissions: `BLUETOOTH_SCAN` (neverForLocation), `BLUETOOTH_CONNECT`, plus legacy permissions for
  Android 11 and older. BLE is not required to install the app. iOS has an `NSBluetoothAlwaysUsageDescription`.
* **Manual weight entry:** a sheet from Weight history with weight, optional height (prefilled), BMI preview
  and automatic time. While the BMI cannot be worked out, a hint asks for the weight first (missing, or outside
  2–300 kg), then for the height.
* Storage: `patients/{uid}/weights/{source}-{unixSeconds}` with
  `{kg, heightCm?, at, source:'mi_scale_2'|'manual', steady?, raw?, createdAt}`.
  * Limits: kg 2–300, height 50–250 cm. The same limits are in the rules.
  * Only the patient can read or write. Caregivers have no access.
  * The doctor reads weights through the backend.
* The Summary tab has a weight card (latest, change, BMI). Health trends can chart weight.

### Summary (`summary_screen.dart`, `health_trends.dart`, `next_plan.dart`)

* Date row with previous/next period, a hero card (latest reading), time in range with statistics (estimated
  HbA1c needs readings on enough days), and the daily glucose curve.
* Daily logs: carbs come from today's analysed meals (in memory). The insulin and medication rows have no data
  source.
* Weight card, a "Next plan" card and a Health trends card.
  * The Next plan card is a **UI demo**: it shows a sample plan and calls no AI.
  * Health trends charts glucose and weight from stored data. Other measurements show an empty state.
* Quick access: Today's meals (switches to the Meals tab), Sensor (switches to tab 0), Notifications, and
  **Emergency SOS**.

### Meals (`meals_screen.dart`, `meal_analysis.dart`)

* Pick a photo (`image_picker`), then "analyse". **Simulated:** `analyzeMeal()` returns a fixed sample marked
  `isDemo`, and the UI labels it as a demo (`// TODO: send photo to your meal-analysis API`).
* The meal history (`MealLog`) is **in memory only**. It is lost on restart and never stored in Firestore.
  Health reports therefore say meals are "not recorded".

### Medications and doses (`my_medications_screen.dart`, `doses.dart`, `firestore_prescriptions.dart`, `firestore_doses.dart`)

* Prescriptions are read-only, from `conversations/{doctorUid}_{patientUid}/prescriptions`. The dashboard
  derives them from consultations, and the backend copies them there.
* Today's doses are computed locally. Ticking a dose writes `patients/{uid}/doses/{versionId}_{day}_{time}`
  with `{versionId, day, time, taken, at}`; un-ticking sets `taken:false`. The doctor sees adherence through
  the backend.

### Reminders and local notifications (`reminders_screen.dart`, `firestore_reminders.dart`, `notifications.dart`)

* Reminders are stored in `patients/{uid}/reminders`. The patient's own have `source:'patient'`. Reminders a
  doctor created through the backend have `source:'doctor'`, `assignedBy` and `assignedByUid`, and show a
  "Assigned by Doctor" badge. The patient can edit only their own.
* Filters: all, assigned by doctor, personal. Reminders can be marked done.
* `ReminderList` mirrors reminders onto the phone's schedule with `flutter_local_notifications`.
  * Sync runs on sign-in and whenever the app returns to the foreground.
  * Notification ids are a stable FNV-1a hash.
  * Signing out clears everything.

### In-app notifications (`notifications_screen.dart`)

* Lists `patients/{uid}/alerts`, newest first. Known types: `critical_low`, `low`, `high`,
  `critical_high`, `emergency` (SOS), `doctor_reminder` and `report_ready`.
* Shows "Caregiver notified" or "Seen by your caregiver" by reading the matching `caregiverNotifications`
  document.
* A `report_ready` alert opens Health reports.
  * The backend writes these only when `REPORTS_PATIENT_ALERTS=true`, which is off by default.
  * No backend code writes `doctor_reminder` alerts; they appear only in demo data.

### Caregiver management and SOS (`caregiver_screen.dart`, `CaregiverAssignment` in `app_state.dart`)

* Add one caregiver by email. This writes `links/{email}` = `{patientUid, caregiverEmail, status:'pending',
  shareGlucose:true, createdAt}` and replaces any previous caregiver.
* The caregiver becomes `active` when they register or sign in with that email. Removing the caregiver deletes
  the document, and access ends immediately.
* There is no toggle for `shareGlucose` in the Patient App. It is always written as `true` when the caregiver is
  added, and no code sets it to `false`, although the rules would allow the patient to change it.
* **SOS** is in Summary › Quick access. It asks for an optional note, then in one batch writes:
  * `patients/{uid}/alerts/sos-{ms}` (`type:'emergency'`);
  * if a caregiver is linked, `caregiverNotifications/{uid}_sos-{ms}` (`kind:'sos'`).

### Doctor linking and unlinking (`doctor_link.dart`, `doctor_link_screen.dart`, `doctor_connection.dart`)

* Profile › Link with your doctor. The patient types the code (format `DMS-XXXX-XXXX-XX`, checked locally
  first) and the app calls `POST /link-codes/redeem` with the patient's token. QR scanning does not exist.
* Before the button, a notice says that linking automatically shares health reports while the connection
  stays active (English and Arabic).
* A patient has one doctor at a time. Redeeming the code of a different doctor shows `err_link_other_doctor` (the
  backend answers 409).
* Once connected, the screen shows "Connected to Doctor" ("Your account is linked to your doctor") and an
  **Unlink Doctor** button with a confirmation question ("Are you sure you want to unlink from your doctor?");
  it calls `POST /me/doctor/unlink`. The connection is read from the conversation's `unlinkedAt`
  (`DoctorConnection`: none, linked, unlinked). If it cannot be read, the screen shows the code form and the chat
  leaves its input as it is.
* After an unlink the code form comes back, the chat input is disabled with a note ("You are no longer linked to
  your doctor. You can read your previous messages."), and the old messages and prescriptions stay
  readable, medicines and today's doses included. A new code links again, to the same conversation.
* The backend URL is the compile-time constant `BACKEND_URL`, default `http://127.0.0.1:8000/api/v1`.
  On a real phone this needs `adb reverse tcp:8000 tcp:8000` and the backend running on the computer.

### Doctor chat (`doctor_chat_screen.dart`, `firestore_chat.dart`)

* The chat reads and writes `conversations/{doctorUid}_{patientUid}/messages`. It polls every 5 seconds.
  Patient messages are at most 2000 characters (enforced by the rules).
* The conversation opens directly: there is no paywall. Without a linked doctor the screen says to link first.
* **Push notification** (`push.dart`, `push_firebase.dart`; Android only): when the doctor writes, the phone gets a
  private notification ("New message from your doctor", never the text); tapping it opens the chat. After
  sign-in the app registers its FCM token with the backend (`PUT /me/devices`, again when Firebase renews it)
  and removes it at sign-out (`POST /me/devices/remove`). The app sends no push itself.

### Health reports (`health_reports.dart`, `health_reports_screen.dart`)

* Profile › Health reports, or a `report_ready` notification.
* The screen shows a title, one explanation ("Your health reports are automatically sent to your linked doctor"),
  then a list. Each item shows the period, the creation date, a status ("Sent to your doctor" / "Available"), a
  "TEST REPORT" badge for test reports, and an **Open PDF** button. It handles loading, empty and error/retry
  states. There are no sharing switches or consent dialogs.
* Data: `GET /me/reports`, and `GET /me/reports/{id}/pdf?lang=en|ar` in the app's language, with the
  patient's ID token. The client checks that the response really is a PDF.
* The viewer uses `printing`'s `PdfPreview`. Share/Save uses `Printing.sharePdf`. The PDF is kept in memory
  only.

### Profile and settings (`profile_screen.dart`)

* **Health:** personal info, target range (display only: 70–180 mg/dL), all readings, weight history, health
  reports, notifications, reminders.
* **Care:** link with your doctor, chat with doctor, my medications, caregiver.
* **Devices:** Dexcom G7 (opens the Sensor tab), Mi Smart Scale 2.
* **Preferences:** language (EN/AR), appearance (light/dark/system). Both are **in memory only** and reset on
  restart.
* **About:** about the app, and Help & support.

### Help & support (`help_screen.dart`)

* Profile › Help & support. A read-only page with fixed text in English and Arabic: it loads nothing, saves nothing and
  has no links. The texts are the `help_…` keys in `l10n.dart`.
* One card per topic: Emergency (first, so it is seen without scrolling), Getting started, Adding a reading, Reminders
  and notifications, Your doctor, About. The emergency card is text only and is not connected to SOS.
* `help_screen_test.dart` checks the texts in both languages: every quoted name ("Save reading", "Reminders", …) is the
  app's real label, so renaming a button without updating the help fails a test; and there are no digits, contact
  details or sensor claims. The steps themselves are not tested: check them by hand when a screen changes.

## 3. Local vs stored data

| Data | Where |
|---|---|
| Profile, glucose readings, alerts, reminders, doses, weights | Firestore (`users/{uid}`, `patients/{uid}/…`) |
| Caregiver link, caregiver notifications | Firestore (`links/{email}`, `caregiverNotifications/…`) |
| Chat, prescriptions | Firestore (`conversations/{d}_{p}/…`) |
| Health reports and PDFs | Backend only (`healthReports/…`, read through the API) |
| Meals and meal analyses, sensor pairing state, language, theme | Memory only (lost on restart) |
| Scheduled reminder notifications | The phone's notification scheduler |

## 4. Large text and layout rules

**The rule.** The app measures the longest word at the phone's text size (`textRoom` and `wordsFit` in `common.dart`).
If everything fits, the normal layout stays. If a word would be broken, or a value split or cut, the parts go one
under the other. Labels and values wrap between words and are not cut with "…". A field label that does not fit goes
above its field (`LabelledField`). On All readings, all rows of one day use the same layout.

* **Bottom bar:** its labels grow up to ×1.3 only. Four labels share the width of the phone, and this is also the
  limit of Material's own navigation bar.
* **Numbers and units:** `GluedText` keeps "161 cm", "65 mg/dL", "70–180" and "6:40 PM" on one line, with a no-break
  space (U+00A0) and a word joiner (U+2060). They are added only when the text is drawn: stored text, and what screen
  readers say, do not change. In large values (`Stat`, history rows, the weight dial) the unit may go under the number.
* **The "+" in the Help & support texts:** a no-break space (U+00A0) before it keeps "tap +" on one line. Here it is part
  of the text in `l10n.dart`, not added when drawing.
* **Weight dial:** its number shrinks a little at ×2.0 to fit the dial (at 320 dp from 46 to 38 dp, still drawn at
  76 px).
* **Arabic sign:** the weight change on Summary is drawn as "+0.15", not "0.15+". Display only; English is unchanged.
* **Email in the Profile header:** it wraps after the "@", and after a dot only when a part is still too long.

**Layout tests** (in `test/`):

* `layout_check.dart` finds the faults on the screen that is showing: `cut`, `brokenWord`, `tooTall`, `overflow`,
  `shrunk` (drawn smaller than the phone asks for) and `apart` (a number apart from its unit). It reads displayed
  text, not the text typed in a field; `layout_screens.dart` checks the typed glucose value on its own.
* `layout_screens.dart` holds the screens and made-up data. `layout_en_test.dart` and `layout_ar_test.dart` run them at
  320 and 360 dp, text ×1.0, ×1.5 and ×2.0.
* **To add a screen:** add a `_Screen` to `_screens` with a name, a widget type that is only on that screen, and the
  `steps` (taps) that open it. The test fails if the screen did not open or a tap missed.
* **Accepted faults** are in the `intended` list. Each `Allowed` entry names the widget, the faults and the reason. Add
  one only for a product decision.
* `glued_text_test.dart` tests the number and unit rule; `bmi_hint_test.dart` tests the BMI hint;
  `help_screen_test.dart` tests the Help & support page and the space before its "+".
* **To run them**, from `patient_interface/`: `flutter test test/layout_en_test.dart test/layout_ar_test.dart`, or
  `flutter test` for everything.
* **Fonts:** they are read from disk, Roboto from the Flutter SDK and IBM Plex Sans Arabic from
  `backend/app/reports/fonts`. A missing file fails the tests with a message. The phone's own font can be a little
  wider or narrower, so a check on a real phone is still useful.

## 5. Tests and build

* 30 test files, **497 tests, all passing** (re-run on 2026-12-26): 389 older tests, 79 for large text and layout
  (added in three steps: 29, 18 and 32), 13 for Help & support (11 in `help_screen_test.dart`, 2 layout tests), 2
  for the "About DMS" and Notifications texts (`app_texts_test.dart`), and 14 for deleting a reading together with the
  caregiver's notification (12 in `reading_delete_alert_test.dart`, 2 layout tests).
  `flutter analyze`: no issues (2026-12-26).
* Debug APK built 2026-12-15 23:54 (`build/app/outputs/flutter-apk/app-debug.apk`).
* On-device check of this exact build on the OPPO CPH2219 (`adb install -r` succeeded): **inconclusive.** After
  launch, another app (`com.example.diabetes_app`) was in the foreground. When DMS was brought to the front the
  first screenshot was black, and the log showed only Google Play services warnings. The four-tab bar was **not
  visually confirmed on the device.**
