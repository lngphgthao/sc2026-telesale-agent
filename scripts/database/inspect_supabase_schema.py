from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

from src.memory.working.postgres_store import default_database_url, describe_database_url
from sqlalchemy import create_engine, text

def inspect_db() -> str:
    db_url = default_database_url()
    target_desc = describe_database_url(db_url)
    engine = create_engine(db_url)

    lines: list[str] = []
    lines.append("# Supabase Database Schema Report")
    lines.append("")
    lines.append(f"- **Host / Target:** `{target_desc}`")
    lines.append(f"- **Generated at:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    with engine.connect() as conn:
        version = conn.execute(text("SELECT version()")).scalar()
        lines.append(f"> **Database Engine:** {version}")
        lines.append("")

        # 1. Summary of Public Tables
        tables_query = text("""
            SELECT 
                c.relname as table_name,
                c.relrowsecurity as rls_enabled,
                obj_description(c.oid, 'pg_class') as table_comment
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
            ORDER BY c.relname
        """)
        tables = conn.execute(tables_query).fetchall()

        lines.append("## 1. Tổng quan bảng (Public Schema)")
        lines.append("")
        lines.append("| STT | Tên bảng | Số dòng (Rows) | RLS | Ghi chú |")
        lines.append("|---|---|---|---|---|")

        table_details = []

        for idx, t in enumerate(tables, 1):
            t_name = t.table_name
            rls_str = "Enabled" if t.rls_enabled else "Disabled"
            comment_str = t.table_comment or "-"
            cnt = conn.execute(text(f'SELECT count(*) FROM public."{t_name}"')).scalar()
            lines.append(f"| {idx} | [`{t_name}`](#{t_name.replace('_', '-')}) | {cnt:,} | {rls_str} | {comment_str} |")

            # Collect columns
            cols_query = text("""
                SELECT 
                    a.attname as column_name,
                    format_type(a.atttypid, a.atttypmod) as data_type,
                    NOT a.attnotnull as is_nullable,
                    pg_get_expr(d.adbin, d.adrelid) as default_value,
                    col_description(a.attrelid, a.attnum) as column_comment,
                    (
                        SELECT true
                        FROM pg_constraint con
                        WHERE con.conrelid = a.attrelid
                          AND con.contype = 'p'
                          AND a.attnum = ANY(con.conkey)
                    ) as is_pk
                FROM pg_attribute a
                LEFT JOIN pg_attrdef d ON a.attrelid = d.adrelid AND a.attnum = d.adnum
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' 
                  AND c.relname = :table_name
                  AND a.attnum > 0 
                  AND NOT a.attisdropped
                ORDER BY a.attnum
            """)
            cols = conn.execute(cols_query, {"table_name": t_name}).mappings().fetchall()

            # Foreign keys
            fk_query = text("""
                SELECT
                    con.conname as fk_name,
                    string_agg(att_src.attname, ', ') as src_columns,
                    cl_tgt.relname as tgt_table,
                    string_agg(att_tgt.attname, ', ') as tgt_columns,
                    CASE con.confdeltype
                        WHEN 'a' THEN 'NO ACTION'
                        WHEN 'r' THEN 'RESTRICT'
                        WHEN 'c' THEN 'CASCADE'
                        WHEN 'n' THEN 'SET NULL'
                        WHEN 'd' THEN 'SET DEFAULT'
                    END as on_delete
                FROM pg_constraint con
                JOIN pg_class cl_src ON cl_src.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = cl_src.relnamespace
                JOIN pg_class cl_tgt ON cl_tgt.oid = con.confrelid
                JOIN unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) ON true
                JOIN pg_attribute att_src ON att_src.attrelid = cl_src.oid AND att_src.attnum = k.attnum
                JOIN unnest(con.confkey) WITH ORDINALITY AS fk(attnum, ord) ON fk.ord = k.ord
                JOIN pg_attribute att_tgt ON att_tgt.attrelid = cl_tgt.oid AND att_tgt.attnum = fk.attnum
                WHERE n.nspname = 'public' 
                  AND cl_src.relname = :table_name
                  AND con.contype = 'f'
                GROUP BY con.conname, cl_tgt.relname, con.confdeltype
                ORDER BY con.conname
            """)
            fks = conn.execute(fk_query, {"table_name": t_name}).mappings().fetchall()

            # Indexes
            idx_query = text("""
                SELECT
                    i.relname as index_name,
                    ix.indisunique as is_unique,
                    ix.indisprimary as is_primary,
                    pg_get_indexdef(ix.indexrelid) as index_def
                FROM pg_index ix
                JOIN pg_class c ON c.oid = ix.indrelid
                JOIN pg_class i ON i.oid = ix.indexrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname = :table_name
                ORDER BY ix.indisprimary DESC, i.relname
            """)
            idxs = conn.execute(idx_query, {"table_name": t_name}).mappings().fetchall()

            # Check constraints
            con_query = text("""
                SELECT
                    con.conname as con_name,
                    pg_get_constraintdef(con.oid) as con_def
                FROM pg_constraint con
                JOIN pg_class c ON c.oid = con.conrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relname = :table_name
                  AND con.contype = 'c'
                ORDER BY con.conname
            """)
            cons = conn.execute(con_query, {"table_name": t_name}).mappings().fetchall()

            table_details.append({
                "name": t_name,
                "rows": cnt,
                "rls": t.rls_enabled,
                "comment": t.table_comment,
                "columns": cols,
                "fks": fks,
                "idxs": idxs,
                "cons": cons
            })

        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("## 2. Chi tiết từng bảng")
        lines.append("")

        for td in table_details:
            t_name = td["name"]
            lines.append(f"### `{t_name}`")
            lines.append("")
            lines.append(f"- **Số bản ghi hiện tại:** `{td['rows']:,}`")
            lines.append(f"- **RLS (Row Level Security):** `{'Bật' if td['rls'] else 'Tắt'}`")
            if td["comment"]:
                lines.append(f"- **Mô tả:** {td['comment']}")
            lines.append("")
            lines.append("#### Cột (Columns)")
            lines.append("")
            lines.append("| Cột | Kiểu dữ liệu | Nullable | Khóa chính | Mặc định | Mô tả |")
            lines.append("|---|---|---|---|---|---|")
            for c in td["columns"]:
                pk_badge = "PK" if c["is_pk"] else ""
                nullable_badge = "NULL" if c["is_nullable"] else "NOT NULL"
                default_val = f"`{c['default_value']}`" if c["default_value"] else "-"
                comm = c["column_comment"] or "-"
                lines.append(f"| **`{c['column_name']}`** | `{c['data_type']}` | {nullable_badge} | {pk_badge} | {default_val} | {comm} |")

            # Foreign Keys
            if td["fks"]:
                lines.append("")
                lines.append("#### Khóa ngoại (Foreign Keys)")
                lines.append("")
                lines.append("| Tên ràng buộc | Cột tham chiếu | Bảng đích (Cột đích) | On Delete |")
                lines.append("|---|---|---|---|")
                for fk in td["fks"]:
                    lines.append(f"| `{fk['fk_name']}` | `{fk['src_columns']}` | [`{fk['tgt_table']}`](#{fk['tgt_table'].replace('_', '-')}) (`{fk['tgt_columns']}`) | `{fk['on_delete']}` |")

            # Check Constraints
            if td["cons"]:
                lines.append("")
                lines.append("#### Ràng buộc kiểm tra (Check Constraints)")
                lines.append("")
                for cn in td["cons"]:
                    lines.append(f"- `{cn['con_name']}`: `{cn['con_def']}`")

            # Indexes
            if td["idxs"]:
                lines.append("")
                lines.append("#### Chỉ mục (Indexes)")
                lines.append("")
                lines.append("| Tên Index | Loại | Định nghĩa |")
                lines.append("|---|---|---|")
                for ix in td["idxs"]:
                    ix_type = "PRIMARY KEY" if ix["is_primary"] else ("UNIQUE" if ix["is_unique"] else "INDEX")
                    lines.append(f"| `{ix['index_name']}` | `{ix_type}` | `{ix['index_def']}` |")

            lines.append("")
            lines.append("---")
            lines.append("")

    return "\n".join(lines)

def main():
    report = inspect_db()
    output_path = PROJECT_ROOT / "docs" / "database" / "supabase_current_schema.md"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8")
    print(f"Schema written successfully to {output_path}")

if __name__ == "__main__":
    main()

