"""Smoke-test the Docker Compose apps/web/backend connection."""

from __future__ import annotations

import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, HTTPCookieProcessor, build_opener


BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")
TIMEOUT_SECONDS = 120
opener = build_opener(HTTPCookieProcessor())


def request(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, bytes]:
    body = None
    headers = {}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    try:
        with opener.open(
            Request(url, data=body, headers=headers, method=method),
            timeout=TIMEOUT_SECONDS,
        ) as response:
            return response.status, response.read()
    except HTTPError as error:
        details = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} returned HTTP {error.code}: {details}") from error
    except URLError as error:
        raise RuntimeError(f"{method} {url} could not connect: {error.reason}") from error


def check(name: str, url: str, method: str = "GET", payload: dict | None = None) -> bytes:
    status, body = request(url, method, payload)
    if status < 200 or status >= 300:
        raise RuntimeError(f"unexpected HTTP status {status}")
    print(f"[PASS] {name}: HTTP {status}")
    return body


def main() -> int:
    global opener
    opener = build_opener(HTTPCookieProcessor())
    try:
        check("backend health", f"{BACKEND_URL}/health")
        check("backend RAG readiness", f"{BACKEND_URL}/health/ready")
        check("frontend page", FRONTEND_URL)
        session = json.loads(
            check("frontend-to-backend session", f"{FRONTEND_URL}/api/sessions", "POST", {"channel": "web_chat"})
        )
        session_id = session["session_id"]
        turn = json.loads(
            check(
                "frontend-to-backend turn",
                f"{FRONTEND_URL}/api/sessions/{session_id}/turns",
                "POST",
                {"turn_id": "docker-smoke-1", "message": "Mình muốn mua máy lọc không khí"},
            )
        )
        if not isinstance(turn.get("reply"), str):
            raise RuntimeError("turn response does not contain a string 'reply'")
        check("frontend-to-backend end session", f"{FRONTEND_URL}/api/sessions/{session_id}/end", "POST", {})
    except (RuntimeError, json.JSONDecodeError, KeyError) as error:
        print(f"[FAIL] {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
