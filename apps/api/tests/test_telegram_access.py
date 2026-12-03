"""Telegram bot access: who is served, who is told "no", and that "no" never reaches the backend.

The adapter runs against a fake Telegram and a fake backend; nothing here uses the network.
"""
import pytest

from vectoriis.integrations.telegram import adapter as tg
from vectoriis.integrations.telegram.adapter import (
    DENIED_COOLDOWN_SECONDS, DENIED_MAX_TRACKED, DENIED_TEXT, StateStore, TelegramAdapter, TelegramError, Update)

INVITE = "invite-code-0123456789"
ALLOWED, STRANGER, OTHER = 111, 222, 333


class FakeTelegram:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, chat_id, text):
        if self.fail:
            raise TelegramError("telegram_api_error_403")
        self.sent.append((chat_id, text))


class FakeBackend:
    def __init__(self):
        self.calls = []

    def post(self, path, json=None):
        self.calls.append(("POST", path))
        return _Response({"session_id": "S1", "reply": "Dạ em chào chị ạ"})

    def get(self, path):
        self.calls.append(("GET", path))
        return _Response({"status": "active"})


class _Response:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


def update(update_id, user, text, chat_type="private", chat_id=None, is_bot=False):
    return Update.model_validate({"update_id": update_id, "message": {
        "message_id": update_id, "date": 1_700_000_000, "text": text,
        "chat": {"id": user if chat_id is None else chat_id, "type": chat_type},
        "from": {"id": user, "is_bot": is_bot}}})


@pytest.fixture()
def bot(tmp_path):
    telegram, backend = FakeTelegram(), FakeBackend()
    state = StateStore(tmp_path / "state.db", bot_id=7)
    adapter = TelegramAdapter(telegram, backend, state, {ALLOWED}, INVITE, public_access=False)
    yield adapter, telegram, backend
    state.close()


def test_a_stranger_is_told_they_have_no_access_and_nothing_else_happens(bot):
    adapter, telegram, backend = bot
    adapter.dispatch(update(1, STRANGER, "Chào em, chị Lan đây"))
    assert telegram.sent == [(STRANGER, DENIED_TEXT)]
    assert backend.calls == []
    assert adapter.state.session(STRANGER) is None
    assert adapter.state.db.execute("SELECT COUNT(*) FROM tg_updates").fetchone()[0] == 0


def test_the_denial_names_no_invite_code_or_id(bot):
    assert INVITE not in DENIED_TEXT and str(ALLOWED) not in DENIED_TEXT


def test_a_wrong_invite_code_is_denied_and_does_not_join(bot):
    adapter, telegram, backend = bot
    adapter.dispatch(update(1, STRANGER, "/start not-the-code-0123456789"))
    assert telegram.sent == [(STRANGER, DENIED_TEXT)]
    assert not adapter.state.is_member(STRANGER, INVITE)


def test_the_right_invite_code_joins_and_gets_the_greeting_not_the_denial(bot):
    adapter, telegram, _ = bot
    adapter.dispatch(update(1, STRANGER, f"/start {INVITE}"))
    assert adapter.state.is_member(STRANGER, INVITE)
    assert len(telegram.sent) == 1 and telegram.sent[0][1] != DENIED_TEXT and "trợ lý AI của Vectoriis" in telegram.sent[0][1]


def test_an_allowed_user_is_served_by_the_backend(bot):
    adapter, telegram, backend = bot
    adapter.dispatch(update(1, ALLOWED, "Chào em"))
    assert telegram.sent == [(ALLOWED, "Dạ em chào chị ạ")]
    assert ("POST", "/api/sessions/S1/turns") in backend.calls


def test_a_stranger_is_told_once_per_cooldown_not_every_message(bot, monkeypatch):
    adapter, telegram, _ = bot
    clock = [1000.0]
    monkeypatch.setattr(tg.time, "monotonic", lambda: clock[0])
    for i in range(5):
        adapter.dispatch(update(i, STRANGER, "alo"))
    assert len(telegram.sent) == 1
    clock[0] += DENIED_COOLDOWN_SECONDS + 1
    adapter.dispatch(update(9, STRANGER, "alo"))
    assert len(telegram.sent) == 2


def test_the_cooldown_is_per_person(bot):
    adapter, telegram, _ = bot
    adapter.dispatch(update(1, STRANGER, "alo"))
    adapter.dispatch(update(2, OTHER, "alo"))
    assert [chat for chat, _ in telegram.sent] == [STRANGER, OTHER]


def test_a_failed_denial_does_not_stop_the_polling_loop(bot):
    adapter, telegram, _ = bot
    telegram.fail = True  # the stranger blocked the bot
    adapter.dispatch(update(1, STRANGER, "alo"))  # must not raise
    telegram.fail = False
    adapter.dispatch(update(2, ALLOWED, "Chào em"))
    assert telegram.sent == [(ALLOWED, "Dạ em chào chị ạ")]


@pytest.mark.parametrize("raw", [
    update(1, STRANGER, "alo", chat_type="group", chat_id=-100),   # groups are never answered
    update(2, STRANGER, "alo", is_bot=True),                       # other bots are never answered
    update(3, STRANGER, "alo", chat_id=999),                       # chat is not the sender's own
    Update.model_validate({"update_id": 4}),                       # not a message
])
def test_only_private_human_messages_are_ever_answered(bot, raw):
    adapter, telegram, backend = bot
    adapter.dispatch(raw)
    assert telegram.sent == [] and backend.calls == []


def test_the_tracking_table_cannot_grow_without_bound(bot, monkeypatch):
    adapter, telegram, _ = bot
    monkeypatch.setattr(tg.time, "monotonic", lambda: 1000.0)
    for user in range(1000, 1000 + DENIED_MAX_TRACKED + 50):
        adapter.dispatch(update(user, user, "alo"))
    assert len(adapter._denied_at) <= DENIED_MAX_TRACKED
    assert len(telegram.sent) == DENIED_MAX_TRACKED


def test_public_mode_serves_everyone(tmp_path):
    telegram, backend = FakeTelegram(), FakeBackend()
    state = StateStore(tmp_path / "state.db", bot_id=7)
    try:
        adapter = TelegramAdapter(telegram, backend, state, set(), "", public_access=True)
        adapter.dispatch(update(1, STRANGER, "Chào em"))
        assert telegram.sent == [(STRANGER, "Dạ em chào chị ạ")]
    finally:
        state.close()
