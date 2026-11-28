"""Local Qwen name selector. No cloud requests and no free-form rewriting."""

from __future__ import annotations

import atexit
import json
import logging
import os
from vectoriis.paths import REPO_ROOT
from pathlib import Path
import shutil
import subprocess
from threading import RLock
import time
import urllib.error
import urllib.request


LOGGER = logging.getLogger(__name__)
MODEL_NAME = "Qwen3-0.6B-Q8_0.gguf"
DEFAULT_MODEL = REPO_ROOT / ".models" / "qwen3-0.6b" / MODEL_NAME
_lock = RLock()
_process: subprocess.Popen | None = None
_url: str | None = None
_cooldown_until = 0.0


class QwenUnavailable(RuntimeError):
    """Optional local model cannot answer within the configured budget."""


def locate_server() -> str | None:
    override = os.getenv("ASR_QWEN_SERVER", "").strip()
    if override:
        return override
    found = shutil.which("llama-server")
    if found:
        return found
    if os.name == "nt" and os.getenv("LOCALAPPDATA"):
        root = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Packages"
        for binary in root.glob("ggml.llamacpp_*/llama-server.exe"):
            if binary.is_file():
                return str(binary)
    return None


def enabled() -> bool:
    setting = os.getenv("ASR_QWEN_ENABLED", "auto").strip().lower()
    if setting in {"0", "false", "no"}:
        return False
    if setting in {"1", "true", "yes"}:
        return True
    model = Path(os.getenv("ASR_QWEN_MODEL_PATH", str(DEFAULT_MODEL))).expanduser()
    return bool(os.getenv("ASR_QWEN_URL", "").strip()) or (model.is_file() and bool(locate_server()))


def _request(url: str, payload: dict | None, timeout: float) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def _stop() -> None:
    global _process
    with _lock:
        if _process is not None and _process.poll() is None:
            _process.terminate()
        _process = None


atexit.register(_stop)


def _base_url() -> str:
    global _process, _url, _cooldown_until
    external = os.getenv("ASR_QWEN_URL", "").strip().rstrip("/")
    if external:
        if not external.startswith("http://127.0.0.1:") and not external.startswith("http://localhost:"):
            raise QwenUnavailable("ASR_QWEN_URL must be a local HTTP endpoint")
        return external
    with _lock:
        if _process is not None and _process.poll() is None and _url:
            return _url
        if time.monotonic() < _cooldown_until:
            raise QwenUnavailable("Qwen startup is in cooldown")
        model = Path(os.getenv("ASR_QWEN_MODEL_PATH", str(DEFAULT_MODEL))).expanduser().resolve()
        binary = locate_server()
        if not binary or not model.is_file() or model.stat().st_size == 0:
            raise QwenUnavailable("Qwen model or llama-server is missing")
        # Select an ephemeral loopback port per worker/CLI process.
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        command = [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
                   "-c", "2048", "--threads", "4", "--parallel", "1", "-ngl", "0",
                   "--reasoning", "off"]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        _process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=flags)
        _url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + float(os.getenv("ASR_QWEN_STARTUP_TIMEOUT", "20"))
        while time.monotonic() < deadline:
            if _process.poll() is not None:
                break
            try:
                _request(_url + "/health", None, 0.5)
                return _url
            except (OSError, ValueError):
                time.sleep(0.2)
        _stop()
        _cooldown_until = time.monotonic() + 30
        raise QwenUnavailable("llama-server did not become ready")


def choose(text: str, choices: list[str]) -> str | None:
    """Return an exact offered choice or None. Every failure leaves caller text intact."""
    global _cooldown_until
    if not choices or len(choices) > 5 or time.monotonic() < _cooldown_until:
        return None
    prompt = ("ASR sau chuẩn hóa: " + text[:450] + "\nTên có thể: " + " | ".join(choices)
              + "\nChọn đúng một tên nếu lời nói nêu rõ mẫu đó. Nếu chỉ nêu hãng, nhóm hàng,"
                " hoặc không đủ bằng chứng, trả UNKNOWN. Chỉ một dòng. /no_think")
    try:
        result = _request(_base_url() + "/v1/chat/completions", {
            "model": MODEL_NAME,
            "messages": [{"role": "system", "content": "Chỉ chọn một đáp án có sẵn hoặc UNKNOWN. Không giải thích."},
                         {"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": 40, "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }, float(os.getenv("ASR_QWEN_TIMEOUT", "3")))
        answer = result["choices"][0]["message"]["content"].strip()
        return answer if answer in choices else None
    except (OSError, ValueError, KeyError, IndexError, TypeError, QwenUnavailable) as error:
        _cooldown_until = time.monotonic() + 30
        LOGGER.warning("ASR Qwen unavailable or invalid response: %s", error)
        return None
