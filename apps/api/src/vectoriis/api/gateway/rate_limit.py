"""Token bucket per session, customer and client IP.

The buckets live in this process. Several workers each keep their own, so a shared store is
needed before scaling out.
"""
from __future__ import annotations

import math
import os
import time
from threading import Lock

from vectoriis.api.errors import ApiError

# The Next.js proxy and the Telegram worker send every customer from one address,
# so the IP limit is a flood guard and the session limit is the per-customer one.
_DEFAULTS = {"session": 30, "customer": 60, "ip": 600}
_ENV = {"session": "RATE_LIMIT_SESSION_PER_MINUTE", "customer": "RATE_LIMIT_CUSTOMER_PER_MINUTE",
        "ip": "RATE_LIMIT_IP_PER_MINUTE"}
_MAX_BUCKETS = 10_000

_buckets: dict[tuple[str, str], tuple[float, float]] = {}
_lock = Lock()


def reset() -> None:
    with _lock:
        _buckets.clear()


def _limit(scope: str) -> int:
    return int(os.getenv(_ENV[scope], str(_DEFAULTS[scope])))


def _is_eval(token: str | None) -> bool:
    if not token:
        return False
    from fastapi import HTTPException

    from vectoriis.eval.environment import authorize
    try:
        authorize(token)
    except HTTPException:
        return False
    return True


def retry_after(keys: list[tuple[str, str]], now: float | None = None) -> int:
    """Take one token from every bucket, or none: return the seconds to wait when one is empty."""
    now = time.monotonic() if now is None else now
    with _lock:
        if len(_buckets) > _MAX_BUCKETS:
            for key in [key for key, (_, seen) in _buckets.items() if now - seen > 60]:
                del _buckets[key]
        updated, wait = {}, 0.0
        for scope, value in keys:
            capacity = _limit(scope)
            if capacity <= 0:
                continue
            tokens, seen = _buckets.get((scope, value), (float(capacity), now))
            tokens = min(float(capacity), tokens + (now - seen) * capacity / 60)
            if tokens < 1:
                wait = max(wait, (1 - tokens) * 60 / capacity)
            updated[(scope, value)] = (tokens - 1, now)
        if wait:
            return max(1, math.ceil(wait))
        _buckets.update(updated)
    return 0


def enforce(request, *, session_id: str | None = None, customer_id: str | None = None,
            eval_token: str | None = None) -> None:
    """Raise 429 with ``Retry-After``. Authorized evaluation requests are never limited."""
    if request is None or _is_eval(eval_token):
        return
    keys = []
    if session_id:
        keys.append(("session", session_id))
    if customer_id and customer_id != "anonymous":
        keys.append(("customer", customer_id))
    if request.client and request.client.host:
        keys.append(("ip", request.client.host))
    wait = retry_after(keys)
    if wait:
        raise ApiError(429, "RATE_LIMITED", "Too many requests. Retry shortly.",
                       {"retry_after_seconds": wait}, headers={"Retry-After": str(wait)})
