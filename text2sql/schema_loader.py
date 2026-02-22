"""
Schema loader — extracts and caches table/column/FK metadata from the database.
Provides LLM-friendly text descriptions of the schema.
Includes join graph construction and BFS path finding for multi-hop joins.
"""

import json
import os
from collections import deque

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
    Return full DDL-style description for specific tables, including
    column types for accurate SQL generation.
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

    # Add inferred join paths (column name conventions)
    inferred = _infer_join_hints(table_names, schema_data)
    if inferred:
        lines.append("")
        lines.append("INFERRED JOIN HINTS (based on column naming conventions):")
        for hint in inferred:
            lines.append(f"  {hint}")

    return "\n".join(lines)


# ── Join Graph and BFS Path Finding ─────────────────────────────────────────

def build_join_graph(schema_data: dict) -> dict[str, list[dict]]:
    """
    Build a join graph from both explicit FKs and inferred column name
    conventions (e.g., user_id -> users.id, role_id -> roles.id).

    Returns: adjacency list {table_name: [{target, join_condition, source}, ...]}
    """
    graph: dict[str, list[dict]] = {}
    tables = schema_data["tables"]

    # 1. Explicit foreign keys
    for fk in schema_data["foreign_keys"]:
        from_parts = fk["from"].rsplit(".", 1)  # "schema.table.col" -> ["schema.table", "col"]
        to_parts = fk["to"].rsplit(".", 1)
        if len(from_parts) != 2 or len(to_parts) != 2:
            continue

        from_table, from_col = from_parts
        to_table, to_col = to_parts

        edge = {"target": to_table, "join": f"{from_table}.{from_col} = {to_table}.{to_col}", "source": "FK"}
        graph.setdefault(from_table, []).append(edge)

        # Bidirectional
        reverse = {"target": from_table, "join": f"{to_table}.{to_col} = {from_table}.{from_col}", "source": "FK"}
        graph.setdefault(to_table, []).append(reverse)

    # 2. Inferred joins via column naming conventions
    #    e.g., "user_id" in applicant_detail -> host.users.id
    all_tables = set(tables.keys())
    id_tables = {}  # "users" -> "host.users", "roles" -> "host.roles"
    for tname in all_tables:
        short = tname.rsplit(".", 1)[-1]  # "host.users" -> "users"
        id_tables[short] = tname

    for tname, info in tables.items():
        for col in info["columns"]:
            col_name = col["name"]
            # Pattern: xxx_id -> look for table named xxx or xxxs
            if col_name.endswith("_id") and col_name != "id":
                base = col_name[:-3]  # "user_id" -> "user"
                candidates = [
                    base,           # exact: "user" table
                    base + "s",     # plural: "users" table
                    base + "es",    # plural: "statuses" table
                ]
                for candidate in candidates:
                    if candidate in id_tables:
                        target = id_tables[candidate]
                        if target != tname:  # Don't self-join
                            # Check target actually has an "id" column
                            target_cols = {c["name"] for c in tables[target]["columns"]}
                            if "id" in target_cols:
                                edge = {
                                    "target": target,
                                    "join": f"{tname}.{col_name} = {target}.id",
                                    "source": "inferred",
                                }
                                # Avoid duplicates
                                existing = graph.get(tname, [])
                                if not any(e["target"] == target and e["join"] == edge["join"] for e in existing):
                                    graph.setdefault(tname, []).append(edge)
                                    # Bidirectional
                                    rev = {"target": tname, "join": f"{target}.id = {tname}.{col_name}", "source": "inferred"}
                                    graph.setdefault(target, []).append(rev)
                                break
    return graph


def find_join_path(
    source: str,
    target: str,
    schema_data: dict,
    max_hops: int = 4,
) -> list[dict] | None:
    """
    BFS to find the shortest join path between two tables.
    Returns list of edges [{target, join, source}, ...] or None.
    """
    if source == target:
        return []

    graph = build_join_graph(schema_data)
    if source not in graph:
        return None

    visited = {source}
    queue: deque[tuple[str, list[dict]]] = deque([(source, [])])

    while queue:
        current, path = queue.popleft()
        if len(path) >= max_hops:
            continue

        for edge in graph.get(current, []):
            next_table = edge["target"]
            if next_table in visited:
                continue

            new_path = path + [edge]
            if next_table == target:
                return new_path

            visited.add(next_table)
            queue.append((next_table, new_path))

    return None


def _infer_join_hints(table_names: list[str], schema_data: dict) -> list[str]:
    """
    For a set of tables, find join hints between them using the join graph.
    Returns human-readable join conditions.
    """
    if len(table_names) < 2:
        return []

    hints = []
    visited_pairs: set[tuple[str, str]] = set()

    for i, t1 in enumerate(table_names):
        for t2 in table_names[i + 1:]:
            pair = tuple(sorted([t1, t2]))
            if pair in visited_pairs:
                continue
            visited_pairs.add(pair)

            path = find_join_path(t1, t2, schema_data)
            if path:
                for edge in path:
                    hints.append(f"{edge['join']} ({edge['source']})")

    return hints
