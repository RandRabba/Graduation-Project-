# GMP Allergen Data - Approval Package (candidate)

**Status: CANDIDATE - prepared by the GMP engineering team for review. Nothing in this document is clinically reviewed, approved or validated, and no doctor approval is recorded or implied.**

Evidence set: `gmp-allergen-evidence` v1.0.0 (sha256 `a13c1ce9c0e65b7d...`), 346 candidate statements for 39 foods. Groups: the 14 groups of Regulation (EU) No 1169/2011 Annex II (as already used by GMP and the System Backend).

## 1. Sources reviewed

| Source | Kind | Licence | Can support | Used | Limitations |
|---|---|---|---|---|---|
| Regulation (EU) No 1169/2011, Annex II (14 groups) (https://www.legislation.gov.uk/eur/2011/1169/annex/II) | regulatory_definition | public legal text | no per-food statement | no | Defines the allergen groups used by GMP; contains no data about individual foods. A labelling list, not a complete list of food allergies. |
| US FALCPA (2004) and FASTER Act (2021): 9 major allergens (https://www.fda.gov/food/food-allergies/faster-act-sesame-ninth-major-food-allergen) | regulatory_definition | public information | no per-food statement | no | US labelling definition (milk, eggs, fish, crustacean shellfish, tree nuts, wheat, peanuts, soybeans, sesame); no per-food data. Used only as a cross-check of groups. |
| USDA FoodData Central Foundation Foods 2026-10-29 (record identity: description, category) (https://fdc.nal.usda.gov/Foundation_Foods_Documentation) | documented_food_identity | CC0 1.0 | present, absent | yes | Publishes no allergen, ingredient-statement or cross-contact data. Only the documented identity of the analysed food is used; absence statements from it are candidates that need an approved method. |
| USDA FoodData Central Branded Foods (manufacturer data) (https://fdc.nal.usda.gov/GBFPD_Documentation) | manufacturer_declaration | CC0 1.0 | present, absent | no | Manufacturer-submitted ingredient lists for specific branded products; no structured allergen or precautionary fields; not linked to the generic Foundation records used by GMP. NOT USED (no product-level link exists). |
| Product label / manufacturer allergen declaration | product_label | per product | present, may_contain, absent | no | The only source that can state ingredients and precautionary (may contain) labelling for processed foods. NOT AVAILABLE for any catalogue food yet. |
| Open Food Facts (https://world.openfoodfacts.org) | crowdsourced | ODbL 1.0 / DbCL | present, may_contain | no (rejected) | Crowdsourced, no independent accuracy validation of allergen fields; never used as evidence of absence. NOT USED. |

**Finding:** no authoritative per-food allergen dataset exists for these generic foods. The catalogue source (USDA Foundation Foods) publishes no allergen, ingredient-statement or cross-contact data. Allergen statements can therefore come only from (a) the documented identity of a single-commodity record, or (b) the actual product label / manufacturer declaration for processed foods (not available).

## 2. Methods (each needs a decision)

| Method | Statements | Cross-contact | Status | Description |
|---|---|---|---|---|
| `identity-presence-v1` | present | not assessed | candidate | The USDA description documents the food itself or an ingredient that belongs to the Annex II group (e.g. 'Eggs', 'Cheese', 'Milk', 'Fish', 'Nuts, almonds', 'Peanut butter', '100% whole wheat', 'Oats'). Presence only: it can never make a food usable. |
| `single-commodity-absence-v1` | absent | answers | candidate | CANDIDATE: the USDA Foundation record documents one fresh, raw, unprocessed fruit or vegetable (no added ingredient in the description); every Annex II group that is not that commodity is absent as an ingredient, and cross-contact is treated as excluded for these fresh-produce records. Needs the doctor's approval of BOTH points. |
| `single-commodity-absence-no-cross-contact-v1` | absent | not assessed | candidate | CANDIDATE: the record documents one raw / dry unprocessed commodity that is not fresh produce (raw egg, raw fish, raw nuts, dry grains, dry pulses); groups that are not that commodity are absent as INGREDIENTS. Cross-contact is NOT assessed, so these groups stay unknown even after approval of this method. |

Presence statements (they can only exclude a food) are effective already as candidates. Absence statements become effective only after the method is approved; for `single-commodity-absence-no-cross-contact-v1` the groups stay UNKNOWN even then, because cross-contact is not assessed.

## 3. Status per food today (candidate, before any approval)

Legend: P present · M may contain · A absent (effective) · ? unknown · X conflict. Columns: gluten = cereals_containing_gluten, crust = crustaceans, egg = eggs, fish = fish, peanut = peanuts, soy = soybeans, milk = milk, nuts = tree_nuts, celery = celery, mustard = mustard, sesame = sesame, SO2 = sulphites, lupin = lupin, moll = molluscs.

| Food | Composition | gluten | crust | egg | fish | peanut | soy | milk | nuts | celery | mustard | sesame | SO2 | lupin | moll | Pending absence statements |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Bananas, ripe and slightly ripe, raw (`usda_fdc:1105314`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Apples, gala, with skin, raw (`usda_fdc:1750341`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Spinach, baby (`usda_fdc:1999632`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Carrots, baby, raw (`usda_fdc:2258587`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Peanut butter, creamy (`usda_fdc:2262072`) | processed_or_multi_ingredient | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Nuts, walnuts, English, halves, raw (`usda_fdc:2346394`) | single_commodity_other | ? | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | 13 |
| Oats, whole grain, rolled, old fashioned (`usda_fdc:2346396`) | single_commodity_other | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 13 |
| Potatoes, gold, without skin, raw (`usda_fdc:2346403`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Sweet potatoes, orange flesh, without skin, raw (`usda_fdc:2346404`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Cucumber, with peel, raw (`usda_fdc:2346406`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Strawberries, raw (`usda_fdc:2346409`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Rice, brown, long grain, unenriched, raw (`usda_fdc:2512380`) | single_commodity_other | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Rice, white, long grain, unenriched, raw (`usda_fdc:2512381`) | single_commodity_other | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Lentils, dry (`usda_fdc:2644283`) | single_commodity_other | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Chickpeas (garbanzo beans, bengal gram), canned, sodium added, drained and rinsed (`usda_fdc:2644288`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Fish, salmon, sockeye, wild caught, raw (`usda_fdc:2684440`) | single_commodity_other | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 13 |
| Squash, summer, green, zucchini, includes skin, raw (`usda_fdc:2685568`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Bread, 100% whole wheat, commercial (`usda_fdc:2758994`) | processed_or_multi_ingredient | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Pasta, dry, whole grain, spaghetti (`usda_fdc:2759000`) | processed_or_multi_ingredient | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Tomatoes, grape, raw (`usda_fdc:321360`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Beans, snap, green, canned, regular pack, drained solids (`usda_fdc:321611`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Nuts, almonds, dry roasted, with salt added (`usda_fdc:323294`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | 0 |
| Peaches, yellow, raw (`usda_fdc:325430`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Cheese, cheddar (`usda_fdc:328637`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | 0 |
| Cheese, cottage, lowfat, 2% milkfat (`usda_fdc:328841`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | 0 |
| Cheese, mozzarella, low moisture, part-skim (`usda_fdc:329370`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | 0 |
| Yogurt, Greek, plain, nonfat (`usda_fdc:330137`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | 0 |
| Chicken, broiler or fryers, breast, skinless, boneless, meat only, cooked, braised (`usda_fdc:331960`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Sauce, pasta, spaghetti/marinara, ready-to-serve (`usda_fdc:332282`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Fish, haddock, raw (`usda_fdc:333374`) | single_commodity_other | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 13 |
| Fish, tuna, light, canned in water, drained solids (`usda_fdc:334194`) | processed_or_multi_ingredient | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Lettuce, cos or romaine, raw (`usda_fdc:746769`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Melons, cantaloupe, raw (`usda_fdc:746770`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Milk, lowfat, fluid, 1% milkfat, with added vitamin A and vitamin D (`usda_fdc:746772`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | 0 |
| Pears, raw, bartlett (`usda_fdc:746773`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Turkey, ground, 93% lean, 7% fat, pan-broiled crumbles (`usda_fdc:746785`) | processed_or_multi_ingredient | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 0 |
| Broccoli, raw (`usda_fdc:747447`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |
| Eggs, Grade A, Large, egg whole (`usda_fdc:748967`) | single_commodity_other | ? | ? | P | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 13 |
| Onions, yellow, raw (`usda_fdc:790646`) | single_commodity_fresh | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | ? | 14 |

## 4. Coverage

- Foods with at least one PRESENT group: 15 of 39.
- Foods with all 14 groups resolved TODAY: 0 (so every food is still blocked for patients with any allergy, as before).
- PREVIEW - IF the USDA identity source (AL-0) and both absence methods (AL-1, AL-2) were approved: 16 foods would have all 14 groups resolved: Bananas, ripe and slightly ripe, raw, Apples, gala, with skin, raw, Spinach, baby, Carrots, baby, raw, Potatoes, gold, without skin, raw, Sweet potatoes, orange flesh, without skin, raw, Cucumber, with peel, raw, Strawberries, raw, Squash, summer, green, zucchini, includes skin, raw, Tomatoes, grape, raw, Peaches, yellow, raw, Lettuce, cos or romaine, raw, Melons, cantaloupe, raw, Pears, raw, bartlett, Broccoli, raw, Onions, yellow, raw. All other foods keep unknown groups (cross-contact not assessed, or no ingredient data).
- Conflicting statements: 0.

## 5. Ambiguous items and records requiring review

- **Pasta, dry, whole grain, spaghetti**: the grain is not stated; 'cereals containing gluten' is recorded as PRESENT only as a fail-safe assumption.
- **Oats**: Annex II names oats under cereals containing gluten; recorded as present.
- **Dry lentils / dry rice / rolled oats / raw nuts**: known cross-contact concerns (e.g. with cereals containing gluten) - absence only as an ingredient, cross-contact not assessed.
- **All processed and multi-ingredient foods** (canned beans, chickpeas, tuna; cheeses, yogurt, milk; cooked chicken, ground turkey; almonds roasted; bread; pasta; marinara sauce; peanut butter): no absence statement possible without the product label.

## 6. Decisions needed

| # | Decision | Responsible |
|---|---|---|
| AL-0 | Accept the documented identity of a USDA Foundation single-commodity record as a source for absence statements (it is already used for presence statements) | Doctor |
| AL-1 | Approve or reject method `single-commodity-absence-v1` (fresh raw fruit / vegetables: absence as ingredient AND cross-contact treated as excluded) | Doctor |
| AL-2 | Approve or reject method `single-commodity-absence-no-cross-contact-v1` (raw / dry commodities: absence as ingredient only; groups stay unknown until a cross-contact decision) | Doctor |
| AL-3 | Whether a cross-contact rule for raw eggs / raw fish / raw nuts / dry grains and pulses is wanted, and what it says (not proposed here) | Doctor |
| AL-4 | Source of label data for processed foods (product labels or a manufacturer dataset) | Project lead |
| AL-5 | Confirm the presence statements (section 3, P) | Doctor |

Approving a method does not by itself publish anything: the food reviews (14/14 groups) are then filled from the evidence by `proposed_allergen_values` and still go through the existing review lifecycle.
