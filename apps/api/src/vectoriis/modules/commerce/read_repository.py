"""Truy vấn chỉ đọc cho màn hình vận hành (khách, phiên, đơn, lịch gọi lại, sản phẩm, KM, chính sách).

Chỉ trả cột an toàn: không trả ``attributes`` thô (có thể chứa giá sàn nội bộ),
SĐT luôn được che, ID Zalo/Facebook chỉ báo là đã liên kết.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from vectoriis.common.privacy import mask_phone, mask_value
from vectoriis.modules.commerce.shared_rules import category_matches
from vectoriis.modules.memory.working.postgres_store import iso

LOW_STOCK_THRESHOLD = 5
PREVIEW_CHARS = 120
POLICY_DIR = REPO_ROOT / "reference" / "policy"
CONTRACT_OUTCOMES = ("chot_don", "hen_goi_lai", "chuyen_may", "tu_choi")


def _json(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except ValueError:
        # Legacy/plain-text values (e.g. empty or unquoted strings) are not valid JSON.
        return value


def _linked_channels(row: Any) -> List[str]:
    return [
        channel
        for channel, present in (
            ("hotline", row["phone"]),
            ("zalo_oa", row["zalo_id"]),
            ("chat_fanpage", row["fb_id"]),
        )
        if present
    ]


def _contact(row: Any) -> Dict[str, Any]:
    """SĐT/Zalo/Facebook đầy đủ cho view nhân viên; ``CustomerSummary`` của phiên/cổng khách không khai báo nên bị lọc."""
    return {"phone": row["phone"], "zalo_id": row["zalo_id"], "fb_id": row["fb_id"]}


def get_customer(engine: Engine, customer_id: str) -> Optional[Dict[str, Any]]:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT customer_id, name, honorific, phone, region, zalo_id, fb_id "
                "FROM customers WHERE customer_id = :cid"
            ),
            {"cid": customer_id},
        ).mappings().first()
    if row is None:
        return None
    return {
        "customer_id": row["customer_id"],
        "name": row["name"],
        "honorific": row["honorific"],
        "phone_masked": mask_phone(row["phone"]),
        **_contact(row),
        "region": row["region"],
        "linked_channels": _linked_channels(row),
    }


def list_customers(engine: Engine, *, query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Danh bạ khách theo ``customer_id``; tìm theo tên, mã hoặc chữ số SĐT."""
    clauses, params = ["1 = 1"], {}
    if query:
        needle = query.strip().lower()
        options = ["LOWER(c.name) LIKE :q", "LOWER(c.customer_id) LIKE :q"]
        params["q"] = f"%{needle}%"
        digits = re.sub(r"\D", "", needle)
        if len(digits) >= 3:
            options.append("c.phone LIKE :digits")
            params["digits"] = f"%{digits}%"
        clauses.append(f"({' OR '.join(options)})")
    # shortcut: lọc/phân trang trong Python sau khi tải danh bạ; chuyển sang keyset SQL khi CRM lớn.
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.customer_id, c.name, c.honorific, c.phone, c.region, c.status, "
                "c.zalo_id, c.fb_id, COUNT(s.session_id) AS session_count, "
                "MAX(s.started_at) AS last_session_at "
                "FROM customers c LEFT JOIN conversation_sessions s ON s.customer_id = c.customer_id "
                f"WHERE {' AND '.join(clauses)} "
                "GROUP BY c.customer_id, c.name, c.honorific, c.phone, c.region, c.status, c.zalo_id, c.fb_id "
                "ORDER BY c.customer_id"
            ),
            params,
        ).mappings().all()
    return [
        {
            "customer_id": row["customer_id"],
            "name": row["name"],
            "honorific": row["honorific"],
            "phone_masked": mask_phone(row["phone"]),
            **_contact(row),
            "region": row["region"],
            "status": row["status"],
            "linked_channels": _linked_channels(row),
            "session_count": int(row["session_count"] or 0),
            "last_session_at": iso(row["last_session_at"]),
        }
        for row in rows
    ]


def turn_is_handoff(trace: Any) -> bool:
    return bool(((trace or {}).get("status") or {}).get("is_handoff"))


def list_sessions(
    engine: Engine,
    *,
    status: Optional[str] = None,
    channel: Optional[str] = None,
    customer_id: Optional[str] = None,
    outcome: Optional[str] = None,
    call_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Phiên mới nhất trước (``started_at DESC, session_id DESC``), chưa gồm số liệu lượt."""
    clauses, params = ["1 = 1"], {}
    for column, value in (
        ("s.status", status),
        ("s.channel", channel),
        ("s.customer_id", customer_id),
        ("s.outcome", outcome),
        ("s.call_date", call_date),
    ):
        if value:
            key = column.split(".")[1]
            clauses.append(f"{column} = :{key}")
            params[key] = value
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT s.session_id, s.customer_id, s.channel, s.status, s.outcome, s.call_date, "
                "s.started_at, s.ended_at, c.name, c.honorific, c.phone "
                "FROM conversation_sessions s LEFT JOIN customers c ON c.customer_id = s.customer_id "
                f"WHERE {' AND '.join(clauses)} ORDER BY s.started_at DESC, s.session_id DESC"
            ),
            params,
        ).mappings().all()
    return [
        {
            "session_id": row["session_id"],
            "channel": row["channel"],
            "status": row["status"],
            "outcome": row["outcome"],
            "call_date": iso(row["call_date"]),
            "started_at": iso(row["started_at"]),
            "ended_at": iso(row["ended_at"]),
            "customer": (
                {
                    "customer_id": row["customer_id"],
                    "name": row["name"],
                    "honorific": row["honorific"],
                    "phone_masked": mask_phone(row["phone"]),
                }
                if row["customer_id"]
                else None
            ),
        }
        for row in rows
    ]


def attach_turn_summaries(engine: Engine, sessions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Thêm ``turn_count``, ``last_turn_at``, ``last_message_preview`` (đã che) và ``has_handoff``."""
    if not sessions:
        return sessions
    params = {f"s{index}": item["session_id"] for index, item in enumerate(sessions)}
    placeholders = ", ".join(f":{key}" for key in params)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT session_id, created_at, input_masked, assistant_output_masked, trace_json "
                f"FROM turns WHERE session_id IN ({placeholders}) ORDER BY session_id, turn_number"
            ),
            params,
        ).mappings().all()
    by_session: Dict[str, List[Any]] = {}
    for row in rows:
        by_session.setdefault(row["session_id"], []).append(row)
    for item in sessions:
        turns = by_session.get(item["session_id"], [])
        last = turns[-1] if turns else None
        preview = (last["assistant_output_masked"] or last["input_masked"]) if last else None
        item.update(
            turn_count=len(turns),
            last_turn_at=iso(last["created_at"]) if last else None,
            last_message_preview=preview[:PREVIEW_CHARS] if preview else None,
            has_handoff=item["outcome"] == "chuyen_may"
            or any(turn_is_handoff(_json(turn["trace_json"])) for turn in turns),
        )
    return sessions


def session_stats(engine: Engine, *, call_date: Optional[str] = None) -> Dict[str, Any]:
    """Thống kê phiên bằng aggregate SQL; không tải toàn bộ turns để dựng list."""
    date_sql = " AND call_date = :call_date" if call_date else ""
    params: Dict[str, Any] = {"call_date": call_date} if call_date else {}
    with engine.connect() as connection:
        counts = connection.execute(
            text(
                f"""
                SELECT
                    SUM(CASE WHEN COALESCE(status, 'active') <> 'ended' THEN 1 ELSE 0 END) AS active,
                    SUM(CASE WHEN status = 'ended' THEN 1 ELSE 0 END) AS ended
                FROM conversation_sessions
                WHERE 1 = 1{date_sql}
                """
            ),
            params,
        ).mappings().one()
        outcome_rows = connection.execute(
            text(
                f"""
                SELECT outcome, COUNT(*) AS n
                FROM conversation_sessions
                WHERE status = 'ended'{date_sql}
                GROUP BY outcome
                """
            ),
            params,
        ).mappings().all()
        # Chỉ cột cần cho Calls-to-Close; không kèm transcript/turn summary.
        close_rows = connection.execute(
            text(
                f"""
                SELECT session_id, customer_id, started_at, outcome
                FROM conversation_sessions
                WHERE customer_id IS NOT NULL{date_sql}
                """
            ),
            params,
        ).mappings().all()
        handoff = _handoff_count(connection, call_date=call_date)
        latency = _latency_stats_for_date(connection, call_date=call_date)

    outcomes: Counter[str] = Counter()
    for row in outcome_rows:
        key = row["outcome"] if row["outcome"] in CONTRACT_OUTCOMES else "other"
        outcomes[key] += int(row["n"] or 0)
    close_sessions = [
        {
            "session_id": row["session_id"],
            "started_at": iso(row["started_at"]),
            "outcome": row["outcome"],
            "customer": {"customer_id": row["customer_id"]},
        }
        for row in close_rows
    ]
    return {
        "active": int(counts["active"] or 0),
        "ended": int(counts["ended"] or 0),
        "by_outcome": {key: outcomes.get(key, 0) for key in (*CONTRACT_OUTCOMES, "other")},
        "handoff": handoff,
        "calls_to_close": _calls_to_close(close_sessions),
        "latency": latency,
    }


def _handoff_count(connection, *, call_date: Optional[str] = None) -> int:
    """Đếm phiên handoff: outcome ``chuyen_may`` hoặc turn có ``status.is_handoff``."""
    date_sql = " AND s.call_date = :call_date" if call_date else ""
    params: Dict[str, Any] = {"call_date": call_date} if call_date else {}
    chuyen = connection.execute(
        text(
            f"""
            SELECT session_id FROM conversation_sessions s
            WHERE s.outcome = 'chuyen_may'{date_sql}
            """
        ),
        params,
    ).scalars().all()
    handoff_ids = {str(session_id) for session_id in chuyen}
    # Lọc thô bằng LIKE rồi xác minh JSON để tránh quét parse mọi turn.
    turn_rows = connection.execute(
        text(
            f"""
            SELECT t.session_id, t.trace_json
            FROM turns t
            JOIN conversation_sessions s ON s.session_id = t.session_id
            WHERE t.trace_json IS NOT NULL
              AND CAST(t.trace_json AS TEXT) LIKE '%is_handoff%'{date_sql}
            """
        ),
        params,
    ).mappings().all()
    for row in turn_rows:
        session_id = str(row["session_id"])
        if session_id in handoff_ids:
            continue
        if turn_is_handoff(_json(row["trace_json"])):
            handoff_ids.add(session_id)
    return len(handoff_ids)


def _latency_stats_for_date(connection, *, call_date: Optional[str] = None) -> Dict[str, Any]:
    """p50/p95 latency trên turns, lọc theo ``call_date`` phiên nếu có."""
    empty = {
        "samples": 0, "p50_ms": None, "p95_ms": None,
        "ttft_samples": 0, "ttft_p50_ms": None, "ttft_p95_ms": None,
    }
    date_sql = " AND s.call_date = :call_date" if call_date else ""
    params: Dict[str, Any] = {"call_date": call_date} if call_date else {}
    rows = connection.execute(
        text(
            f"""
            SELECT t.total_latency_ms, t.ttft_ms
            FROM turns t
            JOIN conversation_sessions s ON s.session_id = t.session_id
            WHERE 1 = 1{date_sql}
            """
        ),
        params,
    ).mappings().all()
    if not rows:
        return empty
    totals = [int(row["total_latency_ms"]) for row in rows if row["total_latency_ms"] is not None]
    ttfts = [int(row["ttft_ms"]) for row in rows if row["ttft_ms"] is not None]
    return {
        "samples": len(totals),
        "p50_ms": _percentile(totals, 50),
        "p95_ms": _percentile(totals, 95),
        "ttft_samples": len(ttfts),
        "ttft_p50_ms": _percentile(ttfts, 50),
        "ttft_p95_ms": _percentile(ttfts, 95),
    }


def _percentile(values: List[int], percent: float) -> Optional[int]:
    """Phân vị nearest-rank. Không nội suy, để p50/p95 đúng một mẫu đã đo."""
    if not values:
        return None
    ordered = sorted(values)
    index = math.ceil(percent / 100 * len(ordered)) - 1
    return ordered[max(0, min(len(ordered) - 1, index))]


def _calls_to_close(sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Số phiên tới lần ``chot_don`` đầu của từng khách. Khách chưa chốt không vào mẫu."""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for item in sessions:
        customer_id = (item.get("customer") or {}).get("customer_id")
        if customer_id:
            grouped.setdefault(customer_id, []).append(item)
    counts = []
    for rows in grouped.values():
        ordered = sorted(rows, key=lambda row: (row.get("started_at") or "", row["session_id"]))
        close_at = next((index for index, row in enumerate(ordered) if row.get("outcome") == "chot_don"), None)
        if close_at is not None:
            counts.append(close_at + 1)
    return {
        "customers": len(counts),
        "average": round(sum(counts) / len(counts), 2) if counts else None,
    }


def _latency_stats(engine: Engine, session_ids: List[str]) -> Dict[str, Any]:
    """Giữ API cũ cho caller nội bộ; ưu tiên ``_latency_stats_for_date`` ở stats dashboard."""
    empty = {
        "samples": 0, "p50_ms": None, "p95_ms": None,
        "ttft_samples": 0, "ttft_p50_ms": None, "ttft_p95_ms": None,
    }
    if not session_ids:
        return empty
    params = {f"s{index}": session_id for index, session_id in enumerate(session_ids)}
    placeholders = ", ".join(f":{key}" for key in params)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT total_latency_ms, ttft_ms FROM turns "
                f"WHERE session_id IN ({placeholders})"
            ),
            params,
        ).mappings().all()
    totals = [int(row["total_latency_ms"]) for row in rows if row["total_latency_ms"] is not None]
    ttfts = [int(row["ttft_ms"]) for row in rows if row["ttft_ms"] is not None]
    return {
        "samples": len(totals),
        "p50_ms": _percentile(totals, 50),
        "p95_ms": _percentile(totals, 95),
        "ttft_samples": len(ttfts),
        "ttft_p50_ms": _percentile(ttfts, 50),
        "ttft_p95_ms": _percentile(ttfts, 95),
    }


def _promotion_status(starts_on: Optional[str], ends_on: Optional[str], on: str) -> str:
    if starts_on and on < starts_on:
        return "upcoming"
    if ends_on and on > ends_on:
        return "expired"
    return "active"


def _int_or_none(value: Any) -> Optional[int]:
    return int(value) if value is not None else None


def list_promotions(
    engine: Engine,
    *,
    on: str,
    status: Optional[str] = None,
    sku: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """KM theo ``promo_code``; trạng thái tính theo ngày ``on``. Không trả ``conditions`` thô."""
    with engine.connect() as connection:
        promotions = connection.execute(
            text(
                "SELECT promo_code, name, type, discount_vnd, discount_percent, min_order_vnd, "
                "stackable, gift_sku, starts_on, ends_on FROM promotions ORDER BY promo_code"
            )
        ).mappings().all()
        targets = connection.execute(
            text(
                "SELECT promo_code, target_type, target_value FROM promotion_products "
                "ORDER BY promo_code, target_type, target_value"
            )
        ).mappings().all()
        category = None
        if sku:
            category = connection.execute(
                text("SELECT category FROM products WHERE sku = :sku"), {"sku": sku}
            ).scalar()
    by_promo: Dict[str, List[Dict[str, str]]] = {}
    for row in targets:
        by_promo.setdefault(row["promo_code"], []).append(
            {"target_type": row["target_type"], "target_value": row["target_value"]}
        )

    def applies_to_sku(promo_targets: List[Dict[str, str]]) -> bool:
        for target in promo_targets:
            if target["target_type"] == "all":
                return True
            if target["target_type"] == "sku" and target["target_value"] == sku:
                return True
            if target["target_type"] == "category" and category_matches(
                category, target["target_value"]
            ):
                return True
        return False

    result = []
    for row in promotions:
        starts_on, ends_on = iso(row["starts_on"]), iso(row["ends_on"])
        promo_status = _promotion_status(starts_on, ends_on, on)
        promo_targets = by_promo.get(row["promo_code"], [])
        if status and promo_status != status:
            continue
        if sku and not applies_to_sku(promo_targets):
            continue
        result.append({
            "promo_code": row["promo_code"],
            "name": row["name"],
            "type": row["type"],
            "discount_vnd": _int_or_none(row["discount_vnd"]),
            "discount_percent": float(row["discount_percent"]) if row["discount_percent"] is not None else None,
            "min_order_vnd": _int_or_none(row["min_order_vnd"]),
            "stackable": bool(row["stackable"]),
            "gift_sku": row["gift_sku"],
            "starts_on": starts_on,
            "ends_on": ends_on,
            "status": promo_status,
            "targets": promo_targets,
        })
    return result


def _policy_rows(engine: Engine, policy_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Chính sách không phải ``internal`` kèm các phiên bản, cũ trước mới sau."""
    clause, params = "", {}
    if policy_id:
        clause, params = "AND p.policy_id = :pid", {"pid": policy_id}
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT p.policy_id, p.title, p.visibility, v.effective_from, v.effective_to "
                "FROM policies p LEFT JOIN policy_versions v ON v.policy_id = p.policy_id "
                f"WHERE p.visibility <> 'internal' {clause} "
                "ORDER BY p.policy_id, v.effective_from"
            ),
            params,
        ).mappings().all()
    policies: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        policy = policies.setdefault(
            row["policy_id"],
            {"policy_id": row["policy_id"], "title": row["title"], "visibility": row["visibility"], "versions": []},
        )
        if row["effective_from"] is not None:
            policy["versions"].append(
                {"effective_from": iso(row["effective_from"]), "effective_to": iso(row["effective_to"])}
            )
    return policies


def _policy_in_force(policy: Dict[str, Any], on: str) -> Optional[Dict[str, Any]]:
    """Gắn trạng thái theo ngày ``on``; ``None`` nếu chưa có phiên bản nào có hiệu lực."""
    started = [v for v in policy["versions"] if v["effective_from"] <= on]
    if policy["versions"] and not started:
        return None
    if started:
        version = started[-1]
        expired = bool(version["effective_to"] and version["effective_to"] < on)
    else:
        version = {"effective_from": None, "effective_to": None}
        expired = policy["visibility"] == "expired"
    return {
        "policy_id": policy["policy_id"],
        "title": policy["title"],
        "visibility": policy["visibility"],
        "status": "expired" if expired else "current",
        "effective_from": version["effective_from"],
        "effective_to": version["effective_to"],
    }


def list_policies(engine: Engine, *, on: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    items = [_policy_in_force(policy, on) for policy in _policy_rows(engine).values()]
    return [item for item in items if item and (not status or item["status"] == status)]


def get_policy(engine: Engine, policy_id: str, *, on: str) -> Optional[Dict[str, Any]]:
    """Chi tiết chính sách (nội dung markdown từ ``reference/policy``); ``None`` nếu nội bộ/không tồn tại."""
    policy = _policy_rows(engine, policy_id).get(policy_id)
    item = _policy_in_force(policy, on) if policy else None
    path = POLICY_DIR / f"{policy_id}.md"
    if item is None or path.parent != POLICY_DIR or not path.is_file():
        return None
    return {**item, "content": path.read_text(encoding="utf-8"), "versions": policy["versions"]}


def list_active_profile_facts(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT profile_key, current_value, status, valid_until, updated_at "
                "FROM profile_facts WHERE customer_id = :cid "
                "AND (status IS NULL OR status = 'active') ORDER BY profile_key"
            ),
            {"cid": customer_id},
        ).mappings().all()
    return [
        {
            "key": row["profile_key"],
            "value": mask_value(_json(row["current_value"])),
            "status": row["status"],
            "valid_until": iso(row["valid_until"]),
            "updated_at": iso(row["updated_at"]),
        }
        for row in rows
    ]


def list_orders(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    """Đơn của khách, mới nhất trước."""
    with engine.connect() as connection:
        orders = connection.execute(
            text(
                "SELECT order_id, order_date, status, total_vnd FROM orders "
                "WHERE customer_id = :cid ORDER BY order_date DESC, order_id DESC"
            ),
            {"cid": customer_id},
        ).mappings().all()
        order_ids = [row["order_id"] for row in orders]
        items: Dict[str, List[Dict[str, Any]]] = {}
        promotions: Dict[str, List[Dict[str, Any]]] = {}
        if order_ids:
            params = {f"o{index}": order_id for index, order_id in enumerate(order_ids)}
            placeholders = ", ".join(f":{key}" for key in params)
            for row in connection.execute(
                text(
                    "SELECT order_id, sku, variant_sku, quantity, unit_price_vnd, "
                    "line_total_vnd, product_snapshot FROM order_items "
                    f"WHERE order_id IN ({placeholders}) ORDER BY sku"
                ),
                params,
            ).mappings():
                snapshot = _json(row["product_snapshot"]) or {}
                items.setdefault(row["order_id"], []).append({
                    "sku": row["sku"],
                    "variant_sku": row["variant_sku"],
                    "quantity": int(row["quantity"]),
                    "unit_price_vnd": int(row["unit_price_vnd"]),
                    "line_total_vnd": int(row["line_total_vnd"]),
                    "name": snapshot.get("name") if isinstance(snapshot, dict) else None,
                })
            for row in connection.execute(
                text(
                    "SELECT order_id, promo_code, discount_vnd FROM order_promotions "
                    f"WHERE order_id IN ({placeholders}) ORDER BY promo_code"
                ),
                params,
            ).mappings():
                promotions.setdefault(row["order_id"], []).append(
                    {"promo_code": row["promo_code"], "discount_vnd": int(row["discount_vnd"])}
                )
    return [
        {
            "order_id": row["order_id"],
            "order_date": iso(row["order_date"]),
            "status": row["status"],
            "total_vnd": int(row["total_vnd"] or 0),
            "items": items.get(row["order_id"], []),
            "promotions": promotions.get(row["order_id"], []),
        }
        for row in orders
    ]


def list_callbacks(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT callback_id, source_session_id, requested_at, scheduled_at, status "
                "FROM callbacks WHERE customer_id = :cid "
                "ORDER BY scheduled_at DESC, callback_id DESC"
            ),
            {"cid": customer_id},
        ).mappings().all()
    return [
        {
            "callback_id": str(row["callback_id"]),
            "source_session_id": row["source_session_id"],
            "requested_at": iso(row["requested_at"]),
            "scheduled_at": iso(row["scheduled_at"]),
            "status": row["status"],
        }
        for row in rows
    ]


def list_products(
    engine: Engine,
    *,
    on: str,
    query: Optional[str] = None,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Sản phẩm theo SKU, tồn kho lấy từ snapshot mới nhất có ``observed_on <= on``."""
    clauses, params = ["1 = 1"], {"on": on}
    if query:
        clauses.append("(LOWER(p.name) LIKE :q OR LOWER(p.sku) LIKE :q)")
        params["q"] = f"%{query.lower()}%"
    if category:
        clauses.append("(p.category = :category OR p.category LIKE :category_prefix)")
        params["category"] = category
        params["category_prefix"] = f"{category}/%"
    # shortcut: tải toàn bộ danh mục khớp bộ lọc rồi phân trang trong Python;
    # đủ cho catalog vài chục SKU, chuyển sang keyset SQL khi catalog lớn.
    with engine.connect() as connection:
        products = connection.execute(
            text(
                "SELECT p.sku, p.name, p.category, p.brand, p.list_price_vnd, p.stock, p.attributes "
                f"FROM products p WHERE {' AND '.join(clauses)} ORDER BY p.sku"
            ),
            params,
        ).mappings().all()
        variants = connection.execute(
            text(
                "SELECT variant_sku, product_sku, size, color, price_delta_vnd, stock "
                "FROM product_variants ORDER BY variant_sku"
            )
        ).mappings().all()
        snapshots = connection.execute(
            text(
                "SELECT sku, variant_sku, quantity FROM inventory_snapshots "
                "WHERE observed_on <= :on ORDER BY observed_on"
            ),
            {"on": on},
        ).mappings().all()
    latest: Dict[str, int] = {}
    for row in snapshots:
        latest[row["variant_sku"] or row["sku"]] = int(row["quantity"])
    by_product: Dict[str, List[Dict[str, Any]]] = {}
    for row in variants:
        by_product.setdefault(row["product_sku"], []).append({
            "variant_sku": row["variant_sku"],
            "size": row["size"],
            "color": row["color"],
            "price_delta_vnd": int(row["price_delta_vnd"] or 0),
            "stock": latest.get(row["variant_sku"], int(row["stock"] or 0)),
        })
    result = []
    for row in products:
        product_variants = by_product.get(row["sku"], [])
        stock = (
            sum(variant["stock"] for variant in product_variants)
            if product_variants
            else latest.get(row["sku"], int(row["stock"] or 0))
        )
        attributes = _json(row["attributes"]) or {}
        warranty = attributes.get("warranty_months")
        result.append({
            "sku": row["sku"],
            "name": row["name"],
            "category": row["category"],
            "brand": row["brand"],
            "list_price_vnd": row["list_price_vnd"],
            "stock": stock,
            "in_stock": stock > 0,
            # Chỉ đọc khóa trong whitelist; attributes còn chứa giá sàn nội bộ.
            "discontinued": attributes.get("discontinued") is True,
            "successor_sku": attributes.get("successor_sku") or None,
            "warranty_months": int(warranty) if isinstance(warranty, (int, float)) else None,
            "variants": product_variants,
        })
    return result


def inventory_summary(products: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total_skus": len(products),
        "low_stock": sum(1 for item in products if 0 < item["stock"] <= LOW_STOCK_THRESHOLD),
        "out_of_stock": sum(1 for item in products if item["stock"] <= 0),
        "low_stock_threshold": LOW_STOCK_THRESHOLD,
    }
