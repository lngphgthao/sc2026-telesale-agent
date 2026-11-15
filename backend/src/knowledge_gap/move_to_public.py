"""Move the existing cloud ledger to public and remove only its empty legacy schema."""
from datetime import datetime, timezone
import hashlib
import json

from dotenv import load_dotenv
from sqlalchemy import text

from .migrate import ensure_schema, schema_signature
from .postgres_store import PostgresGapStore, TABLES
from .store import ROOT, atomic_json


def snapshot(connection, schema, table_names):
    result = {}
    for logical, table in table_names.items():
        # Identifiers are fixed internal mappings, never user input.
        rows = [dict(row) for row in connection.execute(text(f'SELECT * FROM "{schema}"."{table}"')).mappings()]
        result[logical] = sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False))
    return result


def main():
    load_dotenv(ROOT / ".env")
    store = PostgresGapStore()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = ROOT / "runs/knowledge_gap" / f"before-public-move-{stamp}.json"
    with store.engine.begin() as c:
        c.execute(text("SELECT pg_advisory_xact_lock(14022026, 1)"))
        definitions = schema_signature(c)
        old_schema = c.execute(text("SELECT to_regnamespace('knowedge_gap')")).scalar()
        old_names = {logical: "knowedge_gap" if logical == "gaps" else logical for logical in TABLES}
        before = snapshot(c, "knowedge_gap" if old_schema else "public", old_names if old_schema else TABLES)
        # A durable, complete backup is required before moving any relation.
        atomic_json(backup, before)
        old_oids = {logical: c.execute(text("SELECT to_regclass(:name)::oid"),
                    {"name": f"{'knowedge_gap' if old_schema else 'public'}.{(old_names if old_schema else TABLES)[logical]}"}).scalar()
                    for logical in TABLES}
        ensure_schema(c)
        after = snapshot(c, "public", TABLES)
        if before != after:
            raise RuntimeError("Gap data differs after move; transaction rolled back")
        if schema_signature(c) != definitions:
            raise RuntimeError("Other table definitions changed; transaction rolled back")
        for logical, table in TABLES.items():
            oid = c.execute(text("SELECT to_regclass(:name)::oid"), {"name": f"public.{table}"}).scalar()
            if oid != old_oids[logical]:
                raise RuntimeError("Unexpected recreated table; transaction rolled back")
        if c.execute(text("SELECT to_regnamespace('knowedge_gap')")).scalar() is not None:
            raise RuntimeError("Legacy schema was not removed; transaction rolled back")
        security = c.execute(text("""SELECT c.relname,c.relrowsecurity,
            has_table_privilege('anon',c.oid,'SELECT') AS anon_read,
            has_table_privilege('authenticated',c.oid,'SELECT') AS authenticated_read
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relname=ANY(:tables)"""), {"tables": list(TABLES.values())}).all()
        if len(security) != len(TABLES) or any(not row[1] or row[2] or row[3] for row in security):
            raise RuntimeError("Unexpected gap access permissions; transaction rolled back")
    report = {"schema": "public", "tables": list(TABLES.values()),
              "counts": {table: len(rows) for table, rows in after.items()},
              "data_unchanged": True, "table_oids_preserved": True,
              "other_table_definitions_unchanged": True, "legacy_schema_removed": True,
              "rls_enabled_all_tables": True, "browser_roles_no_table_access": True,
              "backup": str(backup), "backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
              "at": datetime.now(timezone.utc).isoformat()}
    atomic_json(ROOT / "runs/knowledge_gap/public-move-report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    from sqlalchemy.exc import SQLAlchemyError
    try:
        main()
    except SQLAlchemyError as error:
        code = getattr(error.orig, "sqlstate", None) if hasattr(error, "orig") else None
        raise SystemExit(f"Moving gap tables failed: {type(error).__name__}; SQLSTATE={code}") from None
