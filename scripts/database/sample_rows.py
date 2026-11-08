"""Sample actual rows from every non-empty table for format-rules reference."""
from __future__ import annotations
import sys, json
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
load_dotenv(PROJECT_ROOT / ".env")

from src.memory.working.postgres_store import default_database_url
from sqlalchemy import create_engine, text

engine = create_engine(default_database_url())
TABLES = ["customers", "orders", "order_items", "products", "product_variants", "conversation_sessions"]

def default_ser(o):
    import datetime, decimal, uuid
    if isinstance(o, (datetime.datetime, datetime.date)): return o.isoformat()
    if isinstance(o, decimal.Decimal): return float(o)
    if isinstance(o, uuid.UUID): return str(o)
    raise TypeError(repr(o))

with engine.connect() as conn:
    for t in TABLES:
        rows = conn.execute(text(f'SELECT * FROM public."{t}" LIMIT 3')).mappings().fetchall()
        print(f"=== {t} ===")
        for r in rows:
            print(json.dumps(dict(r), default=default_ser, ensure_ascii=True))
        print()
