#!/usr/bin/env python3
"""Record reviewers' decisions on the policy proposal or the category matrix (dry run by default).

    python scripts/apply_review_decisions.py policy|matrix <document.json> <decisions.json> [--write <new.json>]

decisions.json: a JSON list, each entry naming who decided and when (see dms_ml/meal_plan/review_decisions.py); production decisions also
carry "evidence" (the signed form and its item). The audit file records the SHA-256 of the source document, the
decision file and the written result, so the record can be checked later.
Prints the audit entries. With --write, the NEXT VERSION of the document and its audit log are written to NEW files
(an existing file is never overwritten; the candidate document stays unchanged). Approval is NOT done here.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dms_ml.meal_plan.category_rules import CategoryRuleMatrix  # noqa: E402
from dms_ml.meal_plan.policy_proposal import PolicyProposal  # noqa: E402
from dms_ml.meal_plan.review_decisions import (DecisionRefused, apply_matrix_decisions,  # noqa: E402
                                               apply_policy_decisions)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main(argv):
    if len(argv) not in (3, 5) or argv[0] not in ("policy", "matrix") or (len(argv) == 5 and argv[3] != "--write"):
        print(__doc__)
        return 2
    kind, doc_path, dec_path = argv[:3]
    model = PolicyProposal if kind == "policy" else CategoryRuleMatrix
    doc = model.model_validate_json(Path(doc_path).read_text(encoding="utf-8"))
    decisions = json.loads(Path(dec_path).read_text(encoding="utf-8"))
    try:
        new, history = (apply_policy_decisions if kind == "policy" else apply_matrix_decisions)(doc, decisions)
    except (DecisionRefused, ValueError) as exc:
        print(json.dumps({"refused": str(exc).splitlines()[0]}))
        return 1
    print(json.dumps({"from_version": doc.version, "to_version": new.version,
                      "audit": [json.loads(h.model_dump_json()) for h in history]}, indent=1, ensure_ascii=False))
    if len(argv) == 5:
        out = Path(argv[4])
        with open(out, "x", encoding="utf-8", newline="\n") as f:                  # never overwrite
            f.write(json.dumps(json.loads(new.model_dump_json()), indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        result_text = json.dumps(json.loads(new.model_dump_json()), indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        record = {"source_document": str(Path(doc_path).name), "source_sha256": _sha(Path(doc_path).read_bytes()),
                  "decisions_file": str(Path(dec_path).name), "decisions_sha256": _sha(Path(dec_path).read_bytes()),
                  "result_document": out.name, "result_sha256": _sha(result_text.encode("utf-8")),
                  "from_version": doc.version, "to_version": new.version,
                  "entries": [json.loads(h.model_dump_json()) for h in history]}
        with open(out.with_suffix(".audit.json"), "x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
        print(json.dumps({"written": str(out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
