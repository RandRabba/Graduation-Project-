# GMP Final Verification — B1 Security Fix (FCM registration before sign-in)

**Date:** 26 December 2026
**Scope:** shared baseline candidate only: `Documents\DMS_shared_baseline_candidate`, branch `candidate/gmp-shared-baseline` (local, 0 commits)
**Reference:** `GMP_ANDROID_VERIFICATION_REPORT.md`, finding B1
**Result:** B1 is fixed with one manifest setting and no Dart code change. On the emulator, the app no longer starts any Firebase Installations or FCM registration before sign-in, on a fresh launch, on a restart, or after sign-out. The explicit token request at sign-in still runs. **Production Firebase was not contacted**, so successful token issuance and notification delivery were **not** verified (section 9).

---

## 1. Root cause

| Layer | Behaviour found | Evidence |
|---|---|---|
| Dart app code | **Correct already.** `PushNotifications.signedIn()` (the only place that calls `getToken`) runs only after `AuthSession._enter()` has read the patient's profile, at sign-in and at session restore. At sign-out, `beforeSignOut` removes the device at the backend and deletes the token. Late token-refresh events are ignored after sign-out (`_active=false`). | `lib/main.dart` `_onAuth`, `lib/auth.dart` `restore/_enter/signOut`, `lib/push.dart` |
| Flutter plugin `firebase_messaging` 17.2.0 | Never calls `getToken` or `setAutoInitEnabled` by itself. It does create `FirebaseMessaging.getInstance()` while Firebase starts (to read its constants). | Plugin Java source in the pub cache |
| **Native SDK `firebase-messaging` 26.0.2** | **Root cause.** The `FirebaseMessaging` constructor schedules `startSyncIfNecessary()` and topic sync **if `isAutoInitEnabled()`**. Auto-init is **on by default**, so creating the instance at app start runs `SyncTask.maybeRefreshToken` → `FirebaseInstallations.createFirebaseInstallation` → `GmsRpc.getToken`. That is a full installation and token registration with the Firebase project, before anyone signs in. | Disassembled SDK bytecode, and pre-fix logcat on the emulator (section 4) |

The candidate's `AndroidManifest.xml` did not set `firebase_messaging_auto_init_enabled`. It is identical to GitHub `main`, so this is upstream behaviour, not something GMP introduced.

### Correction to my earlier proposal

The Android report proposed "auto-init off in the manifest **plus `setAutoInitEnabled(true)` at sign-in**". Investigation shows this would be **unsafe**:
- The SDK's `AutoInit` class saves the value in the app's `SharedPreferences` (`com.google.firebase.messaging`, key `auto_init`), and that saved value **overrides the manifest at every later launch**.
- After one sign-in, every later launch would auto-register before authentication again, including after the session expires or the phone changes hands. This breaks required behaviours 3 and 4.
- That proposal was **not** implemented.

### Can an explicit token request replace automatic initialization?

**Yes.**
- In the SDK, `getToken()` has **no** auto-init check (only the unrelated `isV1RegistrationEnabled`), so an explicit request works with auto-init off. This was confirmed on the device (section 5, B3).
- Token renewal still works for signed-in users. Every authenticated launch calls `getToken()`, which returns the stored token or fetches a new one when it has expired. The app re-registers the result with the backend (`PUT /me/devices`).
- The only thing lost is the SDK's own background sync at app start, which is exactly the behaviour B1 removes.

## 2. Files changed (candidate only)

| File | Change | Line endings |
|---|---|---|
| `patient_interface/android/app/src/main/AndroidManifest.xml` | **+7 lines**: `<meta-data android:name="firebase_messaging_auto_init_enabled" android:value="false"/>` with a 4-line comment (why, and "never call `setAutoInitEnabled(true)`") | CRLF kept |
| `patient_interface/test/push_auto_init_test.dart` | **New**, 3 regression tests (section 6) | CRLF (matches the other tests) |

- No Dart source change.
- No new dependency.
- No other Firebase or authentication code touched, and no change to GMP.
- Candidate status: **111** entries = the validated 109, plus the manifest (M) and the new test (??).

## 3. Explanation of the fix

- With `firebase_messaging_auto_init_enabled=false`, the SDK still creates `FirebaseMessaging` at startup, but its startup token sync and topic sync are skipped.
- No Firebase Installation and no FCM token is created until the app explicitly calls `getToken()`.
- The app makes that call only in `PushNotifications.signedIn()`, after authentication.
- Because the app never calls `setAutoInitEnabled`, nothing is ever saved that could override the manifest, so the protection holds on every later launch, signed in or not.
- Sign-out is unchanged: the device is removed at the backend (with the ID token taken before sign-out) and the token is deleted.

| Required behaviour | How it is met |
|---|---|
| 1. Opening the app does not register an unauthenticated device | Auto-init off: no startup sync |
| 2. Authentication before any FCM registration | The only `getToken()` call is in `signedIn()`, after `_enter()` |
| 3. Later launches do not register before authentication | Manifest value is never overridden (no `setAutoInitEnabled` anywhere, enforced by a test) |
| 4. Sign-out prevents further unauthenticated registration | Existing `signingOut()` (device removed, token deleted, listeners cancelled); auto-init stays off |
| 5. Authenticated notifications intact | Explicit `getToken()` still works with auto-init off (SDK code and device test); registration, refresh, foreground and tap handling unchanged |

## 4. Evidence: unauthenticated registration is prevented

Environment for every device test:
- **Android emulator** (not a physical device): `Medium_Phone_API_36.1`, Android 16.
- Started `-read-only -no-snapshot`, with DNS blocked (`-dns-server 127.0.0.1`), so production Firebase is unreachable. Any registration attempt fails and becomes visible in logcat.
- Logcat filtered to **the app's own process**. The app's private files were inspected with `run-as`.

| Test | Build | FCM/FIS activity in app process | `SyncTask` (auto-init) | `generatefid.lock` created | `auto_init` saved |
|---|---|---|---|---|---|
| A1 fresh launch, no sign-in | **pre-fix** debug | **Yes**: `SyncTask.maybeRefreshToken` → `createFirebaseInstallation` → `GmsRpc.getToken`, failed only because DNS was blocked | **yes** | **yes** | no |
| A2 fresh launch, no sign-in | **fixed** debug | **none** | no | no | no |
| A3 restart, no sign-in | fixed debug | **none** | no | no | no |
| C1 fresh launch, no sign-in | **fixed release** | **none** (0 of 47 log lines) | no | — | — |

In A1 the attempt failed only because DNS was blocked. On a real phone with internet, the pre-fix app would have completed the registration with the production project.

## 5. Sign-in / sign-out lifecycle results

**How the lifecycle was driven without production:**
- Real sign-in needs production Firebase Auth, which is forbidden. So I built a **probe app from a scratch copy** of the candidate: `scratchpad\b1\probe_proj`, with entry `lib/b1_probe_main.dart`. **Nothing was added to the candidate.**
- The probe uses the app's **real** `AndroidManifest.xml` (with the fix), the **real** `PushNotifications` and `FirebasePushMessaging` code, and the real plugin and SDK. Only Firebase Auth is replaced, by a local "signed in" flag, which imitates main.dart (`signedIn()` at sign-in or restore, `signingOut()` before sign-out).
- The notification permission was pre-granted with `pm grant`, so the Android 13+ dialog didn't block the run.

| # | Step | Result | Pass |
|---|---|---|---|
| B1 | Fresh launch, signed out | `autoInit=false`, **no** token request, no FCM/FIS activity | ✅ |
| B2 | Restart, signed out | Same as B1 | ✅ |
| B3 | Sign in | `getToken CALLED` → FIS/FCM registration **attempted** via the explicit `FirebaseMessaging.getToken` path (no `SyncTask`), failed only because DNS was blocked. The app logged "Push notifications not set up" and kept working. `autoInit` is **still false** afterwards. | ✅ |
| B4 | Restart while signed in (restored session) | Token requested again at launch, after the restore (authenticated path) | ✅ |
| B5 | Sign out | No token request; `autoInit=false` | ✅ |
| B6 | Restart after sign-out | **No** token request, no FCM/FIS activity | ✅ |
| B7 | Sign in again | Token requested again (explicit path) | ✅ |

`auto_init` was never written to `SharedPreferences` in any stage. Evidence files (logcat plus app-file listings for every stage) and screenshots are in `<local temporary folder>` (temporary folder).

**Limitation:** because DNS was blocked, no token was ever issued. So the device-level `deleteToken()` at sign-out was not exercised on the emulator (there was nothing to delete). That path is unchanged code and is covered by the Dart tests (section 6).

## 6. Flutter test results

| Suite | Result |
|---|---|
| `flutter analyze` | **No issues found** |
| Full `flutter test` | **571 passed, 3 skipped** (the 3 skips are the existing opt-in end-to-end tests). Before: 568 passed + 3 skipped; the 3 new tests account for the difference. |
| `test/auth_test.dart` (existing authentication) | 5 / 5 passed |
| `test/auth_email_change_test.dart` (existing authentication) | 15 / 15 passed |
| `test/push_test.dart` (existing push lifecycle) | 9 / 9 passed |
| `test/push_auto_init_test.dart` (**new**) | 3 / 3 passed |

New tests:
1. The main manifest sets `firebase_messaging_auto_init_enabled` to `false`. Checked against the pre-fix manifest: the setting is absent there, so this test would have **failed** before the fix.
2. No file in `lib/` calls `setAutoInitEnabled`, which would save a value that overrides the manifest.
3. Lifecycle: no token at launch → one token after sign-in → removal at sign-out, and a late refresh ignored → no token at the next signed-out launch → a token again at the next sign-in.

## 7. Android build results

| Build | Command | Result |
|---|---|---|
| Debug, GMP demo ON | `flutter build apk --debug --dart-define=GMP_DEMO=true` | ✅ 86.8 s. Merged manifest contains `firebase_messaging_auto_init_enabled=false`. |
| Release, GMP demo OFF | `flutter build apk --release` | ✅ 89.0 s, 60.5 MB. Merged manifest contains the setting. `libapp.so` (arm64-v8a, armeabi-v7a, x86_64): 0 × `gmp_demo_entry`, 0 × `demo-token-`, positive control `pi_tile` present. Runtime: no demo button. |

- **Pre-fix APKs** (kept for comparison in `scratchpad\b1\prefix_apk`): the merged manifest has no auto-init setting.
- **Only warning:** the existing "Kotlin Gradle Plugin → Built-in Kotlin" migration notice. It was already present before and is unrelated to B1.

**Environment note (no project impact):** the isolated Flutter SDK in the session scratch folder had lost **604 files** again since the Android phase, including `flutter_tools/pubspec.yaml`, so the first test run failed. Likely cause: Windows temporary-file cleanup, since the folder is under `AppData\Local\Temp` and the extracted files carried old dates from the zip. I restored only the missing files from the same archive, after re-checking its SHA-256 (`1e83bc8c…2091e`, matching the value verified on 18 December). Nothing was downloaded or overwritten. Recommendation: keep the isolated SDK outside `Temp` for the final regression.

## 8. Active repositories and safety

| Check | Result |
|---|---|
| ML repository | **Identical** (content fingerprint before and after) |
| GMP Backend (`Documents\patient_interface`) | **Identical** |
| DMS System Backend | **Identical** |
| Candidate | Only the 2 intended files differ from the pre-B1 state. The 7 desktop plugin registrants that Flutter rewrites were restored from the pre-B1 snapshot. Probe code exists only in scratch. |
| Commits, pushes, merges, sync, deploy | **None** |
| Production Firebase (`dmsa-d5604`) | **Not contacted** (DNS blocked in every device test; no deploy) |
| Backups | Untouched |
| Bahrain database | Not included |
| Emulator | Read-only run; `default_boot` snapshot unchanged; stopped |
| Global configuration | Unchanged (JAVA_HOME and ANDROID_HOME set per process only) |

## 9. What could not be verified (needs production or a real device)

| Item | Why |
|---|---|
| A token actually **issued** by FCM after sign-in, and a notification actually **delivered** | Needs the production FCM project (or a non-production Firebase project, which this app is not configured for) |
| Real Firebase Auth sign-in, sign-out and session restore driving the push code | Needs production Firebase Auth. The lifecycle was driven by the probe with the same push code. |
| Absence of server-side installation records | Only the absence of any **client attempt** could be shown. Production records can't be inspected without access. |
| Physical-device behaviour | No phone connected; all device tests were on the emulator |

**Residual edge cases** (pre-existing, not introduced by this fix; noted for completeness):
1. If the phone is offline at sign-out, `deleteToken()` fails and the old token stays on the phone. The backend handles the device record ("moves the device to whoever signs in next"). The SDK re-syncs such a leftover token only if its installation ID changes, which is rare. This refreshes an existing token from an earlier authenticated session; it does not create a new registration.
2. A restored session counts as authenticated because Firebase Auth's saved credential is used, and the profile read may come from the Firestore cache when offline. That is the existing app design.
3. Phones that ran an older build keep any token they already had. With auto-init off, the SDK no longer syncs it at startup, and the app re-registers it only after sign-in.

## 10. Updated readiness for final GMP regression

**Ready for the final regression.** B1 is resolved in the candidate with a minimal, test-guarded change. Every other GMP result from the Android report still holds: the builds were re-done, the full Flutter suite is green, and the release build is free of demo code.

Remaining items:

| # | Item | Needs |
|---|---|---|
| 1 | Final regression run on the candidate (backend tests, Flutter tests, GMP↔DMS harness), ideally with the isolated SDK moved out of `Temp` | Go-ahead |
| 2 | One push smoke test against a real FCM project (sign in → token registered → notification received → sign out → no notification) | Non-production Firebase project, or team-approved production test |
| 3 | Physical-device smoke test (also re-checks the Android report's B2/B3, which may be emulator-only) | A connected phone |
| 4 | Carried over: measurement approval-status decision; Bahrain licence; flaky emulator concurrency test; rules tests for the new rules; `PUSH_NOTIFICATIONS` default; release keystore and application id | Team decisions / engineering |
| 5 | Synchronisation of the candidate | **Only after explicit approval** |
