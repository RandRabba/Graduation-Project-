"""Nutritional targets for a request.

Since 2026-12-28 GMP needs no approval step for targets: entered targets are used once SUBMITTED
("pending_approval" or "approved"), and calculated targets come from a RELEASED target protocol
(target_protocol.py; released versions listed in RELEASED_TARGET_PROTOCOLS, pinned by SHA-256).

Path A (implemented): targets entered by a clinician / dietitian arrive in the patient-data bundle as a TargetSet
(provenance clinician_entered, approval approved). check_targets() verifies they are present, approved, effective for
the whole plan period, belong to the patient, cover every configured slot and match the data use.

Path B (interface only): an approved calculation method registered in APPROVED_METHODS computes a TargetSet from
patient data. The registry is EMPTY - no BMR / energy equation, activity factor, macronutrient ratio or meal
distribution has been approved, and none is invented here. compute_targets() therefore refuses.
"""
from __future__ import annotations

from typing import Callable, Protocol

from .contracts import GenerationRequest, PatientDataBundle, RefusalReason, TargetSet


class TargetMethod(Protocol):
    method_id: str
    method_version: str

    def __call__(self, bundle: PatientDataBundle, request: GenerationRequest) -> TargetSet: ...


# {(method_id, version): method} - legacy registry of callable methods (empty).
APPROVED_METHODS: dict[tuple[str, str], Callable[..., TargetSet]] = {}
# {(protocol_id, version): protocol sha256} - released target protocols (target_protocol.TargetProtocol). EMPTY until
# a protocol with real values is released; a release is a versioned, reviewed change of this registry.
RELEASED_TARGET_PROTOCOLS: dict[tuple[str, str], str] = {}


def compute_targets(bundle: PatientDataBundle, request: GenerationRequest, *, method_id: str,
                    method_version: str) -> TargetSet | RefusalReason:
    method = APPROVED_METHODS.get((method_id, method_version))
    if method is None:
        return RefusalReason(code="targets_not_approved", field="nutrition_targets",
                             detail=f"no approved target method {method_id}@{method_version}")
    return method(bundle, request)


def check_targets(bundle: PatientDataBundle, request: GenerationRequest) -> tuple[TargetSet | None,
                                                                                list[RefusalReason]]:
    field = bundle.nutrition_targets
    if field.status != "provided" or field.target_set is None:
        return None, [RefusalReason(code="targets_missing", field="nutrition_targets",
                                    detail=f"nutritional targets are {field.status}; they are never defaulted")]
    ts = field.target_set
    reasons = []
    if ts.patient_id != request.patient_id:
        reasons.append(RefusalReason(code="patient_mismatch", field="nutrition_targets",
                                     detail="the target set belongs to another patient"))
    if ts.data_use != request.data_use:
        reasons.append(RefusalReason(code="data_use_mismatch", field="nutrition_targets",
                                     detail="synthetic and production targets are never mixed"))
    if request.data_use == "production" and ts.provenance.approval_status not in ("approved", "pending_approval",
                                                                                 "released"):
        reasons.append(RefusalReason(code="targets_not_approved", field="nutrition_targets",
                                     detail="production targets are entered and submitted, or calculated by a "
                                            "released protocol"))
    if request.data_use == "production" and ts.provenance.kind == "approved_method" and \
            (ts.provenance.method_id, ts.provenance.method_version) not in APPROVED_METHODS and \
            (ts.provenance.method_id, ts.provenance.method_version) not in RELEASED_TARGET_PROTOCOLS:
        reasons.append(RefusalReason(code="targets_not_approved", field="nutrition_targets",
                                     detail="the target method is not in the approved method registry"))
    if ts.effective_from > request.start_date or (ts.effective_until is not None and
                                                  ts.effective_until < request.end_date):
        reasons.append(RefusalReason(code="targets_not_effective", field="nutrition_targets",
                                     detail="the targets are not effective for the whole plan period"))
    configured = set(request.slot_configuration.slot_ids)
    if set(ts.per_slot) != configured:
        reasons.append(RefusalReason(code="targets_incomplete_for_slots", field="nutrition_targets",
                                     detail=f"per-slot targets {sorted(ts.per_slot)} do not match the configured "
                                            f"slots {sorted(configured)}"))
    return (ts if not reasons else None), reasons
