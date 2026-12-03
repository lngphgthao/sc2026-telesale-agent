"""Chạy backend, frontend và bot Telegram trực tiếp trên máy, không đóng gói app trong Docker.

Chỉ phụ thuộc Docker cho Supabase local (Postgres) và Qdrant, hai thứ nhẹ. Script tự bật chúng nếu
chưa chạy. Ctrl+C tắt cả ba tiến trình.

    python scripts/run_local.py                  # backend + frontend + telegram
    python scripts/run_local.py --no-telegram    # bỏ bot Telegram
    python scripts/run_local.py --only backend   # chỉ một phần (backend | frontend | telegram)
    python scripts/run_local.py --prod           # frontend build sản xuất (nhẹ RAM hơn `next dev`)
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web"
BACKEND_PORT = 8000
FRONTEND_PORT = 3000
IS_WINDOWS = os.name == "nt"


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex((host, port)) == 0


def wait_for(check, what: str, seconds: int) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if check():
            return True
        time.sleep(2)
    print(f"[run_local] Hết {seconds}s mà {what} chưa sẵn sàng.", flush=True)
    return False


def read_env_value(name: str) -> str:
    """Giá trị biến trong môi trường hoặc .env (không in ra, chỉ để biết có hay không)."""
    if os.environ.get(name):
        return os.environ[name].strip()
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip().strip("\"'")
    return ""


def ensure_dependencies() -> None:
    """Supabase local (cổng 54321) và Qdrant (6333) phải chạy trước backend."""
    if not port_open(54321):
        print("[run_local] Bật Supabase local (npx supabase start)...", flush=True)
        subprocess.run(["npx", "supabase", "start"], cwd=ROOT, shell=IS_WINDOWS, check=True)
    if not port_open(6333):
        print("[run_local] Bật Qdrant (docker compose up -d qdrant)...", flush=True)
        subprocess.run(["docker", "compose", "up", "-d", "qdrant"], cwd=ROOT, check=True)
        wait_for(lambda: port_open(6333), "Qdrant", 60)


def pipe(prefix: str, process: subprocess.Popen) -> None:
    for line in process.stdout:  # type: ignore[union-attr]
        print(f"[{prefix}] {line.rstrip()}", flush=True)


def start(name: str, command: list[str], env: dict[str, str] | None = None, cwd: Path = ROOT) -> subprocess.Popen:
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=IS_WINDOWS and command[0] in {"npm", "npx"},
    )
    threading.Thread(target=pipe, args=(name, process), daemon=True).start()
    return process


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if IS_WINDOWS:  # npm/next sinh tiến trình con: tắt cả cây
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        process.terminate()


def backend_ready() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{BACKEND_PORT}/health", timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=["backend", "frontend", "telegram"], help="chỉ chạy một phần")
    parser.add_argument("--no-telegram", action="store_true", help="bỏ bot Telegram")
    parser.add_argument("--prod", action="store_true", help="frontend: next build rồi next start")
    args = parser.parse_args()

    wanted = {args.only} if args.only else {"backend", "frontend", "telegram"}
    if args.no_telegram:
        wanted.discard("telegram")
    if "telegram" in wanted and not read_env_value("TELEGRAM_BOT_TOKEN"):
        print("[run_local] TELEGRAM_BOT_TOKEN chưa đặt trong .env: bỏ qua bot Telegram.", flush=True)
        wanted.discard("telegram")
    if "backend" in wanted and port_open(BACKEND_PORT):
        print(f"[run_local] Cổng {BACKEND_PORT} đang bận (backend Docker còn chạy?). Chạy `docker compose down` trước.")
        return 1
    if "frontend" in wanted and port_open(FRONTEND_PORT):
        print(f"[run_local] Cổng {FRONTEND_PORT} đang bận (frontend Docker còn chạy?). Chạy `docker compose down` trước.")
        return 1
    if "frontend" in wanted and not (WEB / "node_modules").exists():
        print("[run_local] Chưa có node_modules: chạy `npm --prefix apps/web ci` trước.")
        return 1

    if "backend" in wanted:
        ensure_dependencies()

    processes: dict[str, subprocess.Popen] = {}
    try:
        if "backend" in wanted:
            processes["backend"] = start(
                "backend",
                [sys.executable, "-m", "uvicorn", "vectoriis.api.app:app", "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
            )
            if not wait_for(backend_ready, "backend", 240):
                return 1
            print("[run_local] Backend sẵn sàng.", flush=True)
        if "frontend" in wanted:
            if args.prod:
                print("[run_local] next build (vài phút)...", flush=True)
                subprocess.run(["npm", "run", "build"], cwd=WEB, shell=IS_WINDOWS, check=True)
                command = ["npm", "run", "start"]
            else:
                command = ["npm", "run", "dev"]
            processes["frontend"] = start("frontend", command, cwd=WEB)
        if "telegram" in wanted:
            processes["telegram"] = start(
                "telegram",
                [sys.executable, "-m", "vectoriis.integrations.telegram.adapter"],
                env={"TELEGRAM_BACKEND_URL": f"http://127.0.0.1:{BACKEND_PORT}"},
            )
        if not processes:
            print("[run_local] Không có gì để chạy.")
            return 0
        print(f"[run_local] Đang chạy: {', '.join(processes)}. Web: http://localhost:{FRONTEND_PORT}. Ctrl+C để tắt.", flush=True)
        while True:
            for name, process in processes.items():
                code = process.poll()
                if code is not None:
                    print(f"[run_local] {name} đã dừng (mã {code}). Tắt các phần còn lại.", flush=True)
                    return code or 1
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[run_local] Đang tắt...", flush=True)
        return 0
    finally:
        for process in processes.values():
            stop(process)


if __name__ == "__main__":
    sys.exit(main())
