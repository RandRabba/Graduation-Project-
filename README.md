# DMS: Diabetes Management System

A graduation project that helps people with diabetes keep their glucose readings, weight and reminders in one place and
share their readings with their doctor. It is made of a Patient App, a Caregiver App, a Doctor Dashboard, a FastAPI
backend, one shared Firebase project and a sensor simulator for testing. The apps and the dashboard are in English and
Arabic.

## Status: please read first

- **DMS is not a medical device and must not be used for real patient care.**
- **There is no Dexcom connection.** Pairing a sensor in the Patient App is only a demo. Test readings come from the
  sensor simulator; real values are typed in by the patient.
- **The meal analysis is only a sample.** Every photo gets the same fixed result, marked as a demo.
- **Meals are kept in memory only.** They are lost when the app restarts.
- **The backend runs on a local computer only.** There is no hosted version.

The full list of what works, what is a demo and what is missing is in
[FEATURE_STATUS_AND_TESTING.md](project_documentation/FEATURE_STATUS_AND_TESTING.md).

## Folders

| Folder | What it is | Read more |
|---|---|---|
| `patient_interface/` | Patient App (Flutter) | [README](patient_interface/README.md) |
| `caregiver_app/` | Caregiver App (Flutter), read-only, for a person the patient adds | [README](caregiver_app/README.md) |
| `doctor_dashboard/` | Doctor Dashboard (HTML, CSS and JavaScript, no build step) | [README](doctor_dashboard/README.md) |
| `backend/` | FastAPI backend, used by the dashboard and by a few Patient App features | [README](backend/README.md) |
| `firebase/` | Firestore security rules and indexes | [README](firebase/README.md) |
| `sensor_simulator/` | Web page that sends fake glucose readings to a test patient | [README](sensor_simulator/README.md) |
| `project_documentation/` | The project's documentation | [Overview](project_documentation/PROJECT_OVERVIEW.md) |

Some folder READMEs are partly out of date (see
[FEATURE_STATUS_AND_TESTING.md](project_documentation/FEATURE_STATUS_AND_TESTING.md), section 4, item 12).

## How to run

Each part has more details in its own README. The apps, the backend and the simulator use the Firebase project; its
setup is in [firebase/README.md](firebase/README.md).

**Backend** (Windows; needs the `.venv` virtual environment and the service-account key, see "Secrets" below):

```
cd backend
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

**Patient App**, in `patient_interface/`:

```
flutter run -d chrome
```

Linking with a doctor, health reports and changing the email need the backend running.

**Caregiver App**, in `caregiver_app/`:

```
flutter pub get
flutter run -d chrome
```

To see it with invented demo data instead of Firebase: `flutter run -d chrome --dart-define=BACKEND=mock`.

**Doctor Dashboard:** open the `doctor_dashboard` folder in VS Code, right-click `index.html`, then **Open with Live
Server**. It uses the backend and asks the doctor to sign in. To see demo data without the backend, open
`index.html?data=mock`.

**Sensor simulator:** run this in the repository root, then open `http://127.0.0.1:5500/sensor_simulator/`:

```
python -m http.server 5500
```

It signs in only with a patient account marked as a test account, and writes real documents to Firestore under it.

## Tests

| Part | Command (in its folder) | Last recorded result |
|---|---|---|
| Patient App | `flutter test` | 483 passed (2026-12-25) |
| Caregiver App | `flutter test` | 115 passed (2026-12-24) |
| Doctor Dashboard | `npm test` | 371 passed (2026-12-24) |
| Backend | `python -m pytest` | 449 passed (2026-12-24) |
| Sensor simulator | `npm test` | 10 passed (2026-12-19) |

## Documentation

- [PROJECT_OVERVIEW.md](project_documentation/PROJECT_OVERVIEW.md): the parts, how they connect, and what to read next.
- [FEATURE_STATUS_AND_TESTING.md](project_documentation/FEATURE_STATUS_AND_TESTING.md): the status of every feature,
  tests, and known limitations.

## Secrets

Secrets are never committed. The Firebase service-account key stays in `backend/secrets/`, which is git-ignored, and
must never be shared.
