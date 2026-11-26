"""BTC ``seed_history``: validation, extraction and loading into a SQLite copy of the schema."""
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import text

from src.eval.seed_history import (insert_seed_sessions, parse_seed_history, session_facts,
                                   write_seed_memory)
from tests.target_schema import new_sqlite_store

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "eval"))
from check_dataset import inspect_dataset  # noqa: E402

ADDRESS = "12 Nguyễn Trãi, Thanh Xuân, Hà Nội"


def item(session_id, day, **extra):
    return {"session_id": session_id, "date": day, "channel": "phone",
            "summary": "Khách hỏi máy lọc không khí AirPure X, hẹn gọi lại.", "outcome": "hen_goi_lai", **extra}


@pytest.mark.parametrize("bad", [
    {"unknown": 1},
    {**item("S1", "2026-09-17"), "extra": True},
    {**item("S1", "17/09/2026")},
    {**item("S1", "2026-09-17"), "facts": [{"field": "address"}]},
])
def test_unknown_or_malformed_items_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_seed_history([bad])


def test_items_are_ordered_by_date_and_facts_fall_back_to_the_summary():
    sessions = parse_seed_history([
        item("S2", "2026-10-01"),
        item("S1", "2026-09-17", summary=f"Phòng 20m2, địa chỉ giao: {ADDRESS}", facts=[]),
    ])
    assert [s["session_id"] for s in sessions] == ["S1", "S2"]
    first = {fact["key"]: fact for fact in session_facts(sessions[0])}
    assert first["address"]["value"] == ADDRESS and first["room_area_m2"]["value"] == 20
    assert first["address"]["as_of"] == "2026-09-17"
    assert {f["key"]: f["value"] for f in session_facts(sessions[1])}["product_advised"] == "SKU-AP-X"


def test_newest_as_of_wins_and_history_keeps_both_values(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'seed.sqlite3'}")
    with store.engine.begin() as connection:
        connection.execute(text("INSERT INTO customers (customer_id, name) VALUES ('C001', 'Hoa')"))
    sessions = parse_seed_history([
        # The older session carries the newer observation: as_of decides, not the session date.
        item("S1", "2026-09-17", facts=[{"field": "budget_vnd", "value": "7000000", "as_of": "2026-10-05"},
                                         {"field": "interest_sku", "value": "SKU-AP-X"}]),
        item("S2", "2026-10-01", facts=[{"field": "budget_vnd", "value": 5000000},
                                         {"field": "note", "value": "cccd 079203001234"}]),
    ])
    numbers = iter(range(1, 10))
    with store.engine.begin() as connection:
        ids = insert_seed_sessions(connection, sessions, "C001", lambda _: f"S{next(numbers):06d}")
    write_seed_memory(store, "C001", sessions, ids)

    with store.engine.connect() as connection:
        rows = {row.profile_key: row for row in connection.execute(text(
            "SELECT profile_key, current_value, valid_until FROM profile_facts"))}
        history = [json.loads(row.value) for row in connection.execute(text(
            "SELECT v.value FROM profile_fact_versions v JOIN profile_facts f USING (fact_id) "
            "WHERE f.profile_key='budget_vnd' ORDER BY v.recorded_at"))]
        episodes = connection.execute(text(
            "SELECT session_id, generated_at, product_advised FROM episodes ORDER BY generated_at")).all()
    assert json.loads(rows["budget_vnd"].current_value) == 7000000 and history == [5000000, 7000000]
    assert rows["budget_vnd"].valid_until == "2026-11-04"
    assert json.loads(rows["product_advised"].current_value) == "SKU-AP-X"
    assert "079203001234" not in rows["note"].current_value
    assert [e.session_id for e in episodes] == ids
    assert episodes[0].generated_at.startswith("2026-09-17") and episodes[0].product_advised == "SKU-AP-X"


def test_scenario_with_seed_history_is_runnable_and_future_seeds_are_not(tmp_path):
    scenario = {"scenario_id": "S", "customer_phone": "0900000000", "customer_name": "Fixture",
                "calls": {"call_1": {"call_date": "2026-10-15", "customer_turns": ["xin chào"],
                                     "seed_history": [item("S1", "2026-09-17")]}}}
    path = tmp_path / "one.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    entry = inspect_dataset(tmp_path)[0]
    assert entry["status"] == "ready" and entry["plan"]["seed_history"][0]["session_id"] == "S1"
    scenario["calls"]["call_1"]["seed_history"][0]["date"] = "2026-10-20"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    assert inspect_dataset(tmp_path)[0]["status"] == "invalid"


def test_a_changed_fact_keeps_both_versions_and_is_flagged_as_a_conflict(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'conflict.sqlite3'}")
    with store.engine.begin() as connection:
        connection.execute(text("INSERT INTO customers (customer_id, name) VALUES ('C001', 'Hoa')"))
        connection.execute(text(
            "INSERT INTO conversation_sessions (session_id, customer_id, status) VALUES ('S000001', 'C001', 'ended')"))
    for day, value, op in (("2026-09-01", "đỏ", "set"), ("2026-09-02", "xanh", "set"),
                           ("2026-09-03", "xanh", "delete"), ("2026-09-04", "đen", "set")):
        store.save_profile_facts("C001", [{"key": "color", "value": value, "op": op}], "S000001",
                                 f"{day}T12:00:00+07:00")
    history = store.get_profile_fact_history("C001", "color")
    assert [(item["value"], item["conflict"]) for item in history] == [
        ("đỏ", False), ("xanh", True), (None, False), ("đen", False)]
    assert history[1]["previous_value"] == "đỏ"
    events = store.list_memory_events(customer_id="C001", layer="profile")
    assert sorted(event["conflict"] for event in events) == [False, False, False, True]
