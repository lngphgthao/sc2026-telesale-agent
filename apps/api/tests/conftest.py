import pytest

from vectoriis.agent.nodes import input_nodes


@pytest.fixture(autouse=True)
def isolate_external_services(monkeypatch):
    """The ordinary suite is offline; DB access must be explicitly mocked."""
    import socket
    from sqlalchemy.engine import Engine

    attempted = []

    def unexpected_connection(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("Unexpected external connection. Mock the repository, catalog or transport in this test.")

    monkeypatch.setattr(Engine, "connect", unexpected_connection)
    monkeypatch.setattr(socket.socket, "connect", unexpected_connection)
    monkeypatch.setattr(socket.socket, "connect_ex", unexpected_connection)
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    monkeypatch.setenv("ASR_QWEN_ENABLED", "false")
    yield
    assert not attempted, "Test attempted an external connection, even if application code caught the error."


@pytest.fixture(autouse=True)
def isolate_knowledge_gap_storage(monkeypatch, tmp_path):
    """Ordinary graph/API tests must never write gaps into the shared cloud ledger."""
    monkeypatch.setenv("KNOWLEDGE_GAP_BACKEND", "sqlite")
    monkeypatch.setenv("KNOWLEDGE_GAP_DIR", str(tmp_path / "knowledge_gap"))
    monkeypatch.setenv("KNOWLEDGE_GAP_POLICY_PATH", str(tmp_path / "knowledge_gap" / "bo-sung.md"))


@pytest.fixture(autouse=True)
def keep_local_embedding_model_out_of_tests(monkeypatch):
    """A developer's .env may enable BGE-M3; tests must not load gigabytes of weights unless they ask."""
    monkeypatch.setenv("RAG_BGE_FALLBACK", "0")
    monkeypatch.setenv("RAG_EMBEDDER", "openai")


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


@pytest.fixture(autouse=True)
def clear_promotions_cache():
    """Cache khuyến mãi cấp module không được rò dữ liệu giữa các test."""
    from vectoriis.modules.commerce import repository as tool_repository

    tool_repository.clear_promotions_cache()
    yield
    tool_repository.clear_promotions_cache()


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
def isolate_sessions_router_store(monkeypatch):
    """Router phiên không được chạm DB thật khi test đã mock graph."""
    from vectoriis.api.routers import sessions

    store = EmptyApiStore()
    monkeypatch.setattr(sessions, "get_postgres_memory_store", lambda: store)
    return store
