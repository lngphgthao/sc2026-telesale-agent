"""Bộ nhớ đệm đọc dữ liệu tham chiếu: trúng trong TTL, tải lại khi hết hạn, khóa tách biệt."""

import pytest

from src.api import read_cache


@pytest.fixture(autouse=True)
def _fresh_cache():
    read_cache.clear()
    yield
    read_cache.clear()


def _counting_loader(value):
    calls = []

    def load():
        calls.append(1)
        return value

    return load, calls


def test_hit_within_ttl_then_reload_after_expiry(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(read_cache.time, "monotonic", lambda: clock[0])
    load, calls = _counting_loader(["row"])

    assert read_cache.cached("k", load, ttl_seconds=10) == ["row"]
    clock[0] += 9
    assert read_cache.cached("k", load, ttl_seconds=10) == ["row"]
    assert len(calls) == 1

    clock[0] += 2
    read_cache.cached("k", load, ttl_seconds=10)
    assert len(calls) == 2


def test_keys_do_not_share_results():
    engine_a, engine_b = object(), object()
    assert read_cache.cached((engine_a, "products"), lambda: "a") == "a"
    assert read_cache.cached((engine_b, "products"), lambda: "b") == "b"
    assert read_cache.cached((engine_a, "policies"), lambda: "c") == "c"


def test_cache_is_cleared_when_full(monkeypatch):
    monkeypatch.setattr(read_cache, "MAX_ENTRIES", 2)
    load, calls = _counting_loader("x")
    read_cache.cached("one", load)
    read_cache.cached("two", load)
    read_cache.cached("three", load)
    read_cache.cached("one", load)
    assert len(calls) == 4
