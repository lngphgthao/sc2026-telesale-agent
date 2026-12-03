"""catalog.search can rank by price so "rẻ nhất" is answered from the whole match list."""
import pytest
from pydantic import ValidationError

from vectoriis.modules.commerce.repository import CatalogSearchInput, _lowest_price, _sort_by_price

ITEMS = [
    {"sku": "A", "list_price_vnd": 1290000, "variants": [{"price_delta_vnd": 0}, {"price_delta_vnd": 50000}]},
    {"sku": "B", "list_price_vnd": 890000, "variants": []},
    {"sku": "C", "list_price_vnd": 850000, "variants": [{"price_delta_vnd": 100000}, {"price_delta_vnd": 40000}]},
]


def test_lowest_price_uses_cheapest_variant():
    assert [_lowest_price(item) for item in ITEMS] == [1290000, 890000, 890000]


def test_price_asc_and_desc():
    assert [item["sku"] for item in _sort_by_price(ITEMS, "price_asc")] == ["B", "C", "A"]  # stable on ties
    assert [item["sku"] for item in _sort_by_price(ITEMS, "price_desc")][0] == "A"


def test_no_sort_keeps_relevance_order():
    assert _sort_by_price(ITEMS, None) is ITEMS
    assert _sort_by_price(ITEMS, "relevance") is ITEMS


def test_schema_accepts_only_known_sorts():
    assert CatalogSearchInput(query="giày", sort="price_asc").sort == "price_asc"
    with pytest.raises(ValidationError):
        CatalogSearchInput(query="giày", sort="cheapest")


# --- prefetch: "cheapest / dearest" is answered from a price-sorted search --------------------------
from vectoriis.agent.nodes import prefetch


def test_asked_kind_from_text_or_focus():
    assert prefetch._asked_kind("Cái nào rẻ nhất?", "SKU-SN-RUN1") == "Giày chạy bộ"
    assert prefetch._asked_kind("Máy lọc không khí nào đắt nhất", None) == "Máy lọc không khí"
    assert prefetch._asked_kind("Cái nào rẻ nhất?", None) is None


def _fake_run(log):
    def run(calls, state):
        log.append([(call["name"], call["args"]) for call in calls])
        out = []
        for call in calls:
            if call["name"] == "catalog.search":
                out.append({"items": [{"sku": "SKU-SN-CAS"}, {"sku": "SKU-SN-RUN1"}]})
            else:
                out.append({"sku": call["args"]["sku"], "final_price_vnd": 1, "in_stock": True, "status": "ok"})
        return out
    return run


def test_superlative_question_runs_sorted_search_then_quotes(monkeypatch):
    log = []
    monkeypatch.setattr(prefetch, "_run", _fake_run(log))
    messages = prefetch.superlative_messages({}, "Cái nào rẻ nhất?", "SKU-SN-RUN1")
    assert log[0] == [("catalog.search", {"query": "Giày chạy bộ", "sort": "price_asc"})]
    assert [name for name, _ in log[1]] == ["pricing.get_quote", "inventory.check"] * 2
    assert messages and messages[0].tool_calls[0]["args"]["sort"] == "price_asc"


def test_dearest_uses_descending_sort(monkeypatch):
    log = []
    monkeypatch.setattr(prefetch, "_run", _fake_run(log))
    prefetch.superlative_messages({}, "Máy lọc không khí đắt nhất là cái nào?", None)
    assert log[0][0][1]["sort"] == "price_desc"


def test_no_superlative_or_no_kind_means_no_prefetch(monkeypatch):
    log = []
    monkeypatch.setattr(prefetch, "_run", _fake_run(log))
    assert prefetch.superlative_messages({}, "Giá bao nhiêu?", "SKU-SN-RUN1") == []
    assert prefetch.superlative_messages({}, "Cái nào rẻ nhất?", None) == []
    assert log == []


def test_asked_kind_falls_back_to_the_kind_of_products_just_discussed():
    from langchain_core.messages import AIMessage
    state = {"messages": [AIMessage(content="Dạ có Giày chạy bộ RunLite 1 và Giày chạy bộ RunLite 2 Pro ạ")]}
    assert prefetch._asked_kind("Cái nào rẻ nhất?", None, state) == "Giày chạy bộ"
    mixed = {"messages": [AIMessage(content="Dạ có Giày chạy bộ RunLite 1 và Máy lọc không khí AirPure X ạ")]}
    assert prefetch._asked_kind("Cái nào rẻ nhất?", None, mixed) is None


def test_last_search_kind_beats_a_stale_focus():
    import json
    from langchain_core.messages import ToolMessage
    search = ToolMessage(content=json.dumps({"items": [{"name": "Giày chạy bộ RunLite 1"}, {"name": "Giày chạy bộ RunLite 2 Pro"}]}),
                         name="catalog.search", tool_call_id="1")
    state = {"messages": [search]}
    assert prefetch._asked_kind("Cái nào rẻ nhất?", "SKU-AP-PRO", state) == "Giày chạy bộ"
    assert prefetch._asked_kind("Cái nào rẻ nhất?", "SKU-AP-PRO", {"messages": []}) == "Máy lọc không khí"
