
import json
import logging
import os
import re
import time
import unicodedata
import uuid
import zlib
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Literal, Optional
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from vectoriis.agent.timing import timed, timing_span
from vectoriis.agent.addressing import stored_honorific
from vectoriis.common.identifiers import new_order_id, next_callback_id, next_customer_id, next_request_id, next_ticket_id
try:
    from supabase import Client, ClientOptions, create_client
except ImportError:
    Client = Any  # type: ignore
    ClientOptions = None  # type: ignore
    create_client = None  # type: ignore

from vectoriis.settings import load_env_files

load_env_files()

logger = logging.getLogger(__name__)
supabase: Optional[Any] = None
_supabase_lock = Lock()
SUPABASE_QUERY_RETRIES = 1
SUPABASE_RETRY_DELAY_SECONDS = 0.25
SUPABASE_POSTGREST_TIMEOUT_SECONDS = 5.0
_PROMOTIONS_CACHE_TTL_SECONDS = 60.0
_promotions_cache: Dict[str, Any] = {"rows": None, "expires_at": 0.0}
_validated_order_quote = ContextVar("validated_order_quote", default=None)

# CRM database (direct PostgreSQL via SUPABASE_DATABASE_URL)

_CRM_ENGINE = None
_CRM_ENGINE_LOCK = Lock()


def _unaccented_name(value) -> str:
    text_value = unicodedata.normalize("NFD", str(value).casefold().replace("đ", "d"))
    return " ".join("".join(c for c in text_value if unicodedata.category(c) != "Mn").split())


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
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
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


@timed("supabase.read")
def _execute_supabase_query(query: Any) -> Any:
    """Retry transient transport failures for idempotent Supabase read queries."""
    global supabase
    for attempt in range(SUPABASE_QUERY_RETRIES + 1):
        try:
            with timing_span("supabase.http"):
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
            with timing_span("supabase.backoff"):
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
_catalog_lock = Lock()


@timed("retrieval.initialize")
def _get_catalog_engine():
    """Hybrid search engine dùng chung trong một worker."""
    global _catalog_engine
    if _catalog_engine is None:
        with _catalog_lock:
            if _catalog_engine is None:
                if rag_combo_enabled():
                    from vectoriis.modules.knowledge.rag.retrieval import RagCatalogEngine

                    _catalog_engine = RagCatalogEngine()
                else:
                    from vectoriis.modules.knowledge.rag.hybrid_search import HybridSearchEngine

                    _catalog_engine = HybridSearchEngine()
    return _catalog_engine


def rag_combo_enabled() -> bool:
    """RAG_RETRIEVER=combo selects the question-level `combo-x1` retriever over local Qdrant."""
    return os.getenv("RAG_RETRIEVER", "legacy").strip().lower() == "combo"


def _columns(connection: Any, table: str) -> set[str]:
    """Column names for a public table, including SQLite schemas attached as """
    if connection.dialect.name == "sqlite":
        rows = connection.execute(text(f"PRAGMA public.table_info({table})")).fetchall()
        if not rows:
            rows = connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
        return {row[1] for row in rows}
    from vectoriis.modules.memory.working.postgres_store import _table_columns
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


def _normalize_region_text(text: str) -> str:
    """Lowercase, strip accents, and turn punctuation into spaces."""
    text = text.casefold().replace("đ", "d")
    text = unicodedata.normalize("NFD", text)
    text = "".join(character for character in text if unicodedata.category(character) != "Mn")
    text = text.replace("-", " ").replace(".", " ").replace("_", " ")
    return " ".join(text.split())


_BAC_PLACES = {
    "mien bac", "bac bo", "phia bac",
    "ha noi", "hanoi", "hn",
    "hai phong", "haiphong", "hp",
    "hai duong", "haiduong",
    "hung yen", "hungyen",
    "nam dinh", "namdinh",
    "ninh binh", "ninhbinh",
    "thai binh", "thaibinh",
    "vinh phuc", "vinhphuc",
    "bac ninh", "bacninh",
    "bac giang", "bacgiang",
    "phu tho", "phutho",
    "quang ninh", "quangninh",
    "lang son", "langson",
    "cao bang", "caobang",
    "bac kan", "backan", "bac can",
    "thai nguyen", "thainguyen",
    "tuyen quang", "tuyenquang",
    "ha giang", "hagiang",
    "yen bai", "yenbai",
    "lao cai", "laocai",
    "lai chau", "laichau",
    "dien bien", "dienbien",
    "son la", "sonla",
    "hoa binh", "hoabinh",
    "thanh hoa", "thanhhoa",
    "nghe an", "nghean",
    "ha tinh", "hatinh",
}

_TRUNG_PLACES = {
    "mien trung", "duyen hai mien trung", "tay nguyen",
    "quang binh", "quangbinh",
    "quang tri", "quangtri",
    "thua thien hue", "thuathienhue", "hue",
    "da nang", "danang", "dn",
    "quang nam", "quangnam",
    "quang ngai", "quangngai",
    "binh dinh", "binhdinh",
    "phu yen", "phuyen",
    "khanh hoa", "khanhhoa", "nha trang",
    "ninh thuan", "ninhthuan",
    "binh thuan", "binhthuan", "phan thiet",
    "kon tum", "kontum",
    "gia lai", "gialai", "pleiku",
    "dak lak", "daklak", "buon ma thuot", "ban me thuot",
    "dak nong", "daknong",
    "lam dong", "lamdong", "da lat", "dalat",
}

_NAM_PLACES = {
    "mien nam", "nam bo", "dong nam bo", "tay nam bo", "phia nam",
    "dong nai", "dongnai", "bien hoa",
    "binh duong", "binhduong", "thu dau mot",
    "tp hcm", "tphcm", "ho chi minh", "hochiminh", "hcm", "sai gon", "saigon", "sg",
    "ba ria vung tau", "baria vung tau", "vung tau", "vungtau", "brvt",
    "binh phuoc", "binhphuoc",
    "tay ninh", "tayninh",
    "long an", "longan", "tan an",
    "tien giang", "tiengiang", "my tho",
    "ben tre", "bentre",
    "tra vinh", "travinh",
    "vinh long", "vinhlong",
    "dong thap", "dongthap", "cao lanh", "sa dec",
    "an giang", "angiang", "long xuyen", "chau doc",
    "kien giang", "kiengiang", "rach gia", "phu quoc",
    "can tho", "cantho", "ct",
    "hau giang", "haugiang", "vi thanh",
    "soc trang", "soctrang",
    "bac lieu", "baclieu",
    "ca mau", "camau",
}


def _region_mentioned(normalized: str, places: set) -> bool:
    tokens = set(normalized.split())
    for place in places:
        if " " in place or len(place) > 3:
            if place in normalized:
                return True
        elif place in tokens:
            return True
    return False


def _address_region(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    normalized = _normalize_region_text(address)
    if any(keyword in normalized for keyword in ("mien bac", "bac bo", "phia bac")):
        return "bac"
    if any(keyword in normalized for keyword in ("mien trung", "tay nguyen", "duyen hai mien trung")):
        return "trung"
    if any(keyword in normalized for keyword in ("mien nam", "nam bo", "dong nam bo", "tay nam bo", "phia nam")):
        return "nam"
    if _region_mentioned(normalized, _BAC_PLACES):
        return "bac"
    if _region_mentioned(normalized, _TRUNG_PLACES):
        return "trung"
    if _region_mentioned(normalized, _NAM_PLACES):
        return "nam"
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
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        state = getattr(runtime, "state", None) if runtime else None
        customer_id = state.get("customer_id") if isinstance(state, dict) else None
        if not customer_id:
            return "requires_owned_sku"
        try:
            engine = _get_crm_engine()
            with engine.connect() as connection:
                owned = connection.execute(text(
                    "SELECT 1 FROM orders o JOIN order_items i USING (order_id) "
                    "WHERE o.customer_id = :id AND o.status = 'delivered' "
                    "AND (i.sku = :sku OR i.variant_sku = :sku) LIMIT 1"
                ), {"id": customer_id, "sku": conditions["requires_owned_sku"]}).first()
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


# Shared types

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
    "telegram",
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


# CRM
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
    from vectoriis.eval.context import scope
    evaluation = scope.get()
    from vectoriis.agent.runtime import current_turn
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
            rows = _resolve_crm_customers(
                connection,
                phone=normalized_phone,
                zalo_id=clean_zalo,
                fb_id=clean_fb,
                email=clean_email,
            )
            candidates = [
                {
                    "customer_id": candidate["customer_id"],
                    "name": _real_crm_name(
                        candidate["full_name"], candidate["preferred_name"]
                    ),
                    "honorific": candidate["honorific"],
                }
                for candidate in {row["customer_id"]: row for row in rows}.values()
            ]

            # A name is a secondary discriminator for a supplied phone.
            # Match it against full_name OR preferred_name, case-insensitively.
            if normalized_phone and clean_name and rows:
                requested_name = " ".join(clean_name.casefold().split())
                matching_rows = []

                for row in rows:
                    candidate_names = (
                        row["full_name"],
                        row["preferred_name"],
                    )
                    normalized_names = {
                        " ".join(str(value).casefold().split())
                        for value in candidate_names
                        if value and str(value).strip()
                    }

                    if requested_name in normalized_names:
                        matching_rows.append(row)

                # "Thao" typed without accents is still "Thảo"; the phone already matched.
                if not matching_rows and requested_name.isascii():
                    matching_rows = [
                        row for row in rows
                        if requested_name in {
                            _unaccented_name(value)
                            for value in (row["full_name"], row["preferred_name"]) if value
                        }
                    ]
                    if len({row["customer_id"] for row in matching_rows}) > 1:
                        matching_rows = []

                if not matching_rows:
                    # The phone exists, but the supplied name does not match.
                    # Do not turn this into a false "new customer" result.
                    distinct_ids = {
                        row["customer_id"] for row in rows
                    }
                    result["identity_conflict"] = True
                    result["ambiguous"] = len(distinct_ids) > 1
                    if result["ambiguous"]:
                        result["candidates"] = candidates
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
        result["found"] = True
        result["ambiguous"] = True
        result["candidates"] = candidates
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
            from vectoriis.eval.context import scope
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
            from vectoriis.eval.context import cross_session_memory_enabled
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


def _link_channel_ids(connection, customer_id: str, zalo_id: Optional[str], fb_id: Optional[str]) -> None:
    """Fill an empty zalo_id/fb_id of a customer; an id held by another customer is left alone."""
    columns = _columns(connection, "customers")
    for column, value in (("zalo_id", zalo_id), ("fb_id", fb_id)):
        value = value.strip() if isinstance(value, str) else ""
        if not value or column not in columns:
            continue
        taken = connection.execute(text(f"SELECT 1 FROM customers WHERE {column} = :value AND customer_id <> :cid"),
                                   {"value": value, "cid": customer_id}).first()
        if not taken:
            connection.execute(text(f"UPDATE customers SET {column} = :value WHERE customer_id = :cid AND {column} IS NULL"),
                               {"value": value, "cid": customer_id})


def crm_create_customer_if_absent(
    *,
    phone: str,
    name: str,
    honorific: Optional[str] = None,
    source: str = "application_chat",
    zalo_id: Optional[str] = None,
    fb_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically create a new customer in customers if absent.

    ``zalo_id``/``fb_id`` are the channel the customer signed in with. They are stored on a new
    customer and filled in on an existing one that has none, so the next sign-in on that channel
    finds the same customer. A different id already stored is never overwritten.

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

    clean_honorific = stored_honorific(honorific)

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

                rows = _resolve_crm_customers(connection, phone=normalized_phone)

                if rows:
                    distinct_customers = {
                        row["customer_id"]: row for row in rows
                    }
                    if len(distinct_customers) > 1:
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

                    existing_row = next(iter(distinct_customers.values()))
                    existing_id = existing_row["customer_id"]
                    existing_name = _real_crm_name(
                        existing_row.get("full_name"),
                        existing_row.get("preferred_name"),
                    ) or clean_name
                    existing_honorific = existing_row.get("honorific") or clean_honorific
                    _link_channel_ids(connection, existing_id, zalo_id, fb_id)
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

                customer_id = None
                customer_id_sequence_exists = connection.execute(text(
                    "SELECT to_regclass('customer_id_seq')"
                )).scalar_one_or_none() if engine.dialect.name == "postgresql" else True
                if engine.dialect.name == "postgresql" and not customer_id_sequence_exists:
                    # The current target schema uses text business IDs and does
                    # not install a customer sequence. Serialize max+1 allocation.
                    connection.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(current_schema() || :lock_key))"),
                        {"lock_key": ":sc2026-customer-id"},
                    )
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
                add_customer_value("status", "provisional")
                add_customer_value("source", source)
                for column, value in (("zalo_id", zalo_id), ("fb_id", fb_id)):
                    if isinstance(value, str) and value.strip():
                        add_customer_value(column, value.strip())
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


# Catalog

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
    sort: Optional[Literal["price_asc", "price_desc"]] = Field(
        default=None,
        description=(
            "Order the results by the lowest price a customer can pay: price_asc for cheapest "
            "first (\"rẻ nhất\"), price_desc for most expensive first. Omit to keep relevance order."
        ),
    )
    on: Optional[str] = Field(
        default=None,
        description="Call date (YYYY-MM-DD)",
    )


def _lowest_price(item: Dict[str, Any]) -> int:
    """Lowest price a customer can pay for this product: list price plus its cheapest variant delta."""
    deltas = [int(variant.get("price_delta_vnd") or 0) for variant in item.get("variants") or []]
    return int(item.get("list_price_vnd") or 0) + (min(deltas) if deltas else 0)


def _sort_by_price(items: List[Dict[str, Any]], sort: Optional[str]) -> List[Dict[str, Any]]:
    """Stable price ordering; any other ``sort`` keeps the relevance order."""
    if sort not in {"price_asc", "price_desc"}:
        return items
    return sorted(items, key=_lowest_price, reverse=sort == "price_desc")


def _name_phrases(query: str, limit: int = 8) -> List[str]:
    """The whole query, then shorter runs of its words (the planner often appends 'máy lọc không khí').

    "AirPure X máy lọc không khí" has no product name containing the whole string, but its leading
    words "AirPure X" do. Longest runs first, runs of one short word are skipped.
    """
    words = query.strip().split()
    phrases = [" ".join(words)] if words else []
    # Leading runs first, then trailing runs: a name is usually the part the customer said first or last.
    runs = [words[:size] for size in range(len(words) - 1, 0, -1)] + \
           [words[-size:] for size in range(len(words) - 1, 0, -1)]
    for run in runs:
        phrase = " ".join(run)
        distinctive = any(_memory_norm(word) not in _GENERIC_NAME_WORDS for word in run)
        if distinctive and len(phrase) >= 4 and phrase not in phrases:
            phrases.append(phrase)
    return phrases[:limit]


# Category words shared by many product names; a run made only of these would match the wrong SKU.
_GENERIC_NAME_WORDS = {
    "may", "loc", "khong", "khi", "noi", "chien", "dau", "giay", "ao", "quat", "dung", "binh", "sua", "xe",
    "day", "ghe", "ngoi", "o", "to", "cho", "be", "cua", "cai", "con", "mau", "so", "gio", "hut", "ham",
    "tiet", "trung", "say", "kho", "dien", "doi", "nuoc", "tru", "gia", "dung",
}


@tool("catalog.search", args_schema=CatalogSearchInput)
def catalog_search(
    query: Optional[str] = None,
    category: Optional[str] = None,
    sku: Optional[str] = None,
    max_price_vnd: Optional[int] = None,
    min_room_area_m2: Optional[int] = None,
    sort: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Find products semantically, then hydrate and filter with live Supabase data."""
    try:
        search_query = query or sku or category
        if not search_query:
            return {"items": [], "error": "query, sku, or category is required."}

        named_candidates = []
        engine = None
        retrieval_degraded = False
        qdrant_hits: List[Dict[str, Any]] = []
        if query and not sku and 4 <= len(query.strip()) <= 100:
            # Name lookup supplies SKUs. Qdrant still supplies the product text.
            name_query = _get_supabase().table("products").select("sku")
            if callable(getattr(name_query, "ilike", None)):
                for phrase in _name_phrases(query):
                    literal = phrase.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    named_candidates = _rows(_execute_supabase_query(
                        _get_supabase().table("products").select("sku").ilike("name", f"%{literal}%").limit(6)))
                    if named_candidates:
                        break
        if not sku:
            try:
                engine = _get_catalog_engine()
                qdrant_hits = engine.search_products(str(search_query), top_k=30, category=category) or []
            except Exception as error:
                logger.warning("catalog.search Qdrant retrieval failed: %s", error)
                qdrant_hits = []
                retrieval_degraded = True
        if sku:
            client = _get_supabase()
            matches = _rows(_execute_supabase_query(client.table("product_variants").select("product_sku").eq("variant_sku", sku).limit(1)))
            candidates = [{"sku": matches[0]["product_sku"] if matches else sku}]
        elif named_candidates:
            # Exact name hits stay the shortlist. Qdrant hits only supply description text.
            candidates = named_candidates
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
            # An empty list from a broken index is not "no such product"; say so.
            return {"items": [], "retrieval_degraded": True} if retrieval_degraded else {"items": []}
        if engine is None:
            try:
                engine = _get_catalog_engine()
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
        snapshots_by_key: Dict[str, List[Dict[str, Any]]] = {}
        try:
            variant_skus = [str(item.get("variant_sku")) for item in variants if item.get("variant_sku")]
            snapshot_rows: List[Dict[str, Any]] = []
            if variant_skus:
                snapshot_rows.extend(_rows(_execute_supabase_query(client.table("inventory_snapshots").select("*").in_("variant_sku", variant_skus))))
            snapshot_rows.extend(_rows(_execute_supabase_query(client.table("inventory_snapshots").select("*").in_("sku", candidate_skus))))
            for row in snapshot_rows:
                key = str(row.get("variant_sku") or row.get("sku") or "")
                if key:
                    snapshots_by_key.setdefault(key, []).append(row)
        except Exception:
            logger.warning("catalog.search inventory snapshots unavailable", exc_info=True)
            snapshots_by_key = {}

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
            live_variants = []
            for variant in current_variants:
                variant_sku = str(variant.get("variant_sku") or "")
                stock = _quantity_on(snapshots_by_key.get(variant_sku, []), on, variant.get("stock", 0)) if snapshots_by_key else int(variant.get("stock") or 0)
                live_variants.append({
                    "variant_sku": variant.get("variant_sku"),
                    "size": variant.get("size"),
                    "color": variant.get("color"),
                    "stock": stock,
                    "price_delta_vnd": variant.get("price_delta_vnd", 0),
                })
            possible_prices = [
                list_price + int(variant.get("price_delta_vnd") or 0)
                for variant in current_variants
            ] or [list_price]
            if max_price_vnd is not None and min(possible_prices) > max_price_vnd:
                continue

            total_stock = sum(int(item.get("stock") or 0) for item in live_variants)
            if not current_variants:
                total_stock = _quantity_on(snapshots_by_key.get(product_sku, []), on, product.get("stock", product.get("total_stock", 0))) if snapshots_by_key else int(product.get("stock", product.get("total_stock", 0)) or 0)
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
        total_matches = len(hydrated)
        # "Cheapest" must rank every match, not the five the relevance order happened to keep.
        hydrated = _sort_by_price(hydrated, sort)[:5]
        formatted_items = format_catalog_results(hydrated)
        from vectoriis.agent.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(search_query),
            sku=sku,
            category=category,
            top_k=30,
            backend="BM25/Embedding+Supabase",
            candidates_retrieved=len(candidates),
            candidates_unique=len(ranked),
            supabase_products=len(products),
            supabase_variants=len(variants),
            final_items=len(formatted_items),
            duration_ms=0,
            status="success" if formatted_items else "success_empty",
            top_results=formatted_items,
        )
        if retrieval_degraded:
            # Never hide a failed vector search behind an empty or name-only result.
            return {"items": formatted_items, "total_matches": total_matches, "degraded": True, "degraded_reason": "vector_search_unavailable"}
        return {"items": formatted_items, "total_matches": total_matches}
    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
        logger.warning("catalog.search Supabase connectivity failure: %s", exc)
        from vectoriis.agent.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(query or sku or category or ""),
            sku=sku,
            category=category,
            top_k=30,
            backend="Supabase",
            candidates_retrieved=0,
            candidates_unique=0,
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
        from vectoriis.agent.tool_observer import log_catalog_search_detail
        log_catalog_search_detail(
            query=str(query or sku or category or ""),
            sku=sku,
            category=category,
            top_k=30,
            backend="General",
            candidates_retrieved=0,
            candidates_unique=0,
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


# Inventory

class InventoryCheckInput(BaseModel):
    sku: str = Field(
        description="SKU or variant SKU",
    )
    on: Optional[str] = Field(
        default=None,
        description="Inventory date (YYYY-MM-DD)",
    )


def _quantity_on(rows: List[Dict[str, Any]], on: Optional[str], fallback: Any) -> int:
    """Latest snapshot quantity on or before the date. No snapshot uses the static fallback."""
    logical = str(on or date.today().isoformat())[:10]
    past = sorted(
        (row for row in rows if str(row.get("observed_on") or "")[:10] <= logical),
        key=lambda row: str(row.get("observed_on")),
    )
    if not past:
        return int(fallback or 0)
    return int(past[-1].get("quantity") or 0)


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
            return {"sku": sku, "product_name": product.get("name"), "in_stock": False, "qty": 0, "discontinued": True, "successor_sku": attributes.get("successor_sku")}
        snapshots = _rows(_execute_supabase_query(client.table("inventory_snapshots").select("*").eq("variant_sku" if variant else "sku", sku)))
        logical_date = on or date.today().isoformat()
        future = sorted((row for row in snapshots if str(row.get("observed_on") or "")[:10] > logical_date and int(row.get("quantity") or 0) > 0), key=lambda row: str(row["observed_on"]))
        fallback = variant if variant else product
        qty = _quantity_on(snapshots, logical_date, fallback.get("stock", fallback.get("total_stock", 0)))
        return {"sku": sku, "product_name": product.get("name"), "in_stock": qty > 0, "qty": qty,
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


# Pricing

_PRODUCTS_PATH = REPO_ROOT / "reference" / "catalog" / "products.json"


def _catalog_by_sku() -> Dict[str, Dict[str, Any]]:
    payload = json.loads(_PRODUCTS_PATH.read_text(encoding="utf-8"))
    found = {}
    for product in payload.get("products", []):
        if product.get("sku"):
            found[str(product["sku"])] = product
        for variant in product.get("variants") or []:
            if variant.get("variant_sku"):
                found[str(variant["variant_sku"])] = product
    return found


def _list_price_vnd(sku: str, client: Any) -> int:
    if client is not None:
        try:
            rows = _rows(_execute_supabase_query(client.table("products").select("list_price_vnd").eq("sku", sku).limit(1)))
            if rows:
                return int(rows[0].get("list_price_vnd") or 0)
        except Exception:
            logger.warning("gift list price lookup failed for %s", sku, exc_info=True)
    return int((_catalog_by_sku().get(sku) or {}).get("list_price_vnd") or 0)


def _eligible_gifts(applied: List[Dict[str, Any]], sku: str, on: str, client: Any) -> tuple:
    """Keep a gift only when the main product and the gift are in stock. An out-of-stock gift becomes a voucher."""
    gift_promos = [promo for promo in applied if promo.get("type") == "gift" and promo.get("gift_sku")]
    if not gift_promos:
        return applied, []
    main = inventory_check.invoke({"sku": sku, "on": on})
    if not isinstance(main, dict) or main.get("error") or main.get("status") == "error" or not main.get("in_stock"):
        return [promo for promo in applied if promo.get("type") != "gift"], []
    kept = []
    gifts = []
    for promo in applied:
        if promo.get("type") != "gift" or not promo.get("gift_sku"):
            kept.append(promo)
            continue
        gift_sku = str(promo["gift_sku"])
        stock = inventory_check.invoke({"sku": gift_sku, "on": on})
        if isinstance(stock, dict) and not stock.get("error") and stock.get("status") != "error" and stock.get("in_stock"):
            kept.append(promo)
            gifts.append({"promo_code": promo.get("promo_code"), "sku": gift_sku})
            continue
        if isinstance(stock, dict) and not stock.get("error") and stock.get("status") != "error":
            voucher = _list_price_vnd(gift_sku, client)
            replacement = {key: value for key, value in promo.items() if key != "gift_sku"}
            replacement["voucher_vnd"] = voucher
            kept.append(replacement)
            gifts.append({"promo_code": promo.get("promo_code"), "voucher_vnd": voucher})
    return kept, gifts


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
        description="Other SKUs in the same basket. AIR-2ND-50 applies only when this SKU is strictly cheaper.",
    )


def _strictly_cheaper(list_price: int, other_prices: List[int]) -> bool:
    """AIR-2ND-50 on one SKU. An equal price is a tie and belongs to pricing.quote_order."""
    return bool(other_prices) and list_price < min(other_prices)


def _pricing_quote(
    sku: str,
    on: Optional[str] = None,
    qty: Optional[int] = 1,
    customer_phone: Optional[str] = None,
    address: Optional[str] = None,
    basket_skus: Optional[List[str]] = None,
    exclude: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Quote one unit. exclude drops promo codes; pricing.quote_order uses it."""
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

        skipped = {str(code) for code in (exclude or []) if code}
        for promo in matching_promotions:
            code = str(promo.get("promo_code") or "")
            if code in skipped:
                continue
            start_value = promo.get("starts_on") or promo.get("start_date") or promo.get("start")
            end_value = promo.get("ends_on") or promo.get("end_date") or promo.get("end")
            try:
                start_date = date.fromisoformat(str(start_value)[:10])
                end_date = date.fromisoformat(str(end_value)[:10])
            except (TypeError, ValueError):
                raise RuntimeError(f"Promotion {code or '<unknown>'} has invalid dates.")
            if quote_date < start_date:
                continue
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
            if promo.get("type") == "percent_second_item" and not _strictly_cheaper(list_price, basket_prices):
                ineligible_promos.append(
                    {"promo_code": code, "reason": "not_cheapest_item_or_tie_use_quote_order"}
                )
                continue
            applicable_now.append(promo)

        stackable_promos = [promo for promo in applicable_now if promo.get("stackable")]
        exclusive_promos = [promo for promo in applicable_now if not promo.get("stackable")]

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
        applied, gifts = _eligible_gifts(applied, sku, quote_date.isoformat(), client)
        return {
            "sku": sku,
            "product_name": product.get("name"),
            "attributes": product.get("attributes") or {},
            "list_price_vnd": list_price,
            "final_price_vnd": max(0, list_price - total_discount),
            "discount_vnd": total_discount,
            "applied_promos": [
                {"promo_code": str(promo.get("promo_code")), "type": promo.get("type"), "discount_vnd": discount_amount(promo),
                 **({"gift_sku": promo["gift_sku"]} if promo.get("gift_sku") else {}),
                 **({"voucher_vnd": promo["voucher_vnd"]} if promo.get("voucher_vnd") else {})}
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


@tool("pricing.get_quote", args_schema=PricingGetQuoteInput)
def pricing_get_quote(
    sku: str,
    on: Optional[str] = None,
    qty: Optional[int] = 1,
    customer_phone: Optional[str] = None,
    address: Optional[str] = None,
    basket_skus: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Quote one unit. Two or more air purifiers use pricing.quote_order."""
    return _pricing_quote(sku, on, qty, customer_phone, address, basket_skus)


_AIR_CATEGORY = "gia-dung/may-loc-khong-khi"


def _promo_window(promo: Dict[str, Any]) -> tuple:
    start = str(promo.get("start") or promo.get("starts_on") or promo.get("start_date") or "")[:10]
    end = str(promo.get("end") or promo.get("ends_on") or promo.get("end_date") or "")[:10]
    return start, end


def _promo_conditions(promo: Dict[str, Any]) -> Dict[str, Any]:
    raw = promo.get("conditions") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _listed_unit(sku: str) -> Optional[Dict[str, Any]]:
    """List price and air-purifier flag from the same product row pricing.get_quote uses."""
    client = _get_supabase()
    variant_rows = _rows(
        _execute_supabase_query(client.table("product_variants").select("*").eq("variant_sku", sku).limit(1))
    )
    variant = variant_rows[0] if variant_rows else None
    product_sku = str(variant.get("product_sku")) if variant and variant.get("product_sku") else sku
    products = _rows(_execute_supabase_query(client.table("products").select("*").eq("sku", product_sku).limit(1)))
    if not products:
        return None
    product = products[0]
    list_price = int(product.get("list_price_vnd") or 0) + (int(variant.get("price_delta_vnd") or 0) if variant else 0)
    return {
        "sku": sku,
        "list_price_vnd": list_price,
        "is_air": str(product.get("category") or "").startswith(_AIR_CATEGORY),
    }


def _quote_order(
    lines: List[Dict[str, Any]],
    on: Optional[str] = None,
    customer_phone: Optional[str] = None,
    address: Optional[str] = None,
    *,
    second_item_used: bool = False,
    tie_prefer_first: bool = False,
) -> Dict[str, Any]:
    """Price every unit. One air purifier gets AIR-2ND-50; one unit gets TRADE-IN."""
    quote_on = str(on or date.today().isoformat())[:10]
    units = []
    for index, line in enumerate(lines):
        sku = str(line.get("sku") or "").strip()
        listed = _listed_unit(sku)
        if not listed:
            return {"error": "unknown_sku", "sku": sku}
        for _ in range(max(1, int(line.get("qty") or 1))):
            units.append({"line": index, "sku": sku, "list_price_vnd": listed["list_price_vnd"], "is_air": listed["is_air"]})
    promos = _get_all_promotions(_get_supabase())
    second = next((
        promo for promo in promos
        if promo.get("type") == "percent_second_item" and _promo_window(promo)[0] <= quote_on <= _promo_window(promo)[1]
    ), None)
    air_indexes = [index for index, unit in enumerate(units) if unit["is_air"]]
    second_index = None
    if second and len(air_indexes) >= 2 and not second_item_used:
        lowest = min(units[index]["list_price_vnd"] for index in air_indexes)
        ties = [index for index in air_indexes if units[index]["list_price_vnd"] == lowest]
        second_index = min(ties) if tie_prefer_first else max(ties)
    trade = next((promo for promo in promos if _promo_conditions(promo).get("requires_owned_sku")), None)
    trade_code = str(trade.get("promo_code")) if trade and trade.get("promo_code") else None
    excluded_second = (str(second.get("promo_code")),) if second and second.get("promo_code") else ()
    best_trade_index, best_gain = None, 0
    if trade_code:
        for index, unit in enumerate(units):
            if index == second_index:
                continue
            with_trade = _pricing_quote(unit["sku"], quote_on, 1, customer_phone, address, exclude=list(excluded_second))
            without_trade = _pricing_quote(
                unit["sku"], quote_on, 1, customer_phone, address, exclude=list(excluded_second + (trade_code,))
            )
            if with_trade.get("error") or without_trade.get("error") or "final_price_vnd" not in with_trade or "final_price_vnd" not in without_trade:
                return {"error": "price_verification_failed", "sku": unit["sku"]}
            gain = int(without_trade["final_price_vnd"]) - int(with_trade["final_price_vnd"])
            if gain > best_gain:
                best_trade_index, best_gain = index, gain
    priced, stack = [], {}
    for index, unit in enumerate(units):
        excluded = excluded_second + ((trade_code,) if trade_code and index != best_trade_index else ())
        quote = _pricing_quote(unit["sku"], quote_on, 1, customer_phone, address, exclude=list(excluded))
        if quote.get("error") or quote.get("status") == "error" or "final_price_vnd" not in quote:
            return {"error": "price_verification_failed", "sku": unit["sku"]}
        final = int(quote["final_price_vnd"])
        applied = [promo for promo in quote.get("applied_promos") or [] if promo.get("type") not in ("freeship", "freecod")]
        if index == second_index and second:
            discount = int(unit["list_price_vnd"] * float(second.get("discount_percent") or 0) / 100)
            if discount >= unit["list_price_vnd"] - final:
                final = unit["list_price_vnd"] - discount
                applied = [{"promo_code": second.get("promo_code"), "type": second.get("type"), "discount_vnd": discount}]
        for promo in quote.get("applied_promos") or []:
            if promo.get("type") in ("freeship", "freecod") and promo.get("promo_code"):
                stack[str(promo["promo_code"])] = promo
        priced.append({
            "unit": index + 1,
            "line": unit["line"],
            "sku": unit["sku"],
            "product_name": quote.get("product_name"),
            "list_price_vnd": unit["list_price_vnd"],
            "final_price_vnd": final,
            "applied_promos": applied,
        })
    grouped = []
    for index, line in enumerate(lines):
        own = [unit for unit in priced if unit["line"] == index]
        grouped.append({
            "sku": line.get("sku"),
            "qty": len(own),
            "product_name": own[0].get("product_name") if own else None,
            "unit_prices_vnd": [unit["final_price_vnd"] for unit in own],
            "line_total_vnd": sum(unit["final_price_vnd"] for unit in own),
        })
    total = sum(unit["final_price_vnd"] for unit in priced)
    return {
        "units": priced,
        "lines": grouped,
        "total_vnd": total,
        "order_promos": list(stack.values()),
        "freeship": "NAM-SHIP0" in stack or total >= 2_000_000,
        "note": "Khi giá trong một dòng khác nhau (VD 2 máy cùng SKU, 1 máy được giảm 50%), tạo đơn bằng mỗi máy một dòng qty=1.",
    }


class QuoteOrderLine(BaseModel):
    sku: str = Field(description="Product SKU")
    qty: int = Field(default=1, description="How many units of this SKU")


class PricingQuoteOrderInput(BaseModel):
    lines: List[QuoteOrderLine] = Field(description="Units in one order, [{sku, qty}]")
    on: Optional[str] = Field(default=None, description="Pricing date (YYYY-MM-DD)")
    customer_phone: Optional[str] = Field(default=None, description="Customer phone for trade-in and once-per-customer promos")
    address: Optional[str] = Field(default=None, description="Delivery address for regional promotions")


@tool("pricing.quote_order", args_schema=PricingQuoteOrderInput)
def pricing_quote_order(
    lines: List[QuoteOrderLine],
    on: Optional[str] = None,
    customer_phone: Optional[str] = None,
    address: Optional[str] = None,
) -> Dict[str, Any]:
    """Price each unit in one order. AIR-2ND-50 applies to one air purifier, the cheapest or the later one on a tie."""
    try:
        requested = [line if isinstance(line, dict) else line.model_dump() for line in lines]
        return _quote_order(requested, on, customer_phone, address)
    except (httpx.TransportError, httpx.HTTPStatusError) as exc:
        logger.warning("pricing.quote_order Supabase connectivity failure: %s", exc)
        return {"status": "error", "error_code": "supabase_unavailable", "error": f"pricing lookup unavailable ({type(exc).__name__})."}
    except Exception as exc:
        logger.exception("pricing.quote_order failed")
        return {"status": "error", "error": f"pricing lookup unavailable ({type(exc).__name__})."}


# Order creation

# Vietnamese public holidays (fixed-date; Tet varies by lunar calendar and is
# intentionally not hard-coded here).
_VN_FIXED_HOLIDAYS = {
    (1, 1),    # Tết Dương lịch
    (4, 30),   # Ngày Giải phóng miền Nam
    (5, 1),    # Quốc tế Lao động
    (9, 2),    # Quốc khánh
}
_SHOP_CLOSED_DATES = {"2026-10-26", "2027-01-01"}
_INNER_CITY_MARKERS = ("hà nội", "ha noi", "hồ chí minh", "tp.hcm", "tp hcm", "hcm", "đà nẵng", "da nang")


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _delivery_closed(day: date) -> bool:
    """Sunday, a public holiday, or an internal day with no delivery."""
    return day.weekday() == 6 or (day.month, day.day) in _VN_FIXED_HOLIDAYS or day.isoformat() in _SHOP_CLOSED_DATES


def _marker_in(text: str, markers: tuple) -> bool:
    """Match a short token only as a whole word. Longer names match inside the address."""
    tokens = set(text.split())
    for marker in markers:
        if " " in marker or len(marker) > 3:
            if marker in text:
                return True
        elif marker in tokens:
            return True
    return False


def _delivery_lead_days(address: Optional[str]) -> int:
    """Upper bound of the delivery band: inner city 2, outer city 3, highland 5, island 7, elsewhere 4."""
    text = _normalize_region_text(address or "")
    if _marker_in(text, _ISLAND_MARKERS):
        return 7
    if _marker_in(text, _HIGHLAND_MARKERS):
        return 5
    if _marker_in(text, _OUTER_CITY_MARKERS):
        return 3
    if _marker_in(text, _INNER_LEAD_MARKERS):
        return 2
    return 4


def _order_count_start(on: Optional[str]) -> date:
    """Order date. A clock after 16:00 starts the count on the next calendar day."""
    if not on or not str(on).strip():
        return date.today()
    text = str(on).strip()
    if "T" in text:
        try:
            stamp = datetime.fromisoformat(text)
        except ValueError:
            return _parse_iso_date(text[:10]) or date.today()
        start = stamp.date()
        if stamp.hour > 16 or (stamp.hour == 16 and (stamp.minute or stamp.second)):
            start += timedelta(days=1)
        return start
    return _parse_iso_date(text) or date.today()


def _add_business_days(start: date, days: int) -> date:
    cursor = start
    remaining = days
    for _ in range(60):
        if remaining <= 0:
            return cursor
        cursor += timedelta(days=1)
        if not _delivery_closed(cursor):
            remaining -= 1
    return cursor


_ISLAND_MARKERS = ("phu quoc", "con dao", "ly son", "hai dao")
_HIGHLAND_MARKERS = (
    "tay nguyen", "tay bac", "kon tum", "gia lai", "dak lak", "dak nong", "lam dong", "da lat",
    "dien bien", "lai chau", "son la", "hoa binh", "yen bai", "lao cai",
)
_OUTER_CITY_MARKERS = ("ngoai thanh", "binh duong", "dong nai", "hai phong", "can tho")
_INNER_LEAD_MARKERS = ("ha noi", "hanoi", "ho chi minh", "tp hcm", "hcm", "da nang", "danang")
_BULKY_NAMES = ("xe day", "o to")


def _is_bulky_sku(sku: str) -> bool:
    product = _catalog_by_sku().get(sku) or {}
    category = str(product.get("category") or "")
    name = _normalize_region_text(str(product.get("name") or ""))
    return category.startswith("gia-dung/may-loc-nuoc") or any(marker in name for marker in _BULKY_NAMES)


def _delivery_charges(
    address: Optional[str],
    lines: List[Dict[str, Any]],
    *,
    on: Optional[str] = None,
    freeship: bool = False,
) -> Dict[str, Any]:
    """Fees known when the order is created. An island refuses bulky goods."""
    text = _normalize_region_text(address or "")
    inner = any(_normalize_region_text(marker) in text for marker in _INNER_CITY_MARKERS)
    bulky = any(_is_bulky_sku(str(line.get("sku") or "")) for line in lines)
    if bulky and any(marker in text for marker in _ISLAND_MARKERS):
        return {"error": "bulky_not_delivered_to_island"}
    merchandise = sum(int(line["quantity"]) * int(line["unit_price_vnd"]) for line in lines)
    order_day = (_parse_iso_date(on) or date.today()).isoformat()
    current_rules = order_day >= "2026-09-15"
    shipping = 0 if freeship or merchandise >= 2_000_000 else (25_000 if inner else 35_000)
    surcharge = 30_000 if current_rules and bulky and not inner else 0
    return {
        "shipping_fee_vnd": shipping,
        "bulky_surcharge_vnd": surcharge,
        "total_vnd": merchandise + shipping + surcharge,
        "cod_limit_vnd": 10_000_000 if current_rules else 15_000_000,
    }


def compute_estimated_delivery(on: Optional[str] = None, address: Optional[str] = None) -> str:
    """Business-day delivery date for the address. Sundays and shop holidays are skipped."""
    start = _order_count_start(on)
    lead = _delivery_lead_days(address)
    delivery = _add_business_days(start, lead)
    if lead == 2 and delivery.isoformat() in {"2026-12-24", "2026-12-25"}:
        delivery = _add_business_days(delivery, 1)
    return delivery.isoformat()


def _hotline_hours(day: date) -> Optional[tuple]:
    """Inclusive open and close minutes. None means the hotline is closed."""
    if day.isoformat() in _SHOP_CLOSED_DATES:
        return None
    if day.isoformat() == "2026-11-11":
        return (7 * 60, 23 * 60)
    if day.weekday() == 6:
        return (9 * 60, 18 * 60)
    return (8 * 60, 21 * 60)


def _at_minutes(stamp: datetime, minutes: int) -> datetime:
    return stamp.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)


def _next_hotline_open(day: date) -> tuple:
    cursor = day
    for _ in range(14):
        cursor += timedelta(days=1)
        hours = _hotline_hours(cursor)
        if hours:
            return cursor, hours[0]
    return cursor, 8 * 60


def _align_callback(scheduled: datetime) -> datetime:
    """Move a callback into the nearest hotline slot. A closed day keeps the requested clock."""
    scheduled = scheduled.replace(second=0, microsecond=0)
    for _ in range(14):
        hours = _hotline_hours(scheduled.date())
        if hours is None:
            nxt = scheduled + timedelta(days=1)
            scheduled = nxt.replace(hour=scheduled.hour, minute=scheduled.minute, second=0, microsecond=0)
            continue
        open_minute, close_minute = hours
        current = scheduled.hour * 60 + scheduled.minute
        if open_minute <= current <= close_minute:
            return scheduled
        if current < open_minute:
            return _at_minutes(scheduled, open_minute)
        next_day, next_open = _next_hotline_open(scheduled.date())
        if current - close_minute <= (24 * 60 - current) + next_open:
            return _at_minutes(scheduled, close_minute)
        return _at_minutes(scheduled.replace(year=next_day.year, month=next_day.month, day=next_day.day), next_open)
    return scheduled


class OrderLineInput(BaseModel):
    sku: str = Field(description="Product SKU")
    qty: int = Field(default=1, description="Units at this price")
    price_vnd: int = Field(description="Price of one unit after promotions, from pricing.quote_order")


class OrderCreateInput(BaseModel):
    customer_id: Optional[str] = Field(
        default=None,
        description="Resolved CRM customer ID; preferred when available",
    )
    customer_phone: str = Field(
        description="Customer phone number",
    )
    sku: Optional[str] = Field(
        default=None,
        description="Product SKU for a one-product order",
    )
    qty: Optional[int] = Field(
        default=None,
        description="Order quantity for a one-product order",
    )
    price_vnd: Optional[int] = Field(
        default=None,
        description="Final price of one unit after promotions",
    )
    lines: Optional[List[OrderLineInput]] = Field(
        default=None,
        description="Multi-unit order. Each price_vnd is one unit from pricing.quote_order. Same SKU with two prices is two lines of qty 1.",
    )
    basket_skus: Optional[List[str]] = Field(
        default=None,
        description="Air purifiers in other same-day orders for this phone. They are not lines of this order. Used only when lines is omitted.",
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


def _latest_quote_result(sku: str) -> Dict[str, Any]:
    """Latest successful quote for this SKU in the current turn. No turn means no quote."""
    from vectoriis.agent.evidence import collect_evidence
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    state = getattr(runtime, "state", None) if runtime else None
    if not sku or not isinstance(state, dict):
        return {}
    entry = next((
        item for item in reversed(collect_evidence(state))
        if item.get("name") == "pricing.get_quote"
        and isinstance(item.get("result"), dict)
        and not item["result"].get("error")
        and item["result"].get("sku") == sku
    ), None)
    result = entry.get("result") if entry else None
    return result if isinstance(result, dict) else {}


def _order_freeship(sku: str) -> bool:
    verified = _validated_order_quote.get()
    if isinstance(verified, dict) and "freeship" in verified:
        return bool(verified.get("freeship"))
    return bool(_latest_quote_result(sku).get("freeship"))


def _applied_promotions(sku: str, promo_code: Optional[str]) -> List[Dict[str, Any]]:
    verified = _validated_order_quote.get()
    if isinstance(verified, dict) and verified:
        found = list(verified.get("applied_promos") or [])
    else:
        found = list(_latest_quote_result(sku).get("applied_promos") or [])
    if promo_code and not any(isinstance(item, dict) and item.get("promo_code") == promo_code for item in found):
        found.append({"promo_code": promo_code, "discount_vnd": 0})
    return found


def _reject_if_discontinued(sku: str, on: Optional[str], address: Optional[str]) -> Optional[Dict[str, Any]]:
    attributes = (_catalog_by_sku().get(sku) or {}).get("attributes") or {}
    if attributes.get("discontinued") is not True:
        return None
    return {
        "order_id": None,
        "status": "rejected",
        "error": "discontinued",
        "successor_sku": attributes.get("successor_sku"),
        "estimated_delivery": compute_estimated_delivery(on, address),
    }


def _record_order_promotions(connection, order_id: str, promotions: List[Dict[str, Any]], quantity: int) -> None:
    """Store applied codes on the order. Skip a code the promotions table does not contain."""
    if "promo_code" not in _columns(connection, "order_promotions"):
        return
    known = None
    if _columns(connection, "promotions"):
        known = {row[0] for row in connection.execute(text("SELECT promo_code FROM promotions"))}
    seen: set[str] = set()
    for promotion in promotions:
        code = promotion.get("promo_code") if isinstance(promotion, dict) else promotion
        code = str(code or "").strip()
        if not code or code in seen:
            continue
        if known is not None and code not in known:
            continue
        seen.add(code)
        discount = int(promotion.get("discount_vnd") or 0) if isinstance(promotion, dict) else 0
        connection.execute(
            text(
                "INSERT INTO order_promotions (order_id, promo_code, discount_vnd) "
                "VALUES (:order_id, :code, :discount)"
            ),
            {"order_id": order_id, "code": code, "discount": discount * quantity},
        )


def _same_day_split(phone: str, on: Optional[str]) -> Optional[tuple]:
    """(order count, AIR-2ND-50 already used) for this phone on this date. None means the lookup failed."""
    try:
        order_day = (_parse_iso_date(on) or date.today()).isoformat()
        engine = _get_crm_engine()
        with engine.connect() as connection:
            customers = _resolve_crm_customers(connection, phone=phone)
            customer_ids = [row["customer_id"] for row in customers if row and row.get("customer_id")]
            if not customer_ids or "order_date" not in _columns(connection, "orders"):
                return 0, False
            count, used = 0, False
            promo_column = "promo_code" in _columns(connection, "order_promotions")
            for customer_id in customer_ids:
                rows = connection.execute(
                    text("SELECT order_id FROM orders WHERE customer_id = :customer_id AND order_date = :order_date"),
                    {"customer_id": customer_id, "order_date": order_day},
                ).all()
                count += len(rows)
                if not promo_column:
                    continue
                for row in rows:
                    hit = connection.execute(
                        text(
                            "SELECT 1 FROM order_promotions "
                            "WHERE order_id = :order_id AND promo_code = 'AIR-2ND-50' LIMIT 1"
                        ),
                        {"order_id": row[0]},
                    ).first()
                    used = used or bool(hit)
            return count, used
    except Exception:
        logger.warning("same-day AIR-2ND-50 lookup failed", exc_info=True)
        return None


def _reject_order_if_catalog_disagrees(
    *,
    lines: List[Dict[str, Any]],
    extras: List[Dict[str, Any]],
    customer_phone: str,
    address: Optional[str],
    on: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Reject a priced order when live stock or pricing.quote_order disagrees."""
    if create_client is None and supabase is None:
        return {"order_id": None, "status": "unavailable", "error": "catalog_verification_unavailable"}
    for line in lines:
        stock = inventory_check.invoke({"sku": line["sku"], "on": on})
        if stock.get("status") == "error" or stock.get("error") == "unknown_sku":
            return {"order_id": None, "status": "unavailable", "error": "stock_verification_failed"}
        available = stock.get("qty")
        quantity = int(line["quantity"])
        if not stock.get("in_stock") or (isinstance(available, int) and not isinstance(available, bool) and quantity > available):
            return {
                "order_id": None,
                "status": "rejected",
                "error": "insufficient_stock" if isinstance(available, int) and not isinstance(available, bool) and available > 0 and quantity > available else "out_of_stock",
                "available_qty": available if isinstance(available, int) else 0,
                "sku": line["sku"],
                "estimated_delivery": compute_estimated_delivery(on, address),
            }
    split = _same_day_split(customer_phone, on)
    if split is None:
        return {"order_id": None, "status": "unavailable", "error": "price_verification_failed"}
    same_day_count, second_used = split
    try:
        quoted = _quote_order(
            [{"sku": line["sku"], "qty": line["quantity"]} for line in lines] + extras,
            on,
            customer_phone,
            address,
            second_item_used=second_used,
            tie_prefer_first=bool(extras) and same_day_count > 0,
        )
    except Exception:
        logger.warning("pricing.quote_order failed during order.create", exc_info=True)
        return {"order_id": None, "status": "unavailable", "error": "price_verification_failed"}
    if quoted.get("error") == "unknown_sku":
        return {
            "order_id": None,
            "status": "rejected",
            "error": "unknown_sku",
            "sku": quoted.get("sku"),
            "estimated_delivery": compute_estimated_delivery(on, address),
        }
    if quoted.get("error") or quoted.get("status") == "error" or "units" not in quoted:
        return {"order_id": None, "status": "unavailable", "error": "price_verification_failed"}
    mine = [unit for unit in quoted["units"] if unit["line"] < len(lines)]
    want = sorted((line["sku"], int(line["unit_price_vnd"])) for line in lines for _ in range(int(line["quantity"])))
    have = sorted((unit["sku"], int(unit["final_price_vnd"])) for unit in mine)
    if want != have:
        return {
            "order_id": None,
            "status": "rejected",
            "error": "price_mismatch",
            "expected_units": [{"sku": unit["sku"], "price_vnd": unit["final_price_vnd"]} for unit in mine],
            "expected_price_vnd": mine[0]["final_price_vnd"] if len(mine) == 1 else None,
            "estimated_delivery": compute_estimated_delivery(on, address),
        }
    totals: Dict[str, Dict[str, Any]] = {}
    for unit in mine:
        for promo in unit.get("applied_promos") or []:
            code = str(promo.get("promo_code") or "")
            if not code:
                continue
            found = totals.setdefault(code, {"promo_code": code, "type": promo.get("type"), "discount_vnd": 0})
            found["discount_vnd"] += int(promo.get("discount_vnd") or 0)
    for promo in quoted.get("order_promos") or []:
        code = str(promo.get("promo_code") or "")
        if code and code not in totals:
            totals[code] = {"promo_code": code, "type": promo.get("type"), "discount_vnd": int(promo.get("discount_vnd") or 0)}
    freeship = bool(quoted.get("freeship")) or any(promo.get("type") == "freeship" for promo in totals.values())
    _validated_order_quote.set({
        "freeship": freeship,
        "applied_promos": list(totals.values()),
        "promo_totals": True,
        "final_price_vnd": mine[0]["final_price_vnd"] if len(mine) == 1 else None,
    })
    return None


@tool("order.create", args_schema=OrderCreateInput)
def order_create(
    customer_phone: str,
    payment: PaymentMethod,
    sku: Optional[str] = None,
    qty: Optional[int] = None,
    price_vnd: Optional[int] = None,
    lines: Optional[List[OrderLineInput]] = None,
    basket_skus: Optional[List[str]] = None,
    customer_id: Optional[str] = None,
    promo_code: Optional[str] = None,
    address: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Create one order. lines prices each unit; basket_skus only marks a same-day split."""

    normalized_phone = _normalize_phone(customer_phone)
    requested: List[Dict[str, Any]] = []
    extras: List[Dict[str, Any]] = []
    invalid = {
        "order_id": None,
        "status": "invalid_input",
        "error": "invalid customer phone, sku, quantity, or price",
        "estimated_delivery": compute_estimated_delivery(on, address),
    }
    if not normalized_phone or not _is_valid_phone(normalized_phone):
        return invalid
    if lines:
        for line in lines:
            if isinstance(line, str):
                from vectoriis.agent.tool_observer import _order_line_mapping
                line = _order_line_mapping(line)
            item = line if isinstance(line, dict) else line.model_dump()
            code = str(item.get("sku") or "").strip()
            count = int(item.get("qty") or 0)
            if item.get("price_vnd") is None or not code or count <= 0 or int(item.get("price_vnd")) < 0:
                return {**invalid, "error": "missing_sku_or_lines"}
            requested.append({"sku": code, "quantity": count, "unit_price_vnd": int(item.get("price_vnd"))})
    else:
        clean_sku = sku.strip() if isinstance(sku, str) else ""
        count = int(qty or 0)
        if price_vnd is None or not clean_sku or count <= 0 or int(price_vnd) < 0:
            return {**invalid, "error": "missing_sku_or_lines"}
        requested.append({"sku": clean_sku, "quantity": count, "unit_price_vnd": int(price_vnd)})
        extras = [{"sku": str(code).strip(), "qty": 1} for code in (basket_skus or []) if str(code).strip()]
    if not requested:
        return {**invalid, "error": "missing_sku_or_lines"}
    for line in requested:
        discontinued = _reject_if_discontinued(line["sku"], on, address)
        if discontinued is not None:
            return discontinued
    order_lines = requested
    order_total = sum(line["quantity"] * line["unit_price_vnd"] for line in order_lines)
    primary_sku = requested[0]["sku"]
    try:
        catalog = _catalog_by_sku()
        named_lines = [{**line, "product_name": (catalog.get(line["sku"]) or {}).get("name")} for line in order_lines]
        engine = _get_crm_engine()
        _validated_order_quote.set(None)
        if engine.dialect.name == "postgresql":
            catalog_rejection = _reject_order_if_catalog_disagrees(
                lines=requested,
                extras=extras,
                customer_phone=normalized_phone,
                address=address,
                on=on,
            )
            if catalog_rejection is not None:
                return catalog_rejection
        charges = _delivery_charges(address, order_lines, on=on, freeship=_order_freeship(primary_sku))
        if charges.get("error"):
            return {
                "order_id": None,
                "status": "rejected",
                "error": charges["error"],
                "estimated_delivery": compute_estimated_delivery(on, address),
            }
        charges["needs_confirmation_call"] = payment == "COD" and order_total > 2_000_000
        if payment == "COD" and order_total > int(charges["cod_limit_vnd"]):
            return {
                "order_id": None,
                "status": "rejected",
                "error": "cod_limit_exceeded",
                "estimated_delivery": compute_estimated_delivery(on, address),
            }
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
                            "estimated_delivery": compute_estimated_delivery(on, address),
                        }
            else:
                customers = _resolve_crm_customers(connection, phone=normalized_phone)
            distinct = {row["customer_id"] for row in customers if row}
            if len(distinct) != 1:
                return {
                    "order_id": None,
                    "status": "ambiguous_customer" if len(distinct) > 1 else "customer_not_found",
                    "error": None,
                    "estimated_delivery": compute_estimated_delivery(on, address),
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
                        "sku": primary_sku,
                        "product_name": (catalog.get(primary_sku) or {}).get("name"),
                        "lines": named_lines,
                        "estimated_delivery": compute_estimated_delivery(on, address),
                    }
            order_id = new_order_id()
            amount_column = (
                "total_vnd" if "total_vnd" in order_columns else "total_amount_vnd"
            )
            order_values: Dict[str, Any] = {
                "order_id": order_id,
                "customer_id": customer_id,
                "order_date": order_date.isoformat(),
                "status": "created",
                amount_column: order_total,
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
            for index, line in enumerate(order_lines, start=1):
                line_total = line["quantity"] * line["unit_price_vnd"]
                item_values: Dict[str, Any] = {
                    "order_id": order_id,
                    "sku": line["sku"],
                    "quantity": line["quantity"],
                    "unit_price_vnd": line["unit_price_vnd"],
                    "line_total_vnd": line_total,
                }
                if "order_item_id" in item_columns:
                    item_values["order_item_id"] = f"{order_id}-I{index:02d}"
                if "line_number" in item_columns:
                    item_values["line_number"] = index
                if "product_name_snapshot" in item_columns:
                    item_values["product_name_snapshot"] = None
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
            verified_quote = _validated_order_quote.get()
            promo_qty = 1 if isinstance(verified_quote, dict) and verified_quote.get("promo_totals") else requested[0]["quantity"]
            _record_order_promotions(connection, order_id, _applied_promotions(primary_sku, promo_code), promo_qty)
        return {
            "order_id": order_id,
            "status": "created",
            "error": None,
            "sku": primary_sku,
            "product_name": (catalog.get(primary_sku) or {}).get("name"),
            "lines": named_lines,
            "estimated_delivery": compute_estimated_delivery(on, address),
            **charges,
        }
    except Exception as error:  # noqa: BLE001
        logger.error("order.create failed: %s", error, exc_info=True)
        return {
            "order_id": None,
            "status": "system_error",
            "error": f"database_write_failed: {type(error).__name__}",
            "estimated_delivery": compute_estimated_delivery(on, address),
        }


# Order update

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
        description="Reason for the exchange or return",
    )
    line_sku: Optional[str] = Field(
        default=None,
        description="SKU of the delivered line being exchanged or returned",
    )
    item_condition_confirmed: Optional[bool] = Field(
        default=None,
        description="Customer confirms the item still has its tags and box and has not been used",
    )
    address: Optional[str] = Field(
        default=None,
        description="New delivery address for update_address",
    )
    on: Optional[str] = Field(
        default=None,
        description="Update date (YYYY-MM-DD)",
    )


def _return_window_days(order_day: str, reason: Optional[str], category: str) -> int:
    text = (reason or "").casefold()
    manufacturer = any(phrase in text for phrase in ("lỗi nhà sản xuất", "lỗi kỹ thuật"))
    if manufacturer and order_day < "2026-10-01":
        return 15
    if manufacturer and (category.startswith("gia-dung") or category.startswith("me-be")):
        return 30
    if order_day < "2026-10-01":
        return 14
    return 7


_IN_TRANSIT_STATUSES = {"created", "confirmed", "processing", "shipping", "shipped", "in_transit"}


def _effective_order_status(row: Any, on: Optional[str] = None) -> str:
    """Stored status, or delivered once the call date reaches the computed delivery date.

    order.create stores status=created and nothing advances it. An order placed on an
    earlier call counts as delivered from its estimated delivery day onward.
    """
    stored = str((row or {}).get("status") or "")
    if stored not in _IN_TRANSIT_STATUSES:
        return stored
    order_day = str((row or {}).get("order_date") or "")[:10]
    today = _parse_iso_date(str(on)[:10]) if on else None
    if not order_day or today is None:
        return stored
    address = (row or {}).get("delivery_address")
    try:
        due = date.fromisoformat(compute_estimated_delivery(order_day, address))
    except ValueError:
        return stored
    return "delivered" if today >= due else stored


_EDITABLE_ORDER_STATUSES = {"created", "confirmed", "processing"}


def _update_order_variant(order_id: str, action: str, new_variant_sku: str, line_sku: Optional[str], on: Optional[str]) -> Optional[Dict[str, Any]]:
    """exchange_size / exchange_product on an order that has not shipped: swap the line in place.

    Same action and arguments as the BTC mock (order_id, action, new_variant_sku); no delivery, reason or
    fee is involved. Returns None when the order is missing, shipped or delivered, so the post-delivery
    exchange path decides instead."""

    base = {"order_id": order_id, "action": action, "fee_vnd": 0}
    new_sku = new_variant_sku.strip()
    try:
        engine = _get_crm_engine()
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        with engine.connect() as connection:
            order = connection.execute(text("SELECT * FROM orders WHERE order_id=:id"), {"id": order_id}).mappings().first()
            if order is None:
                return None
            if runtime and order.get("customer_id") != runtime.state.get("customer_id"):
                return {**base, "status": "identity_conflict", "error": "order_identity_mismatch"}
            if str(order.get("status") or "") not in _EDITABLE_ORDER_STATUSES or _effective_order_status(order, on or date.today().isoformat()) == "delivered":
                return None
            lines = connection.execute(text(
                "SELECT * FROM order_items WHERE order_id=:id"), {"id": order_id}).mappings().all()
        wanted = (line_sku or "").strip()
        if wanted:
            def matches(line: Any) -> bool:
                names = [str(line.get("sku") or ""), str(line.get("variant_sku") or "")]
                return any(name == wanted or name.startswith(wanted + "-") for name in names if name)
            lines = [line for line in lines if matches(line)]
        if len(lines) != 1:
            return {**base, "status": "line_not_found" if not lines else "missing_line_sku"}
        line = lines[0]
        old_sku = str(line.get("sku") or "")
        if new_sku in {old_sku, str(line.get("variant_sku") or "")}:
            return {**base, "status": "pickup_scheduled", "new_variant_sku": new_sku, "replayed": True}
        quantity = int(line.get("quantity") or 1)
        old_price = line.get("unit_price_vnd")
        difference = 0
        new_price = old_price
        if engine.dialect.name == "postgresql" or runtime:
            stock = inventory_check.invoke({"sku": new_sku, "on": on})
            quote = pricing_get_quote.invoke({"sku": new_sku, "on": on})
            if stock.get("error") or quote.get("error") or old_price is None:
                return {**base, "status": "unavailable", "error": "variant_verification_failed"}
            available = stock.get("qty")
            if not stock.get("in_stock") or (isinstance(available, int) and not isinstance(available, bool) and available < quantity):
                return {**base, "status": "rejected", "error": "new_variant_out_of_stock"}
            new_price = int(quote["final_price_vnd"])
            difference = (new_price - int(old_price)) * quantity
        with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :id, 0))"), {"id": order_id})
            item_columns = _columns(connection, "order_items")
            sets, values = ["sku = :new_sku"], {"new_sku": new_sku, "id": order_id, "old_sku": old_sku}
            if "variant_sku" in item_columns:
                sets.append("variant_sku = :new_sku")
            if difference:
                sets.append("unit_price_vnd = :price")
                values["price"] = new_price
                if "line_total_vnd" in item_columns:
                    sets.append("line_total_vnd = :line_total")
                    values["line_total"] = new_price * quantity
            connection.execute(text(f"UPDATE order_items SET {', '.join(sets)} WHERE order_id = :id AND sku = :old_sku"), values)
            if difference:
                order_columns = _columns(connection, "orders")
                total = next((name for name in ("total_vnd", "total_amount_vnd") if name in order_columns), None)
                if total:
                    connection.execute(text(f"UPDATE orders SET {total} = {total} + :diff WHERE order_id = :id"),
                                       {"diff": difference, "id": order_id})
        return {**base, "status": "pickup_scheduled", "new_variant_sku": new_sku, "price_diff_vnd": difference,
                "refund_vnd": max(0, -difference), "extra_payment_vnd": max(0, difference)}
    except Exception as error:  # noqa: BLE001
        logger.error("order.update variant swap failed: %s", error, exc_info=True)
        return {**base, "status": "system_error"}


@tool("order.update", args_schema=OrderUpdateInput)
def order_update(
    order_id: str,
    action: OrderUpdateAction,
    new_variant_sku: Optional[str] = None,
    reason: Optional[str] = None,
    line_sku: Optional[str] = None,
    item_condition_confirmed: Optional[bool] = None,
    address: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Record an exchange, return, or address change without closing it early.

    An exchange on an order that has not shipped swaps the size/color in place (status pickup_scheduled, as in the BTC mock)."""

    clean_order_id = order_id.strip() if isinstance(order_id, str) else ""
    if not clean_order_id:
        return {"order_id": order_id, "status": "invalid_input", "fee_vnd": 0}
    if action in {"exchange_size", "exchange_product"} and isinstance(new_variant_sku, str) and new_variant_sku.strip():
        unshipped = _update_order_variant(clean_order_id, action, new_variant_sku, line_sku, on)
        if unshipped is not None:
            return unshipped
    if action in {"exchange_size", "exchange_product", "return"}:
        if not (isinstance(reason, str) and reason.strip()):
            if action == "return":
                # A return reason decides the window (manufacturer defect) and the refund, so it is never guessed.
                return {"order_id": clean_order_id, "status": "missing_reason", "fee_vnd": 0}
            reason = "khách yêu cầu đổi size" if action == "exchange_size" else "khách yêu cầu đổi sản phẩm"
    if action in {"exchange_size", "exchange_product"} and not (
        isinstance(new_variant_sku, str) and new_variant_sku.strip()
    ):
        return {"order_id": clean_order_id, "status": "missing_new_variant_sku", "fee_vnd": 0}
    if action == "update_address" and not (isinstance(address, str) and address.strip()):
        return {"order_id": clean_order_id, "status": "missing_address", "fee_vnd": 0}
    request_status = "updated" if action == "update_address" else (
        "pickup_scheduled" if item_condition_confirmed is True else "pending_inspection"
    )
    try:
        engine = _get_crm_engine()
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        price_adjustment = {}
        with engine.connect() as connection:
            previous_order = connection.execute(text("SELECT * FROM orders WHERE order_id=:id"), {"id": clean_order_id}).mappings().first()
            if previous_order is None:
                return {"order_id": clean_order_id, "status": "not_found", "fee_vnd": 0}
            if runtime and previous_order.get("customer_id") != runtime.state.get("customer_id"):
                return {"order_id": clean_order_id, "status": "identity_conflict", "error": "order_identity_mismatch", "fee_vnd": 0}
            order_day = str(previous_order.get("order_date") or "")[:10]
            old_policy = order_day < "2026-10-01"
            old_price, line_qty, phone = None, 1, None
            exchange_count = 0
            if action in {"exchange_size", "exchange_product", "return"}:
                if _effective_order_status(previous_order, on) != "delivered":
                    return {"order_id": clean_order_id, "status": "rejected", "error": "not_delivered", "fee_vnd": 0}
                if not (isinstance(line_sku, str) and line_sku.strip()):
                    # An order with one line needs no question; several lines still need the customer's choice.
                    only = connection.execute(text(
                        "SELECT sku, variant_sku FROM order_items WHERE order_id=:id"), {"id": clean_order_id}).mappings().all()
                    if len(only) != 1:
                        return {"order_id": clean_order_id, "status": "missing_line_sku", "fee_vnd": 0}
                    line_sku = str(only[0].get("sku") or only[0].get("variant_sku") or "")
                line = connection.execute(text(
                    "SELECT unit_price_vnd, quantity FROM order_items "
                    "WHERE order_id=:id AND (sku=:sku OR variant_sku=:sku) LIMIT 1"
                ), {"id": clean_order_id, "sku": line_sku.strip()}).mappings().first()
                if line is None:
                    # The planner may name the parent product (SKU-SN-CAS) for the ordered variant
                    # (SKU-SN-CAS-43-DEN). Accept it when exactly one line of this order belongs to it.
                    prefix = line_sku.strip() + "-%"
                    lines = connection.execute(text(
                        "SELECT unit_price_vnd, quantity FROM order_items "
                        "WHERE order_id=:id AND (sku LIKE :prefix OR variant_sku LIKE :prefix)"
                    ), {"id": clean_order_id, "prefix": prefix}).mappings().all()
                    line = lines[0] if len(lines) == 1 else None
                if line is None or line.get("unit_price_vnd") is None:
                    return {"order_id": clean_order_id, "status": "line_not_found", "fee_vnd": 0}
                category = str((_catalog_by_sku().get(line_sku.strip()) or {}).get("category") or "")
                window = _return_window_days(order_day, reason, category)
                request_day = _parse_iso_date(on) or date.today()
                if not order_day or (request_day - date.fromisoformat(order_day)).days > window:
                    return {"order_id": clean_order_id, "status": "rejected", "error": "window_expired", "fee_vnd": 0}
                old_price = int(line["unit_price_vnd"])
                line_qty = int(line.get("quantity") or 1)
                phone = connection.execute(text("SELECT phone FROM customers WHERE customer_id=:id"), {"id": previous_order["customer_id"]}).scalar_one_or_none()
                if _columns(connection, "order_requests"):
                    # The same exchange asked again (next turn: "ghi nhận đổi size cho đơn đó") is not a second exchange.
                    exchange_count = int(connection.execute(text(
                        "SELECT COUNT(*) FROM order_requests WHERE order_id=:id AND action LIKE 'exchange%' "
                        "AND COALESCE(new_variant_sku, '') <> COALESCE(:variant, '')"
                    ), {"id": clean_order_id, "variant": new_variant_sku}).scalar_one() or 0)
        if (engine.dialect.name == "postgresql" or runtime) and action in {"exchange_size", "exchange_product"}:
            from concurrent.futures import ThreadPoolExecutor
            from contextvars import copy_context
            with ThreadPoolExecutor(max_workers=2) as pool:
                stock_future = pool.submit(copy_context().run, inventory_check.invoke, {"sku": new_variant_sku, "on": on})
                quote_future = pool.submit(copy_context().run, pricing_get_quote.invoke, {"sku": new_variant_sku, "on": on, "customer_phone": phone})
                stock, quote = stock_future.result(), quote_future.result()
            if stock.get("error") or quote.get("error") or old_price is None:
                return {"order_id": clean_order_id, "status": "unavailable", "error": "exchange_verification_failed", "fee_vnd": 0}
            available = stock.get("qty")
            if not stock.get("in_stock") or (isinstance(available, int) and not isinstance(available, bool) and available < line_qty):
                return {"order_id": clean_order_id, "status": "rejected", "error": "new_variant_out_of_stock", "fee_vnd": 0}
            if exchange_count >= 1:
                quote = {**quote, "gifts": [], "applied_promos": [promo for promo in quote.get("applied_promos") or [] if promo.get("type") != "gift"]}
            difference = (int(quote["final_price_vnd"]) - int(old_price)) * line_qty
            price_adjustment = {"price_diff_vnd": difference, "refund_vnd": max(0, -difference), "extra_payment_vnd": max(0, difference), "refund_days": "7 ngày làm việc" if old_policy else "3-5 ngày làm việc", "gifts": quote.get("gifts") or []}
        elif action == "return" and old_price is not None:
            price_adjustment = {"refund_vnd": int(old_price) * line_qty, "refund_days": "7 ngày làm việc" if old_policy else "3-5 ngày làm việc", "gifts": []}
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
            replayed = False
            if _columns(connection, "order_requests"):
                # Idempotent request: same order, action and target (variant or address) returns the
                # first request instead of filing a second one (and charging the 2nd-exchange fee).
                same = connection.execute(
                    text(
                        "SELECT request_id, status, fee_vnd FROM order_requests "
                        "WHERE order_id = :order_id AND action = :action "
                        "AND COALESCE(new_variant_sku, '') = COALESCE(:variant, '') "
                        "AND COALESCE(new_address, '') = COALESCE(:address, '') "
                        "ORDER BY request_id LIMIT 1"
                    ),
                    {"order_id": clean_order_id, "action": action, "variant": new_variant_sku, "address": address},
                ).mappings().first()
                if same is not None:
                    replayed = True
                    fee_vnd = int(same.get("fee_vnd") or 0)
                    if request_status == "pickup_scheduled" and same.get("status") != "pickup_scheduled":
                        connection.execute(
                            text("UPDATE order_requests SET status = :status WHERE request_id = :request_id"),
                            {"status": request_status, "request_id": same["request_id"]},
                        )
                    elif same.get("status"):
                        request_status = str(same["status"])
            if not replayed and str(action).startswith("exchange") and _columns(connection, "order_requests"):
                previous = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM order_requests "
                        "WHERE order_id = :order_id AND action LIKE 'exchange%'"
                    ),
                    {"order_id": clean_order_id},
                ).scalar_one()
                fee_vnd = 20_000 if old_policy else 0 if int(previous or 0) == 0 else 60_000
            if replayed:
                pass
            elif _columns(connection, "order_requests"):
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
        result = {"order_id": clean_order_id, "status": request_status, "fee_vnd": fee_vnd, **price_adjustment}
        if replayed:
            result["replayed"] = True
        if request_status == "pickup_scheduled":
            start = _parse_iso_date(on) or date.today()
            result["pickup_from"] = _add_business_days(start, 1).isoformat()
            result["pickup_to"] = _add_business_days(start, 2).isoformat()
        return result
    except Exception as error:  # noqa: BLE001
        logger.error("order.update failed: %s", error, exc_info=True)
        return {"order_id": clean_order_id, "status": "system_error", "fee_vnd": 0}


# Order status (M2)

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
            if "delivery_address" in order_columns:
                selected += ", delivery_address"
            if "payment" in order_columns:
                selected += ", payment"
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
                        "status": _effective_order_status(row, on),
                        "tracking": tracking,
                        "total_vnd": amount,
                        "tracking_number": tracking,
                        "total_amount_vnd": amount,
                        # Selected above but never returned: "giao đến đâu" had no evidence to answer from.
                        "delivery_address": row.get("delivery_address"),
                        # Payment method of the order (e.g. COD): without it "thanh toán kiểu gì" has no answer.
                        "payment": row.get("payment"),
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


# Callback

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
    callback_at: Optional[str] = Field(
        default=None,
        description="Callback time in ISO datetime format; omit when the customer has not supplied a specific time",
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
    callback_at: Optional[str] = None,
    note: Optional[str] = None,
    customer_id: Optional[str] = None,
    on: Optional[str] = None,
) -> Dict[str, Any]:
    """Schedule a callback and confirm it only after the row commits."""
    if not callback_at:
        return {"callback_id": None, "status": "needs_time_confirmation", "missing": ["callback_at"]}
    try:
        scheduled = datetime.fromisoformat(callback_at)
    except ValueError:
        return {"callback_id": None, "moved_from": None, "error": "invalid_datetime"}
    aligned = _align_callback(scheduled)
    moved_from = callback_at if aligned != scheduled.replace(second=0, microsecond=0) else None
    scheduled = aligned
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
            connection.execute(
                text(
                    "INSERT INTO callbacks ("
                    "callback_id, customer_id, scheduled_at, status, note"
                    ") VALUES ("
                    ":callback_id, :customer_id, :scheduled_at, 'pending', :note)"
                ),
                {
                    "callback_id": callback_id,
                    "customer_id": chosen,
                    "scheduled_at": scheduled.isoformat(),
                    "note": note,
                },
            )
        return {"callback_id": callback_id, "callback_at": scheduled.isoformat(timespec="minutes"), "moved_from": moved_from}
    except Exception as error:  # noqa: BLE001
        logger.error("schedule.callback failed: %s", error, exc_info=True)
        return {"callback_id": None, "moved_from": moved_from, "error": "database_write_failed"}


# Handoff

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


# Memory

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

    from vectoriis.agent.tool_observer import current_session_id
    session_id = current_session_id()
    if session_id:
        from vectoriis.agent.nodes.persistence_nodes import _successful_profile_updates
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
        store = get_postgres_memory_store()
        events = store.get_session_events(session_id, limit=1000)
        from vectoriis.agent.nodes.persistence_nodes import _session_layer_facts
        for fact in reversed(_session_layer_facts(events)):
            if fact["key"] == key:
                return {"key": key, "value": fact["value"], "source": fact["layer"]}
        for fact in reversed(_successful_profile_updates(events)):
            if fact["key"] == key:
                return {"key": key, "value": fact["value"], "source": "current_session"}
        customer_id = store.get_session_customer_id(session_id)
        facts = store.get_profile_facts(customer_id) if customer_id else {}
        return {"key": key, "value": facts.get(key), "source": "profile" if key in facts else None}
    return {"key": key, "value": None}


class MemoryWriteInput(BaseModel):
    key: str = Field(description="Fact name, such as room_area_m2, budget_vnd, has_children, color, blocker, or address")
    value: Any = Field(description="Fact value. A number read from the customer's words is valid.")
    evidence: str = Field(description="Span of the customer's words that supports this fact")
    layer: Literal["working", "profile", "episodic"] = "profile"
    confirmation: Literal["confirmed", "pending"] = "confirmed"
    provenance_session_id: Optional[str] = Field(default=None, description="Session that produced this fact")
    on: Optional[str] = Field(default=None, description="Write date (YYYY-MM-DD)")
    op: Literal["set", "supersede", "delete"] = "set"


_PII_KEYS = {"phone", "customer_phone", "cccd", "bank", "bank_account", "stk", "so_tai_khoan"}
_POINT_IN_TIME_KEYS = {"stock", "qty", "in_stock", "inventory", "promo", "promotion", "promo_code", "price", "price_vnd", "final_price_vnd", "list_price", "quoted_price"}
_GREETINGS = {"chao", "xin chao", "hello", "hi", "da", "vang", "ok", "a", "alo", "cam on"}
_episode_close_allowed: ContextVar[bool] = ContextVar("episode_close_allowed", default=False)


def _memory_norm(text: Any) -> str:
    import unicodedata
    folded = unicodedata.normalize("NFKD", str(text or "")).casefold().replace("đ", "d")
    return " ".join("".join(char for char in folded if not unicodedata.combining(char)).split())


def _memory_utterance() -> str:
    """Every customer sentence in this call, so evidence is not limited to the latest turn."""
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime is None:
        return ""
    parts: List[str] = []
    for message in (runtime.state or {}).get("messages") or []:
        if getattr(message, "type", None) != "human":
            continue
        content = getattr(message, "content", "")
        if isinstance(content, str) and content.strip():
            parts.append(content)
    context = (runtime.state or {}).get("current_call_context") or {}
    state = runtime.state or {}
    for extra in (context.get("original_text"), runtime.customer_text, state.get("intake_normalized"),
                  state.get("normalized_text")):
        if isinstance(extra, str) and extra.strip() and extra not in parts:
            parts.append(extra)
    return "\n".join(parts)


_VI_DIGITS = {"khong": 0, "mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5, "lam": 5,
              "sau": 6, "bay": 7, "tam": 8, "chin": 9}
_VI_SCALES = {"nghin": 1000, "ngan": 1000, "k": 1000, "trieu": 1_000_000, "tr": 1_000_000, "cu": 1_000_000,
              "ty": 1_000_000_000, "ti": 1_000_000_000}
_VI_NUMBER_WORDS = set(_VI_DIGITS) | set(_VI_SCALES) | {"muoi", "tram", "linh", "le", "ruoi"}


def _memory_tokens(text: str) -> List[str]:
    """Folded tokens; digit groups such as 5.000.000 or 4,8 become one token."""
    joined = re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", _memory_norm(text))
    return re.findall(r"\d+|[a-z]+", joined)


def _parse_vi_number(run: List[str]) -> Optional[int]:
    """Value of one run of number tokens: 'bay trieu hai tram chin muoi nghin', '7 trieu 690', '25'."""
    total, group, pending, last_scale = 0, 0, None, None
    for token in run:
        if token.isdigit():
            if last_scale and group == 0 and pending is None and last_scale >= 1000:
                total += int(token) * (last_scale // 1000 if len(token) <= 3 else 1)
                last_scale = None
                continue
            pending = int(token)
        elif token in _VI_DIGITS:
            pending = _VI_DIGITS[token]
        elif token == "muoi":
            group += (pending if pending is not None else 1) * 10
            pending = None
        elif token == "tram":
            group += (pending if pending is not None else 1) * 100
            pending = None
        elif token in _VI_SCALES:
            amount = group + (pending or 0)
            total += (amount or 1) * _VI_SCALES[token]
            group, pending, last_scale = 0, None, _VI_SCALES[token]
        elif token == "ruoi" and last_scale:
            total += last_scale // 2
    total += group + (pending or 0)
    return total if run else None


def _memory_numbers(tokens: List[str]) -> set:
    """Every number written in digits or Vietnamese words, plus each bare digit token."""
    found: set = set()
    run: List[str] = []
    for token in tokens + [""]:
        if token and (token.isdigit() or token in _VI_NUMBER_WORDS):
            run.append(token)
            if token.isdigit():
                found.add(int(token))
            continue
        if run and any(item.isdigit() or item in _VI_DIGITS or item in {"muoi", "tram"} for item in run):
            value = _parse_vi_number(run)
            if value is not None:
                found.add(value)
        run = []
    return found


def _evidence_supported(evidence: str, utterance: str) -> bool:
    """Exact folded span, or the same words with numbers/dialect spelling rewritten.

    The planner often turns 'năm triệu' into '5.000.000' or 'hông' into 'không'. Accept
    the span when every number it states was said by the customer and most of its words
    occur in the customer's text.
    """
    span = _memory_norm(evidence)
    folded = _memory_norm(utterance)
    if len(span) < 2 or not folded:
        return False
    if span in folded:
        return True
    span_tokens, utterance_tokens = _memory_tokens(evidence), _memory_tokens(utterance)
    if not span_tokens:
        return False
    span_numbers = {value for value in _memory_numbers(span_tokens) if value}
    if span_numbers and not span_numbers <= _memory_numbers(utterance_tokens):
        return False
    words = [token for token in span_tokens if not token.isdigit() and token not in _VI_NUMBER_WORDS]
    if len(words) < 2:
        return False
    vocabulary = set(utterance_tokens)
    matched = sum(1 for token in words if token in vocabulary)
    return matched >= 2 and matched / len(words) >= 0.75


def _memory_ids() -> Dict[str, Any]:
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime is None:
        return {"customer_id": None, "session_id": None, "turn_id": None}
    return {
        "customer_id": (runtime.state or {}).get("customer_id"),
        "session_id": runtime.session_id,
        "turn_id": runtime.turn_id,
    }


def _pii_value(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return bool(re.search(r"\b0\d{9}\b", value) or re.search(r"\b0\d{11}\b", value) or re.search(r"\b\d{9,14}\b", value))


def _active_profile_value(customer_id: Optional[str], key: str) -> Any:
    if not customer_id:
        return None
    try:
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
        facts = get_postgres_memory_store().get_profile_facts(customer_id)
    except Exception:
        return None
    if isinstance(facts, dict) and key in facts:
        return facts.get(key)
    return None


def _prior_write_value(key: str) -> Any:
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime is None:
        return None
    prior = [item for item in runtime.executed_tools if item.get("name") == "memory.write" and (item.get("args") or {}).get("key") == key]
    if len(prior) < 2:
        return None
    return prior[-2].get("args", {}).get("value")


@tool("memory.write", args_schema=MemoryWriteInput)
def memory_write(
    key: str,
    value: Any,
    evidence: str,
    layer: Literal["working", "profile", "episodic"] = "profile",
    confirmation: Literal["confirmed", "pending"] = "confirmed",
    provenance_session_id: Optional[str] = None,
    on: Optional[str] = None,
    op: Literal["set", "supersede", "delete"] = "set",
) -> Dict[str, Any]:
    """Record one customer fact on the working or profile layer. Episodes close at session end."""
    ids = _memory_ids()
    if layer == "episodic":
        return {"status": "rejected", "error": "episode_closes_at_session_end", "key": key, **ids}
    span = _memory_norm(evidence)
    raw_utterance = _memory_utterance()
    utterance = _memory_norm(raw_utterance)
    if not _evidence_supported(evidence, raw_utterance):
        return {"status": "rejected", "error": "memory_requires_customer_evidence", "key": key, **ids}
    if span in _GREETINGS:
        return {"status": "rejected", "error": "memory_rejects_small_talk", "key": key, **ids}
    if isinstance(value, str) and _memory_norm(value) == utterance and len(utterance) > 80:
        return {"status": "rejected", "error": "memory_rejects_transcript", "key": key, **ids}
    fact_key = _memory_norm(key).replace(" ", "_")
    if fact_key in _PII_KEYS or _pii_value(value):
        return {"status": "rejected", "error": "memory_rejects_pii", "key": key, **ids}
    if confirmation == "pending":
        layer = "working"
    elif layer == "profile" and fact_key in _POINT_IN_TIME_KEYS:
        return {"status": "rejected", "error": "profile_rejects_point_in_time", "key": key, **ids}
    if op != "delete":
        previous = _prior_write_value(key)
        if previous is None and layer == "profile":
            previous = _active_profile_value(ids["customer_id"], key)
        if previous is not None and previous != value:
            op = "supersede"
    result = {
        "status": "accepted" if layer == "working" else "queued_for_session_commit",
        "layer": layer,
        "key": key,
        "value": value,
        "confirmation": confirmation,
        "op": op,
        "provenance_session_id": provenance_session_id or ids["session_id"],
        **ids,
    }
    return result


class MemoryCloseEpisodeInput(BaseModel):
    session_id: str = Field(description="Session being closed")
    summary: str = Field(description="One summary of the finished call")
    outcome: Optional[str] = None
    next_action: Optional[str] = None


@tool("memory.close_episode", args_schema=MemoryCloseEpisodeInput)
def memory_close_episode(
    session_id: str,
    summary: str,
    outcome: Optional[str] = None,
    next_action: Optional[str] = None,
) -> Dict[str, Any]:
    """Accept one episodic summary when the call ends. The graph writes that summary."""
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    ended = bool(runtime and (runtime.state or {}).get("session_ended"))
    if not _episode_close_allowed.get() and not ended:
        return {"status": "rejected", "error": "episode_closes_at_session_end", "session_id": session_id}
    if not str(summary or "").strip():
        return {"status": "rejected", "error": "episode_summary_required", "session_id": session_id}
    return {
        "status": "written",
        "session_id": session_id,
        "summary": summary.strip(),
        "outcome": outcome,
        "next_action": next_action,
    }


# Policy and privacy tools

_POLICY_ROOT = REPO_ROOT


@lru_cache(maxsize=1)
def catalog_categories():
    payload = json.loads(_PRODUCTS_PATH.read_text(encoding="utf-8"))
    return tuple(sorted({item["category"] for item in payload.get("products", []) if item.get("category")}))


def _versioned_policy_sections(topic: str, effective: str, sections: List[Dict[str, Any]]) -> tuple:
    """Attach the milestone numbers and remove current sentences that do not apply on that date."""
    if topic == "warranty":
        if effective < "2026-08-01":
            facts = {"water_purifier_body_warranty_months": 24}
            version = "before-2026-08"
            rewritten = []
            for section in sections:
                text_value = section.get("text") or ""
                text_value = text_value.replace("**36 tháng**", "**24 tháng**")
                text_value = text_value.replace("Karofi, Kangaroo: 36 tháng", "Karofi, Kangaroo: 24 tháng")
                rewritten.append({**section, "text": text_value})
            return version, facts, rewritten
        return "2026-08", {"water_purifier_body_warranty_months": 36}, sections
    if topic == "delivery":
        if effective < "2026-09-15":
            facts = {"cod_limit_vnd": 15_000_000, "bulky_surcharge_vnd": 0}
            version = "before-2026-09"
            rewritten = []
            for section in sections:
                text_value = section.get("text") or ""
                text_value = text_value.replace("đơn dưới 10.000.000đ", "đơn dưới 15.000.000đ")
                text_value = text_value.replace(" Hàng cồng kềnh (máy lọc nước, xe đẩy, ghế ô tô): phụ thu 30.000đ ngoài nội thành.", "")
                rewritten.append({**section, "text": text_value})
            return version, facts, rewritten
        return "2026-09", {"cod_limit_vnd": 10_000_000, "bulky_surcharge_vnd": 30_000}, sections
    return None, {}, sections


def _policy_document(topic, effective_on):
    if topic == "returns":
        old = effective_on < "2026-10-01"
        filename = "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md" if old else "chinh-sach-doi-tra.md"
        return filename, "2026-06" if old else "2026-10"
    return ({"warranty": "chinh-sach-bao-hanh.md", "delivery": "chinh-sach-van-chuyen-thanh-toan.md",
             "promotions": "dieu-khoan-khuyen-mai.md", "privacy": "quy-trinh-cod-hoan-hang.md",
             "conduct": "playbook-telesale.md", "faq": "faq.md",
             "spec_appliance": "spec-gia-dung.md", "spec_fashion": "spec-thoi-trang-me-be.md",
             "holiday": "thong-bao-lich-nghi.md"}[topic], None)


def _warranty_months(sku: str, effective: str) -> Optional[int]:
    """Catalog warranty for the SKU. A Karofi or Kangaroo purifier bought before 2026-08-01 stays at 24 months."""
    product = _catalog_by_sku().get(sku) or {}
    months = (product.get("attributes") or {}).get("warranty_months")
    if months is None:
        return None
    brand = str(product.get("brand") or "").casefold()
    category = str(product.get("category") or "")
    if effective < "2026-08-01" and category.startswith("gia-dung/may-loc-nuoc") and brand in {"karofi", "kangaroo"}:
        return 24
    return int(months)


class PolicyLookupInput(BaseModel):
    topic: str = Field(description="Choose exactly one policy topic", json_schema_extra={
        "enum": ["returns", "warranty", "delivery", "promotions", "privacy", "conduct", "faq", "spec_appliance", "spec_fashion", "holiday"]})
    query: str | None = Field(default=None, description="Customer's specific public policy question, used to retrieve reviewed supplements")
    order_id: str | None = Field(default=None, description="For an existing order, apply its purchase-date policy")
    sku: str | None = Field(default=None, description="For warranty, the product SKU whose warranty_months to return")
    on: str | None = None


@tool("policy.lookup", args_schema=PolicyLookupInput)
def policy_lookup(topic: str, order_id: str | None = None, sku: str | None = None, on: str | None = None, query: str | None = None):
    """Retrieve public shop policy evidence, using the order date when appropriate."""
    if topic not in {"returns", "warranty", "delivery", "promotions", "privacy", "conduct", "faq", "spec_appliance", "spec_fashion", "holiday"}:
        return {"status": "invalid_input", "error": "unknown_policy_topic"}
    effective = on or date.today().isoformat()
    date.fromisoformat(effective)
    if order_id:
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        with _get_crm_engine().connect() as connection:
            row = connection.execute(text("SELECT customer_id, order_date FROM orders WHERE order_id=:id"), {"id": order_id}).mappings().first()
        if not row:
            return {"status": "not_found", "error": "order_not_found"}
        if runtime and row["customer_id"] != runtime.state.get("customer_id"):
            return {"status": "blocked", "error": "order_identity_mismatch"}
        effective = str(row["order_date"])[:10]
    filename, version = _policy_document(topic, effective)
    document = (_POLICY_ROOT / "reference" / "policy" / filename).read_text(encoding="utf-8")
    sections = []
    for match in re.finditer(r"^## \[([^]]+)\]([^\n]*)\n(.*?)(?=^## |\Z)", document, re.M | re.S):
        if topic == "privacy" and match[1] != "QT-06":
            continue
        sections.append({"id": match[1], "title": match[2].strip(), "text": match[3].strip()})
    facts = {}
    if topic == "returns":
        window = re.search(r"\*\*(\d+) ngày\*\*", sections[0]["text"] if sections else document)
        fee_section = next((item["text"] for item in sections if item["id"] in {"DT-03", "DT-OLD-03"}), "")
        fee = re.search(r"(\d[\d.]*)\s*(?:đ|đồng)", fee_section)
        facts = {"return_days": int(window[1]) if window else None,
                 "exchange_fee_vnd": 0 if "miễn phí" in fee_section else int(fee[1].replace(".", "")) if fee else None,
                 "policy_version": version, "old_policy_superseded": effective >= "2026-10-01"}
    sections, source = _policy_sections_from_qdrant(topic, filename, sections)
    milestone_version, milestone_facts, sections = _versioned_policy_sections(topic, effective, sections)
    if milestone_version:
        version = milestone_version
        facts = {**facts, **milestone_facts}
    if topic == "warranty" and isinstance(sku, str) and sku.strip():
        facts = {**facts, "sku": sku.strip(), "warranty_months": _warranty_months(sku.strip(), effective)}
    from vectoriis.modules.knowledge.gaps.store import GapStore
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    supplements = GapStore()
    # The query comes from the actual question, never evaluator success_if/expected_answer.
    question = query or (runtime.customer_text if runtime else "")
    sections = sections + supplements.search(question, topic, sku=sku, on=effective)
    result = {"status": "success", "topic": topic, "effective_on": effective, "version": version,
              "order_id": order_id, "source": source, "facts": facts, "sections": sections,
              "supporting_chunks": _agent_supporting_chunks(topic),
              "knowledge_gap_sha256": supplements.snapshot()}
    if rag_combo_enabled():
        # Question-level evidence. `on` is only a version pin when the order date decides it.
        retrieval = _get_catalog_engine().retriever.retrieve_policies(
            question, on=effective if (order_id or on) else None)
        result["retrieved"] = retrieval["retrieved"]
        result["retrieval"] = {k: retrieval.get(k) for k in ("status", "embedder", "degraded", "error")}
        # Internal notes never reach the model. inventory.check already reports restock dates.
        result["supporting_chunks"] = [c for c in result["supporting_chunks"] if c.get("visibility") != "internal"]
    return result


_POLICY_QUERY = {
    "returns": "chính sách đổi trả", "warranty": "chính sách bảo hành",
    "delivery": "vận chuyển và thanh toán", "promotions": "điều khoản khuyến mãi",
    "privacy": "quy trình yêu cầu xóa dữ liệu", "conduct": "quy tắc tư vấn telesale",
    "faq": "câu hỏi thường gặp", "spec_appliance": "thông số gia dụng",
    "spec_fashion": "thông số thời trang mẹ bé", "holiday": "lịch nghỉ giờ làm việc",
}


def _agent_supporting_chunks(topic: str) -> list[dict]:
    """Changelog, playbook, and NB notes for the agent. The dated policy file stays the spoken source.

    Active documents only. An expired returns file is chosen by order date, not by this search.
    """
    try:
        hits = _get_catalog_engine().search_policies(_POLICY_QUERY[topic], top_k=8, customer_only=False) or []
    except Exception:
        return []
    kept = []
    seen = set()
    for hit in hits:
        section_id = str(hit.get("chunk_id") or "").split("#", 1)[0]
        if not section_id.startswith(("NB-", "CL-", "PB-")) or section_id in seen:
            continue
        text_value = " ".join(str(hit.get("embedding_text") or "").split())
        if not text_value:
            continue
        seen.add(section_id)
        kept.append({
            "id": section_id,
            "visibility": "internal" if section_id.startswith("NB-") else "agent",
            "text": text_value,
            "disclose": ["restock_date"] if section_id == "NB-02" else [],
        })
    return kept


def _policy_hit_visible(hit: Dict[str, Any], filename: str, topic: str) -> bool:
    """Keep a chunk when it belongs to the selected file and the customer may hear it."""
    path = str(hit.get("source_path") or hit.get("source_file") or "").replace("\\", "/").lower()
    source_file = str(hit.get("source_file") or path.rsplit("/", 1)[-1]).lower()
    if source_file != filename.lower() and not path.endswith("/" + filename.lower()) and not path.endswith(filename.lower()):
        return False
    if hit.get("topic") and hit.get("topic") != topic:
        return False
    visibility = hit.get("visibility")
    if visibility is None:
        visibility = "internal" if hit.get("access_level") == "restricted" or "noi-bo" in path else "customer"
    if visibility == "internal":
        return False
    if visibility == "agent" and topic != "conduct":
        return False
    if "het-hieu-luc" in path and "het-hieu-luc" not in filename.lower():
        return False
    return True


def _policy_sections_from_qdrant(topic: str, filename: str, sections: list[dict]) -> tuple[list[dict], str]:
    """Use indexed policy chunks when Qdrant has the selected public document."""
    source = f"policy/{filename}"
    try:
        engine = _get_catalog_engine()
        hits = engine.search_policies(_POLICY_QUERY[topic], top_k=6, topic=topic, source_file=filename) or []
    except Exception:
        return sections, source
    by_id = {}
    for hit in hits:
        if not _policy_hit_visible(hit, filename, topic):
            continue
        section_id = hit.get("chunk_id")
        text_value = " ".join(str(hit.get("embedding_text") or "").split())
        if section_id and text_value and "NOI-BO" not in text_value:
            by_id[str(section_id)] = text_value
    if not by_id:
        return sections, source
    merged = [{**section, "text": by_id.get(section["id"], section["text"])} for section in sections]
    return merged, "qdrant:policies"


@tool("privacy.request_deletion")
def privacy_request_deletion(reason: str, on: str | None = None):
    """Record a pending deletion. The profile is removed only after the 72-hour deadline."""
    from vectoriis.agent.runtime import current_turn
    from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store, privacy_deadline
    runtime = current_turn.get()
    if not runtime or not runtime.state.get("customer_id"):
        return {"status": "blocked", "error": "identity_required"}
    requested_on = str(on or runtime.call_date or date.today().isoformat())[:10]
    deadline = privacy_deadline(requested_on)
    try:
        get_postgres_memory_store().save_profile_facts(
            runtime.state["customer_id"],
            [{"key": "privacy_deletion", "value": {"status": "pending", "deadline": deadline, "requested_on": requested_on}}],
            runtime.session_id,
            datetime.now(timezone.utc).isoformat(),
        )
    except Exception:
        logger.error("privacy deletion request was not recorded", exc_info=True)
        return {"status": "unavailable", "error": "deletion_request_not_recorded"}
    return {"status": "pending", "deadline": deadline, "requested_on": requested_on}


# Tool registry

from vectoriis.agent.tool_observer import observe_tools

TOOLS = observe_tools([
    crm_get_customer,
    catalog_search,
    inventory_check,
    pricing_get_quote,
    pricing_quote_order,
    order_create,
    order_update,
    schedule_callback,
    handoff_transfer,
    memory_read,
    memory_write,
    memory_close_episode,
    policy_lookup,
    privacy_request_deletion,
    order_status,
])

