# patient_interface

The DMS Patient App (Flutter). It talks to Firebase directly (sign-in, readings, alerts); see
`firebase/README.md` at the root of the repository.

## Link with your doctor (needs the backend)

**Profile > Link with your doctor** takes the code the doctor made in the dashboard
(**Patients > Link a patient**) and sends it to the DMS backend (`backend/`), which links the patient to
that doctor. This is the one thing the app does through the backend instead of Firebase.

1. Start the backend: `uvicorn app.main:app --reload` in `backend/` (see `backend/README.md`).
2. Run the app on Chrome: `flutter run -d chrome`. The default address `http://127.0.0.1:8000/api/v1` works.
3. Another device needs its own address, set with `--dart-define`, for example the Android emulator:
   `flutter run --dart-define=BACKEND_URL=http://10.0.2.2:8000/api/v1`.
   A real phone cannot reach `127.0.0.1` on your computer: the backend has to be hosted first.

Scanning the QR code from the dashboard is not built yet: the code is typed.

## Getting Started

This project is a starting point for a Flutter application.

A few resources to get you started if this is your first Flutter project:

- [Lab: Write your first Flutter app](https://docs.flutter.dev/get-started/codelab)
- [Cookbook: Useful Flutter samples](https://docs.flutter.dev/cookbook)

For help getting started with Flutter development, view the
[online documentation](https://docs.flutter.dev/), which offers tutorials,
samples, guidance on mobile development, and a full API reference.
