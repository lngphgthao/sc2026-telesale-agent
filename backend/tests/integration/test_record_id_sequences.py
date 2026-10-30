from pathlib import Path

from sqlalchemy import create_engine, text

from src.memory import ids
from tests.target_schema import create_target_schema


def test_record_ids_continue_from_current_maxima_and_expand_past_width():
    engine = create_engine("sqlite+pysqlite://")
    create_target_schema(engine)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO customers (customer_id) VALUES ('C050'), ('C999'), ('LEGACY-1')"
        ))
        connection.execute(text(
            "INSERT INTO orders (order_id, customer_id) VALUES ('OD301177', 'C050')"
        ))
        connection.execute(text(
            "INSERT INTO conversation_sessions (session_id) VALUES ('S000003'), ('SESSION-X')"
        ))
    try:
        assert ids.next_customer_id(engine) == "C1000"
        assert ids.next_order_id(engine) == "OD301178"
        assert ids.next_session_id(engine) == "S000004"
    finally:
        engine.dispose()


def test_record_ids_start_at_one_on_empty_tables():
    engine = create_engine("sqlite+pysqlite://")
    create_target_schema(engine)
    try:
        assert ids.next_customer_id(engine) == "C001"
        assert ids.next_session_id(engine) == "S000001"
    finally:
        engine.dispose()


def test_seed_keeps_standardized_historical_session_ids():
    project_root = Path(__file__).resolve().parents[3]
    seed_text = (project_root / "data/catalog/crm_seed.json").read_text(encoding="utf-8")
    assert '"session_id": "S000001"' in seed_text
    assert '"session_id": "S000002"' in seed_text
    assert '"session_id": "S000003"' in seed_text
    assert "S-OLD-" not in seed_text
