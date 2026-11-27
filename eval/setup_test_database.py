"""Initialize private evaluation tables on the application's existing database.

Creates the ``sc2026_eval`` control schema and a private data schema loaded from the BTC
catalog. Existing schemas are only verified; ``public`` is never modified.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

_PUBLIC_MUTATION = re.compile(
    r'\b(?:insert\s+into|update|delete\s+from|alter\s+table|create\s+table|drop\s+table|create\s+sequence)\s+"?public"?\.',
    re.I)
_SEQUENCES = (
    ("episode_id_seq", "episodes", "episode_id", "EP"),
    ("profile_fact_id_seq", "profile_facts", "fact_id", "PF"),
    ("tool_call_id_seq", "tool_calls", "tool_call_id", "TC"),
    ("callback_id_seq", "callbacks", "callback_id", "CB"),
    ("handoff_ticket_seq", "handoff_requests", "ticket_id", "HT"),
    ("order_request_seq", "order_requests", "request_id", "RQ"),
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    args = parser.parse_args(argv)
    from src.eval.environment import ensure_local_settings
    ensure_local_settings(args.env_file)
    for name in (".env", "config.env"):
        load_dotenv(ROOT / name, override=False)
    load_dotenv(args.env_file, override=True)
    os.environ["SC2026_EVAL_ENABLED"] = "true"
    from src.eval.environment import (configure_test_environment, data_schema, reference_digest,
                                      scope_engine, verify_database)
    from src.memory.working.postgres_store import _normalized_database_url

    configure_test_environment()
    engine = create_engine(_normalized_database_url(os.environ["SC2026_EVAL_DATABASE_URL"]),
                           connect_args={"connect_timeout": 10})
    scope_engine(engine)

    @event.listens_for(engine, "before_cursor_execute")
    def reject_public_mutations(conn, cursor, statement, parameters, context, executemany):
        if _PUBLIC_MUTATION.search(statement):
            raise RuntimeError("Evaluation setup attempted to mutate public; operation refused")

    try:
        with engine.begin() as connection:
            target = data_schema()
            schemas = set(connection.execute(text(
                "SELECT nspname FROM pg_namespace WHERE nspname IN (:data_schema, 'sc2026_eval')"
            ), {"data_schema": target}).scalars())
            if "sc2026_eval" in schemas:
                verify_database(engine)
                print("Evaluation schemas already exist; no changes applied.")
                return 0
            if schemas:
                raise RuntimeError("An unmarked evaluation schema already exists; initialization refused")
            connection.exec_driver_sql(f"CREATE SCHEMA {target}")
            connection.exec_driver_sql(f"REVOKE ALL ON SCHEMA {target} FROM PUBLIC")
            ddl = (ROOT / "supabase/schema-target/20261028150000_initial_customer_service_schema.sql").read_text(encoding="utf-8")
            ddl = "\n".join(line for line in ddl.splitlines() if line.strip() not in {"BEGIN;", "COMMIT;"})
            connection.exec_driver_sql(ddl.replace("public.", f"{target}."))
            from scripts.database.import_reference_data import DATA_DIR, apply_plan, build_plan
            plan = build_plan(DATA_DIR)
            if plan.errors:
                raise RuntimeError("Reference import rejected: " + "; ".join(plan.errors))
            apply_plan(connection, plan, schema=target)
            for sequence, table, column, prefix in _SEQUENCES:
                connection.exec_driver_sql(f"CREATE SEQUENCE IF NOT EXISTS {target}.{sequence}")
                connection.execute(text(
                    f"SELECT setval('{target}.{sequence}', GREATEST(COALESCE(MAX(CAST(substring({column} from :pattern) "
                    f"AS bigint)), 0), 0) + 1, false) FROM {target}.{table}"
                ), {"pattern": f"^{prefix}([0-9]+)$"})
            control = (ROOT / "backend/src/eval/schema.sql").read_text(encoding="utf-8")
            connection.exec_driver_sql(control.replace("public.", f"{target}."))
            connection.execute(text(
                "INSERT INTO sc2026_eval.environment (environment_id, reference_sha256, data_schema) "
                "VALUES (:id, :digest, :schema)"
            ), {"id": os.environ["SC2026_EVAL_ENVIRONMENT_ID"], "digest": reference_digest(), "schema": target})
        verify_database(engine)
        print(f"Evaluation storage initialized in {target}. Public tables were not changed.")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
