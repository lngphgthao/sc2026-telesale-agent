"""Regression: order delivery date, memory provenance commit, identity reuse."""

from datetime import date, datetime, timedelta
from sqlalchemy import create_engine, text
import pytest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.graph.nodes import input_nodes, persistence_nodes
from src.graph.nodes.input_nodes import normalize_input_node, resolve_identity_node
from src.tools.tool_repository import (
    compute_estimated_delivery,
    crm_get_customer,
    memory_write,
    order_create,
)
from src.tools import tool_repository


def _new_sqlite_memory_store(database_url):
    bootstrap = create_engine(database_url)
    with bootstrap.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS conversation_sessions (
                    session_id TEXT PRIMARY KEY,
                    customer_id TEXT,
                    channel TEXT NOT NULL DEFAULT 'web_chat',
                    status TEXT NOT NULL DEFAULT 'active',
                    updated_at TEXT,
                    last_activity_at TEXT
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS working_events (
                    event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL, turn_number INTEGER NOT NULL,
                    customer_id TEXT, created_at TEXT NOT NULL, payload_json TEXT NOT NULL,
                    UNIQUE(session_id, turn_id), UNIQUE(session_id, turn_number)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS episodic_memory (
                    session_id TEXT PRIMARY KEY, customer_id TEXT,
                    ended_at TEXT, summary TEXT NOT NULL, current_need TEXT,
                    outcome TEXT, handoff_reason TEXT, products_advised TEXT,
                    orders_summary TEXT, open_questions TEXT, open_blockers TEXT,
                    next_actions TEXT, turn_count INTEGER, started_at TEXT,
                    payload_json TEXT, updated_at TEXT
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS profile_facts (
                    customer_id TEXT NOT NULL, profile_key TEXT NOT NULL,
                    profile_value TEXT, source_session_id TEXT, source_event_id TEXT,
                    source_kind TEXT, confidence REAL, updated_at TEXT,
                    PRIMARY KEY(customer_id, profile_key)
                )
                """
            )
        )
    bootstrap.dispose()
    return persistence_nodes.PostgresMemoryStore(database_url)


def test_order_delivery_never_in_past_and_skips_sunday_and_holiday(monkeypatch):
    # Friday order -> Saturday delivery (>= order date, not Sunday).
    friday = "2026-10-16"
    delivery = compute_estimated_delivery(friday)
    assert delivery >= friday
    assert datetime.strptime(delivery, "%Y-%m-%d").weekday() != 6

    # Saturday order outside the inner cities -> four business days, Sunday skipped.
    saturday = "2026-10-17"
    assert compute_estimated_delivery(saturday) == "2026-10-22"
    assert compute_estimated_delivery("2026-10-15", "Hà Nội") == "2026-10-17"
    assert compute_estimated_delivery("2026-10-15", "q7 hcm") == "2026-10-17"
    assert compute_estimated_delivery("2026-10-15", "ngoại thành Hà Nội") == "2026-10-19"
    assert compute_estimated_delivery("2026-10-15", "Cần Thơ") == "2026-10-19"
    assert compute_estimated_delivery("2026-10-15", "Đà Lạt") == "2026-10-21"
    assert compute_estimated_delivery("2026-10-15", "Phú Quốc") == "2026-10-23"
    assert compute_estimated_delivery("2026-10-23", "TP.HCM") == "2026-10-27"
    assert compute_estimated_delivery("2026-10-24", "Hà Nội") == "2026-10-28"
    assert compute_estimated_delivery("2026-10-24", "Cần Thơ") == "2026-10-29"
    assert compute_estimated_delivery("2026-10-23T17:00:00+07:00", "Hà Nội") == "2026-10-28"

    # Order before 30/04 + 01/05 holidays -> next working day after 01/05.
    holiday_run = compute_estimated_delivery("2026-04-29")
    assert holiday_run >= "2026-05-02"
    assert holiday_run not in {"2026-04-30", "2026-05-01"}

    # No fixed date: default (today) must produce a future-or-today-lead date.
    today_default = compute_estimated_delivery(None)
    assert today_default >= date.today().isoformat()
    assert today_default != "2026-10-10"

    # Tool output wired to the same helper.
    engine = create_engine("sqlite+pysqlite://")
    from sqlalchemy import event
    @event.listens_for(engine, "connect")
    def attach_public(connection, _record):
        connection.execute("ATTACH DATABASE ':memory:' AS public")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE public.customers (customer_id TEXT PRIMARY KEY, full_name TEXT, preferred_name TEXT, honorific TEXT, phone TEXT, phone_verified BOOLEAN, zalo_id TEXT, fb_id TEXT, email TEXT, status TEXT, deleted_at TEXT)"))
        connection.execute(text("INSERT INTO public.customers VALUES ('C051', 'Lan', 'Lan', NULL, '0912345678', 0, NULL, NULL, NULL, 'provisional', NULL)"))
        connection.execute(text("CREATE TABLE public.orders (order_id TEXT PRIMARY KEY, customer_id TEXT, order_date DATE, status TEXT, total_amount_vnd INTEGER, currency TEXT, source_system TEXT)"))
        connection.execute(text("CREATE TABLE public.order_items (order_id TEXT, line_number INTEGER, sku TEXT, product_name_snapshot TEXT, quantity INTEGER, unit_price_vnd INTEGER, line_total_vnd INTEGER, UNIQUE(order_id, line_number))"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "new_order_id", lambda: "OD301178")
    result = order_create.invoke(
        {
            "customer_phone": "0912345678",
            "sku": "SKU-AP-Y",
            "qty": 1,
            "price_vnd": 5200000,
            "payment": "COD",
            "on": "2026-10-16",
        }
    )
    assert result["estimated_delivery"] == compute_estimated_delivery("2026-10-16")
    assert result["order_id"] == "OD301178"
    with engine.connect() as connection:
        assert connection.execute(text("SELECT customer_id FROM public.orders")).scalar_one() == "C051"
        assert connection.execute(text("SELECT sku, quantity, unit_price_vnd FROM public.order_items")).one() == ("SKU-AP-Y", 1, 5200000)
    engine.dispose()


def test_memory_write_provenance_then_commit_and_read_back(tmp_path, monkeypatch):
    store = _new_sqlite_memory_store(
        f"sqlite+pysqlite:///{tmp_path / 'memory.sqlite3'}"
    )
    monkeypatch.setattr(persistence_nodes, "_store", store)

    # 1) Tool call includes provenance_session_id from the CallBrief session.
    from src.graph.runtime import TurnRuntime, current_turn
    import time
    runtime = TurnRuntime("SESSION-1", "TURN-1", "2026-10-15", "Tên mình là An nhé", time.perf_counter_ns())
    token = current_turn.set(runtime)
    try:
        tool_result = memory_write.invoke(
            {
                "key": "customer_name",
                "value": "An",
                "evidence": "An",
                "provenance_session_id": "SESSION-1",
            }
        )
    finally:
        current_turn.reset(token)
    assert tool_result["status"] == "queued_for_session_commit"
    assert tool_result["provenance_session_id"] == "SESSION-1"

    # 2) persist_turn records the memory.write call/result pair.
    messages = [
        HumanMessage(content="Tên mình là An nhé"),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "memory.write",
                    "args": {
                        "key": "customer_name",
                        "value": "An",
                        "provenance_session_id": "SESSION-1",
                    },
                    "id": "mem-1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            name="memory.write",
            content=str(tool_result),
            tool_call_id="mem-1",
        ),
    ]
    state = {
        "messages": messages,
        "session_id": "SESSION-1",
        "turn_id": "TURN-1",
        "customer_id": "CUST-1029",
        "customer_info": {"phone": "0912345678", "name": "An"},
        "input_valid": True,
        "session_ended": True,
    }
    persistence_nodes.persist_turn_node(state)

    # 3) persist_call commits queued facts with session provenance.
    committed = {}

    class ReadableProfileStore:
        def add_profile_facts(self, customer_id, facts, session_id):
            committed["customer_id"] = customer_id
            committed["session_id"] = session_id
            committed["facts"] = facts

        def get_profile_facts(self, customer_id):
            return {
                fact["key"]: fact["value"]
                for fact in committed.get("facts", [])
                if committed.get("customer_id") == customer_id
            }

    monkeypatch.setattr(
        persistence_nodes, "get_profile_store", lambda: ReadableProfileStore()
    )
    monkeypatch.setattr(persistence_nodes, "summarize_session", lambda events: None)
    persistence_nodes.persist_call_node(state)

    # 4) Read back in a later turn/session — not just the queue message.
    assert committed["session_id"] == "SESSION-1"
    assert committed["customer_id"] == "CUST-1029"
    read_back = ReadableProfileStore().get_profile_facts("CUST-1029")
    assert read_back == {"customer_name": "An"}


def test_identity_survives_when_customer_info_rebuilt(monkeypatch):
    """Turn 4 must still resolve with phone from previous brief if info lost."""
    class FakeStore:
        def update_session_customer_id(self, *_args):
            return None

    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: FakeStore())

    def _fake_crm_invoke(payload):
        phone = payload.get("phone", "")
        if phone == "0912345678":
            return {
                "found": True,
                "customer_id": "CUST-1029",
                "name": None,
                "honorific": "Ch",
                "phone": "0912345678",
                "is_verified": True,
                "ambiguous": False,
                "error": None,
            }
        return {
            "found": False,
            "customer_id": None,
            "name": None,
            "honorific": None,
            "phone": phone,
            "is_verified": False,
            "ambiguous": False,
            "error": None,
        }

    monkeypatch.setattr(
        input_nodes,
        "crm_get_customer",
        type("FakeCrm", (), {"invoke": staticmethod(_fake_crm_invoke)})(),
    )

    # customer_info intentionally empty (simulates rebuilt dict on Turn 4);
    # phone/name only available in the previous CallBrief.
    state = {
        "messages": [HumanMessage(content="tư vấn giúp em tiếp đi")],
        "customer_id": None,
        "customer_info": {"channel": "web_chat", "_input_text": "tư vấn giúp em tiếp đi"},
        "call_brief": {
            "customer_id": "CUST-1029",
            "customer_phone": "0912345678",
            "customer_name": "An",
        },
    }
    state.update(normalize_input_node(state))
    resolved = resolve_identity_node(state)
    assert resolved["customer_id"] == "CUST-1029"
    assert resolved["customer_info"]["phone"] == "0912345678"
    assert resolved["customer_info"]["name"] == "An"
    assert resolved["needs_identity"] is False
