"""Append-only JSONL audit log for tool calls.

Records what the agent asked the connector to do, with which parameters, how
long it took, and the outcome. Tokens and secrets never enter the log; sensitive
keys and free-text customer queries are redacted by default.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_SECRET_KEYS = frozenset({"authorization", "token", "access_token", "refresh_token", "secret", "client_secret", "password"})
_PII_QUERY_TOOLS = frozenset({"orders_search_sales_orders"})


def _redact_params(tool: str, params: dict[str, Any], *, redact_pii: bool) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in params.items():
        if key.casefold() in _SECRET_KEYS:
            clean[key] = "[redacted]"
        elif redact_pii and tool in _PII_QUERY_TOOLS and key == "query" and isinstance(value, str):
            digest = hashlib.sha256(value.strip().casefold().encode("utf-8")).hexdigest()[:8]
            clean[key] = f"[redacted sha256:{digest} len:{len(value)}]"
        else:
            clean[key] = value
    return clean


class AuditLogger:
    """Writes one JSON object per tool call, one line each."""

    def __init__(
        self,
        path: str | Path,
        *,
        redact_pii: bool = True,
        emit_stdout: bool = False,
    ) -> None:
        self._path = Path(path)
        self._redact_pii = redact_pii
        self._emit_stdout = emit_stdout
        self._lock = asyncio.Lock()

    async def record(
        self,
        *,
        tool: str,
        params: dict[str, Any],
        status: str,
        duration_ms: float,
        error: str | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "tool": tool,
            "params": _redact_params(tool, params, redact_pii=self._redact_pii),
            "status": status,
            "duration_ms": round(duration_ms, 1),
        }
        if error:
            entry["error"] = error[:300]
        line = json.dumps(entry, ensure_ascii=False)
        if self._emit_stdout:
            # Structured line captured by CloudWatch Logs on Lambda (ephemeral disk).
            print(f"AUDIT {line}", flush=True)
        async with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                # Tiny synchronous append; blocking the loop for microseconds
                # is cheaper than fanning out to a thread for each line.
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                logger.warning("audit log write failed for %s", self._path, exc_info=True)
