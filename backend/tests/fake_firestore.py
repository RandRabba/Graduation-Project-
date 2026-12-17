"""A tiny in-memory stand-in for the Firestore client.

It supports only what the backend uses: collection/document paths, get, set,
create, update, delete, stream, ``where(filter=FieldFilter(...))`` (``>=``, ``<``
and ``==``), ``order_by``, ``limit``, ``document()`` with no id (a new random id), a
transaction with get/update/delete, and a batch of sets.
Everything runs in one thread, so a "transaction" is just the calls in order.
"""

import uuid
from datetime import datetime, timezone

from google.api_core.exceptions import AlreadyExists, NotFound
from google.cloud import firestore


def _resolve(data):
    return {
        k: (datetime.now(timezone.utc) if v is firestore.SERVER_TIMESTAMP else v)
        for k, v in data.items()
    }


class FakeSnapshot:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class FakeDocument:
    def __init__(self, store, path):
        self._store = store
        self._path = path  # (collection, id, collection, id, ...)

    @property
    def id(self):
        return self._path[-1]

    def get(self, transaction=None):
        return FakeSnapshot(self._path[-1], self._store.get(self._path))

    def set(self, data, merge=False):
        new = _resolve(data)
        self._store[self._path] = {**self._store.get(self._path, {}), **new} if merge else new

    def create(self, data):
        if self._path in self._store:
            raise AlreadyExists("document already exists")
        self._store[self._path] = _resolve(data)

    def update(self, data):
        if self._path not in self._store:
            raise NotFound("no document to update")
        self._store[self._path] = {**self._store[self._path], **_resolve(data)}

    def delete(self):
        self._store.pop(self._path, None)

    def collection(self, name):
        return FakeQuery(self._store, self._path + (name,))


class FakeQuery:
    def __init__(self, store, path, filters=(), order=None, size=None):
        self._store = store
        self._path = path
        self._filters = tuple(filters)
        self._order = order
        self._size = size

    def document(self, doc_id=None):
        return FakeDocument(self._store, self._path + (doc_id or uuid.uuid4().hex,))

    def where(self, *, filter):
        return FakeQuery(self._store, self._path, self._filters + (filter,), self._order, self._size)

    def order_by(self, field, direction="ASCENDING"):
        return FakeQuery(self._store, self._path, self._filters, (field, direction), self._size)

    def limit(self, size):
        return FakeQuery(self._store, self._path, self._filters, self._order, size)

    def stream(self):
        n = len(self._path)
        rows = [
            (path[-1], data)
            for path, data in self._store.items()
            if len(path) == n + 1 and path[:n] == self._path
        ]
        for f in self._filters:
            assert f.op_string in (">=", "==", "<"), "the fake only knows >=, < and =="
            if f.op_string == "==":
                rows = [r for r in rows if r[1].get(f.field_path) == f.value]
            elif f.op_string == "<":
                rows = [r for r in rows if r[1].get(f.field_path) is not None and r[1][f.field_path] < f.value]
            else:
                rows = [r for r in rows if r[1].get(f.field_path) is not None and r[1][f.field_path] >= f.value]
        if self._order:
            field, direction = self._order
            rows = [r for r in rows if field in r[1]]  # like Firestore: ordering drops documents without the field
            rows.sort(key=lambda r: r[1][field], reverse=direction == "DESCENDING")
        if self._size is not None:
            rows = rows[: self._size]
        return iter(FakeSnapshot(i, d) for i, d in rows)


class FakeTransaction:
    def update(self, ref, data):
        ref.update(data)

    def delete(self, ref):
        ref.delete()


class FakeBatch:
    def __init__(self):
        self._writes = []

    def set(self, ref, data, merge=False):
        self._writes.append((ref, data, merge))

    def commit(self):
        for ref, data, merge in self._writes:
            ref.set(data, merge=merge)
        self._writes = []


class FakeFirestore:
    def __init__(self):
        self._store = {}

    def batch(self):
        return FakeBatch()

    def transaction(self):
        return FakeTransaction()

    def collection(self, name):
        return FakeQuery(self._store, (name,))

    def put(self, *path_and_data):
        """put('users', 'u1', {...}) stores one document (a test helper)."""
        *path, data = path_and_data
        self._store[tuple(path)] = data
