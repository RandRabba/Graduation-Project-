# GMP — Governance and Approval Framework (GOV-1, GOV-2)

Date: 2026-12-28.

**Status: PROPOSAL for the project lead (with the doctor for GOV-2).** Nobody is registered and nothing is approved.

## 1. Where approval authority lives today (verified in code)

| Decision type | Mechanism | Authority check | Today |
|---|---|---|---|
| Foods, templates (catalogue review lifecycle) | ML `catalogue_review` | reviewer must be in `CATALOGUE_REVIEWERS`; `test-` identities never decide production data | registry **empty**: every real review refused |
| Policy, category matrix (decision recording and approval) | ML `review_decisions` + `scripts/apply_review_decisions.py` | **since 2026-12-28 the same registry** (`CATALOGUE_REVIEWERS`): an unregistered name is refused for decisions and for approval. An approval also needs a written reference (≥ 3 characters). | **empty**: refused |
| Allergen methods | ML allergen evidence: method `approval` + `approved_by` | **since 2026-12-28 (second fix):** for production data an approval counts only when `approved_by` is in `CATALOGUE_REVIEWERS`. Before, a hand-edited file with any name made absence statements effective (fail-unsafe). Presence statements stay effective, because they only exclude. | empty: every absence stays ineffective |
| Patient nutrition targets | System Backend `POST /patients/{id}/nutrition-targets/{target}/approve` | Firebase-authenticated, linked doctor listed in `GMP_NUTRITION_TARGET_APPROVER_UIDS`. Self-approval only if `GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL`. | list **empty**, self-approval **off**: nobody can approve |
| Hold clearance (per patient, after critical readings) | GMP Backend `POST /gmp/meal-plans/holds/clear` | Firebase-authenticated linked doctor; written reference 3–200 characters; patients always refused | works (tested) |

**Fix made in this campaign (approval integrity).** Before 2026-12-28, the policy / matrix recorder accepted any non-`test-` name for production decisions and approval (e.g. a made-up "gmp-doctor-x"). It now requires the registered reviewer, like the food reviews. Tests:
- `test_without_a_registered_reviewer_no_production_decision_or_approval_is_accepted`;
- `test_an_approval_needs_a_written_reference`.

Run in ML `tests/test_allergen_labels_and_decisions.py`: 12 / 12 passed.

**Further integrity rules added 2026-12-28 (decision recording):**
- every production decision must cite its evidence (signed form + item), which is stored in the audit entry;
- decision dates must be real past ISO dates;
- an item decided twice in one batch is refused;
- the audit file records the SHA-256 of the source document, the decision file and the written result.

Tests: ML `tests/test_allergen_labels_and_decisions.py` (18 / 18).

**Known limitation:** the ML recorder is an offline tool run by the engineering team. It checks that the named reviewer is *registered*; it does not *authenticate* the person. Authentication is the reviewer's signed (or electronically confirmed) decision form, kept as the evidence reference. Target approval and hold clearance *are* authenticated (Firebase sign-in).

## 2. GOV-1 — Registering the clinical approver (decision for the project lead)

| Item | Proposal (to confirm or change) |
|---|---|
| Role | The GMP supervising doctor (licensed clinician responsible for the patients) |
| Identity recorded | A stable identifier (lowercase id, e.g. initials + number) plus "name, role, organisation" as text in `CATALOGUE_REVIEWERS`. No national ID, no contact details in the repository. |
| Authentication | ML decisions: signed / electronically confirmed form (`GMP_DOCTOR_QUICK_DECISION_FORM.md`). Targets and holds: the doctor's Firebase account (uid in `GMP_NUTRITION_TARGET_APPROVER_UIDS`). |
| Authorisation scope | All of groups D1–D7, foods, allergen methods, templates, policy, category matrix, glucose rules, patient targets |
| One or several approvers | One (single-doctor system) unless the project lead names more; each is listed separately |
| Revocation | Remove the entry (a new version of the registry). Decisions already recorded stay valid and keep their author; new decisions are refused. |
| Audit | The registry change itself is a reviewed code / configuration change with date and reason |

**Project lead's answer:**
- ☐ Register: identifier ____________, text ____________________
- ☐ Several approvers: ____________
- ☐ Not yet

## 3. GOV-2 — Approval recording process (decision for the project lead + doctor)

The lifecycle, and how the existing tooling enforces each step:

| # | Step | How it is enforced | Verified |
|---|---|---|---|
| 1 | Decision submitted | The doctor returns the decision form (evidence) | process |
| 2 | Reviewer authenticated | Signature / electronic confirmation (ML); Firebase sign-in (targets, holds) | process / code |
| 3 | Authority checked | `CATALOGUE_REVIEWERS` (ML), `GMP_NUTRITION_TARGET_APPROVER_UIDS` (System Backend) | tests |
| 4 | Decision validated | Known item ids only; a decision carries a value; matrix cells only permitted / prohibited / undecided; same-category cells refused | tests |
| 5 | Evidence recorded | `note` / `reason` per decision; approval `reference` (required) | tests |
| 6 | Version created | Minor version bump per batch (1.0.0 → 1.1.0) | tests |
| 7 | Audit event | `AuditEntry` per changed item: document, from / to version, item, old, new, who, when, note; the CLI writes `<file>.audit.json` | tests |
| 8 | Previous version kept | The CLI writes only NEW files (`open(..., "x")`); the source document is byte-identical afterwards | tests |
| 9 | Status updated | `decided` per item; `approved` only by the separate `approve_document` step, and only when nothing is undecided | tests |
| 10 | Downstream activation evaluated | An approved policy is still not production until it is registered in the ML production registry and pinned by path + SHA-256 in the GMP Backend; the preflight shows it | tests + preflight |

**GOV-2 also contains the self-approval question:** may the single doctor approve the targets they entered (`GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL`)?
- **Yes:** no second person is needed.
- **No (current):** a second approver must be named.

**Answers:**
- ☐ Process as above
- ☐ Change: ____________
- Self-approval: ☐ Allow ☐ Second approver: ____________

Approval is never inferred from a saved draft, a recommendation, a test, an empty field, a default option or a project-lead preference. In code, every one of those leaves the item undecided.

## 4. Dry run with synthetic data only (executed 2026-12-28)

| Check | Result |
|---|---|
| Unregistered reviewer for a production policy decision, a matrix decision, an approval | refused ("not registered") |
| Test identity for production | refused |
| Decision without a value / unknown item | refused |
| Synthetic registered reviewer (test registry only, never the real one) | next version 1.1.0 plus audit entry; status stays `candidate`; source file unchanged; a second `--write` to the same file refused |
| Approval with an empty or 1-character reference | refused |

The real `CATALOGUE_REVIEWERS` stayed empty (asserted by the test). No real registry was changed.

## 5. Other governance items (same group in the scoring model, "Governance G1–G6")

| Item | Owner | Question | Answer |
|---|---|---|---|
| GOV-03 (audit requirements; no G-number in the original audit) | Project lead | Are the existing records (who / when per decision, approver per target) sufficient? Log retention period and readers | ____ |
| G5 / GOV-5 | Project lead (+ doctor) | May breakfast / lunch / dinner be optional in a target set? | ☐ Keep required ☐ Allow optional |
| AL-4 | Project lead | Source of product-label data for the 15 processed foods | ☐ Manual capture ☐ Licensed dataset ☐ Not yet |
| G6 | — | Bahrain food tables excluded until written permission | already decided |
