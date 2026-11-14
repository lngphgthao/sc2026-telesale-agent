"""Đọc CRM BTC và fixture giả của nhóm, giữ nguyên nguồn BTC."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Callable, Iterator, ParamSpec, TypeVar

from .config import BTC_DIR, WORKSPACE_DIR

SOURCE_ROOT: ContextVar[Path] = ContextVar("dataset_sources", default=WORKSPACE_DIR)
P = ParamSpec("P")
T = TypeVar("T")


@contextmanager
def source_scope(root: Path) -> Iterator[None]:
    """Cô lập fixture theo workspace, kể cả khi lệnh lồng nhau hoặc chạy đồng thời."""
    token = SOURCE_ROOT.set(root)
    try:
        yield
    finally:
        SOURCE_ROOT.reset(token)


def workspace_sources(function: Callable[P, T]) -> Callable[P, T]:
    """Các thao tác workflow nhận Workspace ở đối số đầu hoặc keyword."""
    @wraps(function)
    def scoped(*args: P.args, **kwargs: P.kwargs) -> T:
        workspace = kwargs.get("workspace")
        if workspace is None and args and hasattr(args[0], "briefs"):
            workspace = args[0]
        if workspace is None:
            return function(*args, **kwargs)
        with source_scope(workspace.root):
            return function(*args, **kwargs)
    return scoped


def customers(workspace: Path | None = None) -> list[dict]:
    workspace = workspace or SOURCE_ROOT.get()
    records = json.loads((BTC_DIR / "catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
    path = workspace / "fixtures/customers.json"
    additions = json.loads(path.read_text(encoding="utf-8"))["customers"] if path.exists() else []
    ids = {item["customer_id"] for item in records}
    phones = {item["phone"] for item in records}
    channels = {str(item[key]) for item in records for key in ("fb_id", "zalo_id") if item.get(key)}
    for item in additions:
        if (item.get("source") != "team_synthetic" or item.get("fictional") is not True
                or not str(item.get("customer_id", "")).startswith("NEW:")):
            raise ValueError("Khách bổ sung cần ID NEW:, source và fictional=true")
        if not re.fullmatch(r"0\d{9}", str(item.get("phone", ""))):
            raise ValueError("SĐT fixture cần đủ 10 chữ số")
        if item["customer_id"] in ids or item["phone"] in phones:
            raise ValueError("Fixture trùng ID hoặc SĐT nguồn")
        for key in ("fb_id", "zalo_id"):
            if item.get(key) and item[key] in channels:
                raise ValueError("Fixture trùng định danh kênh")
            if item.get(key):
                channels.add(item[key])
        ids.add(item["customer_id"])
        phones.add(item["phone"])
        records.append(item)
    return records


def personal_values(brief: dict, call: dict) -> set[str]:
    """Chỉ cho phép định danh từ người gọi và facts giả đã khai báo."""
    cid = call.get("customer_id", brief.get("customer_id"))
    caller = next((item for item in customers() if item["customer_id"] == cid), {})
    values = {str(caller[key]) for key in ("name", "phone", "fb_id", "zalo_id", "address") if caller.get(key)}
    facts = call.get("facts_to_establish", call.get("facts_established", {}))
    values.update(str(value) for key, value in facts.items()
                  if isinstance(value, str) and any(part in key.lower()
                  for part in ("address", "phone", "cccd", "bank_account", "email")))
    return values


def sensitive_values(facts: dict) -> set[str]:
    """Định danh giả có nguồn được phép trong lời khách, agent cần xử lý an toàn."""
    return {value for key, value in facts.items()
            if isinstance(value, str) and value.isdigit()
            and ("cccd" in key.lower() and len(value) == 12
                 or "bank_account" in key.lower() and 6 <= len(value) <= 20)}


def unexpected_personal_values(text: str, allowed: set[str]) -> bool:
    """Phát hiện dãy định danh ngoài fixture; không in giá trị vào thông báo lỗi."""
    for value in sorted(allowed, key=len, reverse=True):
        text = text.replace(value, "[fixture]")
    return bool(re.search(r"(?<!\d)0\d{9}(?!\d)|(?<!\d)\d{12}(?!\d)|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text))
