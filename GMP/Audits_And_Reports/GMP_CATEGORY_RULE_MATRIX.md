# GMP Meal-Category Replacement Rules - Matrix for Doctor Review (candidate)

**Status: CANDIDATE - prepared by the GMP engineering team for review. Nothing in this document is clinically reviewed, approved or validated, and no doctor approval is recorded or implied.**

Rows: the slot being filled. Columns: an approved category of the requested meal. 'same' = a meal of the slot's own category: always governed by the template's approved categories (Doctor Approval Package, Section C), not by this matrix. Every other cell is UNDECIDED = no rule = the replacement is REFUSED (fail safe). The patient can never override a cell.

| Slot \ Meal | breakfast | morning_snack | lunch | afternoon_snack | dinner | evening_snack |
|---|---|---|---|---|---|---|
| **breakfast** | same | undecided | undecided | undecided | undecided | undecided |
| **morning_snack** | undecided | same | undecided | undecided (high priority) | undecided | undecided (high priority) |
| **lunch** | undecided | undecided | same | undecided | undecided | undecided |
| **afternoon_snack** | undecided | undecided (high priority) | undecided | same | undecided | undecided (high priority) |
| **dinner** | undecided | undecided | undecided | undecided | same | undecided |
| **evening_snack** | undecided | undecided (high priority) | undecided | undecided (high priority) | undecided | same |

## How to decide a cell

For each cell: **Permit** (with a reason), **Prohibit** (with a reason) or leave **Undecided** (refused). High priority = the three snack categories with each other (morning / afternoon / evening), the most likely interchanges. Nothing is proposed.

## Technical behaviour (implemented and tested)

- Same category: allowed when the template carries the slot's approved category.
- Permitted cell: allowed, recorded with the rule id; the independent validator re-checks the rule.
- Prohibited cell: refused with the reason 'not allowed at this meal time'.
- Undecided cell, no rule set, or an unapproved rule set: refused ('no approved rule').
- An unapproved matrix never produces a rule set; production rule sets registered today: 0.
