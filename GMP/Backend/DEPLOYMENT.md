# GMP Backend — Deployment Guide (no deployment has been performed)

**Status:** documentation and a platform-neutral container definition only. No environment, project, credential or
hosting platform has been chosen or configured (project-lead decision). Production generation stays refused until
approved clinical inputs are pinned (see "Activation").

## 1. What runs

- One FastAPI app: `uvicorn app.main:app --host 0.0.0.0 --port 8000` (from `backend/`).
- GMP routes under `/gmp/...`. Legacy DMS routes of this repository (`/auth`, `/alerts`, `/caregivers`, `/chat`,
  `/reminders`, `/glucose`) are unchanged; whether they are deployed is a project-lead decision.
- The ML library `dms_ml.meal_plan` is imported **in-process** (no ML microservice). Install the authoritative ML
  repository as a package or put it on `PYTHONPATH`; runtime dependency: pydantic only.
- Storage: Firestore through `FirestoreStore` (`DMS_FIREBASE_CREDENTIALS` set) or SQLite for local work.

## 2. Configuration (environment variables)

| Variable | Required | Purpose |
|---|---|---|
| `DMS_FIREBASE_PROJECT_ID` | yes (prod) | Firebase project whose ID tokens are accepted (patients, doctors) |
| `DMS_FIREBASE_CREDENTIALS` | yes (prod) | service-account JSON path for Firestore; unset = SQLite |
| `DMS_SQLITE_PATH` | dev only | SQLite file |
| `DMS_SYSTEM_BACKEND_URL` | yes | System Backend base URL (patient-data bundle, doctor-link checks) |
| `DMS_GMP_SERVICE_SECRET` | yes | shared secret of the service assertions (>= 32 chars, same value as `GMP_SERVICE_SECRET` on the System Backend); unset = GMP service calls answer 503 |
| `DMS_GMP_FIRESTORE_TIMEOUT_SECONDS` | no (10) | bound of every GMP Firestore operation |
| `DMS_GMP_RATE_LIMITS` | no | e.g. `generate=10/60,assess=30/60,confirm=10/60` (defaults); `off` disables. In-memory per instance |
| `DMS_GMP_CATALOGUE_PATH` + `_SHA256` | activation | pinned, production-registered food catalogue |
| `DMS_GMP_TEMPLATE_REGISTRY_PATH` + `_SHA256` | activation | pinned, registered template registry |
| `DMS_GMP_POLICY_PATH` + `_SHA256` | activation | pinned, registered generation policy |
| `DMS_GMP_CATEGORY_RULES_PATH` + `_SHA256` | optional | pinned, registered cross-category rules (unset = every cross-category replacement refused) |
| `DMS_CORS_ORIGINS`, `DMS_CORS_ORIGIN_REGEX` | web app | explicit origins; default regex allows localhost only |
| `DMS_JWT_SECRET`, `DMS_TOKEN_TTL_DAYS`, `DMS_GMP_AUTH_KEY`, `DMS_GMP_DELIVERY_SERVICE_KEY` | legacy | legacy DMS routes / the old GMP task-plan modules of this repo (not the meal-plan system) |

Secrets come from the platform's secret store; never from files in the repository. Nothing in the repository
contains a secret.

Check the configuration before every start (no network access, no secret values printed; exit 1 on any error):

    python -m app.gmp.meal_plans.preflight            # production rules
    python -m app.gmp.meal_plans.preflight --development

## 3. Container (platform-neutral)

`backend/Dockerfile` builds the app with the ML library copied in from a build context:

    docker build -f backend/Dockerfile --build-context ml=<path to the authoritative ML repo> -t gmp-backend backend

It runs as a non-root user, exposes 8000 and has a health check on `/gmp/health`. Not built or pushed anywhere yet.

## 4. Firestore

- Indexes: `app/gmp/meal_plans/FIRESTORE.md` (composite indexes for `gmp_mealplan_states`, `gmp_mealplan_days`,
  `gmp_mealplan_snapshots`). They are not in the monorepo `firebase/firestore.indexes.json`; where they live depends
  on which Firebase project hosts GMP (decision PL-07). Deploy them to a **non-production** project first.
- Security rules: GMP collections are server-only (no client rule matches `gmp_*`).
- Backups: enable point-in-time recovery or scheduled exports for the GMP collections (data-protection decision).

## 5. Scheduled jobs (System Backend scheduler, service assertions)

| Endpoint | Purpose | Suggested schedule |
|---|---|---|
| `POST /gmp/internal/regenerations/run` | retry an owed critical-episode regeneration | every 5 minutes |
| `POST /gmp/internal/assessments/purge` | delete expired replacement assessments (retention) | every 15 minutes |

## 6. Monitoring

- Health: `GET /gmp/health` (liveness + whether approved inputs are configured; no secrets) and `GET /health`.
- Logs: `gmp.requests` (method, route template, status, duration - no ids, bodies or tokens) and `gmp.audit`
  (consequential actions with pseudonymous ids: plan replaced, hold viewed / cleared, history viewed, purge).
- Alert on: 5xx rate, 503 bursts (storage / System Backend unavailable), 429 rate, regeneration technical
  failures, purge failures.

## 7. Activation (clinical gates - not engineering)

Production refuses every plan until ALL of these exist: approved food catalogue, approved template registry,
approved generation policy (each pinned by path + SHA-256 AND registered in the ML library's production registry),
a registered reviewer, and approved patient targets. See `GMP_FINAL_COMPLETION_AUDIT.md`.

## 7a. Logical backup of the GMP data (in addition to platform backups / PITR)

    python -m app.gmp.meal_plans.backup export <new-file.jsonl>   # never overwrites an existing file
    python -m app.gmp.meal_plans.backup verify <file.jsonl>       # integrity + no dangling plan references
    python -m app.gmp.meal_plans.backup check  <file.jsonl>       # dry run against the configured store
    python -m app.gmp.meal_plans.backup restore <file.jsonl>      # create-only; any conflict = nothing written

The export reads the commit points first, so it is consistent while the service runs. A restore that stops halfway
(crash, timeout) is completed by running it again. Practise restores into an EMPTY non-production store only.

## 8. Rollback

Deploy by immutable image tag; roll back by redeploying the previous tag. Plan data are append-only (state
revisions, plan versions): a rollback never rewrites stored plans. Pinned inputs are versioned by SHA-256; reverting a
pin reverts the inputs for NEW plans only.
