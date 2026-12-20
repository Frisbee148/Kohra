"""Structured JSON logs with correlation IDs and no guest details."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

logger = logging.getLogger("kohra")

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

# Only these may be logged. Messages, names and actors are absent on purpose: they carry personal data.
_ALLOWED_FIELDS = frozenset(
    {
        "eventId", "proposalId", "stateVersion", "status", "solverStatus", "valid", "outcome", "tool",
        "sequence", "durationMs", "errorType", "errorCode", "method", "path", "httpStatus", "receiveCount",
        "action", "principal", "mode", "reason", "queueDepth", "guestCount",
    }
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<![\w-])\+?\d[\d\s-]{8,14}\d(?![\w-])")


def redact(text: str) -> str:
    """Mask contact details in free text that did not originate from log_event (library logs)."""
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "service": "kohra-agent-service",
            "logger": record.name,
            "event": redact(record.getMessage()),
        }
        if correlation_id.get():
            entry["correlationId"] = correlation_id.get()
        entry.update(getattr(record, "kohra_fields", {}))
        if record.exc_info and record.exc_info[0]:
            # The exception text itself may quote a guest message
            entry["errorType"] = record.exc_info[0].__name__
        return json.dumps(entry, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    logger.setLevel(level)


def log_event(event: str, level: int = logging.INFO, **fields: Any) -> None:
    unexpected = fields.keys() - _ALLOWED_FIELDS
    if unexpected:
        raise ValueError(f"Not approved for logging: {sorted(unexpected)}")
    logger.log(level, event, extra={"kohra_fields": {k: v for k, v in fields.items() if v is not None}})
