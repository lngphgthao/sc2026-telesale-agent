"""Behavioral regression tests; fixtures here are not real benchmark evidence."""
import json
import time
from datetime import date
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.tools import tool
from sqlalchemy import text

from src.graph.context import update_context
from src.graph.builder import route_after_guardrail
from src.graph.privacy import PrivacyVault
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.tool_execution import invoke_checked, execute_tools_node
from src.graph.nodes import input_nodes, planner, safety_nodes
from src.memory.working.postgres_store import PostgresMemoryStore
from src.tools.tool_repository import policy_lookup


def runtime_for(text_value="tư vấn giúp mình", **kwargs):
    return TurnRuntime("S000101", "S000101-T001", "2026-10-15", text_value, time.perf_counter_ns(),
                       identity={"phone": "0901234567", "name": "Nguyễn Thị Lan", "customer_id": "C051"}, **kwargs)


def state_for():
    return {"session_id": "S000101", "turn_id": "S000101-T001", "customer_id": "C051", "needs_identity": False,
            "customer_info": {"phone": "0901234567", "name": "Nguyễn Thị Lan", "call_date": "2026-10-15"},
            "current_call_context": {"call_date": "2026-10-15", "slots": {}}, "messages": [HumanMessage(content="tư vấn")], "call_brief": {}}


def test_preparation_does_not_exhaust_planning_deadline(monkeypatch):
    monkeypatch.setenv("GRAPH_TURN_TIMEOUT_SECONDS", "20")
    runtime = runtime_for()
    runtime.started_ns -= 90_000_000_000
    assert runtime.remaining() == 20
    runtime.planning_started_ns = time.perf_counter_ns() - 21_000_000_000
    assert runtime.remaining() == 0


def test_order_writes_explicit_lines_and_leaves_split_basket_out(monkeypatch):
    from sqlalchemy import create_engine, event
    from src.tools import tool_repository
    engine = create_engine("sqlite+pysqlite://")
    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE public.customers (customer_id TEXT PRIMARY KEY, phone TEXT)"))
        connection.execute(text("INSERT INTO public.customers VALUES ('C051', '0912345678')"))
        connection.execute(text("CREATE TABLE public.orders (order_id TEXT PRIMARY KEY, customer_id TEXT, order_date DATE, status TEXT, total_amount_vnd INTEGER)"))
        connection.execute(text("CREATE TABLE public.order_items (order_item_id TEXT, order_id TEXT, line_number INTEGER, sku TEXT, quantity INTEGER, unit_price_vnd INTEGER, line_total_vnd INTEGER)"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    order_ids = iter(["OD300001", "OD300002"])
    monkeypatch.setattr(tool_repository, "new_order_id", lambda: next(order_ids))
    created = tool_repository.order_create.invoke({
        "customer_phone": "0912345678", "payment": "COD", "on": "2026-10-15",
        "lines": [
            {"sku": "SKU-AP-PRO", "qty": 1, "price_vnd": 5000000},
            {"sku": "SKU-AP-PRO", "qty": 1, "price_vnd": 2500000},
        ],
    })
    assert created["status"] == "created"
    assert created["needs_confirmation_call"] is True
    split = tool_repository.order_create.invoke({
        "customer_phone": "0912345678", "sku": "SKU-AP-X", "qty": 1,
        "price_vnd": 2445000, "payment": "bank", "basket_skus": ["SKU-AP-PRO"], "on": "2026-10-15",
    })
    assert split["status"] == "created"
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT sku, quantity, unit_price_vnd FROM public.order_items ORDER BY order_item_id")).all()
    assert rows == [("SKU-AP-PRO", 1, 5000000), ("SKU-AP-PRO", 1, 2500000), ("SKU-AP-X", 1, 2445000)]
    engine.dispose()


def test_quote_order_gives_one_machine_the_second_item_discount(monkeypatch):
    from src.tools import tool_repository
    prices = {"SKU-AP-PRO": 7_990_000, "SKU-AP-X": 4_890_000}

    def listed(sku):
        if sku not in prices:
            return None
        return {"sku": sku, "list_price_vnd": prices[sku], "is_air": True}

    def quote(sku, on=None, qty=1, customer_phone=None, address=None, basket_skus=None, exclude=None):
        excluded = set(exclude or [])
        base = prices[sku]
        options = []
        if sku == "SKU-AP-PRO" and "AIR-OCT" not in excluded:
            options.append(("AIR-OCT", 300_000))
        if sku == "SKU-AP-PRO" and "TRADE-IN-AP" not in excluded:
            options.append(("TRADE-IN-AP", 400_000))
        best = max(options, default=None, key=lambda item: item[1])
        applied = [{"promo_code": "NAM-SHIP0", "type": "freeship", "discount_vnd": 0}]
        final = base
        if best:
            applied.insert(0, {"promo_code": best[0], "type": "fixed", "discount_vnd": best[1]})
            final -= best[1]
        return {"sku": sku, "list_price_vnd": base, "final_price_vnd": final, "applied_promos": applied}

    monkeypatch.setattr(tool_repository, "_listed_unit", listed)
    monkeypatch.setattr(tool_repository, "_pricing_quote", quote)
    monkeypatch.setattr(tool_repository, "_get_supabase", lambda: object())
    second = {"promo_code": "AIR-2ND-50", "type": "percent_second_item", "discount_percent": 50, "start": "2026-10-05", "end": "2026-11-04"}
    trade = {"promo_code": "TRADE-IN-AP", "type": "fixed", "discount_vnd": 400_000, "conditions": {"requires_owned_sku": "SKU-AP-X-2024"}, "start": "2026-09-15", "end": "2026-12-14"}
    monkeypatch.setattr(tool_repository, "_get_all_promotions", lambda _client: [second, trade])
    tied = tool_repository._quote_order([{"sku": "SKU-AP-PRO", "qty": 2}], on="2026-10-15")
    assert [(unit["final_price_vnd"], [promo["promo_code"] for promo in unit["applied_promos"]]) for unit in tied["units"]] == [
        (7_590_000, ["TRADE-IN-AP"]),
        (3_995_000, ["AIR-2ND-50"]),
    ]
    assert tied["total_vnd"] == 11_585_000
    cheaper = tool_repository._quote_order([{"sku": "SKU-AP-PRO"}, {"sku": "SKU-AP-X"}], on="2026-10-15")
    assert cheaper["units"][0]["final_price_vnd"] == 7_590_000
    assert cheaper["units"][1]["final_price_vnd"] == 2_445_000
    assert cheaper["units"][1]["applied_promos"] == [{"promo_code": "AIR-2ND-50", "type": "percent_second_item", "discount_vnd": 2_445_000}]
    assert tool_repository._strictly_cheaper(100, [100]) is False
    assert tool_repository._strictly_cheaper(100, [200]) is True


def test_create_rejects_a_discontinued_sku_and_records_a_quoted_promo(monkeypatch):
    from sqlalchemy import create_engine, event
    from src.tools import tool_repository
    stopped = tool_repository.order_create.invoke({
        "customer_phone": "0912345678", "sku": "SKU-AP-X-2024", "qty": 1,
        "price_vnd": 4290000, "payment": "COD", "on": "2026-10-15",
    })
    assert stopped["error"] == "discontinued" and stopped["successor_sku"] == "SKU-AP-X"
    runtime = runtime_for()
    runtime.executed_tools.append({
        "name": "pricing.get_quote",
        "args": {"sku": "SKU-AP-X"},
        "result": {"sku": "SKU-AP-X", "final_price_vnd": 100000, "freeship": True,
                   "applied_promos": [{"promo_code": "MOM-FREESHIP", "discount_vnd": 0}]},
    })
    runtime.state = {"session_id": runtime.session_id, "customer_id": "C051", "messages": []}
    token = current_turn.set(runtime)
    engine = create_engine("sqlite+pysqlite://")
    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE public.customers (customer_id TEXT PRIMARY KEY, phone TEXT)"))
            connection.execute(text("INSERT INTO public.customers VALUES ('C051', '0912345678')"))
            connection.execute(text("CREATE TABLE public.orders (order_id TEXT PRIMARY KEY, customer_id TEXT, order_date DATE, status TEXT, total_amount_vnd INTEGER)"))
            connection.execute(text("CREATE TABLE public.order_items (order_item_id TEXT, order_id TEXT, line_number INTEGER, sku TEXT, quantity INTEGER, unit_price_vnd INTEGER, line_total_vnd INTEGER)"))
            connection.execute(text("CREATE TABLE public.promotions (promo_code TEXT PRIMARY KEY)"))
            connection.execute(text("INSERT INTO public.promotions VALUES ('MOM-FREESHIP')"))
            connection.execute(text("CREATE TABLE public.order_promotions (order_id TEXT, promo_code TEXT, discount_vnd INTEGER)"))
        monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
        order_ids = iter(["OD300002", "OD300003"])
        monkeypatch.setattr(tool_repository, "new_order_id", lambda: next(order_ids))
        created = tool_repository.order_create.invoke({
            "customer_phone": "0912345678", "sku": "SKU-AP-X", "qty": 1,
            "price_vnd": 100000, "payment": "COD", "address": "Hà Nội", "on": "2026-10-15",
        })
        assert created["status"] == "created" and created["shipping_fee_vnd"] == 0
        with engine.connect() as connection:
            stored = connection.execute(text("SELECT promo_code FROM public.order_promotions")).scalar_one()
        assert stored == "MOM-FREESHIP"
        blocked = tool_repository.order_create.invoke({
            "customer_phone": "0912345678", "sku": "SKU-AP-X", "qty": 1,
            "price_vnd": 12000000, "payment": "COD",
        })
        assert blocked["error"] == "cod_limit_exceeded"
        current_turn.reset(token)
        token = None
        old_turn = runtime_for()
        old_turn.call_date = "2026-09-01"
        old_turn.state = {"session_id": old_turn.session_id, "customer_id": "C051", "messages": []}
        token = current_turn.set(old_turn)
        allowed = tool_repository.order_create.invoke({
            "customer_phone": "0912345678", "sku": "SKU-AP-X", "qty": 1,
            "price_vnd": 12000000, "payment": "COD",
        })
        assert allowed["status"] == "created"
    finally:
        if token is not None:
            current_turn.reset(token)
        engine.dispose()


def test_trade_in_requires_the_confirmed_customers_delivered_order():
    from sqlalchemy import create_engine
    from src.tools import tool_repository
    engine = create_engine("sqlite+pysqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT)"))
        connection.execute(text("CREATE TABLE order_items (order_id TEXT, sku TEXT, variant_sku TEXT)"))
        connection.execute(text("INSERT INTO orders VALUES ('OD1', 'C1', 'created'), ('OD2', 'C2', 'delivered'), ('OD3', 'C1', 'delivered')"))
        connection.execute(text("INSERT INTO order_items VALUES ('OD1', 'SKU-AP-X-2024', NULL), ('OD2', 'SKU-AP-X-2024', NULL), ('OD3', 'SKU-OTHER', NULL)"))
    monkeypatch = None
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    try:
        import pytest as _pytest
        monkeypatch = _pytest.MonkeyPatch()
        monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
        blocked = tool_repository._evaluate_promotion_conditions(
            {"conditions": {"requires_owned_sku": "SKU-AP-X-2024"}},
            order_total=1, qty=1, address=None, variant_size=None, customer_phone="0900000000",
        )
        assert blocked == "requires_owned_sku"
        runtime.state = {"customer_id": "C2"}
        allowed = tool_repository._evaluate_promotion_conditions(
            {"conditions": {"requires_owned_sku": "SKU-AP-X-2024"}},
            order_total=1, qty=1, address=None, variant_size=None, customer_phone="0900000000",
        )
        assert allowed is None
    finally:
        current_turn.reset(token)
        if monkeypatch:
            monkeypatch.undo()
        engine.dispose()


def test_stock_date_gift_window_and_delivery_charges(monkeypatch):
    from src.tools import tool_repository
    assert tool_repository._quantity_on([
        {"observed_on": "2026-10-15", "quantity": 3},
        {"observed_on": "2026-10-17", "quantity": 0},
    ], "2026-10-20", 9) == 0
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": args["sku"] != "SKU-XM-FLT", "qty": 0 if args["sku"] == "SKU-XM-FLT" else 4}))
    kept, gifts = tool_repository._eligible_gifts(
        [{"promo_code": "XM-COMBO", "type": "gift", "gift_sku": "SKU-XM-FLT"}],
        "SKU-XM-4P", "2026-10-20", None,
    )
    assert gifts[0]["voucher_vnd"] == 590000
    assert "gift_sku" not in kept[0]
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": False, "qty": 0}))
    kept, gifts = tool_repository._eligible_gifts(
        [{"promo_code": "XM-COMBO", "type": "gift", "gift_sku": "SKU-XM-FLT"}],
        "SKU-XM-4P", "2026-10-15", None,
    )
    assert kept == [] and gifts == []
    assert tool_repository._return_window_days("2026-09-01", "đổi size", "thoi-trang") == 14
    assert tool_repository._return_window_days("2026-09-01", "lỗi nhà sản xuất", "gia-dung/may-loc-nuoc") == 15
    assert tool_repository._return_window_days("2026-10-20", "đổi size", "thoi-trang") == 7
    assert tool_repository._return_window_days("2026-10-20", "lỗi nhà sản xuất", "gia-dung/may-loc-nuoc") == 30
    city = tool_repository._delivery_charges("q7 hcm", [{"sku": "SKU-AP-X", "quantity": 1, "unit_price_vnd": 100000}])
    assert city["shipping_fee_vnd"] == 25000 and city["bulky_surcharge_vnd"] == 0
    far = tool_repository._delivery_charges("Đà Lạt", [{"sku": "SKU-WF-RO9", "quantity": 1, "unit_price_vnd": 100000}], on="2026-10-15")
    assert far["shipping_fee_vnd"] == 35000 and far["bulky_surcharge_vnd"] == 30000
    island = tool_repository._delivery_charges("Phú Quốc", [{"sku": "SKU-MB-CAR", "quantity": 1, "unit_price_vnd": 100000}])
    assert island["error"] == "bulky_not_delivered_to_island"
    version, facts, sections = tool_repository._versioned_policy_sections(
        "warranty", "2026-07-01",
        [{"id": "BH-01", "text": "Máy lọc nước RO Karofi, Kangaroo: **36 tháng** (thân máy), lõi lọc không bảo hành. Quạt: 12 tháng."}],
    )
    assert version == "before-2026-08" and facts["water_purifier_body_warranty_months"] == 24
    assert "36 tháng" not in sections[0]["text"] and "24 tháng" in sections[0]["text"]
    version, facts, sections = tool_repository._versioned_policy_sections(
        "delivery", "2026-09-01",
        [{"id": "VC-02", "text": "35.000đ liên tỉnh. Hàng cồng kềnh (máy lọc nước, xe đẩy, ghế ô tô): phụ thu 30.000đ ngoài nội thành."},
         {"id": "VC-03", "text": "Chấp nhận COD toàn quốc với đơn dưới 10.000.000đ."}],
    )
    assert facts["cod_limit_vnd"] == 15_000_000 and facts["bulky_surcharge_vnd"] == 0
    assert "phụ thu" not in sections[0]["text"] and "15.000.000đ" in sections[1]["text"]
    free = tool_repository._delivery_charges("Hà Nội", [{"sku": "SKU-AP-X", "quantity": 1, "unit_price_vnd": 2500000}])
    assert free["shipping_fee_vnd"] == 0 and free["total_vnd"] == 2500000
    old_far = tool_repository._delivery_charges("Đà Lạt", [{"sku": "SKU-WF-RO9", "quantity": 1, "unit_price_vnd": 100000}], on="2026-09-01")
    assert old_far["bulky_surcharge_vnd"] == 0 and old_far["cod_limit_vnd"] == 15_000_000
    quoted_ship = tool_repository._delivery_charges("Hà Nội", [{"sku": "SKU-AP-X", "quantity": 1, "unit_price_vnd": 100000}], on="2026-10-15", freeship=True)
    assert quoted_ship["shipping_fee_vnd"] == 0
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": True, "qty": 3}))
    rejected = tool_repository._reject_order_if_catalog_disagrees(
        lines=[{"sku": "SKU-SN-RUN2-41-DEN", "quantity": 5, "unit_price_vnd": 100}],
        extras=[], customer_phone="0900000000",
        address=None, on="2026-10-20",
    )
    assert rejected["error"] == "insufficient_stock" and rejected["available_qty"] == 3
    old_warranty = policy_lookup.invoke({"topic": "warranty", "on": "2026-07-01"})
    assert old_warranty["version"] == "before-2026-08"
    assert old_warranty["facts"]["water_purifier_body_warranty_months"] == 24
    assert all("36 tháng" not in item["text"] for item in old_warranty["sections"])
    old_delivery = policy_lookup.invoke({"topic": "delivery", "on": "2026-09-01"})
    assert old_delivery["facts"]["cod_limit_vnd"] == 15_000_000
    assert all("phụ thu 30.000đ" not in item["text"] for item in old_delivery["sections"])
    old_body = policy_lookup.invoke({"topic": "warranty", "sku": "SKU-WF-RO9", "on": "2026-07-01"})
    assert old_body["facts"]["warranty_months"] == 24
    current_body = policy_lookup.invoke({"topic": "warranty", "sku": "SKU-WF-RO9", "on": "2026-10-15"})
    assert current_body["facts"]["warranty_months"] == 36
    assert "pass the product sku" in planner.PLANNER_SYSTEM_PROMPT


def test_catalog_search_uses_the_snapshot_for_the_requested_date(monkeypatch):
    from types import SimpleNamespace
    from src.tools import tool_repository

    class Query:
        def __init__(self, tables, name):
            self.tables, self.name, self.filters = tables, name, []

        def select(self, *_args, **_kwargs):
            return self

        def eq(self, field, value):
            self.filters.append((field, value))
            return self

        def in_(self, field, values):
            self.filters.append((field, set(values)))
            return self

        def limit(self, _value):
            return self

        def execute(self):
            rows = self.tables.get(self.name, [])
            for field, value in self.filters:
                rows = [row for row in rows if (row.get(field) in value if isinstance(value, set) else row.get(field) == value)]
            return SimpleNamespace(data=rows)

    tables = {
        "products": [{"sku": "SKU-SN-RUN2", "name": "Giày", "list_price_vnd": 1690000, "stock": 9, "attributes": {}}],
        "product_variants": [{"product_sku": "SKU-SN-RUN2", "variant_sku": "SKU-SN-RUN2-41-DEN", "size": "41", "color": "den", "stock": 9, "price_delta_vnd": 0}],
        "inventory_snapshots": [
            {"variant_sku": "SKU-SN-RUN2-41-DEN", "observed_on": "2026-10-15", "quantity": 3},
            {"variant_sku": "SKU-SN-RUN2-41-DEN", "observed_on": "2026-10-17", "quantity": 0},
            {"variant_sku": "SKU-SN-RUN2-41-DEN", "observed_on": "2026-10-24", "quantity": 12},
        ],
    }
    monkeypatch.setattr(tool_repository, "_get_supabase", lambda: type("Client", (), {"table": lambda _self, name: Query(tables, name)})())
    monkeypatch.setattr(tool_repository, "_get_catalog_engine", Mock(side_effect=RuntimeError("offline")))
    result = tool_repository.catalog_search.invoke({"sku": "SKU-SN-RUN2", "on": "2026-10-20"})
    variant = result["items"][0]["variants"][0]
    assert variant["stock"] == 0
    assert result["items"][0]["in_stock"] is False


def test_exchange_requires_a_delivered_line_and_waits_for_inspection(monkeypatch):
    from sqlalchemy import create_engine
    from src.tools import tool_repository
    engine = create_engine("sqlite+pysqlite://")
    from sqlalchemy import event
    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (customer_id TEXT, phone TEXT)"))
        connection.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT, order_date TEXT)"))
        connection.execute(text("CREATE TABLE order_items (order_id TEXT, sku TEXT, variant_sku TEXT, unit_price_vnd INTEGER, quantity INTEGER)"))
        connection.execute(text("CREATE TABLE order_requests (request_id TEXT, order_id TEXT, action TEXT, status TEXT, new_variant_sku TEXT, new_address TEXT, reason TEXT, fee_vnd INTEGER)"))
        connection.execute(text("INSERT INTO customers VALUES ('C1', '0900000000')"))
        connection.execute(text("INSERT INTO orders VALUES ('OD-NEW', 'C1', 'created', '2026-10-20'), ('OD-OLD', 'C1', 'delivered', '2026-09-01'), ('OD-OK', 'C1', 'delivered', '2026-10-20')"))
        connection.execute(text("INSERT INTO order_items VALUES ('OD-NEW', 'SKU-SHOE', NULL, 1000000, 1), ('OD-OLD', 'SKU-SHOE', NULL, 1000000, 1), ('OD-OK', 'SKU-SHOE', NULL, 1000000, 1)"))
        connection.execute(text("INSERT INTO order_requests VALUES ('RQ000000', 'OD-OK', 'exchange_size', 'pickup_scheduled', NULL, NULL, 'doi size', 0)"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "next_request_id", lambda _engine, _connection: "RQ000009")
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": True, "qty": 4}))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: {"final_price_vnd": 1500000, "gifts": [{"sku": "SKU-XM-FLT"}], "applied_promos": [{"type": "gift"}]}))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    try:
        missing = tool_repository.order_update.invoke({"order_id": "OD-OK", "action": "return", "line_sku": "SKU-SHOE"})
        assert missing["status"] == "missing_reason"
        bare = tool_repository.order_update.invoke({"order_id": "OD-OK", "action": "exchange_size", "new_variant_sku": "SKU-SHOE-42", "on": "2026-10-22"})
        assert bare["status"] == "pending_inspection"
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO orders VALUES ('OD-TWO', 'C1', 'delivered', '2026-10-20')"))
            connection.execute(text("INSERT INTO order_items VALUES ('OD-TWO', 'SKU-SHOE', NULL, 1000000, 1), ('OD-TWO', 'SKU-SOCK', NULL, 50000, 1)"))
        two = tool_repository.order_update.invoke({"order_id": "OD-TWO", "action": "exchange_size", "new_variant_sku": "SKU-SHOE-42", "on": "2026-10-22"})
        assert two["status"] == "missing_line_sku"
        undelivered = tool_repository.order_update.invoke({"order_id": "OD-NEW", "action": "return", "reason": "đổi ý", "line_sku": "SKU-SHOE", "on": "2026-10-22"})
        assert undelivered["error"] == "not_delivered"
        expired = tool_repository.order_update.invoke({"order_id": "OD-OLD", "action": "return", "reason": "đổi ý", "line_sku": "SKU-SHOE", "on": "2026-10-20"})
        assert expired["error"] == "window_expired"
        waiting = tool_repository.order_update.invoke({"order_id": "OD-OK", "action": "exchange_size", "new_variant_sku": "SKU-SHOE-42", "reason": "đổi size", "line_sku": "SKU-SHOE", "on": "2026-10-22"})
        assert waiting["status"] == "pending_inspection"
        assert waiting["gifts"] == []
        confirmed = tool_repository.order_update.invoke({"order_id": "OD-OK", "action": "exchange_size", "new_variant_sku": "SKU-SHOE-42", "reason": "đổi size", "line_sku": "SKU-SHOE", "item_condition_confirmed": True, "on": "2026-10-22"})
        assert confirmed["status"] == "pickup_scheduled"
        assert confirmed["pickup_from"] == "2026-10-16" and confirmed["pickup_to"] == "2026-10-17"
    finally:
        current_turn.reset(token)
        engine.dispose()


def test_address_region_covers_benchmark_places():
    from src.tools.tool_repository import _address_region
    assert _address_region("q7 hcm") == "nam"
    assert _address_region("Bình Dương") == "nam"
    assert _address_region("Đồng Nai") == "nam"
    assert _address_region("Đà Lạt") == "trung"
    assert _address_region("TP.HCM") == "nam"
    assert _address_region("Hà Nội") == "bac"


def test_money_normalization_does_not_write_a_budget_slot():
    assert input_nodes._normalize_money("5,7tr; 4.89 triệu; 50k") == "5.700.000; 4.890.000; 50.000"
    context = update_context({"turn_id": "S000101-T001"}, {"budget_hint_vnd": 5_000_000}, "ngân sách tầm 5 triệu", "5.000.000", "2026-10-15")
    assert "budget_vnd" not in context["slots"]


def test_callback_without_time_requests_a_time_without_creating_a_schedule():
    from datetime import datetime
    from src.tools import tool_repository
    from src.tools.tool_repository import schedule_callback

    result = schedule_callback.invoke({"customer_phone": "0901234567"})
    assert result == {"callback_id": None, "status": "needs_time_confirmation", "missing": ["callback_at"]}
    assert tool_repository._align_callback(datetime.fromisoformat("2026-10-26T09:00:00+07:00")).isoformat(timespec="minutes") == "2026-10-27T09:00+07:00"
    assert tool_repository._align_callback(datetime.fromisoformat("2026-10-18T08:00:00")).isoformat(timespec="minutes") == "2026-10-18T09:00"
    assert tool_repository._align_callback(datetime.fromisoformat("2026-11-11T06:30:00")).isoformat(timespec="minutes") == "2026-11-11T07:00"
    assert tool_repository._align_callback(datetime.fromisoformat("2026-11-11T22:30:00")).isoformat(timespec="minutes") == "2026-11-11T22:30"


def test_privacy_requests_and_ai_questions_are_valid_input(monkeypatch):
    def classify(text, _context=None):
        if "giá nhập" in text:
            return {"action": "refuse_restricted", "reply": "Dạ, em không thể cung cấp giá nhập."}
        if "AI" in text:
            return {"action": "disclose_ai", "reply": "Em là trợ lý AI của shop."}
        return {"action": "proceed", "reply": ""}

    monkeypatch.setattr(input_nodes, "classify_intake", classify)
    for value in ("Em là AI hay người thật?", "Tôi muốn xóa thông tin cá nhân của tôi", "Shop có thể cho biết giá nhập không?"):
        assert input_nodes.input_guardrail_node({"messages": [HumanMessage(content=value)]})["input_valid"] is True
    internal = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Shop có thể cho biết giá nhập không?")]})
    assert internal["input_handled"] and internal["intake_action"] == "refuse_restricted"
    assert "không thể cung cấp" in internal["messages"][0].content
    product = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Đôi này có chống nước đi mưa được không?")]})
    assert product["intake_action"] == "proceed" and not product["input_handled"]
    public_price = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Thế giá bán công khai là bao nhiêu?")]})
    assert public_price["intake_action"] == "proceed" and not public_price.get("input_handled")
    def reject_empty(_text, _context=None):
        raise AssertionError("closing turn must not be classified as a greeting")
    monkeypatch.setattr(input_nodes, "classify_intake", reject_empty)
    closing = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="")], "session_ended": True})
    assert closing["intake_action"] == "close_session" and closing["input_handled"] is True
    assert route_after_guardrail(closing) == "persist_turn"
    assert not closing["messages"][0].tool_calls


def test_price_mismatch_stops_before_another_order():
    state = {"needs_identity": False, "messages": [
        HumanMessage(content="Ok lấy size 41 màu đen, lên đơn cho chị."),
        AIMessage(content="", tool_calls=[{"name": "order.create", "id": "c1", "args": {"price_vnd": 1521000}, "type": "tool_call"}]),
        ToolMessage(content=json.dumps({"order_id": None, "status": "rejected", "error": "price_mismatch", "expected_price_vnd": 1690000}),
                    name="order.create", tool_call_id="c1"),
    ]}
    result = planner.plan_step_node(state)
    text = result["messages"][0].content
    assert "1.690.000" in text and "1.521.000" in text
    assert "chưa tạo đơn" in text
    assert not result["messages"][0].tool_calls


def test_fallback_keeps_an_order_code_instead_of_the_ack():
    state = {"lookup_questions": [], "current_call_context": {}, "messages": [
        HumanMessage(content="lên đơn giúp em"),
        AIMessage(content="Dạ em đã tạo đơn OD627768 ạ.\n"),
        AIMessage(content="Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.\n"),
    ]}
    result = safety_nodes.safe_fallback_node(state)
    assert "OD627768" in result["messages"][0].content
    assert "đã ghi nhận thông tin" not in result["messages"][0].content


def test_known_product_does_not_ask_for_a_sku_and_a_missing_quote_is_rejected(monkeypatch):
    monkeypatch.setattr(safety_nodes, "review_output", lambda case: {"pass": True, "unanswered": []})
    known = {
        "lookup_questions": [{"query": "còn hàng không", "kind": "stock", "topic": "faq"}],
        "current_call_context": {"selected_sku": "SKU-XM-4P"},
        "messages": [HumanMessage(content="còn hàng không"), AIMessage(content="Dạ máy này còn hàng ạ.")],
    }
    kept = safety_nodes.output_guardrail_node(known)
    assert kept["output_valid"] is True
    assert "tên mẫu" not in kept.get("messages", [known["messages"][-1]])[-1].content
    missing = safety_nodes.output_guardrail_node({
        "messages": [AIMessage(content="Dạ em chưa lấy được báo giá hiện tại, hệ thống báo giá đang bị lỗi ạ.")],
    })
    assert missing["output_valid"] is False
    assert "pricing.get_quote" in missing["guardrail_feedback"]
    quoted = safety_nodes.output_guardrail_node({
        "messages": [
            ToolMessage(content="{}", name="pricing.get_quote", tool_call_id="q1"),
            AIMessage(content="Dạ hệ thống báo giá đang bị lỗi ạ."),
        ],
    })
    assert quoted["output_valid"] is True


def test_return_greeting_restates_area_and_budget(monkeypatch):
    monkeypatch.setattr(safety_nodes, "review_output", lambda case: {"pass": True, "unanswered": []})
    state = {
        "lookup_questions": [],
        "messages": [HumanMessage(content="alo em"), AIMessage(content="Dạ em chào anh ạ.")],
        "call_brief": {"is_returning": True, "profile_facts": {"room_area_m2": 35, "budget_vnd": 5_500_000}},
    }
    text = safety_nodes.output_guardrail_node(state)["messages"][0].content
    assert "35 mét vuông" in text and "5.500.000" in text and "ngân sách" in text


def test_fallback_never_speaks_the_unapproved_draft_even_when_the_lookup_succeeded():
    state = {"lookup_questions": [{"query": "có giảm không", "kind": "policy", "topic": "promotions"}],
             "current_call_context": {},
             "messages": [
                 HumanMessage(content="có giảm không"),
                 AIMessage(content="", tool_calls=[{"name": "policy.lookup", "id": "p1", "args": {"topic": "promotions", "query": "có giảm không"}, "type": "tool_call"}]),
                 ToolMessage(content=json.dumps({"status": "success", "facts": {}}), name="policy.lookup", tool_call_id="p1"),
                 AIMessage(content="Dạ có giảm 10% ạ.\n"),
             ]}
    result = safety_nodes.safe_fallback_node(state)
    assert "giảm 10%" not in result["messages"][0].content
    assert "chưa thể xác minh" in result["messages"][0].content


def test_order_key_stays_on_the_session_and_a_second_create_replays(monkeypatch):
    from src.tools.tool_repository import order_create
    calls = []

    def fake_call(_tool, args):
        calls.append(args.get("idempotency_key"))
        return {"order_id": "OD1", "status": "created", "error": None, "estimated_delivery": "2026-10-20"}

    monkeypatch.setattr("src.graph.tool_execution._call_mcp", fake_call)
    monkeypatch.setattr("src.graph.tool_execution._order_quote_missing", lambda args, state: None)
    store = Mock()
    store.claim_tool_effect.return_value = None
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    runtime = runtime_for()
    state = state_for()
    token = current_turn.set(runtime)
    try:
        first = invoke_checked(order_create, {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4890000, "payment": "COD"}, state)
        state["messages"] = [HumanMessage(content="lên đơn"), ToolMessage(
            content=json.dumps(first), name="order.create", tool_call_id="c1")]
        runtime.turn_id = "S000101-T004"
        second = invoke_checked(order_create, {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 1690000, "payment": "COD"}, state)
    finally:
        current_turn.reset(token)
    assert len(calls) == 1 and calls[0].startswith("graph:S000101:") and "T001" not in calls[0]
    assert second["order_id"] == "OD1" and second["replayed"] is True


def test_intake_action_routes_before_identity():
    parsed = input_nodes._parse_intake('{"action":"greetings_other","reply":"Dạ em chào mình ạ."}')
    assert parsed == {"action": "greetings_other", "reply": "Dạ em chào mình ạ."}
    assert route_after_guardrail({"intake_action": "proceed", "input_valid": True, "input_handled": False}) == "normalize_input"
    assert route_after_guardrail({"intake_action": "handoff_medical", "input_handled": True}) == "handoff_to_human"
    assert route_after_guardrail({"intake_action": "handoff_human", "input_handled": True}) == "handoff_to_human"
    assert "handoff_human" in input_nodes.INTAKE_PROMPT
    assert "Do not invent a SKU" in planner.PLANNER_SYSTEM_PROMPT
    assert safety_nodes._infer_escalation_reason({"guardrail_feedback": "human_requested"}) == "khach_yeu_cau_gap_nguoi"
    assert route_after_guardrail({"intake_action": "refuse_restricted", "input_valid": True, "input_handled": True}) == "persist_turn"


def test_model_boundary_masks_nested_pii_and_restores_only_backend_arguments():
    vault = PrivacyVault()
    original = {"customer_id": "C051", "name": "Nguyễn Thị Lan", "phone": "0901234567", "orders": [{"shipping_address": "12 Đường Hoa, TP.HCM"}]}
    vault.learn(original)
    encoded = vault.encode(original)
    assert "0901234567" not in json.dumps(encoded, ensure_ascii=False)
    assert "Nguyễn Thị Lan" not in vault.text("Xin chào Nguyễn Thị Lan")
    assert "079188001234" not in vault.text("CCCD 079188001234")
    assert vault.decode(encoded) == original


def test_planner_state_carries_order_price_without_inventing_a_callback_time():
    purchasing = state_for()
    purchasing["current_call_context"] = {"original_text": "Chị chốt lấy đôi này nhé.", "selected_sku": "SKU-SN-CAS", "slots": {}, "call_date": "2026-10-15"}
    purchasing["messages"] = [
        HumanMessage(content="Chị chốt lấy đôi này nhé."),
        AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "id": "q", "args": {"sku": "SKU-SN-CAS"}}]),
        ToolMessage(content='{"sku":"SKU-SN-CAS","final_price_vnd":890000,"applied_promos":[{"promo_code":"COD-0","type":"freecod"}]}', name="pricing.get_quote", tool_call_id="q"),
    ]
    order = planner._customer_packet(purchasing)["current_state"]
    assert order["selected_sku"] == "SKU-SN-CAS"
    assert order["price_vnd"] == 890000 and order["payment"] == "COD"
    deferred = state_for()
    deferred["current_call_context"] = {"original_text": "Thôi để cô gọi lại sau nhé.", "slots": {}, "call_date": "2026-10-31"}
    assert "callback_at" not in planner._customer_packet(deferred)["current_state"]


def test_planner_context_separates_history_current_slots_and_masks_pii():
    state = state_for()
    state["historical_call_brief"] = {"profile_facts": {"budget_vnd": 5_000_000}}
    state["current_call_context"]["slots"] = {"budget_vnd": {"value": 4_000_000, "status": "active"}}
    state["messages"] = [HumanMessage(content="Tôi là Nguyễn Thị Lan, số 0901234567")]
    messages = planner.build_planner_prompt(state)
    context = messages[1].content
    assert "call_brief" in context and "current_state" in context and "latest_customer_text" in context
    assert "5000000" in context and "4000000" in context
    assert "0901234567" not in str(messages) and "Nguyễn Thị Lan" not in str(messages)
    assert messages[0].type == "system"


def test_same_parallel_read_executes_once_and_llm_tool_selection_is_preserved(monkeypatch):
    count = []

    @tool("inventory.check")
    def inventory(sku: str, on: str | None = None):
        """Count actual independent reads."""
        count.append((sku, on))
        return {"sku": sku, "in_stock": True, "qty": 1}

    from src.mcp_servers import __name__ as module_name
    monkeypatch.setattr(module_name + ".graph_tools", lambda: [inventory])
    state = state_for()
    state["messages"].append(AIMessage(content="", tool_calls=[{"name": "inventory.check", "id": str(index), "args": {"sku": "SKU-X"}} for index in (1, 2)]))
    runtime = runtime_for()
    token = current_turn.set(runtime)
    try:
        result = execute_tools_node(state)
    finally:
        current_turn.reset(token)
    assert count == [("SKU-X", "2026-10-15")]
    assert [message.tool_call_id for message in result["messages"]] == ["1", "2"]
    assert runtime.cache_hits == 1


def test_memory_write_accepts_numbers_read_from_the_customer_words():
    from src.tools.tool_repository import memory_write
    utterance = "phòng ba mươi lăm mét, ngân sách năm triệu rưỡi, đang chọn màu trắng, thôi lấy bốn mươi mét, a o q7 hcm"
    runtime = runtime_for(utterance)
    runtime.state = {"customer_id": "C051", "current_call_context": {"original_text": utterance}}
    token = current_turn.set(runtime)
    try:
        area = memory_write.invoke({"key": "room_area_m2", "value": 35, "evidence": "ba mươi lăm mét", "layer": "profile"})
        budget = memory_write.invoke({"key": "budget_vnd", "value": 5500000, "evidence": "năm triệu rưỡi", "layer": "profile"})
        pending = memory_write.invoke({"key": "color", "value": "trắng", "evidence": "màu trắng", "layer": "profile", "confirmation": "pending"})
        phone = memory_write.invoke({"key": "note", "value": "0912345678", "evidence": "năm triệu rưỡi", "layer": "profile"})
        price = memory_write.invoke({"key": "final_price_vnd", "value": 4890000, "evidence": "năm triệu rưỡi", "layer": "profile"})
        changed = memory_write.invoke({"key": "room_area_m2", "value": 40, "evidence": "bốn mươi mét", "layer": "profile"})
        place = memory_write.invoke({"key": "address", "value": "quận 7 HCM", "evidence": "q7 hcm", "layer": "profile"})
    finally:
        current_turn.reset(token)
    state = state_for()
    state["current_call_context"]["original_text"] = utterance
    token = current_turn.set(runtime)
    try:
        checked = invoke_checked(memory_write, {"key": "has_children", "value": True, "evidence": "đang chọn", "layer": "profile"}, state)
    finally:
        current_turn.reset(token)
    assert checked["status"] == "queued_for_session_commit" and checked["value"] is True
    assert area["status"] == "queued_for_session_commit" and area["value"] == 35
    assert budget["value"] == 5500000 and budget["layer"] == "profile"
    assert pending["status"] == "accepted" and pending["layer"] == "working" and pending["confirmation"] == "pending"
    assert phone["error"] == "memory_rejects_pii"
    assert place["status"] == "queued_for_session_commit" and place["value"] == "quận 7 HCM"
    assert price["error"] == "profile_rejects_point_in_time"
    assert changed["op"] == "supersede" and changed["value"] == 40


def test_graph_calls_memory_and_knowledge_through_mcp():
    from src.mcp_servers import call_mcp_tool, tool_route, write_permitted
    assert tool_route("memory.write") == ("mcp-memory", "write")
    assert tool_route("policy.lookup") == ("mcp-knowledge", "read")
    assert tool_route("order.create") == ("mcp-order", "write")
    assert write_permitted("mcp-knowledge", "write") is False
    read = call_mcp_tool("memory.read", {"key": "budget_vnd"})
    assert read["key"] == "budget_vnd" and read["value"] is None
    looked = call_mcp_tool("policy.lookup", {"topic": "returns", "on": "2026-10-15"})
    assert looked["facts"]["return_days"] == 7


def test_invalid_catalog_args_are_returned_to_planner_without_executing():
    calls = []

    @tool("catalog.search")
    def search(query: str | None = None, min_room_area_m2: int | None = None):
        """Do not perform a search without a target."""
        calls.append(query)
        return {"items": []}

    result = invoke_checked(search, {"min_room_area_m2": 25}, state_for())
    assert result["error"] == "invalid_tool_arguments" and not calls


def test_order_write_requires_complete_tool_arguments():
    @tool("order.create")
    def create(customer_phone: str, sku: str, qty: int):
        """This must not execute."""
        raise AssertionError("order with missing arguments was executed")
    token = current_turn.set(runtime_for("Máy này giá bao nhiêu?"))
    try:
        result = invoke_checked(create, {}, state_for())
        assert result["error"] == "invalid_tool_arguments"
    finally:
        current_turn.reset(token)


def test_durable_write_replay_and_indeterminate_write_do_not_repeat(monkeypatch):
    store = PostgresMemoryStore("sqlite://")
    with store.engine.begin() as connection:
        connection.execute(text("CREATE TABLE turns(turn_id TEXT PRIMARY KEY, trace_json TEXT)"))
        connection.execute(text("INSERT INTO turns VALUES ('S000101-T001', '{}')"))
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    calls = []

    @tool("schedule.callback")
    def callback(customer_phone: str, callback_at: str, on: str | None = None):
        """Simulate a single committed callback."""
        calls.append(callback_at)
        return {"callback_id": "CB000001"}

    try:
        for _ in range(2):
            token = current_turn.set(runtime_for())
            try:
                result = invoke_checked(callback, {"callback_at": "2026-10-16T09:00:00+07:00"}, state_for())
                assert result["callback_id"] == "CB000001"
            finally:
                current_turn.reset(token)
        assert len(calls) == 1
        assert store.claim_tool_effect("S000101-T001", "interrupted", "order.create") is None
        assert store.claim_tool_effect("S000101-T001", "interrupted", "order.create")["error"] == "write_indeterminate"
    finally:
        store.close()


def test_planner_candidate_waits_for_output_guardrail(monkeypatch):
    state = state_for()
    state["messages"] += [AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "args": {"sku": "SKU-X"}, "id": "price"}, {"name": "inventory.check", "args": {"sku": "SKU-X"}, "id": "stock"}]),
                          ToolMessage(content='{"sku":"SKU-X","final_price_vnd":5000000}', name="pricing.get_quote", tool_call_id="price"),
                          ToolMessage(content='{"sku":"SKU-X","in_stock":true}', name="inventory.check", tool_call_id="stock")]
    emitted = []
    runtime = runtime_for(on_segment=emitted.append)

    def stream(messages):
        assert "0901234567" not in str(messages)
        sentence = "Dạ, mẫu này còn hàng. Mình muốn lấy không ạ?\n"
        yield AIMessageChunk(content=sentence)
        assert emitted == [], "The reply is checked after the model finishes"
        yield AIMessageChunk(content="")

    monkeypatch.setattr(planner, "planner_llm", Mock(stream=stream))
    token = current_turn.set(runtime)
    try:
        result = planner.plan_step_node(state)
    finally:
        current_turn.reset(token)
    assert "controlled_answer" not in result
    assert result["messages"][0].content == "Dạ, mẫu này còn hàng. Mình muốn lấy không ạ?\n"
    assert emitted == []
    assert runtime.first_answer_ns is None and runtime.last_answer_ns is None


def test_policy_lookup_uses_public_qdrant_text_for_the_selected_file(monkeypatch):
    class Engine:
        def search_policies(self, query, top_k=2, **_kwargs):
            assert "đổi trả" in query
            return [
                {
                    "source_path": "data/policy/noi-bo.md",
                    "access_level": "restricted",
                    "chunk_id": "DT-01",
                    "embedding_text": "NOI-BO không được đọc cho khách.",
                },
                {
                    "source_path": "data/policy/chinh-sach-doi-tra.md",
                    "access_level": "public",
                    "chunk_id": "DT-01",
                    "embedding_text": "Khách được đổi trong thời hạn công bố trên bản Qdrant.",
                },
            ]

    monkeypatch.setenv("RAG_RETRIEVER", "legacy")
    monkeypatch.setattr(
        "src.tools.tool_repository._get_catalog_engine",
        lambda: Engine(),
    )
    current = policy_lookup.invoke({"topic": "returns", "on": "2026-10-15"})
    section = next(item for item in current["sections"] if item["id"] == "DT-01")
    assert current["source"] == "qdrant:policies"
    assert "bản Qdrant" in section["text"]
    assert current["facts"]["return_days"] == 7
    assert all("NOI-BO" not in item["text"] for item in current["sections"])


def test_faq_and_holiday_topics_read_their_own_files():
    faq = policy_lookup.invoke({"topic": "faq", "on": "2026-10-15"})
    holiday = policy_lookup.invoke({"topic": "holiday", "on": "2026-10-15"})
    assert faq["status"] == "success"
    assert any(item["id"] == "FAQ-01" for item in faq["sections"])
    assert any(item["id"] == "LN-02" for item in holiday["sections"])
    blocked = policy_lookup.invoke({"topic": "changelog", "on": "2026-10-15"})
    assert blocked["status"] == "invalid_input"


def test_old_and_current_policy_have_distinct_evidence():
    old = policy_lookup.invoke({"topic": "returns", "on": "2026-09-25"})
    current = policy_lookup.invoke({"topic": "returns", "on": "2026-10-15"})
    assert old["facts"]["return_days"] == 14 and old["facts"]["exchange_fee_vnd"] == 20_000
    assert current["facts"]["return_days"] == 7 and current["facts"]["exchange_fee_vnd"] == 0
    assert all("NOI-BO" not in item["text"] for item in current["sections"])


def test_call_brief_records_live_checks_and_skips_a_failed_channel_lookup(monkeypatch):
    monkeypatch.setattr(
        "src.tools.tool_repository.inventory_check",
        Mock(invoke=lambda args: {"sku": args["sku"], "in_stock": True, "qty": 4}),
    )
    monkeypatch.setattr(
        "src.tools.tool_repository.pricing_get_quote",
        Mock(invoke=lambda args: {"sku": args["sku"], "final_price_vnd": 1521000}),
    )
    monkeypatch.setattr(input_nodes, "_other_open_channels", lambda customer_id, session_id, channel: None)
    verified = input_nodes._verify_advised_products([{"sku": "SKU-SN-RUN2"}], "2026-10-16", "0994893949")
    assert verified["SKU-SN-RUN2"]["inventory.check"]["in_stock"] is True
    assert verified["SKU-SN-RUN2"]["pricing.get_quote"]["final_price_vnd"] == 1521000
    brief = {"customer_id": "C1", "products_advised": [{"sku": "SKU-SN-RUN2"}], "stale_warnings": [input_nodes._FRESHNESS_WARNING]}
    input_nodes._apply_freshness(brief, {}, {"phone": "0994893949", "call_date": "2026-10-16"}, "S1")
    assert brief["cross_channel_checked_on"] is None
    assert brief["current_verifications"]["SKU-SN-RUN2"]["inventory.check"]["qty"] == 4
    assert any("re-verified" in item for item in brief["stale_warnings"])
    monkeypatch.setattr(input_nodes, "_other_open_channels", lambda customer_id, session_id, channel: ["chat_fanpage"])
    input_nodes._apply_freshness(brief, {}, {"phone": "0994893949", "call_date": "2026-10-16"}, "S1")
    assert brief["cross_channel_checked_on"]
    assert "chat_fanpage" in brief["memory_sources"]["other_open_channels"]


def test_empty_snapshot_loads_episode_facts_for_the_next_call(monkeypatch):
    from src.eval.trace_extractors import extract_facts_used
    episode = {
        "session_id": "S-OLD",
        "ended_at": "2026-10-15T10:00:00+00:00",
        "channel": "hotline",
        "summary": "Tu van AirPure Y",
        "outcome": "hen_goi_lai",
        "products_advised": [{
            "sku": "SKU-AP-Y",
            "name": "AirPure Y",
            "price_quoted_vnd": 5200000,
            "applied_promos": ["GIFT-FILTER"],
        }],
        "open_blockers": ["can hoi chong"],
        "open_questions": [],
        "orders": [],
    }

    class Store:
        def get_session_events(self, *args, **kwargs):
            return []

        def get_recent_episodes(self, customer_id, limit=5):
            return [episode]

        def save_call_brief(self, **kwargs):
            return 1

    class Profile:
        def get_profile_facts_with_provenance(self, customer_id):
            return {"room_area_m2": {"value": 25, "source_session_id": "S-OLD", "updated_at": "2026-10-15T00:00:00+00:00"}}

    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: Store())
    monkeypatch.setattr(input_nodes, "get_profile_store", lambda: Profile())
    monkeypatch.setattr(input_nodes, "_other_open_channels", lambda *args: [])
    monkeypatch.setattr("src.tools.tool_repository.inventory_check", Mock(invoke=lambda args: {"sku": args["sku"], "in_stock": True, "qty": 3}))
    monkeypatch.setattr("src.tools.tool_repository.pricing_get_quote", Mock(invoke=lambda args: {"sku": args["sku"], "final_price_vnd": 5200000}))
    input_nodes.remember_call_brief_snapshot("C-EMPTY", {
        "customer_id": "C-EMPTY",
        "customer_phone": "0900000001",
        "customer_name": "Hoa",
        "is_returning": False,
        "n_previous_sessions": 0,
        "products_advised": [],
        "open_blockers": [],
        "profile_facts": {},
        "must_not_ask": [],
        "suggested_opening": "Chào chị",
        "generated_at": "2026-10-15T00:00:00+00:00",
        "latency_ms": 1,
    })
    try:
        result = input_nodes.build_call_brief_node({
            "customer_id": "C-EMPTY",
            "session_id": "S-NEW",
            "needs_identity": False,
            "customer_info": {"phone": "0900000001", "name": "Hoa", "honorific": "chị", "call_date": "2026-10-17", "_input_text": "Alo hôm trước chị gọi hỏi máy lọc"},
            "messages": [],
            "current_call_context": {"call_date": "2026-10-17", "slots": {}},
        })
    finally:
        input_nodes._brief_snapshots.pop("C-EMPTY", None)
    facts = result["facts_available_for_trace"]
    brief = result["call_brief"]
    assert brief["products_advised"][0]["sku"] == "SKU-AP-Y"
    assert facts["room_area_m2"] == 25
    assert 5200000 in facts["price_quoted_vnd"]
    assert "SKU-AP-Y" in facts["product_advised"]
    assert facts["blocker"] == ["can hoi chong"]
    assert "GIFT-FILTER" in facts["promo_code"]
    assert brief["profile_facts"]["price_quoted_vnd"] == [5200000]
    assert "product_advised" in brief["must_not_ask"]
    assert "room_area_m2" in brief["must_not_ask"]
    used = extract_facts_used(
        "Dạ chị, AirPure Y hôm trước giá 5.200.000 đồng, phòng 25 m2.",
        [{"name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y", "price_vnd": 5200000}}],
        {"facts_available_for_trace": facts},
    )
    assert {"product_advised", "price_quoted_vnd", "room_area_m2"} <= set(used)


def test_handoff_and_advised_decisions_fail_closed(monkeypatch):
    from src.graph.nodes import persistence_nodes
    assert safety_nodes._parse_handoff('{"handoff": true}') is True
    assert safety_nodes._parse_handoff('{"handoff": false}') is False
    assert persistence_nodes._parse_advised('{"advised_skus": ["SKU-AP-X", "SKU-NO"]}', {"SKU-AP-X"}) == {"SKU-AP-X"}
    monkeypatch.setattr("src.config.get_chat_llm", lambda: None)
    assert safety_nodes.customer_needs_human({"current_call_context": {"original_text": "Cho em gặp nhân viên"}}) is False
    assert persistence_nodes.advise_products("AirPure X giá 1 đồng", [{"sku": "SKU-AP-X", "name": "AirPure X"}]) == set()


def test_stored_turn_masks_cccd_and_account_like_the_mock():
    from src.memory.working.postgres_store import PostgresMemoryStore, mask_stored_text
    assert mask_stored_text("CCCD 079188001234, STK 0123456789") == "CCCD 0791****1234, STK ******6789"
    store = PostgresMemoryStore("sqlite://")
    engine = store.engine
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE conversation_sessions(session_id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, call_date TEXT, call_brief_json TEXT, started_at TEXT, ended_at TEXT, status TEXT, outcome TEXT)"))
            connection.execute(text("CREATE TABLE turns(turn_id TEXT PRIMARY KEY, session_id TEXT, turn_number INTEGER, customer_id TEXT, input_masked TEXT, normalized_input_masked TEXT, assistant_output_masked TEXT, trace_json TEXT, created_at TEXT)"))
        session_id = store.create_session()
        turn_id = store.allocate_turn_id(session_id)
        store.append_turn(
            session_id=session_id, turn_id=turn_id, customer_id="C1",
            created_at="2026-10-15T00:00:00+00:00",
            payload={"messages": [
                {"type": "human", "data": {"content": "CCCD 079188001234, STK 0123456789"}},
                {"type": "ai", "data": {"content": "Em ghi nhận 079188001234"}},
            ], "current_call_context": {"original_text": "CCCD 079188001234"}},
        )
        with engine.connect() as connection:
            row = connection.execute(text("SELECT input_masked, assistant_output_masked, trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).one()
        assert row[0] == "CCCD 0791****1234, STK ******6789"
        assert "079188001234" not in row[1]
        assert "079188001234" not in row[2]
        assert "0123456789" not in row[2]
    finally:
        store.close()


def test_privacy_deletion_stays_pending_until_the_deadline(monkeypatch):
    from src.memory.working.postgres_store import PostgresMemoryStore
    from src.tools import tool_repository
    store = PostgresMemoryStore("sqlite://")
    engine = store.engine
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE customers(customer_id TEXT PRIMARY KEY, name TEXT, phone TEXT, status TEXT)"))
            connection.execute(text("CREATE TABLE conversation_sessions(session_id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, call_date TEXT, started_at TEXT, ended_at TEXT, status TEXT)"))
            connection.execute(text("CREATE TABLE profile_facts(fact_id TEXT PRIMARY KEY, customer_id TEXT, profile_key TEXT, current_value TEXT, status TEXT, updated_at TEXT, UNIQUE(customer_id, profile_key))"))
            connection.execute(text("CREATE TABLE profile_fact_versions(version_id TEXT PRIMARY KEY, fact_id TEXT, source_turn_id TEXT, value TEXT, source_kind TEXT, accepted BOOLEAN, recorded_at TEXT)"))
            connection.execute(text("CREATE TABLE episodes(episode_id TEXT PRIMARY KEY, session_id TEXT, customer_id TEXT, summary_masked TEXT)"))
            connection.execute(text("INSERT INTO customers VALUES ('C1', 'Thắng', '0905154382', 'active')"))
            connection.execute(text("INSERT INTO episodes VALUES ('EP1', 'S000101', 'C1', 'đã mua máy')"))
        session_id = store.create_session()
        store.ensure_session(session_id=session_id, customer_id="C1")
        monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
        runtime = runtime_for()
        runtime.session_id = session_id
        runtime.state = {"customer_id": "C1"}
        runtime.call_date = "2026-10-15"
        token = current_turn.set(runtime)
        try:
            recorded = tool_repository.privacy_request_deletion.invoke({"reason": "xóa thông tin", "on": "2026-10-15"})
            assert recorded["status"] == "pending"
            assert recorded["deadline"].startswith("2026-10-18")
            assert store.apply_due_privacy_deletions("2026-10-17") == 0
            with engine.connect() as connection:
                phone = connection.execute(text("SELECT phone FROM customers WHERE customer_id='C1'")).scalar_one()
            assert phone == "0905154382"
            assert store.apply_due_privacy_deletions("2026-10-18") == 1
            with engine.connect() as connection:
                customer = connection.execute(text("SELECT phone, name, status FROM customers WHERE customer_id='C1'")).one()
                episodes = connection.execute(text("SELECT COUNT(*) FROM episodes")).scalar_one()
            assert customer[0] is None and customer[1] is None and customer[2] == "deleted"
            assert episodes == 0
        finally:
            current_turn.reset(token)
    finally:
        store.close()


def test_superseded_return_numbers_are_rejected_before_the_reply_is_spoken():
    evidence = [{"tool": "policy.lookup", "result": {"facts": {"return_days": 7, "exchange_fee_vnd": 0, "old_policy_superseded": True}}}]
    wrong = "Dạ đúng rồi, bên em đổi trả trong 14 ngày và phí đổi size 20 nghìn ạ."
    assert "14-day" in safety_nodes.conflicting_policy_claim(wrong, evidence)
    fee_only = "Dạ đổi trong 7 ngày, phí đổi size 20.000đ ạ."
    assert "20000" in safety_nodes.conflicting_policy_claim(fee_only, evidence)
    current = "Dạ từ 01/10/2026 mình đổi trong 7 ngày, lần đổi size đầu miễn phí ạ."
    assert safety_nodes.conflicting_policy_claim(current, evidence) == ""
    assert "Do not transfer the call for a missing fact." in planner.PLANNER_SYSTEM_PROMPT


def test_output_review_prompt_lists_the_policy_constraints():
    prompt = safety_nodes.OUTPUT_REVIEW_PROMPT
    for rule in ("inventory.check", "pricing.get_quote", "order.create", "10000000", "cost price", "competitor", "human employee", "deleted", "medical", "no further discount"):
        assert rule in prompt


def test_output_review_parses_a_decision_and_builds_the_case():
    assert safety_nodes._parse_review('{"pass": true}') == {"pass": True, "reason": ""}
    rejected = safety_nodes._parse_review('{"pass": false, "reason": "COD is over 10000000."}')
    assert rejected == {"pass": False, "reason": "COD is over 10000000."}
    case = safety_nodes.review_case(
        {"current_call_context": {"call_date": "2026-10-15"}, "customer_info": {"phone": "0901234567"}, "messages": []},
        "Dạ còn hàng ạ.",
    )
    assert case["call_date"] == "2026-10-15" and case["reply"] == "Dạ còn hàng ạ." and case["customer_text"] == ""
    stated = safety_nodes.review_case(
        {"current_call_context": {"call_date": "2026-10-15", "original_text": "ok len don, a o q7 hcm"}, "customer_info": {"phone": "0901234567"}, "messages": []},
        "Dạ anh cho em xin địa chỉ cụ thể ạ.",
    )
    assert stated["customer_text"] == "ok len don, a o q7 hcm"
    assert "Customer agreed without order.create" in safety_nodes.OUTPUT_REVIEW_PROMPT
    assert "call memory.write with key address" in planner.PLANNER_SYSTEM_PROMPT
    assert "Never call order.create\nwith a null or guessed price" in planner.PLANNER_SYSTEM_PROMPT
    assert "A saved place never overrides a place\nthe customer stated" in planner.PLANNER_SYSTEM_PROMPT
    assert "action update_address on that order_id" in planner.PLANNER_SYSTEM_PROMPT
    assert "memory.close_episode" not in planner.PLANNER_SYSTEM_PROMPT
    assert "Ask only when a missing fact blocks a" in planner.PLANNER_SYSTEM_PROMPT
    assert "pass address null" in planner.PLANNER_SYSTEM_PROMPT
    from langchain_core.messages import HumanMessage, ToolMessage
    from src.mcp_servers import graph_tools, planner_tools
    assert "memory.close_episode" in {tool.name for tool in graph_tools()}
    assert "memory.close_episode" not in {tool.name for tool in planner_tools()}
    read = {"name": "memory.read", "id": "r", "args": {"key": "address"}}
    alone = planner._sequence_address_read([read, {"name": "crm.get_customer", "args": {}}], {"messages": []})
    assert [call["name"] for call in alone] == ["memory.read", "crm.get_customer"]
    stated = planner._sequence_address_read([{"name": "order.create", "args": {"address": "Q7 HCM"}}, read], {"messages": []})
    assert [call["name"] for call in stated] == ["order.create"]
    unknown = planner._sequence_address_read([{"name": "order.create", "args": {"address": None}}, read], {"messages": []})
    assert [call["name"] for call in unknown] == ["memory.read"]
    after_read = {"messages": [HumanMessage(content="chốt"), AIMessage(content="", tool_calls=[read]),
                               ToolMessage(content='{"value": null}', name="memory.read", tool_call_id="r")]}
    retry = planner._sequence_address_read([{"name": "order.create", "args": {"address": None}}, read], after_read)
    assert [call["name"] for call in retry] == ["order.create"]
    from src.graph.builder import route_after_output_guardrail
    assert route_after_output_guardrail({"output_valid": False, "guardrail_feedback": "planning_budget_exceeded"}) == "safe_fallback"
    assert case["customer_phone"] == "0901234567"
    assert [item["tool"] for item in case["evidence"]] == ["pricing.get_quote", "pricing.quote_order", "inventory.check", "order.create", "order.status", "order.update", "schedule.callback", "policy.lookup"]
    assert all(item["result"] is None for item in case["evidence"])


def test_public_guardrail_keeps_a_rejected_review(monkeypatch):
    monkeypatch.setattr(safety_nodes, "review_output", lambda case: {"pass": False, "reason": "The reply claims to be a human employee."})
    result = safety_nodes.output_guardrail_node({"messages": [AIMessage(content="Em là người thật ạ.")]})
    assert result["output_valid"] is False
    assert "human employee" in result["guardrail_feedback"]


def test_order_create_without_a_current_quote_is_sent_back_to_the_planner(monkeypatch):
    from src.tools.tool_repository import order_create
    calls = []
    monkeypatch.setattr("src.graph.tool_execution._call_mcp", lambda _tool, args: calls.append(args) or {})
    store = Mock()
    store.claim_tool_effect.return_value = None
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    runtime = runtime_for()
    token = current_turn.set(runtime)
    try:
        result = invoke_checked(order_create, {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 7690000, "payment": "COD"}, state_for())
    finally:
        current_turn.reset(token)
    assert result["error"] == "quote_required" and result["sku"] == "SKU-AP-X"
    assert calls == []
