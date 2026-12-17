# Workflows and Data Flow

Status labels used: **Working** (implemented, with test evidence), **Partial**, **Simulated**, **Not
implemented**. "Emulator" means it was verified on the Firebase emulators, not on the live project.

## Architecture diagram

```mermaid
flowchart TB
  subgraph Phone[Patient's phone]
    PA[Patient App]
    LN[Local notifications<br/>flutter_local_notifications]
    SC[[Mi Smart Scale 2]]
  end
  subgraph CG[Caregiver's phone]
    CA[Caregiver App<br/>mock by default,<br/>Firebase with BACKEND=firebase]
  end
  subgraph Browser
    DD[Doctor Dashboard]
  end
  subgraph Computer[Developer computer - local only]
    BE[FastAPI backend :8000]
    JOB[run_reports.py / run_test_reports.py<br/>manual, not scheduled]
  end
  subgraph FB[Firebase project]
    AUTH[Auth]
    FS[(Firestore)]
  end
  SC -. BLE adverts .-> PA
  PA --> LN
  PA <-->|SDK, rules| FS
  PA -->|SDK| AUTH
  PA -->|HTTP: redeem code, email,<br/>reports + PDFs| BE
  CA <-->|SDK, rules| FS
  CA -->|SDK| AUTH
  DD -->|REST sign-in| AUTH
  DD -->|HTTP + ID token| BE
  BE -->|Admin SDK, no rules| FS
  JOB -->|Admin SDK| FS
```

**Who is responsible for what:**

| Operation | Responsible component |
|---|---|
| Sign-in, identity | Firebase Auth (all parts); backend verifies tokens |
| Patient's own health data (readings, weights, doses, reminders, alerts) | Patient App → Firestore, protected by rules |
| Caregiver invitation, critical alerts, SOS to the caregiver | Patient App → Firestore |
| Caregiver viewing | Caregiver App ← Firestore (rules) |
| Everything the doctor sees or does | Backend (Admin SDK), with checks on doctor role and link |
| Link codes, doctor–patient links | Backend only |
| Clinical status, alerts and notifications shown to doctors | Computed **in the browser** (`core/clinical.js`, `core/notify.js`) |
| Health report generation, storage and authorization | Backend (`app/reports/`) |

## Relationship diagram (patient – doctor – caregiver)

```mermaid
flowchart LR
  P((Patient))
  D1((Doctor A))
  D2((Doctor B))
  C((Caregiver))
  P -- "links/{caregiverEmail}<br/>pending → active<br/>(0 or 1 caregiver)" --> C
  D1 -- "linkCodes/{code}" --> P
  P -- "redeem → doctors/A/patients/P {seq, linkedAt}" --> D1
  P -- "redeem → doctors/B/patients/P {seq, linkedAt}" --> D2
  D1 --- CONV1["conversations/A_P<br/>messages, instructions, prescriptions"]
  D2 --- CONV2["conversations/B_P"]
```

A patient can have several doctors and at most one caregiver. A caregiver follows exactly one patient (v1).

---

## 1. Patient registration and login — **Working**

1. The patient opens the app and taps sign up. `createUserWithEmailAndPassword` creates the account (email in
   lower case).
2. The app writes `users/{uid}` with role `patient` and the profile fields. If this fails, the Auth user is
   deleted.
3. A guided tour of the 4 tabs is shown once.
4. **Login:** `signInWithEmailAndPassword`, then the profile is loaded. A missing profile is created; a
   non-patient role is signed out (`err_not_patient`).
5. On sign-in the app loads today's readings, the glucose trend, weights, the unread alert count and reminders,
   and syncs local reminder notifications. On sign-out everything in memory is cleared.

The session persists through Firebase's own storage. Language and theme do not persist.

## 2. Glucose reading and sensor data flow — **Working (manual); Simulated (sensor)**

```mermaid
sequenceDiagram
  participant P as Patient App
  participant FS as Firestore
  participant CG as Caregiver App
  participant BE as Backend
  participant DD as Dashboard
  P->>FS: create patients/{uid}/readings/manual-{sec} (rules: owner)
  alt value < 70 or > 180
    P->>FS: patients/{uid}/alerts/{readingId}
    opt critical (<54 or >250) and reading within 3 h and active caregiver
      P->>FS: caregiverNotifications/{uid}_{readingId}
      FS-->>CG: live listener shows the alert
    end
  end
  DD->>BE: GET /patients/{n}/readings (doctor token)
  BE->>FS: Admin SDK read (link checked)
  BE-->>DD: [{id, v, at, src, type}]
```

* The Dexcom G7 "pairing" only stores a 4-digit code and runs a 30-minute countdown (**Simulated**). No sensor
  data is received.
* The doctor's clinical status and alerts are computed in the browser from the readings.

## 3. Weight measurement through Xiaomi BLE — **Working (unit-tested); real-device reliability needs manual confirmation**

1. Profile › Mi Smart Scale 2 opens `ScaleScreen`. Bluetooth permission and adapter state are checked.
2. `BluePlusScaleScanner` scans for advertisements with service data `181D` (scan only, no connection).
3. Each payload is decoded (`mi_scale.dart`; weight in bytes 1–2, 1/200 kg). The session follows the weight
   until the same value repeats ("steady").
4. The patient confirms, enters an optional height, and the app saves `patients/{uid}/weights/mi_scale_2-{sec}`
   (rules validate every field).
5. Watchdogs restart a silent scan (an Android 13 issue); timeouts lead to a "not found" state.
6. Manual alternative: Weight history › add, which saves `manual-{sec}`.
7. The doctor sees weights through `GET /patients/{n}/weights`. Caregivers are denied.

The live Firestore project must have the `weights` rules deployed (**Unknown**).

## 4. Patient–doctor linking through link codes — **Working (tests + emulator end-to-end)**

```mermaid
sequenceDiagram
  participant DD as Dashboard
  participant BE as Backend
  participant FS as Firestore
  participant PA as Patient App
  DD->>BE: POST /doctor/link-codes {label}
  BE->>FS: linkCodes/DMS-XXXX-XXXX-XX {doctorUid, status: pending}
  BE-->>DD: code (shown to the doctor; given to the patient in person)
  PA->>PA: normalise and validate the typed code locally
  PA->>BE: POST /link-codes/redeem {code} (patient token)
  BE->>FS: transaction: code pending → used (usedBy)
  BE->>FS: doctors/{d}/patients/{p} {seq: lastSeq+1, linkedAt}
  BE->>FS: conversations/{d}_{p} (create if missing)
  BE-->>PA: {alreadyLinked, doctorName}
```

* A wrong, used or cancelled code gets the same 404. After 5 failures in 15 minutes the answer is 429 (the
  counter is in memory, per server process).
* The Patient App shows, before linking, that linking automatically shares health reports while linked.

## 5. Patient–caregiver linking — **Working (Firebase mode); the default caregiver build is mock**

1. Patient App › Caregiver › add an email. This writes `links/{email}` with `status: pending` and
   `shareGlucose: true`.
2. The caregiver registers in the Caregiver App with that email. The rules allow the caregiver profile only
   because the invitation exists.
3. The Caregiver App claims the link: `status: active`, `caregiverUid`.
4. The caregiver reads the patient's profile and readings (rules) and the critical notifications addressed to
   their email.
5. Either side deletes `links/{email}`, and access ends at once (the live listener moves to "no linked patient").

## 6. Health report generation and automatic delivery — **Working on tests and emulator; not scheduled in production**

```mermaid
sequenceDiagram
  participant JOB as Report job (manual run)
  participant FS as Firestore
  participant BE as Backend API
  participant DD as Dashboard
  participant PA as Patient App
  JOB->>FS: users where role == patient
  JOB->>FS: reportEnrollment/{uid} (create once: anchor day)
  loop every 14-day period ended + 3 h
    JOB->>FS: create healthReports/{uid}_{firstDay} status generating (exactly once)
    JOB->>FS: read profile, readings, weights, prescriptions, doses
    JOB->>JOB: summary → render EN and AR PDFs
    JOB->>FS: pdfChunks_en / pdfChunks_ar + status ready
    loop each doctor linked now (linkedAt ≤ generatedAt)
      JOB->>FS: deliveries/{doctorUid} {linkSeq} (create once)
    end
  end
  DD->>BE: GET /patients/{n}/reports
  BE->>FS: current link + delivery + linkSeq match?
  BE-->>DD: list (New = not acknowledged)
  DD->>BE: GET /patients/{n}/reports/{id}/pdf?lang=ar (token in header)
  BE->>FS: re-check access, load chunks, verify SHA-256
  BE-->>DD: application/pdf (no-store)
  PA->>BE: GET /me/reports, /me/reports/{id}/pdf
```

How the job is started: `python -m scripts.run_reports` by hand, or a Windows scheduled task that **has not been
created**. The HTTP trigger is disabled.

## 7. Doctor access to patient reports — **Working (tests + emulator)**

See the sequence above. Every list and PDF request re-checks three things: current link, delivery exists, same
link number. A failure answers 404.

## 8. Doctor–patient link removed and later restored — **Working for reports; other data behaves differently**

| Data | After unlink | After relink (new link code) |
|---|---|---|
| Health reports delivered before | Hidden from that doctor (404) | **Stay hidden** (different `seq`) |
| Reports generated while unlinked | Not delivered to that doctor | Not delivered (not linked at generation) |
| New reports | — | Delivered |
| Patient's own reports | Always available | Always available |
| Other doctors' access | Unchanged | Unchanged |
| Dashboard patient file, readings, weights, doses, SOS | 404, the patient disappears | Visible again, under a **new patient number** |
| Chat / instructions / prescriptions (`conversations/{d}_{p}`) | Not deleted. The patient can still **read** them (rule needs only `patientUid`) but cannot send messages (rule needs the link) | The same conversation is reused, so the **old history comes back** |
| Consultations and acks (`doctors/{d}/patients/{p}/consultations`, `/acks`) | Not deleted. Firestore does not cascade-delete subcollections | The link document is re-created at the **same path**, so **old consultations and review states reappear** (by Firestore semantics; **not tested**) |

Unlinking is possible **only** with `backend/scripts/link_patient.py --remove`. There is no UI for it.

## 9. Medication and reminder workflows

* **Prescriptions — Working:**
  1. The doctor documents a consultation with medication actions.
  2. The backend stores it.
  3. The dashboard derives prescription versions and POSTs `prescriptions/sync`.
  4. The backend writes `conversations/{d}_{p}/prescriptions`.
  5. The Patient App lists the medicines and today's doses.
* **Dose log and adherence — Working:**
  1. The patient ticks a dose (`patients/{uid}/doses`).
  2. The backend computes due doses in the clinic time zone (missed = not marked within 3 hours).
  3. `GET /doses` returns them, and the dashboard shows adherence.
* **Patient reminders — Working:** stored in `patients/{uid}/reminders` and scheduled as local phone
  notifications.
* **Doctor reminders — Working:**
  1. The dashboard POSTs `/patients/{n}/reminders`.
  2. The backend writes them with `source: doctor`.
  3. The Patient App shows them with a doctor badge and schedules them.

  However, **no in-app "new reminder from your doctor" alert is written** (only demo data has that type).
* **Medication reminders on the dashboard:** derived in the browser, not stored.

## 10. Notifications and emergency alerts

| Notification | Status | Mechanism |
|---|---|---|
| Patient glucose alerts | Working | Written by the Patient App to `patients/{uid}/alerts`; read in-app |
| Caregiver critical alert | Working (Firebase mode) | `caregiverNotifications`; Caregiver App live listener while open |
| SOS | Working | Patient App batch: own alert + caregiver notification; dashboard sees it via `GET /sos`; caregiver can call the patient's phone |
| Reminder notifications | Working | Local phone notifications |
| Doctor notifications | Working (computed) | Built in the browser from data; review stored through `…/ack` |
| "Report ready" for the patient | Implemented, **disabled** | `REPORTS_PATIENT_ALERTS=false` |
| Push notifications (FCM) to any app when closed | **Not implemented** | — |
| Caregiver notification preferences | Partial | Stored, not used by anything |
