# GMP Final Verification — Android Build and Device Testing

**Date:** 26 December 2026
**Code tested:** shared baseline candidate `Documents\DMS_shared_baseline_candidate`, branch `candidate/gmp-shared-baseline` (local only, based on GitHub `main` `b1d2ee2`, 0 commits, 18 modified + 91 untracked files, Bahrain database excluded)
**Overall result:** Both Android builds succeed. GMP works end to end on an **Android emulator** using the synthetic demo backend. **No physical device was tested**, because none was connected. The real Firebase sign-in flow could not be tested without touching production.

---

## 1. Pre-checks

| Check | Result |
|---|---|
| Validation report read | `GMP_SHARED_BASELINE_VALIDATION_REPORT.md` |
| Candidate Git state | `candidate/gmp-shared-baseline` @ `b1d2ee2`, 109 status entries; identical to the validated state |
| Active repositories (ML, GMP Backend, DMS System Backend) | 0 changes since validation (content fingerprints) |
| Physical devices (`adb devices`) | **None connected** |
| Android SDK | `AppData\Local\Android\Sdk`: platforms 33–36, build-tools 35.0.0 and 36.1.0, NDK 28.2.13676358, cmdline-tools latest |
| SDK licences | **Already accepted** before this phase (`licenses\` folder exists). Nothing was accepted or changed. |
| JDK | Android Studio bundled JBR, set **per process only** (no change to JAVA_HOME, PATH or system settings) |
| Flutter | Isolated Flutter 3.44.1 in the session scratch area (APPDATA, PUB_CACHE and GRADLE_USER_HOME redirected per process) |

No global machine configuration was changed.

## 2. Build results

| Build | Command (in `patient_interface/`) | Result |
|---|---|---|
| Debug, GMP demo ON | `flutter build apk --debug --dart-define=GMP_DEMO=true` | ✅ Built in 307.6 s. `app-debug.apk`, 165.9 MB, SHA-256 `0f6c1256…c35ec` |
| Release, GMP demo OFF | `flutter build apk --release` | ✅ Built in 171.3 s. `app-release.apk`, 60.5 MB, SHA-256 `4fb0d3b1…5a1c` |

- **Warnings:** 3 javac warnings ("source/target value 8 is obsolete") from third-party plugins. They are harmless, and there are no warnings from project code.
- **Build toolchain:** Gradle 8.14, AGP 8.11.1, Kotlin 2.3.21, compileSdk/targetSdk 36.
- **Release contains no demo code:** the compiled `libapp.so` for arm64-v8a, armeabi-v7a and x86_64 contains 0 occurrences of `gmp_demo_entry`, `demo-token-` and "GMP demo (debug only)". The positive controls (`pi_tile`, `help_emergency_title`) are present.
- **Release manifest:** no `usesCleartextTraffic`. Cleartext HTTP is allowed only by the debug manifest, for the local demo backend.
- **Release at runtime** (installed on the emulator): the login screen shows **no** demo button, and the package is **not debuggable**.
- **Output location:** the APKs are in the candidate's git-ignored `build/` folder. No tracked file changed.

### Build blocker found and fixed (environment only, no code change)

The first debug build failed with `Plugin [id: 'dev.flutter.flutter-plugin-loader'] was not found`.

- **Root cause:** the isolated Flutter SDK in scratch had been extracted incompletely on 18 December: only 1,649 of 18,098 files, and `packages/flutter_tools/gradle` was empty.
- **Fix:** the missing 16,451 files were extracted from the **same, already verified** archive `flutter_windows_3.44.1-stable.zip`. No files were downloaded or overwritten, and the work stayed inside scratch. The Roboto fonts were copied from the existing local Flutter 3.38.5 SDK.
- The build then succeeded. This was not a project defect, and no build error was hidden or worked around.

## 3. Test device

| Item | Value |
|---|---|
| Type | **Android emulator — not a physical device** |
| AVD | `Medium_Phone_API_36.1` (`sdk_gphone64_x86_64`) |
| Android | 16 (API 36) |
| Screen | 1080×2400 at 420 dpi; also tested at 720×1280 / 320 dpi with font scale 1.3 |
| Mode | `-read-only -no-snapshot`. No snapshot was saved, and the base images and `default_boot` snapshot are unchanged. |
| Network | `-dns-server 127.0.0.1`, so all internet names fail to resolve and the production Firebase project cannot be reached. The demo backend is reached at `10.0.2.2:8200`. |
| Data | GMP demo backend (`DMS_GMP_DEMO_MODE=1`) with 4 **synthetic** patients and real USDA ingredient records; scratch SQLite database |

## 4. Test results

Legend: ✅ passed · ⚠️ passed with observation · ⛔ could not be tested

| # | Test area | Result | Evidence |
|---|---|---|---|
| 1 | Launch and authentication | ✅ Launch: the app starts on the new GitHub-theme login screen, and the debug demo button appears only in the debug build. ⛔ **Real Firebase sign-in not tested** (see section 5). | a01, r01 |
| 2 | GMP entry point and navigation | ✅ Login → GMP demo → patient list → "My meal plan"; back navigation works at every level | a02–a03, a21 |
| 3 | Patient-information retrieval | ✅ Through the demo backend: the assessment shows "Your information is sufficient" and lists the missing non-blocking fields (sex, height, weight). ⛔ Real retrieval from the DMS System Backend not tested on the device. | a05, a19 |
| 4 | Missing or incomplete information | ✅ Missing optional fields are listed as "not provided (this does not block your plan)". They are never treated as zero. | a05, a20 |
| 5 | Generation for 7, 14, 30 and 90 days | ✅ All four durations generated and validated ("Checked" badge). 90-day plan: 26 Dec – 25 Mar, Day chips scroll to Day 90. ⚠️ One intermittent hang during the assessment (section 6, B2). | a06–a17, t90_* |
| 6 | Meal display, ingredients, quantities | ✅ The data on screen matches the stored plan exactly. Patient A, 7 days, day 1: 170 g / 149 g, 184.6 kcal, day total 1262.7 kcal. Day 90 matches stored day 90. Patient B, day 1: 184.58 kcal / 32.55 g carbohydrate. | a07, t90_*, s05 |
| 7 | Saving and reopening | ✅ Leaving and reopening patient A loads the stored 90-day active plan. The plan also survived a backend restart. | a18, a24 |
| 8 | Regeneration and active-plan replacement | ✅ "Your previous plan was replaced and kept in your plan history". Final history for A: v5 90 d **active**, with v4, v3, v2 and v1 superseded. Exactly one active plan was seen at every check. | a10, history API |
| 9 | Allergy and dietary restriction | ✅ Patient F (milk allergy, unreviewed allergen data): Generate shows the friendly refusal "A meal plan could not be made yet", and no plan is stored (`/active` = 404, empty history). Verified in English and Arabic. | a20, a30 |
| 10 | Loading, network failure, refusal | ✅ Loading state ("Generating and checking your plan…"). ✅ Backend stopped: "Couldn't load this — Can't reach the DMS server" with **Try again**, and after a restart Try again recovers. ⚠️ The error appears only after the 60-second timeout on the emulator (section 6, B3). ✅ Refusal (item 9). | a06, a22–a24 |
| 11 | Arabic RTL and English | ✅ Full mirroring: back arrow, chips, badges, meal-slot labels, dates (السبت، 26 ديسمبر – الخميس، 25 مارس), assessment text and refusal card. ⚠️ Dish and ingredient names stay in English **by design** (`name_ar` is null and no Arabic food names were invented). ⚠️ Minor cosmetic bidi points (section 6, B4). | a26–a30 |
| 12 | Navigation, scrolling, screen size | ✅ Long plans scroll smoothly. Day chips scroll horizontally. A 720×1280 / 320 dpi screen with font scale 1.3 reflows correctly, with **no** Flutter overflow or exception in logcat. Settings were reset to defaults afterwards. ⚠️ After generating, the new plan appears below the fold and the user must scroll (cosmetic). | s01–s05 |

**Summary:** 12 areas tested on the emulator. All core GMP behaviours passed. No functional failure in GMP. Two items could not be tested (section 5).

Screenshots (58) are in `<local temporary folder>`. Logs are in the same `android\` folder (`build_debug2.log`, `build_release.log`, `logcat_final.txt`, `demo_backend*.log`). Note: the scratch area is temporary and can be cleared by a reboot.

## 5. What could not be tested

| Item | Why | What is needed |
|---|---|---|
| **Physical device** | No phone was connected (`adb devices` empty) | Connect an Android phone with USB debugging and install `app-debug.apk` |
| **Real Firebase sign-in, and GMP using the real logged-in patient** | Requires the production Firebase project `dmsa-d5604`, which is forbidden. The app has no Firebase Auth emulator switch, and adding one would be a code change. | A non-production Firebase project, or an approved small change adding an emulator switch for debug builds |
| **Real DMS System Backend patient data on the device** | Depends on the real sign-in above. The GMP↔DMS integration was already verified host-side by the integration harness (earlier phase). | Same as above |
| **Push notifications** | Needs production FCM | Non-production Firebase project |

## 6. Bugs and observations

No code was changed in this phase.

| ID | Severity | Finding | Root cause | Smallest safe fix (not applied) |
|---|---|---|---|---|
| **B1** | **Medium — privacy/production-data** | At first launch, **before any sign-in**, the app's Firebase Messaging tries to create an installation and FCM token (logcat: "FirebaseMessaging: Failed to get FIS auth token … Firebase Installations Service is unavailable"). It failed here only because DNS was blocked. On a real phone it would create an installation record in the **production** project for every person who opens the app. | Upstream (GitHub) code. FCM auto-init is on by default, and the main manifest does not set `firebase_messaging_auto_init_enabled=false`. The app's own registration (`push.dart`) correctly waits until sign-in. | Add `<meta-data android:name="firebase_messaging_auto_init_enabled" android:value="false"/>` to the main `AndroidManifest.xml`, and call `FirebaseMessaging.instance.setAutoInitEnabled(true)` in `PushNotifications.signedIn()`. 2 small edits; needs the team's approval because it is DMS push code, not GMP. |
| **B2** | Low — intermittent | Once in about 13 assessments, after a generation, choosing a new duration stayed on "Checking your information…" for about 60 s. It then showed "Your information could not be checked right now", with Generate still usable. The backend answered the same request from the host in 0.06 s. Not reproduced in 10 further attempts. | **Unconfirmed.** Likely a stale keep-alive connection through the emulator's network layer (server keep-alive of 5 s versus the client's idle reuse). | None now. Graceful degradation works. Re-check on a physical phone. If it recurs, a single automatic retry of the assessment request is the smallest fix. |
| **B3** | Low — UX | With the backend down, the emulator shows a spinner for about 60 s before "Couldn't load this". | The emulator's network layer does not refuse connections to a closed host port quickly, so the app waits for its 60 s service timeout. On a phone with no network the error is normally immediate. | None now. Re-check on a physical device. Optionally use a shorter timeout for the read-only load calls (not for generation). |
| **B4** | Cosmetic | In Arabic, the "g" unit in "296.1 سعرة · 38.7 g كربوهيدرات" sits before the number, and a wrapped "g" can end up alone on a line in long English ingredient names. | Mixed-direction (bidi) text without direction marks; normal word wrap | Wrap number+unit in a Unicode isolate or use a non-breaking space (one-line change in the formatting helper). Optional. |
| **B5** | Cosmetic | After generating, the new plan appears below the fold. | No auto-scroll | Optional: scroll to the plan after a successful generation. |
| **Env** | Fixed | Isolated Flutter SDK incomplete (section 2) | Earlier interrupted extraction | Fixed in scratch from the verified archive |

**Pre-release items (not bugs found in testing; already present upstream):**
- Release builds are signed with the **debug key** (TODO in `build.gradle.kts`). A real release keystore is needed before distribution.
- The application id is still the template `com.example.patient_interface`.
- `google-services.json` (production config) is tracked in Git. This is normal for Firebase, but the B1 fix matters because of it.

## 7. Clean-up and integrity

| Check | Result |
|---|---|
| Demo backend and emulator | Both stopped |
| Emulator settings (`wm size`, `wm density`, font scale) | Reset to 1080×2400, 420 dpi, 1.0 |
| AVD | Base images and `snapshots/default_boot` unchanged; only per-boot runtime files were refreshed |
| ML, GMP Backend and DMS System Backend repositories | **Identical** to before this phase (content fingerprints) |
| Candidate | **Identical** to before this phase; all 213 tracked Flutter files match their pre-phase hashes (the 7 desktop plugin registrants that Flutter rewrites were restored) |
| Commits, pushes, merges, sync, deploy | **None** |
| Production Firebase | Not contacted (DNS blocked throughout) |
| Backups | Untouched |
| Bahrain database | Not included |

## 8. Readiness for final regression

**Ready, with conditions.** The candidate builds for Android in both debug and release. The release is free of demo code, and every GMP flow works on the emulator. Before the final regression:

1. Decide on **B1** (FCM auto-init before sign-in). Recommended: approve the 2-line fix, since it prevents production records being created for users who never sign in.
2. If possible, run sections 4.1–4.3 and 4.10 once on a **physical phone**, to confirm B2 and B3 are emulator-only.

## 9. Updated remaining-task list

| # | Task | Owner / needs |
|---|---|---|
| 1 | Decision on B1 FCM auto-init fix (apply in candidate, then re-run push tests) | Team approval |
| 2 | Physical-device smoke test (install `app-debug.apk`, run the demo flows) | A connected Android phone |
| 3 | Real sign-in test path: a non-production Firebase project, or an approved debug-only Auth emulator switch | Team decision |
| 4 | Final regression run (backend tests, Flutter tests, GMP↔DMS integration harness) on the candidate | After 1–3 |
| 5 | Decision: measurements "according to approval status": measurements have provenance but no approval workflow (carried over) | Team decision |
| 6 | Bahrain food database licence check (meal analysis fails closed without it) (carried over) | Licence owner |
| 7 | Flaky emulator concurrency test; rules tests for GitHub's new Firestore rules; `PUSH_NOTIFICATIONS` default `True` (carried over) | Engineering |
| 8 | Release signing keystore and real application id before any distribution | Team |
| 9 | Optional cosmetics: B4 (bidi "g"), B5 (scroll to new plan) | Optional |
| 10 | Synchronisation of the candidate to GitHub | **Only after explicit approval** |

**No physical-device test is claimed in this report. All device testing was done on the Android emulator `emulator-5554`.**
