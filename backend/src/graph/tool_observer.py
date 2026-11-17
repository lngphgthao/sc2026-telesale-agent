"""Structured tool execution observer for all M1/M2 tools.

Emits consistent log lines at tool call boundaries:

    [TOOL][run=abc][tool=catalog.search] START call_id=xyz query="máy lọc" ...
    [TOOL][run=abc][tool=catalog.search] END status=success results=3 duration_ms=420
    [TOOL][run=abc][tool=catalog.search] END status=error error=APIError duration_ms=38

Verbosity is controlled with ``TOOL_LOG_LEVEL``:
  ``silent`` / ``off`` — no tool logs
  ``warn``             — only failures and empty results
  ``info`` (default)   — start + end summary
  ``debug``            — include sanitized input args and top-N result details

Output is via the ``src.graph.tool_observer`` logger so it inherits the
application log handler without creating duplicate handlers.

Privacy rules:
- During a turn, ``PrivacyLogFilter`` replaces phones and learned names with ``[PRIVATE_n]``.
- API keys / tokens / secrets are masked before the line is emitted.
- ``session_id`` is logged only as a length or presence flag.
- Result payloads truncated to RESULT_PREVIEW_CHARS.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from functools import wraps
from contextvars import ContextVar
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.graph.privacy import ensure_privacy_filter

logger = logging.getLogger("src.graph.tool_observer")

_READ_CACHE_TOOLS = {
    "crm.get_customer", "catalog.search", "pricing.get_quote", "pricing.quote_order",
    "inventory.check", "order.status", "memory.read", "policy.lookup",
}
ensure_privacy_filter(logger)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_LEVEL_MAP = {"silent": 99, "off": 99, "warn": 30, "warning": 30, "info": 20, "debug": 10}
_QUERY_MAX_CHARS = int(os.getenv("TOOL_LOG_QUERY_MAX", "200"))
_RESULT_PREVIEW_CHARS = int(os.getenv("TOOL_LOG_RESULT_MAX", "400"))
_TOP_N_RESULTS = int(os.getenv("TOOL_LOG_TOP_N", "5"))


def _min_level() -> int:
    raw = os.getenv("TOOL_LOG_LEVEL", "info").strip().lower()
    return _LEVEL_MAP.get(raw, 20)


# ---------------------------------------------------------------------------
# Sanitization
# ---------------------------------------------------------------------------

_LENGTH_KEYS = frozenset({"session_id"})


def _sanitize(text: Any, limit: int = _QUERY_MAX_CHARS) -> str:
    """Gộp khoảng trắng, che secret, và giới hạn độ dài. SĐT để vault của lượt xử lý."""
    from src.graph.privacy import sanitize_log_text

    return sanitize_log_text(text, limit)


def _sanitize_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """Sao chép args; chỉ ``session_id`` thành cờ độ dài. Tên và SĐT để bộ lọc vault che."""
    out: Dict[str, Any] = {}
    for key, value in args.items():
        if key in _LENGTH_KEYS:
            if isinstance(value, str):
                out[key] = f"<{len(value)}chars>"
            elif value is None:
                out[key] = None
            else:
                out[key] = "<present>"
        elif isinstance(value, str):
            out[key] = _sanitize(value, _QUERY_MAX_CHARS)
        else:
            out[key] = value
    return out


# ---------------------------------------------------------------------------
# Result summarization
# ---------------------------------------------------------------------------

_STATUS_SUCCESS = "success"
_STATUS_EMPTY = "success_empty"
_STATUS_ERROR = "error"
_STATUS_PARTIAL = "partial"


def _classify_result(tool_name: str, result: Any) -> tuple[str, str, int]:
    """Return (status, summary_line, result_count).

    Distinguishes success / success_empty / error / partial strictly:
    - error: result contains 'error' key with a non-None value.
    - success_empty: query succeeded but returned 0 items.
    - success: query succeeded and returned >= 1 item.
    """
    if not isinstance(result, dict):
        text = _sanitize(str(result), _RESULT_PREVIEW_CHARS)
        return _STATUS_SUCCESS, text, 0

    # Error field present and non-null.
    error_val = result.get("error")
    if error_val:
        return _STATUS_ERROR, _sanitize(str(error_val), 200), 0

    # catalog.search / list-returning tools.
    for list_key in ("items", "products", "results"):
        if list_key in result and isinstance(result[list_key], list):
            items = result[list_key]
            count = len(items)
            status = _STATUS_EMPTY if count == 0 else _STATUS_SUCCESS
            top = []
            for item in items[:_TOP_N_RESULTS]:
                if isinstance(item, dict):
                    sku = item.get("sku") or item.get("product_id") or "?"
                    name = item.get("name") or ""
                    score = item.get("score") or item.get("relevance_score")
                    cat = item.get("category") or ""
                    parts = [f"sku={sku}"]
                    if name:
                        parts.append(f"name={_sanitize(name, 40)}")
                    if cat:
                        parts.append(f"cat={cat}")
                    if score is not None:
                        parts.append(f"score={score:.3f}" if isinstance(score, float) else f"score={score}")
                    top.append("[" + " ".join(parts) + "]")
            summary = f"count={count}"
            if top:
                summary += " top=" + ",".join(top)
            return status, _sanitize(summary, _RESULT_PREVIEW_CHARS), count


    # Single-item tools (pricing.get_quote, inventory.check, etc.)
    if "final_price_vnd" in result:
        sku = result.get("sku") or "?"
        price = result.get("final_price_vnd")
        gifts = len(result.get("gifts") or [])
        return _STATUS_SUCCESS, f"sku={sku} price={price} gifts={gifts}", 1

    if "in_stock" in result:
        sku = result.get("sku") or "?"
        stock = result.get("in_stock")
        qty = result.get("qty") or result.get("stock")
        return _STATUS_SUCCESS, f"sku={sku} in_stock={stock} qty={qty}", 1

    if result.get("status") == "error":
        return _STATUS_ERROR, _sanitize(str(result), 200), 0

    # Generic dict — cap and return.
    return _STATUS_SUCCESS, _sanitize(str(result), _RESULT_PREVIEW_CHARS), 1


# ---------------------------------------------------------------------------
# Observer context (injected per graph run)
# ---------------------------------------------------------------------------

class _ToolContext:
    """Lightweight per-run context passed to wrapped tools."""

    __slots__ = ("run_id", "session_id", "turn_id")

    def __init__(
        self,
        run_id: Optional[str] = None,
        session_id: Optional[str] = None,
        turn_id: Optional[str] = None,
    ) -> None:
        self.run_id = run_id or "?"
        self.session_id = session_id
        self.turn_id = turn_id


# Context follows graph executor threads without leaking between API requests.
_active_ctx: ContextVar[_ToolContext] = ContextVar("tool_context", default=_ToolContext())


def set_run_context(
    run_id: Optional[str] = None,
    session_id: Optional[str] = None,
    turn_id: Optional[str] = None,
) -> None:
    """Register the current graph run context for tool log correlation.

    Call this before each graph invocation so tool logs carry the same
    run_id/session_id/turn_id as the node-level trace.
    """
    _active_ctx.set(_ToolContext(run_id=run_id, session_id=session_id, turn_id=turn_id))


def current_session_id() -> Optional[str]:
    return _active_ctx.get().session_id


# ---------------------------------------------------------------------------
# Core logging functions
# ---------------------------------------------------------------------------

def _log_tool_start(
    tool_name: str,
    call_id: Optional[str],
    args: Dict[str, Any],
    level: int,
) -> None:
    if level >= 99 or logger.level > logging.DEBUG:
        return
    if _min_level() > logging.DEBUG:
        return
    ctx = _active_ctx.get()
    sanitized = _sanitize_args(args)
    logger.debug(
        "[TOOL][run=%s][tool=%s] START call_id=%s args=%s",
        ctx.run_id,
        tool_name,
        call_id or "?",
        _sanitize(str(sanitized), _QUERY_MAX_CHARS),
    )


def _log_tool_end(
    tool_name: str,
    call_id: Optional[str],
    status: str,
    summary: str,
    result_count: int,
    duration_ms: int,
    error: Optional[Exception] = None,
) -> None:
    min_level = _min_level()
    if min_level >= 99:
        return

    ctx = _active_ctx.get()
    prefix = f"[TOOL][run={ctx.run_id}][tool={tool_name}]"

    if error is not None or status == _STATUS_ERROR:
        msg = (
            f"{prefix} END status={status} duration_ms={duration_ms} "
            f"error={type(error).__name__ if error else 'tool_error'} "
            f"detail={_sanitize(str(error or summary), 200)}"
        )
        logger.warning(msg)
        return

    if status == _STATUS_EMPTY:
        logger.info(
            "%s END status=success_empty duration_ms=%s results=0",
            prefix,
            duration_ms,
        )
        return


    if min_level <= logging.INFO:
        logger.info(
            "%s END status=%s results=%s duration_ms=%s %s",
            prefix,
            status,
            result_count,
            duration_ms,
            _sanitize(summary, _RESULT_PREVIEW_CHARS),
        )


# ---------------------------------------------------------------------------
# Decorator / wrapper
# ---------------------------------------------------------------------------

def _persist_tool_call(
    tool_name: str,
    arguments: Dict[str, Any],
    result: Any,
    status: str,
    duration_ms: int,
) -> None:
    turn_id = _active_ctx.get().turn_id or ""
    if not re.fullmatch(r"S\d{6}-T\d{3}", turn_id):
        return
    try:
        from src.memory.working.postgres_store import get_postgres_memory_store
        from src.eval.trace_export import mask

        get_postgres_memory_store().record_tool_call(
            turn_id=turn_id,
            tool_name=tool_name,
            arguments=mask(arguments),
            result=mask(result),
            status=status,
            duration_ms=duration_ms,
        )
    except Exception:
        logger.debug("Tool call %s was not written to tool_calls.", tool_name, exc_info=True)


def _order_line_mapping(item: Any) -> Any:
    """Một dòng đơn là object. Model đôi khi ghi thành chuỗi sku='…' qty=1 price_vnd=…."""
    if not isinstance(item, str):
        return item
    try:
        loaded = json.loads(item)
    except ValueError:
        loaded = None
    if isinstance(loaded, dict):
        return loaded
    parsed: Dict[str, Any] = {}
    for key, quoted, number, bare in re.findall(r"(\w+)=(?:'([^']*)'|(-?\d+)|(\S+))", item):
        parsed[key] = int(number) if number else (quoted or bare)
    return parsed or item


def _normalize_order_args(tool_name: str, args: Dict[str, Any]) -> None:
    """Trace và lần gọi tool cùng nhận dòng hàng dạng object, đúng schema order.create."""
    if tool_name != "order.create" or not isinstance(args.get("lines"), list):
        return
    args["lines"] = [_order_line_mapping(item) for item in args["lines"]]


def observe_tool(tool_fn: Any) -> Any:
    """Wrap a LangChain @tool so every invocation emits structured logs.

    Works with both direct ``.invoke(args)`` calls (used by ToolNode) and
    plain function calls.  The wrapped function returns the original result
    unchanged so graph behavior is not affected.
    """
    if getattr(tool_fn, "_sc2026_observed", False) is True:
        return tool_fn
    object.__setattr__(tool_fn, "_sc2026_observed", True)
    original_invoke = getattr(tool_fn, "invoke", None)
    tool_name: str = getattr(tool_fn, "name", None) or getattr(tool_fn, "__name__", "unknown")

    if original_invoke is not None:
        # LangChain StructuredTool: patch the invoke method.
        @wraps(original_invoke)
        def _patched_invoke(input_args: Any, *args_rest: Any, **kwargs: Any) -> Any:
            from src.eval.context import scope
            from src.graph.runtime import current_turn
            evaluation = scope.get()
            runtime = current_turn.get()
            tool_envelope = isinstance(input_args, dict) and input_args.get("type") == "tool_call"
            raw_args = dict(input_args.get("args") or {}) if tool_envelope else dict(input_args) if isinstance(input_args, dict) else {}
            if evaluation or runtime:
                fields = getattr(getattr(tool_fn, "args_schema", None), "model_fields", {})
                if "on" in fields:
                    raw_args["on"] = evaluation.call_date if evaluation else runtime.call_date
                input_args = {**input_args, "args": raw_args} if tool_envelope else raw_args
            _normalize_order_args(tool_name, raw_args)
            cache_key = None
            if runtime and tool_name in _READ_CACHE_TOOLS:
                from src.graph.runtime import invocation_key
                cache_key = invocation_key(tool_name, raw_args)
                with runtime.key_lock(cache_key):
                    if cache_key in runtime.read_results:
                        runtime.cache_hits += 1
                        return runtime.read_results[cache_key]
                    return _record(cache_key, raw_args, evaluation, runtime, input_args, args_rest, kwargs)
            return _record(None, raw_args, evaluation, runtime, input_args, args_rest, kwargs)

        def _record(cache_key: str | None, raw_args: dict, evaluation: Any, runtime: Any, input_args: Any, args_rest: tuple, kwargs: dict) -> Any:
            captured = {"name": tool_name, "args": raw_args}
            if evaluation:
                evaluation.executed_tools.append(captured)
            if runtime:
                runtime.executed_tools.append(captured)
            call_id: Optional[str] = None
            if isinstance(input_args, dict):
                call_id = input_args.get("tool_call_id")
                log_args = _sanitize_args(raw_args)
            else:
                log_args = {"_input": _sanitize(str(input_args), _QUERY_MAX_CHARS)}

            min_level = _min_level()
            if min_level < 99:
                _log_tool_start(tool_name, call_id, log_args if isinstance(input_args, dict) else {}, min_level)

            t0 = time.perf_counter()
            exc: Optional[Exception] = None
            result: Any = None
            try:
                if evaluation:
                    from src.eval.tool_scope import validate_tool_scope
                    validate_tool_scope(tool_name, raw_args, evaluation)
                result = original_invoke(input_args, *args_rest, **kwargs)
                return result
            except Exception as error:
                exc = error
                raise
            finally:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                captured_result = getattr(result, "content", result)
                if isinstance(captured_result, str):
                    try:
                        captured_result = json.loads(captured_result)
                    except json.JSONDecodeError:
                        pass
                if runtime:
                    runtime.vault.learn(captured_result)
                if evaluation or runtime:
                    captured.update(result=captured_result, duration_ms=duration_ms,
                                    status="error" if exc else _classify_result(tool_name, captured_result)[0])
                    if exc:
                        captured["error"] = type(exc).__name__
                if exc is not None:
                    _log_tool_end(tool_name, call_id, _STATUS_ERROR, "", 0, duration_ms, exc)
                    _persist_tool_call(
                        tool_name,
                        raw_args,
                        None,
                        _STATUS_ERROR,
                        duration_ms,
                    )
                else:
                    status, summary, count = _classify_result(tool_name, result)
                    _log_tool_end(tool_name, call_id, status, summary, count, duration_ms)
                    _persist_tool_call(
                        tool_name,
                        raw_args,
                        captured_result,
                        status,
                        duration_ms,
                    )
                if cache_key is not None and exc is None and runtime:
                    # shortcut: same-turn cache misses stock just reduced by order.create
                    runtime.read_results[cache_key] = result

        try:
            tool_fn.invoke = _patched_invoke  # type: ignore[attr-defined]
        except (ValueError, TypeError):
            object.__setattr__(tool_fn, "invoke", _patched_invoke)

    return tool_fn



def observe_tools(tools: Sequence[Any]) -> List[Any]:
    """Apply ``observe_tool`` to a list of tools and return the same list."""
    for tool in tools:
        observe_tool(tool)
    return list(tools)


# ---------------------------------------------------------------------------
# Catalog.search specific detail logger (called from tool_repository)
# ---------------------------------------------------------------------------

def log_catalog_search_detail(
    *,
    run_id: Optional[str] = None,
    query: str,
    sku: Optional[str],
    category: Optional[str],
    top_k: int,
    backend: str,
    candidates_retrieved: int,
    candidates_unique: int,
    supabase_products: int,
    supabase_variants: int,
    final_items: int,
    duration_ms: int,
    status: str,
    top_results: Optional[List[Dict[str, Any]]] = None,
    error: Optional[str] = None,
) -> None:
    """Emit a single DEBUG line with full catalog.search execution details.

    Called from within ``catalog_search`` implementation to give visibility
    into query routing, vector search results and Supabase hydration
    — without polluting INFO logs.
    """
    if _min_level() > logging.DEBUG:
        return
    ctx = _active_ctx.get()
    run = run_id or ctx.run_id
    top_skus: List[str] = []
    if top_results:
        for item in top_results[:_TOP_N_RESULTS]:
            if isinstance(item, dict):
                sku_val = item.get("sku") or item.get("product_id") or "?"
                score = item.get("score") or item.get("relevance_score")
                entry = f"{sku_val}"
                if score is not None:
                    entry += f"({score:.3f})" if isinstance(score, float) else f"({score})"
                top_skus.append(entry)
    logger.debug(
        "[TOOL][run=%s][tool=catalog.search] DETAIL "
        "query=%s sku=%s cat=%s top_k=%s backend=%s "
        "candidates_retrieved=%s candidates_unique=%s "
        "supabase_products=%s supabase_variants=%s "
        "final_items=%s duration_ms=%s status=%s "
        "top=[%s]%s",
        run,
        _sanitize(query, _QUERY_MAX_CHARS),
        sku or "none",
        category or "none",
        top_k,
        backend,
        candidates_retrieved,
        candidates_unique,
        supabase_products,
        supabase_variants,
        final_items,
        duration_ms,
        status,
        ", ".join(top_skus),
        f" error={_sanitize(error, 120)}" if error else "",
    )

