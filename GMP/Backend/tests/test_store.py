"""SqliteStore regression tests.

A duplicate create() used to leave the connection inside an open transaction, so it kept SQLite's write lock
until its next successful write and every other connection to the same file got "database is locked"
(e.g. `python -m app.manage` while the server runs, or several server workers).
"""
import threading

import pytest

from app.store import AlreadyExists, SqliteStore


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "store.db")


def _quick_fail(store: SqliteStore) -> SqliteStore:
    # fail within 0.2 s instead of the 5 s default, so a lock held by another connection shows up as an error
    store._db.execute("PRAGMA busy_timeout = 200")
    return store


def test_duplicate_create_keeps_original_and_releases_the_lock(db_path):
    a, b = SqliteStore(db_path), _quick_fail(SqliteStore(db_path))
    a.create("c", "x", {"v": 1})
    with pytest.raises(AlreadyExists):
        a.create("c", "x", {"v": 2})
    assert not a._db.in_transaction  # no transaction (and so no write lock) left open
    assert a.get("c", "x")["v"] == 1  # the original document is unchanged
    b.create("c", "y", {"v": 1})  # another connection can write straight away
    assert b.get("c", "y")["v"] == 1


def test_racing_creates_on_separate_connections_have_exactly_one_winner(db_path):
    SqliteStore(db_path)  # create the table once before the race
    stores = [SqliteStore(db_path) for _ in range(20)]
    results, guard = [], threading.Lock()

    def write(i):
        try:
            stores[i].create("c", "same-id", {"writer": i})
            outcome = "won"
        except AlreadyExists:
            outcome = "conflict"
        except Exception as e:  # e.g. sqlite3.OperationalError: database is locked
            outcome = type(e).__name__
        with guard:
            results.append(outcome)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["conflict"] * 19 + ["won"]


# ------------------------------------------------------------------ GMP Step 5a: failure policy, quarantine, reopen
# The real SqliteStore with its connection wrapped by FailingConnection (forwards to the real sqlite3 connection and
# fails on command). What is ACTUALLY durable is read through an independent connection (durable_ids) and compared
# with the ground truth of the injected failure - never with anything the adapter claims.
from app.store import (CreateNotApplied, CreateOutcomeUnknown, StoreUnavailable,  # noqa: E402
                       StoreWriteNotApplied, StoreWriteOutcomeUnknown)
from gmp_trust_helpers import FailingConnection, durable_ids  # noqa: E402

INSERT = "INSERT INTO docs VALUES"


def _failing(db_path):
    store = SqliteStore(db_path)
    proxy = FailingConnection(store._db)
    store._db = proxy
    return store, proxy


def _quarantined(store):
    for op in (lambda: store.get("c", "x"), lambda: store.query("c"), lambda: store.set("c", "z", {}),
               lambda: store.update("c", "z", {}), lambda: store.delete("c", "z"), lambda: store.create("c", "z", {})):
        with pytest.raises(StoreUnavailable):
            op()


def test_a1_a_failed_statement_is_not_applied_and_the_connection_stays_usable(db_path):
    store, proxy = _failing(db_path)
    proxy.fail_statement = INSERT
    with pytest.raises(CreateNotApplied):
        store.create("c", "x", {"v": 1})
    assert not proxy.closed and not proxy.real.in_transaction
    store.set("other", "u", {"v": 2})                               # a later unrelated write on the same connection
    assert durable_ids(db_path, "c") == set() and durable_ids(db_path, "other") == {"u"}   # nothing pending committed


def test_a2_a_failed_statement_with_a_failed_rollback_quarantines(db_path):
    store, proxy = _failing(db_path)
    proxy.fail_statement, proxy.fail_rollback = INSERT, True
    with pytest.raises(CreateNotApplied):
        store.create("c", "x", {"v": 1})
    assert proxy.closed
    _quarantined(store)
    store.reopen()
    assert store.get("c", "x") is None and durable_ids(db_path, "c") == set()   # commit was never attempted


@pytest.mark.parametrize("rollback_fails", [False, True], ids=["rollback ok", "rollback fails"])
@pytest.mark.parametrize("variant,durable", [("before", False), ("after", True)],
                         ids=["pre-commit", "durable-then-raised"])
def test_a3_a4_a5_a_failed_commit_is_unknown_and_always_quarantines(db_path, variant, durable, rollback_fails):
    store, proxy = _failing(db_path)
    proxy.fail_commit, proxy.fail_rollback = variant, rollback_fails
    with pytest.raises(CreateOutcomeUnknown):                       # never "not applied", whatever the rollback did
        store.create("c", "x", {"v": 1})
    assert proxy.closed
    _quarantined(store)                                             # no later write can run on that connection
    assert ("x" in durable_ids(db_path, "c")) is durable            # ground truth of the injected failure
    store.reopen()
    assert (store.get("c", "x") is not None) is durable             # the actual durable state, either way
    store.set("other", "u", {"v": 2})                               # the NEW connection carries no pending work
    assert ("x" in durable_ids(db_path, "c")) is durable and durable_ids(db_path, "other") == {"u"}


def test_a6_a_transaction_left_open_after_rollback_quarantines(db_path):
    store, proxy = _failing(db_path)
    proxy.fail_statement, proxy.lie_in_transaction = INSERT, True
    with pytest.raises(CreateNotApplied):
        store.create("c", "x", {"v": 1})
    assert proxy.closed
    _quarantined(store)


@pytest.mark.parametrize("op", ["set", "update", "delete"])
def test_a7_set_update_delete_follow_the_same_policy(db_path, op):
    store, proxy = _failing(db_path)
    store.create("c", "z", {"v": 1})
    statements = {"set": "INSERT OR REPLACE", "update": "UPDATE docs", "delete": "DELETE FROM docs"}
    run = {"set": lambda: store.set("c", "z", {"v": 9}), "update": lambda: store.update("c", "z", {"v": 9}),
           "delete": lambda: store.delete("c", "z")}[op]
    proxy.fail_statement = statements[op]
    with pytest.raises(StoreWriteNotApplied):
        run()
    assert not proxy.closed and store.get("c", "z")["v"] == 1       # not applied, still usable
    proxy.fail_commit = "before"
    with pytest.raises(StoreWriteOutcomeUnknown):
        run()
    assert proxy.closed
    _quarantined(store)
    store.reopen()
    assert store.get("c", "z")["v"] == 1                             # the pending change was never committed


def test_a8_an_in_memory_store_cannot_be_reopened():
    store, proxy = _failing(":memory:")
    proxy.fail_commit = "before"
    with pytest.raises(CreateOutcomeUnknown):
        store.create("c", "x", {"v": 1})
    with pytest.raises(StoreUnavailable, match="cannot be reopened"):
        store.reopen()
    _quarantined(store)


def test_a9_store_unavailable_never_touches_a_connection(db_path):
    store, proxy = _failing(db_path)
    proxy.fail_commit = "before"
    with pytest.raises(CreateOutcomeUnknown):
        store.create("c", "x", {"v": 1})

    class Untouchable:
        def __getattr__(self, name):
            raise AssertionError(f"the quarantined store touched its connection ({name})")
    store._db = Untouchable()
    _quarantined(store)                                             # refused before any connection access


def test_a10_successful_operations_are_unchanged(db_path):
    store = SqliteStore(db_path)
    assert store.create("c", "x", {"v": 1}) == {"v": 1, "id": "x"}
    with pytest.raises(AlreadyExists):
        store.create("c", "x", {"v": 2})
    store.set("c", "y", {"v": 2})
    assert store.update("c", "y", {"w": 3}) == {"v": 2, "w": 3, "id": "y"}
    store.delete("c", "y")
    assert [d["id"] for d in store.query("c")] == ["x"] and not store._db.in_transaction
    store.reopen()                                                  # not quarantined: a no-op
    assert store.get("c", "x")["v"] == 1 and durable_ids(db_path, "c") == {"x"}


def test_a1b_a_statement_that_ran_then_failed_is_rolled_back_before_any_later_commit(db_path):
    """Worst case: the statement's work is pending when the error is raised. The rollback discards it, so a later
    unrelated write on the (still usable) connection cannot commit it."""
    store, proxy = _failing(db_path)
    proxy.fail_statement_after = INSERT
    with pytest.raises(CreateNotApplied):
        store.create("c", "x", {"v": 1})
    assert not proxy.closed and not proxy.real.in_transaction
    store.set("other", "u", {"v": 2})
    assert durable_ids(db_path, "c") == set() and durable_ids(db_path, "other") == {"u"}
