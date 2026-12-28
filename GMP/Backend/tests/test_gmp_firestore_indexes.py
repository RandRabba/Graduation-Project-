"""The deployable GMP index file covers every GMP Firestore query that needs a composite index.

The Firestore emulator does NOT enforce composite indexes, so a missing index would only fail on a real project.
This test reads every `store.query(...)` call of the GMP meal-plan code (AST, no execution) and requires, for each
query that filters by equality on one field and orders by ANOTHER field, an index (filter ASC, order field in the
query's direction) in backend/firestore.indexes.gmp.json - and it checks that FIRESTORE.md proposes the same set."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from app.gmp.meal_plans import plan_store

BACKEND = Path(__file__).resolve().parents[1]
CODE = sorted((BACKEND / "app" / "gmp" / "meal_plans").glob("*.py"))
INDEX_FILE = BACKEND / "firestore.indexes.gmp.json"
COLL = {n: getattr(plan_store, n) for n in dir(plan_store) if n.isupper() and isinstance(getattr(plan_store, n), str)}


def _queries():
    out = []
    for path in CODE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "query"):
                continue
            if not node.args or not isinstance(node.args[0], ast.Name) or node.args[0].id not in COLL:
                continue
            coll = COLL[node.args[0].id]
            filters = []
            if len(node.args) > 1 and isinstance(node.args[1], ast.List):
                for t in node.args[1].elts:
                    if isinstance(t, ast.Tuple) and len(t.elts) == 3:
                        filters.append((t.elts[0].value, t.elts[1].value))
            kw = {k.arg: k.value for k in node.keywords}
            order = kw["order_by"].value if "order_by" in kw else None
            desc = isinstance(kw.get("descending"), ast.Constant) and kw["descending"].value is True
            out.append((path.name, coll, tuple(filters), order, desc))
    return out


def _index_set(entries):
    return {(e["collectionGroup"], tuple((f["fieldPath"], f["order"]) for f in e["fields"])) for e in entries}


def test_every_query_needing_a_composite_index_has_one():
    have = _index_set(json.loads(INDEX_FILE.read_text(encoding="utf-8"))["indexes"])
    needed = set()
    queries = _queries()
    assert len(queries) >= 5                                   # the AST scan really found the queries
    for _, coll, filters, order, desc in queries:
        eq = [f for f, op in filters if op == "=="]
        if order and eq and order not in eq:
            needed.add((coll, tuple((f, "ASCENDING") for f in eq) + ((order, "DESCENDING" if desc else "ASCENDING"),)))
    missing = needed - have
    assert not missing, f"composite indexes missing from {INDEX_FILE.name}: {sorted(missing)}"
    assert needed                                              # at least the known ones


def test_the_documentation_proposes_exactly_the_deployable_file():
    md = (BACKEND / "app" / "gmp" / "meal_plans" / "FIRESTORE.md").read_text(encoding="utf-8")
    documented = [json.loads(m) for m in re.findall(r"^(\{\"collectionGroup\".*?\]\})", md.replace("\n ", " "), re.M)]
    assert _index_set(documented) == _index_set(json.loads(INDEX_FILE.read_text(encoding="utf-8"))["indexes"])
