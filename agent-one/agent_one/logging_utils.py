"""Rotating diagnostic logging + structured JSONL event logs with secret redaction."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
from typing import Any

_REDACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(sb_secret_|sb_publishable_)[A-Za-z0-9._\-]+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"(token=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"(https?://[^\s\"']+/storage/v1/object/sign/[^\s\"'?]+)\?[^\s\"']+",
            re.IGNORECASE,
        ),
        r"\1?[REDACTED_SIGNED_QUERY]",
    ),
    (
        re.compile(
            r"(eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})"
        ),
        "[REDACTED_JWT]",
    ),
]


def redact_sensitive_text(text: str) -> str:
    """Strips bearer tokens, API keys, JWTs, and signed storage query strings."""
    sanitized = text
    for pattern, replacement in _REDACT_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = redact_sensitive_text(rendered)
            record.args = ()
        except Exception:
            pass
        return True


def record_structured_event(
    log_dir: Path,
    event: str,
    level: str = "INFO",
    **fields: Any,
) -> None:
    """Appends one redacted JSONL event record to logs/agent_events.jsonl."""
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        entry: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": level.upper(),
            "event": event,
        }
        for key, value in fields.items():
            if isinstance(value, str):
                entry[key] = redact_sensitive_text(value)
            else:
                entry[key] = value
        events_file = log_dir / "agent_events.jsonl"
        with events_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, default=str) + "\n")
    except Exception:
        pass


def configure_logging(log_dir: Path, level: int = logging.INFO) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "agent_one.log"

    logger = logging.getLogger("agent_one")
    logger.setLevel(level)
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = RedactingFilter()

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.addFilter(redactor)
    logger.addHandler(console_handler)

    return logger
