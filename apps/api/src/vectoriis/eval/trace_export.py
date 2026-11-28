"""Schema checked, privacy filtered JSONL traces for completed evaluation turns."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import tempfile
import time
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from vectoriis.agent.guardrails.privacy import _ADDRESS, _BANK, _EMAIL, _ID, _KEYS, _PHONE, _SECRET
from vectoriis.common.privacy import mask_identifiers

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_pii_keys = _KEYS
_secret_keys = {"api_key", "apikey", "token", "secret", "password", "authorization", "access_token", "refresh_token"}
_schema_path = REPO_ROOT / "reference" / "schemas" / "trace_log.schema.json"
with _schema_path.open(encoding="utf-8") as f:
    _schema = json.load(f)
Draft202012Validator.check_schema(_schema)
_validator = Draft202012Validator(_schema)


def project_to_schema(value: Any, schema: dict[str, Any] | None = None) -> Any:
    """Keep only keys the trace schema declares. Open objects such as tool args stay intact."""
    schema = _schema if schema is None else schema
    if isinstance(value, dict) and isinstance(schema.get("properties"), dict):
        return {
            key: project_to_schema(value[key], schema["properties"][key])
            for key in schema["properties"]
            if key in value
        }
    item_schema = schema.get("items")
    if isinstance(value, list) and isinstance(item_schema, dict):
        return [project_to_schema(item, item_schema) for item in value]
    return value


def mask(value: Any) -> Any:
    if isinstance(value, str):
        value = _BANK.sub(r"\1[REDACTED]", value)
        value = _SECRET.sub(r"\1=***", value)
        value = _PHONE.sub("[PHONE]", value)
        value = _ID.sub("[ID]", value)
        value = _ADDRESS.sub(r"\1[ADDRESS]", value)
        return _EMAIL.sub("[EMAIL]", value)
    if isinstance(value, list):
        return [mask(x) for x in value]
    if isinstance(value, dict):
        if isinstance(value.get("key"), str) and value["key"] in _pii_keys and value.get("value") is not None:
            value = {**value, "value": "[REDACTED]"}
        customer_object = any(key in value for key in ("customer_id", "customer_phone", "phone", "honorific"))
        return {
            str(k): (v if (str(k).endswith("_sha256") or k == "customer_fingerprint") and isinstance(v, str) and re.fullmatch(r"[a-f0-9]{64}", v)
                     else "[REDACTED]" if (str(k).lower() in _pii_keys | _secret_keys or (k == "name" and customer_object)) and v is not None else mask(v))
            for k, v in value.items()
        }
    return value


def sensitive_values(value: Any) -> set[str]:
    found = set()
    if isinstance(value, dict):
        customer_object = any(key in value for key in ("customer_id", "phone", "customer_phone", "honorific"))
        for key, item in value.items():
            if (key in _pii_keys or key == "name" and customer_object) and isinstance(item, str) and len(item.strip()) >= 2:
                found.add(item.strip())
            found.update(sensitive_values(item))
    elif isinstance(value, list):
        for item in value:
            found.update(sensitive_values(item))
    return found


def mask_known(value: Any, pii_values=()) -> Any:
    """Mask exported copies, including identities learned from the actual execution."""
    terms = sorted({term.strip() for term in pii_values if isinstance(term, str) and term.strip()}, key=len, reverse=True)
    def redact(item):
        if isinstance(item, str):
            for term in terms:
                # A short bare name ("Thu") is also a common word ("thu hộ COD"): match its exact case.
                word_like = term.isalpha() and len(term) <= 4
                item = re.sub(r"(?<!\w)" + re.escape(term) + r"(?!\w)", "[REDACTED]", item, flags=0 if word_like else re.I)
            return item
        if isinstance(item, list):
            return [redact(child) for child in item]
        if isinstance(item, dict):
            return {key: redact(child) for key, child in item.items()}
        return item
    return redact(mask(value))


def _system_channel(value: Any, key: str | None = None) -> Any:
    """Executed tool args and memory values: real phone/address stay, identifiers and secrets do not."""
    if str(key or "").lower() in _secret_keys and value is not None:
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): _system_channel(item, k) for k, item in value.items()}
    if isinstance(value, list):
        return [_system_channel(item) for item in value]
    if isinstance(value, str):
        value = _SECRET.sub(r"\1=***", value)
    return mask_identifiers(value, key)


def _mask_grading_row(row: dict[str, Any], pii_values=()) -> dict[str, Any]:
    """BTC rules for the graded trace file (answer II.2 and Team 02 question 5).

    ``tool_calls[].args`` and ``memory_writes[].value`` are the system channel. Everything
    else is masked as before, and spoken text also loses bare account numbers.
    """
    cleaned = mask_known(row, pii_values)
    for original, masked in zip(row.get("tool_calls") or [], cleaned.get("tool_calls") or []):
        masked["args"] = _system_channel(original.get("args"))
    for original, masked in zip(row.get("memory_writes") or [], cleaned.get("memory_writes") or []):
        masked["value"] = _system_channel(original.get("value"), original.get("key"))
    for field in ("customer_text", "agent_text"):
        cleaned[field] = mask_identifiers(cleaned[field])
    return cleaned


def _jsonable(value: Any) -> Any:
    """Tool args can hold validated models (order lines). str() would turn them into text the grader cannot read."""
    dump = getattr(value, "model_dump", None)
    return dump(mode="json", exclude_none=True) if callable(dump) else str(value)


def prepare_trace(row: dict[str, Any], *, memory_expected: bool = False, pii_values=()) -> dict[str, Any]:
    """Validate and mask a completed turn for the grading trace.

    The result keeps real phone/address in tool args and memory values. It is only returned to
    the token-authorized evaluation runner and written to trace files, never to logs or the UI.
    """
    row = project_to_schema(json.loads(json.dumps(row, ensure_ascii=False, default=_jsonable)))
    errors = sorted(_validator.iter_errors(row), key=lambda e: list(map(str, e.path)))
    if errors:
        raise ValueError("trace schema: " + "; ".join(f"{list(e.path)}: {e.message}" for e in errors))
    if memory_expected and "memory_writes" not in row:
        raise ValueError("memory_expectation requires memory_writes")
    if "memory_expectation" in row:
        raise ValueError("Internal memory_expectation cannot be exported")
    measured = [value for value in row["latency"].values() if isinstance(value, (int, float))]
    if min(measured) < 0 or row["latency"]["ttft_ms"] > row["latency"]["total_ms"]:
        raise ValueError("Invalid measured latency")
    for write in row.get("memory_writes", []):
        if not {"key", "value", "op", "source", "customer_id"}.issubset(write):
            raise ValueError("Incomplete committed memory write")
        if write["op"] not in {"set", "supersede", "delete"}:
            raise ValueError("Invalid memory write operation")
    cleaned = _mask_grading_row(row, pii_values)
    _validator.validate(cleaned)
    return cleaned


def append_trace(row: dict[str, Any], *, path: str | None = None, memory_expected: bool = False, pretty: bool = True) -> None:
    """Validate a complete, already labeled row and append it atomically."""
    row = prepare_trace(row, memory_expected=memory_expected)
    configured_path = path or os.getenv("SC2026_TRACE_PATH")
    target = (
        Path(configured_path)
        if configured_path
        else REPO_ROOT / "runs" / "trace.jsonl"
    )
    if target.suffix.lower() not in {".json", ".jsonl"}:
        raise ValueError("Trace output must use .json or .jsonl")
    target = target.with_suffix(".jsonl")
    readable_target = target.with_suffix(".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _lock:
        # A process-local lock prevents concurrent requests from interleaving.
        with target.open("a+", encoding="utf-8", newline="\n") as f:
            f.seek(0)
            identity = (row["run_id"], row["config"], row["scenario_id"], row["call"], row["turn"])
            previous_turns = []
            rows = []
            for existing_line in f:
                try:
                    old = json.loads(existing_line)
                except json.JSONDecodeError:
                    raise ValueError("existing trace file contains invalid JSON; refusing append")
                rows.append(old)
                if (old.get("run_id"), old.get("config"), old.get("scenario_id"), old.get("call")) == identity[:4]:
                    previous_turns.append(old.get("turn"))
                    if old.get("turn") == row["turn"] and old != row:
                        raise ValueError("Logical turn already has a different trace row")
            if row["turn"] in previous_turns:
                if pretty:
                    _write_readable_trace(readable_target, rows)
                return  # idempotent retry of this logical evaluation turn
            if previous_turns and row["turn"] < max(previous_turns):
                raise ValueError("out-of-order trace turn")
            f.seek(0, os.SEEK_END)
            f.write(line)
            f.flush()
            if pretty:
                _write_readable_trace(readable_target, rows + [row])


def _write_readable_trace(path: Path, rows: list[dict]) -> None:
    # Editors/antivirus can briefly hold the destination open on Windows.
    # The JSONL above is canonical and already committed; its optional readable
    # copy must not turn a completed agent turn into an infrastructure failure.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        for attempt in range(5):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except OSError as error:
        logger.warning("Readable trace copy could not be updated; canonical JSONL is committed: %s", error)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove readable trace temporary file: %s", temporary)

