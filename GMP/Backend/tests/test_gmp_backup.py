"""GMP logical backup and verified restore (app/gmp/meal_plans/backup.py). SYNTHETIC fixtures only."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("dms_ml.meal_plan", reason="the ML meal-plan library is not on the path")

from app.gmp.meal_plans import backup, plan_store  # noqa: E402
from app.store import SqliteStore  # noqa: E402
from test_gmp_meal_replacement import A, H, confirm, env, make_plan, suitable  # noqa: E402,F401


def _filled(env):
    plan = make_plan(env)
    _, data = suitable(env, plan)
    assert confirm(env, plan["plan_id"], data["chosen"]["assessment_id"]).status_code == 201
    return plan


def test_export_restore_round_trip_into_an_empty_store_brings_back_the_same_plans(env, tmp_path):
    _filled(env)
    lines = backup.export_lines(env["store"])
    assert json.loads(lines[0])["kind"] == "gmp_backup" and json.loads(lines[-1])["kind"] == "end"
    target = SqliteStore(str(tmp_path / "restored.db"))
    rep = backup.restore(target, lines)
    assert rep["conflicts"] == [] and rep["created"] == len(lines) - 2
    src_state, dst_state = plan_store.load_state(env["store"], A), plan_store.load_state(target, A)
    assert src_state == dst_state
    for v in src_state.versions:                                   # every version readable and contract-valid
        assert plan_store.load_plan(target, v.plan_id, A) == plan_store.load_plan(env["store"], v.plan_id, A)


def test_restoring_twice_is_idempotent_and_never_overwrites(env, tmp_path):
    _filled(env)
    lines = backup.export_lines(env["store"])
    again = backup.restore(env["store"], lines)                    # restore onto the live store itself
    assert again["created"] == 0 and again["conflicts"] == [] and again["identical"] == len(lines) - 2
    # a changed document in the target is reported as a conflict and left untouched
    doc = env["store"].query(plan_store.REQUESTS)[0]
    env["store"].set(plan_store.REQUESTS, doc["id"], {**{k: v for k, v in doc.items() if k != "id"},
                                                      "outcome": "tampered"})
    rep = backup.restore(env["store"], lines)
    assert rep["conflicts"] == [f"{plan_store.REQUESTS}/{doc['id']}"]
    assert env["store"].get(plan_store.REQUESTS, doc["id"])["outcome"] == "tampered"


@pytest.mark.parametrize("damage", ["truncate", "edit", "header"])
def test_a_damaged_backup_is_refused(env, damage):
    _filled(env)
    lines = backup.export_lines(env["store"])
    if damage == "truncate":
        lines = lines[:3] + lines[-1:]
    elif damage == "edit":
        lines[2] = lines[2].replace('"id":"', '"id":"X', 1)          # a changed document id
    else:
        lines[0] = json.dumps({"kind": "something_else"})
    with pytest.raises(backup.BackupInvalid):
        backup.restore(SqliteStore(":memory:"), lines)


def test_states_are_restored_last_so_no_plan_is_visible_without_its_documents():
    order = backup.COLLECTIONS
    assert order[-1] == plan_store.STATES
    assert order.index(plan_store.DAYS) < order.index(plan_store.STATES)
    assert order.index(plan_store.HEADERS) < order.index(plan_store.STATES)


def test_the_cli_refuses_to_overwrite_an_existing_backup(tmp_path, monkeypatch):
    target = tmp_path / "b.jsonl"
    target.write_text("existing", encoding="utf-8")
    store = SqliteStore(str(tmp_path / "x.db"))
    monkeypatch.setattr("app.store.get_store", lambda: store)
    with pytest.raises(FileExistsError):
        backup.main(["export", str(target)])
    assert target.read_text(encoding="utf-8") == "existing"


def _rebuilt(lines, keep):
    """A backup with some document lines removed but a VALID integrity record (to reach the reference check)."""
    import hashlib
    head, body = json.loads(lines[0]), [b for b in lines[1:-1] if keep(json.loads(b))]
    counts = {c: 0 for c in head["collections"]}
    for b in body:
        counts[json.loads(b)["collection"]] += 1
    head["collections"] = counts
    tail = {"kind": "end", "documents": len(body), "sha256": hashlib.sha256("\n".join(body).encode()).hexdigest()}
    return [json.dumps(head), *body, json.dumps(tail)]


def test_with_any_conflict_a_restore_writes_nothing(env, tmp_path):
    _filled(env)
    lines = backup.export_lines(env["store"])
    target = SqliteStore(str(tmp_path / "t.db"))
    req = env["store"].query(plan_store.REQUESTS)[0]
    target.create(plan_store.REQUESTS, req["id"], {"outcome": "a different history"})
    rep = backup.restore(target, lines)
    assert rep["restored"] is False and rep["created"] == 0
    assert rep["conflicts"] == [f"{plan_store.REQUESTS}/{req['id']}"]
    for coll in backup.COLLECTIONS:                                 # only the pre-existing document is there
        assert len(target.query(coll)) == (1 if coll == plan_store.REQUESTS else 0)


def test_an_interrupted_restore_is_completed_by_running_it_again(env, tmp_path):
    _filled(env)
    lines = backup.export_lines(env["store"])
    target = SqliteStore(str(tmp_path / "t.db"))

    class Crashing:
        def __init__(self, inner, after):
            self.inner, self.left = inner, after

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def create(self, *a, **k):
            if self.left == 0:
                raise RuntimeError("simulated crash")
            self.left -= 1
            return self.inner.create(*a, **k)

    with pytest.raises(RuntimeError):
        backup.restore(Crashing(target, 5), lines)
    assert target.query(plan_store.STATES) == []                     # no plan visible after the crash
    rep = backup.restore(target, lines)
    assert rep["restored"] and rep["identical"] == 5 and rep["created"] == len(lines) - 2 - 5
    assert plan_store.load_state(target, A) == plan_store.load_state(env["store"], A)


@pytest.mark.parametrize("missing", ["header", "day"])
def test_a_backup_with_a_dangling_plan_reference_is_refused(env, missing):
    _filled(env)
    lines = backup.export_lines(env["store"])
    coll = plan_store.HEADERS if missing == "header" else plan_store.DAYS
    victim = next(json.loads(b)["id"] for b in lines[1:-1] if json.loads(b)["collection"] == coll)
    broken = _rebuilt(lines, lambda d: not (d["collection"] == coll and d["id"] == victim))
    with pytest.raises(backup.BackupInvalid, match="dangling"):
        backup.parse(broken)
    assert backup.parse(_rebuilt(lines, lambda d: True))             # the rebuild itself is valid


def test_an_export_reads_the_commit_points_first(env):
    _filled(env)
    seen = []

    class Recording:
        def __init__(self, inner):
            self.inner = inner

        def query(self, coll, *a, **k):
            seen.append(coll)
            return self.inner.query(coll, *a, **k)

    backup.export_lines(Recording(env["store"]))
    assert seen[0] == plan_store.STATES and sorted(seen) == sorted(backup.COLLECTIONS)


def test_the_check_command_reports_and_writes_nothing(env, tmp_path, monkeypatch, capsys):
    _filled(env)
    f = tmp_path / "b.jsonl"
    f.write_text("\n".join(backup.export_lines(env["store"])) + "\n", encoding="utf-8")
    target = SqliteStore(str(tmp_path / "t.db"))
    monkeypatch.setattr("app.store.get_store", lambda: target)
    assert backup.main(["check", str(f)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["would_create"] > 0 and out["conflicts"] == []
    assert all(target.query(c) == [] for c in backup.COLLECTIONS)


class _Flaky:
    """A store whose reads (query) or writes (create) fail with the store's own StoreUnavailable after N calls."""
    def __init__(self, inner, op, after):
        self.inner, self.op, self.left = inner, op, after

    def __getattr__(self, name):
        attr = getattr(self.inner, name)
        if name != self.op:
            return attr

        def call(*a, **k):
            from app.store import StoreUnavailable
            if self.left == 0:
                raise StoreUnavailable("simulated outage")
            self.left -= 1
            return attr(*a, **k)
        return call


def test_a_storage_failure_during_export_leaves_no_backup_file(env, tmp_path, monkeypatch):
    from app.store import StoreUnavailable
    _filled(env)
    out = tmp_path / "b.jsonl"
    monkeypatch.setattr("app.store.get_store", lambda: _Flaky(env["store"], "query", 3))
    with pytest.raises(StoreUnavailable):
        backup.main(["export", str(out)])
    assert not out.exists()                                          # never a partial / misleading backup


def test_a_storage_failure_during_restore_is_recovered_by_running_it_again(env, tmp_path):
    from app.store import StoreUnavailable
    _filled(env)
    lines = backup.export_lines(env["store"])
    target = SqliteStore(str(tmp_path / "t.db"))
    with pytest.raises(StoreUnavailable):
        backup.restore(_Flaky(target, "create", 7), lines)
    assert target.query(plan_store.STATES) == []                     # commit points come last: nothing visible
    rep = backup.restore(target, lines)
    assert rep["restored"] and rep["conflicts"] == [] and rep["identical"] == 7
    assert plan_store.load_state(target, A) == plan_store.load_state(env["store"], A)


def test_a_restored_store_passes_the_same_verification_and_exports_the_same_documents(env, tmp_path):
    _filled(env)
    lines = backup.export_lines(env["store"])
    target = SqliteStore(str(tmp_path / "t.db"))
    assert backup.restore(target, lines)["restored"]
    again = backup.export_lines(target)
    assert again[1:-1] == lines[1:-1]                                # identical document lines and checksums
    assert backup.parse(again)                                       # and the re-export verifies
