# GMP Backend — Operational Runbook

GMP never guesses: when something is missing it refuses, and the patient keeps the current plan. Most incidents are
therefore "refusals" or "retry later", never wrong plans.

| Symptom | Likely cause | Check | Action |
|---|---|---|---|
| Every plan request refused `policy_not_approved` / `catalogue_not_approved` / `templates_not_approved` | production inputs not pinned / not registered (expected before activation) | `GET /gmp/health` → `inputs` | none until the clinical approvals exist; never pin unapproved files |
| Plan requests answer 503 `retry_later` | Firestore or the System Backend unreachable | `gmp.requests` log 503s; System Backend health | nothing was changed; the app retries with the same request id |
| 503 "Service authentication is not configured" | `DMS_GMP_SERVICE_SECRET` missing | config | set the secret on both backends (same value) |
| 401 on `/gmp/internal/...` | wrong / replayed / expired service assertion | System Backend clock, secret | assertions live <= 120 s and are single use |
| 429 for one patient | rate limit | `gmp.requests` 429 lines | normal protection; adjust `DMS_GMP_RATE_LIMITS` only with project-lead approval |
| Patient sees "Changes to your plan are paused" | generation hold after a critical episode | doctor: `GET /gmp/clinician/patients/{uid}/hold` | the linked doctor evaluates and clears with `POST /gmp/meal-plans/holds/clear` (documented reference) |
| Critical regeneration not happening | the attempt is pending / claimed / technically failing | `/gmp/meal-plans/status`; scheduler runs `/gmp/internal/regenerations/run` | after 5 technical failures the episode is treated as completed (fail safe → hold if still critical) |
| Replacement confirm refused `assessment_expired` / `assessment_invalid` | > 5 minutes, or data / plan / rules changed, or a hold | — | expected; the patient checks the meal again |
| Assessment collection growing | purge job not scheduled | count `gmp_mealplan_replacement_assessments` | schedule `/gmp/internal/assessments/purge` |
| Stored plan unreadable (503 on read) | missing / altered day document | `PlanUnreadable` in logs | never patched: restore from backup or let the patient request a new plan |
| Service refuses to start / misbehaves after a config change | invalid or incomplete environment | `python -m app.gmp.meal_plans.preflight` | fix every reported error; values are never printed |
| Restore answers `restored: false` with conflicts | the target already holds a different history | `backup check <file>` | nothing was written; restore into an empty store, never merge histories |
| Restore interrupted | crash / timeout during `restore` | `backup check <file>` | run the same `restore` again: existing identical documents are skipped |

**Never:** edit plan / state documents by hand, pin an unapproved catalogue / registry / policy, disable validation,
or copy patient data into logs or tickets.
