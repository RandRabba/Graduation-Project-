# patient_interface

The DMS Patient App (Flutter). It talks to Firebase directly (sign-in, readings, alerts); see
`firebase/README.md` at the root of the repository.

## Notifications and SOS

**Summary > Notifications** lists the alerts a reading raised and the SOS you sent. A critical alert
that reached your caregiver says "Caregiver notified", and "Seen by your caregiver" once they have opened
it in their app (pull down on the list to refresh). **Emergency SOS** records an alert in your own list
even when no caregiver was added; it only notifies a caregiver who has been added.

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

## Chat with your doctor

**Profile > Care team > Chat with your doctor** is a conversation with the doctor you linked with, stored in Firestore
(`conversations/...`, see `firebase/README.md`) and shared with the doctor dashboard. The app reads and writes it
directly, under the Firestore rules, and polls every 5 seconds while the chat is open (`lib/firestore_chat.dart`).
Without a linked doctor the chat says to link first. The chat is still behind the demo "Unlock chat" button
(`DemoEntitlementRepository`: nothing is really paid; it asks again each time the app starts).

**Profile > Care team > My medications** starts with **Today's doses**: every dose of today's medications with a tick
to mark it as taken (saved in `patients/{uid}/doses`, `lib/firestore_doses.dart`; the doctor's dashboard counts them
for the adherence). It then lists the medications the doctor prescribed: the ones to take now (dose, how often, at
what times, since when), then the earlier ones (stopped, replaced or finished). The medications themselves are read
only; they come from the prescriptions the dashboard sends when the doctor saves a consultation
(`lib/firestore_prescriptions.dart`, `conversations/{id}/prescriptions`). If the doses taken cannot be loaded (for
example the rules are not deployed yet) the medications still show and the ticks are off. Pull down to refresh. It is
not behind the demo "Unlock chat" button.

**Profile > Care team > Doctor's instructions** lists the medical instructions the doctor wrote on the dashboard,
newest first (`lib/firestore_instructions.dart`). The app only reads them; pull down to refresh. It is not behind
the demo "Unlock chat" button.

After updating, **deploy the new rules**: `firebase deploy --only firestore` in the `firebase` folder.

## Getting Started

This project is a starting point for a Flutter application.

A few resources to get you started if this is your first Flutter project:

- [Lab: Write your first Flutter app](https://docs.flutter.dev/get-started/codelab)
- [Cookbook: Useful Flutter samples](https://docs.flutter.dev/cookbook)

For help getting started with Flutter development, view the
[online documentation](https://docs.flutter.dev/), which offers tutorials,
samples, guidance on mobile development, and a full API reference.
