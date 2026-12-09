"""Shared pytest fixtures with an in-memory MongoDB double supporting aggregations and transaction rollback."""

from copy import deepcopy
from typing import Any, Optional
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo import DESCENDING, ReturnDocument, UpdateOne
import pytest

from app.core.database import db_manager
from app.core.rate_limiter import reset_rate_limiter_cache
from app.core.revocation import reset_dev_revocation_store
from app.main import create_app


def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(doc, sub) for sub in expected):
                return False
            continue
        if isinstance(expected, dict) and "$exists" in expected:
            exists = key in doc
            if exists != bool(expected["$exists"]):
                return False
            remaining = {k: v for k, v in expected.items() if k != "$exists"}
            if not remaining:
                continue
            expected = remaining
        if key not in doc:
            return False
        actual = doc[key]
        if isinstance(expected, dict):
            for op, bound in expected.items():
                if op == "$gte" and not (actual >= bound):
                    return False
                if op == "$lte" and not (actual <= bound):
                    return False
                if op == "$gt" and not (actual > bound):
                    return False
                if op == "$lt" and not (actual < bound):
                    return False
                if op == "$in" and actual not in bound:
                    return False
                if op == "$ne" and actual == bound:
                    return False
        elif actual != expected:
            return False
    return True


def _resolve_field(doc: dict[str, Any], expr: str) -> Any:
    field = expr[1:] if expr.startswith("$") else expr
    return doc.get(field)


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, key_or_list: list[tuple[str, int]]) -> "FakeCursor":
        for field, direction in reversed(key_or_list):
            reverse = direction == DESCENDING
            self._docs.sort(
                key=lambda d: (
                    0 if isinstance(d.get(field), (int, float)) else 1,
                    d.get(field) if isinstance(d.get(field), (int, float)) else str(d.get(field, "")),
                ),
                reverse=reverse,
            )
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._docs = self._docs[count:]
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._docs = self._docs[:count]
        return self

    def __iter__(self):
        return iter(self._docs)


class FakeInsertResult:
    def __init__(self, inserted_id: ObjectId) -> None:
        self.inserted_id = inserted_id


class FakeCollection:
    def __init__(self) -> None:
        self._docs: list[dict[str, Any]] = []
        self._indexes: list[Any] = []
        self._key_index: dict[tuple[tuple[str, Any], ...], int] = {}

    def create_index(self, keys: Any, **kwargs: Any) -> str:
        self._indexes.append((keys, kwargs))
        return "mock_index"

    def count_documents(self, query: Optional[dict[str, Any]] = None, **_kwargs: Any) -> int:
        q = query or {}
        if not q:
            return len(self._docs)
        return sum(1 for doc in self._docs if _matches(doc, q))

    def find_one(self, query: Optional[dict[str, Any]] = None, **_kwargs: Any) -> Optional[dict[str, Any]]:
        q = query or {}
        for doc in self._docs:
            if _matches(doc, q):
                return deepcopy(doc)
        return None

    def find(self, query: Optional[dict[str, Any]] = None, **_kwargs: Any) -> FakeCursor:
        q = query or {}
        matched = [deepcopy(doc) for doc in self._docs if _matches(doc, q)]
        return FakeCursor(matched)

    def insert_one(self, doc: dict[str, Any], **_kwargs: Any) -> FakeInsertResult:
        stored = deepcopy(doc)
        if "_id" not in stored:
            stored["_id"] = ObjectId()
        self._docs.append(stored)
        return FakeInsertResult(stored["_id"])

    def find_one_and_update(
        self,
        filter_query: dict[str, Any],
        update: dict[str, Any],
        upsert: bool = False,
        return_document: Any = ReturnDocument.AFTER,
        **_kwargs: Any,
    ) -> Optional[dict[str, Any]]:
        is_eq_filter = all(not isinstance(v, dict) and k != "$or" for k, v in filter_query.items())
        cache_key = tuple(sorted(filter_query.items())) if is_eq_filter else None

        existing = None
        if cache_key is not None and cache_key in self._key_index:
            idx = self._key_index[cache_key]
            if idx < len(self._docs) and _matches(self._docs[idx], filter_query):
                existing = self._docs[idx]

        if existing is None:
            for idx, doc in enumerate(self._docs):
                if _matches(doc, filter_query):
                    existing = doc
                    if cache_key is not None:
                        self._key_index[cache_key] = idx
                    break

        if existing is None:
            if not upsert:
                return None
            existing = deepcopy(filter_query)
            existing["_id"] = ObjectId()
            for k, v in update.get("$setOnInsert", {}).items():
                existing[k] = deepcopy(v)
            self._docs.append(existing)
            if cache_key is not None:
                self._key_index[cache_key] = len(self._docs) - 1

        before = deepcopy(existing)
        for k, v in update.get("$set", {}).items():
            existing[k] = deepcopy(v)

        return deepcopy(existing if return_document == ReturnDocument.AFTER else before)

    def bulk_write(self, operations: list[UpdateOne], ordered: bool = False, **_kwargs: Any) -> None:
        for op in operations:
            self.find_one_and_update(
                op._filter,
                op._doc,
                upsert=op._upsert,
                return_document=ReturnDocument.AFTER,
            )

    def update_many(self, filter_query: dict[str, Any], update: dict[str, Any], **_kwargs: Any) -> int:
        modified = 0
        for doc in self._docs:
            if _matches(doc, filter_query):
                for k, v in update.get("$set", {}).items():
                    doc[k] = deepcopy(v)
                modified += 1
        return modified

    def delete_many(self, filter_query: dict[str, Any], **_kwargs: Any) -> int:
        before = len(self._docs)
        self._docs = [doc for doc in self._docs if not _matches(doc, filter_query)]
        self._key_index.clear()
        return before - len(self._docs)

    def aggregate(self, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rows = [deepcopy(d) for d in self._docs]
        for stage in pipeline:
            if "$match" in stage:
                q = stage["$match"]
                rows = [r for r in rows if _matches(r, q)]
            elif "$group" in stage:
                spec = stage["$group"]
                id_expr = spec["_id"]
                groups: dict[Any, dict[str, Any]] = {}
                for row in rows:
                    if isinstance(id_expr, dict):
                        g_key_items = tuple((k, _resolve_field(row, v)) for k, v in sorted(id_expr.items()))
                        g_id: Any = {k: v for k, v in g_key_items}
                    elif isinstance(id_expr, str):
                        g_key_items = _resolve_field(row, id_expr)
                        g_id = g_key_items
                    else:
                        g_key_items = id_expr
                        g_id = id_expr

                    if g_key_items not in groups:
                        init_doc: dict[str, Any] = {"_id": g_id}
                        for out_field in spec:
                            if out_field != "_id":
                                init_doc[out_field] = 0
                        groups[g_key_items] = init_doc

                    acc = groups[g_key_items]
                    for out_field, agg_op in spec.items():
                        if out_field == "_id":
                            continue
                        if "$sum" in agg_op:
                            val_expr = agg_op["$sum"]
                            val = val_expr if isinstance(val_expr, (int, float)) else (_resolve_field(row, val_expr) or 0)
                            acc[out_field] += val
                rows = list(groups.values())
            elif "$sort" in stage:
                for field, direction in reversed(list(stage["$sort"].items())):
                    rows.sort(key=lambda r: r.get(field, 0), reverse=(direction == DESCENDING))
            elif "$limit" in stage:
                rows = rows[: int(stage["$limit"])]
        return rows


class FakeTransaction:
    """In-memory transaction context manager that snapshots and rolls back on failure."""

    def __init__(self, db: "FakeDatabase") -> None:
        self._db = db
        self._snapshot: Optional[dict[str, list[dict[str, Any]]]] = None

    def __enter__(self) -> "FakeTransaction":
        self._snapshot = {
            name: deepcopy(col._docs)
            for name, col in self._db._collections.items()
        }
        return self

    def __exit__(self, exc_type: Any, _exc: Any, _tb: Any) -> bool:
        if exc_type is not None and self._snapshot is not None:
            for name, col in self._db._collections.items():
                if name in self._snapshot:
                    col._docs = self._snapshot[name]
                else:
                    col._docs = []
                col._key_index.clear()
        return False


class FakeSession:
    def __init__(self, db: "FakeDatabase") -> None:
        self._db = db

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> bool:
        return False

    def start_transaction(self) -> FakeTransaction:
        return FakeTransaction(self._db)


class FakeClient:
    def __init__(self, db: "FakeDatabase") -> None:
        self._db = db

    def start_session(self) -> FakeSession:
        return FakeSession(self._db)


class FakeDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, FakeCollection] = {}
        self.client = FakeClient(self)

    def __getitem__(self, name: str) -> FakeCollection:
        if name not in self._collections:
            self._collections[name] = FakeCollection()
        return self._collections[name]

    def __getattr__(self, name: str) -> FakeCollection:
        return self[name]

    def command(self, cmd: str) -> dict[str, int]:
        if cmd == "ping":
            return {"ok": 1}
        raise ValueError(f"Unsupported fake command: {cmd}")


@pytest.fixture()
def fake_db() -> FakeDatabase:
    return FakeDatabase()


@pytest.fixture()
def api_client(fake_db: FakeDatabase, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    reset_rate_limiter_cache()
    reset_dev_revocation_store()
    monkeypatch.setattr(db_manager, "get_db", lambda: fake_db)
    monkeypatch.setattr(db_manager, "ping", lambda: True)
    monkeypatch.setattr(db_manager, "ensure_indexes", lambda: None)
    monkeypatch.setattr(db_manager, "close", lambda: None)
    app = create_app()
    with TestClient(app) as client:
        yield client
    reset_rate_limiter_cache()
    reset_dev_revocation_store()
