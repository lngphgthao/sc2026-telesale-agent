"""Initialize private evaluation tables on the existing Supabase database."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text, event
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    args = parser.parse_args()
    from src.eval.environment import ensure_local_settings
    ensure_local_settings(args.env_file)
    load_dotenv(ROOT / ".env", override=False)
    load_dotenv(args.env_file, override=True)
    os.environ["SC2026_EVAL_ENABLED"] = "true"
    from src.eval.environment import configure_test_environment, data_schema, reference_digest, verify_database, scope_engine
    from src.memory.working.postgres_store import _normalized_database_url
    configure_test_environment()
    engine = create_engine(_normalized_database_url(os.environ["SC2026_EVAL_DATABASE_URL"]), connect_args={"connect_timeout": 10})
    scope_engine(engine)
    @event.listens_for(engine, "before_cursor_execute")
    def reject_public_mutations(conn, cursor, statement, parameters, context, executemany):
        if re.search(r'\b(?:insert\s+into|update|delete\s+from|alter\s+table|create\s+table|drop\s+table|create\s+sequence)\s+"?public"?\.', statement, re.I):
            raise RuntimeError("Evaluation setup attempted to mutate public; operation refused")
    try:
        with engine.begin() as connection:
            target_schema = data_schema()
            schemas = set(connection.execute(text(
                "SELECT nspname FROM pg_namespace WHERE nspname IN (:data_schema, 'sc2026_eval')"
            ), {"data_schema": target_schema}).scalars())
            if "sc2026_eval" in schemas:
                verify_database(engine)
                print("Evaluation schemas already exist; no changes applied.")
                return 0
            if schemas:
                raise RuntimeError("An unmarked evaluation schema already exists; initialization refused")
            connection.exec_driver_sql(f"CREATE SCHEMA {target_schema}")
            connection.exec_driver_sql(f"REVOKE ALL ON SCHEMA {target_schema} FROM PUBLIC")
            schema = (ROOT / "supabase/schema-target/20261028150000_initial_customer_service_schema.sql").read_text(encoding="utf-8")
            schema = "\n".join(line for line in schema.splitlines() if line.strip() not in {"BEGIN;", "COMMIT;"})
            schema = schema.replace("public.", f"{target_schema}.")
            connection.exec_driver_sql(schema)
            from scripts.database.import_reference_data import apply_plan, build_plan
            plan = build_plan(ROOT / "data")
            if plan.errors:
                raise RuntimeError("Reference import rejected: " + "; ".join(plan.errors))
            apply_plan(connection, plan, schema=target_schema)
            for sequence, table, column, prefix in (
                ("episode_id_seq", "episodes", "episode_id", "EP"),
                ("profile_fact_id_seq", "profile_facts", "fact_id", "PF"),
                ("tool_call_id_seq", "tool_calls", "tool_call_id", "TC"),
                ("callback_id_seq", "callbacks", "callback_id", "CB"),
                ("handoff_ticket_seq", "handoff_requests", "ticket_id", "HT"),
                ("order_request_seq", "order_requests", "request_id", "RQ"),
            ):
                connection.exec_driver_sql(f"CREATE SEQUENCE {target_schema}.{sequence}")
                connection.execute(text(
                    f"SELECT setval('{target_schema}.{sequence}', GREATEST(COALESCE(MAX(CAST(substring({column} from :pattern) AS bigint)), 0), 0) + 1, false) FROM {target_schema}.{table}"
                ), {"pattern": f"^{prefix}([0-9]+)$"})
            admin_schema = (ROOT / "backend/src/eval/schema.sql").read_text(encoding="utf-8").replace("public.", f"{target_schema}.")
            connection.exec_driver_sql(admin_schema)
            connection.execute(text(
                "INSERT INTO sc2026_eval.environment (environment_id, reference_sha256, data_schema) VALUES (:id, :digest, :schema)"
            ), {"id": os.environ["SC2026_EVAL_ENVIRONMENT_ID"], "digest": reference_digest(), "schema": target_schema})
        verify_database(engine)
        print(f"Evaluation storage initialized in {target_schema} on the existing database. Public tables were not changed.")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
