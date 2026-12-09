"""Structured logging setup for MedSupply that preserves existing Uvicorn handlers."""

import json
import logging
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """Format log records as structured JSON lines."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "extra_data") and isinstance(record.extra_data, dict):
            payload.update(record.extra_data)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> None:
    """Configure application logging without overwriting Uvicorn handlers."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(level.upper())

    if not any(isinstance(h.formatter, JsonFormatter) for h in app_logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        app_logger.addHandler(handler)

    # Prevent duplicate emission when Uvicorn attaches root/uvicorn handlers,
    # while leaving Uvicorn's own loggers untouched.
    app_logger.propagate = False
