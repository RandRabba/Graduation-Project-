# GMP: Doctor Critical Glucose Hold page (`doctor_dashboard/`)

Scope decision D1 = (b): this is the **only** GMP doctor interface. The linked doctor can:

1. view the patient's active Critical Glucose Hold and the glucose episode;
2. review the hold history and the plan / meal-replacement history (read only);
3. confirm that the patient was evaluated;
4. clear the hold with a written decision reference (3–200 characters) and an explicit confirmation.

**It contains no approval of meal plans, meal replacements, nutrition targets, allergies or dietary restrictions.** A test enforces this.

## Files

| Path | Contents |
|---|---|
| `doctor_dashboard/gmp-hold.html`, `js/pages/gmp-hold.js` | The page (patient list → one patient). |
| `js/ui/gmp-hold-ui.js` | HTML views (pure functions; all backend text is escaped). |
| `js/data/gmp-clinician.js` | GMP Backend calls: `GET /gmp/clinician/patients/{uid}/hold`, `GET …/plans/history`, `POST /gmp/meal-plans/holds/clear`. |
| `js/data/gmp-hold-patient.js` | One read-only System Backend call, `GET /patients/{id}/patient-info`, for the patient's account id. |
| `tests/gmp-hold.test.js`, `tests/gmp-hold-contract.test.js`, `tests/fixtures/gmp_clinician_contract.json` | Unit and contract tests (synthetic data). |
| `patches/gmp_hold_dashboard_integration.patch` | Sidebar entry (`layout.js`), English / Arabic texts (`i18n/en.js`, `i18n/ar.js`), test registration (`package.json`). |

**Patch base:** the patch was made against the dashboard of the canonical DMS working tree, which already contains the unpublished Clinical Review work. It does **not** apply to `main` as it is; the hunks are small and can be applied by hand.

## Configuration

One setting is added to `js/config.js` (not included here, because that file holds the project's Firebase settings):

```js
  // GMP Backend (a separate backend). null = not configured: the hold page says so.
  gmpBaseUrl: null,
```

Set it to the GMP Backend address, and add the dashboard's origin to the GMP Backend's `DMS_CORS_ORIGINS`.

## Tests

In the full dashboard: 408 tests, 407 passed, 0 failed, 1 skipped. The hold page has not yet been run in a browser against a running GMP Backend.
