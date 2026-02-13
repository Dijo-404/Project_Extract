"""
Schema loader — extracts and caches table/column/FK metadata from the database.
Provides LLM-friendly text descriptions of the schema.
"""

import json
import os

from text2sql import config
from text2sql.db import get_connection


def load_full_schema(force_refresh: bool = False) -> dict:
    """
    Load the complete schema from the database (or cache).
    Returns: {
        "tables": {
            "applicant.applicant_detail": {
                "columns": [{"name": "id", "type": "uuid", "nullable": false}, ...],
                "schema": "applicant",
                "table": "applicant_detail"
            }, ...
        },
        "foreign_keys": [
            {"from": "applicant.application_journey.applicant_detail_id",
             "to": "applicant.applicant_detail.id"}, ...
        ]
    }
    """
    cache_path = config.SCHEMA_CACHE_PATH
    if not force_refresh and os.path.exists(cache_path):
        with open(cache_path, "r") as f:
            return json.load(f)

    schema_data = _fetch_schema_from_db()

    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w") as f:
        json.dump(schema_data, f, indent=2)

    return schema_data


def _fetch_schema_from_db() -> dict:
    """Query information_schema for tables, columns, and foreign keys."""
    conn = get_connection()
    cur = conn.cursor()

    tables = {}
    for schema in config.TARGET_SCHEMAS:
        cur.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema = %s AND table_type = 'BASE TABLE'
               ORDER BY table_name""",
            (schema,),
        )
        for (table_name,) in cur.fetchall():
            full_name = f"{schema}.{table_name}"
            cur.execute(
                """SELECT column_name, data_type, is_nullable, column_default
                   FROM information_schema.columns
                   WHERE table_schema = %s AND table_name = %s
                   ORDER BY ordinal_position""",
                (schema, table_name),
            )
            columns = []
            for col_name, dtype, nullable, default in cur.fetchall():
                columns.append({
                    "name": col_name,
                    "type": dtype,
                    "nullable": nullable == "YES",
                })
            tables[full_name] = {
                "schema": schema,
                "table": table_name,
                "columns": columns,
            }

    # Foreign keys
    cur.execute("""
        SELECT
            tc.table_schema, tc.table_name, kcu.column_name,
            ccu.table_schema AS fk_schema, ccu.table_name AS fk_table,
            ccu.column_name AS fk_column
        FROM information_schema.table_constraints AS tc
        JOIN information_schema.key_column_usage AS kcu
            ON tc.constraint_name = kcu.constraint_name
            AND tc.table_schema = kcu.table_schema
        JOIN information_schema.constraint_column_usage AS ccu
            ON ccu.constraint_name = tc.constraint_name
            AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY'
        ORDER BY tc.table_schema, tc.table_name
    """)
    foreign_keys = []
    for row in cur.fetchall():
        foreign_keys.append({
            "from": f"{row[0]}.{row[1]}.{row[2]}",
            "to": f"{row[3]}.{row[4]}.{row[5]}",
        })

    conn.close()
    return {"tables": tables, "foreign_keys": foreign_keys}


def get_table_list_description(schema_data: dict) -> str:
    """
    Return a compact summary of all tables (name + column names only).
    Used by the planner to select relevant tables without overwhelming context.
    """
    lines = []
    for full_name, info in sorted(schema_data["tables"].items()):
        col_names = [c["name"] for c in info["columns"]
                     if c["name"] not in ("created_at", "created_by", "modified_at",
                                          "modified_by", "deleted_at", "deleted_by",
                                          "is_active", "is_deleted")]
        lines.append(f"  {full_name}: {', '.join(col_names)}")
    return "\n".join(lines)


def get_detailed_schema(table_names: list[str], schema_data: dict) -> str:
    """
    Return full DDL-style description for specific tables.
    Used by the SQL generator after the planner selects relevant tables.
    """
    lines = []
    for name in table_names:
        info = schema_data["tables"].get(name)
        if not info:
            continue
        lines.append(f"TABLE {name} (")
        for col in info["columns"]:
            null_str = "NULL" if col["nullable"] else "NOT NULL"
            lines.append(f"    {col['name']}  {col['type']}  {null_str},")
        lines.append(")")
        lines.append("")

    # Add relevant foreign keys
    relevant_fks = [
        fk for fk in schema_data["foreign_keys"]
        if any(fk["from"].startswith(t + ".") or fk["to"].startswith(t + ".")
               for t in table_names)
    ]
    if relevant_fks:
        lines.append("FOREIGN KEYS:")
        for fk in relevant_fks:
            lines.append(f"  {fk['from']} REFERENCES {fk['to']}")

    return "\n".join(lines)
