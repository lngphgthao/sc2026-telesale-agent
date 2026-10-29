from pathlib import Path

from src.memory import ids


class _FakeConnection:
    def __init__(self, value):
        self.value = value

    def execute(self, *_args, **_kwargs):
        return self

    def scalar_one(self):
        return self.value


def test_record_id_formats_are_normalized_and_expand_past_three_digits(monkeypatch):
    values = iter((51, 301178, 4))
    monkeypatch.setattr(ids, "_next_number", lambda *_args: next(values))
    assert ids.next_customer_id(object()) == "C051"
    assert ids.next_order_id(object()) == "OD301178"
    assert ids.next_session_id(object()) == "S000004"
    monkeypatch.setattr(ids, "_next_number", lambda *_args: 1000)
    assert ids.next_customer_id(object()) == "C1000"


def test_seed_keeps_standardized_historical_session_ids():
    project_root = Path(__file__).resolve().parents[3]
    seed_text = (project_root / "data/catalog/crm_seed.json").read_text(encoding="utf-8")
    assert '"session_id": "S000001"' in seed_text
    assert '"session_id": "S000002"' in seed_text
    assert '"session_id": "S000003"' in seed_text
    assert "S-OLD-" not in seed_text


def test_id_migration_preserves_existing_records_and_seeds_from_current_maxima():
    migration = Path(__file__).resolve().parents[2] / "src/memory/migrations/003_record_id_sequences.sql"
    sql = migration.read_text(encoding="utf-8")
    assert "CREATE SEQUENCE IF NOT EXISTS" in sql
    assert "MAX(substring(customer_id" in sql
    assert "MAX(substring(order_id" in sql
    assert "MAX(substring(session_id" in sql
    assert "DROP TABLE" not in sql.upper()
    assert "TRUNCATE" not in sql.upper()


def test_standardization_migration_maps_events_and_updates_references():
    migration = (
        Path(__file__).resolve().parents[2]
        / "src/memory/migrations/004_standardize_internal_ids.sql"
    )
    sql = migration.read_text(encoding="utf-8")
    assert "event_id_migration_map" in sql
    assert "ORDER BY event_id::text" in sql
    assert "ALTER COLUMN event_id TYPE TEXT" in sql
    assert "source_event_ids_text_migration" in sql
    assert "new_event_id" in sql
    assert "DROP TABLE" not in sql.upper()
    assert "TRUNCATE" not in sql.upper()


def test_standardization_migration_replaces_redundant_keys():
    migration = (
        Path(__file__).resolve().parents[2]
        / "src/memory/migrations/004_standardize_internal_ids.sql"
    )
    sql = migration.read_text(encoding="utf-8")
    order_pk_drop = sql.index("ALTER TABLE public.order_items DROP CONSTRAINT")
    order_id_drop = sql.index("ALTER TABLE public.order_items DROP COLUMN order_item_id")
    order_pk_add = sql.index("PRIMARY KEY (order_id, line_number)")
    episode_pk_drop = sql.index("ALTER TABLE public.episodic_memory DROP CONSTRAINT")
    episode_id_drop = sql.index("ALTER TABLE public.episodic_memory DROP COLUMN episode_id")
    episode_pk_add = sql.index("PRIMARY KEY (session_id)")
    assert order_pk_drop < order_id_drop < order_pk_add
    assert episode_pk_drop < episode_id_drop < episode_pk_add
    assert "order_item_id_migration_map" in sql
    assert "episode_id_migration_map" in sql
