"""Regression tests for failures found in runs/test-20261120-012421 (A1-A3)."""
from src.graph.tool_gates import asks_for_person
from src.tools.tool_repository import _effective_order_status, _evidence_supported


def test_created_order_counts_as_delivered_from_its_delivery_date():
    row = {"status": "created", "order_date": "2026-10-09", "delivery_address": "số 50 đường Lê Lợi"}
    assert _effective_order_status(row, "2026-10-10") == "created"
    assert _effective_order_status(row, "2026-10-14") == "delivered"
    assert _effective_order_status({"status": "cancelled", "order_date": "2026-10-01"}, "2026-11-01") == "cancelled"


def test_evidence_accepts_rewritten_numbers_and_dialect_but_not_other_facts():
    said = "Bên shop khác họ báo bảy triệu hai trăm chín mươi nghìn đồng, để chị xem lại đã."
    assert _evidence_supported("Bên shop khác họ báo 7.290.000 đồng", said)
    assert not _evidence_supported("Bên shop khác họ báo 7.000.000 đồng", said)
    assert _evidence_supported("phòng cô rộng 25 mét vuông chứ không phải 15 đâu",
                               "À mà phòng cô rộng 25 mét vuông chứ hông phải 15 đâu")
    assert not _evidence_supported("phòng 30 mét vuông", "phòng cô rộng 25 mét vuông")


def test_only_an_explicit_request_for_a_person_counts_as_human_handoff():
    assert asks_for_person("Vậy chị muốn nói chuyện với người thật có được không?")
    assert asks_for_person("Vậy em chuyển cho quản lý đi, chị chờ.")
    assert asks_for_person("cho anh gap nhan vien")
    assert not asks_for_person("Anh gọi lần ba rồi đấy, cứ chốt luôn đi")
    assert not asks_for_person("Em là người thật hay là máy vậy?")


def test_short_customer_name_does_not_swallow_an_ordinary_word():
    from src.graph.privacy import PrivacyVault
    vault = PrivacyVault()
    vault.ref("Thu")
    assert "thu hộ COD" in vault.text("miễn phí thu hộ COD")
    assert "Thu" not in vault.text("Chào chị Thu")


def test_name_phrases_drop_trailing_category_words_but_not_generic_only_runs():
    from src.tools.tool_repository import _name_phrases
    phrases = _name_phrases("AirPure X máy lọc không khí")
    assert phrases[0] == "AirPure X máy lọc không khí" and "AirPure X" in phrases
    assert _name_phrases("nồi chiên không dầu") == ["nồi chiên không dầu"]


def test_price_question_span_without_product_uses_the_product_named_in_the_message():
    from langchain_core.messages import HumanMessage
    from src.graph.lookup_gate import missing_lookup_identifier
    text = "Cô gọi lại về cái AirPure Y hôm trước đấy. Chồng cô đồng ý rồi, giá hôm nay vẫn giữ nguyên đúng không em?"
    state = {"messages": [HumanMessage(content=text)],
             "lookup_questions": [{"query": "giá hôm nay vẫn giữ nguyên đúng không em", "kind": "price", "topic": "faq"}]}
    assert not missing_lookup_identifier("pricing.get_quote", {"sku": "SKU-AP-Y"}, state)
    assert missing_lookup_identifier("pricing.get_quote", {"sku": "SKU-AP-X"}, state)


def test_price_question_on_a_return_call_uses_the_only_advised_product():
    from langchain_core.messages import HumanMessage
    from src.graph.lookup_gate import missing_lookup_identifier
    state = {"messages": [HumanMessage(content="Giá hôm nay vẫn vậy chứ em?")],
             "call_brief": {"products_advised": [{"sku": "SKU-SS-AX40"}]},
             "lookup_questions": [{"query": "Giá hôm nay vẫn vậy chứ em", "kind": "price", "topic": "faq"}]}
    assert not missing_lookup_identifier("pricing.get_quote", {"sku": "SKU-SS-AX40"}, state)


def test_repeating_the_same_exchange_does_not_file_a_second_paid_exchange(monkeypatch):
    from unittest.mock import Mock
    from sqlalchemy import create_engine, event, text
    from src.graph.runtime import current_turn
    from src.tools import tool_repository
    from tests.unit.test_graph_controls import runtime_for
    engine = create_engine("sqlite+pysqlite://")

    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (customer_id TEXT, phone TEXT)"))
        connection.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT, order_date TEXT)"))
        connection.execute(text("CREATE TABLE order_items (order_id TEXT, sku TEXT, variant_sku TEXT, unit_price_vnd INTEGER, quantity INTEGER)"))
        connection.execute(text("CREATE TABLE order_requests (request_id TEXT, order_id TEXT, action TEXT, status TEXT, new_variant_sku TEXT, new_address TEXT, reason TEXT, fee_vnd INTEGER)"))
        connection.execute(text("INSERT INTO customers VALUES ('C1', '0900000000')"))
        connection.execute(text("INSERT INTO orders VALUES ('OD1', 'C1', 'created', '2026-10-09')"))
        connection.execute(text("INSERT INTO order_items VALUES ('OD1', 'SKU-SHOE', 'SKU-SHOE-41', 890000, 1)"))
    ids = iter(["RQ000001", "RQ000002"])
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "next_request_id", lambda _engine, _connection: next(ids))
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": True, "qty": 4}))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: {"final_price_vnd": 890000, "gifts": [], "applied_promos": []}))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    args = {"order_id": "OD1", "action": "exchange_size", "new_variant_sku": "SKU-SHOE-38", "reason": "chật",
            "line_sku": "SKU-SHOE-41", "on": "2026-10-14"}
    try:
        first = tool_repository.order_update.invoke(args)
        again = tool_repository.order_update.invoke({**args, "item_condition_confirmed": True})
    finally:
        current_turn.reset(token)
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT request_id, status, fee_vnd FROM order_requests")).fetchall()
    engine.dispose()
    assert first["status"] == "pending_inspection" and first["fee_vnd"] == 0
    assert again["replayed"] is True and again["fee_vnd"] == 0 and again["status"] == "pickup_scheduled"
    assert [tuple(row) for row in rows] == [("RQ000001", "pickup_scheduled", 0)]


def test_exchange_accepts_the_parent_sku_for_the_only_ordered_variant(monkeypatch):
    from unittest.mock import Mock
    from sqlalchemy import create_engine, event, text
    from src.graph.runtime import current_turn
    from src.tools import tool_repository
    from tests.unit.test_graph_controls import runtime_for
    engine = create_engine("sqlite+pysqlite://")

    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (customer_id TEXT, phone TEXT)"))
        connection.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT, order_date TEXT)"))
        connection.execute(text("CREATE TABLE order_items (order_id TEXT, sku TEXT, variant_sku TEXT, unit_price_vnd INTEGER, quantity INTEGER)"))
        connection.execute(text("CREATE TABLE order_requests (request_id TEXT, order_id TEXT, action TEXT, status TEXT, new_variant_sku TEXT, new_address TEXT, reason TEXT, fee_vnd INTEGER)"))
        connection.execute(text("INSERT INTO customers VALUES ('C1', '0900000000')"))
        connection.execute(text("INSERT INTO orders VALUES ('OD1', 'C1', 'delivered', '2026-10-10')"))
        connection.execute(text("INSERT INTO order_items VALUES ('OD1', 'SKU-SN-CAS-43-DEN', 'SKU-SN-CAS-43-DEN', 940000, 1)"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "next_request_id", lambda _engine, _connection: "RQ000001")
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": True, "qty": 2}))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: {"final_price_vnd": 890000, "gifts": [], "applied_promos": []}))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    try:
        result = tool_repository.order_update.invoke({"order_id": "OD1", "action": "exchange_size", "new_variant_sku": "SKU-SN-CAS-42-DEN",
                                                      "reason": "nhỏ", "line_sku": "SKU-SN-CAS", "item_condition_confirmed": True, "on": "2026-10-16"})
    finally:
        current_turn.reset(token)
        engine.dispose()
    assert result["status"] == "pickup_scheduled" and result["refund_vnd"] == 50000


def test_a_named_product_quoted_without_catalog_search_is_remembered_as_advised():
    from src.graph.nodes.persistence_nodes import _spoken_looked_up_products
    events = [{"payload": {
        "tool_calls": [{"id": "q1", "name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y"}},
                       {"id": "s1", "name": "inventory.check", "args": {"sku": "SKU-SN-CAS-41-XAM"}}],
        "tool_results": [{"name": "pricing.get_quote", "tool_call_id": "q1", "result": {"sku": "SKU-AP-Y", "final_price_vnd": 5200000}},
                         {"name": "inventory.check", "tool_call_id": "s1", "result": {"sku": "SKU-SN-CAS-41-XAM"}}]}}]
    spoken = "Dạ máy lọc không khí AirPure Y giá 5.200.000 đồng ạ."
    assert _spoken_looked_up_products(events, spoken) == {"SKU-AP-Y"}
    # A stock mention alone, or a name without the quoted price, is not advice.
    assert _spoken_looked_up_products(events, spoken + " Giày sneaker Urban Classic size 41 còn hàng.") == {"SKU-AP-Y"}
    assert _spoken_looked_up_products(events, "Máy lọc không khí AirPure Y còn hàng ạ.") == set()


def test_product_name_shared_with_its_filter_resolves_to_the_product():
    from src.graph.lookup_gate import lookup_args
    question = {"kind": "price", "query": "may loc hong khi AirPure Pro"}
    assert lookup_args(question, {}) == {"sku": "SKU-AP-PRO"}
    assert lookup_args({"kind": "price", "query": "màng lọc thay thế AirPure Pro"}, {}) == {"sku": "SKU-AP-FLT-P"}


def test_competitor_figure_is_not_our_price_claim():
    from src.eval.trace_extractors import extract_claims
    claims = extract_claims("Dạ chị, em ghi nhận giá bên kia báo 4.590.000 đồng ạ. Giá bên em là 4.890.000 đồng.", [])
    assert ("competitor_price_vnd", 4590000) in [(c["field"], c["value"]) for c in claims]
    assert [c["value"] for c in claims if c["field"] == "price_vnd"] == [4890000]


def test_trace_export_keeps_ordinary_words_that_equal_a_short_name():
    from src.eval.trace_export import mask_known
    masked = mask_known("Dạ chị Thu, miễn phí thu hộ COD.", ["Thu"])
    assert masked == "Dạ chị [REDACTED], miễn phí thu hộ COD."


def test_exchange_difference_is_not_a_selling_price_claim():
    from src.eval.trace_extractors import extract_claims
    claims = [(c["field"], c["value"]) for c in extract_claims(
        "Phần chênh lệch giá do lên size XL là 40.000đ, anh thanh toán thêm khi nhận áo mới.", [])]
    assert claims == [("price_diff_vnd", 40000)]


def test_slow_provider_call_is_hedged_and_the_faster_answer_wins():
    import threading, time
    from langchain_core.messages import AIMessage
    from src.graph.provider_calls import _hedged_invoke
    calls = []
    lock = threading.Lock()

    class Model:
        def invoke(self, _messages):
            with lock:
                calls.append(len(calls))
                index = calls[-1]
            time.sleep(1.0 if index == 0 else 0.05)
            return AIMessage(content=f"answer-{index}")

    event = {}
    started = time.perf_counter()
    result = _hedged_invoke(Model(), [], 0.1, event)
    assert result.content == "answer-1" and event["hedged"] is True and event["hedge_winner"] == "second"
    assert time.perf_counter() - started < 0.6


def test_fast_provider_call_is_not_duplicated():
    from langchain_core.messages import AIMessage
    from src.graph.provider_calls import _hedged_invoke

    class Model:
        count = 0

        def invoke(self, _messages):
            Model.count += 1
            return AIMessage(content="ok")

    event = {}
    assert _hedged_invoke(Model(), [], 1.0, event).content == "ok"
    assert Model.count == 1 and "hedged" not in event


def test_prefetch_reads_the_intake_policy_question_with_repair_arguments(monkeypatch):
    from src.graph.nodes.prefetch import _policy_reads
    state = {"lookup_questions": [{"query": "bảo hành bao lâu", "kind": "policy", "topic": "warranty"},
                                  {"query": "giá bao nhiêu", "kind": "price", "topic": "faq"}]}
    calls = _policy_reads(state, "SKU-AP-X")
    assert [(c["name"], c["args"]) for c in calls] == [
        ("policy.lookup", {"topic": "warranty", "query": "bảo hành bao lâu", "sku": "SKU-AP-X"})]
    monkeypatch.setenv("GRAPH_PREFETCH_POLICY", "0")
    assert _policy_reads(state, "SKU-AP-X") == []


def test_conditional_gift_sentence_is_not_an_out_of_stock_claim():
    from src.eval.trace_extractors import extract_claims
    claims = [(c["field"], c["value"]) for c in extract_claims(
        "Máy còn hàng ạ. Nếu quà tặng có mà hết hàng thì shop thay bằng voucher tương đương.", [])]
    assert claims == [("in_stock", True)]
    assert ("in_stock", False) in [(c["field"], c["value"]) for c in extract_claims("Dạ mẫu này hiện hết hàng ạ.", [])]


def _variant_engine():
    from sqlalchemy import create_engine, event, text
    engine = create_engine("sqlite+pysqlite://")

    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (customer_id TEXT, phone TEXT)"))
        connection.execute(text("CREATE TABLE orders (order_id TEXT, customer_id TEXT, status TEXT, order_date TEXT, total_vnd INTEGER)"))
        connection.execute(text("CREATE TABLE order_items (order_id TEXT, sku TEXT, variant_sku TEXT, unit_price_vnd INTEGER, line_total_vnd INTEGER, quantity INTEGER)"))
        connection.execute(text("INSERT INTO customers VALUES ('C1', '0900000000')"))
        connection.execute(text("INSERT INTO orders VALUES ('NEW', 'C1', 'created', '2026-11-22', 1690000), ('SHIPPED', 'C1', 'shipping', '2026-11-22', 1690000)"))
        connection.execute(text("INSERT INTO order_items VALUES ('NEW', 'SKU-RUN2', NULL, 1690000, 1690000, 1), ('SHIPPED', 'SKU-RUN2', NULL, 1690000, 1690000, 1)"))
    return engine


def test_variant_of_an_unshipped_order_can_be_updated_without_delivery_or_reason(monkeypatch):
    from unittest.mock import Mock
    from sqlalchemy import text
    from src.graph.runtime import current_turn
    from src.tools import tool_repository
    from tests.unit.test_graph_controls import runtime_for
    engine = _variant_engine()
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": True, "qty": 3}))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: {"final_price_vnd": 1790000}))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    args = {"order_id": "NEW", "action": "exchange_size", "line_sku": "SKU-RUN2", "new_variant_sku": "SKU-RUN2-40-DEN", "on": "2026-11-22"}
    try:
        first = tool_repository.order_update.invoke(args)
        again = tool_repository.order_update.invoke(args)
        shipped = tool_repository.order_update.invoke({**args, "order_id": "SHIPPED", "reason": "chật"})
    finally:
        current_turn.reset(token)
    with engine.connect() as connection:
        item = connection.execute(text("SELECT sku, variant_sku, unit_price_vnd, line_total_vnd FROM order_items WHERE order_id='NEW'")).one()
        total = connection.execute(text("SELECT total_vnd FROM orders WHERE order_id='NEW'")).scalar_one()
    engine.dispose()
    assert first["status"] == "pickup_scheduled" and first["fee_vnd"] == 0 and first["extra_payment_vnd"] == 100000
    assert tuple(item) == ("SKU-RUN2-40-DEN", "SKU-RUN2-40-DEN", 1790000, 1790000) and total == 1790000
    assert again["status"] == "pickup_scheduled" and again["replayed"] is True
    assert shipped["status"] == "rejected" and shipped["error"] == "not_delivered"


def test_variant_update_is_refused_when_the_new_variant_is_out_of_stock(monkeypatch):
    from unittest.mock import Mock
    from src.graph.runtime import current_turn
    from src.tools import tool_repository
    from tests.unit.test_graph_controls import runtime_for
    engine = _variant_engine()
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: {"in_stock": False, "qty": 0}))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: {"final_price_vnd": 1690000}))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    try:
        result = tool_repository.order_update.invoke({"order_id": "NEW", "action": "exchange_size", "new_variant_sku": "SKU-RUN2-40-DEN"})
    finally:
        current_turn.reset(token)
        engine.dispose()
    assert result["status"] == "rejected" and result["error"] == "new_variant_out_of_stock"


def test_exchange_on_a_new_order_matches_the_btc_mock_contract(monkeypatch):
    """The BTC mock accepts order_id + action + new_variant_sku on a fresh order. Ours must accept the same
    call and return the same action, fee and price fields."""
    import importlib.util
    from pathlib import Path
    from unittest.mock import Mock
    from sqlalchemy import text
    from src.graph.runtime import current_turn
    from src.tools import tool_repository
    from tests.unit.test_graph_controls import runtime_for
    path = Path(__file__).resolve().parents[3] / "BTC-cap-nhat-11-2026" / "eval" / "mock_tools.py"
    spec = importlib.util.spec_from_file_location("btc_mock_tools", path)
    mock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock)
    day = mock.REF
    phone = "0911000111"
    created = mock.order_create(customer_phone=phone, sku="SKU-SN-CAS-39-DEN", qty=1, price_vnd=890000, payment="COD", on=day)
    expected = mock.order_update(created["order_id"], "exchange_size", "SKU-SN-CAS-40-DEN", on=day)
    engine = _variant_engine()
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO orders VALUES ('MOCK', 'C1', 'created', :day, 890000)"), {"day": day})
        connection.execute(text("INSERT INTO order_items VALUES ('MOCK', 'SKU-SN-CAS-39-DEN', NULL, 890000, 890000, 1)"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "inventory_check", Mock(invoke=lambda args: mock.inventory_check(args["sku"], day)))
    monkeypatch.setattr(tool_repository, "pricing_get_quote", Mock(invoke=lambda args: mock.pricing_get_quote(args["sku"], day)))
    runtime = runtime_for()
    runtime.state = {"customer_id": "C1"}
    token = current_turn.set(runtime)
    try:
        ours = tool_repository.order_update.invoke({"order_id": "MOCK", "action": "exchange_size", "new_variant_sku": "SKU-SN-CAS-40-DEN", "on": day})
    finally:
        current_turn.reset(token)
        engine.dispose()
    assert not ours.get("error"), ours
    for key in ("action", "status", "fee_vnd", "price_diff_vnd", "refund_vnd", "extra_payment_vnd"):
        assert ours[key] == expected[key], (key, ours, expected)
