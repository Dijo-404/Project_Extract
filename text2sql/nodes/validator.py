"""
Node D: Validator — Executes the generated SQL in a safe rolled-back
transaction. If it fails, parses the error to provide actionable hints
(type mismatches, missing columns, etc.) back to the generator.
"""

import re

from text2sql.db import execute_readonly
from text2sql.schema_loader import load_full_schema


def validator_node(state: dict) -> dict:
    """
    Execute the SQL and validate the result.
    On success: stores results in state.
    On failure: stores enriched error feedback for the retry loop.
    """
    sql = state.get("sql_query", "")
    if not sql:
        return {"error": "No SQL query to validate", "results": None}

    print("[Validator] Executing SQL...")
    result = execute_readonly(sql)

    if result["success"]:
        row_count = result["row_count"]
        print(f"[Validator] Success -- {row_count} row(s) returned.")

        # Warn on suspiciously empty results
        if row_count == 0:
            print("[Validator] WARNING: 0 rows returned. Query may be over-filtering.")

        return {
            "results": result["rows"],
            "columns": result["columns"],
            "row_count": row_count,
            "error": None,
        }
    else:
        raw_error = result["error"]
        enriched = _enrich_error(raw_error, sql, state)
        print(f"[Validator] SQL Error: {raw_error}")
        if enriched != raw_error:
            print(f"[Validator] Hint: {enriched}")
        return {
            "error": enriched,
            "results": None,
        }


def _enrich_error(error: str, sql: str, state: dict) -> str:
    """
    Parse common PostgreSQL error patterns and add actionable hints
    with column type info from the schema.
    """
    hints = [error]
    type_hints = state.get("column_type_hints", {})

    # --- Type mismatch: "operator does not exist: uuid = character varying" ---
    type_mismatch = re.search(
        r'operator does not exist:\s*(\w[\w\s]*?)\s*=\s*(\w[\w\s]*)',
        error
    )
    if type_mismatch:
        left_type = type_mismatch.group(1).strip()
        right_type = type_mismatch.group(2).strip()

        # Find the offending column from the error context
        col_match = re.search(r'LINE \d+:.*?(\w+\.\w+)\s', error)
        if col_match:
            alias_col = col_match.group(1)
            hints.append(
                f"TYPE MISMATCH: You are comparing {left_type} with {right_type}. "
                f"The column near '{alias_col}' has a different type than what you're "
                f"joining/comparing it with. Check the schema for correct column types. "
                f"If a column stores text values (character varying), compare it directly "
                f"to text values, not to UUID columns."
            )
        else:
            hints.append(
                f"TYPE MISMATCH: Comparing {left_type} with {right_type}. "
                f"Check column types in the schema. A varchar column stores text "
                f"values directly, not foreign key UUIDs."
            )

    # --- Column does not exist ---
    col_missing = re.search(r'column (\S+) does not exist', error)
    if col_missing:
        bad_col = col_missing.group(1)
        # Check HINT from postgres
        hint_match = re.search(r'HINT:\s*(.*?)$', error, re.MULTILINE)
        if hint_match:
            hints.append(f"COLUMN FIX: {hint_match.group(1)}")

        # Try to find the table and suggest real columns
        alias_match = re.match(r'(\w+)\.(\w+)', bad_col)
        if alias_match:
            alias = alias_match.group(1)
            col_name = alias_match.group(2)
            # Find what table this alias maps to in the SQL
            table_for_alias = _find_table_for_alias(alias, sql)
            if table_for_alias and table_for_alias in _get_table_columns(state):
                real_cols = _get_table_columns(state)[table_for_alias]
                similar = [c for c in real_cols if col_name in c or c in col_name]
                if similar:
                    hints.append(
                        f"SUGGESTION: Table '{table_for_alias}' has similar columns: "
                        f"{', '.join(similar)}. Full column list: {', '.join(real_cols[:15])}"
                    )
                else:
                    hints.append(
                        f"AVAILABLE COLUMNS in '{table_for_alias}': {', '.join(real_cols[:15])}"
                    )

    # --- Relation does not exist ---
    if "relation" in error and "does not exist" in error:
        hints.append(
            "TABLE NOT FOUND: Make sure the table name is schema-qualified "
            "(e.g., applicant.applicant_detail, not just applicant_detail)."
        )

    # Add type hints summary if we have them
    if type_hints and (type_mismatch or col_missing):
        relevant_types = []
        for col_key, col_type in type_hints.items():
            # Only show non-audit columns
            col_name = col_key.rsplit(".", 1)[-1]
            skip = {"created_at", "created_by", "modified_at", "modified_by",
                    "deleted_at", "deleted_by", "is_active", "is_deleted"}
            if col_name not in skip:
                relevant_types.append(f"{col_key} ({col_type})")

        if relevant_types and len(relevant_types) <= 40:
            hints.append(f"SCHEMA TYPES: {'; '.join(relevant_types[:30])}")

    return "\n".join(hints)


def _find_table_for_alias(alias: str, sql: str) -> str | None:
    """Extract the real table name for a SQL alias."""
    # Match patterns like "schema.table AS alias" or "schema.table alias"
    pattern = rf'(\w+\.\w+)\s+(?:AS\s+)?{re.escape(alias)}\b'
    match = re.search(pattern, sql, re.IGNORECASE)
    return match.group(1) if match else None


def _get_table_columns(state: dict) -> dict[str, list[str]]:
    """Get column names for all relevant tables from schema."""
    try:
        schema_data = load_full_schema()
    except Exception:
        return {}

    result = {}
    skip = {"created_at", "created_by", "modified_at", "modified_by",
            "deleted_at", "deleted_by"}
    for table_name in state.get("relevant_tables", []):
        info = schema_data.get("tables", {}).get(table_name)
        if info:
            result[table_name] = [c["name"] for c in info["columns"] if c["name"] not in skip]
    return result
