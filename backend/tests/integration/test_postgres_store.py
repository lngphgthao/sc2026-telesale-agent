from sqlalchemy import text

from src.memory.working.postgres_store import (
    _normalized_database_url,
    default_database_url,
)
from tests.target_schema import new_sqlite_store


def test_supabase_url_uses_psycopg2_and_requires_tls():
    url = _normalized_database_url(
        "postgresql://user:password@db.example.supabase.co:5432/postgres"
    )

    assert url.drivername == "postgresql+psycopg2"
    assert url.query["sslmode"] == "require"


def test_database_url_comes_from_supabase_or_standard_environment(monkeypatch):
    monkeypatch.delenv("SUPABASE_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://db.example/agent")
    assert default_database_url() == "postgresql://db.example/agent"

    monkeypatch.setenv("SUPABASE_DATABASE_URL", "postgresql://supabase/agent")
    assert default_database_url() == "postgresql://supabase/agent"


def test_profile_facts_are_upserted_and_versioned(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'facts.sqlite3'}")
    with store.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO conversation_sessions (session_id, customer_id) "
                "VALUES ('session-1', 'customer-1'), ('session-2', 'customer-1')"
            )
        )
    try:
        store.save_profile_facts(
            "customer-1",
            [{"key": "preferred_category", "value": {"name": "air purifier"}}],
            "session-1",
            "2026-10-09T00:00:00+00:00",
        )
        store.save_profile_facts(
            "customer-1",
            [{"key": "preferred_category", "value": "home appliance"}],
            "session-2",
            "2026-10-09T00:01:00+00:00",
        )
        store.save_profile_facts(
            "customer-1",
            [{"key": "preferred_category", "value": "home appliance"}],
            "session-2",
            "2026-10-09T00:02:00+00:00",
        )

        assert store.get_profile_facts("customer-1") == {
            "preferred_category": "home appliance"
        }
        assert store.get_profile_facts("another-customer") == {}
        with store.engine.connect() as connection:
            versions = connection.execute(
                text("SELECT COUNT(*) FROM profile_fact_versions")
            ).scalar_one()
        assert versions == 2
        kinds = [
            event["kind"]
            for event in store.list_memory_events(customer_id="customer-1", layer="profile")
        ]
        assert kinds == ["fact_superseded", "fact_set"]
    finally:
        store.close()
