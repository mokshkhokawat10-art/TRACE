"""Structured logging.

Every TRACE log record carries an ``event`` name plus flat key/value context.
Records are rendered as JSON lines by default (``TRACE_LOG_FORMAT=json``), or
as ``key=value`` text for local reading (``TRACE_LOG_FORMAT=text``).

Never pass file contents to these helpers. Log paths, counts and reasons only.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, TextIO

from app.core.config import Settings

ROOT_LOGGER_NAME = "trace"

# Attributes every LogRecord has. Extra fields with these names would clash.
_RESERVED_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "message",
    "asctime",
}


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    return {
        key: value
        for key, value in record.__dict__.items()
        if key not in _RESERVED_ATTRS and not key.startswith("_")
    }


def _timestamp(record: logging.LogRecord) -> str:
    return datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
        timespec="milliseconds"
    )


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _timestamp(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(_extra_fields(record))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class KeyValueFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        parts = [_timestamp(record), record.levelname.ljust(7), record.name, record.getMessage()]
        parts.extend(f"{key}={value!r}" for key, value in _extra_fields(record).items())
        line = " ".join(parts)
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


class _CurrentStderrHandler(logging.StreamHandler):
    """Writes to whatever ``sys.stderr`` is at emit time (test runners and reloaders replace it)."""

    @property
    def stream(self) -> TextIO:
        return sys.stderr

    @stream.setter
    def stream(self, _value: TextIO) -> None:
        pass


def configure_logging(settings: Settings) -> None:
    """Configure the ``trace`` logger hierarchy. Calling it again is safe."""
    logger = logging.getLogger(ROOT_LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    handler = _CurrentStderrHandler()
    handler.setFormatter(JsonFormatter() if settings.log_format == "json" else KeyValueFormatter())
    logger.addHandler(handler)
    logger.setLevel(settings.log_level)
    # Keep TRACE records out of the root logger, so a host process that also
    # configures root logging does not print them twice.
    logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a logger under the ``trace`` namespace, e.g. ``trace.scanner``."""
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")


def log_event(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Emit a structured event. Field names that clash with LogRecord attributes are prefixed."""
    if not logger.isEnabledFor(level):
        return
    extra = {"event": event}
    for key, value in fields.items():
        extra[f"ctx_{key}" if key in _RESERVED_ATTRS else key] = value
    logger.log(level, event, extra=extra)
