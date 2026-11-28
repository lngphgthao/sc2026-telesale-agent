"""MCP servers for memory, catalog, CRM, orders, and policy knowledge.

The graph and the eval runner call these servers through an MCP client session.
HTTP mounts are for a client outside this process.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
from contextvars import copy_context
from typing import Any

logger = logging.getLogger(__name__)

WRITE_SERVERS = {"mcp-memory", "mcp-order", "mcp-crm"}
_SERVERS: dict[str, Any] | None = None
_ROUTES: dict[str, tuple[str, str]] = {}


# Lifecycle tools the server calls itself (persistence_nodes via call_mcp_tool).
# They stay registered on their MCP server but are not offered to the planner.
PLANNER_EXCLUDED_TOOLS = frozenset({"memory.close_episode"})


def graph_tools() -> list[Any]:
    from vectoriis.modules.commerce.repository import TOOLS

    return TOOLS


def planner_tools() -> list[Any]:
    """Tools bound to the planner schema and executable from a planner tool call."""
    return [tool for tool in graph_tools() if tool.name not in PLANNER_EXCLUDED_TOOLS]


def tool_route(name: str) -> tuple[str, str]:
    """Server name and access, either read or write."""
    _ensure_servers()
    return _ROUTES[name]


def write_permitted(server_name: str, access: str) -> bool:
    """A write tool is only allowed on a server that may change stored data."""
    return access != "write" or server_name in WRITE_SERVERS


def call_mcp_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Send one tools/call through the MCP client session for that server."""
    server_name, access = tool_route(name)
    if not write_permitted(server_name, access):
        return {"status": "forbidden", "error": "write_not_permitted", "tool": name}
    server = _ensure_servers()[server_name]
    context = copy_context()

    async def once() -> dict[str, Any]:
        from mcp.shared.memory import create_connected_server_and_client_session

        async with create_connected_server_and_client_session(server) as session:
            result = await session.call_tool(name, {key: value for key, value in arguments.items() if value is not None})
        return _decode_tool_result(result)

    return context.run(asyncio.run, once())


def mount_mcp(app: Any) -> None:
    """Mount HTTP MCP only when explicitly enabled.

    The graph calls tools in-process. These routes can create orders and write
    memory, and they do not check ``BACKEND_INTERNAL_TOKEN``.
    """
    if os.getenv("MCP_HTTP_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        logger.info("MCP HTTP routes are off. Set MCP_HTTP_ENABLED=true only on a private network.")
        return
    logger.warning("MCP HTTP routes do not check BACKEND_INTERNAL_TOKEN. Do not publish them.")
    try:
        for server, path in (
            (_ensure_servers()["mcp-crm"], "/mcp/crm"),
            (_ensure_servers()["mcp-catalog"], "/mcp/catalog"),
            (_ensure_servers()["mcp-memory"], "/mcp/memory"),
            (_ensure_servers()["mcp-order"], "/mcp/order"),
            (_ensure_servers()["mcp-knowledge"], "/mcp/knowledge"),
        ):
            app.mount(path, server.streamable_http_app())
    except ImportError:
        logger.warning("The mcp package is not installed. MCP HTTP routes are disabled.")
    except Exception:
        logger.exception("MCP HTTP routes were not mounted.")


def _ensure_servers() -> dict[str, Any]:
    global _SERVERS
    if _SERVERS is None:
        _SERVERS = _build_servers()
    return _SERVERS


def _build_servers() -> dict[str, Any]:
    from mcp.server.fastmcp import FastMCP

    from vectoriis.modules.commerce.repository import TOOLS

    built = {
        "mcp-crm": FastMCP("mcp-crm", stateless_http=True, json_response=True),
        "mcp-catalog": FastMCP("mcp-catalog", stateless_http=True, json_response=True),
        "mcp-memory": FastMCP("mcp-memory", stateless_http=True, json_response=True),
        "mcp-order": FastMCP("mcp-order", stateless_http=True, json_response=True),
        "mcp-knowledge": FastMCP("mcp-knowledge", stateless_http=True, json_response=True),
    }
    placement = {
        "crm.get_customer": ("mcp-crm", False),
        "handoff.transfer": ("mcp-crm", True),
        "catalog.search": ("mcp-catalog", False),
        "inventory.check": ("mcp-catalog", False),
        "pricing.get_quote": ("mcp-catalog", False),
        "pricing.quote_order": ("mcp-catalog", False),
        "memory.read": ("mcp-memory", False),
        "memory.write": ("mcp-memory", True),
        "memory.close_episode": ("mcp-memory", True),
        "privacy.request_deletion": ("mcp-memory", True),
        "order.create": ("mcp-order", True),
        "order.update": ("mcp-order", True),
        "order.status": ("mcp-order", False),
        "schedule.callback": ("mcp-order", True),
        "policy.lookup": ("mcp-knowledge", False),
    }
    by_name = {tool.name: tool for tool in TOOLS}
    missing = set(placement) - set(by_name)
    if missing:
        raise RuntimeError("MCP servers are missing tools: " + ", ".join(sorted(missing)))
    for name, (server_name, write) in placement.items():
        _ROUTES[name] = (server_name, "write" if write else "read")
        _expose(built[server_name], server_name, by_name[name], write=write)
    return built


def _expose(server: Any, server_name: str, tool: Any, *, write: bool) -> None:
    from mcp.types import ToolAnnotations

    name = tool.name

    def handler(**kwargs: Any) -> dict[str, Any]:
        if not write_permitted(server_name, "write" if write else "read"):
            return {"status": "forbidden", "error": "write_not_permitted", "tool": name}
        return _live_tool(name).invoke(kwargs)

    handler.__name__ = name.replace(".", "_")
    handler.__doc__ = tool.description or name
    handler.__signature__ = _signature(tool.args_schema)
    handler.__annotations__ = {parameter.name: parameter.annotation for parameter in handler.__signature__.parameters.values()}
    server.tool(name=name, annotations=ToolAnnotations(readOnlyHint=not write, title=name))(handler)


def _signature(schema: Any) -> inspect.Signature:
    parameters = []
    for field_name, field in schema.model_fields.items():
        default = inspect.Parameter.empty if field.is_required() else field.default
        annotation = dict if field_name == "brief" else (field.annotation or Any)
        parameters.append(inspect.Parameter(field_name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=annotation))
    return inspect.Signature(parameters)


def registered_tool(name: str) -> Any | None:
    from vectoriis.modules.commerce.repository import TOOLS

    return next((tool for tool in TOOLS if tool.name == name), None)


def _live_tool(name: str) -> Any:
    from vectoriis.modules.commerce.repository import TOOLS

    return next(tool for tool in TOOLS if tool.name == name)


def _decode_tool_result(result: Any) -> dict[str, Any]:
    if getattr(result, "isError", False):
        text = next((getattr(block, "text", "") for block in result.content or []), "")
        return {"status": "error", "error": text or "mcp_tool_error"}
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    for block in result.content or []:
        text = getattr(block, "text", None)
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            parsed = json.loads(text)
        except ValueError:
            return {"status": "error", "error": text}
        if isinstance(parsed, dict):
            return parsed
    return {"status": "error", "error": "mcp_empty_result"}
