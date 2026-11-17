"""Kiểm chứng bridge không trộn phiên và không retry write chưa rõ kết quả."""

import json
from pathlib import Path

import httpx
import pytest

from src.services.telegram_adapter import (
    StateStore,
    TelegramAPI,
    TelegramAdapter,
    TelegramError,
    Update,
)


def test_telegram_is_preserved_at_api_graph_and_tool_boundaries():
    from typing import get_args

    from src.api.routers.graph_runner import normalize_channel
    from src.api.schemas import SessionCreateRequest
    from src.tools.tool_repository import Channel

    assert SessionCreateRequest(channel="telegram").channel == "telegram"
    assert normalize_channel("telegram") == "telegram"
    assert "telegram" in get_args(Channel)


def update(number: int = 1, user: int = 42, text: str = "Tư vấn giúp tôi", **kwargs) -> Update:
    message = {
        "message_id": number, "date": 1792108800,
        "chat": {"id": user, "type": "private"},
        "from": {"id": user}, "text": text,
    }
    message.update(kwargs)
    return Update.model_validate({"update_id": number, "message": message})


@pytest.fixture
def bridge(tmp_path: Path):
    calls = []
    sent = []

    def backend(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/api/sessions":
            return httpx.Response(201, json={"session_id": "S000001"})
        if request.url.path.endswith("/end"):
            return httpx.Response(200, json={"status": "finalized"})
        if request.method == "GET":
            return httpx.Response(200, json={"status": "active"})
        return httpx.Response(200, json={"reply": "Xin chào"})

    def telegram(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    state = StateStore(tmp_path / "telegram.db", 123)
    with httpx.Client(base_url="http://backend", transport=httpx.MockTransport(backend)) as client:
        with httpx.Client(transport=httpx.MockTransport(telegram)) as tg:
            adapter = TelegramAdapter(TelegramAPI("fake", tg), client, state, {42, 43})
            yield adapter, calls, sent
    state.close()


def test_session_channel_date_and_duplicate(bridge):
    adapter, calls, sent = bridge
    adapter.dispatch(update())
    adapter.dispatch(update())
    assert len(sent) == 1
    assert calls[0][2] == {"channel": "telegram", "call_date": "2026-10-16"}
    turn = calls[1][2]
    assert turn["turn_id"].startswith("T") and len(turn["turn_id"]) == 23
    assert "customer_id" not in turn
    assert turn["metadata"] == {"call_date": "2026-10-16", "channel": "telegram"}
    adapter.dispatch(update(2))
    assert len([c for c in calls if c[1] == "/api/sessions"]) == 1
    assert calls[-1][2]["turn_id"] != turn["turn_id"]


@pytest.mark.parametrize("event", [
    update(user=99), update(chat={"id": -100, "type": "group"}),
    update(**{"from": {"id": 42, "is_bot": True}}),
    update(chat={"id": 43, "type": "private"}),
])
def test_ignored_updates_do_not_touch_backend(bridge, event):
    adapter, calls, sent = bridge
    adapter.dispatch(event)
    assert calls == sent == []


def test_public_access_accepts_user_outside_allowlist(bridge):
    adapter, calls, sent = bridge
    adapter.public_access = True
    adapter.allowed_users = set()
    adapter.dispatch(update(user=99))
    assert len(calls) == 2
    assert len(sent) == 1
    assert adapter.state.session(99) == "S000001"
    assert adapter.state.session(42) is None


@pytest.mark.parametrize("event", [
    update(chat={"id": -100, "type": "group"}),
    update(**{"from": {"id": 42, "is_bot": True}}),
    update(chat={"id": 43, "type": "private"}),
])
def test_public_access_keeps_private_sender_checks(bridge, event):
    adapter, calls, sent = bridge
    adapter.public_access = True
    adapter.dispatch(event)
    assert calls == sent == []


def test_start_does_not_create_session_and_end_finalizes(bridge):
    adapter, calls, sent = bridge
    adapter.dispatch(update(text="/start"))
    assert calls == [] and len(sent) == 1
    adapter.dispatch(update(2))
    adapter.dispatch(update(3, text="/end"))
    assert calls[-1][1].endswith("/end")
    assert adapter.state.session(42) is None
    adapter.dispatch(update(4))
    assert len([c for c in calls if c[1] == "/api/sessions"]) == 2


def test_invite_link_admits_member_and_rotation_revokes(bridge):
    adapter, calls, sent = bridge
    adapter.invite_code = "team-code-1234567"
    adapter.dispatch(update(1, user=77, text="/start wrong-code-12345678"))
    adapter.dispatch(update(2, user=77))
    assert calls == sent == []
    adapter.dispatch(update(3, user=77, text="/start team-code-1234567"))
    assert calls == [] and len(sent) == 1
    adapter.dispatch(update(4, user=77))
    assert calls[-1][1].endswith("/turns") and len(sent) == 2
    adapter.invite_code = "rotated-code-12345"
    adapter.dispatch(update(5, user=77))
    assert len(sent) == 2


def test_uncertain_write_is_not_retried(bridge):
    adapter, _, sent = bridge
    adapter.state.set_session(42, "S000001")
    writes = []

    def unavailable(request):
        if request.method == "GET":
            return httpx.Response(200, json={"status": "active"})
        writes.append(request.url.path)
        raise httpx.ReadTimeout("secret URL must not be logged", request=request)

    with httpx.Client(base_url="http://backend", transport=httpx.MockTransport(unavailable)) as client:
        adapter.backend = client
        adapter.dispatch(update())
        adapter.dispatch(update())
    assert len(writes) == 1 and len(sent) == 1
    assert "chưa xác định" in sent[0]["text"]
    assert adapter.state.db.execute("SELECT status FROM tg_updates").fetchone()[0] == "uncertain"


def test_failed_finalize_keeps_session(bridge):
    adapter, _, _ = bridge
    adapter.state.set_session(42, "S000001")
    with httpx.Client(base_url="http://backend", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"status": "failed"})
    )) as client:
        adapter.backend = client
        adapter.dispatch(update(text="/new"))
    assert adapter.state.session(42) == "S000001"


def test_state_survives_restart_and_isolates_bots(tmp_path):
    path = tmp_path / "state.db"
    state = StateStore(path, 1)
    state.set_session(42, "S000001")
    assert state.claim(5)
    state.advance(5)
    state.close()
    state = StateStore(path, 1)
    assert state.session(42) == "S000001"
    assert state.session(43) is None
    assert state.offset() == 6 and not state.claim(5)
    state.close()
    other = StateStore(path, 2)
    assert other.session(42) is None and other.claim(5)
    other.close()


def test_unicode_chunking_and_transport_error_redacts_token():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content)["text"])
        return httpx.Response(200, json={"ok": True, "result": {}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        TelegramAPI("fake", client).send(42, "😀" * 3000)
    assert "".join(sent) == "😀" * 3000
    assert all(len(s.encode("utf-16-le")) // 2 <= 4000 for s in sent)

    def timeout(request):
        raise httpx.ReadTimeout(str(request.url), request=request)

    with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(TelegramError) as error:
            TelegramAPI("do-not-expose", client).call("getMe")
    assert "do-not-expose" not in str(error.value)
