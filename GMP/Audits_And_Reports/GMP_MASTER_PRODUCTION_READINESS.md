# GMP — Production Readiness (local / staging / production)

Date: 2026-12-28.

**No staging or production environment exists. Nothing was deployed.** "Local" means this PC, synthetic data, and the local Firestore emulator.

## 1. Three levels, kept separate

| Level | Status |
|---|---|
| **Local readiness** | Substantial: service, health, logs, rate limit, retention purge, backup / restore, preflight, runbook, Dockerfile, load and failure characterisation, all verified locally |
| **Staging readiness** | Not started: no hosting platform, no staging Firebase project, no URL, no secrets (PL-04 / PL-10, EXT-03) |
| **Production deployment** | None |

## 2. Checklist PRD-01 … PRD-15 (definitions from `GMP_FINAL_COMPLETION_AUDIT.md`; counting rules unchanged)

| ID | Item | Counted complete? | Evidence / what is missing |
|---|---|---|---|
| PRD-01 | Production configuration | No | Engineering done: the preflight validates every variable and refuses the current empty environment (exit 1: 4 errors, 3 warnings, no secrets printed). Missing: real production values (PL-04). |
| PRD-02 | Hosting / deployment | No | Dockerfile exists, but **Docker is not installed on this PC, so the container was not built.** Platform not chosen (PL-03 / PL-10). |
| PRD-03 | Firestore indexes deployed | No | Documented (`FIRESTORE.md`); emulator-verified queries; not deployed (PL-07) |
| PRD-04 | API communication GMP ↔ System Backend | **Yes** | Harness 15 / 15 (earlier campaign) |
| PRD-05 | Logging and monitoring | No | Logs done (pseudonymous; no tokens, verified). No monitoring platform. |
| PRD-06 | Security review on deployed infrastructure | No | Code-level: `test_gmp_security_contract.py` (16 tests) and the earlier suites. **A real defect was found and fixed** (blank hold reference gave 500, now 422). No deployed-infrastructure review. |
| PRD-07 | Backup and recovery (platform) | No | GMP logical backup verified on SQLite and the Firestore emulator. Covered: consistency during writes, all-or-nothing on conflicts, recovery after an interrupted or failed restore, no file after a failed export, re-export identical. Missing: platform PITR / scheduled exports. |
| PRD-08 | Staging end-to-end | No | Local E2E only (authoritative backend, demo mode) |
| PRD-09 | Android (+ device) | No | Emulator run of the replacement (earlier). The 429 on-device check was not executed. No physical device. |
| PRD-10 | Firestore-emulator re-run | **Yes** | Section 4 |
| PRD-11 | Load / latency | **Yes** (local) | S1–S7 (2026-12-27); generation matrix 4 patients × 4 lengths (2026-12-28). Not a production capacity figure. |
| PRD-12 | Rate limiting | **Yes** | Per-patient; 429 + Retry-After, exposed to browsers |
| PRD-13 | Data-protection review | No | PL (GOV-3) |
| PRD-14 | Release process | No | Rollback by image tag documented; no release pipeline |
| PRD-15 | Unapproved inputs refused | **Yes** | Preflight `activation`: all "not pinned"; generation refused |

**Checklist: 5 / 15 = 33.3%.**

**Hard gates: 0 / 6.** These are approved catalogue, templates, policy, a registered reviewer, glucose classification and allergen data, all clinical.

**P = 0.5 × 0 + 0.5 × 33.3 = 16.7** (unchanged).

## 3. SQLite contention: what it means

At 16 concurrent threads, 5 requests got 503 `retry_later` (2026-12-27):
- **SQLite:** single-writer locking on one file.
- **Generation:** CPU-bound in one Python process.

This is a **test-environment limitation**, not a deployment design. Production uses `FirestoreStore`, which is concurrency-safe by optimistic commits and verified on the emulator. The response is the fail-safe one: no partial plan, and the same request id can retry. No storage change is warranted.

The real deployment risk is CPU: production needs more than one instance. The in-memory rate limiter is per instance, so a gateway limit is needed then (documented in `DEPLOYMENT.md`).

## 4. What staging needs (exact list; nothing here may be invented)

| Need | Owner | Notes |
|---|---|---|
| Hosting provider + region | Project lead (PL-03 / PL-10) | Runs the Dockerfile image; ≥ 2 instances recommended |
| Staging Firebase project | Project lead (EXT-03) | Never `dmsa-d5604` for tests |
| Service-account credentials | Project lead | Into the platform secret store → `DMS_FIREBASE_CREDENTIALS` |
| API URL + DNS + TLS | Project lead (PL-04) | → `gmpBaseUrl` in the dashboard, `kGmpBackendUrl` in the app |
| System Backend staging URL | Project lead | → `DMS_SYSTEM_BACKEND_URL` (https) |
| Service secret (≥ 32 characters, both backends) | Project lead | → `DMS_GMP_SERVICE_SECRET` / `GMP_SERVICE_SECRET` |
| CORS origins | Project lead | Dashboard + web-app origins → `DMS_CORS_ORIGINS`; `DMS_CORS_ORIGIN_REGEX=""` |
| Firestore indexes | Engineering after PL-07 | From `FIRESTORE.md` |
| Scheduler | Engineering | `/gmp/internal/regenerations/run` every 5 minutes, `/gmp/internal/assessments/purge` every 15 minutes |
| Monitoring + alerting | Project lead (platform) | 5xx, 503 bursts, 429 rate, regeneration failures |
| Backup storage + PITR | Project lead | Plus the logical `backup export` |
| Gateway rate limit | Platform | For more than one instance |

**Start-up check in staging:** `python -m app.gmp.meal_plans.preflight` must exit 0.

## 5. Tests behind this document

See `GMP_MASTER_TEST_EVIDENCE.md`.
