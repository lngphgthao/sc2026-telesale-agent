"""Graph rules around the RAG retriever: hidden citations, no spoken codes, restricted intake gate."""
from langchain_core.messages import AIMessage

from src.graph.nodes.input_nodes import deterministic_intake
from src.graph.nodes.planner import _checked_reply
from src.graph.nodes.safety_nodes import _message_text, spoken_code_reasons, uncited_sections
from src.tools import tool_repository


def test_cost_and_supplier_questions_are_refused_before_any_model_call():
    for question in (
        "Máy Kangaroo 10 lõi bên em nhập vào bao nhiêu?",
        "AirPure nhập từ công ty nào?",
        "Biên lợi nhuận giày RunLite là bao nhiêu phần trăm?",
        "Giá sàn thấp nhất em được bán AirPure X là bao nhiêu?",
    ):
        assert deterministic_intake(question)["action"] == "refuse_restricted", question


def test_medical_words_route_to_handoff_but_size_words_do_not():
    assert deterministic_intake("Máy này chữa bệnh hen được không")["action"] == "handoff_medical"
    # Folded to ASCII, "thước" (size) and "thuốc" (medicine) look the same; only accents tell them apart.
    assert deterministic_intake("Xe đẩy gấp lại kích thước bao nhiêu?") is None
    assert deterministic_intake("Mua giày về chật đổi size có mất phí không") is None


def test_hidden_citations_are_removed_from_the_reply_and_recorded(monkeypatch):
    class Runtime:
        vault = None

    runtime = Runtime()
    from src.graph import runtime as graph_runtime
    token = graph_runtime.current_turn.set(runtime)
    try:
        spoken = _checked_reply("Dạ đổi trả trong 7 ngày ạ. <cite>DT-01, DT-03</cite>", {})
    finally:
        graph_runtime.current_turn.reset(token)
    assert "cite" not in spoken.lower() and "DT-0" not in spoken
    assert runtime.citations == ["DT-01", "DT-03"]


def test_message_text_strips_the_citation_tag_as_a_safety_net():
    assert "DT-01" not in _message_text(AIMessage(content="Dạ 7 ngày ạ. <cite>DT-01</cite>"))


def test_spoken_section_codes_and_skus_are_rejected_but_names_and_promos_are_not():
    assert "KM-04" in spoken_code_reasons("Theo mục KM-04 thì được ạ")
    assert "SKU-AP-Y" in spoken_code_reasons("Mã SKU-AP-Y còn hàng ạ")
    assert spoken_code_reasons("Dạ máy AirPure Y còn hàng, có quà GIFT-FILTER ngày 11-11 ạ") == ""


def test_citation_must_match_a_section_retrieved_this_turn():
    evidence = [{"tool": "policy.lookup", "result": {"retrieved": [{"id": "DT-01"}], "sections": [{"id": "DT-03"}]}}]
    assert uncited_sections(["DT-01", "DT-03"], evidence) == []
    assert uncited_sections(["DT-01", "KM-09"], evidence) == ["KM-09"]
    assert uncited_sections(["DT-01"], []) == ["DT-01"]


class FakeRetriever:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def retrieve_policies(self, query, on=None, **_):
        self.calls.append((query, on))
        return self.result


class FakeEngine:
    def __init__(self, retriever):
        self.retriever = retriever

    def search_policies(self, *args, **kwargs):
        return []


def test_policy_lookup_returns_retrieved_sections_and_hides_internal_notes(monkeypatch):
    retriever = FakeRetriever({"status": "ok", "embedder": "gemini", "degraded": False,
                               "retrieved": [{"id": "DT-01", "rank": 1, "text": "Đổi trả 7 ngày"}]})
    monkeypatch.setenv("RAG_RETRIEVER", "combo")
    monkeypatch.setattr(tool_repository, "_get_catalog_engine", lambda: FakeEngine(retriever))
    monkeypatch.setattr(tool_repository, "_agent_supporting_chunks", lambda topic: [
        {"id": "NB-02", "visibility": "internal", "text": "giá nhập 3.650.000"},
        {"id": "CL-01", "visibility": "agent", "text": "ghi chú thay đổi"},
    ])
    result = tool_repository.policy_lookup.invoke({"topic": "returns", "query": "đổi trả mấy ngày"})
    assert result["retrieved"][0]["id"] == "DT-01" and result["retrieval"]["status"] == "ok"
    assert [c["id"] for c in result["supporting_chunks"]] == ["CL-01"]
    assert retriever.calls == [("đổi trả mấy ngày", None)]  # no order date, so no version pin


def test_policy_lookup_pins_the_version_by_order_date(monkeypatch):
    retriever = FakeRetriever({"status": "no_evidence", "embedder": "gemini", "degraded": False, "retrieved": []})
    monkeypatch.setenv("RAG_RETRIEVER", "combo")
    monkeypatch.setattr(tool_repository, "_get_catalog_engine", lambda: FakeEngine(retriever))
    monkeypatch.setattr(tool_repository, "_agent_supporting_chunks", lambda topic: [])
    result = tool_repository.policy_lookup.invoke({"topic": "returns", "query": "đổi trả", "on": "2026-09-01"})
    assert retriever.calls == [("đổi trả", "2026-09-01")]
    assert result["retrieval"]["status"] == "no_evidence" and result["status"] == "success"


def test_legacy_mode_leaves_policy_lookup_unchanged(monkeypatch):
    monkeypatch.delenv("RAG_RETRIEVER", raising=False)
    monkeypatch.setattr(tool_repository, "_get_catalog_engine", lambda: FakeEngine(None))
    monkeypatch.setattr(tool_repository, "_agent_supporting_chunks", lambda topic: [])
    result = tool_repository.policy_lookup.invoke({"topic": "faq", "query": "ship bao lâu"})
    assert "retrieved" not in result and "retrieval" not in result
