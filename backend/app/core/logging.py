"""Structured JSON logging with request IDs and redaction of secrets."""

from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Values of these keys are never written to logs.
_SECRET_KEYS = {"password", "token", "cookie", "authorization", "code", "passport", "secret", "csrf"}
# Anything that looks like a passport code or a team code (stand tokens are public).
_SECRET_PATTERNS = [re.compile(r"\bMD-[A-Z0-9]{5,}\b"), re.compile(r"\bEQ-[A-Za-z0-9]{6,}\b")]


def redact(text: str) -> str:
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[redacted]", text)
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        rid = request_id_var.get()
        if rid:
            out["request_id"] = rid
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                out[k] = "[redacted]" if k.lower() in _SECRET_KEYS else (redact(v) if isinstance(v, str) else v)
        if record.exc_info:
            out["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(out, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # uvicorn's access log prints raw paths; ours (redacted) replaces it.
    logging.getLogger("uvicorn.access").disabled = True
