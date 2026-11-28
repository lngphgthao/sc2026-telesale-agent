"""Cài đặt và khởi tạo dữ liệu cho môi trường phát triển, chạy lại nhiều lần được.

  python scripts/setup.py --check          # chỉ kiểm tra môi trường, không thay đổi gì
  python scripts/setup.py                  # khởi tạo Supabase, catalog, Qdrant, index RAG, model ASR
  python scripts/setup.py --install        # cài thêm package Python và dependency frontend trước
  python scripts/setup.py --skip-rag --skip-models

Mỗi bước kiểm tra trạng thái hiện có và bỏ qua nếu đã xong. Không xóa dữ liệu nào.
Muốn xóa và nạp lại từ đầu, xem mục "Nạp lại dữ liệu từ đầu" trong README.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
failures: list[str] = []


def step(message: str) -> None:
    print(f"\n[setup] {message}", flush=True)


def ok(message: str) -> None:
    print(f"  ok    {message}")


def warn(message: str) -> None:
    print(f"  warn  {message}")


def fail(message: str) -> None:
    failures.append(message)
    print(f"  FAIL  {message}")


def run(*command: str) -> None:
    resolved = shutil.which(command[0]) or command[0]
    subprocess.run([resolved, *command[1:]], cwd=ROOT, check=True)


def quiet(*command: str) -> bool:
    resolved = shutil.which(command[0])
    if not resolved:
        return False
    return subprocess.run([resolved, *command[1:]], cwd=ROOT, capture_output=True).returncode == 0


def check_tools() -> None:
    step("Kiểm tra phần mềm")
    if sys.version_info >= (3, 11):
        ok(f"Python {sys.version.split()[0]}")
    else:
        fail(f"Cần Python 3.11+, đang dùng {sys.version.split()[0]}")
    if sys.prefix == sys.base_prefix:
        warn("Đang chạy ngoài virtualenv. Nên tạo .venv rồi kích hoạt trước (xem README).")
    for tool in ("node", "npm", "npx", "docker"):
        if shutil.which(tool):
            ok(tool)
        else:
            fail(f"Thiếu {tool} trong PATH")
    if shutil.which("ffmpeg"):
        ok("ffmpeg")
    else:
        warn("Thiếu ffmpeg: chỉ cần khi xử lý file ghi âm")
    if shutil.which("docker"):
        if quiet("docker", "info"):
            ok("Docker đang chạy")
        else:
            fail("Docker Desktop chưa chạy (cần cho Supabase local và Qdrant)")


def check_env(check_only: bool) -> None:
    step("Kiểm tra cấu hình")
    env = ROOT / ".env"
    if env.is_file():
        ok(".env có sẵn")
    elif check_only:
        warn("Chưa có .env (chạy không --check sẽ tạo từ .env.example)")
    else:
        shutil.copyfile(ROOT / ".env.example", env)
        ok("Đã tạo .env từ .env.example")
    try:
        from vectoriis.settings import load_env_files
    except ImportError:
        fail("Chưa cài package vectoriis. Chạy: pip install -e ./apps/api (hoặc thêm --install)")
        return
    load_env_files()
    if os.getenv("DEEPSEEK_API_KEY"):
        ok("DEEPSEEK_API_KEY đã đặt")
    else:
        warn("DEEPSEEK_API_KEY trống trong .env: backend chạy được nhưng agent không gọi được LLM")


def install() -> None:
    step("Cài package Python và dependency frontend")
    run(PY, "-m", "pip", "install", "-e", "./apps/api")
    run(PY, "-m", "pip", "install", "-e", "./tools/data-generation", "-e", "./tools/evaluation")
    run("npm", "--prefix", "apps/web", "ci")


def product_count() -> int | None:
    from sqlalchemy import create_engine, text
    from vectoriis.modules.memory.working.postgres_store import default_database_url
    try:
        engine = create_engine(default_database_url())
        with engine.connect() as connection:
            if connection.execute(text("SELECT to_regclass('public.products')")).scalar_one() is None:
                return None
            return connection.execute(text("SELECT count(*) FROM public.products")).scalar_one()
    except Exception as error:  # noqa: BLE001 - chỉ báo trạng thái
        print(f"  (không kết nối được database: {type(error).__name__})")
        return None


def setup_database(check_only: bool) -> None:
    step("Supabase local: schema và catalog")
    count = product_count()
    if count is None and not check_only:
        run("npx", "supabase", "start")
        count = product_count()
    if count is None:
        fail("Chưa có schema Postgres. Chạy: npx supabase start")
        return
    if count == 0:
        if check_only:
            fail("Bảng products trống. Chạy scripts/setup.py (không --check)")
            return
        run(PY, "-X", "utf8", "scripts/database/import_reference_data.py")
        count = product_count()
    ok(f"{count} sản phẩm trong database")


def qdrant_ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/readyz", timeout=3):
            return True
    except Exception:  # noqa: BLE001
        return False


def setup_qdrant(check_only: bool) -> None:
    step("Qdrant")
    url = os.getenv("QDRANT_URL", "http://localhost:6333")
    if not qdrant_ready(url) and not check_only:
        run("docker", "compose", "up", "-d", "qdrant")
        for _ in range(30):
            if qdrant_ready(url):
                break
            time.sleep(1)
    if qdrant_ready(url):
        ok(f"Qdrant sẵn sàng tại {url}")
    else:
        fail(f"Qdrant không phản hồi tại {url}")


def setup_rag(check_only: bool) -> None:
    step("Index RAG")
    from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore
    from vectoriis.modules.knowledge.rag import index_manifest
    store = QdrantVectorStore()
    try:
        ready = index_manifest.readiness(store)["ready"]
    except Exception:  # noqa: BLE001
        ready = False
    finally:
        store.close()
    if ready:
        ok("Index RAG khớp corpus và model hiện tại")
    elif check_only:
        fail("Index RAG chưa sẵn sàng. Chạy scripts/setup.py (lần đầu tải BGE-M3 khoảng 2,3 GB)")
    else:
        run(PY, "-m", "vectoriis.modules.knowledge.rag.ingest", "--target", "all")


def setup_models(check_only: bool) -> None:
    step("Model ASR")
    models = ROOT / ".models"
    if (models / "zipformer-30m-rnnt").is_dir() and (models / "silero-vad").is_dir():
        ok("Model ASR và VAD có sẵn trong .models/")
    elif check_only:
        warn("Chưa có model ASR trong .models/ (chỉ cần khi dùng ghi âm)")
    else:
        run(PY, "scripts/setup_asr.py", "--with-vad")


def report() -> int:
    step("Kết quả")
    for message in failures:
        print(f"  FAIL  {message}")
    if failures:
        return 1
    print("  Xong. Chạy backend: python -m uvicorn vectoriis.api.app:app --port 8000")
    print("        Chạy web:     npm --prefix apps/web run dev")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="chỉ kiểm tra, không thay đổi")
    parser.add_argument("--install", action="store_true", help="cài package Python và npm trước")
    parser.add_argument("--skip-rag", action="store_true")
    parser.add_argument("--skip-models", action="store_true")
    args = parser.parse_args()

    check_tools()
    if failures:
        return report()
    if args.install and not args.check:
        install()
    check_env(args.check)
    if failures:
        return report()
    setup_database(args.check)
    if failures:
        return report()
    setup_qdrant(args.check)
    if not args.skip_rag and not failures:
        setup_rag(args.check)
    if not args.skip_models:
        setup_models(args.check)
    return report()


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
