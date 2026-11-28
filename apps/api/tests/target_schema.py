"""SQLite bản rút gọn của supabase/schema-target cho test, không gọi DB thật."""

from __future__ import annotations

from sqlalchemy import MetaData, create_engine, event, text
from sqlalchemy.engine import Engine

from vectoriis.modules.memory.working.postgres_store import PostgresMemoryStore

TARGET_SCHEMA_DDL = [
    """CREATE TABLE customers (
        customer_id TEXT PRIMARY KEY, name TEXT, honorific TEXT, status TEXT,
        phone TEXT, zalo_id TEXT UNIQUE, fb_id TEXT UNIQUE, region TEXT,
        address_line TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE conversation_sessions (
        session_id TEXT PRIMARY KEY,
        customer_id TEXT REFERENCES customers(customer_id) ON DELETE SET NULL,
        channel TEXT, call_date TEXT, status TEXT, outcome TEXT,
        call_brief_json TEXT, started_at TEXT DEFAULT CURRENT_TIMESTAMP, ended_at TEXT)""",
    """CREATE TABLE turns (
        turn_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
        turn_number INTEGER NOT NULL CHECK (turn_number > 0),
        input_masked TEXT, normalized_input_masked TEXT, assistant_output_masked TEXT,
        trace_json TEXT, ttft_ms INTEGER, total_latency_ms INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        customer_id TEXT REFERENCES customers(customer_id) ON DELETE SET NULL,
        client_retry_key TEXT,
        UNIQUE (session_id, turn_number),
        UNIQUE (session_id, client_retry_key))""",
    """CREATE TABLE tool_calls (
        tool_call_id TEXT PRIMARY KEY,
        turn_id TEXT NOT NULL REFERENCES turns(turn_id) ON DELETE CASCADE,
        tool_name TEXT NOT NULL, arguments_masked TEXT, result_masked TEXT,
        status TEXT, duration_ms INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE profile_facts (
        fact_id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
        profile_key TEXT NOT NULL, current_value TEXT, status TEXT, valid_until TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (customer_id, profile_key))""",
    """CREATE TABLE profile_fact_versions (
        version_id TEXT PRIMARY KEY,
        fact_id TEXT NOT NULL REFERENCES profile_facts(fact_id) ON DELETE CASCADE,
        source_turn_id TEXT REFERENCES turns(turn_id) ON DELETE SET NULL,
        value TEXT, source_kind TEXT, accepted BOOLEAN NOT NULL DEFAULT 0,
        recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE episodes (
        episode_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL UNIQUE REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
        customer_id TEXT REFERENCES customers(customer_id) ON DELETE SET NULL,
        summary_masked TEXT, useful_context TEXT,
        product_advised TEXT, price_quoted_vnd INTEGER, promo_code TEXT,
        generated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE orders (
        order_id TEXT PRIMARY KEY, tracking TEXT,
        customer_id TEXT NOT NULL REFERENCES customers(customer_id),
        source_session_id TEXT REFERENCES conversation_sessions(session_id) ON DELETE SET NULL,
        status TEXT, total_vnd INTEGER NOT NULL DEFAULT 0, order_date TEXT,
        payment TEXT, delivery_address TEXT, idempotency_key TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE order_items (
        order_item_id TEXT PRIMARY KEY,
        order_id TEXT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
        sku TEXT NOT NULL, variant_sku TEXT, quantity INTEGER NOT NULL,
        unit_price_vnd INTEGER NOT NULL, line_total_vnd INTEGER NOT NULL,
        product_snapshot TEXT)""",
    """CREATE TABLE callbacks (
        callback_id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL REFERENCES customers(customer_id) ON DELETE CASCADE,
        source_session_id TEXT REFERENCES conversation_sessions(session_id) ON DELETE SET NULL,
        requested_at TEXT DEFAULT CURRENT_TIMESTAMP, scheduled_at TEXT, status TEXT,
        note TEXT)""",
    """CREATE TABLE handoff_requests (
        ticket_id TEXT PRIMARY KEY,
        customer_id TEXT REFERENCES customers(customer_id) ON DELETE SET NULL,
        source_session_id TEXT REFERENCES conversation_sessions(session_id) ON DELETE SET NULL,
        brief TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE order_requests (
        request_id TEXT PRIMARY KEY,
        order_id TEXT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
        action TEXT NOT NULL, status TEXT NOT NULL, new_variant_sku TEXT,
        new_address TEXT, reason TEXT, fee_vnd INTEGER NOT NULL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE products (
        sku TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT, brand TEXT,
        list_price_vnd INTEGER, attributes TEXT NOT NULL DEFAULT '{}',
        stock INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
    """CREATE TABLE product_variants (
        variant_sku TEXT PRIMARY KEY,
        product_sku TEXT NOT NULL REFERENCES products(sku) ON DELETE CASCADE,
        size TEXT, color TEXT, price_delta_vnd INTEGER NOT NULL DEFAULT 0,
        stock INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE inventory_snapshots (
        snapshot_id TEXT PRIMARY KEY, sku TEXT, variant_sku TEXT,
        observed_on TEXT NOT NULL, quantity INTEGER NOT NULL)""",
    """CREATE TABLE order_promotions (
        order_id TEXT NOT NULL, promo_code TEXT NOT NULL, discount_vnd INTEGER NOT NULL,
        PRIMARY KEY (order_id, promo_code))""",
    """CREATE TABLE promotions (
        promo_code TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL,
        gift_sku TEXT, discount_vnd INTEGER, discount_percent NUMERIC, min_order_vnd INTEGER,
        stackable BOOLEAN NOT NULL DEFAULT 0, conditions TEXT NOT NULL DEFAULT '{}',
        starts_on TEXT, ends_on TEXT)""",
    """CREATE TABLE promotion_products (
        promo_code TEXT NOT NULL REFERENCES promotions(promo_code) ON DELETE CASCADE,
        target_type TEXT NOT NULL, target_value TEXT NOT NULL,
        PRIMARY KEY (promo_code, target_type, target_value))""",
    """CREATE TABLE policies (
        policy_id TEXT PRIMARY KEY, title TEXT NOT NULL, visibility TEXT NOT NULL)""",
    """CREATE TABLE policy_versions (
        policy_version_id TEXT PRIMARY KEY,
        policy_id TEXT NOT NULL REFERENCES policies(policy_id) ON DELETE CASCADE,
        effective_from TEXT NOT NULL, effective_to TEXT,
        UNIQUE (policy_id, effective_from))""",
]


def create_target_schema(engine_or_connection, schema: str | None = None) -> None:
    """Tạo bảng; ``schema="public"`` cho DB SQLite đã ``ATTACH ... AS public``."""
    prefix = f"CREATE TABLE {schema}." if schema else "CREATE TABLE "

    def run(connection) -> None:
        for statement in TARGET_SCHEMA_DDL:
            connection.execute(text(statement.replace("CREATE TABLE ", prefix, 1)))

    if isinstance(engine_or_connection, Engine):
        with engine_or_connection.begin() as connection:
            run(connection)
    else:
        run(engine_or_connection)


def new_sqlite_store(database_url: str, *, foreign_keys: bool = False) -> PostgresMemoryStore:
    """Store dùng file SQLite (``sqlite+pysqlite:///...``) đã có target schema.

    Mặc định tắt foreign key để test graph không cần seed khách hàng trước.
    """
    store = PostgresMemoryStore.__new__(PostgresMemoryStore)
    store.engine = create_engine(database_url)
    store.metadata = MetaData()
    if foreign_keys:
        @event.listens_for(store.engine, "connect")
        def _enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
    create_target_schema(store.engine)
    return store
