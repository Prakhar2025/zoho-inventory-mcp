"""MCP server exposing read-only Zoho Inventory tools.

The tool docstrings are written for an LLM consumer: together with the JSON
schemas MCPServer derives from the type hints, they are the MCP tool
specification, and they live in code so they cannot drift from a document.

Run locally over stdio:

    py -3.12 -m zoho_inventory_mcp
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .audit import AuditLogger
from .client import DEFAULT_PER_PAGE, ZohoInventoryClient
from .config import Settings, get_settings
from .tools import ToolService, build_runtime

logger = logging.getLogger(__name__)

SERVER_NAME = "zoho-inventory"

# Declared on every tool so MCP clients know these never mutate merchant data.
READ_ONLY = ToolAnnotations(readOnlyHint=True)

SERVER_INSTRUCTIONS = (
    "Read-only access to a Zoho Inventory organization. Use the inventory_* tools for "
    "products and stock levels, and the orders_* tools for customer sales orders. "
    "Errors come back as structured payloads with a retryable flag: retryable errors "
    "(rate limits, server errors) mean wait and try again, non-retryable errors mean "
    "stop or rephrase. This connector can never modify data."
)


def register_tools(
    mcp: MCPServer,
    client: ZohoInventoryClient,
    audit: AuditLogger,
) -> dict[str, Callable[..., Awaitable[dict[str, Any]]]]:
    """Attach the six read-only tools to `mcp` and return them for testing."""
    service = ToolService(client, audit)

    @mcp.tool(annotations=READ_ONLY)
    async def inventory_list_items(page: int = 1, per_page: int = DEFAULT_PER_PAGE) -> dict[str, Any]:
        """List inventory items, one page at a time.

        Use when the agent needs to browse the catalog or answer "what products
        do we sell". Returns items with id, name, sku, and rate; stock fields
        appear only when the org tracks inventory. Advance by passing page+1
        while has_more is true.
        """
        return await service.inventory_list_items(page=page, per_page=per_page)

    @mcp.tool(annotations=READ_ONLY)
    async def inventory_get_item(item_id: str) -> dict[str, Any]:
        """Get one inventory item by its item_id or by SKU.

        Use when the agent knows either the internal id (from a previous call)
        or the merchant-facing SKU (LK-BED-001) and needs the single product
        record.
        """
        return await service.inventory_get_item(item_id=item_id)

    @mcp.tool(annotations=READ_ONLY)
    async def inventory_search_items(query: str, limit: int = 10) -> dict[str, Any]:
        """Search inventory items by keyword matching name or SKU.

        Use for questions like "do we stock jaipur bedsheets" or "find item
        LK-RUG-005". Returns up to `limit` matching items.
        """
        return await service.inventory_search_items(query=query, limit=limit)

    @mcp.tool(annotations=READ_ONLY)
    async def orders_list_sales_orders(
        page: int = 1,
        per_page: int = DEFAULT_PER_PAGE,
        status: str | None = None,
    ) -> dict[str, Any]:
        """List sales orders, newest period included, one page at a time.

        Use for "show recent orders" or "which orders are still confirmed" by
        passing a status filter such as draft, confirmed, or fulfilled. Returns
        order number, customer, date, status, currency_code, and total.
        """
        return await service.orders_list_sales_orders(page=page, per_page=per_page, status=status)

    @mcp.tool(annotations=READ_ONLY)
    async def orders_get_sales_order(salesorder_id: str) -> dict[str, Any]:
        """Get one sales order by internal id, order number, or reference number.

        Accepts Zoho ids (from a previous call), merchant numbers (SO-00005), or
        reference codes (LK-SO-018-20260914). Returns the full order including
        currency_code, currency_symbol, line items, quantities, rates, and totals.
        """
        return await service.orders_get_sales_order(salesorder_id=salesorder_id)

    @mcp.tool(annotations=READ_ONLY)
    async def orders_search_sales_orders(query: str, limit: int = 10) -> dict[str, Any]:
        """Search sales orders by keyword matching customer name or order number.

        Use for "orders for Aarav Sharma" or "find order LK-SO-005". Returns up
        to `limit` matching orders.
        """
        return await service.orders_search_sales_orders(query=query, limit=limit)

    return {
        "inventory_list_items": inventory_list_items,
        "inventory_get_item": inventory_get_item,
        "inventory_search_items": inventory_search_items,
        "orders_list_sales_orders": orders_list_sales_orders,
        "orders_get_sales_order": orders_get_sales_order,
        "orders_search_sales_orders": orders_search_sales_orders,
    }


def create_mcp_server(settings: Settings | None = None) -> MCPServer:
    """Wire the runtime into an MCP server instance."""
    settings = settings or get_settings()
    client, audit = build_runtime(settings)
    mcp = MCPServer(SERVER_NAME, instructions=SERVER_INSTRUCTIONS)
    register_tools(mcp, client, audit)
    return mcp


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    server = create_mcp_server(settings)
    logger.info("starting MCP server over stdio")
    server.run()


if __name__ == "__main__":
    main()
