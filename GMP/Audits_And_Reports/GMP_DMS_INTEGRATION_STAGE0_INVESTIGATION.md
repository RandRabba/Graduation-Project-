# GMP ↔ DMS System Backend Integration — Stage 0 Investigation (read-only)

Date: 2026-12-26 · No file in any repository was changed · Synthetic data only.

| Repository | Branch / HEAD | Status entries |
|---|---|---|
| GMP Backend (`Documents\patient_interface`) | `gmp-stage1-contracts` / `c5a1ca9` | 60 |
| DMS System Backend (`Documents\DMS_System_Backend`) | `main` / `efd1e25` | 80 |
| ML (inspected only) | `ml-improvements` / `59020ae` | 95 |

## Headline

**Both halves of the connection are already implemented, and their contracts match**:
- DMS endpoint, GMP client, service assertions and the shared data contract;
- cross-repository contract tests pass.

**The two backends have never been run together:** no test connects them over HTTP. GMP's orchestrator tests replace the real client with a fake.

**One real blocker:** a *successful* plan from real DMS data is impossible today by design, because of the production locks and the `data_use` rule. Section 8 lists the options; it needs your decision.

## 1. DMS endpoints and contracts

**`GET /api/v1/gmp/patient-data-bundle`** ([gmp_data.py](../../Documents/DMS_System_Backend/backend/app/api/v1/gmp_data.py))

| Item | Exact behaviour |
|---|---|
| Header `Authorization` | `Bearer <the PATIENT's Firebase ID token>`; `require_patient` (role patient) |
| Header `X-DMS-Service-Assertion` | HS256 JWT, `iss=dms-gmp-backend`, `aud=dms-system-backend`, `purpose=gmp.patient_bundle`, `sub=<patient uid>`, `iat/exp` (≤ 120 s), `jti` |
| Assertion checks | secret `GMP_SERVICE_SECRET` (≥ 32 characters, else **503**); signature, issuer, audience, purpose, `sub == token uid`; lifetime; **single use, stored durably** (Firestore `gmpServiceAssertions/{sha256(jti)}`, atomic create) → failure **403** |
| Token re-check | `verify_token(check_revoked=True)`: invalid, expired or revoked → **401**; Firebase down → **503**; uid mismatch → **401** |
| Response | `PatientDataBundle 1.0.0` (strict, unknown fields refused) for **that patient only** |

**`GET /api/v1/gmp/doctor-authorization?patient_uid=`**
- doctor token plus an assertion with `purpose=gmp.doctor_link_check`;
- returns `{"linked": true, "doctor_uid"}` or 403;
- used by GMP only for clearing a generation hold.

**Phase 10B patient APIs** (`/me/patient-info*`, `/patients/{id}/patient-info*`, `/patients/{id}/nutrition-targets*`):
- these are for **apps** (patient and doctor tokens);
- GMP **does not and should not** call them: the bundle is the GMP interface, and it already includes the Phase 10B data, mapped in `services/patient_info.py`.

**Bundle fields and their representation** ([schemas/gmp_patient_data.py](../../Documents/DMS_System_Backend/backend/app/schemas/gmp_patient_data.py), [services/gmp_patient_data.py](../../Documents/DMS_System_Backend/backend/app/services/gmp_patient_data.py))

Every field is `{status: provided|not_collected|unknown|not_applicable, source, …}`. A value is present **exactly** when the status is `provided`, and nothing is defaulted.

| Field | DMS source | Representation |
|---|---|---|
| `date_of_birth` | `users/{uid}.dateOfBirth` | `value: date`; source `patient_app_registration` |
| `sex` | Phase 10B section | `female`/`male` → provided; `declined` → `unknown` (source `declined`); none → `not_collected` |
| `diabetes_type` | `users/{uid}.diabetesType` + latest consultation `dx.type` | one source → that one (`patient_reported` true/false); equal → doctor's; **different → `unknown`, `conflict_patient_vs_doctor`**; unrecognised → `unknown` |
| `height` / `weight` | Phase 10B measurements | latest `measured_on`: `value`, `unit cm/kg`, `measured_on`; source `patient_reported` / `clinician_recorded` |
| `allergies` | Phase 10B section | none → `not_collected`; **patient-reported and unreviewed → `unknown`, `patient_reported_unreviewed`** (while `GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES=False`); "other" entry → `unknown`; else `provided` with `confirmed_none` or `allergens[]`, source = review status |
| `dietary_restrictions` | Phase 10B section | the same rules as allergies; `items[]` = codes |
| `conditions` | latest consultation `dx.conditions` | `items[{code, recorded_on}]` |
| `medications` | active prescriptions | names only (never doses) |
| `glucose_readings` | readings in the 90-day window | every item has `classification: "unclassified"` (DMS has no authoritative classifier) |
| `confirmed_meals` | confirmed meal analyses | only meals whose **every** component has a matched `bahrain_fct`/`usda_fdc` record |
| `nutrition_targets` | Phase 10B target sets | newest **approved** → provided (`approval_status: approved`); else newest **pending** → provided (`pending_approval`); only drafts → `unknown`, `nutrition_targets_not_submitted`; only rejected → `unknown`, `nutrition_targets_rejected`; none → `not_collected`. **`target_set.data_use` is always `"production"`** |

**Existing DMS tests**
- `tests/test_gmp_data.py`, 17 tests: bundle for the authenticated patient, explicit statuses, data minimisation, assertion required, bound and single use, durable replay, role and uid isolation, revocation, 503 when not configured, doctor authorization, golden fixture, unmatched meals, unrecognised values, glucose-event signing.
- `tests/test_patient_info.py`: Phase 10B, including the bundle's mapping and its validation against the authoritative ML contract (with `DMS_ML_DIR`).

## 2. GMP integration points

| Piece | File | Status |
|---|---|---|
| DMS HTTP client | `backend/app/gmp/meal_plans/data_source.py` `SystemBackendClient` | **Implemented**: `GET {DMS_SYSTEM_BACKEND_URL}/api/v1/gmp/patient-data-bundle` with the patient token and an assertion; 401/403/404 → `SourceRejected`; timeout, network, 429, 5xx → `SourceUnavailable`; non-JSON, contract failure or another patient's id → `SourceInvalid`; validates against `dms_ml…PatientDataBundle`; logs no body or token |
| Assertion signer | `service_auth.py` `encode_assertion` | **Implemented**: same issuer, audience, purpose names and 120 s rule as DMS; `DMS_GMP_SERVICE_SECRET` (≥ 32 characters) |
| Patient identity | `identity.py` | **Implemented**: verifies the app's Firebase ID token (PyJWT + Google certificates, `DMS_FIREBASE_PROJECT_ID`); keeps the raw token to forward to DMS |
| Wiring | `routers/gmp_meal_plans.py` `get_data_source()` | **Implemented**: a process-wide `SystemBackendClient()` (timeout **5 s**, fixed) |
| Orchestration | `orchestrator.py` `request_plan` → `fetch_bundle` → `_generate` | **Implemented**: snapshot stored → `assess_plan_request` → refuse if `proceed` is false → refuse if no approved catalogue or registry → `generate_meal_plan` (engine 1.3.0) → `verify_meal_plan` → commit. Source errors → 503 / 403 / 404 / 502 |
| Production engine | `production_engine_config()` | `data_use="production"`, `registry=None`, `policy=None` → **always refuses** |
| Tests | `tests/test_gmp_meal_plans.py` (45) + fixtures `FakeSource` | the client is **replaced by a fake**; there is **no test of `SystemBackendClient` itself** |
| Contract sync | ML `tests/test_meal_plan_bundle_sync.py` | DMS golden bundle validates against the ML contract (passes with `DMS_SYSTEM_BACKEND_DIR`) |

## 3. Implemented versus missing

| | State |
|---|---|
| DMS bundle endpoint, dual authentication, replay, revocation, Phase 10B mapping | ✅ implemented and tested (DMS) |
| GMP client, signer, identity, orchestration, refusals | ✅ implemented; orchestration tested with a fake source |
| Contract compatibility (same model, both sides) | ✅ tested across repositories |
| **Unit test of `SystemBackendClient`** (status mapping, headers, contract and patient checks, timeout) | ❌ missing |
| **Live GMP ↔ DMS test over HTTP** | ❌ missing: **the backends are not yet demonstrated as connected** |
| A configurable GMP→DMS timeout | ❌ fixed at 5 s (see risks) |
| **Successful generation from a real DMS bundle** | ❌ impossible by design today (section 8, blocker B1) |
| DMS → GMP glucose events (regeneration lifecycle) | ❌ the DMS client exists (`system_assertion`, `GMP_BACKEND_BASE_URL`) but is "not wired". Not needed for plan generation; outside this milestone |

## 4. Authentication flow (already designed and implemented; proposed unchanged)

1. Patient app → **GMP**: `Authorization: Bearer <Firebase ID token>`.
2. GMP verifies the token (signature, `aud` = Firebase project, expiry), giving `VerifiedIdentity(uid, token)`.
3. GMP signs an **assertion**: HS256, `iss=dms-gmp-backend`, `aud=dms-system-backend`, `purpose=gmp.patient_bundle`, `sub=uid`, 60 s lifetime, random `jti`.
4. GMP → **DMS** bundle endpoint with **both** the patient's token and the assertion.
5. DMS:
   1. verifies the assertion (purpose, `sub`, lifetime, **single use** stored durably in Firestore);
   2. re-verifies the patient's token **with revocation**;
   3. checks that the token's uid equals `sub`.
6. DMS returns only that patient's bundle. GMP validates the contract and that `patient_id == uid`.

**Properties**
- A stolen service secret alone cannot read an arbitrary patient's data (the patient's token is also required).
- A stolen patient token alone cannot call DMS's GMP endpoint (the assertion is also required).
- Replays are refused, and there is no reflection (issuer and audience are distinct).
- **Logging:** no body, token or patient value is logged on the GMP side; DMS returns generic error details.

**Secrets**
- the same 32+ character value as `DMS_GMP_SERVICE_SECRET` (GMP) and `GMP_SERVICE_SECRET` (DMS), held only in each server's environment or `.env`, which is git-ignored, and **never committed**;
- both backends must trust the **same Firebase project**;
- for local tests: a random throwaway value generated per run.

**Timeouts**
- GMP waits 5 s for DMS;
- DMS itself makes one Firebase revocation call plus several Firestore reads.

## 5. Field mapping table (DMS bundle → GMP / ML contract)

The ML contract is **the same model**: DMS mirrors `dms_ml.meal_plan.contracts.PatientDataBundle`, and the sync tests prove it.

| Field | Types / units | Statuses | Match | What GMP does (no policy = production today) |
|---|---|---|---|---|
| `patient_id` | str | — | ✅ | must equal the verified uid, else `SourceInvalid` |
| `date_of_birth` | date | same 4 | ✅ | optional unless the policy requires it |
| `sex` | `female`/`male` | `declined` → `unknown` | ✅ | optional unless required |
| `diabetes_type` | 5 codes + `patient_reported` | conflict → `unknown` | ✅ | not provided → `diabetes_type_missing` |
| `height`/`weight` | float, `cm`/`kg`, `measured_on` | same | ✅ | optional unless required; age judged downstream |
| `allergies` | `confirmed_none`, `allergens[]` (14 codes) | unreviewed / other → `unknown` | ✅ | not provided → `allergy_information_missing` |
| `dietary_restrictions` | `items[]` (4 codes) | same | ✅ | unknown → refused when the policy requires known restrictions |
| `conditions`, `medications` | codes / names | same | ✅ | policy rules |
| `glucose_readings` | mg/dL, `classification` | always `unclassified` | ✅ | **no glucose personalisation**; GMP's glucose lifecycle needs classification, which DMS does not provide |
| `confirmed_meals` | `food_ref` (`bahrain_fct:` / `usda_fdc:`), g/ml | — | ✅ | used for preservation |
| `nutrition_targets` | `TargetSet` 1.0.0, `approval_status` | pending → `targets_not_approved` | ✅ shape; ⚠ **`data_use` always `production`** | must match the request's `data_use` |

**Compatibility findings**
- No field, type, unit or status mismatch.
- No authentication incompatibility. Header names, JWT claims, purpose strings and the 120 s rule are identical on both sides.
- Configuration names differ by design: GMP `DMS_GMP_SERVICE_SECRET` versus DMS `GMP_SERVICE_SECRET`.
- `DMS_SYSTEM_BACKEND_URL` must be the DMS **root** (GMP appends `/api/v1/...`).

## 6. Integration test plan (synthetic patients, two real backends on 127.0.0.1)

**Setup**
- **DMS process:** the real app with its own test doubles: in-memory `FakeFirestore` seeded per scenario and the test token verifier; `lifespan` off, so no Firebase initialisation. (This approach was proven earlier in a scratch launcher.)
- **GMP process:** the real app and the **real `SystemBackendClient`** pointed at DMS. Overrides: the test token verifier (same tokens as DMS) and an in-memory or SQLite store. Engine: `production_engine_config()`.
- **Shared:** a throwaway secret, the same in both processes.

| # | Scenario (DMS seed) | Expected result |
|---|---|---|
| 1 | Valid patient: everything provided (allergies clinician-reviewed, restrictions reviewed, sex, height, weight, diabetes type agreeing, **approved** targets) | Connection succeeds; GMP refuses with `policy_not_approved` (and then no catalogue or registry): production lock preserved. **A successful plan needs blocker B1 resolved** |
| 2 | Allergies never answered | refusal includes `allergy_information_missing` (status `not_collected`) |
| 3 | Allergies / restrictions patient-entered, unreviewed | allergies `unknown` / `patient_reported_unreviewed` → `allergy_information_missing`; restrictions unknown → refused |
| 4 | No height or weight | assessment lists them as missing (blocking only if the policy requires them) |
| 5 | No targets / only pending / only rejected | `targets_missing` / `targets_not_approved` / unknown |
| 6 | Diabetes-type disagreement | `diabetes_type_missing` (status `unknown`, `conflict_patient_vs_doctor`) |
| 7 | Doctor token, or a different patient | DMS 401/403 → GMP **403**, nothing stored |
| 8 | Invalid or expired token | GMP 401 (its own verification) |
| 9 | Wrong or missing service secret / replayed assertion | DMS 403 or 503 → GMP 403 / 503 |
| 10 | DMS stopped, or slower than 5 s | GMP **503 retry later**, nothing stored |
| 11 | Malformed DMS answer, or another patient's id (stub DMS) | GMP **502**, nothing used |
| 12 | Success end to end (generation, validation, storage, retrieval) | needs B1 option B (below), or keep proving success with the existing synthetic demo path |

**Plus unit tests** for `SystemBackendClient` with `httpx.MockTransport`: the exact headers, each status mapping, timeout, non-JSON, contract failure and patient mismatch.

## 7. Files a later implementation would touch

| Repository | File | Change |
|---|---|---|
| GMP Backend | `backend/tests/test_gmp_system_backend_client.py` (new) | unit tests of the real client |
| GMP Backend | `backend/tests/test_gmp_dms_integration.py` (new, opt-in `DMS_INTEGRATION_URL`) | scenarios 1–11 against a running DMS |
| GMP Backend | `backend/app/gmp/meal_plans/data_source.py` (optional) | timeout from `DMS_SYSTEM_BACKEND_TIMEOUT_SECONDS`, default 5 s, behaviour unchanged |
| DMS | `backend/scripts/run_local_gmp_test_server.py` (new, optional) | the local test DMS (`FakeFirestore` and test tokens); refuses to start without an explicit flag; binds 127.0.0.1 only. Alternatively keep it outside the repositories |
| DMS (**only if option B is approved**) | `app/core/config.py`, `app/services/patient_info.py` (`target_set_contract`), `tests/test_patient_info.py` | a test-instance setting that labels target sets `synthetic_test`, impossible to enable in production |
| ML | none | — |
| Firestore rules | none | — |

## 8. Risks and blockers

- **B1 (blocker for a successful plan):**
  - DMS labels every target set `data_use: "production"`;
  - the production engine has no approved policy, catalogue or registry, so it refuses;
  - the synthetic engine refuses production targets (`data_use_mismatch`), by design.

  Options:
  - **A (recommended for 26–27 Dec):** prove the connection and every refusal with real DMS data (scenarios 1–11). Keep showing successful generation through the existing synthetic demo.
  - **B:** add a guarded DMS *test-instance* switch that labels target sets `synthetic_test`, plus a GMP synthetic engine, to show a full success over the real connection. This is a small DMS change and needs your approval.
  - **C:** real approvals (clinical, not engineering).
- **R1, timeout:** GMP waits 5 s, while DMS makes a Firebase revocation call plus Firestore reads. On slow networks GMP will report "retry later". Measure in the live test, and make it configurable if needed.
- **R2, configuration:**
  - both secrets must match;
  - both backends must use the same Firebase project;
  - `DMS_SYSTEM_BACKEND_URL` must be the root;
  - DMS answers 503 while `GMP_SERVICE_SECRET` is empty, which is today's default ("feature off").
- **R3, replay store:** DMS needs Firestore (fake in tests) for single-use assertions. If it fails, requests fail closed (500/503).
- **R4, glucose events (DMS → GMP):** not wired. Regeneration on critical readings cannot run end to end yet. Outside this milestone.
- **R5, glucose readings:** they arrive `unclassified`. Any glucose-dependent GMP behaviour stays inactive; this is correct.
- **R6, uncommitted work:** the GMP Backend has no remote and no commits since `c5a1ca9`. The verified backup of 24 Dec covers it.

## 9. Implementation sequence (26–27 December)

| When | Step |
|---|---|
| 26 Dec, morning | `SystemBackendClient` unit tests (MockTransport) |
| 26 Dec, afternoon | Two-process local harness (local test DMS + GMP with the real client); scenario 1 (connected, production refusal) and 7–9 (authentication) |
| 27 Dec, morning | Scenarios 2–6 (data states), 10–11 (DMS down, timeout, malformed via a stub); timeout measurement |
| 27 Dec, afternoon | If option B is approved: test-instance labelling + success scenario 12. Then full regression (ML, GMP with and without ML, DMS, Flutter), verified backup, report |

**Not claimed:** the two backends are **not** yet shown to be connected. That is demonstrated only once the live tests in section 6 pass.

## Confirmation

- Read-only: no file was edited in any repository; Git status lists and content fingerprints are unchanged.
- No branch change, commit, push, deploy, reset, clean or stash.
- No credentials were read or printed; no production Firebase was used.
