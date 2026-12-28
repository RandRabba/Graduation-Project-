# GMP Meal Templates and Generation Policy - Doctor Review (candidate)

**Status: CANDIDATE - prepared by the GMP engineering team for review. Nothing in this document is clinically reviewed, approved or validated, and no doctor approval is recorded or implied.**

## 1. Templates

19 candidate templates; coverage by meal type: breakfast 5, lunch 7, dinner 7, snack 7; by category: afternoon_snack 5, breakfast 5, dinner 7, evening_snack 4, lunch 7, morning_snack 3. Approved: 0. Validation problems: 0.

**Personalised portions:** the amounts below are REFERENCE amounts. GMP scales every scalable ingredient per patient to that patient's APPROVED per-meal and daily targets within the approved portion rules (P01-P04). No template fixes a patient's quantity.

| Template | Name | Categories (status) | Reference kcal | Carbs g | Fibre g | Allergens present | Allergen groups unknown | Items to review |
|---|---|---|---|---|---|---|---|---|
| `MT-RCP-0101` | Boiled eggs with whole-wheat bread and grape tomatoes | breakfast (proposed) | 321.94 | 31.34 | 5.39 | cereals_containing_gluten, eggs | 12 | 4 |
| `MT-RCP-0102` | Rolled oats cooked in 1% milk with banana | breakfast (proposed) | 368.88 | 66.66 | not available | cereals_containing_gluten, milk | 12 | 4 |
| `MT-RCP-0103` | Plain nonfat Greek yogurt with yellow peach and roasted almonds | breakfast (proposed) | 240.6 | 22.71 | not available | milk, tree_nuts | 12 | 2 |
| `MT-RCP-0104` | Low-fat cottage cheese with whole-wheat bread and cucumber | breakfast (proposed), lunch (proposed) | 252.54 | 32.59 | not available | cereals_containing_gluten, milk | 12 | 7 |
| `MT-RCP-0201` | Cooked chicken breast with brown rice and broccoli | lunch (proposed), dinner (proposed) | 373.74 | 43.11 | not available | - | 14 | 6 |
| `MT-RCP-0202` | Tuna (canned in water) sandwich on whole-wheat bread with romaine and grape tomatoes | lunch (proposed) | 261.03 | 28.69 | not available | cereals_containing_gluten, fish | 12 | 5 |
| `MT-RCP-0203` | Lentils with white rice and onion | lunch (proposed), dinner (proposed) | 350.49 | 69.37 | not available | - | 14 | 7 |
| `MT-RCP-0204` | Ground turkey with whole-grain spaghetti and marinara sauce | lunch (proposed), dinner (proposed) | 473.51 | 54.45 | not available | cereals_containing_gluten | 13 | 6 |
| `MT-RCP-0301` | Haddock with gold potatoes and green beans | dinner (proposed), lunch (proposed) | 223.25 | 29.25 | not available | fish | 13 | 6 |
| `MT-RCP-0302` | Egg and baby spinach omelette with part-skim mozzarella | dinner (proposed), breakfast (proposed) | 221.55 | 2.89 | not available | eggs, milk | 12 | 5 |
| `MT-RCP-0303` | Chickpea salad with grape tomatoes, cucumber and whole-wheat bread | dinner (proposed), lunch (proposed) | 286.74 | 47.29 | not available | cereals_containing_gluten | 13 | 9 |
| `MT-RCP-0304` | Sockeye salmon with sweet potato and zucchini | dinner (proposed) | 268.26 | 29.26 | not available | fish | 13 | 8 |
| `MT-SNK-0101` | Gala apple with roasted almonds | morning_snack (proposed), afternoon_snack (proposed) | 144.3 | 23.77 | 4.26 | tree_nuts | 13 | 6 |
| `MT-SNK-0102` | Plain nonfat Greek yogurt with strawberries | morning_snack (proposed), afternoon_snack (proposed) | 99.33 | 10.74 | not available | milk | 13 | 6 |
| `MT-SNK-0103` | Baby carrots with cheddar cheese | afternoon_snack (proposed) | 107.61 | 9.49 | not available | milk | 13 | 4 |
| `MT-SNK-0104` | Bartlett pear with walnuts | afternoon_snack (proposed), evening_snack (proposed) | 152.23 | 23.44 | 5.11 | tree_nuts | 13 | 5 |
| `MT-SNK-0105` | Glass of 1% low-fat milk | evening_snack (proposed) | 105.78 | 12.74 | not available | milk | 13 | 2 |
| `MT-SNK-0106` | Low-fat cottage cheese with cantaloupe | evening_snack (proposed), morning_snack (proposed) | 127.08 | 13.06 | not available | milk | 13 | 3 |
| `MT-SNK-0107` | Whole-wheat bread with creamy peanut butter | evening_snack (proposed), afternoon_snack (proposed) | 167.41 | 16.08 | 2.66 | cereals_containing_gluten, peanuts | 12 | 7 |

Every template's full item list (draft amounts, values needing acceptance, categories) is in `data/candidate_templates/gmp_template_validation_v1.json`.

## 2. Generation policy (P01-P22)

No value below is decided. Clinical / product / text settings are EMPTY; only the two technical search settings carry an engineering proposal. The engine refuses to build a policy until every setting is decided and the proposal is approved, and even then it is not production-active until registered.

| Id | Setting | Kind | Value | Status |
|---|---|---|---|---|
| P01 | `portion.min_scale` | clinical | - | awaiting_decision |
| P02 | `portion.max_scale` | clinical | - | awaiting_decision |
| P03 | `portion.scale_step` | clinical | - | awaiting_decision |
| P04 | `portion.amount_step` | clinical | - | awaiting_decision |
| P05 | `portion.min_adjustment` | clinical | - | awaiting_decision |
| P06 | `portion.max_adjustment` | clinical | - | awaiting_decision |
| P07 | `variety.window_days` | product | - | awaiting_decision |
| P08 | `variety.max_uses_in_window` | product | - | awaiting_decision |
| P09 | `preservation.enabled` | product | - | awaiting_decision |
| P10 | `preservation.accept_estimated_portions` | clinical | - | awaiting_decision |
| P11 | `preservation.max_history_meals_per_type` | product | - | awaiting_decision |
| P12 | `eligible_diabetes_types` | clinical | - | awaiting_decision |
| P13 | `required_patient_fields` | clinical | - | awaiting_decision |
| P14 | `require_known_conditions` | clinical | - | awaiting_decision |
| P15 | `condition_rules` | clinical | - | awaiting_decision |
| P16 | `require_known_medications` | clinical | - | awaiting_decision |
| P17 | `medication_rule` | clinical | - | awaiting_decision |
| P18 | `require_known_restrictions` | clinical | - | awaiting_decision |
| P19 | `allow_ambiguous_basis` | clinical | - | awaiting_decision |
| P20 | `max_candidates_per_slot` | technical | 8 | proposed_technical |
| P21 | `max_search_steps` | technical | 200000 | proposed_technical |
| P22 | `disclaimers` | text | - | awaiting_decision |

Undecided: 22 of 22.

## 3. Not part of the policy (patient-specific, never invented)

Daily and per-meal energy, carbohydrate, protein, fat and fibre targets are entered and approved PER PATIENT (D2 / D4); no default or generic target exists in GMP. Fibre has no separate target unless one is approved (D6). Value selection follows D1 / D3 / D7 (measured > calculated > estimated; estimated values are never treated as approved).
