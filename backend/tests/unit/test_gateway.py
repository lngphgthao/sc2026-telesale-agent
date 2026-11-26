"""Gateway controls: rate limit, double-send coalescing, PII labels and access-log masking."""
import logging
import threading
from types import SimpleNamespace

import pytest

from src.api.errors import ApiError
from src.api.gateway import dedup, rate_limit
from src.api.gateway.pii_tagging import AccessLogPrivacyFilter, pii_labels


@pytest.fixture(autouse=True)
def fresh_buckets():
    rate_limit.reset()
    yield
    rate_limit.reset()


def request(host="10.0.0.1"):
    return SimpleNamespace(client=SimpleNamespace(host=host))


def test_session_bucket_returns_429_with_retry_after_and_refills(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_SESSION_PER_MINUTE", "2")
    keys = [("session", "S1")]
    assert [rate_limit.retry_after(keys, now=0.0) for _ in range(2)] == [0, 0]
    assert rate_limit.retry_after(keys, now=0.0) == 30
    assert rate_limit.retry_after(keys, now=31.0) == 0
    rate_limit.reset()
    for _ in range(2):
        rate_limit.enforce(request(), session_id="S1")
    with pytest.raises(ApiError) as raised:
        rate_limit.enforce(request(), session_id="S1")
    assert raised.value.status_code == 429 and int(raised.value.headers["Retry-After"]) >= 1
    rate_limit.enforce(request(), session_id="S2")  # another customer is not affected


def test_valid_eval_token_is_never_limited_and_a_wrong_one_is(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_SESSION_PER_MINUTE", "1")
    monkeypatch.setenv("SC2026_EVAL_ENABLED", "true")
    monkeypatch.setenv("SC2026_EVAL_TOKEN", "t" * 32)
    for _ in range(5):
        rate_limit.enforce(request(), session_id="S1", eval_token="t" * 32)
    rate_limit.enforce(request(), session_id="S1", eval_token="wrong")
    with pytest.raises(ApiError):
        rate_limit.enforce(request(), session_id="S1", eval_token="wrong")


def test_concurrent_identical_requests_run_once():
    started, release, calls, results = threading.Event(), threading.Event(), [], []

    def work():
        calls.append(1)
        started.set()
        release.wait(5)
        return "reply"

    key = dedup.content_key("S1", "chốt đơn ")
    first = threading.Thread(target=lambda: results.append(dedup.run_once(key, work)))
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=lambda: results.append(dedup.run_once(dedup.content_key("S1", "chốt đơn"), work)))
    second.start()
    second.join(0.2)
    release.set()
    first.join(5)
    second.join(5)
    assert results == ["reply", "reply"] and len(calls) == 1
    # A finished turn is not cached: the same text later is a new turn.
    assert dedup.run_once(key, lambda: "again") == "again"


def test_pii_is_labelled_and_masked_in_the_access_log():
    assert pii_labels("số 0901234567, mail a@b.com") == ["email", "phone"]
    assert pii_labels("ok em") == []
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:5", "GET", "/api/customers?q=0901234567", "1.1", 200), None)
    assert AccessLogPrivacyFilter().filter(record)
    assert "0901234567" not in record.getMessage() and len(record.args) == 5
