# GMP — Scope Reconciliation Audit

Date: 2026-12-28. **Investigation only:** no source, configuration, release setting or repository was changed. The 60.9% method is not changed and no new percentage is calculated.

**Decision update (2026-12-28):** you decided **D2 = option (a)**. The doctor is involved **only** in the persistent critical-glucose safety hold. This is not an approval workflow for meal plans or replacements. See §7 and §12. This update records a decision only: no code, configuration or repository was changed.

**Decision update (2026-12-28):** you decided **D1 = option (b)**. Only the Critical Glucose Hold view / clear is in GMP's required integration with the DMS doctor dashboard; every approval screen is excluded. See §5 and §12. D1 and D2 are decided; **D3–D12 remain open**. No code, configuration or repository was changed.

**Sources inspected:**

| Source | What it is |
|---|---|
| **S-chat** | All 171 of your GMP messages, 2026-11-19 … 2026-12-28. The key ones are cited by date: **#97 (18 Dec) "Correct the Feature Understanding"**, **#99 (18 Dec) "Final Product Decisions"**, #50 / #51 (5 Dec, adaptive meal planning), #4 (20 Nov, retention), #141 (26 Dec, dashboard Phase 2), #151–#153 (27 Dec, portions / allergy / replacement), #167–#169 (28 Dec, current scope statements). |
| Formal documents | `Final_Requirements*.docx`, `FYP_Proposal_Template_2024*.docx` (Downloads), the Gantt chart (System Backend root) |
| Code | Both repositories, the shared candidate, the dashboard |
| Reports | All 60+ reports in `GMP_audits` |

**Most important evidence gap:** the formal requirements documents contain **no GMP requirement**. The proposal only names "weak personalized nutrition support" as a gap in competitor apps. **GMP's scope exists only in your messages.** That is why those messages are the authority here, and the latest message wins when two conflict.

## 1. Executive verdict

**The 38 requirements cover the core, but they are not the complete original scope.**

1. **Seven requirements from your 18 December definition (#97 / #99) are missing or only implied:**
   - meal preservation of the patient's own meals;
   - ingredient-level substitution;
   - food preferences;
   - meal-slot configuration;
   - patient-visible nutrition and suitability on replacement;
   - automatic delivery only after validation;
   - real database references only.

   Some of these are implemented but were never listed, so they were not measured.
2. **Four older requirements were never explicitly cancelled** and need your decision:
   - plan retention and deletion with notification and PDF (20 Nov);
   - adaptive reassessment from glucose patterns;
   - outcome evaluation (HbA1c / adherence) (5 Dec);
   - the "system recommends a duration" idea.
3. **Several of the 38 need correction:**
   - R18 (Bahrain database) is a "must use BOTH" requirement in #97 / #99, so its priority should be higher;
   - R08 duplicates part of R11;
   - R10 hides four different behaviours;
   - R23 is a System Backend dependency, not a GMP feature.
4. **The doctor dashboard is not a GMP component.** It belongs to the DMS / System Backend monorepo. GMP generation does not call it, but it **depends on data that today only a doctor can produce through it** (entered targets, reviewed allergies), via the System Backend.
   - **D1 = (b), decided:** GMP's required integration with the dashboard is limited to the Critical Glucose Hold view / clear. The dashboard remains a DMS application.
5. **Two conflicts with "no doctor" remain open**, and only you can resolve them: the System Backend review defaults (D3) and doctor-entered targets (D4). Also open: the Bahrain licence (D5).
   - **Resolved by D2 = (a):** clearing the critical-glucose pause. The doctor's evaluation is kept as the one medical safety exception. It is not an approval of plans or replacements, so it is compatible with "no doctor approvals".

## 2. Review of R01–R38

Legend:
- **Orig** = original requirement (with source); **Eng** = engineering addition needed to deliver an original one;
- **Own** = owner: GMP-B (GMP Backend), GMP-ML, App, SB (System Backend), Ops.

| ID | Genuinely GMP? | Orig / Eng | Description accurate? Missing sub-requirements | Duplicate? | Owner | Priority justified? |
|---|---|---|---|---|---|---|
| R01 | Yes | Orig (#97, #99, #167) | Add **full coverage**: a 30 / 90-day plan covers every day, not a sample week (#97) | — | GMP-ML / GMP-B | C: yes |
| R02 | Yes | Orig (#168: keep 7 / 14 / 30 / 90, no 10) | Accurate | — | GMP-B | L → **M** (an explicit decision) |
| R03 | Yes | Orig (#99 §3 validation list) | Add: **a failed validation never produces a patient-visible plan** (#99 §3); food-data completeness; contract validation | — | GMP-ML | C: yes |
| R04 | Yes | Orig (#97 §3.4, #151 §1) | Add: portions **automatic, without doctor approval per portion** (#151); follow the database's preparation basis | — | GMP-ML | H: yes |
| R05 | Yes | Orig (implied by "complete plan"; repetition); variety values are product settings | Accurate | — | GMP-ML | M: yes |
| R06 | Yes | Orig (#167 / #169: no approval) | Accurate | — | GMP-B / GMP-ML | C: yes |
| R07 | Yes (GMP side of the API) | Orig (#97 §7, #99 §2) | Add: **existing meal-analysis information** as an input (#97 §7, #99 §1) | — | GMP-B (+ SB side) | C: yes |
| R08 | Partly | Orig (#97 §2B, #151 §1) | **Duplicates R11** for targets. Its own content: personal data also drive **portion sizes** (#151 §1) | partial duplicate of R11 / R04 | GMP-ML | Merge into R11 + R04 |
| R09 | Yes | Orig (#97 §2C "all medications"; #97 §3 "no medication-related decisions without rules") | The rule itself is undefined (decision D6) | — | GMP-ML | M: yes |
| R10 | Yes | Orig (#97 §2A, #99 §1, glucose rule in the Doctor Approval Package, 27 Dec) | **Split into 4:**<br>• R10a critical → exactly one regeneration;<br>• R10b still critical → generation suspended until a doctor evaluates and authorises (**D2 = (a), decided**: a safety stop, not an approval workflow);<br>• R10c abnormal-but-controlled → "adjust future meals based on readings" (rule undefined);<br>• R10d patterns considered (undefined).<br>Glucose *classification* belongs to the SB. | — | GMP-B / GMP-ML (classification: SB) | H: yes (R10a critical) |
| R11 | Yes | Orig (#97 §3, #99 §5) | Add: **activity level** (not collected); **slot distribution** (#97 §3.5); protein / fat / fibre targets ("determine appropriate nutritional requirements"); tolerances | Absorbs R08 | GMP-ML | C: yes |
| R12 | Yes | Orig (#97 §5, #99 §5) | Add: meal totals reconcile with day totals (#97 §5) | — | GMP-ML | C: yes |
| R13 | Yes | Orig (#99 §5) | Accurate | — | GMP-ML | C: yes |
| R14 | Yes | Orig (#97 §4, #99 §5 "preserve provenance and database versions") | Add **database versions** | — | GMP-ML | M → **H** |
| R15 | Yes | Orig (#97 §4) | Add: categories needed for breakfast / lunch / dinner / snacks; serving units | — | GMP-ML (data) | C: yes |
| R16 | Yes | Orig (#97 §5 meal composition; #151) | Add: enough meals per slot for 90-day variety **and** for allergic / restricted patients | — | GMP-ML (data) | C: yes |
| R17 | Yes | Orig (#97 §4 "Arabic and English names and aliases, where available") | Add **aliases**; "where available" means a source may lack them (decision on who provides them) | — | GMP-ML (data) | H: yes |
| R18 | Yes | Orig (#97 §4 / #99 §1 "must use BOTH") | Accurate; **blocked by licence** (external) | — | GMP-ML (data) | M → **H** (explicit "must"), with an external block |
| R19 | Yes | Orig (#151 §2, #152 §1) | Add: **all ingredients checked, including secondary ones** (#152) | — | GMP-ML | C: yes |
| R20 | Yes | Orig (#151, #152, #168) | Accurate | — | GMP-ML | C: yes |
| R21 | Yes | Orig (implied: GMP must serve allergic patients; #151 "automatically search for a suitable replacement") | Accurate | — | GMP-ML (data) | C: yes |
| R22 | Yes | Orig (#97 §2C, #151) | Accurate | — | GMP-ML (data) | H: yes |
| R23 | **No: an SB dependency** | Eng (arises from #167 "no doctor") | Reclassify: a precondition owned by the SB (configuration `GMP_ACCEPT_UNREVIEWED_PATIENT_*`) | — | **SB** | C as a dependency, not as a GMP feature |
| R24 | Yes | Orig (#99 §2 GMP owns auth) | Accurate | — | GMP-B | C: yes |
| R25 | Yes | Orig (#152, #153) | Add: patient sees calculated nutrition + suitability + explanation; verified alternatives offered (#153). Implemented, but not listed. | — | GMP-B / GMP-ML / App | C: yes |
| R26 | Yes | Eng (needed for R25 safety) | Accurate | — | GMP-B | H: yes |
| R27 | Yes | Orig (#50 "preserving plan history"; #99) | Accurate | — | GMP-B | H: yes |
| R28 | Yes | Orig (#99 §2 "API responses") | Accurate | — | GMP-B | C: yes |
| R29 | Yes (GMP screens) | Orig (#99 §2 "Flutter: request and view meal plans") | Add sub-requirements (section 4) | — | App | C: yes |
| R30 | Supporting | Eng | Accurate | — | App | L: yes |
| R31 | Supporting | Eng (needed for "storage and lifecycle", #99 §2) | Accurate | — | GMP-B / Ops | C: yes |
| R32 | Supporting | Eng | Accurate | — | Ops | M: yes |
| R33 | Supporting | Eng (needed for "real patients") | Accurate | — | Ops | H: yes |
| R34 | Supporting | Eng | Accurate | — | Ops | M: yes |
| R35 | Supporting | Eng | Accurate | — | Ops | L: yes |
| R36 | Supporting | Eng | Accurate | — | GMP-B | M → **L** (not an original requirement) |
| R37 | Supporting | Eng | Accurate | — | all | H: yes |
| R38 | Supporting | Eng | Accurate | — | all | H: yes |

## 3. Requirements missing from R01–R38

| New ID | Requirement | Source | Owner | Why it was missing | Priority | Decision? |
|---|---|---|---|---|---|---|
| R39 | **Meal preservation:** keep the patient's suitable confirmed meals; otherwise the smallest change (portion, then one ingredient); a new meal last. **Never replace the whole meal by default.** | #97 §6, #99 §4 | GMP-ML (+ SB meal data) | Implemented (`builder.py`: preserved < modified < new; tests) but never listed | H | no |
| R40 | **Ingredient-level substitution** of an unsafe or unsuitable ingredient, with re-validation | #151 §2, #99 §4 | GMP-ML (+ data: substitution rules) | Engine supports `SubstitutionRule`; a release contains **none** | H | data / rules |
| R41 | **Food preferences** (and dislikes) considered in meal selection | #99 §1, #50 §2 | GMP-ML + SB (data) + App | Not in the patient-data contract; not implemented | M | **yes: still in scope?** |
| R42 | **Meal-slot configuration** per patient (breakfast / lunch / dinner + 0–4 snacks; not identical for every patient) | #97 §12, #99 §1 | GMP-ML | Implemented (`SlotConfiguration` from the target set) but not listed. Optional main meals undecided (GOV-5). | M | yes (optional mains) |
| R43 | **Automatic delivery only after validation:** stored and visible only when every check passes; otherwise a refusal with reasons | #99 §3 | GMP-B | Implemented (refusal vs stored); was only implicit in R03 | C | no |
| R44 | **Real namespaced food references** (`bahrain_fct:…`, `usda_fdc:…`); never synthetic ids in production | #99 §5 | GMP-ML | Implemented (validator / data use); not listed | M | no |
| R45 | **Patient information entry** used by GMP (allergies, restrictions, sex, height / weight) available to the patient | Phase 10B (#113), #97 §2 | App + SB | Implemented in the canonical app + SB (uncommitted); not listed | H | no |

## 4. Patient application scope

| Function | Owner | Status | Evidence |
|---|---|---|---|
| Registration, sign-in | **DMS app / Firebase (outside GMP)** | exists | Firebase Auth in the canonical app |
| Patient information (allergies, restrictions, sex, measurements) | App + SB (R45) | implemented in the canonical app | `gmp_patient_info_screen.dart` |
| Request a plan, choose 7 / 14 / 30 / 90 | GMP (App) | implemented | `gmp_meal_plan_screen.dart` (duration keys) |
| Pre-request assessment (missing information explained) | GMP | implemented | `/gmp/meal-plans/assessment` + screen |
| View the plan (days, meals, foods, amounts, totals) | GMP | implemented | plan screen; emulator run (demo) |
| Nutrition information per meal | GMP | implemented | replacement assessment view |
| Replace a meal; see suitability; alternatives; confirm | GMP | implemented | `gmp_meal_replacement_screen.dart`; emulator (demo) |
| Updated plan, history | GMP | implemented | history API + screen |
| Errors / refusals / pause / unavailable | GMP | implemented; 429 patch unapplied | refusal / hold cards |
| Arabic + English interface | App | implemented (l10n EN / AR) | `l10n.dart` |
| **Arabic meal and food names** | GMP data (R17) | **missing** | 0 / 39, 0 / 19 |
| PDF copy / deletion notice | unresolved (D-RET) | not implemented | §8 |

**Which app:** the canonical app (shared candidate / SB monorepo working tree). The older app has no GMP (PL-05).

## 5. Doctor dashboard scope

- **Why it was built** (#141, 26 Dec): to let a doctor carry out the **approvals the SB already required**: nutrition-target approval, allergy / restriction review, the generation-hold list; plus (patch) the hold view, clearing and plan history.
- **Where it is:** `doctor_dashboard/` in the **DMS / System Backend monorepo**. It is a DMS application, not part of the GMP Backend or GMP ML.
- **Does GMP depend on it?**

  | Dependency | Reality |
  |---|---|
  | In code | **No.** The generator and the GMP Backend never call the dashboard. |
  | In data, targets | **Yes, indirectly.** Today a target set can only be created by a doctor (SB `new_target_record(doctor_uid)`). |
  | In data, allergies / restrictions | **Yes, indirectly.** Without a doctor review, patient entries reach GMP as "unknown" (SB defaults). |
  | Hold clearing | Only a linked doctor can clear a pause, via the API (the dashboard is one client). **Kept by D2 = (a).** |

- **Classification of its functions:**

  | Dashboard function | Category |
  |---|---|
  | Target approval, allergy / restriction review, approval history | **4: outside GMP**, and **not needed** under "no doctor" |
  | Doctor-entered targets | **4 (SB / DMS)**. Needed only if targets are not calculated by GMP (D4). |
  | Hold view / clear | **Required by D2 = (a); client decided by D1 = (b):** the DMS doctor dashboard, hold view / clear only (see below). |
  | Plan / replacement history for the doctor | **3: optional** |

- **Would removing the dependency affect generation?** Yes, unless D3 (the SB acceptance defaults) and D4 (targets calculated by GMP) are decided first. The dashboard itself can be left as it is; GMP would no longer need its outputs.

### D1 decision: option (b) SELECTED (2026-12-28)

**Included in GMP's required integration scope:** only the Critical Glucose Hold interface. The linked doctor can:
1. view the patient's active Critical Glucose Hold;
2. review the relevant hold information and history;
3. evaluate the patient;
4. clear the hold with the required authorisation and a written decision reference.

**Explicitly excluded:**
- nutrition-target approval screens;
- allergy or dietary-restriction approval screens;
- meal-plan approval workflows;
- meal-replacement approval workflows;
- any other doctor approval process.

**Architecture:**
- The doctor dashboard remains part of the DMS / System Backend application.
- The GMP Backend and the System Backend remain separate systems. They are not merged, and neither accesses the other's database directly.
- Only the hold view / clear capability is required for their integration.

**What this decision does not change:** D2 = (a) stays as recorded in §7, and D3–D12 remain open. Implementation is not authorised by this decision.

## 6. Nutritional engine scope

| Requirement (source) | Documented? | Status |
|---|---|---|
| Daily energy by a **validated methodology** (#97 §3.1) | **Method not specified** anywhere | Calculator ready (2 published equations to choose from) |
| Consider sex, age, height, weight, BMI, medical context (#97 §3.2) | yes | Inputs available except **activity level** (not collected) |
| "BMI alone is not sufficient" (#97 §3) | yes | Respected (BMI only as an optional adjustment band) |
| Appropriate nutritional requirements (#97 §3.3) | **which nutrients not specified** | Energy + carbohydrate implemented; protein / fat / fibre not targeted (fibre: "no separate target", D6) |
| Portions (#97 §3.4, #151) | yes | Implemented; limit values open |
| Distribution across slots (#97 §3.5) | **percentages not specified** | Calculator ready |
| Tolerances | not specified | Calculator ready |
| Medications (#97 §3: "no decisions without rules") | rule not specified | Gate only |
| Glucose effects | §7 | — |

**Decisions needed:** D4 (protocol: equation, activity, BMI, carbohydrate, split, tolerance, ages, protein / fat).

## 7. Glucose and medication scope

| Question | Evidence | Status |
|---|---|---|
| Are readings inputs? | **Yes** (#97 §2A, #99 §1) | The bundle carries readings; classification arrives "unclassified" (SB) |
| Should patterns influence meals? | **Yes**, "glucose patterns and context, when available" (#97); "monitor and reassess when patterns change" (#50) | **No rule exists** → D7 |
| Abnormal but controlled → change meals? | **Yes**: "GMP continues generating meals and adjusts future meals based on available readings" (glucose rule, Doctor Approval Package, 27 Dec) | **Not implemented; no rule** → D7 |
| Critical → regeneration? | **Yes**: exactly one regeneration attempt | Implemented (R10a) |
| Still critical after it? | "generation is suspended and the patient is referred to the doctor for evaluation; generation may resume after the required doctor evaluation and authorization" | Implemented (pause + doctor clears) |
| Conflict with "no doctor" (#167 / #169)? | **Resolved (D2 = (a), 2026-12-28).** "No doctor" means no doctor approval of meal plans or replacements. The safety hold is the one exception. | No conflict |
| Medications | Inputs (#97); no medication decisions without rules (#97 §3) | Gate only → D6 |

**D2 interpretations:** **option (a) SELECTED** by you on 2026-12-28.

| Option | Rule | Consequence |
|---|---|---|
| **(a) Keep the doctor as the one safety exception (SELECTED)** | A medical safety stop, not an approval of the plan | Needs a doctor and a client: the dashboard patch or an API |
| (b) Pause, then resume automatically | When later readings are no longer critical, or after a fixed time | Needs a threshold / time you define |
| (c) Pause, then the patient may resume | After being told to contact a doctor | Puts the decision on the patient |
| (d) No pause | Keep the last valid plan and show a warning | Weakest safety |

**Confirmed D2 behaviour (your decision, 2026-12-28):**
1. GMP detects critical glucose readings.
2. GMP performs exactly one permitted regeneration.
3. If readings remain critical, GMP suspends further plan generation.
4. The patient is referred for doctor evaluation.
5. Generation resumes only after the required doctor evaluation and authorisation.
6. The previous plan remains preserved in plan history and audit.
7. This is a medical safety stop, **not** an approval workflow for meal plans or replacements.

**Your clarification (the limits of the doctor's role):**
- GMP does **not** require doctor approval for generated meal plans.
- GMP does **not** require doctor approval for patient-selected meal replacements.
- These remain automatic: meal assessment, nutrition calculations, suitability checks, validation and replacement confirmation.
- The doctor is involved **only** when readings remain critical after the one permitted regeneration.

**What this decision does not define:** no clinical threshold, waiting period or other approval requirement is added. Which readings count as "critical" is still the System Backend's glucose classification.

**Implementation:** not authorised by this decision. The existing code already pauses generation and lets a linked doctor clear the pause (reality audit). Its conformance to steps 1–7 is not re-verified here.

**Meal replacements during the hold (stated with your D1 decision, 2026-12-28):** meal replacements are blocked **only while a Critical Glucose Hold is active**.
- This rule was not written in this report before; it is recorded here as you stated it.
- `GMP_D2_IMPLEMENTATION_AUDIT.md` found that the current code also blocks replacements while a critical episode is open, before any hold (`replacements.py`, `generation_on_hold` for an open episode). That code differs from this rule. It is noted, not changed.

## 8. Food and meal database scope

| Need (source) | Current | Gap |
|---|---|---|
| Bahrain FCT **and** USDA (#97 §4, #99) | USDA only (39 foods); Bahrain excluded until written permission | **Licence (external)** → D5 |
| Arabic / English names and aliases (#97 §4) | 0 Arabic names; 0 aliases | Data |
| Breakfast / lunch / dinner / snacks (#97 §1) | 5 / 7 / 7 / 7 meal options (19 meals) | More meals |
| Local / regional dishes | none (the "Arab & Middle Eastern Food Catalogue" phase, #114, was designed around the Bahrain database) | Depends on D5 |
| Allergen evidence | 15 presence statements; absence evidence only for single foods; 15 processed foods without labels | Labels / evidence |
| Restriction attributes | none | Data |
| Portions / serving units | USDA household measures; 29 draft amounts | Confirm |
| 90-day variety | Feasible without allergies (synthetic settings); untested with real variety values | Values + more meals |
| Alternatives for replacement | Same-category only; cross-category matrix undecided | Optional (category matrix) |

**Do the 39 foods and 19 meals satisfy the original requirement? No.** They miss the second database, Arabic names, enough meals for allergic and restricted patients, and local dishes.

## 9. Backend and System Backend responsibilities

| Responsibility | Owner | Notes |
|---|---|---|
| Patient profile, measurements, readings, medications, allergies, conditions, restrictions, meal analyses: storage and the patient-data API | **SB** | GMP data API exists in the SB working tree (uncommitted) |
| Glucose classification | **SB** | Sends "unclassified" today |
| Review defaults for patient entries | **SB** | **Not a GMP requirement** (R23 → dependency) |
| Target entry / approval workflow | **SB / DMS** | Needed only if not calculated by GMP |
| Authentication (Firebase ID token), patient isolation, service assertions | **GMP-B** (both sides verify) | Verified (real harness) |
| Requests, snapshots, generation call, validation, storage, history, replacement, rate limiting, API responses | **GMP-B** | Verified |
| Nutrition, selection, portions, composition, preservation, validation | **GMP-ML** | Verified (synthetic + real candidate data) |
| Data synchronization | **None needed beyond the pull model:** GMP fetches a fresh bundle per request and per replacement | Documented |

## 10. Deployment and operational scope

| Capability | Category | Reason |
|---|---|---|
| Real persistent database (Firestore), hosting, API URL, secrets | **2: required** | Without them no real patient can use GMP |
| Authentication on real Firebase | **2: required** | — |
| Backups / recovery, logging | **2: required** | Basic operation |
| Monitoring / alerting | 2 (basic) / 3 (advanced) | — |
| Rate limiting | 2 (low) | Already done |
| Staging + an end-to-end run on it | **2: required** | The only proof of real integration |
| Multi-instance scaling, gateway limits | 3: optional | Later |

## 11. Unified proposed baseline (not yet frozen; no percentage computed)

| Category | Requirements |
|---|---|
| **1 — Core GMP** | R01 (+ full coverage), R03 (+ no visible invalid plan), R04, R05, R06, R10a, R10b (persistent critical → doctor safety hold, D2 = (a); + the doctor's hold view / clear in the DMS dashboard, D1 = (b)), R11 (+ R08 merged, activity, slots, tolerances), R12, R13, R15, R16, R17, R18, R19, R20, R21, R22, R25 (+ visible suitability), R27, R29, R39, R40, R42, R43, R45 |
| **2 — Supporting technical** | R02, R07 (+ meal analyses), R14 (+ versions), R24, R26, R28, R31, R32, R33, R34, R35, R36, R37, R38, R44, R30 |
| **3 — Optional enhancements** | Doctor-facing plan / replacement history; cross-category replacement matrix; multi-instance scaling |
| **4 — Outside GMP** | Registration / sign-in; SB data storage and APIs; glucose classification; SB review defaults (R23, a dependency); doctor target entry / approval; dashboard approval screens (targets, allergies / restrictions, plans, replacements); the rest of the doctor dashboard except the hold view / clear (D1 = (b)); DMS glucose forecasting / Phase 5.5; the chatbot; caregiver app |
| **5 — Unresolved** | R10c / R10d (glucose adjustment, D7); R09 (medication rule, D6); R41 (preferences, D8); retention / deletion / PDF (D9); outcome evaluation and adaptive reassessment (D10); duration recommendation (D11); optional main meals (D12) |

**Verification criteria for every Category 1 and 2 requirement:** as in the reality audit, §7.
- INT = across components, with real data;
- critical patient-facing requirements need a real client and the real data set.

**Removed or merged:**
- R08 → merged into R11 / R04;
- R23 → moved to Category 4 as a dependency (still tracked as a precondition);
- R10 → split into R10a–d;
- R10b → moved from Category 5 to Category 1 after D2 = (a);
- the doctor's hold view / clear → in Category 1 with R10b after D1 = (b); the rest of the dashboard → Category 4.

## 12. Decision register

| # | Question | Why needed | Options | Consequences | Blocks | Other work continues? |
|---|---|---|---|---|---|---|
| **D1** | Is the doctor dashboard part of GMP? **DECIDED 2026-12-28: (b) SELECTED** | Scope, and the hold UI | (a) No: a DMS app; GMP needs none of its outputs once D3 / D4 are decided · **(b) only the hold view / clear (if D2 = a): SELECTED** · (c) yes, fully | (a) simplest · (b) keeps a safety UI · (c) re-introduces approval screens (conflicts with #167). **Selected (b):** hold view, hold information and history, evaluation, clearance with authorisation and a written reference; no approval screens; the dashboard stays in DMS; the backends stay separate (§5). | none (the hold UI is now in Category 1 with R10b) | yes |
| **D2** | What happens when readings stay critical after the one regeneration? **DECIDED 2026-12-28: (a) SELECTED** | The earlier rule vs "no doctor": **resolved**. The doctor's role is limited to this safety hold; there are no approvals of plans or replacements. | §7 (a)–(d); **(a) selected** | §7: suspend → doctor evaluation and authorisation → resume; history preserved | none (R10b now in Category 1) | yes |
| **D3** | May the SB send patient-entered allergies / restrictions to GMP without a doctor review? (SB setting; DMS-side change) | Otherwise every real patient is refused | (a) yes, set the two SB flags · (b) yes, but only "no allergies / no restrictions" · (c) no | (a) no doctor needed · (c) GMP cannot serve patients without a doctor | real patients | yes |
| **D4** | Target protocol (equation, activity factor or collect activity level, BMI bands, carbohydrate, slot split, tolerance, age range, protein / fat) | No values exist anywhere | as listed | Without it targets must be doctor-entered (conflicts with "no doctor") | R11 | yes |
| **D5** | Food database: seek Bahrain permission, or accept USDA-only for the first release? Who supplies Arabic names and local dishes? | #97 / #99 require BOTH | (a) request permission · (b) USDA-only release, Bahrain later · (c) another licensed regional source | (b) no local dishes now | R15–R18 | yes |
| **D6** | Should medications change meals? | #97 lists them as input; there is no rule | (a) no, gate only (current) · (b) rules you define | (a) medications only block / allow | R09 | yes |
| **D7** | Should glucose patterns / abnormal-controlled readings change future meals, and how? | The 27 Dec rule says "adjusts future meals"; no mechanism is defined | (a) no adjustment (current) · (b) a rule you define (which readings, which change) | (a) contradicts the 27 Dec text | R10c / d | yes |
| **D8** | Are food preferences / dislikes in scope for this release? | #99 lists preferences; later statements do not | (a) yes: needs SB field + app + engine · (b) later | — | R41 | yes |
| **D9** | Does the 20 Nov retention rule (delete 6 / 3 months after the end date, notice 7 days before, PDF copy) apply to meal plans? | Written for the old task-plan model; never cancelled | (a) yes, adapt it to meal plans · (b) cancelled | (a) new storage job + notification + PDF | — | yes |
| **D10** | Are outcome evaluation (HbA1c / adherence) and adaptive reassessment in scope? | In the 5 Dec design; absent from the 18 Dec correction | (a) cancelled · (b) later · (c) now | (c) large ML / data work | — | yes |
| **D11** | Does the patient always choose the duration (current), or should GMP recommend one? | Provisional idea (Dec) | (a) the patient chooses · (b) GMP recommends | (b) needs a rule | — | yes |
| **D12** | May breakfast / lunch / dinner be optional? | GOV-5 | keep required / allow optional | — | R42 | yes |

Plus the release values already listed in `GMP_FEATURE_COMPLETION_REPORT.md` §6. Those are settings, not scope.

## 13. Outside GMP (explicit)

- **DMS / System Backend:** patient records, sign-in, readings storage, glucose classification, the meal-photo analysis feature, the glucose forecasting service (Phase 5.5), the chatbot, reminders, reports, the caregiver app, and the doctor dashboard and its approval workflows. **Exception (D1 = (b)):** the dashboard's Critical Glucose Hold view / clear is required for GMP integration. It still lives in the DMS dashboard and calls the GMP Backend's API.
- GMP **consumes** SB data through the patient-data API and provides plans through its own API.

## 14. Evidence gaps and inaccessible sources

1. **No written GMP specification** exists in the project documents. The scope is reconstructed from chat messages and phase reports.
2. **GitHub upstream** (`b1d2ee2` + later) was not fetched: 37 commits of the System Backend / app were not reviewed. Only the local copy of `b1d2ee2` in the shared candidate was readable.
3. **The Gantt chart** names no GMP task (only meal analysis, reminders, …), so the GMP schedule and scope come from outside it.
4. **Team members' work** (Roa: doctor website / chatbot; Riham: localisation, reports, alerts) was not reviewed beyond the code in the repositories.
5. **The Doctor Approval Package** (27 Dec) contains rules written for a doctor-centred workflow, now partly superseded. Each conflict is listed above. Only the glucose-hold conflict has been resolved, by your D2 = (a) decision; the others remain open.
