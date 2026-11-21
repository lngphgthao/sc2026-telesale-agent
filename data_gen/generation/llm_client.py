from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.request

from ..config import MODEL

_last_request_at: float | None = None
_last_openai_at: float | None = None


def _wait_between_requests() -> None:
    global _last_request_at
    interval = max(0.0, float(os.getenv("GEMINI_MIN_INTERVAL_SECONDS", "2.0")))
    if _last_request_at is not None:
        remaining = interval - (time.monotonic() - _last_request_at)
        if remaining > 0:
            time.sleep(remaining)
    _last_request_at = time.monotonic()


def _retry_after_seconds(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers:
        value = headers.get("retry-after") or headers.get("Retry-After")
        try:
            if value is not None:
                return max(0.0, float(value))
        except (TypeError, ValueError):
            pass
    match = re.search(r"retry(?: after| in)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*s?", str(exc), re.IGNORECASE)
    return float(match.group(1)) if match else None


def _retry_delay(exc: Exception, attempt: int) -> float:
    delay = _retry_after_seconds(exc)
    return delay if delay is not None else min(60.0, (2.0 ** attempt) * 2.0 + random.uniform(0.0, 1.5))


def _is_retryable(exc: Exception) -> bool:
    """Retry only transient HTTP and transport failures, not invalid requests."""
    message = str(exc).casefold()
    if "per day limit exceeded" in message or "generaterequestsperday" in message:
        return False

    response = getattr(exc, "response", None)
    candidates = (
        getattr(exc, "code", None),
        getattr(response, "status_code", None),
    )
    for candidate in candidates:
        try:
            status = int(candidate)
        except (TypeError, ValueError):
            continue
        if 100 <= status <= 599:
            return status in {408, 429} or status >= 500

    status_match = re.search(r"\b([1-5]\d\d)\b", str(exc))
    if status_match:
        status = int(status_match.group(1))
        return status in {408, 429} or status >= 500

    error_type = type(exc).__name__.casefold()
    return isinstance(exc, (TimeoutError, ConnectionError, OSError)) or any(
        marker in error_type for marker in ("timeout", "network", "connect")
    )


def _offline_customer_turns(user: str) -> str:
    data = json.loads(user)
    facts = data.get("facts_established", {})
    wants_order = (data.get("expected_outcome") == "chot_don"
                   or "muốn đặt" in data.get("closing_intent", ""))
    details = ", ".join(f"{key}: {value}" for key, value in facts.items())
    turns = [
        f"Alo, em muốn trao đổi về nhu cầu này: {data.get('story_hint', '')}",
        f"Thông tin phía em là {details}." if details else "Em muốn hỏi thêm thông tin trước khi quyết định ạ.",
        "Em cần thông tin chính xác và điều kiện áp dụng giúp em nhé.",
        "Nếu cần thì em sẽ trao đổi thêm rồi phản hồi sau ạ.",
    ]
    if wants_order:
        order_details = []
        if facts.get("quantity") is not None:
            order_details.append(f"em lấy {facts['quantity']} sản phẩm")
        if facts.get("payment"):
            order_details.append(f"thanh toán bằng {facts['payment']}")
        if facts.get("requested_variant_size") is not None:
            order_details.append(f"size {facts['requested_variant_size']}")
        if facts.get("requested_variant_color"):
            order_details.append(f"màu {facts['requested_variant_color']}")
        if facts.get("customer_address_to_confirm"):
            order_details.append(
                f"giao tới địa chỉ {facts['customer_address_to_confirm']}"
            )
        if order_details:
            turns[2] = "Dạ, " + ", ".join(order_details) + "."
    expected_count = data.get("expected_customer_turns", len(turns))
    if wants_order:
        product_names = [
            product.get("name")
            for product in data.get("visible_products", [])
            if isinstance(product, dict) and product.get("name")
        ]
        if product_names:
            turns[0] = f"Em muốn mua {product_names[0]}. " + turns[0]
        turns[-1] = "Mình chốt đơn theo thông tin vừa xác nhận, lên đơn giúp mình nhé."
    while len(turns) < expected_count:
        turns.insert(-1, "Mình muốn kiểm tra thêm lựa chọn này trước khi quyết định ạ.")
    return json.dumps(turns, ensure_ascii=False)


def complete(system: str, user: str, *, seed: int, temperature: float, dry_run: bool = False,
             max_output_tokens: int = 1200, model: str | None = None) -> str:
    if dry_run:
        return _offline_customer_turns(user)
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY (or GOOGLE_API_KEY) is required unless --dry-run is used")
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError("Install the Gemini SDK with: pip install google-genai") from exc

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=120_000),
    )
    last_error = None
    attempts = 0
    for attempt in range(3):
        attempts = attempt + 1
        try:
            _wait_between_requests()
            response = client.models.generate_content(
                model=model or MODEL,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    response_mime_type="application/json",
                    seed=seed,
                ),
            )
            result = getattr(response, "text", None)
            if not result:
                reason = None
                candidates = getattr(response, "candidates", None) or []
                if candidates:
                    reason = getattr(candidates[0], "finish_reason", None)
                raise RuntimeError(f"Gemini returned an empty response ({reason})")
            return result.strip()
        except Exception as exc:
            last_error = exc
            if attempt < 2 and _is_retryable(exc):
                time.sleep(_retry_delay(exc, attempt))
                continue
            break
    raise RuntimeError(f"Gemini request failed after {attempts} attempt(s): {last_error}")


def _wait_openai() -> None:
    global _last_openai_at
    interval = max(0.0, float(os.getenv("OPENAI_MIN_INTERVAL_SECONDS", "0.2")))
    if _last_openai_at is not None:
        remaining = interval - (time.monotonic() - _last_openai_at)
        if remaining > 0:
            time.sleep(remaining)
    _last_openai_at = time.monotonic()


def complete_openai(system: str, user: str, *, seed: int, temperature: float,
                    max_output_tokens: int = 1200, model: str | None = None) -> str:
    """Viết lại lời qua Chat Completions. Eval và embedding không đi qua hàm này."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required")
    chosen = model or os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"
    base = (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    body = {
        "model": chosen,
        "temperature": temperature,
        "max_tokens": max_output_tokens,
        "seed": seed,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system + '\nTrả về JSON object {"lines": ["...", ...]} đúng số dòng.'},
            {"role": "user", "content": user},
        ],
    }
    payload_bytes = json.dumps(body).encode()
    last_error: Exception | None = None
    attempts = 0
    for attempt in range(3):
        attempts = attempt + 1
        request = urllib.request.Request(
            base + "/chat/completions",
            data=payload_bytes,
            headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            _wait_openai()
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.loads(response.read().decode())
            content = payload["choices"][0]["message"]["content"]
            if not content or not str(content).strip():
                raise RuntimeError("OpenAI returned an empty response")
            return str(content).strip()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            last_error = RuntimeError(f"HTTP {exc.code}: {detail}")
            if attempt < 2 and exc.code in {408, 429, 500, 502, 503, 504}:
                time.sleep(_retry_delay(last_error, attempt))
                continue
            break
        except Exception as exc:
            last_error = exc
            if attempt < 2 and _is_retryable(exc):
                time.sleep(_retry_delay(exc, attempt))
                continue
            break
    raise RuntimeError(f"OpenAI request failed after {attempts} attempt(s): {last_error}")
