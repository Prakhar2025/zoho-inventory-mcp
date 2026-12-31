"""Transport-agnostic read-only tool layer shared by MCP stdio and Lambda in-process modes.

Keeping the guarded execution, payload shaping, and audit logging here avoids
duplicating tool logic and lets the Lambda runtime run without importing mcp 2.x
or spawning a stdio child process.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from .audit import AuditLogger
from .auth import TokenManager
from .client import DEFAULT_PER_PAGE, MAX_PER_PAGE, Page, ZohoInventoryClient
from .config import Settings
from .errors import AuthError, RateLimitError, ZohoError
from .models import Item, SalesOrder
from .rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


def build_runtime(settings: Settings) -> tuple[ZohoInventoryClient, AuditLogger]:
    """Construct the HTTP stack and audit log from settings.

    Raises AuthError if credentials are missing, so misconfiguration surfaces
    at startup instead of on the first tool call.
    """
    if not settings.is_configured:
        raise AuthError(
            "connector is not configured: set ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET, "
            "ZOHO_REFRESH_TOKEN, and ZOHO_ORG_ID in .env or SSM (see .env.example)"
        )
    http = httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        limits=httpx.Limits(max_connections=2, max_keepalive_connections=1, keepalive_expiry=30.0),
    )
    tokens = TokenManager(
        http,
        settings.accounts_base,
        settings.zoho_client_id,
        settings.zoho_client_secret,
        settings.zoho_refresh_token,
    )
    limiter = RateLimiter(min_interval=settings.call_spacing_seconds)
    client = ZohoInventoryClient(
        http,
        tokens,
        api_base=settings.api_base,
        org_id=settings.zoho_org_id,
        rate_limiter=limiter,
    )
    audit = AuditLogger(
        settings.audit_log_path,
        redact_pii=settings.audit_redact_pii,
        emit_stdout=settings.audit_to_stdout,
    )
    return client, audit


def error_payload(exc: ZohoError) -> dict[str, Any]:
    error: dict[str, Any] = {
        "type": type(exc).__name__,
        "message": exc.message,
        "retryable": exc.retryable,
    }
    if isinstance(exc, RateLimitError) and exc.retry_after is not None:
        error["retry_after_seconds"] = exc.retry_after
    return {"error": error}


def item_view(item: Item) -> dict[str, Any]:
    return item.model_dump(exclude_none=True)


def order_view(order: SalesOrder) -> dict[str, Any]:
    return order.model_dump(exclude_none=True)


def items_page_view(result: Page[Item], *, page: int) -> dict[str, Any]:
    return {
        "summary": f"Page {page}: {len(result.records)} items"
        + (", more pages available" if result.has_more else ""),
        "count": len(result.records),
        "page": page,
        "has_more": result.has_more,
        "items": [item_view(item) for item in result.records],
    }


def orders_page_view(result: Page[SalesOrder], *, page: int) -> dict[str, Any]:
    view: dict[str, Any] = {
        "summary": f"Page {page}: {len(result.records)} sales orders"
        + (", more pages available" if result.has_more else ""),
        "count": len(result.records),
        "page": page,
        "has_more": result.has_more,
        "sales_orders": [order_view(order) for order in result.records],
    }
    currencies = {o.currency_code for o in result.records if o.currency_code}
    # Deterministic arithmetic in code (never rely on an LLM to sum order totals).
    if len(currencies) == 1:
        view["page_total"] = round(sum(o.total or 0.0 for o in result.records), 2)
        view["page_total_currency"] = next(iter(currencies))
        if not result.has_more and page == 1:
            view["all_matching_total"] = view["page_total"]
    return view


class ToolService:
    """Six read-only operations wrapped with structured error shaping and auditing."""

    def __init__(self, client: ZohoInventoryClient, audit: AuditLogger) -> None:
        self._client = client
        self._audit = audit

    async def _guarded(
        self,
        tool: str,
        params: dict[str, Any],
        operation: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = await operation()
        except ZohoError as exc:
            duration = (time.perf_counter() - started) * 1000
            await self._audit.record(
                tool=tool, params=params, status="error", duration_ms=duration, error=exc.message
            )
            return error_payload(exc)
        except Exception as exc:
            # Broad by design: the agent must receive a structured payload, never a dropped call.
            logger.exception("unexpected error in tool %s", tool)
            duration = (time.perf_counter() - started) * 1000
            await self._audit.record(
                tool=tool,
                params=params,
                status="error",
                duration_ms=duration,
                error=f"unexpected: {exc}",
            )
            return {"error": {"type": "UnexpectedError", "message": str(exc)[:200], "retryable": False}}
        duration = (time.perf_counter() - started) * 1000
        await self._audit.record(tool=tool, params=params, status="ok", duration_ms=duration)
        return result

    async def inventory_list_items(self, page: int = 1, per_page: int = DEFAULT_PER_PAGE) -> dict[str, Any]:
        clamped = min(max(per_page, 1), MAX_PER_PAGE)
        safe_page = max(page, 1)

        async def op() -> dict[str, Any]:
            result = await self._client.list_items(page=safe_page, per_page=clamped)
            return items_page_view(result, page=safe_page)

        return await self._guarded("inventory_list_items", {"page": safe_page, "per_page": clamped}, op)

    async def inventory_get_item(self, item_id: str) -> dict[str, Any]:
        async def op() -> dict[str, Any]:
            item = await self._client.get_item(item_id)
            return {"summary": f"Item {item.name}", "item": item_view(item)}

        return await self._guarded("inventory_get_item", {"item_id": item_id}, op)

    async def inventory_search_items(self, query: str, limit: int = 10) -> dict[str, Any]:
        safe_limit = max(limit, 1)

        async def op() -> dict[str, Any]:
            items = await self._client.search_items(query, limit=safe_limit)
            return {
                "summary": f'{len(items)} items matched "{query}"',
                "count": len(items),
                "items": [item_view(item) for item in items],
            }

        return await self._guarded("inventory_search_items", {"query": query, "limit": safe_limit}, op)

    async def orders_list_sales_orders(
        self,
        page: int = 1,
        per_page: int = DEFAULT_PER_PAGE,
        status: str | None = None,
    ) -> dict[str, Any]:
        clamped = min(max(per_page, 1), MAX_PER_PAGE)
        safe_page = max(page, 1)

        async def op() -> dict[str, Any]:
            result = await self._client.list_sales_orders(page=safe_page, per_page=clamped, status=status)
            view = orders_page_view(result, page=safe_page)
            if status:
                view["filtered_by_status"] = status
            return view

        return await self._guarded(
            "orders_list_sales_orders",
            {"page": safe_page, "per_page": clamped, "status": status},
            op,
        )

    async def orders_get_sales_order(self, salesorder_id: str) -> dict[str, Any]:
        async def op() -> dict[str, Any]:
            order = await self._client.get_sales_order(salesorder_id)
            return {
                "summary": f"Order {order.salesorder_number or order.salesorder_id}",
                "sales_order": order_view(order),
            }

        return await self._guarded("orders_get_sales_order", {"salesorder_id": salesorder_id}, op)

    async def orders_search_sales_orders(self, query: str, limit: int = 10) -> dict[str, Any]:
        safe_limit = max(limit, 1)

        async def op() -> dict[str, Any]:
            orders = await self._client.search_sales_orders(query, limit=safe_limit)
            return {
                "summary": f'{len(orders)} sales orders matched "{query}"',
                "count": len(orders),
                "sales_orders": [order_view(order) for order in orders],
            }

        return await self._guarded("orders_search_sales_orders", {"query": query, "limit": safe_limit}, op)

