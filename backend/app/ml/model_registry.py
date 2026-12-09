"""Versioned model registry separating offline/on-demand training from fast inference."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import pickle
import threading
from typing import Any, Optional

from app.ml.config import MLConfig
from app.ml.forecasting import TrainedForecastBundle

logger = logging.getLogger(__name__)


class ModelRegistry:
    """In-memory and disk-backed versioned model artifact cache keyed by (facility_id, medicine_id)."""

    def __init__(self, artifacts_dir: Optional[Path] = None, persist_to_disk: bool = True) -> None:
        self.artifacts_dir = artifacts_dir or MLConfig().artifacts_dir
        self.persist_to_disk = persist_to_disk
        self._cache: dict[tuple[str, str], TrainedForecastBundle] = {}
        self._metadata: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _artifact_paths(self, facility_id: str, medicine_id: str) -> tuple[Path, Path]:
        safe_key = f"{facility_id}__{medicine_id}"
        return (
            self.artifacts_dir / f"{safe_key}.pkl",
            self.artifacts_dir / f"{safe_key}.meta.json",
        )

    def save(self, facility_id: str, medicine_id: str, bundle: TrainedForecastBundle) -> dict[str, Any]:
        """Cache bundle in memory and optionally persist versioned artifact to disk."""
        key = (facility_id, medicine_id)
        meta = {
            "facility_id": facility_id,
            "medicine_id": medicine_id,
            "model_name": bundle.selected_model_name,
            "model_version": bundle.model_version,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "validation_metrics": bundle.validation_metrics,
            "test_metrics": bundle.test_metrics,
            "all_model_comparison": bundle.all_model_comparison,
            "split_summary": bundle.split_summary,
            "fallback_used": bundle.fallback_used,
            "fallback_reason": bundle.fallback_reason,
        }
        with self._lock:
            self._cache[key] = bundle
            self._metadata[key] = meta

            if self.persist_to_disk:
                try:
                    self.artifacts_dir.mkdir(parents=True, exist_ok=True)
                    pkl_path, meta_path = self._artifact_paths(facility_id, medicine_id)
                    with pkl_path.open("wb") as f:
                        pickle.dump(bundle, f)
                    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
                except Exception as exc:
                    logger.warning("Failed to persist model artifact to disk for %s: %s", key, exc)
        return meta

    def get(self, facility_id: str, medicine_id: str) -> Optional[TrainedForecastBundle]:
        """Retrieve a previously trained model bundle without triggering retraining."""
        key = (facility_id, medicine_id)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
            if self.persist_to_disk:
                pkl_path, _ = self._artifact_paths(facility_id, medicine_id)
                if pkl_path.exists():
                    try:
                        with pkl_path.open("rb") as f:
                            bundle = pickle.load(f)
                        self._cache[key] = bundle
                        return bundle
                    except Exception as exc:
                        logger.warning("Failed to load model artifact %s: %s", pkl_path, exc)
        return None

    def list_metadata(self) -> list[dict[str, Any]]:
        """Return model metadata across all cached or persisted models."""
        with self._lock:
            if self._metadata:
                return list(self._metadata.values())
            if self.persist_to_disk and self.artifacts_dir.exists():
                metas: list[dict[str, Any]] = []
                for p in sorted(self.artifacts_dir.glob("*.meta.json")):
                    try:
                        metas.append(json.loads(p.read_text(encoding="utf-8")))
                    except Exception:
                        continue
                return metas
        return []

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._metadata.clear()
