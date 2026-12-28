"""Patient-level eligibility: refuse instead of guessing. Every rule reads an explicit field status from the
patient-data bundle and an explicit policy setting; nothing missing is treated as 'none' or 'normal'."""
from __future__ import annotations

from .contracts import GenerationRequest, MissingInfo, PatientDataBundle, RefusalReason
from .policy import GenerationPolicy


def check_eligibility(bundle: PatientDataBundle, request: GenerationRequest,
                      policy: GenerationPolicy) -> tuple[list[RefusalReason], list[MissingInfo]]:
    reasons: list[RefusalReason] = []
    notes: list[MissingInfo] = []

    def refuse(code, field, detail):
        reasons.append(RefusalReason(code=code, field=field, detail=detail))

    if bundle.patient_id != request.patient_id:
        refuse("patient_mismatch", "patient_id", "the patient data belong to another patient")

    # allergies: unknown is never 'no allergies'
    if bundle.allergies.status != "provided":
        refuse("allergy_information_missing", "allergies",
               f"allergy information is {bundle.allergies.status}; a plan needs confirmed allergies or a confirmed "
               "'no known allergies'")

    dt = bundle.diabetes_type
    if dt.status != "provided":
        refuse("diabetes_type_missing", "diabetes_type", f"diabetes type is {dt.status}")
    elif dt.value not in policy.eligible_diabetes_types:
        refuse("diabetes_type_not_eligible", "diabetes_type",
               f"meal plans for diabetes type '{dt.value}' are not covered by the approved policy")

    for name in policy.required_patient_fields:
        f = getattr(bundle, name)
        if f.status != "provided":
            refuse("required_patient_data_missing", name, f"{name} is {f.status} and the policy requires it")
    for name in ("date_of_birth", "sex", "height", "weight"):
        f = getattr(bundle, name)
        if name not in policy.required_patient_fields and f.status != "provided":
            notes.append(MissingInfo(field=name, status=f.status,
                                     effect="not used: the plan follows the supplied nutritional targets"))

    cond = bundle.conditions
    if cond.status != "provided":
        if policy.require_known_conditions:
            refuse("conditions_unknown", "conditions", f"medical conditions are {cond.status}")
        else:
            notes.append(MissingInfo(field="conditions", status=cond.status,
                                     effect="medical conditions were not available to the plan"))
    for c in cond.items:
        rule = policy.condition_rules.get(c.code)
        if rule != "no_dietary_rule_needed":
            refuse("condition_rule_not_approved", f"conditions.{c.code}",
                   f"no approved meal-plan rule for the condition '{c.code}'")

    meds = bundle.medications
    if meds.status != "provided":
        if policy.require_known_medications:
            refuse("medications_unknown", "medications", f"medications are {meds.status}")
        else:
            notes.append(MissingInfo(field="medications", status=meds.status,
                                     effect="medications were not available to the plan"))
    elif meds.items and policy.medication_rule == "block_when_active":
        refuse("medication_rule_not_approved", "medications",
               "the patient has active medications and no medication-related meal rule is approved")

    restr = bundle.dietary_restrictions
    if restr.status != "provided":
        if policy.require_known_restrictions:
            refuse("dietary_restrictions_unknown", "dietary_restrictions",
                   f"dietary restrictions are {restr.status}")
        else:
            notes.append(MissingInfo(field="dietary_restrictions", status=restr.status,
                                     effect="dietary restrictions were not available to the plan"))
    return reasons, notes
