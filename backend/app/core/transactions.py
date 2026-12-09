"""MongoDB multi-document transaction coordinator with safe fail-closed behavior."""

import logging
from typing import Any, Callable, Optional, TypeVar
from pymongo.database import Database
from pymongo.errors import OperationFailure, PyMongoError

from app.core.exceptions import TransactionUnsupportedError

logger = logging.getLogger(__name__)
T = TypeVar("T")


def run_in_transaction(db: Database, operation: Callable[[Optional[Any]], T]) -> T:
    """
    Execute a multi-document workflow step inside a MongoDB transaction when supported.

    - Real MongoDB replica sets / Atlas: runs inside `client.start_session()` + `session.start_transaction()`.
    - Standalone MongoDB without replica set: fails safely with `TransactionUnsupportedError`
      rather than silently performing non-atomic multi-document mutations.
    - Test doubles providing `start_session()` (such as FakeDatabase in unit tests): executes
      with the fake session so rollback behavior can be verified cleanly.
    """
    client = getattr(db, "client", None)
    if client is None or not hasattr(client, "start_session"):
        raise TransactionUnsupportedError(
            "Database handle does not provide transaction sessions."
        )

    # Check real MongoClient topology for replica-set / mongos transaction capability
    if hasattr(client, "admin"):
        try:
            hello = client.admin.command("hello")
            is_tx_capable = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
            if not is_tx_capable:
                raise TransactionUnsupportedError(
                    "Connected MongoDB instance is standalone without replica-set transaction support."
                )
        except TransactionUnsupportedError:
            raise
        except PyMongoError as exc:
            logger.error("Failed to verify MongoDB transaction capability: %s", exc)
            raise TransactionUnsupportedError("Unable to verify MongoDB transaction support.") from exc

    with client.start_session() as session:
        try:
            with session.start_transaction():
                return operation(session)
        except OperationFailure as exc:
            if "Transaction numbers are only allowed on a replica set" in str(exc):
                raise TransactionUnsupportedError(str(exc)) from exc
            raise
