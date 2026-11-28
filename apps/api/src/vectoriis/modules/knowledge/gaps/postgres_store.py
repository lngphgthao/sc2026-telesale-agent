"""Shared Supabase gap ledger in public tables with the knowedge_gap prefix."""
from contextlib import contextmanager
from functools import lru_cache
import json
import os
import re

from sqlalchemy import create_engine, text

from .store import GapStore

SCHEMA = "public"
TABLES = {"gaps": "knowedge_gap", **{name: "knowedge_gap_" + name for name in (
    "observations", "feedback", "history", "supplements", "regression_cases")}}


@lru_cache(maxsize=2)
def gap_engine(url):
    return create_engine(url, pool_size=1, max_overflow=2, pool_pre_ping=True,
                         connect_args={"connect_timeout": 10,
                                       "options": "-c statement_timeout=15000 -c lock_timeout=10000"})


class Row(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


class Result:
    def __init__(self, result):
        self.result = result

    def __iter__(self):
        return (Row(row) for row in self.result.mappings())

    def fetchone(self):
        row = self.result.mappings().fetchone()
        return Row(row) if row is not None else None

    def fetchall(self):
        return list(self)


class Connection:
    """Bind the ledger's positional SQL and qualify its fixed table identifiers."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        sql = re.sub(r"\b(" + "|".join(TABLES) + r")\b",
                     lambda match: f'"{SCHEMA}"."{TABLES[match[0]]}"', sql)
        chunks = sql.split("?")
        if len(chunks) - 1 != len(params):
            raise ValueError("Invalid gap SQL parameter count")
        query = chunks[0] + "".join(f":p{i}" + part for i, part in enumerate(chunks[1:]))
        return Result(self.connection.execute(text(query), {f"p{i}": value for i, value in enumerate(params)}))


class PostgresGapStore(GapStore):
    def __init__(self, directory=None, policy_path=None, *, engine=None, connection=None):
        # Root paths are export destinations only; runtime data always lives in PostgreSQL.
        super().__init__(directory, policy_path)
        if engine is None and connection is None:
            from vectoriis.modules.memory.working.postgres_store import default_database_url
            engine = gap_engine(default_database_url())
        self.engine = engine
        self.connection = connection  # Optional caller-owned transaction for isolated tests.

    def exists(self):
        # Missing tables/connectivity must surface as errors, never an empty local fallback.
        return True

    @contextmanager
    def read(self):
        if self.connection is not None:
            yield Connection(self.connection)
        else:
            with self.engine.connect() as c:
                yield Connection(c)

    @contextmanager
    def transaction(self):
        # Serialize short gap mutations to preserve deduplication and stale-review checks.
        # This lock is exclusive to this feature; no business table is locked or changed.
        if self.connection is not None:
            with self.connection.begin_nested():
                self.connection.execute(text("SELECT pg_advisory_xact_lock(14022026, 1)"))
                yield Connection(self.connection)
        else:
            with self.engine.begin() as c:
                c.execute(text("SELECT pg_advisory_xact_lock(14022026, 1)"))
                yield Connection(c)

    def list(self, *, gap_id=None, include_details=True):
        with self.read() as c:
            rows = [dict(row) for row in c.execute(
                "SELECT * FROM gaps" + (" WHERE id=?" if gap_id else "") + " ORDER BY created_at,id",
                (gap_id,) if gap_id else ())]
            if not rows:
                return []
            by_id = {row["id"]: row for row in rows}
            for row in rows:
                row["review"] = json.loads(row["review"]) if row["review"] else None
                row["observations"], row["feedback"], row["history"] = [], [], []
            clause = " WHERE gap_id=?" if gap_id else ""
            params = (gap_id,) if gap_id else ()
            for item in c.execute("SELECT gap_id,payload FROM observations" + clause + " ORDER BY session_ref,turn_ref", params):
                if item["gap_id"] in by_id:
                    payload = json.loads(item["payload"])
                    by_id[item["gap_id"]]["observations"].append(payload if include_details else {"source": payload.get("source")})
            if include_details:
                for table in ("feedback", "history"):
                    for item in c.execute("SELECT * FROM " + table + clause + (" ORDER BY at" if table == "history" else ""), params):
                        if item["gap_id"] in by_id:
                            by_id[item["gap_id"]][table].append(dict(item))
            return rows

    def publish_document(self, c, include_id=None):
        # Local Markdown is an explicit export, never a prerequisite for cloud approval.
        pass

    def save_case(self, c, case):
        c.execute("INSERT INTO regression_cases VALUES (?,?) ON CONFLICT (gap_id) DO UPDATE SET payload=excluded.payload",
                  (case["gap_id"], json.dumps(case, ensure_ascii=False)))

    def regression_case(self, gap_id):
        with self.read() as c:
            row = c.execute("SELECT payload FROM regression_cases WHERE gap_id=?", (gap_id,)).fetchone()
        if row is None:
            raise ValueError("No regression case for this gap")
        return json.loads(row[0])

    def search(self, question, topic, sku=None, on=None):
        if not question or os.getenv("KNOWLEDGE_GAP_SUPPLEMENTS_ENABLED", "true").lower() != "true":
            return []
        with self.read() as c:
            rows = c.execute("""SELECT s.gap_id,s.question,s.answer,g.review FROM supplements s
                JOIN gaps g ON g.id=s.gap_id WHERE s.topic=? AND (s.sku IS NULL OR s.sku=?)
                AND g.status IN ('applied','verified') ORDER BY s.gap_id""", (topic, sku)).fetchall()
        # Reuse the existing accent-insensitive evidence threshold and SKU/date checks.
        return self.match_sections(rows, question, on)[:3]

    def match_sections(self, rows, question, on=None):
        sections = super().match_sections(rows, question, on)
        for section in sections:
            section["source"] = f"supabase:{SCHEMA}.{TABLES['supplements']}#{section['id']}"
        return sections

    def export(self, directory):
        """Export approved knowledge and test cases without becoming a second store."""
        from pathlib import Path
        from .store import atomic_text, atomic_json
        directory = Path(directory)
        lines = ["# Bổ sung kiến thức công khai đã duyệt", ""]
        for row in self.list():
            if row["status"] not in {"applied", "verified"}:
                continue
            review = row["review"]
            lines.extend([f"## [{row['id']}] {row['question']}",
                          f"Topic: {row['topic']}; SKU: {review['sku'] or '*'}", review["answer"],
                          f"Nguồn: {review['source']}; Duyệt: {review['reviewer']}; Lúc: {review['at']}", ""])
            atomic_json(directory / "regression" / f"{row['id']}.json", self.regression_case(row["id"]))
        atomic_text(directory / "bo-sung.md", "\n".join(lines))
