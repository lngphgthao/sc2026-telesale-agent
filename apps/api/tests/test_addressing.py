import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from vectoriis.agent import ack
from vectoriis.agent.addressing import stored_honorific
from vectoriis.agent.nodes.persistence_nodes import _identity_snapshot
from vectoriis.modules.commerce import repository as tool_repository

# Captured at import, before conftest blocks Engine.connect for every test.
_REAL_CONNECT = Engine.connect


@pytest.mark.parametrize("honorific", [None, "", "mình", " MÌNH ", "minh"])
def test_conversational_address_is_not_stored(honorific):
    assert stored_honorific(honorific) is None
    state = {"customer_info": {"name": "Minh", "honorific": honorific}}
    identity = _identity_snapshot(state)
    assert identity["honorific"] is None
    assert identity["name"] == "Minh"
    assert state["customer_info"]["honorific"] == honorific


@pytest.mark.parametrize("honorific", ["anh", "chị", "cô", "chú", "bác"])
def test_stated_honorific_is_preserved(honorific):
    assert stored_honorific(honorific) == honorific


def test_ack_still_addresses_customer_as_minh():
    assert ack.pick_line("Giá bao nhiêu?", "") == "Dạ, mình chờ em kiểm tra chút ạ."


@pytest.mark.parametrize("honorific,expected", [("mình", None), ("chị", "chị")])
def test_customer_registration_filters_only_stored_honorific(monkeypatch, honorific, expected):
    engine = create_engine("sqlite://")
    # In-memory SQLite only: nothing leaves the process.
    monkeypatch.setattr(engine, "connect", _REAL_CONNECT.__get__(engine))
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (customer_id TEXT PRIMARY KEY, phone TEXT, name TEXT, honorific TEXT)"))
    monkeypatch.setattr(tool_repository, "_get_crm_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "_resolve_crm_customers", lambda *a, **kw: [])
    monkeypatch.setattr(tool_repository, "_generate_customer_id", lambda connection: "C001")
    monkeypatch.setattr(tool_repository, "_columns", lambda *a: {"customer_id", "phone", "name", "honorific"})
    result = tool_repository.crm_create_customer_if_absent(phone="0901234567", name="Tuấn Kiệt", honorific=honorific)
    assert result["outcome"] == "created"
    assert result["honorific"] == expected
    with engine.connect() as connection:
        assert connection.execute(text("SELECT honorific FROM customers")).scalar_one_or_none() == expected
    engine.dispose()
