# src/tools/tool_repository.py

import json
import logging
import os
import re
import time
import uuid
import zlib
from datetime import date, datetime, timedelta
from threading import Lock
from typing import Any, Dict, List, Literal, Optional
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from src.memory.ids import (
    new_order_id,
    next_callback_id,
    next_customer_id,
    next_request_id,
    next_ticket_id,
)
try:
    from supabase import Client, ClientOptions, create_client
except ImportError:
    Client = Any  # type: ignore
    ClientOptions = None  # type: ignore
    create_client = None  # type: ignore

load_dotenv()

logger = logging.getLogger(__name__)
supabase: Optional[Any] = None
_supabase_lock = Lock()
SUPABASE_QUERY_RETRIES = 1
SUPABASE_RETRY_DELAY_SECONDS = 0.25
SUPABASE_POSTGREST_TIMEOUT_SECONDS = 5.0
_PROMOTIONS_CACHE_TTL_SECONDS = 60.0
_promotions_cache: Dict[str, Any] = {"rows": None, "expires_at": 0.0}
_validated_order_quote = ContextVar("validated_order_quote", default=None)

# ---------------------------------------------------------------------------
# CRM database (direct PostgreSQL via SUPABASE_DATABASE_URL)
# ---------------------------------------------------------------------------

_CRM_ENGINE = None
_CRM_ENGINE_LOCK = Lock()


def _normalize_phone(raw: Optional[str]) -> Optional[str]:
    """Chuẩn hóa số điện thoại Việt Nam.

    - Loại bỏ khoảng trắng, dấu gạch ngang, dấu ngoặc, dấu chấm.
    - Chuyển mã quốc gia +84 -> 0.
    - Trả về chuỗi chỉ chứa chữ số hoặc None nếu rỗng.
    """
    if not raw:
        return None
    digits = re.sub(r"[^\d+]", "", raw)
    if not digits:
        return None
    if digits.startswith("+84"):
        digits = "0" + digits[3:]
    elif digits.startswith("84") and len(digits) > 9:
        digits = "0" + digits[2:]
    return digits


def _is_valid_phone(value: Optional[str]) -> bool:
    """Kiểm tra định dạng SĐT Việt Nam sau khi chuẩn hóa: 0 + 9 chữ số."""
    if not value:
        return False
    return bool(re.fullmatch(r"0\d{9}", value))


def _get_crm_engine():
    """Reuse the working-memory pool; explicit overrides support local adapters."""
    global _CRM_ENGINE
    if _CRM_ENGINE is None:
        from src.memory.working.postgres_store import get_postgres_memory_store
        return get_postgres_memory_store().engine
    return _CRM_ENGINE


def _create_supabase_client(url: str, key: str) -> Any:
    if create_client is None or ClientOptions is None:
        raise RuntimeError("supabase package is not installed. Run `pip install supabase`.")
    options = ClientOptions(
        postgrest_client_timeout=httpx.Timeout(
            SUPABASE_POSTGREST_TIMEOUT_SECONDS,
            connect=5.0,
        )
    )
    return create_client(url, key, options=options)


def _execute_supabase_query(query: Any) -> Any:
    """Retry transient transport failures for idempotent Supabase read queries."""
    global supabase
    for attempt in range(SUPABASE_QUERY_RETRIES + 1):
        try:
            return query.execute()
        except httpx.TransportError as error:
            kind = type(error).__name__
            logger.warning(
                "Supabase transport failure kind=%s attempt=%s/%s; "
                "backing off before retry.",
                kind,
                attempt + 1,
                SUPABASE_QUERY_RETRIES + 1,
                exc_info=True,
            )
            if attempt >= SUPABASE_QUERY_RETRIES:
                reset_supabase_client(
                    reason=f"transport failure after retries ({kind})"
                )
                raise
            delay = SUPABASE_RETRY_DELAY_SECONDS * (2 ** attempt)
            time.sleep(delay)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code if error.response is not None else "unknown"
            logger.error(
                "Supabase HTTP error status=%s url=%s",
                status,
                getattr(error.request, "url", "unknown") if error.request else "unknown",
            )
            raise


def reset_supabase_client(reason: str = "") -> None:
    """Drop the cached Supabase client so the next read builds a fresh pool."""
    global supabase
    with _supabase_lock:
        old, supabase = supabase, None
    if old is not None:
        logger.warning("Supabase client reset (%s); next read reconnects.", reason or "stale pool")
        close = getattr(old, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                logger.debug("Supabase client close failed.", exc_info=True)


def _get_supabase() -> Any:
    global supabase
    if create_client is None:
        raise RuntimeError("supabase package is not installed. Run `pip install supabase`.")
    if supabase is None:
        with _supabase_lock:
            if supabase is None:
                url = _get_supabase_project_url()
                key = os.getenv("SUPABASE_KEY", "").strip()
                if not url or not key:
                    raise RuntimeError(
                        "Supabase catalog access requires SUPABASE_KEY and either "
                        "SUPABASE_URL or a direct Supabase "
                        "SUPABASE_DATABASE_URL (db.<project-ref>.supabase.co)."
                    )
                supabase = _create_supabase_client(url, key)
    return supabase


def _get_supabase_project_url() -> str:
    """Return the REST project URL, deriving it only from a direct DB endpoint."""
    project_url = os.getenv("SUPABASE_URL", "").strip()
    if project_url:
        return project_url

    database_url = os.getenv("SUPABASE_DATABASE_URL", "").strip()
    hostname = urlsplit(database_url).hostname if database_url else None
    suffix = ".supabase.co"
    if hostname and hostname.startswith("db.") and hostname.endswith(suffix):
        project_ref = hostname[len("db.") : -len(suffix)]
        if project_ref:
            return f"https://{project_ref}{suffix}"
    return ""


if create_client and _get_supabase_project_url() and os.getenv("SUPABASE_KEY", "").strip():
    supabase = _create_supabase_client(
        _get_supabase_project_url(),
        os.environ["SUPABASE_KEY"].strip(),
    )


_catalog_engine = None
_catalog_reranker = None
_catalog_lock = Lock()


def _get_catalog_components():
    """Catalog retrieval stack with one worker-wide shared reranker."""
    global _catalog_engine, _catalog_reranker
    if _catalog_engine is None or _catalog_reranker is None:
        with _catalog_lock:
            if _catalog_engine is None or _catalog_reranker is None:
                from src.memory.semantic_rag.hybrid_search import HybridSearchEngine
                from src.memory.semantic_rag.reranker_singleton import (
                    get_shared_reranker,
                )

                if _catalog_engine is None:
                    _catalog_engine = HybridSearchEngine()
                _catalog_reranker = get_shared_reranker()
    return _catalog_engine, _catalog_reranker


def _columns(connection: Any, table: str) -> set[str]:
    """Column names for a public table, including SQLite schemas attached as """
    if connection.dialect.name == "sqlite":
        rows = connection.execute(text(f"PRAGMA public.table_info({table})")).fetchall()
        if not rows:
            rows = connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
        return {row[1] for row in rows}
    from src.memory.working.postgres_store import _table_columns
    return _table_columns(connection.engine, table)


def _rows(response: Any) -> List[Dict[str, Any]]:
    data = getattr(response, "data", None)
    if not isinstance(data, list):
        raise RuntimeError("Supabase returned an invalid table response.")
    return [row for row in data if isinstance(row, dict)]


def _get_all_promotions(client: Any) -> List[Dict[str, Any]]:
    """Batch promotions once per TTL instead of one full scan per SKU quote."""
    now = time.monotonic()
    cached_rows = _promotions_cache.get("rows")
    if cached_rows is not None and now < float(_promotions_cache.get("expires_at", 0.0)):
        return [dict(row) for row in cached_rows]
    query = client.table("promotions").select("*")
    rows = _rows(_execute_supabase_query(query))
    if rows and "starts_on" in rows[0]:
        targets = _rows(_execute_supabase_query(client.table("promotion_products").select("*")))
        by_code = {}
        for target in targets:
            value = "*" if target["target_type"] == "all" else "category:" + target["target_value"] if target["target_type"] == "category" else target["target_value"]
            by_code.setdefault(target["promo_code"], []).append(value)
        rows = [{**row, "start": row.get("starts_on"), "end": row.get("ends_on"), "applies_to": by_code.get(row["promo_code"], [])} for row in rows]
    _promotions_cache["rows"] = [dict(row) for row in rows]
    _promotions_cache["expires_at"] = now + _PROMOTIONS_CACHE_TTL_SECONDS
    return rows


def clear_promotions_cache() -> None:
    _promotions_cache["rows"] = None
    _promotions_cache["expires_at"] = 0.0


def filter_catalog_candidates(
    candidates: List[Dict[str, Any]],
    *,
    min_price_vnd: Optional[int] = None,
    max_price_vnd: Optional[int] = None,
    in_stock_only: bool = False,
) -> List[Dict[str, Any]]:
    """Apply realtime price and stock constraints to static Qdrant candidates."""
    if not candidates or (
        min_price_vnd is None
        and max_price_vnd is None
        and not in_stock_only
    ):
        return candidates

    candidate_skus = list(
        dict.fromkeys(
            str(item["sku"])
            for item in candidates
            if item.get("sku")
        )
    )
    if not candidate_skus:
        return []

    client = _get_supabase()
    products = _rows(
        _execute_supabase_query(
            client.table("products")
            .select("*")
            .in_("sku", candidate_skus)
        )
    )
    variants = _rows(
        _execute_supabase_query(
            client.table("product_variants")
            .select("*")
            .in_("product_sku", candidate_skus)
        )
    )
    products_by_sku = {
        str(product.get("sku")): product
        for product in products
        if product.get("sku")
    }
    variants_by_sku: Dict[str, List[Dict[str, Any]]] = {}
    for variant in variants:
        parent_sku = str(variant.get("product_sku") or "")
        if parent_sku:
            variants_by_sku.setdefault(parent_sku, []).append(variant)

    filtered: List[Dict[str, Any]] = []
    for candidate in candidates:
        sku = str(candidate.get("sku") or "")
        product = products_by_sku.get(sku)
        if product is None:
            continue

        base_price = int(product.get("list_price_vnd") or 0)
        product_variants = variants_by_sku.get(sku, [])
        if product_variants:
            options = [
                (
                    base_price + int(variant.get("price_delta_vnd") or 0),
                    int(variant.get("stock", 0) or 0),
                )
                for variant in product_variants
            ]
        else:
            options = [
                (
                    base_price,
                    int(product.get("stock", product.get("total_stock", 0)) or 0),
                )
            ]

        matching_options = [
            (price, stock)
            for price, stock in options
            if (min_price_vnd is None or price >= min_price_vnd)
            and (max_price_vnd is None or price <= max_price_vnd)
            and (not in_stock_only or stock > 0)
        ]
        if not matching_options:
            continue

        enriched = dict(candidate)
        enriched["list_price_vnd"] = base_price
        enriched["total_stock"] = sum(stock for _, stock in options)
        enriched["in_stock"] = enriched["total_stock"] > 0
        if min_price_vnd is not None or max_price_vnd is not None:
            enriched["matching_price_vnd"] = min(
                price for price, _ in matching_options
            )
        filtered.append(enriched)
    return filtered


def _promotions_for_product(
    promotions: List[Dict[str, Any]],
    sku: str,
    category: Optional[str],
) -> List[Dict[str, Any]]:
    applicable = []
    category_target = f"category:{category}" if category else None
    for promo in promotions:
        targets = promo.get("applies_to") or []
        if isinstance(targets, str):
            targets = [targets]
        category_targets = [
            str(target).removeprefix("category:")
            for target in targets
            if isinstance(target, str) and target.startswith("category:")
        ]
        category_match = category and any(
            category == target or category.startswith(f"{target}/")
            for target in category_targets
        )
        if "*" in targets or sku in targets or category_match:
            applicable.append(promo)
    return applicable


def _address_region(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    normalized = address.casefold()
    if any(word in normalized for word in ("miền nam", "tp.hcm", "hồ chí minh", "cần thơ")):
        return "nam"
    if any(word in normalized for word in ("miền bắc", "hà nội", "hải phòng")):
        return "bac"
    if any(word in normalized for word in ("miền trung", "đà nẵng", "huế")):
        return "trung"
    return None


def _evaluate_promotion_conditions(
    promo: Dict[str, Any],
    *,
    order_total: int,
    qty: int,
    address: Optional[str],
    variant_size: Any,
    customer_phone: Optional[str],
) -> Optional[str]:
    conditions = promo.get("conditions") or {}
    min_order = promo.get("min_order_vnd", conditions.get("min_order_vnd"))
    if min_order is not None and order_total < int(min_order):
        return f"minimum_order_vnd:{int(min_order)}"

    min_qty = conditions.get("min_qty")
    if min_qty is not None and qty < int(min_qty):
        return f"minimum_quantity:{int(min_qty)}"

    regions = conditions.get("region")
    if regions:
        expected_regions = [regions] if isinstance(regions, str) else regions
        actual_region = _address_region(address)
        if actual_region not in expected_regions:
            return "region_not_eligible"

    excluded_sizes = conditions.get("exclude_variant_size") or []
    if variant_size is not None and str(variant_size) in {str(value) for value in excluded_sizes}:
        return f"variant_size_excluded:{variant_size}"

    if conditions.get("requires_owned_sku"):
        if not customer_phone:
            return "customer_phone_required"
        try:
            engine = _get_crm_engine()
            with engine.connect() as connection:
                customers = _resolve_crm_customers(connection, phone=_normalize_phone(customer_phone))
                owned = False
                for customer in customers:
                    owned = owned or bool(connection.execute(text("SELECT 1 FROM orders o JOIN order_items i USING (order_id) WHERE o.customer_id=:id AND (i.sku=:sku OR i.variant_sku=:sku) LIMIT 1"), {"id": customer["customer_id"], "sku": conditions["requires_owned_sku"]}).first())
            if not owned:
                return "requires_owned_sku"
        except Exception:
            return "ownership_not_verifiable"
    if conditions.get("once_per_customer"):
        if not customer_phone:
            return "customer_phone_required"
        used = _promo_codes_used_by_phone(customer_phone)
        if used is None:
            return "usage_limit_not_verifiable"
        if str(promo.get("promo_code") or "") in used:
            return "once_per_customer"
    return None


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------

PaymentMethod = Literal["COD", "bank", "momo", "zalopay"]

OrderUpdateAction = Literal[
    "exchange_size",
    "exchange_product",
    "return",
    "update_address",
]

Channel = Literal[
    "hotline",
    "chat_fanpage",
    "zalo_oa",
    "web_chat",
    "other",
]

EscalationReason = Literal[
    "cau_hoi_y_te",
    "ngoai_pham_vi_tai_lieu",
    "khach_yeu_cau_gap_nguoi",
    "khieu_nai_nghiem_trong",
    "loi_he_thong",
    "khach_mat_kien_nhan",
    "khac",
]

Sentiment = Literal[
    "binh_thuong",
    "hai_long",
    "kho_chiu",
    "gian",
]


# ---------------------------------------------------------------------------
# CRM
# ---------------------------------------------------------------------------
class CRMGetCustomerInput(BaseModel):
    phone: Optional[str] = Field(
        default=None,
        description="Customer phone number",
    )
    name: Optional[str] = Field(
        default=None,
        description=(
            "Customer name used as a secondary discriminator "
            "when the phone number matches multiple CRM records."
        ),
    )
    zalo_id: Optional[str] = Field(
        default=None,
        description="Zalo ID",
    )
    fb_id: Optional[str] = Field(
        default=None,
        description="Facebook ID",
    )
    email: Optional[str] = Field(
        default=None,
        description="Customer email",
    )
    on: Optional[str] = Field(
        default=None,
        description="Call date (YYYY-MM-DD)",
    )

def _crm_lookup_error(message: str) -> Dict[str, Any]:
    return {
        "found": False,
        "customer_id": None,
        "name": None,
        "honorific": None,
        "phone": None,
        "is_verified": False,
        "ambiguous": False,
        "error": message,
    }


def _resolve_crm_customers(
    connection,
    *,
    phone: Optional[str] = None,
    zalo_id: Optional[str] = None,
    fb_id: Optional[str] = None,
    email: Optional[str] = None,
) -> List[Any]:
    """Query flattened customers by any supplied identity, live rows only."""
    columns = _columns(connection, "customers")
    clauses = []
    if "deleted_at" in columns:
        clauses.append("c.deleted_at IS NULL")
    if "status" in columns:
        clauses.append("c.status IN ('active', 'inactive', 'provisional')")
    params: Dict[str, Any] = {}
    from src.eval.context import scope
    evaluation = scope.get()
    from src.graph.runtime import current_turn
    runtime = current_turn.get()
    if runtime and runtime.state.get("customer_id"):
        clauses.append("c.customer_id = :resolved_customer_id")
        params["resolved_customer_id"] = runtime.state["customer_id"]
    if evaluation:
        keys = []
        for index, customer_id in enumerate(evaluation.customer_ids):
            key = f"scope_customer_{index}"
            keys.append(f":{key}")
            params[key] = customer_id
        clauses.append("c.customer_id IN (" + ", ".join(keys) + ")" if keys else "FALSE")
    if phone and "phone" in columns:
        clauses.append("c.phone = :phone")
        params["phone"] = phone
    if zalo_id and "zalo_id" in columns:
        clauses.append("c.zalo_id = :zalo_id")
        params["zalo_id"] = zalo_id
    if fb_id and "fb_id" in columns:
        clauses.append("c.fb_id = :fb_id")
        params["fb_id"] = fb_id
    if email and "email" in columns:
        clauses.append("lower(c.email) = lower(:email)")
        params["email"] = email
    requested = {"phone": phone, "zalo_id": zalo_id, "fb_id": fb_id, "email": email}
    if any(requested.values()) and not any(
        value and name in columns for name, value in requested.items()
    ):
        # Định danh được hỏi nhưng schema không có cột tương ứng (vd. email): không khớp ai.
        return []
    selected = [
        name for name in (
            "customer_id", "name", "full_name", "preferred_name", "honorific",
            "phone", "phone_verified", "zalo_id", "fb_id", "email", "status",
        )
        if name in columns
    ]
    if "customer_id" not in selected:
        raise RuntimeError("customers.customer_id is required")
    if not clauses:
        clauses.append("1 = 1")
    query = (
        "SELECT " + ", ".join(f"c.{name}" for name in selected)
        + " FROM customers c WHERE " + " AND ".join(clauses)
    )
    rows = connection.execute(text(query), params).mappings().all()
    normalized = []
    for row in rows:
        item = dict(row)
        if item.get("name") and not item.get("full_name"):
            item["full_name"] = item["name"]
            item["preferred_name"] = item.get("preferred_name") or item["name"]
        item.setdefault("full_name", None)
        item.setdefault("preferred_name", None)
        item.setdefault("phone_verified", False)
        item.setdefault("honorific", None)
        item.setdefault("phone", None)
        item.setdefault("zalo_id", None)
        item.setdefault("fb_id", None)
        normalized.append(item)
    return normalized


def _name_matches(requested: str, stored: Optional[str]) -> bool:
    """So tên đầy đủ hoặc tên gọi (từ cuối), vì CRM có thể chỉ lưu tên gọi."""
    if not stored or not str(stored).strip():
        return False
    left = " ".join(requested.casefold().split())
    right = " ".join(str(stored).casefold().split())
    return left == right or left.split()[-1] == right.split()[-1]


@tool("crm.get_customer", args_schema=CRMGetCustomerInput)
def crm_get_customer(
    phone: Optional[str] = None,
    name: Optional[str] = None,
    zalo_id: Optional[str] = None,
    fb_id: Optional[str] = None,
    email: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Look up CRM customer records.

    If a phone matches multiple customers, use the supplied name to
    disambiguate. Never select a customer when the evidence is conflicting.
    """
    result: Dict[str, Any] = {
        "found": False,
        "customer_id": None,
        "name": None,
        "honorific": None,
        "phone": None,
        "is_verified": False,
        "ambiguous": False,
        "identity_conflict": False,
        "error": None,
    }

    normalized_phone = _normalize_phone(phone) if phone else None
    clean_name = name.strip() if isinstance(name, str) and name.strip() else None
    clean_zalo = (
        zalo_id.strip()
        if isinstance(zalo_id, str) and zalo_id.strip()
        else None
    )
    clean_fb = (
        fb_id.strip()
        if isinstance(fb_id, str) and fb_id.strip()
        else None
    )
    clean_email = (
        email.strip()
        if isinstance(email, str) and email.strip()
        else None
    )

    if phone and (
        not normalized_phone or not _is_valid_phone(normalized_phone)
    ):
        return result

    if not normalized_phone and not clean_zalo and not clean_fb and not clean_email:
        return result

    result["phone"] = normalized_phone

    try:
        engine = _get_crm_engine()
        with engine.connect() as connection:
            # First retrieve records matching the supplied identity fields.
            rows = _resolve_crm_customers(
                connection,
                phone=normalized_phone,
                zalo_id=clean_zalo,
                fb_id=clean_fb,
                email=clean_email,
            )

            # A name is a secondary discriminator for a supplied phone.
            # Match it against full_name OR preferred_name, case-insensitively.
            if normalized_phone and clean_name and rows:
                matching_rows = [
                    row
                    for row in rows
                    if _name_matches(clean_name, row["full_name"])
                    or _name_matches(clean_name, row["preferred_name"])
                ]

                if not matching_rows:
                    # The phone exists, but the supplied name does not match.
                    # Do not turn this into a false "new customer" result.
                    distinct_ids = {
                        row["customer_id"] for row in rows
                    }
                    result["identity_conflict"] = True
                    result["ambiguous"] = len(distinct_ids) > 1
                    return result

                rows = matching_rows

    except Exception as error:  # noqa: BLE001
        logger.error("CRM lookup failed: %s", error, exc_info=True)
        result["error"] = (
            f"database_lookup_failed: {type(error).__name__}"
        )
        return result

    if not rows:
        return result

    distinct_customers = {
        row["customer_id"]: row
        for row in rows
    }

    if len(distinct_customers) > 1:
        result["ambiguous"] = True
        result["candidates"] = [
            {
                "customer_id": row["customer_id"],
                "name": _real_crm_name(row["full_name"], row["preferred_name"]),
                "phone": row["phone"],
            }
            for row in distinct_customers.values()
        ]
        return result

    row = next(iter(distinct_customers.values()))

    result["found"] = True
    result["customer_id"] = row["customer_id"]
    result["name"] = _real_crm_name(
        row["full_name"],
        row["preferred_name"],
    )
    result["honorific"] = row["honorific"]
    result["phone"] = row["phone"] or normalized_phone
    result["is_verified"] = (
        bool(row["phone_verified"])
        if normalized_phone
        else False
    )
    result["identities"] = {
        "phone": row["phone"],
        "zalo_id": row.get("zalo_id"),
        "fb_id": row.get("fb_id"),
    }
    result["orders"] = []
    result["sessions"] = []
    try:
        with _get_crm_engine().connect() as connection:
            from src.eval.context import scope
            evaluation = scope.get()
            history_params = {"customer_id": row["customer_id"]}
            order_date_filter = ""
            session_date_filter = ""
            if evaluation:
                history_params["call_date"] = evaluation.call_date
                history_params["current_session"] = evaluation.session_id
                order_date_filter = " AND order_date <= :call_date"
                session_date_filter = " AND call_date <= :call_date AND session_id <> :current_session"
            order_columns = _columns(connection, "orders")
            amount = "total_vnd" if "total_vnd" in order_columns else "total_amount_vnd"
            if amount in order_columns:
                result["orders"] = [
                    dict(item)
                    for item in connection.execute(
                        text(
                            f"SELECT order_id, order_date, status, {amount} AS total_vnd "
                            "FROM orders WHERE customer_id = :customer_id" + order_date_filter + " "
                            "ORDER BY order_date DESC"
                        ),
                        history_params,
                    ).mappings().all()
                ]
            from src.eval.context import cross_session_memory_enabled
            if cross_session_memory_enabled() and _columns(connection, "conversation_sessions"):
                result["sessions"] = [
                    dict(item)
                    for item in connection.execute(
                        text(
                            "SELECT session_id, status, call_date, started_at "
                            "FROM conversation_sessions "
                            "WHERE customer_id = :customer_id" + session_date_filter + " "
                            "ORDER BY started_at DESC NULLS LAST"
                        ),
                        history_params,
                    ).mappings().all()
                ]
    except Exception:
        logger.debug("CRM history lookup skipped", exc_info=True)

    return result



def _promo_codes_used_by_phone(customer_phone: str) -> Optional[set]:
    """Promo codes already attached to this phone's orders.

    None means the order history could not be read, so a once-per-customer
    promotion must stay ineligible rather than be applied from memory.
    """
    try:
        normalized = _normalize_phone(customer_phone)
        if not normalized:
            return set()
        engine = _get_crm_engine()
        with engine.connect() as connection:
            if "promo_code" not in _columns(connection, "order_promotions"):
                return None
            customers = _resolve_crm_customers(connection, phone=normalized)
            customer_ids = {row["customer_id"] for row in customers if row.get("customer_id")}
            if not customer_ids:
                return set()
            used: set[str] = set()
            for customer_id in customer_ids:
                rows = connection.execute(
                    text(
                        "SELECT DISTINCT op.promo_code "
                        "FROM order_promotions op "
                        "JOIN orders o ON o.order_id = op.order_id "
                        "WHERE o.customer_id = :customer_id"
                    ),
                    {"customer_id": customer_id},
                ).all()
                used.update(str(row[0]) for row in rows if row[0])
            return used
    except Exception:
        logger.debug("Could not read promo history for a quote.", exc_info=True)
        return None


def _real_crm_name(full_name: Optional[str], preferred_name: Optional[str]) -> Optional[str]:
    """Return a non-generic CRM name, preferring preferred_name."""
    for candidate in (preferred_name, full_name):
        if candidate and isinstance(candidate, str):
            cleaned = candidate.strip()
            if cleaned and cleaned.lower() not in {"khach hang", "khách hàng"}:
                return cleaned
    return None


_REGISTRATION_MUTEX = Lock()


def _generate_customer_id(connection=None) -> str:
    """Allocate the next normalized customer ID from PostgreSQL."""
    return next_customer_id(_get_crm_engine(), connection)


def crm_create_customer_if_absent(
    *,
    phone: str,
    name: str,
    honorific: Optional[str] = None,
    source: str = "application_chat",
) -> Dict[str, Any]:
    """Deterministically create a new customer in customers if absent.

    Rules:
    1. Normalize and validate phone at persistence boundary.
    2. Validate name and reject blank or generic placeholder names.
    3. Open a database transaction with concurrency serialization.
    4. Recheck CRM records under lock.
    5. If existing customer found, reuse.
    6. If multiple customers match phone, return ambiguous.
    7. Insert only when recheck confirms no match exists.
    8. Return structured result with explicit outcome:
       - 'created': newly registered customer
       - 'reused': existing customer record found on recheck
       - 'ambiguous': multiple customer records match
       - 'invalid_input': phone or name invalid
       - 'system_error': database failure
    """
    normalized_phone = _normalize_phone(phone) if phone else None
    if not normalized_phone or not _is_valid_phone(normalized_phone):
        return {
            "outcome": "invalid_input",
            "found": False,
            "created": False,
            "customer_id": None,
            "name": None,
            "honorific": None,
            "phone": None,
            "ambiguous": False,
            "error": "invalid_phone",
        }

    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name or clean_name.lower() in {"khách hàng", "khach hang"}:
        return {
            "outcome": "invalid_input",
            "found": False,
            "created": False,
            "customer_id": None,
            "name": None,
            "honorific": None,
            "phone": normalized_phone,
            "ambiguous": False,
            "error": "invalid_name",
        }

    clean_honorific = honorific.strip() if isinstance(honorific, str) and honorific.strip() else None

    # Derive preferred_name (typically the given name / last token if multiple words)
    name_tokens = clean_name.split()
    preferred_name = name_tokens[-1] if len(name_tokens) > 1 else clean_name

    engine = _get_crm_engine()
    now_fn = "now()" if engine.dialect.name != "sqlite" else "datetime('now')"

    # Serialize in-process to protect SQLite and fast concurrent threads
    with _REGISTRATION_MUTEX:
        try:
            with engine.begin() as connection:
                # PostgreSQL advisory xact lock for distributed concurrency serialization
                if engine.dialect.name == "postgresql":
                    lock_id = zlib.crc32(normalized_phone.encode("utf-8"))
                    connection.execute(
                        text("SELECT pg_advisory_xact_lock(:lock_id)"),
                        {"lock_id": lock_id},
                    )

                # Recheck existing CRM records under lock
                rows = _resolve_crm_customers(connection, phone=normalized_phone)

                if rows:
                    distinct_customers = {
                        row["customer_id"]: row for row in rows
                    }
                    if len(distinct_customers) > 1:
                        # Shared phone with multiple distinct customer IDs -> ambiguous
                        return {
                            "outcome": "ambiguous",
                            "found": False,
                            "created": False,
                            "customer_id": None,
                            "name": None,
                            "honorific": None,
                            "phone": normalized_phone,
                            "ambiguous": True,
                            "error": "ambiguous_shared_phone",
                        }

                    # Exactly one existing customer -> reuse
                    existing_row = next(iter(distinct_customers.values()))
                    existing_id = existing_row["customer_id"]
                    existing_name = _real_crm_name(
                        existing_row.get("full_name"),
                        existing_row.get("preferred_name"),
                    ) or clean_name
                    existing_honorific = existing_row.get("honorific") or clean_honorific
                    return {
                        "outcome": "reused",
                        "found": True,
                        "created": False,
                        "customer_id": existing_id,
                        "name": existing_name,
                        "honorific": existing_honorific,
                        "phone": existing_row.get("phone") or normalized_phone,
                        "ambiguous": False,
                        "error": None,
                    }

                # No match found -> create new customer with collision retry
                customer_id = None
                customer_id_sequence_exists = connection.execute(text(
                    "SELECT to_regclass('customer_id_seq')"
                )).scalar_one_or_none() if engine.dialect.name == "postgresql" else True
                if engine.dialect.name == "postgresql" and not customer_id_sequence_exists:
                    # The current target schema uses text business IDs and does
                    # not install a customer sequence. Serialize max+1 allocation.
                    connection.execute(text(
                        "SELECT pg_advisory_xact_lock(hashtext(current_schema() || ':sc2026-customer-id'))"
                    ))
                for _ in range(5):
                    if engine.dialect.name == "postgresql" and not customer_id_sequence_exists:
                        max_id = connection.execute(text(
                            "SELECT MAX(CAST(substring(customer_id from 2) AS INTEGER)) "
                            "FROM customers WHERE customer_id ~ '^C[0-9]+$'"
                        )).scalar_one_or_none()
                        candidate_id = f"C{int(max_id or 0) + 1:03d}"
                    else:
                        candidate_id = _generate_customer_id(connection)
                    id_check = connection.execute(
                        text("SELECT 1 FROM customers WHERE customer_id = :cid"),
                        {"cid": candidate_id},
                    ).first()
                    if not id_check:
                        customer_id = candidate_id
                        break

                if not customer_id:
                    raise RuntimeError("Failed to generate unique customer_id after 5 attempts.")

                customer_columns = _columns(connection, "customers")
                insert_columns = ["customer_id", "phone"]
                insert_values = [":customer_id", ":phone"]
                insert_params: Dict[str, Any] = {
                    "customer_id": customer_id,
                    "phone": normalized_phone,
                }

                def add_customer_value(column: str, value: Any) -> None:
                    if column in customer_columns:
                        insert_columns.append(column)
                        insert_values.append(f":{column}")
                        insert_params[column] = value

                add_customer_value("name", clean_name)
                add_customer_value("full_name", clean_name)
                add_customer_value("preferred_name", preferred_name)
                add_customer_value("honorific", clean_honorific)
                add_customer_value("phone_verified", False)
                add_customer_value("status", "active")
                add_customer_value("source", source)
                if "created_at" in customer_columns:
                    insert_columns.append("created_at")
                    insert_values.append(now_fn)
                if "updated_at" in customer_columns:
                    insert_columns.append("updated_at")
                    insert_values.append(now_fn)
                connection.execute(
                    text(
                        "INSERT INTO customers ("
                        + ", ".join(insert_columns)
                        + ") VALUES ("
                        + ", ".join(insert_values)
                        + ")"
                    ),
                    insert_params,
                )

                return {
                    "outcome": "created",
                    "found": True,
                    "created": True,
                    "customer_id": customer_id,
                    "name": clean_name,
                    "honorific": clean_honorific,
                    "phone": normalized_phone,
                    "ambiguous": False,
                    "error": None,
                }
        except Exception as error:  # noqa: BLE001
            logger.error("CRM customer registration failed: %s", error, exc_info=True)
            return {
                "outcome": "system_error",
                "found": False,
                "created": False,
                "customer_id": None,
                "name": None,
                "honorific": None,
                "phone": normalized_phone,
                "ambiguous": False,
                "error": f"registration_failed: {type(error).__name__}",
            }


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------

class CatalogSearchInput(BaseModel):
    query: Optional[str] = Field(
        default=None,
        description="Product search query",
    )
    category: Optional[str] = Field(
        default=None,
        description="Product category",
    )
    sku: Optional[str] = Field(
        default=None,
        description="Product SKU",
    )
    max_price_vnd: Optional[int] = Field(
        default=None,
        description="Maximum price in VND",
    )
    min_room_area_m2: Optional[int] = Field(
        default=None,
        description="Minimum room coverage in square meters",
    )
    on: Optional[str] = Field(
        default=None,
        description="Call date (YYYY-MM-DD)",
    )


@tool("catalog.search", args_schema=CatalogSearchInput)
def catalog_search(
    query: Optional[str] = None,
    category: Optional[str] = None,
    sku: Optional[str] = None,
    max_price_vnd: Optional[int] = None,
    min_room_area_m2: Optional[int] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Find products semantically, then hydrate and filter with live Supabase data."""
    try:
        search_query = query or sku or category
        if not search_query:
            return {"items": [], "error": "query, sku, or category is required."}

        direct_name_match = False
        named_candidates = []
        engine = reranker = None
        qdrant_hits: List[Dict[str, Any]] = []
        if query and not sku and 4 <= len(query.strip()) <= 100:
            # Name lookup supplies SKUs. Qdrant still supplies the product text.
            name_query = _get_supabase().table("products").select("sku")
            if callable(getattr(name_query, "ilike", None)):
                literal = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                named_candidates = _rows(_execute_supabase_query(name_query.ilike("name", f"%{literal}%").limit(6)))
        if not sku:
            try:
                engine, reranker = _get_catalog_components()
                qdrant_hits = engine.search_products(str(search_query), top_k=30, category=category) or []
            except Exception as error:
                logger.warning("catalog.search Qdrant retrieval failed: %s", error)
                qdrant_hits = []
        if sku:
            client = _get_supabase()
            matches = _rows(_execute_supabase_query(client.table("product_variants").select("product_sku").eq("variant_sku", sku).limit(1)))
            candidates = [{"sku": matches[0]["product_sku"] if matches else sku}]
        elif named_candidates:
            # Exact name hits stay the shortlist. Qdrant hits only supply description text.
            candidates = named_candidates
            direct_name_match = True
        else:
            candidates = [item for item in qdrant_hits if item.get("sku")]
        unique_candidates = {}
        for candidate in candidates:
            if candidate.get("sku"):
                unique_candidates.setdefault(str(candidate["sku"]), candidate)
        ranked = list(unique_candidates.values())
        candidate_skus = list(
            dict.fromkeys(
                str(item["sku"]) for item in ranked if item.get("sku")
            )
        )
        if not candidate_skus:
            return {"items": []}
        if engine is None:
            try:
                engine, reranker = _get_catalog_components()
            except Exception as error:
                logger.warning("catalog.search Qdrant content unavailable: %s", error)

        client = _get_supabase()
        products = _rows(
            _execute_supabase_query(
                client.table("products")
                .select("*")
                .in_("sku", candidate_skus)
            )
        )
        variants = _rows(
            _execute_supabase_query(
                client.table("product_variants")
                .select("*")
                .in_("product_sku", candidate_skus)
            )
        )
        variants_by_sku: Dict[str, List[Dict[str, Any]]] = {}
        for variant in variants:
            parent_sku = str(variant.get("product_sku") or "")
            if parent_sku:
                variants_by_sku.setdefault(parent_sku, []).append(variant)

        products_by_sku = {str(product.get("sku")): product for product in products}
        hydrated = []
        for candidate in ranked:
            product_sku = str(candidate.get("sku") or "")
            product = products_by_sku.get(product_sku)
            if not product:
                continue
            current_variants = variants_by_sku.get(product_sku, [])
            product_attributes = product.get("attributes") or candidate.get("attributes") or {}
            if not isinstance(product_attributes, dict):
                product_attributes = {}
            if category and not str(product.get("category") or "").startswith(category):
                continue
            if not sku and product_attributes.get("discontinued"):
                continue
            if min_room_area_m2 is not None:
                area = product_attributes.get(
                    "room_area_m2",
                    product_attributes.get("coverage_m2"),
                )
                if area is None or float(area) < min_room_area_m2:
                    continue

            list_price = int(product.get("list_price_vnd") or 0)
            live_variants = [
                {
                    "variant_sku": variant.get("variant_sku"),
                    "size": variant.get("size"),
                    "color": variant.get("color"),
                    "stock": variant.get("stock", 0),
                    "price_delta_vnd": variant.get("price_delta_vnd", 0),
                }
                for variant in current_variants
            ]
            possible_prices = [
                list_price + int(variant.get("price_delta_vnd") or 0)
                for variant in current_variants
            ] or [list_price]
            if max_price_vnd is not None and min(possible_prices) > max_price_vnd:
                continue

            total_stock = sum(int(item.get("stock") or 0) for item in current_variants)
            if not current_variants:
                total_stock = int(product.get("stock", product.get("total_stock", 0)) or 0)
            hydrated.append(
                {
                    "sku": product_sku,
                    "name": product.get("name") or candidate.get("name"),
                    "category": product.get("category") or candidate.get("category"),
                    "brand": product.get("brand") or candidate.get("brand"),
                    "list_price_vnd": list_price,
                    "total_stock": total_stock,
                    "in_stock": total_stock > 0,
                    "attributes": product_attributes,
                    "variants": live_variants,
                    "content": _qdrant_product_content(engine, product_sku, qdrant_hits),
                }
            )
        if not sku and hydrated and not direct_name_match:
            hydrated = reranker.rerank(str(search_query), hydrated[:10], top_n=min(5, len(hydrated)))[:5]
        hydrated = hydrated[:5]
        formatted_items = format_catalog_results(hydrated)
        from src.graph.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(search_query),
            sku=sku,
            category=category,
            top_k=30,
            backend="BM25/Embedding+Rerank+Supabase",
            candidates_before_rerank=len(candidates),
            candidates_after_rerank=len(ranked),
            supabase_products=len(products),
            supabase_variants=len(variants),
            final_items=len(formatted_items),
            duration_ms=0,
            status="success" if formatted_items else "success_empty",
            top_results=formatted_items,
        )
        return {"items": formatted_items}
    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
        logger.warning("catalog.search Supabase connectivity failure: %s", exc)
        from src.graph.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(query or sku or category or ""),
            sku=sku,
            category=category,
            top_k=30,
            backend="Supabase",
            candidates_before_rerank=0,
            candidates_after_rerank=0,
            supabase_products=0,
            supabase_variants=0,
            final_items=0,
            duration_ms=0,
            status="error",
            error=str(exc),
        )
        return {
            "items": [],
            "status": "error",
            "error_code": "supabase_unavailable",
            "error": f"catalog search unavailable ({type(exc).__name__}); retry or fallback.",
        }
    except Exception as exc:
        logger.exception("catalog.search failed")
        from src.graph.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(query or sku or category or ""),
            sku=sku,
            category=category,
            top_k=30,
            backend="General",
            candidates_before_rerank=0,
            candidates_after_rerank=0,
            supabase_products=0,
            supabase_variants=0,
            final_items=0,
            duration_ms=0,
            status="error",
            error=str(exc),
        )
        return {"items": [], "status": "error", "error": f"catalog search unavailable ({type(exc).__name__})."}



def format_catalog_results(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep catalog tool output compact so large database rows stay out of messages."""
    compact_items = []
    for item in raw_items:
        attributes = item.get("attributes") or {}
        if not isinstance(attributes, dict):
            attributes = {}
        compact_items.append(
            {
                "sku": item.get("sku"),
                "name": item.get("name"),
                "price": item.get("list_price_vnd"),
                "in_stock": item.get("in_stock"),
                "area_m2": attributes.get("room_area_m2"),
                "list_price_vnd": item.get("list_price_vnd"),
                "attributes": attributes,
                "variants": item.get("variants") or [],
                "features": attributes.get("features"),
                "content": item.get("content") or None,
            }
        )
    return compact_items


def _qdrant_product_content(engine: Any, sku: str, hits: List[Dict[str, Any]]) -> Optional[str]:
    """Product description from Qdrant. Price and stock stay on the Supabase row."""
    texts: List[str] = []

    def add(value: Any) -> None:
        text = " ".join(str(value or "").split())
        if text and text not in texts:
            texts.append(text)

    for hit in hits:
        if str(hit.get("sku") or "") == sku:
            add(hit.get("embedding_text"))
    store = getattr(engine, "vector_store", None)
    if store is not None and hasattr(store, "payloads_by_field"):
        try:
            payloads = store.payloads_by_field("products", "sku", sku, limit=4)
            if isinstance(payloads, list):
                for payload in payloads:
                    if isinstance(payload, dict):
                        add(payload.get("embedding_text"))
        except Exception as error:
            logger.warning("catalog.search Qdrant content lookup failed for %s: %s", sku, error)
    if not texts:
        return None
    return "\n".join(texts)[:1500]


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------

class InventoryCheckInput(BaseModel):
    sku: str = Field(
        description="SKU or variant SKU",
    )
    on: Optional[str] = Field(
        default=None,
        description="Inventory date (YYYY-MM-DD)",
    )


@tool("inventory.check", args_schema=InventoryCheckInput)
def inventory_check(
    sku: str,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Read current product or variant stock from Supabase."""
    try:
        client = _get_supabase()
        variant_rows = _rows(_execute_supabase_query(client.table("product_variants").select("*").eq("variant_sku", sku).limit(1)))
        variant = variant_rows[0] if variant_rows else None
        parent_sku = variant.get("product_sku") if variant else sku
        products = _rows(_execute_supabase_query(client.table("products").select("*").eq("sku", parent_sku).limit(1)))
        if not products:
            return {"sku": sku, "error": "unknown_sku"}
        product = products[0]
        attributes = product.get("attributes") or {}
        if attributes.get("discontinued"):
            return {"sku": sku, "in_stock": False, "qty": 0, "discontinued": True, "successor_sku": attributes.get("successor_sku")}
        snapshots = _rows(_execute_supabase_query(client.table("inventory_snapshots").select("*").eq("variant_sku" if variant else "sku", sku)))
        logical_date = on or date.today().isoformat()
        past = sorted((row for row in snapshots if str(row.get("observed_on") or "")[:10] <= logical_date), key=lambda row: str(row["observed_on"]))
        future = sorted((row for row in snapshots if str(row.get("observed_on") or "")[:10] > logical_date and int(row.get("quantity") or 0) > 0), key=lambda row: str(row["observed_on"]))
        fallback = variant if variant else product
        qty = int(past[-1]["quantity"] if past else fallback.get("stock", fallback.get("total_stock", 0)) or 0)
        return {"sku": sku, "in_stock": qty > 0, "qty": qty,
                "restock_expected": str(future[0]["observed_on"])[:10] if qty == 0 and future else None,
                "discontinued": False, "successor_sku": None}
    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
        logger.warning("inventory.check Supabase connectivity failure for %s: %s", sku, exc)
        return {
            "sku": sku,
            "status": "error",
            "error_code": "supabase_unavailable",
            "error": f"inventory lookup unavailable ({type(exc).__name__}); retry or fallback.",
        }
    except Exception as exc:
        logger.exception("inventory.check failed for SKU %s", sku)
        return {
            "sku": sku,
            "status": "error",
            "error": f"inventory lookup unavailable ({type(exc).__name__}).",
        }


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

class PricingGetQuoteInput(BaseModel):
    sku: str = Field(
        description="Product SKU",
    )
    on: Optional[str] = Field(
        default=None,
        description="Pricing date (YYYY-MM-DD)",
    )
    qty: Optional[int] = Field(
        default=1,
        description="Quantity",
    )
    customer_phone: Optional[str] = Field(
        default=None,
        description="Customer phone for customer-specific promotions",
    )
    address: Optional[str] = Field(
        default=None,
        description="Delivery address for regional promotions",
    )
    basket_skus: Optional[List[str]] = Field(
        default=None,
        description="Other SKUs in the same basket",
    )


@tool("pricing.get_quote", args_schema=PricingGetQuoteInput)
def pricing_get_quote(
    sku: str,
    on: Optional[str] = None,
    qty: Optional[int] = 1,
    customer_phone: Optional[str] = None,
    address: Optional[str] = None,
    basket_skus: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Quote current Supabase price and classify all matching promotions."""
    try:
        client = _get_supabase()
        variant_rows = _rows(
            _execute_supabase_query(
                client.table("product_variants")
                .select("*")
                .eq("variant_sku", sku)
                .limit(1)
            )
        )
        variant = variant_rows[0] if variant_rows else None
        product_sku = (
            str(variant.get("product_sku"))
            if variant and variant.get("product_sku")
            else sku
        )
        products = _rows(
            _execute_supabase_query(
                client.table("products")
                .select("*")
                .eq("sku", product_sku)
                .limit(1)
            )
        )
        if not products:
            return {"sku": sku, "status": "not_found", "error": "SKU not found."}

        product = products[0]
        list_price = int(product.get("list_price_vnd") or 0)
        if variant:
            list_price += int(variant.get("price_delta_vnd") or 0)
        quantity = max(1, int(qty or 1))
        basket_products = []
        if basket_skus:
            basket_products = _rows(
                _execute_supabase_query(
                    client.table("products")
                    .select("sku,category,list_price_vnd")
                    .in_("sku", basket_skus)
                )
            )
        basket_prices = [
            int(item.get("list_price_vnd") or 0)
            for item in basket_products
            if str(item.get("category") or "").startswith("gia-dung/may-loc-khong-khi")
        ]
        basket_qty = quantity + len(basket_skus or [])

        promotion_rows = _get_all_promotions(client)
        quote_date = date.fromisoformat(on) if on else date.today()
        category = product.get("category")
        matching_promotions = _promotions_for_product(
            promotion_rows,
            product_sku,
            category,
        )
        applicable_now = []
        expired_promos = []
        ineligible_promos = []
        order_total = list_price * quantity + sum(basket_prices)

        for promo in matching_promotions:
            code = str(promo.get("promo_code") or "")
            start_value = promo.get("starts_on") or promo.get("start_date") or promo.get("start")
            end_value = promo.get("ends_on") or promo.get("end_date") or promo.get("end")
            try:
                start_date = date.fromisoformat(str(start_value)[:10])
                end_date = date.fromisoformat(str(end_value)[:10])
            except (TypeError, ValueError):
                raise RuntimeError(f"Promotion {code or '<unknown>'} has invalid dates.")
            if quote_date < start_date or quote_date > end_date:
                if quote_date > end_date:
                    expired_promos.append(code)
                continue

            reason = _evaluate_promotion_conditions(
                promo,
                order_total=list_price,
                qty=basket_qty,
                address=address,
                variant_size=variant.get("size") if variant else None,
                customer_phone=customer_phone,
            )
            if reason:
                ineligible_promos.append({"promo_code": code, "reason": reason})
                continue
            if (
                promo.get("type") == "percent_second_item"
                and (
                    basket_qty < 2 or not basket_prices or list_price > min(basket_prices)
                )
            ):
                ineligible_promos.append(
                    {"promo_code": code, "reason": "cheaper_second_item_not_in_quote"}
                )
                continue
            applicable_now.append(promo)

        # Gift promotions stack by default unless explicitly restricted
        stackable_promos = [
            promo for promo in applicable_now
            if promo.get("stackable") or promo.get("type") == "gift"
        ]
        exclusive_promos = [
            promo for promo in applicable_now
            if not promo.get("stackable") and promo.get("type") != "gift"
        ]

        def discount_amount(promo: Dict[str, Any]) -> int:
            promo_type = promo.get("type")
            if promo_type == "fixed":
                return min(list_price, int(promo.get("discount_vnd") or 0))
            if promo_type == "percent":
                percent = float(promo.get("discount_percent") or 0)
                return min(list_price, int(list_price * percent / 100))
            if promo_type == "percent_second_item" and basket_qty >= 2:
                percent = float(promo.get("discount_percent") or 0)
                return min(list_price, int(list_price * percent / 100))
            return 0

        best_exclusive = (
            max(exclusive_promos, key=discount_amount)
            if exclusive_promos
            else None
        )
        applied = list(stackable_promos)
        if best_exclusive:
            applied.append(best_exclusive)
        not_applied_exclusive = [
            str(promo.get("promo_code"))
            for promo in exclusive_promos
            if promo is not best_exclusive
        ]
        total_discount = sum(discount_amount(promo) for promo in applied)
        gifts = [
            {"promo_code": promo.get("promo_code"), "sku": promo.get("gift_sku")}
            for promo in applied
            if promo.get("type") == "gift" and promo.get("gift_sku")
        ]
        return {
            "sku": sku,
            "list_price_vnd": list_price,
            "final_price_vnd": max(0, list_price - total_discount),
            "discount_vnd": total_discount,
            "applied_promos": [
                {"promo_code": str(promo.get("promo_code")), "type": promo.get("type"), "discount_vnd": discount_amount(promo),
                 **({"gift_sku": promo["gift_sku"]} if promo.get("gift_sku") else {})}
                for promo in applied
                if promo.get("promo_code")
            ],
            "expired_promos": expired_promos,
            "ineligible_promos": ineligible_promos,
            "not_applied_exclusive": not_applied_exclusive,
            "gifts": gifts,
            "freeship": any(promo.get("type") == "freeship" for promo in applied) or list_price >= 2_000_000,
        }
    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
        logger.warning("pricing.get_quote Supabase connectivity failure for %s: %s", sku, exc)
        return {
            "sku": sku,
            "status": "error",
            "error_code": "supabase_unavailable",
            "error": f"pricing lookup unavailable ({type(exc).__name__}); retry or fallback.",
        }
    except Exception as exc:
        logger.exception("pricing.get_quote failed for SKU %s", sku)
        return {
            "sku": sku,
            "status": "error",
            "error": f"pricing lookup unavailable ({type(exc).__name__}).",
        }


# ---------------------------------------------------------------------------
# Order creation
# ---------------------------------------------------------------------------

# Vietnamese public holidays (fixed-date; Tet varies by lunar calendar and is
# intentionally not hard-coded here).
_VN_FIXED_HOLIDAYS = {
    (1, 1),    # Tết Dương lịch
    (4, 30),   # Ngày Giải phóng miền Nam
    (5, 1),    # Quốc tế Lao động
    (9, 2),    # Quốc khánh
}
_DELIVERY_LEAD_DAYS = 1  # giao hàng từ ngày kế tiếp (trừ CN + ngày nghỉ)


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def compute_estimated_delivery(on: Optional[str]) -> str:
    """Next working day after the order date; never Sunday/holiday, never past.

    Uses ``on`` (YYYY-MM-DD) when provided, otherwise today — no fixed date.
    """
    order_date = _parse_iso_date(on) or date.today()
    delivery = order_date + timedelta(days=_DELIVERY_LEAD_DAYS)
    for _ in range(30):  # safety bound
        if delivery.weekday() != 6 and (
            delivery.month, delivery.day
        ) not in _VN_FIXED_HOLIDAYS:
            break
        delivery += timedelta(days=1)
    else:  # pragma: no cover - defensive
        delivery = order_date + timedelta(days=_DELIVERY_LEAD_DAYS)
    return delivery.isoformat()


def _current_session_id(connection) -> Optional[str]:
    """Phiên đang chạy (từ context của tool observer), chỉ khi đã có trong DB."""
    from src.graph.tool_observer import current_session_id

    session_id = current_session_id()
    if not session_id:
        return None
    exists = connection.execute(
        text("SELECT 1 FROM conversation_sessions WHERE session_id = :sid"),
        {"sid": session_id},
    ).first()
    return session_id if exists else None


class OrderCreateInput(BaseModel):
    customer_id: Optional[str] = Field(
        default=None,
        description="Resolved CRM customer ID; preferred when available",
    )
    customer_phone: str = Field(
        description="Customer phone number",
    )
    sku: str = Field(
        description="Product SKU",
    )
    qty: int = Field(
        description="Order quantity",
    )
    price_vnd: int = Field(
        description="Final price after valid promotions",
    )
    promo_code: Optional[str] = Field(
        default=None,
        description="Applied promotion code",
    )
    payment: PaymentMethod = Field(
        description="Payment method",
    )
    address: Optional[str] = Field(
        default=None,
        description="Delivery address",
    )
    idempotency_key: Optional[str] = Field(
        default=None,
        description="Internal retry key. A repeat does not create a second order.",
    )
    on: Optional[str] = Field(
        default=None,
        description="Order date (YYYY-MM-DD)",
    )


def _reject_order_if_catalog_disagrees(
    *,
    sku: str,
    qty: int,
    price_vnd: int,
    customer_phone: str,
    address: Optional[str],
    on: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Reject a priced order when live catalog stock or the quote disagrees.

    A missing catalog client, an unknown SKU, or a lookup failure leaves the
    caller's price in place so local fixtures can still record an order.
    """
    if create_client is None and supabase is None:
        return {"order_id": None, "status": "unavailable", "error": "catalog_verification_unavailable"}
    stock = inventory_check.invoke({"sku": sku, "on": on})
    if stock.get("status") == "error" or stock.get("error") == "unknown_sku":
        return {"order_id": None, "status": "unavailable", "error": "stock_verification_failed"}
    if not stock.get("in_stock"):
        return {
            "order_id": None,
            "status": "rejected",
            "error": "out_of_stock",
            "estimated_delivery": compute_estimated_delivery(on),
        }
    quote = pricing_get_quote.invoke(
        {
            "sku": sku,
            "on": on,
            "qty": qty,
            "customer_phone": customer_phone,
            "address": address,
        }
    )
    if quote.get("status") == "error" or "final_price_vnd" not in quote:
        return {"order_id": None, "status": "unavailable", "error": "price_verification_failed"}
    expected = int(quote["final_price_vnd"])
    if price_vnd != expected:
        return {
            "order_id": None,
            "status": "rejected",
            "error": "price_mismatch",
            "expected_price_vnd": expected,
            "estimated_delivery": compute_estimated_delivery(on),
        }
    _validated_order_quote.set(quote)
    return None


@tool("order.create", args_schema=OrderCreateInput)
def order_create(
    customer_phone: str,
    sku: str,
    qty: int,
    price_vnd: int,
    payment: PaymentMethod,
    customer_id: Optional[str] = None,
    promo_code: Optional[str] = None,
    address: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Create an order row + one item row in a single transaction."""

    normalized_phone = _normalize_phone(customer_phone)
    clean_sku = sku.strip() if isinstance(sku, str) else ""
    quantity = int(qty or 0)
    unit_price = int(price_vnd or 0)
    if (
        not normalized_phone
        or not _is_valid_phone(normalized_phone)
        or not clean_sku
        or quantity <= 0
        or unit_price < 0
    ):
        return {
            "order_id": None,
            "status": "invalid_input",
            "error": "invalid customer phone, sku, quantity, or price",
            "estimated_delivery": compute_estimated_delivery(on),
        }
    if payment == "COD" and quantity * unit_price > 10_000_000:
        return {
            "order_id": None,
            "status": "rejected",
            "error": "cod_limit_exceeded",
            "estimated_delivery": compute_estimated_delivery(on),
        }
    try:
        engine = _get_crm_engine()
        _validated_order_quote.set(None)
        if engine.dialect.name == "postgresql":
            catalog_rejection = _reject_order_if_catalog_disagrees(
                sku=clean_sku,
                qty=quantity,
                price_vnd=unit_price,
                customer_phone=normalized_phone,
                address=address,
                on=on,
            )
            if catalog_rejection is not None:
                return catalog_rejection
        with engine.begin() as connection:
            if customer_id:
                customer_columns = _columns(connection, "customers")
                customer_filter = "customer_id = :customer_id"
                if "deleted_at" in customer_columns:
                    customer_filter += " AND deleted_at IS NULL"
                if "status" in customer_columns:
                    customer_filter += " AND status NOT IN ('merged', 'deleted')"
                selected = connection.execute(
                    text(
                        "SELECT customer_id, phone FROM customers "
                        f"WHERE {customer_filter}"
                    ),
                    {"customer_id": customer_id},
                ).mappings().first()
                customers = [selected] if selected else []
                # Reject a stale/mismatched phone rather than creating an order
                # for an unrelated resolved identity.
                if selected and selected.get("phone"):
                    stored_phone = _normalize_phone(selected["phone"])
                    if stored_phone != normalized_phone:
                        return {
                            "order_id": None, "status": "identity_conflict",
                            "error": "customer_id does not match customer_phone",
                            "estimated_delivery": compute_estimated_delivery(on),
                        }
            else:
                customers = _resolve_crm_customers(connection, phone=normalized_phone)
            distinct = {row["customer_id"] for row in customers if row}
            if len(distinct) != 1:
                return {
                    "order_id": None,
                    "status": "ambiguous_customer" if len(distinct) > 1 else "customer_not_found",
                    "error": None,
                    "estimated_delivery": compute_estimated_delivery(on),
                }
            customer_id = next(iter(distinct))
            order_date = _parse_iso_date(on) or date.today()
            order_columns = _columns(connection, "orders")
            if "idempotency_key" in order_columns and idempotency_key:
                existing_order = connection.execute(
                    text(
                        "SELECT order_id FROM orders "
                        "WHERE idempotency_key = :idempotency_key"
                    ),
                    {"idempotency_key": idempotency_key},
                ).mappings().first()
                if existing_order:
                    return {
                        "order_id": existing_order["order_id"],
                        "status": "created",
                        "error": None,
                        "estimated_delivery": compute_estimated_delivery(on),
                    }
            order_id = new_order_id()
            line_total = quantity * unit_price
            amount_column = (
                "total_vnd" if "total_vnd" in order_columns else "total_amount_vnd"
            )
            order_values: Dict[str, Any] = {
                "order_id": order_id,
                "customer_id": customer_id,
                "order_date": order_date.isoformat(),
                "status": "created",
                amount_column: line_total,
            }
            if "currency" in order_columns:
                order_values["currency"] = "VND"
            if "source_system" in order_columns:
                order_values["source_system"] = "order_create_tool"
            if "payment" in order_columns:
                order_values["payment"] = payment
            if "delivery_address" in order_columns and address:
                order_values["delivery_address"] = address
            if "idempotency_key" in order_columns and idempotency_key:
                order_values["idempotency_key"] = idempotency_key
            if "source_session_id" in order_columns:
                order_values["source_session_id"] = _current_session_id(connection)
            connection.execute(
                text(
                    "INSERT INTO orders ("
                    + ", ".join(order_values)
                    + ") VALUES ("
                    + ", ".join(f":{name}" for name in order_values)
                    + ")"
                ),
                order_values,
            )
            item_columns = _columns(connection, "order_items")
            item_values: Dict[str, Any] = {
                "order_id": order_id,
                "sku": clean_sku,
                "quantity": quantity,
                "unit_price_vnd": unit_price,
                "line_total_vnd": line_total,
            }
            if "order_item_id" in item_columns:
                item_values["order_item_id"] = f"{order_id}-I01"
            if "line_number" in item_columns:
                item_values["line_number"] = 1
            if "product_name_snapshot" in item_columns:
                item_values["product_name_snapshot"] = None
            if "variant_sku" in item_columns:
                # Mã biến thể (size/màu) lưu ở variant_sku, sku giữ mã sản phẩm gốc.
                product = connection.execute(
                    text(
                        "SELECT p.sku, p.name, v.variant_sku FROM products p "
                        "LEFT JOIN product_variants v "
                        "ON v.product_sku = p.sku AND v.variant_sku = :sku "
                        "WHERE p.sku = :sku OR v.variant_sku = :sku LIMIT 1"
                    ),
                    {"sku": clean_sku},
                ).mappings().first()
                if product:
                    item_values["sku"] = product["sku"]
                    item_values["variant_sku"] = product["variant_sku"]
                if "product_snapshot" in item_columns:
                    item_values["product_snapshot"] = json.dumps(
                        {
                            "sku": item_values["sku"],
                            "variant_sku": item_values.get("variant_sku"),
                            "name": product["name"] if product else None,
                            "price_vnd": unit_price,
                            "promo_code": promo_code,
                        },
                        ensure_ascii=False,
                    )
            connection.execute(
                text(
                    "INSERT INTO order_items ("
                    + ", ".join(item_values)
                    + ") VALUES ("
                    + ", ".join(f":{name}" for name in item_values)
                    + ")"
                ),
                item_values,
            )
            verified_quote = _validated_order_quote.get() or {}
            applied = verified_quote.get("applied_promos") or []
            if connection.dialect.name == "sqlite" and not verified_quote and promo_code:
                applied = [{"promo_code": promo_code, "discount_vnd": 0}]
            if applied and _columns(connection, "order_promotions"):
                for promotion in applied:
                    code = promotion.get("promo_code") if isinstance(promotion, dict) else promotion
                    discount = int(promotion.get("discount_vnd") or 0) if isinstance(promotion, dict) else 0
                    connection.execute(text("INSERT INTO order_promotions (order_id, promo_code, discount_vnd) VALUES (:order_id, :code, :discount)"),
                                       {"order_id": order_id, "code": code, "discount": discount * quantity})
        return {
            "order_id": order_id,
            "status": "created",
            "error": None,
            "estimated_delivery": compute_estimated_delivery(on),
        }
    except Exception as error:  # noqa: BLE001
        logger.error("order.create failed: %s", error, exc_info=True)
        return {
            "order_id": None,
            "status": "system_error",
            "error": f"database_write_failed: {type(error).__name__}",
            "estimated_delivery": compute_estimated_delivery(on),
        }


# ---------------------------------------------------------------------------
# Order update
# ---------------------------------------------------------------------------

class OrderUpdateInput(BaseModel):
    order_id: str = Field(
        description="Order ID",
    )
    action: OrderUpdateAction = Field(
        description="Order update action",
    )
    new_variant_sku: Optional[str] = Field(
        default=None,
        description="New variant SKU",
    )
    reason: Optional[str] = Field(
        default=None,
        description="Reason for the update",
    )
    address: Optional[str] = Field(
        default=None,
        description="New delivery address for update_address",
    )
    on: Optional[str] = Field(
        default=None,
        description="Update date (YYYY-MM-DD)",
    )


@tool("order.update", args_schema=OrderUpdateInput)
def order_update(
    order_id: str,
    action: OrderUpdateAction,
    new_variant_sku: Optional[str] = None,
    reason: Optional[str] = None,
    address: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Record an exchange, return, or address change without closing it early."""

    clean_order_id = order_id.strip() if isinstance(order_id, str) else ""
    if not clean_order_id:
        return {"order_id": order_id, "status": "invalid_input", "fee_vnd": 0}
    if action in {"exchange_size", "exchange_product"} and not (
        isinstance(new_variant_sku, str) and new_variant_sku.strip()
    ):
        return {"order_id": clean_order_id, "status": "missing_new_variant_sku", "fee_vnd": 0}
    if action == "update_address" and not (isinstance(address, str) and address.strip()):
        return {"order_id": clean_order_id, "status": "missing_address", "fee_vnd": 0}
    request_status = "updated" if action == "update_address" else "pickup_scheduled"
    try:
        engine = _get_crm_engine()
        from src.graph.runtime import current_turn
        runtime = current_turn.get()
        price_adjustment = {}
        with engine.connect() as connection:
            previous_order = connection.execute(text("SELECT * FROM orders WHERE order_id=:id"), {"id": clean_order_id}).mappings().first()
            if previous_order is None:
                return {"order_id": clean_order_id, "status": "not_found", "fee_vnd": 0}
            if runtime and previous_order.get("customer_id") != runtime.state.get("customer_id"):
                return {"order_id": clean_order_id, "status": "identity_conflict", "error": "order_identity_mismatch", "fee_vnd": 0}
            old_policy = str(previous_order.get("order_date") or on or date.today().isoformat())[:10] < "2026-10-01"
            if (engine.dialect.name == "postgresql" or runtime) and action in {"exchange_size", "exchange_product", "return"}:
                old_price = connection.execute(text("SELECT unit_price_vnd FROM order_items WHERE order_id=:id ORDER BY order_item_id LIMIT 1"), {"id": clean_order_id}).scalar_one_or_none()
                phone = connection.execute(text("SELECT phone FROM customers WHERE customer_id=:id"), {"id": previous_order["customer_id"]}).scalar_one_or_none()
            else:
                old_price, phone = None, None
        if (engine.dialect.name == "postgresql" or runtime) and action in {"exchange_size", "exchange_product"}:
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import copy_context
            with ThreadPoolExecutor(max_workers=2) as pool:
                stock_future = pool.submit(copy_context().run, inventory_check.invoke, {"sku": new_variant_sku, "on": on})
                quote_future = pool.submit(copy_context().run, pricing_get_quote.invoke, {"sku": new_variant_sku, "on": on, "customer_phone": phone})
                stock, quote = stock_future.result(), quote_future.result()
            if stock.get("error") or quote.get("error") or old_price is None:
                return {"order_id": clean_order_id, "status": "unavailable", "error": "exchange_verification_failed", "fee_vnd": 0}
            if not stock.get("in_stock"):
                return {"order_id": clean_order_id, "status": "rejected", "error": "new_variant_out_of_stock", "fee_vnd": 0}
            difference = int(quote["final_price_vnd"]) - int(old_price)
            price_adjustment = {"price_diff_vnd": difference, "refund_vnd": max(0, -difference), "extra_payment_vnd": max(0, difference), "refund_days": "7 ngày làm việc" if old_policy else "3-5 ngày làm việc"}
        elif action == "return" and old_price is not None:
            price_adjustment = {"refund_vnd": int(old_price), "refund_days": "7 ngày làm việc" if old_policy else "3-5 ngày làm việc"}
        with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :id, 0))"), {"id": clean_order_id})
            order_row = connection.execute(
                text("SELECT order_id FROM orders WHERE order_id = :order_id"),
                {"order_id": clean_order_id},
            ).first()
            if order_row is None:
                return {"order_id": clean_order_id, "status": "not_found", "fee_vnd": 0}
            fee_vnd = 0
            if str(action).startswith("exchange") and _columns(connection, "order_requests"):
                previous = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM order_requests "
                        "WHERE order_id = :order_id AND action LIKE 'exchange%'"
                    ),
                    {"order_id": clean_order_id},
                ).scalar_one()
                fee_vnd = 20_000 if old_policy else 0 if int(previous or 0) == 0 else 60_000
            if _columns(connection, "order_requests"):
                connection.execute(
                    text(
                        "INSERT INTO order_requests ("
                        "request_id, order_id, action, status, new_variant_sku, "
                        "new_address, reason, fee_vnd"
                        ") VALUES ("
                        ":request_id, :order_id, :action, :status, :new_variant_sku, "
                        ":new_address, :reason, :fee_vnd)"
                    ),
                    {
                        "request_id": next_request_id(engine, connection),
                        "order_id": clean_order_id,
                        "action": action,
                        "status": request_status,
                        "new_variant_sku": new_variant_sku,
                        "new_address": address,
                        "reason": reason,
                        "fee_vnd": fee_vnd,
                    },
                )
                if action == "update_address" and "delivery_address" in _columns(connection, "orders"):
                    connection.execute(
                        text(
                            "UPDATE orders SET delivery_address = :address "
                            "WHERE order_id = :order_id"
                        ),
                        {"address": address, "order_id": clean_order_id},
                    )
            else:
                return {
                    "order_id": clean_order_id,
                    "status": "unavailable",
                    "fee_vnd": 0,
                }
        return {"order_id": clean_order_id, "status": request_status, "fee_vnd": fee_vnd, **price_adjustment}
    except Exception as error:  # noqa: BLE001
        logger.error("order.update failed: %s", error, exc_info=True)
        return {"order_id": clean_order_id, "status": "system_error", "fee_vnd": 0}


# ---------------------------------------------------------------------------
# Order status (M2)
# ---------------------------------------------------------------------------

class OrderStatusInput(BaseModel):
    order_id: Optional[str] = Field(
        default=None,
        description="Order ID",
    )
    customer_phone: Optional[str] = Field(
        default=None,
        description="Customer phone number",
    )
    on: Optional[str] = Field(
        default=None,
        description="Query date (YYYY-MM-DD)",
    )


@tool("order.status", args_schema=OrderStatusInput)
def order_status(
    order_id: Optional[str] = None,
    customer_phone: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve order status from orders + order_items (simplified schema).

    Lookup by order_id, or by an unambiguously resolved customer phone.
    Ambiguous phones return no order rows to avoid leaking other orders.
    """
    try:
        engine = _get_crm_engine()
        with engine.connect() as connection:
            order_columns = _columns(connection, "orders")
            amount_column = "total_vnd" if "total_vnd" in order_columns else "total_amount_vnd"
            tracking_column = "tracking" if "tracking" in order_columns else "tracking_number"
            selected = "order_id, customer_id, order_date, status"
            if tracking_column in order_columns:
                selected += f", {tracking_column}"
            if amount_column in order_columns:
                selected += f", {amount_column}"
            if order_id:
                order_rows = connection.execute(
                    text(
                        f"SELECT {selected} FROM orders WHERE order_id = :order_id"
                    ),
                    {"order_id": order_id.strip()},
                ).mappings().all()
            elif customer_phone:
                normalized = _normalize_phone(customer_phone)
                if not normalized or not _is_valid_phone(normalized):
                    return {"orders": [], "ambiguous": False, "error": None}
                customers = _resolve_crm_customers(connection, phone=normalized)
                distinct = {row["customer_id"] for row in customers}
                if len(distinct) != 1:
                    return {
                        "orders": [],
                        "ambiguous": len(distinct) > 1,
                        "error": None,
                    }
                order_rows = connection.execute(
                    text(
                        f"SELECT {selected} FROM orders "
                        "WHERE customer_id = :customer_id ORDER BY order_date DESC"
                    ),
                    {"customer_id": next(iter(distinct))},
                ).mappings().all()
            else:
                return {"orders": [], "ambiguous": False, "error": None}
            orders = []
            for row in order_rows:
                item_columns = _columns(connection, "order_items")
                item_order = "line_number" if "line_number" in item_columns else "order_item_id"
                item_fields = [
                    name for name in (
                        "order_item_id", "line_number", "sku", "variant_sku",
                        "product_name_snapshot", "quantity", "unit_price_vnd",
                        "line_total_vnd",
                    )
                    if name in item_columns
                ]
                items = connection.execute(
                    text(
                        f"SELECT {', '.join(item_fields)} FROM order_items "
                        f"WHERE order_id = :order_id ORDER BY {item_order}"
                    ),
                    {"order_id": row["order_id"]},
                ).mappings().all()
                amount = row.get(amount_column)
                tracking = row.get(tracking_column)
                orders.append(
                    {
                        "order_id": row["order_id"],
                        "customer_id": row["customer_id"],
                        "order_date": str(row["order_date"]),
                        "status": row["status"],
                        "tracking": tracking,
                        "total_vnd": amount,
                        "tracking_number": tracking,
                        "total_amount_vnd": amount,
                        "currency": row.get("currency"),
                        "items": [dict(item) for item in items],
                    }
                )
            return {"orders": orders, "ambiguous": False, "error": None}
    except Exception as error:  # noqa: BLE001
        logger.error("order.status failed: %s", error, exc_info=True)
        return {
            "orders": [],
            "ambiguous": False,
            "error": f"database_lookup_failed: {type(error).__name__}",
        }


# ---------------------------------------------------------------------------
# Callback
# ---------------------------------------------------------------------------

def choose_customer_id(customer_ids, customer_id: Optional[str] = None):
    """Pick the resolved person when one phone belongs to more than one profile."""
    distinct = set(customer_ids)
    if customer_id:
        if customer_id not in distinct:
            return None, "customer_not_found"
        return customer_id, None
    if len(distinct) != 1:
        return None, "ambiguous" if distinct else "customer_not_found"
    return next(iter(distinct)), None


class ScheduleCallbackInput(BaseModel):
    customer_phone: str = Field(
        description="Customer phone number",
    )
    callback_at: str = Field(
        description="Callback time in ISO datetime format",
    )
    note: Optional[str] = Field(
        default=None,
        description="Callback note",
    )
    customer_id: Optional[str] = Field(
        default=None,
        description="Resolved CRM customer when the phone is shared",
    )
    on: Optional[str] = Field(
        default=None,
        description="Date the callback was created (YYYY-MM-DD)",
    )


@tool("schedule.callback", args_schema=ScheduleCallbackInput)
def schedule_callback(
    customer_phone: str,
    callback_at: str,
    note: Optional[str] = None,
    customer_id: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Schedule a callback and confirm it only after the row commits."""
    try:
        scheduled = datetime.fromisoformat(callback_at)
    except ValueError:
        return {"callback_id": None, "moved_from": None, "error": "invalid_datetime"}
    holidays = {"2026-10-26", "2027-01-01"}
    moved_stamp = None
    while scheduled.date().isoformat() in holidays or scheduled.weekday() == 6 and not (
        9 <= scheduled.hour < 18
    ):
        scheduled += timedelta(days=1)
        scheduled = scheduled.replace(hour=max(scheduled.hour, 8))
        moved_stamp = scheduled.isoformat(timespec="minutes")
    if not (8 <= scheduled.hour < 21):
        scheduled = scheduled.replace(hour=8, minute=0)
        moved_stamp = scheduled.isoformat(timespec="minutes")
    moved_from = callback_at if moved_stamp else None
    try:
        engine = _get_crm_engine()
        with engine.begin() as connection:
            if not _columns(connection, "callbacks"):
                return {"callback_id": None, "moved_from": moved_from, "error": "unavailable"}
            customers = _resolve_crm_customers(connection, phone=_normalize_phone(customer_phone))
            chosen, error = choose_customer_id({row["customer_id"] for row in customers}, customer_id)
            if error:
                return {"callback_id": None, "moved_from": moved_from, "error": error}
            callback_id = next_callback_id(engine, connection)
            session_column, session_value = (
                (", source_session_id", ", :source_session_id")
                if "source_session_id" in _columns(connection, "callbacks")
                else ("", "")
            )
            connection.execute(
                text(
                    "INSERT INTO callbacks ("
                    f"callback_id, customer_id, scheduled_at, status, note{session_column}"
                    ") VALUES ("
                    f":callback_id, :customer_id, :scheduled_at, 'pending', :note{session_value})"
                ),
                {
                    "callback_id": callback_id,
                    "customer_id": chosen,
                    "scheduled_at": scheduled.isoformat(),
                    "note": note,
                    "source_session_id": _current_session_id(connection),
                },
            )
        return {"callback_id": callback_id, "callback_at": scheduled.isoformat(timespec="minutes"), "moved_from": moved_from}
    except Exception as error:  # noqa: BLE001
        logger.error("schedule.callback failed: %s", error, exc_info=True)
        return {"callback_id": None, "moved_from": moved_from, "error": "database_write_failed"}


# ---------------------------------------------------------------------------
# Handoff
# ---------------------------------------------------------------------------

class HandoffBrief(BaseModel):
    customer_phone: str = Field(
        pattern=r"^0[0-9]{9}$",
    )
    customer_name: Optional[str]
    customer_id: Optional[str] = None

    channel: Optional[Channel] = None

    escalation_reason: EscalationReason
    escalation_reason_detail: Optional[str] = None

    conversation_summary: str = Field(
        min_length=20,
        max_length=800,
    )

    product_advised: Optional[str]
    price_quoted_vnd: Optional[int]
    promo_code: Optional[str] = None

    facts_confirmed: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "A JSON object/dictionary mapping confirmed fact names to values. "
            "Pass an object, not a string containing serialized JSON."
        ),
    )
    open_questions: List[str] = Field(
        default_factory=list,
    )

    sentiment: Optional[Sentiment] = None

    next_action: str

    history_refs: List[str] = Field(
        default_factory=list,
    )

    generated_at: str


class HandoffTransferInput(BaseModel):
    brief: HandoffBrief
    on: Optional[str] = Field(
        default=None,
        description="Handoff date (YYYY-MM-DD)",
    )


@tool("handoff.transfer", args_schema=HandoffTransferInput)
def handoff_transfer(
    brief: HandoffBrief,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Transfer to a human agent; brief.facts_confirmed must be a JSON object."""
    payload = brief.model_dump(mode="json") if hasattr(brief, "model_dump") else dict(brief)
    try:
        engine = _get_crm_engine()
        with engine.begin() as connection:
            if not _columns(connection, "handoff_requests"):
                return {"ticket_id": None, "status": "unavailable", "error": "handoff store is not migrated"}
            ticket_id = next_ticket_id(engine, connection)
            brief_sql = ":brief" if connection.dialect.name == "sqlite" else "CAST(:brief AS jsonb)"
            connection.execute(
                text(
                    "INSERT INTO handoff_requests ("
                    "ticket_id, customer_id, brief, status"
                    ") VALUES ("
                    f":ticket_id, :customer_id, {brief_sql}, 'queued')"
                ),
                {
                    "ticket_id": ticket_id,
                    "customer_id": payload.get("customer_id"),
                    "brief": json.dumps(payload, ensure_ascii=False),
                },
            )
        return {"ticket_id": ticket_id, "status": "queued"}
    except Exception as error:  # noqa: BLE001
        logger.error("handoff.transfer failed: %s", error, exc_info=True)
        return {"ticket_id": None, "status": "unavailable", "error": "database_write_failed"}


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------

class MemoryReadInput(BaseModel):
    key: str = Field(
        description="Memory key",
    )
    on: Optional[str] = Field(
        default=None,
        description="Query date (YYYY-MM-DD)",
    )


@tool("memory.read", args_schema=MemoryReadInput)
def memory_read(
    key: str,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Read data from customer memory."""

    from src.graph.tool_observer import current_session_id
    session_id = current_session_id()
    if session_id:
        from src.graph.nodes.persistence_nodes import _successful_profile_updates
        from src.memory.working.postgres_store import get_postgres_memory_store
        store = get_postgres_memory_store()
        events = store.get_session_events(session_id, limit=1000)
        for fact in reversed(_successful_profile_updates(events)):
            if fact["key"] == key:
                return {"key": key, "value": fact["value"], "source": "current_session"}
        customer_id = store.get_session_customer_id(session_id)
        facts = store.get_profile_facts(customer_id) if customer_id else {}
        return {"key": key, "value": facts.get(key), "source": "profile" if key in facts else None}
    return {"key": key, "value": None}


class MemoryWriteInput(BaseModel):
    key: str = Field(
        description="Memory key",
    )
    value: Any = Field(
        description="Value to store",
    )
    provenance_session_id: Optional[str] = Field(
        default=None,
        description="Session that produced this fact",
    )
    on: Optional[str] = Field(
        default=None,
        description="Write date (YYYY-MM-DD)",
    )
    op: Literal["set", "supersede", "delete"] = "set"


@tool("memory.write", args_schema=MemoryWriteInput)
def memory_write(
    key: str,
    value: Any,
    provenance_session_id: Optional[str] = None,
    on: Optional[str] = None,
    op: Literal["set", "supersede", "delete"] = "set",
) -> Dict[str, Any]:
    """Queue an explicit profile fact for commit when the session ends."""

    return {
        "status": "queued_for_session_commit",
        "key": key,
        "provenance_session_id": provenance_session_id,
        "op": op,
    }


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

from src.graph.tool_observer import observe_tools
from src.tools.policy_tools import policy_lookup, privacy_request_deletion

M1_TOOLS = observe_tools([
    crm_get_customer,
    catalog_search,
    inventory_check,
    pricing_get_quote,
    order_create,
    order_update,
    schedule_callback,
    handoff_transfer,
    memory_read,
    memory_write,
    policy_lookup,
    privacy_request_deletion,
    order_status,
])

M2_TOOLS = observe_tools([
    order_status,
])

ALL_TOOLS = M1_TOOLS + M2_TOOLS

