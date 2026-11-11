"""Supabase catalog refresh and SKU matching without a live database."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from src.asr import catalog
from src.asr.entity_extraction import extract_turn_entities


def test_catalog_refresh_discontinued_sku_and_failure(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS public"))
        connection.execute(text("CREATE TABLE public.products (sku TEXT, name TEXT, category TEXT)"))
        connection.execute(text("INSERT INTO public.products VALUES "
                                "('SKU-AP-X', 'Máy lọc không khí AirPure X', 'gia-dung/may-loc-khong-khi'), "
                                "('SKU-DISCONTINUED', 'AirPure Y NGỪNG BÁN', 'gia-dung/may-loc-khong-khi')"))

    class Store:
        pass

    store = Store()
    store.engine = engine
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    now = [0.0]
    monkeypatch.setattr(catalog, "monotonic", lambda: now[0])
    monkeypatch.setattr(catalog, "_cached", None)
    monkeypatch.setattr(catalog, "_expires_at", 0.0)

    first = catalog.get_products()
    assert len(first) == 2
    assert extract_turn_entities("máy lọc không khí airpure x")[0]["sku"] == "SKU-AP-X"
    assert "sku" not in extract_turn_entities("AirPure Y NGỪNG BÁN")[0]
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO public.products VALUES ('SKU-NEW', 'AirPure Mini', 'gia-dung/may-loc-khong-khi')"))
    assert catalog.get_products() == first
    now[0] = 301.0
    assert {p["sku"] for p in catalog.get_products()} == {"SKU-AP-X", "SKU-NEW", "SKU-DISCONTINUED"}
    engine.dispose()
    now[0] = 602.0
    with pytest.raises(RuntimeError, match="catalog is unavailable"):
        catalog.get_products()
