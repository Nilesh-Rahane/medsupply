"""MongoDB Atlas / PyMongo connection manager and index initialization."""

import logging
import threading
from typing import Optional
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages a thread-safe PyMongo client lifecycle and idempotent index creation."""

    def __init__(self) -> None:
        self._client: Optional[MongoClient] = None
        self._db: Optional[Database] = None
        self._indexes_ensured: bool = False
        self._lock = threading.RLock()

    def connect(self) -> Database:
        """Initialize MongoClient lazily and return the configured database."""
        if self._db is not None:
            return self._db

        with self._lock:
            if self._db is not None:
                return self._db
            settings = get_settings()
            self._client = MongoClient(
                settings.mongodb_uri,
                serverSelectionTimeoutMS=10000,
                connectTimeoutMS=10000,
            )
            self._db = self._client[settings.mongodb_db_name]
            return self._db

    def ping(self) -> bool:
        """Verify live MongoDB connectivity and ensure indexes once reachable."""
        try:
            db = self.connect()
            db.command("ping")
            if not self._indexes_ensured:
                self.ensure_indexes()
            return True
        except PyMongoError as exc:
            logger.error("MongoDB ping failed: %s", exc, exc_info=True)
            return False
        except Exception as exc:
            logger.error("Unexpected error while pinging MongoDB: %s", exc, exc_info=True)
            return False

    def get_db(self) -> Database:
        """Return active database handle and ensure indexes if not yet created."""
        db = self.connect()
        if not self._indexes_ensured:
            try:
                self.ensure_indexes()
            except Exception as exc:
                logger.error("Failed to ensure MongoDB indexes: %s", exc)
                raise
        return db

    def close(self) -> None:
        """Close the MongoClient connection pool and reset state."""
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None
                self._db = None
                self._indexes_ensured = False

    def ensure_indexes(self) -> None:
        """Create required MongoDB indexes across all 9 collections after verifying connectivity."""
        with self._lock:
            if self._indexes_ensured:
                return
            db = self.connect()
            db.command("ping")

            db.facilities.create_index([("code", ASCENDING)], unique=True)
            db.facilities.create_index([("region", ASCENDING), ("type", ASCENDING)])

            db.medicines.create_index([("sku", ASCENDING)], unique=True)
            db.medicines.create_index([("category", ASCENDING), ("is_critical", ASCENDING)])

            db.inventory.create_index([("facility_id", ASCENDING), ("medicine_id", ASCENDING)], unique=True)
            db.inventory.create_index([("quantity_on_hand", ASCENDING)])

            db.expiry_batches.create_index(
                [("facility_id", ASCENDING), ("medicine_id", ASCENDING), ("batch_number", ASCENDING)],
                unique=True,
            )
            db.expiry_batches.create_index([("expiry_date", ASCENDING), ("status", ASCENDING)])
            db.expiry_batches.create_index([("inventory_id", ASCENDING)])

            db.consumption_history.create_index(
                [("facility_id", ASCENDING), ("medicine_id", ASCENDING), ("date", ASCENDING)],
                unique=True,
            )
            db.consumption_history.create_index([("date", DESCENDING)])

            db.prediction_results.create_index(
                [("facility_id", ASCENDING), ("medicine_id", ASCENDING), ("forecast_horizon_days", ASCENDING), ("run_date", DESCENDING)]
            )
            db.prediction_results.create_index(
                [("is_latest", ASCENDING), ("forecast_horizon_days", ASCENDING), ("risk_score", DESCENDING)]
            )
            db.prediction_results.create_index([("risk_level", ASCENDING)])
            db.prediction_results.create_index([("generated_at", DESCENDING)])

            db.transfer_proposals.create_index([("proposal_code", ASCENDING)], unique=True)
            db.transfer_proposals.create_index([("status", ASCENDING), ("created_at", DESCENDING)])
            db.transfer_proposals.create_index([("run_id", ASCENDING)])
            db.transfer_proposals.create_index([("source_facility_id", ASCENDING), ("status", ASCENDING)])
            db.transfer_proposals.create_index([("target_facility_id", ASCENDING), ("status", ASCENDING)])

            db.procurement_orders.create_index([("po_number", ASCENDING)], unique=True)
            db.procurement_orders.create_index([("purchase_order_reference", ASCENDING)], unique=True, sparse=True)
            db.procurement_orders.create_index([("run_id", ASCENDING)])
            db.procurement_orders.create_index(
                [("status", ASCENDING), ("facility_id", ASCENDING), ("medicine_id", ASCENDING)]
            )

            db.transfer_executions.create_index([("execution_reference", ASCENDING)], unique=True)
            db.transfer_executions.create_index([("transfer_id", ASCENDING)])
            db.transfer_executions.create_index([("status", ASCENDING), ("created_at", DESCENDING)])

            db.workflow_audit_logs.create_index([("entity_type", ASCENDING), ("entity_id", ASCENDING), ("timestamp", DESCENDING)])
            db.workflow_audit_logs.create_index([("idempotency_key", ASCENDING)])

            db.inventory_movements.create_index([("facility_id", ASCENDING), ("medicine_id", ASCENDING), ("created_at", DESCENDING)])
            db.inventory_movements.create_index([("entity_type", ASCENDING), ("entity_id", ASCENDING)])
            db.inventory_movements.create_index([("execution_reference", ASCENDING)])
            db.inventory_movements.create_index([("movement_type", ASCENDING), ("created_at", DESCENDING)])
            db.inventory_movements.create_index([("batch_id", ASCENDING)])

            db.idempotency_records.create_index([("operation", ASCENDING), ("idempotency_key", ASCENDING)], unique=True)
            db.idempotency_records.create_index([("created_at", DESCENDING)])

            db.audit_logs.create_index([("timestamp", DESCENDING)])
            db.audit_logs.create_index([("entity_type", ASCENDING), ("entity_id", ASCENDING)])
            db.audit_logs.create_index([("action", ASCENDING)])

            db.rag_documents.create_index([("doc_id", ASCENDING)], unique=True)
            db.rag_documents.create_index([("content_hash", ASCENDING)])

            db.rag_chunks.create_index([("chunk_id", ASCENDING)], unique=True)
            db.rag_chunks.create_index([("doc_id", ASCENDING), ("is_active", ASCENDING)])
            db.rag_chunks.create_index([("doc_name", ASCENDING), ("is_active", ASCENDING)])
            db.rag_chunks.create_index([("facility_scope", ASCENDING), ("is_active", ASCENDING)])

            db.users.create_index([("username", ASCENDING)], unique=True)
            db.users.create_index([("email", ASCENDING)], unique=True)

            self._indexes_ensured = True
            logger.info("MongoDB indexes ensured across all MedSupply and RAG collections.")


db_manager = DatabaseManager()
