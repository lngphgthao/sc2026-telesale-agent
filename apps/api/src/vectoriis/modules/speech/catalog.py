"""Small, time-limited Supabase product snapshot for ASR SKU matching."""

from __future__ import annotations

import logging
from threading import RLock
from time import monotonic

from sqlalchemy import text


_TTL_SECONDS = 300
_lock = RLock()
_cached: tuple[dict[str, str], ...] | None = None
_expires_at = 0.0
_logger = logging.getLogger(__name__)


class CatalogUnavailableError(RuntimeError):
    """The authoritative product catalog could not be read."""


def get_products() -> tuple[dict[str, str], ...]:
    """Read names/SKUs once per cache window; never silently use stale data."""
    global _cached, _expires_at
    with _lock:
        if _cached is not None and monotonic() < _expires_at:
            return _cached
        started = monotonic()
        try:
            from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store

            with get_postgres_memory_store().engine.connect() as connection:
                rows = connection.execute(text(
                    "SELECT sku, name, category FROM public.products ORDER BY sku"
                )).mappings().all()
            products = tuple({"sku": row["sku"], "name": row["name"],
                              "category": row["category"]} for row in rows)
        except Exception as error:
            raise CatalogUnavailableError("ASR product catalog is unavailable in Supabase.") from error
        if not products:
            raise CatalogUnavailableError("ASR product catalog is empty in Supabase.")
        _cached = products
        _expires_at = monotonic() + _TTL_SECONDS
        _logger.info("ASR catalog refreshed from Supabase: products=%s duration_ms=%.1f",
                     len(products), (monotonic() - started) * 1000)
        return products
