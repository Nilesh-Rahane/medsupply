"""MongoDB repository for idempotency_records preventing duplicate retries."""

from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Optional

from app.core.exceptions import ConflictError
from app.repositories.base import BaseRepository, prepare_document


def hash_request_payload(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 fingerprint of an idempotent request payload."""
    canonical = json.dumps(prepare_document(payload), sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyRepository(BaseRepository):
    collection_name = "idempotency_records"

    def check_existing(
        self,
        operation: str,
        idempotency_key: str,
        entity_id: str,
        request_hash: str,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Look up an existing idempotency record.

        - If found with matching entity_id & request_hash and status=='completed', returns cached response.
        - If found with different entity_id or request_hash, raises ConflictError (409).
        """
        existing = self.find_one(
            {"operation": operation, "idempotency_key": idempotency_key},
            session=session,
        )
        if not existing:
            return None

        if existing.get("entity_id") != entity_id or existing.get("request_hash") != request_hash:
            raise ConflictError(
                f"Idempotency key '{idempotency_key}' was already used for a different request or entity.",
                code="IDEMPOTENCY_CONFLICT",
            )
        if existing.get("status") != "completed":
            raise ConflictError(
                f"Operation '{operation}' with idempotency key '{idempotency_key}' is already in progress.",
                code="IDEMPOTENCY_IN_PROGRESS",
            )
        return existing.get("response_payload")

    def save_completed(
        self,
        operation: str,
        idempotency_key: str,
        entity_id: str,
        request_hash: str,
        response_payload: dict[str, Any],
        session: Optional[Any] = None,
    ) -> dict[str, Any]:
        """Persist completed idempotency result inside the same transaction."""
        now = datetime.now(timezone.utc)
        return self.upsert_by_key(
            {"operation": operation, "idempotency_key": idempotency_key},
            {
                "operation": operation,
                "idempotency_key": idempotency_key,
                "entity_id": entity_id,
                "request_hash": request_hash,
                "status": "completed",
                "response_payload": response_payload,
                "completed_at": now,
            },
            set_on_insert={"created_at": now},
            session=session,
        )
