import pytest

from src.graph.nodes import input_nodes


@pytest.fixture(autouse=True)
def prevent_unmocked_customer_registration(monkeypatch):
    """Unit tests must explicitly mock registration instead of writing to Supabase."""

    def fail_if_unmocked(**kwargs):
        raise AssertionError(
            "Unexpected CRM registration in a unit test. "
            "Mock input_nodes.crm_create_customer_if_absent explicitly."
        )

    monkeypatch.setattr(
        input_nodes,
        "crm_create_customer_if_absent",
        fail_if_unmocked,
    )


class EmptyApiStore:
    """Store rỗng cho test router: không phiên/lượt nào tồn tại, ghi là no-op."""

    def get_session(self, _session_id):
        return None

    def get_turn(self, _session_id, _turn_id):
        return None

    def update_turn_latency(self, *_args, **_kwargs):
        return None

    def list_memory_events(self, **_kwargs):
        return []


@pytest.fixture(autouse=True)
def isolate_chat_router_store(monkeypatch):
    """Router chat/calls không được chạm DB thật khi test đã mock graph."""
    from src.api.routers import calls, chat

    store = EmptyApiStore()
    monkeypatch.setattr(chat, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(calls, "get_postgres_memory_store", lambda: store)
    return store