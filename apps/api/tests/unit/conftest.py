"""Explicit test data for ASR tests that exercise catalog-aware processing."""
import pytest


@pytest.fixture
def asr_catalog(monkeypatch):
    from vectoriis.modules.speech import catalog

    products = ({"sku": "TEST-AX40", "name": "Máy lọc không khí Samsung AX40"},)
    monkeypatch.setattr(catalog, "get_products", lambda: products)
    return products
