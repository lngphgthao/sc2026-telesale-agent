"""The "product being discussed" follows the customer instead of sticking to last session's."""
from langchain_core.messages import AIMessage, HumanMessage

from vectoriis.agent import focus
from vectoriis.agent.nodes import prefetch

BRIEF = {"is_returning": True, "products_advised": [{"sku": "SKU-WF-CORE"}]}


def _state(text, *, turns=1, context=None, brief=BRIEF):
    messages = []
    for index in range(turns):
        messages.append(HumanMessage(content=text if index == turns - 1 else "tin trước"))
        if index < turns - 1:
            messages.append(AIMessage(content="dạ"))
    return {"messages": messages, "call_brief": brief, "current_call_context": dict(context or {})}


def test_brief_product_only_for_greeting_identity_or_pointing():
    assert focus.brief_product_applies("Chào shop")
    assert focus.brief_product_applies("Mình tên Lan, số điện thoại 0987654321")
    assert focus.brief_product_applies("cái lần trước giá sao")
    assert not focus.brief_product_applies("Mình cần tìm một đôi giày đi bộ")
    assert not focus.brief_product_applies("Giá bao nhiêu, rẻ nhất là cái nào?")
    assert not focus.brief_product_applies("Chào shop, mình cần tìm áo khoác cho chồng")


def test_first_turn_request_ignores_previous_product():
    sku, source = prefetch.target_sku(_state("Mình cần tìm một đôi giày đi bộ"), "Mình cần tìm một đôi giày đi bộ")
    assert (sku, source) == (None, None)


def test_identity_turn_still_uses_previous_product():
    text = "Mình tên Lan, số điện thoại 0987654321"
    assert prefetch.target_sku(_state(text), text) == ("SKU-WF-CORE", "brief")


def test_brief_focus_expires_on_next_message():
    context = {"interested_sku": "SKU-WF-CORE", "interested_source": "brief"}
    assert "interested_sku" not in focus.expire_brief_focus(context, "Giá bao nhiêu, rẻ nhất là cái nào?")
    assert focus.expire_brief_focus(context, "cái đó còn hàng không")["interested_sku"] == "SKU-WF-CORE"


def test_search_focus_one_many_none():
    one = {"items": [{"sku": "SKU-SN-RUN1"}]}
    many = {"items": [{"sku": "SKU-SN-RUN1"}, {"sku": "SKU-SN-RUN2"}]}
    empty = {"items": []}
    call = {"name": "catalog.search", "args": {}}
    assert focus.search_focus([call], [one]) == "SKU-SN-RUN1"
    assert focus.search_focus([call], [many]) == ""
    assert focus.search_focus([call], [empty]) == ""
    assert focus.search_focus([{"name": "pricing.get_quote", "args": {}}], [one]) is None
    variant = {"name": "catalog.search", "args": {"sku": "SKU-SN-RUN1"}}
    assert focus.search_focus([variant], [{"items": [{"sku": "SKU-SN-RUN1"}, {"sku": "SKU-SN-RUN1-42-DEN"}]}]) == "SKU-SN-RUN1"


def test_prefetch_node_replaces_stale_focus_when_customer_names_a_product(monkeypatch):
    monkeypatch.setattr(prefetch, "_run", lambda calls, state: [{"error": "x"}] * len(calls))
    state = _state("Giá Giày chạy bộ RunLite 1 bao nhiêu?", turns=2,
                   context={"interested_sku": "SKU-WF-CORE", "interested_source": "brief"})
    update = prefetch.prefetch_node(state)
    assert update["current_call_context"]["interested_sku"] == "SKU-SN-RUN1"


def test_prefetch_node_drops_stale_focus_for_unrelated_question(monkeypatch):
    monkeypatch.setattr(prefetch, "_run", lambda calls, state: [{"error": "x"}] * len(calls))
    state = _state("Giá bao nhiêu, rẻ nhất là cái nào?", turns=3,
                   context={"interested_sku": "SKU-WF-CORE", "interested_source": "brief"})
    update = prefetch.prefetch_node(state)
    assert "interested_sku" not in update.get("current_call_context", {})
    assert "prefetched_skus" not in update


def test_display_focus_prefers_state_then_single_named_product():
    assert focus.display_focus({"interested_sku": "SKU-SN-RUN1-42-DEN"}, "") == "SKU-SN-RUN1"
    assert focus.display_focus({}, "Dạ bên em có Giày chạy bộ RunLite 1 giá tốt ạ") == "SKU-SN-RUN1"
    assert focus.display_focus({}, "Dạ em chào chị ạ") is None


def test_follow_up_uses_the_product_the_assistant_just_proposed(monkeypatch):
    monkeypatch.setattr(prefetch, "_run", lambda calls, state: [{"error": "x"}] * len(calls))
    state = {"messages": [HumanMessage(content="tìm giày đi bộ"),
                          AIMessage(content="Dạ bên em có Giày chạy bộ RunLite 1 giá tốt ạ"),
                          HumanMessage(content="Giá bao nhiêu?")],
             "call_brief": BRIEF, "current_call_context": {}}
    assert prefetch.prefetch_node(state)["current_call_context"]["interested_sku"] == "SKU-SN-RUN1"


def test_no_single_proposed_product_means_no_focus():
    state = {"messages": [AIMessage(content="Dạ bên em có Giày chạy bộ RunLite 1 và Giày chạy bộ RunLite 2 Pro ạ")]}
    assert focus.last_proposed(state) is None
