import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from src.eval.service import _retry_dropped_connection, registered_call_identity


VIET = {"phone": "0991280845", "name": "Việt", "honorific": "anh", "channels": [], "aliases": {}}


def test_dropped_database_connection_is_retried(monkeypatch):
    monkeypatch.setattr("src.eval.service.time.sleep", lambda _seconds: None)
    attempts = {"n": 0}

    @_retry_dropped_connection
    def work():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly"))
        return "ok"

    assert work() == "ok"
    assert attempts["n"] == 2


def test_hotline_call_carries_the_declared_phone_and_name():
    channel, fields = registered_call_identity("hotline", None, VIET)
    assert channel == "hotline"
    assert fields["phone"] == "0991280845"
    assert fields["name"] == "Việt"
    assert fields["honorific"] == "anh"
    assert "zalo_id" not in fields


def test_zalo_call_without_an_id_becomes_a_phone_call():
    channel, fields = registered_call_identity("zalo_oa", None, VIET)
    assert channel == "hotline"
    assert fields["phone"] == "0991280845"
    assert fields["name"] == "Việt"
    assert "zalo_id" not in fields


def test_zalo_call_with_an_id_stays_on_zalo():
    identity = {**VIET, "channels": [{"key": "zalo_id", "value": "zalo_viet30"}],
                "aliases": {"zalo_viet30": "zalo_eval_C030_30"}}
    channel, fields = registered_call_identity("zalo_oa", "zalo_viet30", identity)
    assert channel == "zalo_oa"
    assert fields["zalo_id"] == "zalo_eval_C030_30"
    assert fields["name"] == "Việt"
    assert "phone" not in fields


def test_missing_phone_and_channel_id_is_rejected():
    with pytest.raises(HTTPException) as raised:
        registered_call_identity("zalo_oa", None, {"name": "Việt"})
    assert raised.value.status_code == 422
