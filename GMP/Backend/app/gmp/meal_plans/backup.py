"""Logical backup and VERIFIED restore of the GMP collections (operations tool; works with SqliteStore and
FirestoreStore through the Store protocol).

    python -m app.gmp.meal_plans.backup export <file.jsonl>         every GMP document, one JSON line each
    python -m app.gmp.meal_plans.backup verify <file.jsonl>          checks the file's own integrity record
    python -m app.gmp.meal_plans.backup check <file.jsonl>           dry run: what a restore would do here (writes nothing)
    python -m app.gmp.meal_plans.backup restore <file.jsonl>         creates missing documents; NEVER overwrites

File format (JSON lines): a header {"kind": "gmp_backup", "version": 1, "created_at", "collections": {...counts}},
one line per document {"collection", "id", "data", "sha256"}, and a trailer {"kind": "end", "documents", "sha256"}
whose sha256 covers every document line - a truncated or edited file is refused.

Consistency of an export taken while the service runs: the state revisions (the commit points) are read FIRST.
Everything a state references was written before that state was committed, so it is present when the other
collections are read afterwards; documents written later are unreferenced and harmless. The file is also checked for
dangling references (a plan version whose header or days are missing) - such a backup is refused.

Restore rules (fail safe):
* the whole file is checked against the target FIRST; if any document exists with DIFFERENT content (a conflict),
  NOTHING is written and the conflicts are reported (a restore never rewrites history and never mixes two
  histories; plan data are append-only);
* a document that does not exist is created (``store.create`` - atomic);
* a document that exists with IDENTICAL content is left alone, so an interrupted restore is completed by running it
  again;
* the state revisions (the commit points) are restored LAST, so a plan is visible again only when its header and
  days are back.

This is a logical export of GMP's own data. Point-in-time recovery / managed exports of the Firestore project are a
separate platform decision (DEPLOYMENT.md); this tool does not replace them.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone

from ...store import AlreadyExists, Store
from . import plan_store

# restore order: everything a state revision references first, the commit points (states) last
COLLECTIONS = (plan_store.SNAPSHOTS, plan_store.DAYS, plan_store.HEADERS, plan_store.REQUESTS, plan_store.EVENTS,
               plan_store.REGEN_INPUTS, plan_store.ASSERTIONS, plan_store.ASSESSMENTS, plan_store.STATES)


class BackupInvalid(ValueError):
    pass


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _strip(doc: dict) -> tuple[str, dict]:
    return doc["id"], {k: v for k, v in doc.items() if k != "id"}


def export_lines(store: Store, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    read = {plan_store.STATES: store.query(plan_store.STATES)}     # commit points first (see the module docstring)
    for coll in COLLECTIONS:
        if coll != plan_store.STATES:
            read[coll] = store.query(coll)
    body, counts = [], {}
    for coll in COLLECTIONS:
        docs = read[coll]
        counts[coll] = len(docs)
        for d in sorted(docs, key=lambda x: x["id"]):
            doc_id, data = _strip(d)
            body.append(_canon({"collection": coll, "id": doc_id, "data": data,
                                "sha256": hashlib.sha256(_canon(data).encode()).hexdigest()}))
    total = hashlib.sha256("\n".join(body).encode()).hexdigest()
    head = _canon({"kind": "gmp_backup", "version": 1, "created_at": now.isoformat(), "collections": counts})
    tail = _canon({"kind": "end", "documents": len(body), "sha256": total})
    return [head, *body, tail]


def parse(lines: list[str]) -> list[dict]:
    if len(lines) < 2:
        raise BackupInvalid("not a GMP backup (too short)")
    head, tail, body = json.loads(lines[0]), json.loads(lines[-1]), lines[1:-1]
    if head.get("kind") != "gmp_backup" or head.get("version") != 1 or tail.get("kind") != "end":
        raise BackupInvalid("not a GMP backup file (header / trailer)")
    if tail.get("documents") != len(body) or hashlib.sha256("\n".join(body).encode()).hexdigest() != tail["sha256"]:
        raise BackupInvalid("the backup is truncated or was modified (integrity check failed)")
    docs = [json.loads(b) for b in body]
    for d in docs:
        if d["collection"] not in COLLECTIONS:
            raise BackupInvalid(f"unknown collection {d['collection']!r}")
        if hashlib.sha256(_canon(d["data"]).encode()).hexdigest() != d["sha256"]:
            raise BackupInvalid(f"document {d['collection']}/{d['id']} fails its checksum")
    if sum(head["collections"].values()) != len(docs):
        raise BackupInvalid("collection counts differ from the documents")
    dangling = dangling_references(docs)
    if dangling:
        raise BackupInvalid("the backup has dangling references: " + "; ".join(dangling[:5]))
    return docs


def dangling_references(docs: list[dict]) -> list[str]:
    """Every plan version named by a state needs its header, and the header's day_count days, in the same file."""
    headers = {d["id"]: d["data"] for d in docs if d["collection"] == plan_store.HEADERS}
    days: dict[str, int] = {}
    for d in docs:
        if d["collection"] == plan_store.DAYS:
            days[d["data"].get("plan_id")] = days.get(d["data"].get("plan_id"), 0) + 1
    problems = []
    for d in docs:
        if d["collection"] != plan_store.STATES:
            continue
        for v in d["data"].get("versions") or ():
            pid = v.get("plan_id")
            if pid not in headers:
                problems.append(f"state {d['id']}: plan {pid} has no header")
            elif days.get(pid, 0) != headers[pid].get("day_count"):
                problems.append(f"state {d['id']}: plan {pid} has {days.get(pid, 0)} of "
                                f"{headers[pid].get('day_count')} days")
    return problems


def _same(existing: dict | None, data: dict) -> bool:
    return existing is not None and _canon({k: v for k, v in existing.items() if k != "id"}) == _canon(data)


def plan_restore(store: Store, docs: list[dict]) -> dict:
    """Dry run: classify every document against the target; writes nothing."""
    missing, identical, conflicts = [], 0, []
    for d in docs:
        existing = store.get(d["collection"], d["id"])
        if existing is None:
            missing.append(d)
        elif _same(existing, d["data"]):
            identical += 1
        else:
            conflicts.append(f"{d['collection']}/{d['id']}")
    return {"missing": missing, "identical": identical, "conflicts": conflicts}


def restore(store: Store, lines: list[str]) -> dict:
    """All-or-nothing on conflicts: the target is checked first; with any conflict nothing is written."""
    docs = parse(lines)
    order = {c: i for i, c in enumerate(COLLECTIONS)}
    plan = plan_restore(store, docs)
    report = {"created": 0, "identical": plan["identical"], "conflicts": plan["conflicts"],
              "restored": not plan["conflicts"]}
    if plan["conflicts"]:
        return report
    for d in sorted(plan["missing"], key=lambda x: (order[x["collection"]], x["id"])):
        try:
            store.create(d["collection"], d["id"], d["data"])
            report["created"] += 1
        except AlreadyExists:                       # written concurrently since the check
            if _same(store.get(d["collection"], d["id"]), d["data"]):
                report["identical"] += 1
            else:                                   # stop before any later document (states come last)
                report["conflicts"].append(f"{d['collection']}/{d['id']}")
                report["restored"] = False
                return report
    return report


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("export", "verify", "check", "restore"):
        print(__doc__.split("\n\n")[1])
        return 2
    cmd, path = argv
    if cmd == "verify":
        docs = parse(open(path, encoding="utf-8").read().splitlines())
        print(json.dumps({"valid": True, "documents": len(docs)}))
        return 0
    from ...store import get_store
    store = get_store()
    if cmd == "export":
        lines = export_lines(store)
        with open(path, "x", encoding="utf-8", newline="\n") as f:       # never overwrite an existing backup
            f.write("\n".join(lines) + "\n")
        print(json.dumps({"exported": len(lines) - 2, "file": path}))
        return 0
    lines = open(path, encoding="utf-8").read().splitlines()
    if cmd == "check":
        plan = plan_restore(store, parse(lines))
        print(json.dumps({"would_create": len(plan["missing"]), "identical": plan["identical"],
                          "conflicts": plan["conflicts"]}))
        return 0 if not plan["conflicts"] else 1
    rep = restore(store, lines)
    print(json.dumps(rep))
    return 0 if not rep["conflicts"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
