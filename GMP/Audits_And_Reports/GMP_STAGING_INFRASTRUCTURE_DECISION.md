# GMP — Staging Infrastructure Decision (PL-04 / PL-10)

**For:** the project lead.

**Date:** 2026-12-28.

**Status:** proposal only. No account was created, nothing was purchased or deployed, and no credential exists or is shown.

**Costs are not estimated here.** No current pricing evidence was gathered, so none is claimed. Pricing should be checked on the providers' official pages once a shortlist is chosen.

## 1. What GMP needs in staging (from the code and `DEPLOYMENT.md`)

| Component | Requirement | Source |
|---|---|---|
| GMP Backend | One container image (`backend/Dockerfile`: non-root, port 8000, health check `/gmp/health`), Python 3.14, with the ML library copied in | Dockerfile |
| Instances | At least 2 recommended (generation is CPU-bound). The in-memory rate limiter is per instance, so add a gateway limit. | load tests S1 |
| Database | Firestore in a **staging** Firebase project (not `dmsa-d5604`). Composite indexes from `FIRESTORE.md`; the GMP collections are server-only. | FIRESTORE.md |
| Identity | Firebase Authentication of the same staging project (patients, doctor) → `DMS_FIREBASE_PROJECT_ID` | identity.py |
| Service account | For Firestore → `DMS_FIREBASE_CREDENTIALS` (file from the secret store) | config |
| System Backend (staging) | https URL → `DMS_SYSTEM_BACKEND_URL`; the same service secret on both sides (`DMS_GMP_SERVICE_SECRET` = `GMP_SERVICE_SECRET`, ≥ 32 characters) | data_source.py, service_auth.py |
| Frontends | Dashboard origin (static hosting) and web-app origin (if used) → `DMS_CORS_ORIGINS`; `DMS_CORS_ORIGIN_REGEX=""` | main.py, preflight |
| Scheduler | `POST /gmp/internal/regenerations/run` every 5 minutes; `POST /gmp/internal/assessments/purge` every 15 minutes (service assertions) | DEPLOYMENT.md §5 |
| Monitoring | 5xx rate, 503 bursts, 429 rate, regeneration failures, purge failures; logs `gmp.requests`, `gmp.audit` | DEPLOYMENT.md §6 |
| Backups | Firestore PITR or scheduled exports, plus `python -m app.gmp.meal_plans.backup export` | DEPLOYMENT.md §7a |
| Start-up gate | `python -m app.gmp.meal_plans.preflight` must exit 0 (today on this PC it exits 1: 4 errors, as expected) | preflight |

## 2. Hosting options (technically appropriate; no choice made)

| Option | Fit | Operational complexity | Notes |
|---|---|---|---|
| **A. Managed container service in the same cloud as Firebase** (Firestore runs on Google Cloud, e.g. Cloud Run) | Runs the Dockerfile as-is; same project and region as Firestore; managed TLS / URL; scale-to-several instances | Low | Service-account handling can use the platform identity instead of a key file (would need a small config change; today the code expects a credentials file) |
| B. Another managed container platform | Runs the Dockerfile | Low–medium | Cross-cloud network to Firestore; key file from the platform's secret store |
| C. A virtual machine with Docker | Full control | Medium–high | Patching, TLS, restarts and monitoring are the team's job |
| D. University / department server | Possible if a policy allows patient-like data | Depends | Data-protection review (PRD-13) first |

**Technical recommendation (not a decision): A.** It needs the least operations and keeps the database, identity and service in one project and region.

## 3. Exact list for the project lead to provide

| # | Item | Answer |
|---|---|---|
| 1 | Hosting option (A–D) and region | ____ |
| 2 | Staging Firebase project (name / id), owner | ____ |
| 3 | Who holds the service-account credentials (secret store) | ____ |
| 4 | GMP Backend staging URL (and DNS name, if any) | ____ |
| 5 | System Backend staging URL | ____ |
| 6 | Dashboard / web-app staging origins (CORS) | ____ |
| 7 | Who generates and stores the shared service secret | ____ |
| 8 | Monitoring / alerting tool and recipient | ____ |
| 9 | Backup method (PITR / scheduled export) and retention | ____ |
| 10 | Responsible operator (on-call for staging) | ____ |
| 11 | Data rule: synthetic / consenting test patients only in staging | ☐ confirmed |

## 4. What happens after the answers (engineering, then verification)

1. Build the image (needs Docker on a build machine: not installed on this PC).
2. Set the variables through the secret store.
3. Run the preflight (exit 0).
4. Deploy the indexes.
5. Deploy the service.
6. Check `/gmp/health`.
7. Set up the scheduler.
8. Wire monitoring.
9. Enable backups and run one logical export / restore into an empty test store.
10. Staging E2E with synthetic patients (app + dashboard + both backends).

Checklist items that this would allow to be **earned** (not claimed beforehand):
- PRD-01;
- PRD-02;
- PRD-03;
- PRD-05 (monitoring part);
- PRD-07;
- PRD-08.
