"""Document storage.

Firestore in production, SQLite for local development and tests. Both expose the same
small API (collections of JSON documents) so the routers never touch a database client.
Every returned document includes its `id`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from functools import lru_cache
from typing import Any, Iterable, Protocol

from .config import get_settings

Filter = tuple[str, str, Any]
_OPS = {"==": "=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
_FIELD = re.compile(r"^[a-z_]+$")


class AlreadyExists(Exception):
    pass


class NotFound(Exception):
    pass


# Write-failure outcomes (GMP Step 5a). Each describes ONLY the attempt that raised it - never an earlier attempt.
class StoreError(Exception):
    """Base of the adapter's write-outcome and availability errors."""


class StoreUnavailable(StoreError):
    """The store is quarantined: this operation was refused before touching any connection (this attempt was not
    made). It says nothing about the outcome of an earlier, uncertain write. Recover with SqliteStore.reopen()."""


class CreateNotApplied(StoreError):
    """create(): the statement failed before any commit was attempted - this attempt inserted nothing."""


class CreateOutcomeUnknown(StoreError):
    """create(): commit() failed. Whether the insert reached durable storage is NOT known (some errors are reported
    after the commit point); the connection is quarantined. Never treat this as 'not applied'."""


class StoreWriteNotApplied(StoreError):
    """set() / update() / delete(): the statement failed before any commit was attempted - this attempt changed
    nothing."""


class StoreReadFailed(StoreError):
    """get() / query(): the read could not be completed (e.g. Firestore unreachable). Nothing was changed."""


class StoreWriteOutcomeUnknown(StoreError):
    """set() / update() / delete(): commit() failed; the outcome is NOT known; the connection is quarantined."""


class Store(Protocol):
    def get(self, coll: str, doc_id: str) -> dict | None: ...

    def create(self, coll: str, doc_id: str, data: dict) -> dict:
        """Insert; raises AlreadyExists if the id is taken (atomic)."""
        ...

    def set(self, coll: str, doc_id: str, data: dict) -> dict: ...

    def update(self, coll: str, doc_id: str, fields: dict) -> dict:
        """Merge fields into an existing document; raises NotFound."""
        ...

    def delete(self, coll: str, doc_id: str) -> None: ...

    def query(
        self,
        coll: str,
        where: Iterable[Filter] = (),
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]: ...


class SqliteStore:
    """One shared connection; every operation is one statement + commit under one lock, so at any failure the only
    pending work on the connection is that operation's own statement.

    Failure policy (GMP Step 5a):
    * a STATEMENT fails (anything but IntegrityError) before commit: roll back; if the rollback succeeds and no
      transaction is left open, the connection stays usable; otherwise it is quarantined. Not applied either way
      (commit was never attempted).
    * COMMIT fails: roll back (to discard pending work), then ALWAYS quarantine. The outcome is unknown.
    * quarantined: every operation raises StoreUnavailable before touching a connection; recovery is an explicit
      reopen() (a new connection carries no pending work; an in-memory database cannot be reopened).
    Successful operations are unchanged."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._quarantined = False
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS docs ("
                "coll TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (coll, id))"
            )
            self._db.commit()

    # ---- failure handling (all called with self._lock held)
    def _require_usable(self) -> None:
        if self._quarantined:
            raise StoreUnavailable("the store is quarantined after an uncertain write; call reopen()")

    def _quarantine(self) -> None:
        self._quarantined = True
        try:
            self._db.close()                      # closing discards uncommitted work; it can never commit again
        except Exception:                         # noqa: BLE001 - the connection is abandoned either way
            pass

    def _after_statement_failure(self) -> None:
        try:
            self._db.rollback()
            clean = not self._db.in_transaction
        except Exception:                         # noqa: BLE001
            clean = False
        if not clean:
            self._quarantine()

    def _commit_or_quarantine(self, unknown: type[StoreError], what: str) -> None:
        try:
            self._db.commit()
        except Exception as e:                    # noqa: BLE001 - every commit failure is an unknown outcome
            try:
                self._db.rollback()               # discard pending work before abandoning the connection
            except Exception:                     # noqa: BLE001
                pass
            self._quarantine()
            raise unknown(f"{what}: commit failed, outcome unknown; the store is quarantined") from e

    def _statement(self, run, not_applied: type[StoreError], what: str):
        try:
            return run()
        except (sqlite3.IntegrityError, NotFound):
            raise
        except Exception as e:                    # noqa: BLE001
            self._after_statement_failure()
            raise not_applied(f"{what}: the statement failed before any commit; nothing was applied") from e

    def reopen(self) -> None:
        """Explicit recovery from quarantine: a NEW connection (no pending work). Refused for in-memory databases."""
        with self._lock:
            if not self._quarantined:
                return
            if self._path == ":memory:" or "mode=memory" in self._path:
                raise StoreUnavailable("an in-memory database cannot be reopened: its contents are gone")
            self._db = sqlite3.connect(self._path, check_same_thread=False)
            self._quarantined = False

    # ---- operations
    def get(self, coll, doc_id):
        with self._lock:
            self._require_usable()
            row = self._db.execute("SELECT data FROM docs WHERE coll=? AND id=?", (coll, doc_id)).fetchone()
        return json.loads(row[0]) if row else None

    def create(self, coll, doc_id, data):
        doc = {**data, "id": doc_id}
        with self._lock:
            self._require_usable()
            try:
                self._statement(lambda: self._db.execute("INSERT INTO docs VALUES (?,?,?)",
                                                         (coll, doc_id, json.dumps(doc))),
                                CreateNotApplied, f"create {coll}/{doc_id}")
            except sqlite3.IntegrityError as e:
                self._after_statement_failure()  # end the failed insert's transaction so the write lock is released
                raise AlreadyExists(f"{coll}/{doc_id}") from e
            self._commit_or_quarantine(CreateOutcomeUnknown, f"create {coll}/{doc_id}")
        return doc

    def set(self, coll, doc_id, data):
        doc = {**data, "id": doc_id}
        with self._lock:
            self._require_usable()
            self._statement(lambda: self._db.execute("INSERT OR REPLACE INTO docs VALUES (?,?,?)",
                                                     (coll, doc_id, json.dumps(doc))),
                            StoreWriteNotApplied, f"set {coll}/{doc_id}")
            self._commit_or_quarantine(StoreWriteOutcomeUnknown, f"set {coll}/{doc_id}")
        return doc

    def update(self, coll, doc_id, fields):
        with self._lock:
            self._require_usable()

            def run():
                row = self._db.execute("SELECT data FROM docs WHERE coll=? AND id=?", (coll, doc_id)).fetchone()
                if not row:
                    raise NotFound(f"{coll}/{doc_id}")
                merged = {**json.loads(row[0]), **fields, "id": doc_id}
                self._db.execute("UPDATE docs SET data=? WHERE coll=? AND id=?", (json.dumps(merged), coll, doc_id))
                return merged
            doc = self._statement(run, StoreWriteNotApplied, f"update {coll}/{doc_id}")
            self._commit_or_quarantine(StoreWriteOutcomeUnknown, f"update {coll}/{doc_id}")
        return doc

    def delete(self, coll, doc_id):
        with self._lock:
            self._require_usable()
            self._statement(lambda: self._db.execute("DELETE FROM docs WHERE coll=? AND id=?", (coll, doc_id)),
                            StoreWriteNotApplied, f"delete {coll}/{doc_id}")
            self._commit_or_quarantine(StoreWriteOutcomeUnknown, f"delete {coll}/{doc_id}")

    def query(self, coll, where=(), order_by=None, descending=False, limit=None):
        sql, args = "SELECT data FROM docs WHERE coll=?", [coll]
        for field, op, value in where:
            if not _FIELD.match(field) or op not in _OPS:
                raise ValueError(f"bad filter {field} {op}")
            sql += f" AND json_extract(data, '$.{field}') {_OPS[op]} ?"
            args.append(value)
        if order_by:
            if not _FIELD.match(order_by):
                raise ValueError(f"bad order field {order_by}")
            sql += f" ORDER BY json_extract(data, '$.{order_by}') {'DESC' if descending else 'ASC'}"
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        with self._lock:
            self._require_usable()
            rows = self._db.execute(sql, args).fetchall()
        return [json.loads(r[0]) for r in rows]


class FirestoreStore:
    """Uses the Firebase Admin SDK, so Firestore security rules can deny all client access."""

    def __init__(self, credentials_path: str, *, operation_timeout: float | None = None) -> None:
        import firebase_admin
        from firebase_admin import credentials, firestore

        try:
            app = firebase_admin.get_app()
        except ValueError:
            app = firebase_admin.initialize_app(credentials.Certificate(credentials_path))
        self._db = firestore.client(app)
        self._timeout = _checked_timeout(operation_timeout)

    # ---- optional per-operation timeouts (opt-in; default None = the SDK's own behaviour, unchanged) ----
    # With a timeout T (seconds), measured against an unreachable and a black-holed host (api-core 2.43,
    # google-cloud-firestore 2.34): every operation ends within about T.
    #   reads  (get, query): SDK retry of transient errors, but the retry window AND each attempt are capped by ONE
    #          deadline fixed when the call starts (api-core TimeToDeadlineTimeout), so retries cannot extend it.
    #   writes (create, set, update, delete): ONE attempt with deadline T and NO SDK retry. A timed-out or failed
    #          write has an UNKNOWN outcome (it may have been applied) and is reported as such - and no automatic
    #          re-send can turn our own applied write into a misleading AlreadyExists.
    def with_operation_timeout(self, seconds: float | None) -> "FirestoreStore":
        """A store on the SAME client with its own timeout (callers opt in; the shared store is unchanged)."""
        timeout = _checked_timeout(seconds)
        if timeout == self.operation_timeout:          # same configuration: the very same (immutable) store
            return self
        other = FirestoreStore.__new__(FirestoreStore)
        other._db = self._db
        other._timeout = timeout
        return other

    @property
    def operation_timeout(self) -> float | None:
        return getattr(self, "_timeout", None)

    def _read_kwargs(self) -> dict:
        t = self.operation_timeout
        if t is None:
            return {}
        from google.api_core import exceptions as gexc
        from google.api_core.retry import Retry, if_exception_type

        transient = if_exception_type(gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.ResourceExhausted,
                                      gexc.InternalServerError)
        return {"retry": Retry(predicate=transient, initial=0.1, maximum=1.0, multiplier=2.0, timeout=t),
                "timeout": t}

    def _write_kwargs(self) -> dict:
        t = self.operation_timeout
        return {} if t is None else {"retry": None, "timeout": t}

    # Firestore transport / service failures (unreachable, timeouts after the client's own retries, quota, internal
    # errors) are translated into the adapter's StoreError family, exactly like SQLite failures, so callers handle
    # them as retryable technical failures instead of crashing. A failed write's outcome is UNKNOWN (the request may
    # have reached Firestore): never treated as "not applied". AlreadyExists / NotFound keep their own meaning.
    @staticmethod
    def _service_errors():
        from google.api_core.exceptions import AlreadyExists as Conflict
        from google.api_core.exceptions import GoogleAPIError, NotFound as Missing
        return Conflict, Missing, GoogleAPIError

    def _ref(self, coll, doc_id):
        return self._db.collection(coll).document(doc_id)

    def get(self, coll, doc_id):
        _, _, service = self._service_errors()
        try:
            snap = self._ref(coll, doc_id).get(**self._read_kwargs())
        except service as e:
            raise StoreReadFailed(f"{coll}/{doc_id}: {type(e).__name__}") from e
        return {**snap.to_dict(), "id": snap.id} if snap.exists else None

    def create(self, coll, doc_id, data):
        conflict, _, service = self._service_errors()
        doc = {**data, "id": doc_id}
        try:
            self._ref(coll, doc_id).create(doc, **self._write_kwargs())
        except conflict as e:
            raise AlreadyExists(f"{coll}/{doc_id}") from e
        except service as e:
            raise CreateOutcomeUnknown(f"{coll}/{doc_id}: {type(e).__name__}") from e
        return doc

    def set(self, coll, doc_id, data):
        _, _, service = self._service_errors()
        doc = {**data, "id": doc_id}
        try:
            self._ref(coll, doc_id).set(doc, **self._write_kwargs())
        except service as e:
            raise StoreWriteOutcomeUnknown(f"{coll}/{doc_id}: {type(e).__name__}") from e
        return doc

    def update(self, coll, doc_id, fields):
        _, missing, service = self._service_errors()
        try:
            self._ref(coll, doc_id).update(fields, **self._write_kwargs())
        except missing as e:
            raise NotFound(f"{coll}/{doc_id}") from e
        except service as e:
            raise StoreWriteOutcomeUnknown(f"{coll}/{doc_id}: {type(e).__name__}") from e
        return self.get(coll, doc_id)

    def delete(self, coll, doc_id):
        _, _, service = self._service_errors()
        try:
            self._ref(coll, doc_id).delete(**self._write_kwargs())
        except service as e:
            raise StoreWriteOutcomeUnknown(f"{coll}/{doc_id}: {type(e).__name__}") from e

    def query(self, coll, where=(), order_by=None, descending=False, limit=None):
        from google.cloud.firestore_v1.base_query import FieldFilter

        _, _, service = self._service_errors()
        q = self._db.collection(coll)
        for field, op, value in where:
            q = q.where(filter=FieldFilter(field, op, value))
        if order_by:
            q = q.order_by(order_by, direction="DESCENDING" if descending else "ASCENDING")
        if limit:
            q = q.limit(limit)
        try:
            return [{**d.to_dict(), "id": d.id} for d in q.stream(**self._read_kwargs())]
        except service as e:
            raise StoreReadFailed(f"{coll}: {type(e).__name__}") from e


def _checked_timeout(seconds: float | None) -> float | None:
    if seconds is None:
        return None
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < float(seconds) <= 600:
        raise ValueError("a store operation timeout is a number of seconds in (0, 600]")
    return float(seconds)


@lru_cache
def get_store() -> Store:
    """FastAPI dependency. Tests override it with a temporary SqliteStore."""
    s = get_settings()
    if s.firebase_credentials:
        return FirestoreStore(s.firebase_credentials)
    return SqliteStore(s.sqlite_path)
