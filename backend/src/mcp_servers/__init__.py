"""MCP boundaries over the same tool functions LangGraph already calls.

The graph invokes those functions in-process. HTTP mounting is for clients
outside this process. A loopback call from the request worker back into the
same FastAPI process can deadlock, so the graph does not use that path.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def graph_tools() -> list[Any]:
    from src.tools.tool_repository import M1_TOOLS

    return M1_TOOLS


def mount_mcp(app: Any) -> None:
    """Mount crm, catalog, and memory MCP servers when the SDK is installed."""
    try:
        _mount_mcp_servers(app)
    except ImportError:
        logger.warning(
            "The mcp package is not installed. MCP HTTP routes are disabled."
        )
    except Exception:
        logger.exception("MCP HTTP routes were not mounted.")


def _mount_mcp_servers(app: Any) -> None:
    from mcp.server.fastmcp import FastMCP

    from src.tools.tool_repository import (
        catalog_search,
        crm_get_customer,
        inventory_check,
        memory_read,
        memory_write,
        pricing_get_quote,
    )

    crm = FastMCP("mcp-crm", stateless_http=True, json_response=True)
    catalog = FastMCP("mcp-catalog", stateless_http=True, json_response=True)
    memory = FastMCP("mcp-memory", stateless_http=True, json_response=True)

    @crm.tool(name="crm.get_customer")
    def crm_get_customer_mcp(
        phone: Optional[str] = None,
        name: Optional[str] = None,
        zalo_id: Optional[str] = None,
        fb_id: Optional[str] = None,
    ) -> dict[str, Any]:
        return crm_get_customer.invoke(
            {"phone": phone, "name": name, "zalo_id": zalo_id, "fb_id": fb_id}
        )

    @catalog.tool(name="catalog.search")
    def catalog_search_mcp(
        query: Optional[str] = None,
        category: Optional[str] = None,
        sku: Optional[str] = None,
        max_price_vnd: Optional[int] = None,
        min_room_area_m2: Optional[int] = None,
        on: Optional[str] = None,
    ) -> dict[str, Any]:
        return catalog_search.invoke(
            {
                "query": query,
                "category": category,
                "sku": sku,
                "max_price_vnd": max_price_vnd,
                "min_room_area_m2": min_room_area_m2,
                "on": on,
            }
        )

    @catalog.tool(name="inventory.check")
    def inventory_check_mcp(sku: str, on: Optional[str] = None) -> dict[str, Any]:
        return inventory_check.invoke({"sku": sku, "on": on})

    @catalog.tool(name="pricing.get_quote")
    def pricing_get_quote_mcp(
        sku: str,
        on: Optional[str] = None,
        qty: Optional[int] = None,
        customer_phone: Optional[str] = None,
        address: Optional[str] = None,
    ) -> dict[str, Any]:
        return pricing_get_quote.invoke(
            {
                "sku": sku,
                "on": on,
                "qty": qty,
                "customer_phone": customer_phone,
                "address": address,
            }
        )

    @memory.tool(name="memory.read")
    def memory_read_mcp(key: str, on: Optional[str] = None) -> dict[str, Any]:
        return memory_read.invoke({"key": key, "on": on})

    @memory.tool(name="memory.write")
    def memory_write_mcp(
        key: str,
        value: str,
        provenance_session_id: Optional[str] = None,
        on: Optional[str] = None,
    ) -> dict[str, Any]:
        return memory_write.invoke(
            {
                "key": key,
                "value": value,
                "provenance_session_id": provenance_session_id,
                "on": on,
            }
        )

    for server, path in (
        (crm, "/mcp/crm"),
        (catalog, "/mcp/catalog"),
        (memory, "/mcp/memory"),
    ):
        app.mount(path, server.streamable_http_app())
