"""LoomKart ops console: FastAPI backend serving the UI and streaming agent runs.

Supports two runtimes over the same six read-only tools:
  - Local (default): spawns the MCP server over stdio.
  - Hosted Lambda (`ZOHO_TOOL_MODE=inprocess`): calls ToolService in-process
    with SSM SecureString credentials and a DynamoDB daily/IP quota guard so
    random traffic cannot burn Bedrock credits or Zoho's daily API limit.

    .venv/Scripts/python -m uvicorn console.backend:app --port 8630
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from agent.runner import build_inprocess_tools, make_agent, resolve_model_id, start_mcp_client

from console.events import map_stream_event, sse_frame
from console.quota import QuotaGuard
from zoho_inventory_mcp.config import get_settings
from zoho_inventory_mcp.errors import ZohoError

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_MESSAGE_CHARS = int(os.environ.get("MAX_MESSAGE_CHARS", "280"))

_tools: list | None = None
_mcp_client: Any = None
_init_lock = asyncio.Lock()
_gate = asyncio.Semaphore(1)
_quota = QuotaGuard(
    table_name=os.environ.get("QUOTA_TABLE_NAME", ""),
    daily_limit=int(os.environ.get("MAX_DAILY_REQUESTS", "40")),
    ip_hourly_limit=int(os.environ.get("MAX_IP_HOURLY_REQUESTS", "10")),
    region=os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-south-1",
)


def _init_tools() -> list:
    global _tools, _mcp_client
    if _tools is not None:
        return _tools
    settings = get_settings()
    if settings.zoho_tool_mode == "inprocess":
        _tools = build_inprocess_tools()
        logger.info("console backend ready in inprocess mode with %d tools", len(_tools))
    else:
        _mcp_client = start_mcp_client()
        _tools = _mcp_client.list_tools_sync()
        logger.info("console backend ready in stdio mode with %d tools", len(_tools))
    return _tools


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize tools once for the lifetime of the backend process."""
    try:
        async with _init_lock:
            _init_tools()
    except Exception:
        logger.exception("startup initialization failed; retrying lazily on first request")
    yield
    if _mcp_client is not None:
        _mcp_client.stop(None, None, None)


class ChatRequest(BaseModel):
    message: str


app = FastAPI(title="LoomKart Ops Console", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
    )
    return response


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> Response:
    return Response(status_code=204)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "model": resolve_model_id(),
        "dc": settings.zoho_dc,
        "mode": settings.zoho_tool_mode,
        "configured": settings.is_configured,
        "max_message_chars": MAX_MESSAGE_CHARS,
    }


@app.post("/api/chat")
async def chat(request: Request, payload: ChatRequest) -> StreamingResponse:
    message = payload.message.strip()
    if not message:
        frame = sse_frame(
            {"type": "error", "error_type": "BadRequest", "message": "empty message", "retryable": False}
        )
        return StreamingResponse(iter([frame]), status_code=400, media_type="text/event-stream")

    if len(message) > MAX_MESSAGE_CHARS:
        frame = sse_frame(
            {
                "type": "error",
                "error_type": "BadRequest",
                "message": f"message too long (max {MAX_MESSAGE_CHARS} characters)",
                "retryable": False,
            }
        )
        return StreamingResponse(iter([frame]), status_code=400, media_type="text/event-stream")

    # Fail closed if the quota table errors so a misconfiguration never opens unlimited spend.
    try:
        decision = _quota.check_and_consume(_client_ip(request))
    except Exception:
        logger.exception("quota check failed; rejecting request to protect spend")
        frame = sse_frame(
            {
                "type": "error",
                "error_type": "ServiceUnavailable",
                "message": "quota check unavailable; please try again shortly",
                "retryable": True,
            }
        )
        return StreamingResponse(iter([frame]), status_code=503, media_type="text/event-stream")

    if not decision.allowed:
        frame = sse_frame(
            {
                "type": "error",
                "error_type": "RateLimitError",
                "message": decision.reason,
                "retryable": True,
                "retry_after_seconds": decision.retry_after_seconds,
            }
        )
        headers = {"Cache-Control": "no-cache"}
        if decision.retry_after_seconds is not None:
            headers["Retry-After"] = str(decision.retry_after_seconds)
        return StreamingResponse(iter([frame]), status_code=429, media_type="text/event-stream", headers=headers)

    async def stream() -> AsyncIterator[str]:
        state: dict[str, Any] = {"seen_tools": set()}
        started = time.perf_counter()
        try:
            async with _init_lock:
                tools = _init_tools()
            agent = make_agent(tools)  # fresh message history per question
            async with _gate:  # serialize runs: one Zoho-paced agent at a time
                async for event in agent.stream_async(message):
                    for out in map_stream_event(event, state):
                        yield sse_frame(out)
            meta: dict[str, Any] = {
                "type": "meta",
                "duration_ms": round((time.perf_counter() - started) * 1000),
            }
            if decision.remaining_today is not None:
                meta["remaining_today"] = decision.remaining_today
            yield sse_frame(meta)
        except ZohoError as exc:
            yield sse_frame(
                {
                    "type": "error",
                    "error_type": type(exc).__name__,
                    "message": exc.message,
                    "retryable": exc.retryable,
                }
            )
        except Exception as exc:
            # The stream must always terminate with a frame the UI can render.
            logger.exception("agent run failed")
            yield sse_frame(
                {"type": "error", "error_type": "ServerError", "message": str(exc)[:200], "retryable": False}
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="console")
